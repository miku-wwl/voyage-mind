from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timezone
from decimal import ROUND_CEILING, Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.agent.usage_ledger import (
    append_usage_event,
    canonical_json,
    verify_usage_ledger_chain,
)
from app.config.settings import LIVE_MODEL_PROVIDERS, Settings
from app.execution.lifecycle import current_claim, lock_execution, owns_execution
from app.persistence.db import SessionLocal
from app.persistence.models import (
    AgentEvent,
    AgentRun,
    ModelBudgetBatch,
    ModelBudgetCampaign,
    ModelCallAttempt,
    ModelUsageLedgerEvent,
)

USD_QUANTUM = Decimal("0.000001")
RESERVATION_MARGIN = Decimal("1.25")
INPUT_TOKEN_MARGIN = Decimal("1.25")
INPUT_PROTOCOL_HEADROOM = 512
CAMPAIGN_ID = "voyagemind-research-2026-12-07"
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)(\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|session[_-]?token|"
    r"auth[_-]?token|id[_-]?token|token|client[_-]?secret|secret|password|passwd|"
    r"authorization|proxy[_-]?authorization|cookie|set-cookie|private[_-]?key|credential)"
    r"\b[\"']?\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;&}]+)"
)
_SECRET_VALUE_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._~+/-]+=*"),
    re.compile(r"(?i)\b(Basic\s+)[A-Za-z0-9+/]{8,}={0,2}"),
    re.compile(
        r"(?i)\b(?:sk-(?:proj-)?[A-Za-z0-9_-]{12,}|sk-ant-[A-Za-z0-9_-]{12,}|"
        r"gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
        r"AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16})\b"
    ),
    re.compile(r"(?i)(https?://[^/\s:@]+:)[^@\s/]+(@)"),
)
_MAX_RESPONSE_EVIDENCE_BYTES = 64 * 1024


class ModelBudgetError(RuntimeError):
    pass


def assert_provider_dispatch_allowed(attempt_id: UUID) -> None:
    """Recheck an already committed reservation immediately before outbound I/O."""
    claim = current_claim()
    if claim is None:
        return
    with SessionLocal() as session:
        run = lock_execution(session, AgentRun, claim.run_id) if claim.model is AgentRun else None
        if run is None or run.cancel_requested:
            raise ModelBudgetError("Execution lost ownership before provider dispatch.")
        reserved = session.scalar(select(ModelCallAttempt.id).where(
            ModelCallAttempt.id == attempt_id, ModelCallAttempt.run_id == run.id,
            ModelCallAttempt.status == "RESERVED",
        ))
        if reserved is None:
            raise ModelBudgetError("Provider dispatch requires its committed reservation.")


def conservative_input_token_estimate(payload: Any) -> int:
    """Reserve against serialized request bytes, with headroom for protocol framing."""
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return max(1, math.ceil(len(encoded) * float(INPUT_TOKEN_MARGIN)) + INPUT_PROTOCOL_HEADROOM)


def _configured_prices(settings: Settings) -> tuple[Decimal, Decimal, str]:
    input_price = settings.model_input_usd_per_million_tokens
    output_price = settings.model_output_usd_per_million_tokens
    version = settings.model_pricing_version
    if input_price is None or output_price is None or not version:
        raise ModelBudgetError(
            "Live model calls are disabled until input/output token prices and a pricing version are configured."
        )
    return input_price, output_price, version


def estimated_cost_for_tokens(
    input_tokens: int,
    output_tokens: int,
    input_price_usd_per_million: Decimal,
    output_price_usd_per_million: Decimal,
    *,
    reservation: bool,
) -> Decimal:
    if input_tokens < 0 or output_tokens < 0:
        raise ValueError("Token counts cannot be negative")
    raw = (
        Decimal(input_tokens) * input_price_usd_per_million
        + Decimal(output_tokens) * output_price_usd_per_million
    ) / Decimal(1_000_000)
    if reservation:
        raw *= RESERVATION_MARGIN
    return raw.quantize(USD_QUANTUM, rounding=ROUND_CEILING)


