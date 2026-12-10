from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config.settings import live_provider_configuration_blockers, settings
from app.execution.lifecycle import RunModel
from app.persistence.db import get_db
from app.persistence.models import AgentRun, EvaluationRun, ModelCallAttempt

router = APIRouter()


@router.get("/live")
def liveness() -> dict[str, str]:
    return {"status": "alive"}


def _worker_capacity(request: Request) -> dict[str, Any]:
    worker = getattr(request.app.state, "execution_worker", None)
    if worker is None:
        return {"state": "starting", "checkpoint_ready": False, "database_responsive": False}
    return worker.capacity()


@router.get("/ready")
def readiness(request: Request) -> JSONResponse:
    capacity = _worker_capacity(request)
    ready = capacity["state"] in {"ready", "running"} and capacity["checkpoint_ready"]
    return JSONResponse(
        {"status": "ready" if ready else "unavailable", **capacity},
        status_code=200 if ready else 503,
    )


def _queue_metrics(session: Session, model: RunModel) -> dict[str, int | float | None]:
    queued = model.status == "queued"
    queued_at = func.coalesce(
        model.execution_queued_at, AgentRun.created_at if model is AgentRun else EvaluationRun.started_at,
    )
    def average_ms(elapsed: Any) -> Any:
        return func.avg(func.extract("epoch", elapsed) * 1000)

    result = session.execute(select(
        func.count().filter(queued).label("queued"),
        func.extract("epoch", func.clock_timestamp() - func.min(queued_at).filter(queued)).label("oldest_queued_seconds"),
        func.count().filter(model.status == "running").label("running"),
        func.coalesce(func.sum(model.execution_attempt), 0).label("claims"),
        func.count().filter(model.status == "completed").label("completed"),
        func.count().filter(model.status == "failed").label("failed"),
        func.count().filter(model.status == "cancelled").label("cancelled"),
        func.count().filter(model.recovery_status == "interrupted").label("interrupted"),
        func.count().filter(model.recovery_status == "timed_out").label("timed_out"),
        func.count().filter(model.execution_failure_kind == "lease_expired").label("lease_expirations"),
        func.count().filter(model.recovery_status == "requeued").label("recovered"),
        average_ms(model.execution_claimed_at - queued_at).label("mean_queue_wait_ms"),
        average_ms(model.finished_at - model.execution_claimed_at).label("mean_claim_to_finish_ms"),
    ).where(model.execution_managed.is_(True))).mappings().one()
    return {key: (None if value is None else round(float(value), 3) if key.endswith(("_ms", "_seconds")) else int(value))
            for key, value in result.items()}


@router.get("/observability/runtime")
def runtime_metrics(request: Request, session: Session = Depends(get_db)) -> dict[str, Any]:
    capacity = _worker_capacity(request)
    if not capacity["database_responsive"]:
        raise HTTPException(503, detail="Runtime database is unavailable or still initializing.")
    planning = _queue_metrics(session, AgentRun)
    evaluation = _queue_metrics(session, EvaluationRun)
    for role in ("planning", "evaluation"):
        capacity[f"{role}_available"] = capacity[f"{role}_slots"] - capacity[f"{role}_active"]
    scope = ModelCallAttempt.status
    usage = session.execute(select(
        func.count().filter(scope == "UNKNOWN").label("unknown_attempts"),
        func.count().filter(ModelCallAttempt.failure_type.is_not(None)).label("attempts_with_failure_evidence"),
        func.coalesce(func.sum(ModelCallAttempt.reserved_cost_usd).filter(scope == "RESERVED"), 0).label("reserved_usd"),
        func.coalesce(func.sum(ModelCallAttempt.reserved_cost_usd).filter(scope == "UNKNOWN"), 0).label("unknown_hold_usd"),
        func.coalesce(func.sum(ModelCallAttempt.estimated_cost_usd), 0).label("recorded_token_estimate_usd"),
    )).mappings().one()
    return {
        "scope": "Current managed rows and recorded model attempts in this database. Slots and write rejections are local.",
        "worker": capacity,
        "planning": planning,
        "evaluation": evaluation,
        "usage": {key: float(value) if key.endswith("_usd") else int(value) for key, value in usage.items()},
        "provider": {
            "mode": settings.model_provider,
            "configuration": "blocked" if live_provider_configuration_blockers(settings) else "ready",
            "connectivity": "unprobed",
        },
    }
