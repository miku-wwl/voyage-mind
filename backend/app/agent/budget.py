from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from decimal import ROUND_CEILING, Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.config.settings import LIVE_MODEL_PROVIDERS, Settings
from app.persistence.db import SessionLocal
from app.persistence.models import AgentEvent, AgentRun, ModelBudgetBatch, ModelCallAttempt

USD_QUANTUM = Decimal("0.000001")
RESERVATION_MARGIN = Decimal("1.25")
INPUT_TOKEN_MARGIN = Decimal("1.25")
INPUT_PROTOCOL_HEADROOM = 512


class ModelBudgetError(RuntimeError):
    pass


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
) -> UUID:
    """Atomically reserve per-run and shared-batch limits before a provider request."""
    if settings.max_cost_usd <= 0 or settings.max_batch_cost_usd <= 0:
        raise ModelBudgetError("Live model calls are disabled unless both run and batch USD caps are positive.")
    input_price, output_price, pricing_version = _configured_prices(settings)
    if input_token_estimate <= 0:
        raise ModelBudgetError("Live model call has no valid input token estimate.")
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
            if run.model_provider not in LIVE_MODEL_PROVIDERS:
                raise ModelBudgetError("Model budget ledger rejected a non-live provider call.")
            batch_id = run.budget_batch_id or settings.budget_batch_id
            session.execute(
                pg_insert(ModelBudgetBatch)
                .values(
                    batch_id=batch_id,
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
                select(ModelBudgetBatch).where(ModelBudgetBatch.batch_id == batch_id).with_for_update()
            )
            if batch is None:
                raise ModelBudgetError("Could not create or lock the shared model budget batch.")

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
                    f"Live model call blocked: conservative reservation would exceed the per-run USD cap ({run_cap})."
                )
            if batch_used + reserve > batch_cap:
                raise ModelBudgetError(
                    f"Live model call blocked: conservative reservation would exceed the shared batch USD cap ({batch_cap})."
                )

            run.reserved_cost_usd = Decimal(run.reserved_cost_usd or 0) + reserve
            batch.reserved_cost_usd = Decimal(batch.reserved_cost_usd or 0) + reserve
            batch.updated_at = datetime.now(timezone.utc)
            session.add(
                ModelCallAttempt(
                    id=attempt_id,
                    run_id=run_uuid,
                    batch_id=batch_id,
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
            )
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
                    },
                )
            )
    return attempt_id