def reserve_model_call(
    *,
    run_id: str | UUID,
    settings: Settings,
    call_kind: str,
    input_token_estimate: int,
    operation_key: str | None = None,
    experiment_id: str | None = None,
) -> UUID:
    """Reserve against run, batch, and immutable project-wide provider limits."""
    if settings.max_cost_usd <= 0 or settings.max_batch_cost_usd <= 0:
        raise ModelBudgetError("Live model calls require positive run and batch USD caps.")
    input_price, output_price, pricing_version = _configured_prices(settings)
    if input_token_estimate <= 0:
        raise ModelBudgetError("Live model call has no valid input token estimate.")
    if operation_key is not None and (not operation_key or len(operation_key) > 64):
        raise ModelBudgetError("Model call operation key must contain 1 to 64 characters.")

    attempt_id = uuid4()
    run_uuid = UUID(str(run_id))
    max_output_tokens = settings.max_output_tokens
    reserve = estimated_cost_for_tokens(
        input_token_estimate,
        max_output_tokens,
        input_price,
        output_price,
        reservation=True,
    )

    with SessionLocal() as session:
        with session.begin():
            run = session.scalar(select(AgentRun).where(AgentRun.id == run_uuid).with_for_update())
            if run is None:
                raise ModelBudgetError("Live model call has no persisted run budget.")
            if run.execution_managed and (
                not run.execution_started or run.cancel_requested or not owns_execution(session, run)
            ):
                raise ModelBudgetError("Live model call blocked because the worker no longer owns this execution.")
            if run.model_provider not in LIVE_MODEL_PROVIDERS:
                raise ModelBudgetError("Model budget ledger rejected a non-live provider call.")
            if settings.model_provider != run.model_provider:
                raise ModelBudgetError(
                    "Configured provider does not match the persisted run provider."
                )
            batch_id = run.budget_batch_id or settings.budget_batch_id

            campaign = session.scalar(
                select(ModelBudgetCampaign)
                .where(
                    ModelBudgetCampaign.campaign_id == CAMPAIGN_ID,
                    ModelBudgetCampaign.provider == run.model_provider,
                )
                .with_for_update()
            )
            if campaign is None:
                raise ModelBudgetError("Provider has no authorized project-wide budget campaign.")
            if campaign.reconciliation_status != "READY":
                raise ModelBudgetError(
                    "Historical project spend has not been reconciled; live calls are blocked."
                )
            if Decimal(campaign.unknown_cost_usd or 0) > 0:
                raise ModelBudgetError(
                    "Provider has unresolved historical usage; live calls remain blocked."
                )
            if session.scalar(select(AgentRun.id).where(
                AgentRun.model_provider == run.model_provider, AgentRun.execution_managed.is_(True),
                AgentRun.status.not_in(("queued", "running")), AgentRun.reserved_cost_usd > 0,
            ).limit(1)) is not None:
                raise ModelBudgetError("An interrupted execution has unresolved provider usage.")
            usage_events = session.scalars(
                select(ModelUsageLedgerEvent)
                .where(
                    ModelUsageLedgerEvent.campaign_id == campaign.campaign_id,
                    ModelUsageLedgerEvent.provider == campaign.provider,
                )
                .order_by(ModelUsageLedgerEvent.event_sequence)
            ).all()
            if not verify_usage_ledger_chain(usage_events):
                raise ModelBudgetError(
                    "Provider usage ledger failed integrity verification; live calls remain blocked."
                )
            campaign_used = (
                Decimal(campaign.estimated_cost_usd or 0)
                + Decimal(campaign.reserved_cost_usd or 0)
                + Decimal(campaign.unknown_cost_usd or 0)
            )
            if campaign_used + reserve > Decimal(campaign.cap_usd):
                raise ModelBudgetError(
                    "Live model call would exceed the immutable project-wide provider USD cap."
                )

            session.execute(
                pg_insert(ModelBudgetBatch)
                .values(
                    batch_id=batch_id,
                    campaign_id=CAMPAIGN_ID,
                    cap_usd=settings.max_batch_cost_usd,
                    reserved_cost_usd=Decimal("0"),
                    estimated_cost_usd=Decimal("0"),
                    unknown_cost_usd=Decimal("0"),
                    input_tokens=0,
                    output_tokens=0,
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )
                .on_conflict_do_nothing(index_elements=[ModelBudgetBatch.batch_id])
            )
            batch = session.scalar(
                select(ModelBudgetBatch)
                .where(ModelBudgetBatch.batch_id == batch_id)
                .with_for_update()
            )
            if batch is None:
                raise ModelBudgetError("Could not create or lock the shared model budget batch.")
            if batch.campaign_id not in (None, CAMPAIGN_ID):
                raise ModelBudgetError(
                    "Batch is already assigned to a different research campaign."
                )
            batch.campaign_id = CAMPAIGN_ID

            if operation_key is not None:
                existing = session.scalar(
                    select(ModelCallAttempt.id).where(
                        ModelCallAttempt.run_id == run_uuid,
                        ModelCallAttempt.operation_key == operation_key,
                    )
                )
                if existing is not None:
                    raise ModelBudgetError(
                        "This model operation already has a persisted attempt; automatic replay is blocked."
                    )

            run_cap = min(Decimal(run.model_budget_cap_usd), settings.max_cost_usd)
            batch_cap = min(Decimal(batch.cap_usd), settings.max_batch_cost_usd)
            run_used = (
                Decimal(run.estimated_cost_usd or 0)
                + Decimal(run.reserved_cost_usd or 0)
                + Decimal(run.unknown_cost_usd or 0)
            )
            batch_used = (
                Decimal(batch.estimated_cost_usd or 0)
                + Decimal(batch.reserved_cost_usd or 0)
                + Decimal(batch.unknown_cost_usd or 0)
            )
            if run_used + reserve > run_cap:
                raise ModelBudgetError(
                    f"Live model call blocked: reservation exceeds the per-run USD cap ({run_cap})."
                )
            if batch_used + reserve > batch_cap:
                raise ModelBudgetError(
                    f"Live model call blocked: reservation exceeds the batch USD cap ({batch_cap})."
                )

            run.reserved_cost_usd = Decimal(run.reserved_cost_usd or 0) + reserve
            batch.reserved_cost_usd = Decimal(batch.reserved_cost_usd or 0) + reserve
            now = datetime.now(timezone.utc)
            batch.updated_at = now
            attempt = ModelCallAttempt(
                id=attempt_id,
                run_id=run_uuid,
                batch_id=batch_id,
                campaign_id=CAMPAIGN_ID,
                experiment_id=experiment_id or batch_id,
                operation_key=operation_key,
                call_kind=call_kind[:80],
                provider=run.model_provider,
                model_name=run.model_name,
                pricing_version=pricing_version,
                input_token_estimate=input_token_estimate,
                output_token_limit=max_output_tokens,
                input_price_usd_per_million=input_price,
                output_price_usd_per_million=output_price,
                reserved_cost_usd=reserve,
                status="RESERVED",
            )
            session.add(attempt)
            append_usage_event(
                session,
                campaign,
                idempotency_key=f"attempt:{attempt_id}:reserve",
                event_type="RESERVATION",
                reserved_delta_usd=reserve,
                run_id=run_uuid,
                attempt_id=attempt_id,
                experiment_id=attempt.experiment_id,
                batch_id=batch_id,
                call_kind=call_kind[:80],
                model_name=run.model_name,
                pricing_version=pricing_version,
                details={
                    "input_token_estimate": input_token_estimate,
                    "output_token_limit": max_output_tokens,
                },
            )
            campaign.reserved_cost_usd = Decimal(campaign.reserved_cost_usd or 0) + reserve
            session.add(
                AgentEvent(
                    run_id=run_uuid,
                    event_type="model.call.reserved",
                    node=call_kind[:80],
                    message="A conservative model-call cost reservation was recorded before provider invocation.",
                    data_json={
                        "attempt_id": str(attempt_id),
                        "pricing_version": pricing_version,
                        "input_token_estimate": input_token_estimate,
                        "output_token_limit": max_output_tokens,
                        "reserved_cost_usd": str(reserve),
                        "budget_batch_id": batch_id,
                        "campaign_id": CAMPAIGN_ID,
                    },
                )
            )
    return attempt_id


