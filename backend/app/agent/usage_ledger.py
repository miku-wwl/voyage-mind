from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Sequence
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.persistence.models import ModelBudgetCampaign, ModelUsageLedgerEvent

USD_QUANTUM = Decimal("0.000001")


def canonical_json(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")


def append_usage_event(
    session: Session,
    campaign: ModelBudgetCampaign,
    *,
    idempotency_key: str,
    event_type: str,
    reserved_delta_usd: Decimal = Decimal("0"),
    estimated_delta_usd: Decimal = Decimal("0"),
    unknown_delta_usd: Decimal = Decimal("0"),
    run_id=None,
    attempt_id=None,
    experiment_id: str | None = None,
    batch_id: str | None = None,
    call_kind: str | None = None,
    model_name: str | None = None,
    pricing_version: str | None = None,
    provider_request_id: str | None = None,
    provider_response_id: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    evidence_ref: str | None = None,
    evidence_sha256: str | None = None,
    details: dict[str, Any] | None = None,
) -> ModelUsageLedgerEvent:
    """Append a hash-chained usage event. Caller must hold the campaign row lock."""
    reserved_delta_usd = Decimal(reserved_delta_usd).quantize(USD_QUANTUM)
    estimated_delta_usd = Decimal(estimated_delta_usd).quantize(USD_QUANTUM)
    unknown_delta_usd = Decimal(unknown_delta_usd).quantize(USD_QUANTUM)
    existing = session.scalar(
        select(ModelUsageLedgerEvent).where(
            ModelUsageLedgerEvent.idempotency_key == idempotency_key
        )
    )
    event_details = details or {}
    if existing is not None:
        expected = {
            "campaign_id": campaign.campaign_id,
            "provider": campaign.provider,
            "event_type": event_type,
            "run_id": str(run_id) if run_id else None,
            "attempt_id": str(attempt_id) if attempt_id else None,
            "experiment_id": experiment_id,
            "batch_id": batch_id,
            "call_kind": call_kind,
            "model_name": model_name,
            "pricing_version": pricing_version,
            "provider_request_id": provider_request_id,
            "provider_response_id": provider_response_id,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "reserved_delta_usd": str(reserved_delta_usd),
            "estimated_delta_usd": str(estimated_delta_usd),
            "unknown_delta_usd": str(unknown_delta_usd),
            "evidence_ref": evidence_ref,
            "evidence_sha256": evidence_sha256,
            "details_json": event_details,
        }
        actual = {
            "campaign_id": existing.campaign_id,
            "provider": existing.provider,
            "event_type": existing.event_type,
            "run_id": str(existing.run_id) if existing.run_id else None,
            "attempt_id": str(existing.attempt_id) if existing.attempt_id else None,
            "experiment_id": existing.experiment_id,
            "batch_id": existing.batch_id,
            "call_kind": existing.call_kind,
            "model_name": existing.model_name,
            "pricing_version": existing.pricing_version,
            "provider_request_id": existing.provider_request_id,
            "provider_response_id": existing.provider_response_id,
            "input_tokens": existing.input_tokens,
            "output_tokens": existing.output_tokens,
            "reserved_delta_usd": str(existing.reserved_delta_usd),
            "estimated_delta_usd": str(existing.estimated_delta_usd),
            "unknown_delta_usd": str(existing.unknown_delta_usd),
            "evidence_ref": existing.evidence_ref,
            "evidence_sha256": existing.evidence_sha256,
            "details_json": existing.details_json,
        }
        if actual != expected:
            raise ValueError(
                "Usage ledger idempotency key was reused with different accounting data."
            )
        return existing

    last_sequence = session.scalar(
        select(func.max(ModelUsageLedgerEvent.event_sequence)).where(
            ModelUsageLedgerEvent.campaign_id == campaign.campaign_id,
            ModelUsageLedgerEvent.provider == campaign.provider,
        )
    )
    sequence = int(last_sequence or 0) + 1
    previous_hash = session.scalar(
        select(ModelUsageLedgerEvent.event_sha256)
        .where(
            ModelUsageLedgerEvent.campaign_id == campaign.campaign_id,
            ModelUsageLedgerEvent.provider == campaign.provider,
        )
        .order_by(ModelUsageLedgerEvent.event_sequence.desc())
        .limit(1)
    )
    now = datetime.now(timezone.utc)
    body = {
        "idempotency_key": idempotency_key,
        "campaign_id": campaign.campaign_id,
        "provider": campaign.provider,
        "event_sequence": sequence,
        "event_type": event_type,
        "run_id": str(run_id) if run_id else None,
        "attempt_id": str(attempt_id) if attempt_id else None,
        "experiment_id": experiment_id,
        "batch_id": batch_id,
        "call_kind": call_kind,
        "model_name": model_name,
        "pricing_version": pricing_version,
        "provider_request_id": provider_request_id,
        "provider_response_id": provider_response_id,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "reserved_delta_usd": str(reserved_delta_usd),
        "estimated_delta_usd": str(estimated_delta_usd),
        "unknown_delta_usd": str(unknown_delta_usd),
        "evidence_ref": evidence_ref,
        "evidence_sha256": evidence_sha256,
        "previous_event_sha256": previous_hash,
        "details_json": event_details,
    }
    event_hash = hashlib.sha256(canonical_json(body)).hexdigest()
    event = ModelUsageLedgerEvent(
        id=uuid4(),
        idempotency_key=idempotency_key,
        campaign_id=campaign.campaign_id,
        provider=campaign.provider,
        event_sequence=sequence,
        event_type=event_type,
        run_id=run_id,
        attempt_id=attempt_id,
        experiment_id=experiment_id,
        batch_id=batch_id,
        call_kind=call_kind,
        model_name=model_name,
        pricing_version=pricing_version,
        provider_request_id=provider_request_id,
        provider_response_id=provider_response_id,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        reserved_delta_usd=reserved_delta_usd,
        estimated_delta_usd=estimated_delta_usd,
        unknown_delta_usd=unknown_delta_usd,
        evidence_ref=evidence_ref,
        evidence_sha256=evidence_sha256,
        previous_event_sha256=previous_hash,
        event_sha256=event_hash,
        details_json=event_details,
        created_at=now,
    )
    session.add(event)
    session.flush()
    return event


def verify_usage_event_hash(event: ModelUsageLedgerEvent) -> bool:
    body = {
        "idempotency_key": event.idempotency_key,
        "campaign_id": event.campaign_id,
        "provider": event.provider,
        "event_sequence": event.event_sequence,
        "event_type": event.event_type,
        "run_id": str(event.run_id) if event.run_id else None,
        "attempt_id": str(event.attempt_id) if event.attempt_id else None,
        "experiment_id": event.experiment_id,
        "batch_id": event.batch_id,
        "call_kind": event.call_kind,
        "model_name": event.model_name,
        "pricing_version": event.pricing_version,
        "provider_request_id": event.provider_request_id,
        "provider_response_id": event.provider_response_id,
        "input_tokens": event.input_tokens,
        "output_tokens": event.output_tokens,
        "reserved_delta_usd": str(event.reserved_delta_usd),
        "estimated_delta_usd": str(event.estimated_delta_usd),
        "unknown_delta_usd": str(event.unknown_delta_usd),
        "evidence_ref": event.evidence_ref,
        "evidence_sha256": event.evidence_sha256,
        "previous_event_sha256": event.previous_event_sha256,
        "details_json": event.details_json,
    }
    return hashlib.sha256(canonical_json(body)).hexdigest() == event.event_sha256


def verify_usage_ledger_chain(events: Sequence[ModelUsageLedgerEvent]) -> bool:
    expected_previous = None
    for expected_sequence, event in enumerate(events, start=1):
        if event.event_sequence != expected_sequence:
            return False
        if event.previous_event_sha256 != expected_previous or not verify_usage_event_hash(event):
            return False
        expected_previous = event.event_sha256
    return True
