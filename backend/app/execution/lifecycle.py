from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TypeVar, cast
from uuid import UUID

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from app.config.settings import settings
from app.execution.boundaries import stale_write_reporter
from app.persistence.db import SessionLocal
from app.persistence.models import AgentEvent, AgentRun, EvaluationRun, Trip

Run = TypeVar("Run", AgentRun, EvaluationRun)
RunModel = type[AgentRun] | type[EvaluationRun]
LEASE_DURATION = timedelta(seconds=30)
MAX_UNSTARTED_CLAIMS = 2
INTERRUPTED = "The execution worker was interrupted. Start a new run to try again."
TIMEOUTS = {"run_deadline", "tool_timeout", "provider_timeout", "step_timeout", "solver_timeout"}


@dataclass(frozen=True)
class ExecutionClaim:
    model: RunModel
    run_id: UUID
    attempt: int
    trip_id: UUID | None = None
    deadline_seconds: float | None = None


_claim: ContextVar[ExecutionClaim | None] = ContextVar("voyagemind_execution_claim", default=None)


def database_now(session: Session) -> datetime:
    return cast(datetime, session.scalar(select(func.clock_timestamp())))


@contextmanager
def bind_claim(claim: ExecutionClaim) -> Iterator[None]:
    token = _claim.set(claim)
    try:
        yield
    finally:
        _claim.reset(token)


def current_claim() -> ExecutionClaim | None:
    return _claim.get()


def owns_execution(session: Session, row: AgentRun | EvaluationRun) -> bool:
    if not row.execution_managed:
        return True
    claim = _claim.get()
    if not (
        claim is not None
        and claim.model is type(row)
        and claim.run_id == row.id
        and claim.attempt == row.execution_attempt
        and row.status == "running"
        and row.lease_expires_at is not None
    ):
        return False
    now = database_now(session)
    assert row.lease_expires_at is not None
    return row.lease_expires_at > now and (row.execution_deadline_at is None or row.execution_deadline_at > now)