def _lock_accounting_rows(session, attempt_id: UUID):
    identity = session.scalar(
        select(ModelCallAttempt).where(ModelCallAttempt.id == attempt_id).with_for_update()
    )
    if identity is None:
        raise ModelBudgetError(
            "Model-call reservation was not found; the request must not be replayed automatically."
        )
    run = session.scalar(select(AgentRun).where(AgentRun.id == identity.run_id).with_for_update())
    campaign_id = identity.campaign_id or CAMPAIGN_ID
    campaign = session.scalar(
        select(ModelBudgetCampaign)
        .where(
            ModelBudgetCampaign.campaign_id == campaign_id,
            ModelBudgetCampaign.provider == identity.provider,
        )
        .with_for_update()
    )
    batch = session.scalar(
        select(ModelBudgetBatch)
        .where(ModelBudgetBatch.batch_id == identity.batch_id)
        .with_for_update()
    )
    return identity, run, batch, campaign


def _has_verified_late_usage(
    attempt: ModelCallAttempt, usage: tuple[int, int] | None, evidence_sha256: str | None,
) -> bool:
    evidence = attempt.response_evidence_json or {}
    if usage is None or evidence_sha256 is None or evidence_sha256 != attempt.response_evidence_sha256:
        return False
    correlated = any(
        identifier and evidence.get(key) == identifier
        for key, identifier in (
            ("provider_request_id", attempt.provider_request_id),
            ("provider_response_id", attempt.provider_response_id),
        )
    )
    return bool(
        correlated and evidence.get("attempt_id") == str(attempt.id)
        and (evidence.get("input_tokens"), evidence.get("output_tokens")) == usage
        and verify_model_response_evidence(attempt)
    )


