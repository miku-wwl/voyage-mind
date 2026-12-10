from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.agent.strategies import strategy_catalog
from app.api import evaluations, memory, operations, runs, trips, workspace
from app.api.evaluations import _evaluation_summary
from app.api.runs import TERMINAL_RUN_STATUSES, _run_response
from app.config.settings import live_provider_configuration_blockers, settings
from app.persistence.db import get_db
from app.persistence.models import (
    AgentEvent,
    AgentRun,
    EvaluationRun,
    SavedPlace,
    Trip,
)

router = APIRouter()

for domain in (trips, runs, workspace, evaluations, memory, operations):
    router.include_router(domain.router)


@router.get("/health")
def health(session: Session = Depends(get_db)) -> dict[str, str]:
    try:
        session.execute(text("SELECT 1"))
        return {"status": "healthy", "database": "postgresql"}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="PostgreSQL is unavailable") from exc


@router.get("/strategies")
def list_agent_strategies() -> list[dict[str, object]]:
    """Describe executable and planned strategies without implying live validation."""
    return strategy_catalog(settings)


@router.post("/research/dspy/runs", status_code=201)
def create_dspy_research_run(
    trip_id: UUID,
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a queued ledger anchor for DSPy; this endpoint never invokes a model."""
    if settings.model_provider not in {"DEEPSEEK_API", "OPENAI_COMPATIBLE", "LOCAL_MODEL"}:
        raise HTTPException(422, detail="DSPy requires a configured DeepSeek, OpenAI-compatible, or local provider.")
    blockers = live_provider_configuration_blockers(settings)
    if blockers:
        raise HTTPException(422, detail={"provider_blockers": blockers})
    trip = session.get(Trip, trip_id)
    if trip is None:
        raise HTTPException(404, detail="Trip not found")
    run = AgentRun(
        trip_id=trip.id,
        trip_revision=trip.current_revision,
        strategy="DSPY_GEPA_RESEARCH",
        model_provider=settings.model_provider,
        model_name=settings.model_name,
        model_budget_cap_usd=settings.max_cost_usd,
        budget_batch_id=settings.budget_batch_id,
        status="queued",
        tool_call_count=0,
        cancel_requested=False,
    )
    session.add(run)
    session.flush()
    session.add(
        AgentEvent(
            run_id=run.id,
            event_type="dspy.research.queued",
            node="api",
            message="DSPy research ledger run queued; no provider call has been made.",
            data_json={"trip_revision": trip.current_revision, "provider": settings.model_provider},
        )
    )
    session.commit()
    session.refresh(run)
    return _run_response(run)


@router.get("/overview")
def overview(session: Session = Depends(get_db)) -> dict[str, Any]:
    active_trips = session.scalar(
        select(func.count()).select_from(Trip).where(Trip.archived.is_(False), Trip.status != "planned")
    ) or 0
    completed_trips = session.scalar(
        select(func.count()).select_from(Trip).where(Trip.archived.is_(False), Trip.status == "planned")
    ) or 0
    saved_places = session.scalar(select(func.count()).select_from(SavedPlace)) or 0
    run_count = session.scalar(select(func.count()).select_from(AgentRun).where(AgentRun.status.in_(TERMINAL_RUN_STATUSES))) or 0
    completed_runs = session.scalar(select(func.count()).select_from(AgentRun).where(AgentRun.status == "completed")) or 0
    runs = session.scalars(select(AgentRun).order_by(AgentRun.created_at.desc()).limit(6)).all()
    evaluations = session.scalars(select(EvaluationRun).order_by(EvaluationRun.started_at.desc()).limit(5)).all()
    success_rate = round(completed_runs / run_count, 4) if run_count else None
    return {
        "active_trips": active_trips,
        "completed_trips": completed_trips,
        "saved_places": saved_places,
        "recent_agent_runs": [_run_response(run) for run in runs],
        "recent_evaluations": [_evaluation_summary(evaluation) for evaluation in evaluations],
        "planning_success_rate": success_rate,
        "model_provider": settings.model_provider,
        "data_mode": settings.data_mode,
    }