def lock_execution(session: Session, model: type[Run], run_id: UUID) -> Run | None:
    allowed: ColumnElement[bool] = model.execution_managed.is_(False)
    claim = current_claim()
    if claim is not None and claim.model is model and claim.run_id == run_id:
        allowed = allowed | (
            (model.execution_attempt == claim.attempt) & (model.status == "running")
            & (model.lease_expires_at > func.clock_timestamp())
            & (model.execution_deadline_at.is_(None) | (model.execution_deadline_at > func.clock_timestamp()))
        )
    row = session.scalar(
        select(model).where(model.id == run_id, allowed).with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None and claim is not None and claim.model is model and claim.run_id == run_id:
        stale_write_reporter()()
    return row


def held_until(row: AgentRun | EvaluationRun) -> datetime | None:
    """Capture the ownership window before clearing the terminal lease."""
    if not row.execution_managed or row.lease_expires_at is None:
        return None
    return min(row.lease_expires_at, row.execution_deadline_at or row.lease_expires_at)


def flush_before_expiry(session: Session, expires_at: datetime | None) -> bool:
    if expires_at is None:
        return True
    session.flush()
    if database_now(session) >= expires_at:
        session.rollback()
        return False
    return True


def claim_next(model: RunModel, *, run_id: UUID | None = None) -> ExecutionClaim | None:
    with SessionLocal.begin() as session:
        original_queue_time = AgentRun.created_at if model is AgentRun else EvaluationRun.started_at
        order = func.coalesce(model.execution_queued_at, original_queue_time)
        query = select(model).where(model.execution_managed.is_(True), model.status == "queued")
        if run_id is not None:
            query = query.where(model.id == run_id)
        row = cast(AgentRun | EvaluationRun | None, session.scalar(
            query.order_by(order, model.id).limit(1).with_for_update(skip_locked=True)
        ))
        if row is None:
            return None
        row.status = "running"
        row.execution_attempt += 1
        row.execution_started = False
        now = database_now(session)
        limit = settings.planning_deadline_seconds if model is AgentRun else settings.evaluation_deadline_seconds
        row.execution_queued_at = row.execution_queued_at or (row.created_at if isinstance(row, AgentRun) else row.started_at)
        row.execution_claimed_at = now
        row.execution_deadline_at = now + timedelta(seconds=limit)
        row.lease_expires_at = min(now + LEASE_DURATION, row.execution_deadline_at)
        row.execution_failure_kind = None
        return ExecutionClaim(model, row.id, row.execution_attempt,
                              row.trip_id if isinstance(row, AgentRun) else None, limit)


def renew(claim: ExecutionClaim) -> bool:
    model = claim.model
    with SessionLocal.begin() as session:
        row = cast(AgentRun | EvaluationRun | None, session.scalar(
            select(model).where(
                model.id == claim.run_id,
                model.status == "running",
                model.execution_attempt == claim.attempt,
                model.lease_expires_at > func.clock_timestamp(),
                (model.execution_deadline_at.is_(None) | (model.execution_deadline_at > func.clock_timestamp())),
            ).with_for_update(skip_locked=True)
        ))
        if row is None:
            return False
        lease = database_now(session) + LEASE_DURATION
        row.lease_expires_at = min(lease, row.execution_deadline_at) if row.execution_deadline_at else lease
        return True


def finish_interruption(
    session: Session, row: AgentRun | EvaluationRun, trip: Trip | None = None, *, reason: str = "lease_expired",
) -> None:
    """Keep existing results and accounting while releasing a lost execution."""
    row.lease_expires_at = None
    stamp = database_now(session)
    row.execution_failure_kind = reason
    if not row.execution_started and row.cancel_requested:
        row.status = "cancelled"
        message = "Execution cancelled before it began."
    elif not row.execution_started and row.execution_attempt < MAX_UNSTARTED_CLAIMS:
        row.status = "queued"
        row.recovery_status = "requeued"
        row.execution_queued_at = stamp
        row.execution_deadline_at = None
        message = "Recovered queued work that had not started."
    else:
        forced_cancel = reason == "forced_cancellation"
        row.status = "cancelled" if forced_cancel else "failed"
        row.recovery_status = "cancelled_without_checkpoint" if forced_cancel else "timed_out" if reason in TIMEOUTS else "interrupted"
        message = (
            "The worker was stopped after cancellation. Start a new run to try again." if forced_cancel
            else "The execution exceeded a time limit. Start a new run to try again." if reason in TIMEOUTS
            else INTERRUPTED
        )
        row.failure_reason = message
        if trip is not None and isinstance(row, AgentRun):
            if trip.current_revision == row.trip_revision and trip.status == "planning":
                trip.status = "planned" if trip.itinerary_json else "needs_attention"
    if row.status != "queued":
        row.finished_at = stamp
    if isinstance(row, AgentRun):
        session.add(AgentEvent(
            run_id=row.id, event_type=f"run.{row.status}", node="recovery", message=message,
            data_json={"status": row.status, "recovery_status": row.recovery_status,
                       "attempt": row.execution_attempt, "failure_kind": reason},
        ))


def mark_worker_exit(claim: ExecutionClaim, reason: str) -> bool:
    """Record physical worker exit once. False means a busy lock should be retried."""
    model = claim.model
    with SessionLocal.begin() as session:
        trip = None
        if claim.trip_id is not None:
            trip = session.get(Trip, claim.trip_id, with_for_update={"skip_locked": True})
            if trip is None and session.get(Trip, claim.trip_id) is not None:
                return False
        eligible = (model.id == claim.run_id, model.status == "running", model.execution_attempt == claim.attempt)
        row = cast(AgentRun | EvaluationRun | None, session.scalar(
            select(model).where(*eligible).with_for_update(skip_locked=True)
        ))
        if row is not None:
            finish_interruption(session, row, trip, reason=reason)
            return True
        return session.scalar(select(model.id).where(*eligible)) is None


def cancellation_requested(claim: ExecutionClaim) -> bool:
    model = claim.model
    with SessionLocal() as session:
        return bool(session.scalar(select(model.cancel_requested).where(
            model.id == claim.run_id, model.status == "running", model.execution_attempt == claim.attempt,
        )))


def reconcile_expired(model: RunModel) -> None:
    def expired():
        return (
            model.execution_managed.is_(True), model.status == "running",
            model.lease_expires_at <= func.clock_timestamp(),
        )

    with SessionLocal() as session:
        columns = (AgentRun.id, AgentRun.trip_id) if model is AgentRun else (EvaluationRun.id,)
        candidates = session.execute(select(*columns).where(*expired()).order_by(model.lease_expires_at).limit(32)).all()
    for candidate in candidates:
        with SessionLocal.begin() as session:
            trip = None
            if model is AgentRun:
                # Trip edits and runtime completion use the same lock order.
                trip = session.get(Trip, candidate[1], with_for_update={"skip_locked": True})
                if trip is None:
                    continue
            row = cast(AgentRun | EvaluationRun | None, session.scalar(
                select(model).where(model.id == candidate[0], *expired()).with_for_update(skip_locked=True)
            ))
            if row is not None:
                hard_deadline = row.execution_deadline_at is not None and row.execution_deadline_at <= database_now(session)
                finish_interruption(session, row, trip, reason="run_deadline" if hard_deadline else "lease_expired")