def settle_model_call(
    attempt_id: UUID,
    usage: tuple[int, int] | None,
    *,
    failure_type: str | None = None,
    provider_request_id: str | None = None,
    provider_response_id: str | None = None,
    response_evidence_sha256: str | None = None,
) -> None:
    """Settle known usage or move the full reservation to an unresolved hold."""
    with SessionLocal() as session:
        with session.begin():
            identity, run, batch, campaign = _lock_accounting_rows(session, attempt_id)
            from_unknown = identity.status == "UNKNOWN"
            if from_unknown and not _has_verified_late_usage(identity, usage, response_evidence_sha256):
                return
            if not from_unknown and identity.status != "RESERVED":
                return
            if batch is None or campaign is None:
                raise ModelBudgetError(
                    "Reserved model call has no durable campaign or batch record."
                )
            reservation = Decimal(identity.reserved_cost_usd)
            bucket = "unknown_cost_usd" if from_unknown else "reserved_cost_usd"
            for ledger in (run, batch):
                if ledger is None:
                    continue
                held = Decimal(getattr(ledger, bucket) or 0)
                if from_unknown and held < reservation:
                    raise ModelBudgetError("Verified late usage exceeds the accounting hold for this attempt.")
                setattr(
                    ledger, bucket, max(Decimal("0"), held - reservation),
                )
            campaign_hold = Decimal(getattr(campaign, bucket) or 0)
            if from_unknown and campaign_hold < reservation:
                raise ModelBudgetError("Verified late usage exceeds the campaign hold for this attempt.")
            campaign_hold_after = max(Decimal(0), campaign_hold - reservation)
            now = datetime.now(timezone.utc)
            batch.updated_at = now
            campaign.updated_at = now
            if not from_unknown:
                identity.provider_request_id = (provider_request_id or "")[:200] or identity.provider_request_id
                identity.provider_response_id = (provider_response_id or "")[:200] or identity.provider_response_id
            response_evidence_sha256 = response_evidence_sha256 or identity.response_evidence_sha256

            if usage is None:
                identity.status = "UNKNOWN"
                identity.failure_type = (failure_type or "ProviderUsageUnavailable")[:120]
                identity.completed_at = now
                if run is not None:
                    run.unknown_cost_usd = Decimal(run.unknown_cost_usd or 0) + reservation
                batch.unknown_cost_usd = Decimal(batch.unknown_cost_usd or 0) + reservation
                append_usage_event(
                    session,
                    campaign,
                    idempotency_key=f"attempt:{attempt_id}:unknown",
                    event_type="USAGE_UNKNOWN",
                    reserved_delta_usd=-reservation,
                    unknown_delta_usd=reservation,
                    run_id=identity.run_id,
                    attempt_id=attempt_id,
                    experiment_id=identity.experiment_id,
                    batch_id=identity.batch_id,
                    call_kind=identity.call_kind,
                    model_name=identity.model_name,
                    pricing_version=identity.pricing_version,
                    provider_request_id=identity.provider_request_id,
                    provider_response_id=identity.provider_response_id,
                    evidence_ref=(
                        f"model_call_attempts/{attempt_id}/response"
                        if response_evidence_sha256
                        else None
                    ),
                    evidence_sha256=response_evidence_sha256,
                    details={"failure_type": identity.failure_type},
                )
                campaign.reserved_cost_usd = campaign_hold_after
                campaign.unknown_cost_usd = Decimal(campaign.unknown_cost_usd or 0) + reservation
                campaign.updated_at = now
                if run is not None:
                    session.add(
                        AgentEvent(
                            run_id=run.id,
                            event_type="model.call.usage_unknown",
                            node=identity.call_kind,
                            message="Provider usage could not be confirmed; its full reservation remains held against the project budget.",
                            data_json={
                                "attempt_id": str(attempt_id),
                                "held_cost_usd": str(reservation),
                                "failure_type": identity.failure_type,
                                "provider_request_id": identity.provider_request_id,
                                "provider_response_id": identity.provider_response_id,
                            },
                        )
                    )
                return

            input_tokens, output_tokens = usage
            if input_tokens < 0 or output_tokens < 0:
                raise ModelBudgetError("Provider returned negative token usage.")
            actual = estimated_cost_for_tokens(
                input_tokens,
                output_tokens,
                Decimal(identity.input_price_usd_per_million),
                Decimal(identity.output_price_usd_per_million),
                reservation=False,
            )
            identity.input_tokens = input_tokens
            identity.output_tokens = output_tokens
            identity.estimated_cost_usd = actual
            identity.status = "ESTIMATED"
            identity.completed_at = now
            if run is not None:
                run.input_tokens = int(run.input_tokens or 0) + input_tokens
                run.output_tokens = int(run.output_tokens or 0) + output_tokens
                run.estimated_cost_usd = Decimal(run.estimated_cost_usd or 0) + actual
            batch.input_tokens += input_tokens
            batch.output_tokens += output_tokens
            batch.estimated_cost_usd = Decimal(batch.estimated_cost_usd or 0) + actual
            campaign_total = (
                Decimal(campaign.estimated_cost_usd or 0)
                + campaign_hold_after
                + Decimal((campaign.reserved_cost_usd if from_unknown else campaign.unknown_cost_usd) or 0)
                + actual
            )
            over_cap = campaign_total > Decimal(campaign.cap_usd)
            append_usage_event(
                session,
                campaign,
                idempotency_key=f"attempt:{attempt_id}:settled",
                event_type="VERIFIED_LATE_SETTLEMENT" if from_unknown else "SETTLED",
                reserved_delta_usd=Decimal(0) if from_unknown else -reservation,
                unknown_delta_usd=-reservation if from_unknown else Decimal(0),
                estimated_delta_usd=actual,
                run_id=identity.run_id,
                attempt_id=attempt_id,
                experiment_id=identity.experiment_id,
                batch_id=identity.batch_id,
                call_kind=identity.call_kind,
                model_name=identity.model_name,
                pricing_version=identity.pricing_version,
                provider_request_id=identity.provider_request_id,
                provider_response_id=identity.provider_response_id,
                evidence_ref=(
                    f"model_call_attempts/{attempt_id}/response"
                    if response_evidence_sha256
                    else None
                ),
                evidence_sha256=response_evidence_sha256,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                details={
                    "reservation_usd": str(reservation),
                    "campaign_over_cap": over_cap,
                },
            )
            setattr(campaign, bucket, campaign_hold_after)
            campaign.estimated_cost_usd = Decimal(campaign.estimated_cost_usd or 0) + actual
            campaign.input_tokens += input_tokens
            campaign.output_tokens += output_tokens
            if over_cap:
                campaign.reconciliation_status = "OVERSPENT"
            campaign.updated_at = now
            if run is not None:
                session.add(
                    AgentEvent(
                        run_id=run.id,
                        event_type="model.call.estimated",
                        node=identity.call_kind,
                        message="Provider token usage and versioned estimated cost were recorded in the project ledger.",
                        data_json={
                            "attempt_id": str(attempt_id),
                            "input_tokens": input_tokens,
                            "output_tokens": output_tokens,
                            "estimated_cost_usd": str(actual),
                            "pricing_version": identity.pricing_version,
                            "confirmed_billing_usd": None,
                            "provider_request_id": identity.provider_request_id,
                            "provider_response_id": identity.provider_response_id,
                        },
                    )
                )


