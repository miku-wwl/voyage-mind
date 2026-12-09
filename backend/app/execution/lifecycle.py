from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TypeVar, cast
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.persistence.db import SessionLocal
from app.persistence.models import AgentEvent, AgentRun, EvaluationRun, Trip

Run = TypeVar("Run", AgentRun, EvaluationRun)
RunModel = type[AgentRun] | type[EvaluationRun]
LEASE_DURATION = timedelta(seconds=30)
MAX_UNSTARTED_CLAIMS = 2
INTERRUPTED = "The execution worker was interrupted. Start a new run to try again."


@dataclass(frozen=True)
class ExecutionClaim:
    model: RunModel
    run_id: UUID
    attempt: int
    trip_id: UUID | None = None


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


def owns_execution(session: Session, row: AgentRun | EvaluationRun) -> bool:
    if not row.execution_managed:
        return True
    claim = _claim.get()
    return bool(
        claim is not None
        and claim.model is type(row)
        and claim.run_id == row.id
        and claim.attempt == row.execution_attempt
        and row.status == "running"
        and row.lease_expires_at is not None
        and row.lease_expires_at > database_now(session)
    )


def lock_execution(session: Session, model: type[Run], run_id: UUID) -> Run | None:
    row = session.get(model, run_id, with_for_update=True, populate_existing=True)
    return row if row is not None and owns_execution(session, row) else None


def claim_next(model: RunModel, *, run_id: UUID | None = None) -> ExecutionClaim | None:
    with SessionLocal.begin() as session:
        order = AgentRun.created_at if model is AgentRun else EvaluationRun.started_at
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
        row.lease_expires_at = database_now(session) + LEASE_DURATION
        return ExecutionClaim(model, row.id, row.execution_attempt, row.trip_id if isinstance(row, AgentRun) else None)


def renew(claim: ExecutionClaim) -> bool:
    model = claim.model
    with SessionLocal.begin() as session:
        row = cast(AgentRun | EvaluationRun | None, session.scalar(
            select(model).where(
                model.id == claim.run_id,
                model.status == "running",
                model.execution_attempt == claim.attempt,
                model.lease_expires_at > func.clock_timestamp(),
            ).with_for_update(skip_locked=True)
        ))
        if row is None:
            return False
        row.lease_expires_at = database_now(session) + LEASE_DURATION
        return True


def finish_interruption(session: Session, row: AgentRun | EvaluationRun, trip: Trip | None = None) -> None:
    """Keep existing results and accounting while releasing a lost execution."""
    row.lease_expires_at = None
    if not row.execution_started and row.cancel_requested:
        row.status = "cancelled"
        message = "Execution cancelled before it began."
    elif not row.execution_started and row.execution_attempt < MAX_UNSTARTED_CLAIMS:
        row.status = "queued"
        row.recovery_status = "requeued"
        message = "Recovered queued work that had not started."
    else:
        row.status = "failed"
        row.recovery_status = "interrupted"
        row.failure_reason = INTERRUPTED
        message = INTERRUPTED
        if trip is not None and isinstance(row, AgentRun):
            if trip.current_revision == row.trip_revision and trip.status == "planning":
                trip.status = "planned" if trip.itinerary_json else "needs_attention"
    if row.status != "queued":
        row.finished_at = database_now(session)
    if isinstance(row, AgentRun):
        session.add(AgentEvent(
            run_id=row.id, event_type=f"run.{row.status}", node="recovery", message=message,
            data_json={"status": row.status, "recovery_status": row.recovery_status, "attempt": row.execution_attempt},
        ))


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
                finish_interruption(session, row, trip)
