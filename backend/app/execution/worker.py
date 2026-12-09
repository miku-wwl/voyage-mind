from __future__ import annotations

import logging
import time
from threading import Event, Thread

from sqlalchemy import select

from app.agent.budget import mark_model_call_unknown
from app.agent.runtime import initialize_checkpoint_store
from app.config.settings import settings
from app.evaluation.execution import run_evaluation_task
from app.execution.lifecycle import (
    ExecutionClaim,
    RunModel,
    bind_claim,
    claim_next,
    reconcile_expired,
    renew,
)
from app.execution.planning import run_agent_task
from app.persistence.db import SessionLocal
from app.persistence.models import AgentRun, EvaluationRun, ModelCallAttempt

log = logging.getLogger(__name__)
POLL_SECONDS = 0.25
HEARTBEAT_SECONDS = 4.0


def execute_claim(claim: ExecutionClaim) -> None:
    with bind_claim(claim):
        if claim.model is AgentRun:
            run_agent_task(str(claim.run_id), str(claim.trip_id))
        else:
            run_evaluation_task(str(claim.run_id))


def _process(claim: ExecutionClaim) -> None:
    try:
        execute_claim(claim)
    except Exception as exc:
        # Reconciliation owns the crashed job's state. Avoid logging provider
        # payloads or connection strings when an unhandled error occurs.
        log.warning("Execution attempt stopped (%s) for run %s", type(exc).__name__, claim.run_id)


def _hold_unconfirmed_usage() -> None:
    # Snapshot the reservations belonging to terminal runs. A run can be
    # resumed after this read, so expanding a run ID later would touch new work.
    with SessionLocal() as session:
        attempts = session.scalars(
            select(ModelCallAttempt.id).join(AgentRun, AgentRun.id == ModelCallAttempt.run_id).where(
                AgentRun.execution_managed.is_(True), AgentRun.status.not_in(("queued", "running")),
                ModelCallAttempt.status == "RESERVED",
            ).order_by(ModelCallAttempt.created_at, ModelCallAttempt.id).limit(32)
        ).all()
    for attempt_id in attempts:
        try:
            mark_model_call_unknown(attempt_id, "ExecutionEndedWithoutConfirmedUsage")
        except Exception as exc:
            log.warning("Terminal attempt %s retains its budget hold (%s)", attempt_id, type(exc).__name__)


class ExecutionWorker:
    """Bounded agent and offline evaluation slots per API process."""

    def __init__(self) -> None:
        self._stop = Event()
        self._worker = Thread(target=self._loop, name="voyagemind-dispatch", daemon=True)

    def start(self) -> None:
        self._worker.start()

    def close(self) -> None:
        self._stop.set()
        if self._worker.is_alive():
            self._worker.join(timeout=2)

    def _loop(self) -> None:
        slots: dict[RunModel, int] = {AgentRun: 2, EvaluationRun: 1}
        active: dict[RunModel, list[tuple[ExecutionClaim, Thread]]] = {model: [] for model in slots}
        next_heartbeat = 0.0
        checkpoint_ready = False
        while not self._stop.is_set():
            try:
                if not checkpoint_ready:
                    initialize_checkpoint_store(settings.database_connection_url)
                    checkpoint_ready = True
                now = time.monotonic()
                maintenance = now >= next_heartbeat
                for model in slots:
                    active[model] = [(claim, thread) for claim, thread in active[model] if thread.is_alive()]
                    if maintenance:
                        for running_claim, _ in active[model]:
                            renew(running_claim)
                        reconcile_expired(model)
                if maintenance:
                    _hold_unconfirmed_usage()
                    next_heartbeat = now + HEARTBEAT_SECONDS
                for model, limit in slots.items():
                    if len(active[model]) < limit and not self._stop.is_set():
                        new_claim = claim_next(model)
                        if new_claim is not None:
                            thread = Thread(target=_process, args=(new_claim,), name=f"voyagemind-{model.__tablename__}", daemon=True)
                            active[model].append((new_claim, thread))
                            thread.start()
            except Exception as exc:
                log.warning("Execution dispatcher will retry after a database error (%s)", type(exc).__name__)
                self._stop.wait(1)
            self._stop.wait(POLL_SECONDS)