def _sanitize_response_value(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned_object = {}
        for key, item in value.items():
            key_text = str(key)
            compact_key = re.sub(r"[^a-z0-9]", "", key_text.lower())
            credential_key = (
                any(part in compact_key for part in ("secret", "password", "passwd", "credential"))
                or compact_key
                in {
                    "apikey",
                    "accesstoken",
                    "refreshtoken",
                    "sessiontoken",
                    "authtoken",
                    "idtoken",
                    "token",
                    "githubtoken",
                    "awstoken",
                    "awssecuritytoken",
                    "accesskey",
                    "awsaccesskeyid",
                    "awssecretaccesskey",
                    "authorization",
                    "proxyauthorization",
                    "cookie",
                    "setcookie",
                    "privatekey",
                }
                or (
                    compact_key.endswith("token")
                    and compact_key
                    not in {
                        "inputtokens",
                        "outputtokens",
                        "prompttokens",
                        "completiontokens",
                        "maxtokens",
                        "maxoutputtokens",
                        "totaltokens",
                    }
                )
            )
            if credential_key:
                cleaned_object[key_text] = "[REDACTED]"
            else:
                cleaned_object[key_text] = _sanitize_response_value(item)
        return cleaned_object
    if isinstance(value, list):
        return [_sanitize_response_value(item) for item in value]
    if isinstance(value, str):
        cleaned_text = _SECRET_ASSIGNMENT.sub(
            lambda match: match.group(1) + '"[REDACTED]"', value
        )
        for pattern in _SECRET_VALUE_PATTERNS:
            if pattern.groups == 2:
                cleaned_text = pattern.sub(
                    lambda match: match.group(1) + "[REDACTED]" + match.group(2), cleaned_text
                )
            elif pattern.groups == 1:
                cleaned_text = pattern.sub(
                    lambda match: match.group(1) + "[REDACTED]", cleaned_text
                )
            else:
                cleaned_text = pattern.sub("[REDACTED]", cleaned_text)
        return cleaned_text
    return value


def record_model_response_evidence(
    attempt_id: UUID,
    evidence: dict[str, Any],
    *,
    provider_request_id: str | None = None,
    provider_response_id: str | None = None,
) -> tuple[dict[str, Any], str]:
    """Persist and return credential-scrubbed evidence with its content digest."""
    sanitized = _sanitize_response_value(evidence)
    encoded = canonical_json(sanitized)
    evidence_sha256 = hashlib.sha256(encoded).hexdigest()
    persisted_evidence = sanitized
    if len(encoded) > _MAX_RESPONSE_EVIDENCE_BYTES:
        persisted_evidence = {
            "evidence_truncated": True,
            "sha256": evidence_sha256,
            "byte_length": len(encoded),
        }
    with SessionLocal() as session:
        with session.begin():
            attempt = session.scalar(
                select(ModelCallAttempt).where(ModelCallAttempt.id == attempt_id).with_for_update()
            )
            if attempt is None:
                raise ModelBudgetError("Cannot persist response evidence without its cost attempt.")
            if attempt.response_evidence_sha256 is not None:
                if attempt.response_evidence_sha256 != evidence_sha256:
                    raise ModelBudgetError("Response evidence is already persisted and immutable.")
                return sanitized, evidence_sha256
            if attempt.status == "UNKNOWN" and (
                (provider_request_id and attempt.provider_request_id and provider_request_id[:200] != attempt.provider_request_id)
                or (provider_response_id and attempt.provider_response_id and provider_response_id[:200] != attempt.provider_response_id)
            ):
                raise ModelBudgetError("Late response identity does not match the held model attempt.")
            attempt.response_evidence_json = persisted_evidence
            attempt.response_evidence_sha256 = evidence_sha256
            if provider_request_id:
                attempt.provider_request_id = provider_request_id[:200]
            if provider_response_id:
                attempt.provider_response_id = provider_response_id[:200]
    return sanitized, evidence_sha256


def verify_model_response_evidence(attempt: ModelCallAttempt) -> bool:
    evidence = attempt.response_evidence_json
    digest = attempt.response_evidence_sha256
    if evidence is None or digest is None:
        return evidence is None and digest is None
    if evidence.get("evidence_truncated") is True:
        return evidence.get("sha256") == digest
    return hashlib.sha256(canonical_json(evidence)).hexdigest() == digest


def mark_model_call_unknown(
    attempt_id: UUID,
    failure_type: str,
    *,
    provider_request_id: str | None = None,
    provider_response_id: str | None = None,
    response_evidence_sha256: str | None = None,
) -> None:
    settle_model_call(
        attempt_id,
        None,
        failure_type=failure_type,
        provider_request_id=provider_request_id,
        provider_response_id=provider_response_id,
        response_evidence_sha256=response_evidence_sha256,
    )


def mark_reserved_calls_unknown(
    run_id: UUID, *, failure_type: str = "PriorAttemptCompletionUnknownAfterResume",
) -> None:
    """Preserve the full hold for calls whose provider completion is uncertain."""
    with SessionLocal() as session:
        attempts = session.scalars(select(ModelCallAttempt.id).where(
            ModelCallAttempt.run_id == run_id, ModelCallAttempt.status == "RESERVED",
        )).all()
    for attempt_id in attempts:
        mark_model_call_unknown(attempt_id, failure_type)


def run_cost_status(run: AgentRun) -> str:
    if Decimal(run.unknown_cost_usd or 0) > 0:
        return "UNKNOWN"
    if Decimal(run.reserved_cost_usd or 0) > 0:
        return "PENDING"
    if run.estimated_cost_usd is not None:
        return "ESTIMATED"
    return "NOT_REPORTED"
