from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Trip(Base):
    __tablename__ = "trips"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="draft")
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    current_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    request_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    itinerary_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class TripRevision(Base):
    __tablename__ = "trip_revisions"
    __table_args__ = (
        UniqueConstraint("trip_id", "revision_number", name="uq_trip_revision_number"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    trip_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("trips.id", ondelete="CASCADE"), nullable=False, index=True
    )
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    request_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    itinerary_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class SavedPlace(Base):
    __tablename__ = "saved_places"
    __table_args__ = (UniqueConstraint("place_id", name="uq_saved_place_id"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    place_id: Mapped[str] = mapped_column(String(120), nullable=False)
    place_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    preference_type: Mapped[str] = mapped_column(String(40), nullable=False, default="SAVED_ONLY")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class UserPreference(Base):
    __tablename__ = "user_preferences"
    __table_args__ = (UniqueConstraint("key", name="uq_user_preference_key"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    key: Mapped[str] = mapped_column(String(120), nullable=False)
    value_json: Mapped[Any] = mapped_column(JSONB, nullable=False)
    source_type: Mapped[str] = mapped_column(
        String(40), nullable=False, default="EXPLICIT_USER_PREFERENCE"
    )
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class MemoryRecord(Base):
    __tablename__ = "memory_records"
    __table_args__ = (
        Index("ix_memory_records_type_enabled", "memory_type", "enabled"),
        Index("ix_memory_records_key", "key"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    memory_type: Mapped[str] = mapped_column(String(24), nullable=False)
    key: Mapped[str] = mapped_column(String(120), nullable=False)
    value_json: Mapped[Any] = mapped_column(JSONB, nullable=False)
    confidence: Mapped[Decimal] = mapped_column(
        Numeric(4, 3), nullable=False, default=Decimal("1.000")
    )
    provenance: Mapped[str] = mapped_column(String(32), nullable=False)
    user_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    source_ref: Mapped[str | None] = mapped_column(String(200))
    tags_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class DurableExecution:
    execution_managed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    execution_attempt: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    execution_started: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recovery_status: Mapped[str | None] = mapped_column(String(32))
    execution_queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    execution_claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    execution_deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    execution_failure_kind: Mapped[str | None] = mapped_column(String(40))


class AgentRun(DurableExecution, Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        Index("ix_agent_runs_managed_work", "status", "lease_expires_at",
              postgresql_where=text("execution_managed AND status IN ('queued', 'running')")),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    trip_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("trips.id", ondelete="CASCADE"), nullable=False, index=True
    )
    trip_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    strategy: Mapped[str] = mapped_column(String(80), nullable=False)
    model_provider: Mapped[str] = mapped_column(String(80), nullable=False)
    model_name: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="queued", index=True)
    tool_call_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    estimated_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    model_budget_cap_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    reserved_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    unknown_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    budget_batch_id: Mapped[str] = mapped_column(
        String(120), nullable=False, default="voyagemind-default"
    )
    validation_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    final_result_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    failure_reason: Mapped[str | None] = mapped_column(String(1000))
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    resume_pending: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ModelBudgetBatch(Base):
    __tablename__ = "model_budget_batches"

    batch_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    cap_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    reserved_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    estimated_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    unknown_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    campaign_id: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class ModelCallAttempt(Base):
    __tablename__ = "model_call_attempts"
    __table_args__ = (
        Index("ix_model_call_attempts_run_created", "run_id", "created_at"),
        UniqueConstraint("run_id", "operation_key", name="uq_model_call_attempt_run_operation"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    # Intentionally not a cascading foreign key: cost history survives trip/run deletion.
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    batch_id: Mapped[str] = mapped_column(
        String(120),
        ForeignKey("model_budget_batches.batch_id", ondelete="RESTRICT"),
        nullable=False,
    )
    campaign_id: Mapped[str | None] = mapped_column(String(120))
    experiment_id: Mapped[str | None] = mapped_column(String(160))
    operation_key: Mapped[str | None] = mapped_column(String(64))
    call_kind: Mapped[str] = mapped_column(String(80), nullable=False)
    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    model_name: Mapped[str] = mapped_column(String(160), nullable=False)
    pricing_version: Mapped[str] = mapped_column(String(120), nullable=False)
    input_token_estimate: Mapped[int] = mapped_column(Integer, nullable=False)
    output_token_limit: Mapped[int] = mapped_column(Integer, nullable=False)
    input_price_usd_per_million: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    output_price_usd_per_million: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    reserved_cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    estimated_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="RESERVED", index=True)
    failure_type: Mapped[str | None] = mapped_column(String(120))
    provider_request_id: Mapped[str | None] = mapped_column(String(200))
    provider_response_id: Mapped[str | None] = mapped_column(String(200))
    response_evidence_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    response_evidence_sha256: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ModelBudgetCampaign(Base):
    """Non-resettable provider spending pool for the VoyageMind research campaign."""

    __tablename__ = "model_budget_campaigns"
    __table_args__ = (
        CheckConstraint("cap_usd >= 0", name="ck_model_budget_campaign_cap_nonnegative"),
        CheckConstraint(
            "reserved_cost_usd >= 0", name="ck_model_budget_campaign_reserved_nonnegative"
        ),
        CheckConstraint(
            "estimated_cost_usd >= 0", name="ck_model_budget_campaign_estimated_nonnegative"
        ),
        CheckConstraint(
            "unknown_cost_usd >= 0", name="ck_model_budget_campaign_unknown_nonnegative"
        ),
        CheckConstraint(
            "reconciliation_status IN ('PENDING', 'READY', 'OVERSPENT')",
            name="ck_model_budget_campaign_reconciliation",
        ),
    )

    campaign_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    provider: Mapped[str] = mapped_column(String(80), primary_key=True)
    cap_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    reserved_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    estimated_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    unknown_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reconciliation_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="PENDING"
    )
    source_manifest_sha256: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class ModelUsageLedgerEvent(Base):
    """Append-only cost, reservation, and reconciliation record."""

    __tablename__ = "model_usage_ledger_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["campaign_id", "provider"],
            ["model_budget_campaigns.campaign_id", "model_budget_campaigns.provider"],
            ondelete="RESTRICT",
            name="fk_model_usage_ledger_campaign_provider",
        ),
        UniqueConstraint(
            "campaign_id", "provider", "event_sequence", name="uq_model_usage_ledger_sequence"
        ),
        CheckConstraint(
            "reserved_delta_usd >= -999999.999999", name="ck_model_usage_reserved_delta_range"
        ),
        CheckConstraint(
            "estimated_delta_usd >= 0", name="ck_model_usage_estimated_delta_nonnegative"
        ),
        CheckConstraint(
            """
            (unknown_delta_usd >= 0 AND event_type <> 'VERIFIED_LATE_SETTLEMENT')
            OR (unknown_delta_usd < 0 AND event_type = 'VERIFIED_LATE_SETTLEMENT'
                AND reserved_delta_usd = 0 AND attempt_id IS NOT NULL
                AND evidence_sha256 IS NOT NULL
                AND (NULLIF(provider_request_id, '') IS NOT NULL OR NULLIF(provider_response_id, '') IS NOT NULL)
                AND input_tokens IS NOT NULL AND input_tokens >= 0
                AND output_tokens IS NOT NULL AND output_tokens >= 0)
            """,
            name="ck_model_usage_verified_late_delta",
        ),
        Index("ix_model_usage_ledger_campaign_created", "campaign_id", "provider", "created_at"),
        Index(
            "uq_model_usage_ledger_provider_request_id",
            "campaign_id",
            "provider",
            "provider_request_id",
            unique=True,
            postgresql_where=text(
                "provider_request_id IS NOT NULL AND event_type IN ('SETTLED', 'USAGE_UNKNOWN')"
            ),
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    idempotency_key: Mapped[str] = mapped_column(String(240), nullable=False, unique=True)
    campaign_id: Mapped[str] = mapped_column(String(120), nullable=False)
    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    event_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    run_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    attempt_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    experiment_id: Mapped[str | None] = mapped_column(String(160))
    batch_id: Mapped[str | None] = mapped_column(String(120))
    call_kind: Mapped[str | None] = mapped_column(String(80))
    model_name: Mapped[str | None] = mapped_column(String(160))
    pricing_version: Mapped[str | None] = mapped_column(String(120))
    provider_request_id: Mapped[str | None] = mapped_column(String(200))
    provider_response_id: Mapped[str | None] = mapped_column(String(200))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    reserved_delta_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    estimated_delta_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    unknown_delta_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    evidence_ref: Mapped[str | None] = mapped_column(String(500))
    evidence_sha256: Mapped[str | None] = mapped_column(String(64))
    previous_event_sha256: Mapped[str | None] = mapped_column(String(64))
    event_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class AgentEvent(Base):
    __tablename__ = "agent_events"

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    node: Mapped[str] = mapped_column(String(80), nullable=False)
    message: Mapped[str] = mapped_column(String(1000), nullable=False)
    data_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ToolCallRecord(Base):
    __tablename__ = "tool_calls"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    arguments_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    output_summary: Mapped[str] = mapped_column(String(2000), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    data_mode: Mapped[str] = mapped_column(String(40), nullable=False)
    source_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class EvaluationRun(DurableExecution, Base):
    __tablename__ = "evaluation_runs"
    __table_args__ = (
        Index("ix_evaluation_runs_managed_work", "status", "lease_expires_at",
              postgresql_where=text("execution_managed AND status IN ('queued', 'running')")),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    dataset_version: Mapped[str] = mapped_column(String(80), nullable=False)
    strategy: Mapped[str] = mapped_column(String(80), nullable=False)
    manifest_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="running")
    summary_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    failure_reason: Mapped[str | None] = mapped_column(String(1000))
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EvaluationResult(Base):
    __tablename__ = "evaluation_results"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    evaluation_run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("evaluation_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    scenario_id: Mapped[str] = mapped_column(String(120), nullable=False)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    failure_details: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)


class ExperienceRecord(Base):
    __tablename__ = "learning_experiences"
    __table_args__ = (
        Index(
            "ix_learning_experience_category",
            "dataset_sha256",
            "task_category",
            "review_status",
        ),
        UniqueConstraint(
            "dataset_sha256", "scenario_id", "strategy", name="uq_learning_experience_evidence"
        ),
        CheckConstraint("split = 'TRAIN'", name="ck_learning_experience_train_only"),
        CheckConstraint(
            "review_status IN ('PENDING', 'APPROVED', 'REJECTED')",
            name="ck_learning_experience_review",
        ),
        CheckConstraint("origin = 'OFFLINE_EVALUATOR'", name="ck_learning_experience_origin"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    experience_type: Mapped[str] = mapped_column(String(24), nullable=False)
    dataset_version: Mapped[str] = mapped_column(String(80), nullable=False)
    dataset_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    scenario_id: Mapped[str] = mapped_column(String(120), nullable=False)
    split: Mapped[str] = mapped_column(String(24), nullable=False, default="TRAIN")
    task_category: Mapped[str] = mapped_column(String(80), nullable=False)
    strategy: Mapped[str] = mapped_column(String(80), nullable=False)
    outcome: Mapped[str] = mapped_column(String(24), nullable=False)
    reward_value: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    failure_category: Mapped[str | None] = mapped_column(String(80))
    tool_sequence_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    provenance_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    review_status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    origin: Mapped[str] = mapped_column(String(32), nullable=False, default="OFFLINE_EVALUATOR")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LearnedPolicy(Base):
    __tablename__ = "learned_policies"
    __table_args__ = (
        CheckConstraint("status = 'FROZEN'", name="ck_learned_policy_frozen"),
        CheckConstraint("training_split = 'TRAIN'", name="ck_learned_policy_train_only"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    dataset_version: Mapped[str] = mapped_column(String(80), nullable=False)
    dataset_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    algorithm: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="FROZEN")
    training_split: Mapped[str] = mapped_column(String(24), nullable=False, default="TRAIN")
    training_run_ids_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    source_git_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