def settle_model_call(
    attempt_id: UUID,
    usage: tuple[int, int] | None,
    *,
    failure_type: str | None = None,
    provider_request_id: str | None = None,
    provider_response_id: str | None = None,
) -> None:
    """Settle known token usage; unknown usage stays charged against available budget."""
    with SessionLocal() as session:
        with session.begin():
            identity = session.scalar(
                select(ModelCallAttempt).where(ModelCallAttempt.id == attempt_id).with_for_update()
            )
            if identity is None:
                raise ModelBudgetError(
                    "Model-call reservation was not found; the request must not be replayed automatically."
                )
            if identity.status != "RESERVED":
                return
            run_id = identity.run_id
            batch_id = identity.batch_id
            run = session.scalar(select(AgentRun).where(AgentRun.id == run_id).with_for_update())
            batch = session.scalar(
                select(ModelBudgetBatch).where(ModelBudgetBatch.batch_id == batch_id).with_for_update()
            )
            attempt = session.scalar(
                select(ModelCallAttempt).where(ModelCallAttempt.id == attempt_id).with_for_update()
            )
            if attempt is None or attempt.status != "RESERVED":
                return
            reservation = Decimal(attempt.reserved_cost_usd)
            if run is not None:
                run.reserved_cost_usd = max(Decimal("0"), Decimal(run.reserved_cost_usd or 0) - reservation)
            if batch is not None:
                batch.reserved_cost_usd = max(Decimal("0"), Decimal(batch.reserved_cost_usd or 0) - reservation)
                batch.updated_at = datetime.now(timezone.utc)

            if usage is None:
                attempt.status = "UNKNOWN"
                attempt.failure_type = (failure_type or "ProviderUsageUnavailable")[:120]
                attempt.completed_at = datetime.now(timezone.utc)
                if run is not None:
                    run.unknown_cost_usd = Decimal(run.unknown_cost_usd or 0) + reservation
                if batch is not None:
                    batch.unknown_cost_usd = Decimal(batch.unknown_cost_usd or 0) + reservation
                if run is not None:
                    event_data: dict[str, Any] = {
                        "attempt_id": str(attempt_id),
                        "held_cost_usd": str(reservation),
                        "failure_type": attempt.failure_type,
                    }
                    if provider_request_id:
                        event_data["provider_request_id"] = provider_request_id[:200]
                    if provider_response_id:
                        event_data["provider_response_id"] = provider_response_id[:200]
                    session.add(
                        AgentEvent(
                            run_id=run_id,
                            event_type="model.call.usage_unknown",
                            node=attempt.call_kind,
                            message="Provider usage could not be confirmed; the full reservation remains charged against the budget.",
                            data_json=event_data,
                        )
                    )
                return

            input_tokens, output_tokens = usage
            if input_tokens < 0 or output_tokens < 0:
                raise ModelBudgetError("Provider returned negative token usage.")
            actual = estimated_cost_for_tokens(
                input_tokens,
                output_tokens,
                Decimal(attempt.input_price_usd_per_million),
                Decimal(attempt.output_price_usd_per_million),
                reservation=False,
            )
            attempt.input_tokens = input_tokens
            attempt.output_tokens = output_tokens
            attempt.estimated_cost_usd = actual
            attempt.status = "ESTIMATED"
            attempt.completed_at = datetime.now(timezone.utc)
            if run is not None:
                run.input_tokens = int(run.input_tokens or 0) + input_tokens
                run.output_tokens = int(run.output_tokens or 0) + output_tokens
                run.estimated_cost_usd = Decimal(run.estimated_cost_usd or 0) + actual
            if batch is not None:
                batch.input_tokens += input_tokens
                batch.output_tokens += output_tokens
                batch.estimated_cost_usd = Decimal(batch.estimated_cost_usd or 0) + actual
            if run is not None:
                event_data = {
                    "attempt_id": str(attempt_id),
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "estimated_cost_usd": str(actual),
                    "pricing_version": attempt.pricing_version,
                    "confirmed_billing_usd": None,
                }
                if provider_request_id:
                    event_data["provider_request_id"] = provider_request_id[:200]
                if provider_response_id:
                    event_data["provider_response_id"] = provider_response_id[:200]
                session.add(
                    AgentEvent(
                        run_id=run_id,
                        event_type="model.call.estimated",
                        node=attempt.call_kind,
                        message="Provider token usage was recorded and priced using the configured versioned rate card.",
                        data_json=event_data,
                    )
                )


def mark_model_call_unknown(
    attempt_id: UUID,
    failure_type: str,
    *,
    provider_request_id: str | None = None,
    provider_response_id: str | None = None,
) -> None:
    settle_model_call(
        attempt_id,
        None,
        failure_type=failure_type,
        provider_request_id=provider_request_id,
        provider_response_id=provider_response_id,
    )


def mark_reserved_calls_unknown(run_id: UUID) -> None:
    """On explicit resume, convert crash-era reservations to unknown spend before new calls."""
    with SessionLocal() as session:
        with session.begin():
            attempts = session.scalars(
                select(ModelCallAttempt.id).where(
                    ModelCallAttempt.run_id == run_id,
                    ModelCallAttempt.status == "RESERVED",
                )
            ).all()
    for attempt_id in attempts:
        mark_model_call_unknown(attempt_id, "PriorAttemptCompletionUnknownAfterResume")


def run_cost_status(run: AgentRun) -> str:
    if Decimal(run.unknown_cost_usd or 0) > 0:
        return "UNKNOWN"
    if Decimal(run.reserved_cost_usd or 0) > 0:
        return "PENDING"
    if run.estimated_cost_usd is not None:
        return "ESTIMATED"
    return "NOT_REPORTED"
