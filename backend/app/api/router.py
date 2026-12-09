from __future__ import annotations

import asyncio
import csv
import io
import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse, Response, StreamingResponse
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agent.strategies import strategy_catalog
from app.api.schemas import (
    EvaluationCompare,
    EvaluationCreate,
    PreferenceWrite,
    SavedPlaceCreate,
    SettingsWrite,
    TripPatch,
)
from app.api.services import run_agent_task, run_evaluation_task
from app.config.settings import LIVE_MODEL_PROVIDERS, live_provider_configuration_blockers, settings
from app.domain.schemas import SettingsOut, TripCreate, TripRequest
from app.evaluation.datasets import ALLOWED_DATASETS, load_dataset, select_evaluation_scenarios
from app.memory.context import ContextBudgetExceeded, build_context_preview
from app.memory.embeddings import EmbeddingModelUnavailable
from app.memory.evaluation import evaluate_memory_context_dataset
from app.memory.schemas import ContextPreviewRequest, MemoryCreate, MemoryType, MemoryUpdate
from app.persistence.db import SessionLocal, get_db
from app.persistence.models import (
    AgentEvent,
    AgentRun,
    EvaluationResult,
    EvaluationRun,
    MemoryRecord,
    ModelBudgetBatch,
    ModelCallAttempt,
    SavedPlace,
    ToolCallRecord,
    Trip,
    TripRevision,
    UserPreference,
)
from app.tools.simulated_environment import CITY_POINTS, city_place, normalize_city

router = APIRouter()
TERMINAL_RUN_STATUSES = {"completed", "failed", "cancelled", "awaiting_clarification"}


def _trip_response(trip: Trip) -> dict[str, Any]:
    return {
        "id": str(trip.id),
        "title": trip.title,
        "status": trip.status,
        "archived": trip.archived,
        "current_revision": trip.current_revision,
        "request": trip.request_json,
        "itinerary": trip.itinerary_json,
        "created_at": trip.created_at.isoformat(),
        "updated_at": trip.updated_at.isoformat(),
    }


def _memory_response(memory: MemoryRecord) -> dict[str, Any]:
    return {
        "id": str(memory.id),
        "memory_type": memory.memory_type,
        "key": memory.key,
        "value": memory.value_json,
        "confidence": float(memory.confidence),
        "provenance": memory.provenance,
        "user_confirmed": memory.user_confirmed,
        "enabled": memory.enabled,
        "source_ref": memory.source_ref,
        "tags": memory.tags_json,
        "expires_at": memory.expires_at.isoformat() if memory.expires_at else None,
        "created_at": memory.created_at.isoformat(),
        "updated_at": memory.updated_at.isoformat(),
    }


def _trip_title(request: TripRequest) -> str:
    if request.origin and request.destination:
        return f"{request.origin} → {request.destination}"[:200]
    return request.destination or request.goal[:200]


def _add_revision(session: Session, trip: Trip, request: TripRequest, reason: str) -> None:
    trip.current_revision += 1
    trip.request_json = request.model_dump(mode="json")
    trip.title = _trip_title(request)
    trip.status = "draft"
    trip.itinerary_json = None
    session.add(
        TripRevision(
            trip_id=trip.id,
            revision_number=trip.current_revision,
            request_json=trip.request_json,
            itinerary_json=None,
            reason=reason[:500],
        )
    )


def _active_run(session: Session, trip: Trip) -> AgentRun | None:
    return session.scalar(
        select(AgentRun)
        .where(
            AgentRun.trip_id == trip.id,
            AgentRun.trip_revision == trip.current_revision,
            AgentRun.status.in_(("queued", "running")),
        )
        .order_by(AgentRun.created_at.desc(), AgentRun.id)
        .limit(1)
    )


def _create_run(session: Session, trip: Trip, background_tasks: BackgroundTasks) -> AgentRun:
    trip_request = TripRequest.model_validate(trip.request_json)
    strategy: str = trip_request.planning_strategy
    if strategy == "SINGLE_AGENT_LANGGRAPH" and trip_request.reflection_rounds:
        strategy = "REFLECTION"
    run = AgentRun(
        trip_id=trip.id,
        trip_revision=trip.current_revision,
        strategy=strategy,
        model_provider=settings.model_provider,
        model_name=settings.model_name,
        model_budget_cap_usd=settings.max_cost_usd if settings.model_provider in LIVE_MODEL_PROVIDERS else Decimal("0"),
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
            event_type="run.queued",
            node="api",
            message="Run queued for the selected VoyageMind agent strategy.",
            data_json={"trip_revision": trip.current_revision, "strategy": strategy},
        )
    )
    session.commit()
    background_tasks.add_task(run_agent_task, str(run.id), str(trip.id))
    return run


def _run_response(run: AgentRun) -> dict[str, Any]:
    return {
        "id": str(run.id),
        "trip_id": str(run.trip_id),
        "trip_revision": run.trip_revision,
        "strategy": run.strategy,
        "model_provider": run.model_provider,
        "model_name": run.model_name,
        "status": run.status,
        "tool_call_count": run.tool_call_count,
        "latency_ms": run.latency_ms,
        "input_tokens": run.input_tokens,
        "output_tokens": run.output_tokens,
        "estimated_cost_usd": float(run.estimated_cost_usd) if run.estimated_cost_usd is not None else None,
        "model_budget_cap_usd": float(run.model_budget_cap_usd),
        "reserved_cost_usd": float(run.reserved_cost_usd),
        "unknown_cost_usd": float(run.unknown_cost_usd),
        "budget_batch_id": run.budget_batch_id,
        "budget_cap_exceeded": (
            Decimal(run.estimated_cost_usd or 0)
            + Decimal(run.reserved_cost_usd or 0)
            + Decimal(run.unknown_cost_usd or 0)
            > Decimal(run.model_budget_cap_usd)
        ),
        "cost_status": (
            "UNKNOWN" if run.unknown_cost_usd > 0 else
            "PENDING" if run.reserved_cost_usd > 0 else
            "ESTIMATED" if run.estimated_cost_usd is not None else
            "NOT_REPORTED"
        ),
        "validation": run.validation_json or [],
        "final_result": run.final_result_json,
        "failure_reason": run.failure_reason,
        "created_at": run.created_at.isoformat(),
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "fixture_mode": run.model_provider == "FIXTURE_MODEL",
    }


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


@router.get("/trips")
def list_trips(
    search: str | None = Query(default=None, max_length=200),
    status: str | None = Query(default=None, max_length=40),
    archived: bool = False,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    query = select(Trip).where(Trip.archived.is_(archived))
    if status:
        query = query.where(Trip.status == status)
    if search:
        query = query.where(Trip.title.ilike(f"%{search}%"))
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    trips = session.scalars(query.order_by(Trip.updated_at.desc()).limit(limit).offset(offset)).all()
    return {"items": [_trip_response(trip) for trip in trips], "total": total, "limit": limit, "offset": offset}


@router.post("/trips", status_code=201)
def create_trip(body: TripCreate, session: Session = Depends(get_db)) -> dict[str, Any]:
    request = TripRequest.model_validate(body.model_dump())
    trip = Trip(
        title=_trip_title(request),
        status="draft",
        archived=False,
        current_revision=1,
        request_json=request.model_dump(mode="json"),
    )
    session.add(trip)
    session.flush()
    session.add(
        TripRevision(
            trip_id=trip.id,
            revision_number=1,
            request_json=trip.request_json,
            reason="Initial trip request",
        )
    )
    session.commit()
    session.refresh(trip)
    return _trip_response(trip)


@router.get("/trips/{trip_id}")
def get_trip(trip_id: UUID, session: Session = Depends(get_db)) -> dict[str, Any]:
    trip = session.get(Trip, trip_id)
    if not trip:
        raise HTTPException(404, detail="Trip not found")
    return _trip_response(trip)


@router.patch("/trips/{trip_id}")
def patch_trip(trip_id: UUID, body: TripPatch, session: Session = Depends(get_db)) -> dict[str, Any]:
    trip = session.get(Trip, trip_id, with_for_update=True)
    if not trip:
        raise HTTPException(404, detail="Trip not found")
    updated = TripRequest.model_validate({**trip.request_json, **body.model_dump(exclude_unset=True)})
    _add_revision(session, trip, updated, "User updated trip constraints")
    session.commit()
    session.refresh(trip)
    return _trip_response(trip)


@router.delete("/trips/{trip_id}", status_code=204)
def delete_trip(trip_id: UUID, session: Session = Depends(get_db)) -> None:
    trip = session.get(Trip, trip_id)
    if not trip:
        raise HTTPException(404, detail="Trip not found")
    session.delete(trip)
    session.commit()


@router.post("/trips/{trip_id}/archive")
def archive_trip(trip_id: UUID, archived: bool = True, session: Session = Depends(get_db)) -> dict[str, Any]:
    trip = session.get(Trip, trip_id)
    if not trip:
        raise HTTPException(404, detail="Trip not found")
    trip.archived = archived
    trip.updated_at = datetime.now(timezone.utc)
    session.commit()
    session.refresh(trip)
    return _trip_response(trip)


@router.post("/trips/{trip_id}/plan", status_code=202)
def plan_trip(
    trip_id: UUID,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    trip = session.get(Trip, trip_id, with_for_update=True)
    if not trip:
        raise HTTPException(404, detail="Trip not found")
    run = _active_run(session, trip) or _create_run(session, trip, background_tasks)
    return _run_response(run)


@router.post("/trips/{trip_id}/replan", status_code=202)
def replan_trip(
    trip_id: UUID,
    background_tasks: BackgroundTasks,
    body: TripPatch | None = None,
    disruption: str | None = Query(default=None, max_length=500),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    trip = session.get(Trip, trip_id, with_for_update=True)
    if not trip:
        raise HTTPException(404, detail="Trip not found")
    patch = body.model_dump(exclude_unset=True) if body else {}
    request = TripRequest.model_validate({**trip.request_json, **patch})
    if disruption:
        request = request.model_copy(
            update={"additional_requirements": f"{request.additional_requirements}\nSimulated disruption: {disruption}".strip()}
        )
    _add_revision(session, trip, request, f"Replanning requested{': ' + disruption if disruption else ''}")
    run = _create_run(session, trip, background_tasks)
    return _run_response(run)


@router.get("/trips/{trip_id}/revisions")
def trip_revisions(trip_id: UUID, session: Session = Depends(get_db)) -> list[dict[str, Any]]:
    if not session.get(Trip, trip_id):
        raise HTTPException(404, detail="Trip not found")
    rows = session.scalars(
        select(TripRevision).where(TripRevision.trip_id == trip_id).order_by(TripRevision.revision_number.desc())
    ).all()
    return [
        {
            "id": str(row.id),
            "revision_number": row.revision_number,
            "request": row.request_json,
            "itinerary": row.itinerary_json,
            "reason": row.reason,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


@router.get("/runs")
def list_runs(
    status: str | None = None,
    trip_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    query = select(AgentRun)
    if status:
        query = query.where(AgentRun.status == status)
    if trip_id:
        query = query.where(AgentRun.trip_id == trip_id)
    rows = session.scalars(query.order_by(AgentRun.created_at.desc()).limit(limit)).all()
    return {"items": [_run_response(row) for row in rows]}


@router.get("/runs/{run_id}")
def get_run(run_id: UUID, session: Session = Depends(get_db)) -> dict[str, Any]:
    run = session.get(AgentRun, run_id)
    if not run:
        raise HTTPException(404, detail="Agent run not found")
    payload = _run_response(run)
    payload["tool_calls"] = [
        {
            "name": item.name,
            "arguments": item.arguments_json,
            "output_summary": item.output_summary,
            "status": item.status,
            "duration_ms": item.duration_ms,
            "data_mode": item.data_mode,
            "source": item.source_json,
            "created_at": item.created_at.isoformat(),
        }
        for item in session.scalars(select(ToolCallRecord).where(ToolCallRecord.run_id == run_id).order_by(ToolCallRecord.created_at)).all()
    ]
    payload["model_calls"] = [
        {
            "id": str(item.id),
            "kind": item.call_kind,
            "provider": item.provider,
            "model_name": item.model_name,
            "pricing_version": item.pricing_version,
            "status": item.status,
            "input_token_estimate": item.input_token_estimate,
            "output_token_limit": item.output_token_limit,
            "input_tokens": item.input_tokens,
            "output_tokens": item.output_tokens,
            "reserved_cost_usd": float(item.reserved_cost_usd),
            "estimated_cost_usd": float(item.estimated_cost_usd) if item.estimated_cost_usd is not None else None,
            "failure_type": item.failure_type,
            "created_at": item.created_at.isoformat(),
            "completed_at": item.completed_at.isoformat() if item.completed_at else None,
        }
        for item in session.scalars(
            select(ModelCallAttempt)
            .where(ModelCallAttempt.run_id == run_id)
            .order_by(ModelCallAttempt.created_at)
        ).all()
    ]
    return payload


@router.get("/runs/{run_id}/events")
async def stream_run_events(
    run_id: UUID,
    last_event_id_header: str | None = Header(default=None, alias="Last-Event-ID"),
    after: int = Query(default=0, ge=0),
) -> StreamingResponse:
    with SessionLocal() as session:
        if not session.get(AgentRun, run_id):
            raise HTTPException(404, detail="Agent run not found")
    try:
        cursor = max(after, int(last_event_id_header or 0))
    except ValueError:
        cursor = after

    async def event_stream():
        nonlocal cursor
        last_heartbeat = asyncio.get_running_loop().time()
        while True:
            with SessionLocal() as event_session:
                # A worker commits status and its terminal event together. Observe
                # status first so a later event query cannot miss that commit.
                run = event_session.get(AgentRun, run_id)
                terminal = run is None or run.status in TERMINAL_RUN_STATUSES
                rows = event_session.scalars(
                    select(AgentEvent)
                    .where(AgentEvent.run_id == run_id, AgentEvent.id > cursor)
                    .order_by(AgentEvent.id)
                    .limit(200)
                ).all()
            for row in rows:
                cursor = row.id
                data = {
                    "id": row.id,
                    "type": row.event_type,
                    "node": row.node,
                    "message": row.message,
                    "created_at": row.created_at.isoformat(),
                    "data": row.data_json,
                }
                yield f"id: {row.id}\nevent: {row.event_type}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"
            if terminal and not rows:
                break
            now = asyncio.get_running_loop().time()
            if now - last_heartbeat > 15:
                yield ": heartbeat\n\n"
                last_heartbeat = now
            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


@router.post("/runs/{run_id}/cancel", status_code=202)
def cancel_run(run_id: UUID, session: Session = Depends(get_db)) -> dict[str, Any]:
    run = session.get(AgentRun, run_id, with_for_update=True)
    if not run:
        raise HTTPException(404, detail="Agent run not found")
    if run.status != "running":
        raise HTTPException(409, detail=f"Run is {run.status}; only running runs can be cancelled")
    run.cancel_requested = True
    session.add(
        AgentEvent(run_id=run.id, event_type="cancel.requested", node="api", message="Cancellation requested.", data_json={})
    )
    session.commit()
    return _run_response(run)


@router.post("/runs/{run_id}/resume", status_code=202)
def resume_run(
    run_id: UUID,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    run = session.get(AgentRun, run_id)
    if not run:
        raise HTTPException(404, detail="Agent run not found")
    trip = session.get(Trip, run.trip_id, with_for_update=True)
    run = session.get(AgentRun, run_id, populate_existing=True)
    if not run:
        raise HTTPException(404, detail="Agent run not found")
    if run.status != "cancelled":
        raise HTTPException(409, detail="Only a cancelled checkpointed run can be resumed")
    if not trip or trip.current_revision != run.trip_revision:
        raise HTTPException(409, detail="Trip revision changed after this run was cancelled; start a new run instead")
    if _active_run(session, trip):
        raise HTTPException(409, detail="This trip revision already has an active run")
    run.cancel_requested = False
    run.status = "queued"
    run.finished_at = None
    session.add(
        AgentEvent(run_id=run.id, event_type="run.resuming", node="api", message="Resuming from the persisted LangGraph checkpoint.", data_json={})
    )
    session.commit()
    background_tasks.add_task(run_agent_task, str(run.id), str(run.trip_id), resume=True)
    return _run_response(run)


@router.get("/places")
def list_places(city: str | None = None, query: str | None = Query(default=None, max_length=100)) -> list[dict[str, Any]]:
    results = []
    for key, record in CITY_POINTS.items():
        item = city_place(key, record).model_dump(mode="json")
        if city and city.casefold() not in record["name"].casefold():
            continue
        if query and query.casefold() not in record["name"].casefold():
            continue
        results.append(item)
    return results


@router.post("/saved-places", status_code=201)
def save_place(body: SavedPlaceCreate, session: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        key, city = normalize_city(body.city)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    place = session.scalar(select(SavedPlace).where(SavedPlace.place_id == key))
    if place:
        place.tags = body.tags
        place.preference_type = body.preference_type
    else:
        place = SavedPlace(
            place_id=key,
            place_json=city_place(key, city).model_dump(mode="json"),
            tags=body.tags,
            preference_type=body.preference_type,
        )
        session.add(place)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, detail="Saved place already exists") from exc
    session.refresh(place)
    return _saved_place_response(place)


@router.get("/saved-places")
def list_saved_places(city: str | None = None, session: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = session.scalars(select(SavedPlace).order_by(SavedPlace.created_at.desc())).all()
    return [
        _saved_place_response(row)
        for row in rows
        if not city or city.casefold() in row.place_json.get("city", "").casefold()
    ]


@router.delete("/saved-places/{place_id}", status_code=204)
def delete_saved_place(place_id: UUID, session: Session = Depends(get_db)) -> None:
    row = session.get(SavedPlace, place_id)
    if not row:
        raise HTTPException(404, detail="Saved place not found")
    session.delete(row)
    session.commit()


@router.get("/preferences")
def list_preferences(session: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = session.scalars(select(UserPreference).order_by(UserPreference.key)).all()
    return [_preference_response(row) for row in rows]


@router.put("/preferences")
def write_preference(body: PreferenceWrite, session: Session = Depends(get_db)) -> dict[str, Any]:
    row = session.scalar(select(UserPreference).where(UserPreference.key == body.key))
    if row:
        row.value_json = body.value
        row.source_type = body.source_type
        row.active = body.active
    else:
        row = UserPreference(
            key=body.key,
            value_json=body.value,
            source_type=body.source_type,
            active=body.active,
        )
        session.add(row)
    session.commit()
    session.refresh(row)
    return _preference_response(row)


@router.delete("/preferences/{preference_id}", status_code=204)
def delete_preference(preference_id: UUID, session: Session = Depends(get_db)) -> None:
    row = session.get(UserPreference, preference_id)
    if not row:
        raise HTTPException(404, detail="Preference not found")
    session.delete(row)
    session.commit()


@router.get("/settings")
def get_settings(session: Session = Depends(get_db)) -> dict[str, Any]:
    currency = session.scalar(select(UserPreference.value_json).where(UserPreference.key == "default_currency"))
    live_model_blockers = live_provider_configuration_blockers(settings)
    live_configured = settings.model_provider in LIVE_MODEL_PROVIDERS and not live_model_blockers
    batch = session.get(ModelBudgetBatch, settings.budget_batch_id)
    effective_batch_cap = min(batch.cap_usd, settings.max_batch_cost_usd) if batch else settings.max_batch_cost_usd
    return SettingsOut(
        model_mode=settings.model_mode,
        agent_mode=settings.model_mode,
        model_provider=settings.model_provider,
        model_name=settings.model_name,
        live_model_ready=live_configured,
        live_model_blockers=live_model_blockers,
        data_mode=settings.data_mode,
        max_steps=settings.max_steps,
        max_tool_calls=settings.max_tool_calls,
        timeout_seconds=settings.timeout_seconds,
        max_output_tokens=settings.max_output_tokens,
        default_currency=currency or settings.default_currency,
        model_run_cost_cap_usd=settings.max_cost_usd,
        model_batch_cost_cap_usd=effective_batch_cap,
        model_batch_id=settings.budget_batch_id,
        model_batch_estimated_cost_usd=batch.estimated_cost_usd if batch else Decimal("0"),
        model_batch_reserved_cost_usd=batch.reserved_cost_usd if batch else Decimal("0"),
        model_batch_unknown_cost_usd=batch.unknown_cost_usd if batch else Decimal("0"),
        model_pricing_version=settings.model_pricing_version,
        model_pricing_configured=bool(
            settings.model_input_usd_per_million_tokens is not None
            and settings.model_output_usd_per_million_tokens is not None
            and settings.model_pricing_version
        ),
        confirmed_billing_usd=None,
    ).model_dump(mode="json")


@router.put("/settings")
def update_settings(body: SettingsWrite, session: Session = Depends(get_db)) -> dict[str, Any]:
    preference = PreferenceWrite(key="default_currency", value=body.default_currency, source_type="EXPLICIT_USER_PREFERENCE")
    return write_preference(preference, session)


@router.get("/evaluations")
def list_evaluations(limit: int = Query(default=50, ge=1, le=100), session: Session = Depends(get_db)) -> dict[str, Any]:
    rows = session.scalars(select(EvaluationRun).order_by(EvaluationRun.started_at.desc()).limit(limit)).all()
    return {"items": [_evaluation_summary(row) for row in rows]}


@router.post("/evaluations", status_code=202)
def create_evaluation(
    body: EvaluationCreate,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    if body.dataset_version not in ALLOWED_DATASETS:
        raise HTTPException(404, detail="Evaluation dataset version is not available")
    configuration = body.configuration
    if configuration.model_mode == "LIVE_MODEL":
        raise HTTPException(409, detail="PENDING_AUTHORIZATION: live-model evaluation requires a separately authorized API budget.")
    if configuration.tool_mode == "LIVE_READ_ONLY_DATA":
        raise HTTPException(409, detail="Live travel tools are evaluated separately and cannot be merged into planning runs.")
    if body.strategy == "LANGGRAPH_FIXTURE_AGENT":
        if configuration.model_identifier != "fixture-nz-travel-v1":
            raise HTTPException(422, detail="This evaluation currently supports fixture-nz-travel-v1 only.")
        if configuration.prompt_version != "voyagemind-single-agent-v1":
            raise HTTPException(422, detail="The selected prompt version is not implemented by this strategy.")
    try:
        dataset = load_dataset(body.dataset_version)
    except ValueError as exc:
        raise HTTPException(404, detail="Evaluation dataset version is not available") from exc
    selected = configuration.selected_split
    try:
        select_evaluation_scenarios(dataset, selected)
    except ValueError as exc:
        if "HELD_OUT_TEST is sealed" in str(exc):
            raise HTTPException(409, detail=str(exc)) from exc
        raise HTTPException(422, detail=str(exc)) from exc
    source_git_sha = os.environ.get("VOYAGEMIND_SOURCE_GIT_SHA") or os.environ.get("GITHUB_SHA") or "NOT_RECORDED"
    evaluation = EvaluationRun(
        dataset_version=body.dataset_version,
        strategy=body.strategy,
        manifest_json={
            "configuration": configuration.model_dump(mode="json"),
            "source_git_sha": source_git_sha,
            "status": "QUEUED",
            "budget_scope": "offline fixture/deterministic run; no live model or travel provider",
        },
        status="running",
    )
    session.add(evaluation)
    session.commit()
    session.refresh(evaluation)
    background_tasks.add_task(run_evaluation_task, str(evaluation.id))
    return _evaluation_summary(evaluation)


@router.get("/evaluations/{evaluation_run_id}")
def get_evaluation(evaluation_run_id: UUID, session: Session = Depends(get_db)) -> dict[str, Any]:
    evaluation = session.get(EvaluationRun, evaluation_run_id)
    if not evaluation:
        raise HTTPException(404, detail="Evaluation run not found")
    results = session.scalars(
        select(EvaluationResult).where(EvaluationResult.evaluation_run_id == evaluation_run_id).order_by(EvaluationResult.scenario_id)
    ).all()
    payload = _evaluation_summary(evaluation)
    payload["results"] = [
        {
            "id": str(row.id),
            "scenario_id": row.scenario_id,
            "success": row.success,
            "metrics": row.metrics_json,
            "failure_details": row.failure_details,
            "latency_ms": row.latency_ms,
        }
        for row in results
    ]
    return payload


@router.get("/evaluations/{evaluation_run_id}/export.json")
def export_evaluation_json(evaluation_run_id: UUID, session: Session = Depends(get_db)) -> JSONResponse:
    evaluation = session.get(EvaluationRun, evaluation_run_id)
    if not evaluation:
        raise HTTPException(404, detail="Evaluation run not found")
    rows = session.scalars(
        select(EvaluationResult)
        .where(EvaluationResult.evaluation_run_id == evaluation_run_id)
        .order_by(EvaluationResult.scenario_id)
    ).all()
    payload = _evaluation_summary(evaluation)
    payload["results"] = [
        {
            "id": str(row.id),
            "scenario_id": row.scenario_id,
            "success": row.success,
            "metrics": row.metrics_json,
            "failure_details": row.failure_details,
            "latency_ms": row.latency_ms,
        }
        for row in rows
    ]
    return JSONResponse(
        payload,
        headers={"Content-Disposition": f'attachment; filename="evaluation-{evaluation_run_id}.json"'},
    )


@router.get("/evaluations/{evaluation_run_id}/export.csv")
def export_evaluation_csv(evaluation_run_id: UUID, session: Session = Depends(get_db)) -> Response:
    evaluation = session.get(EvaluationRun, evaluation_run_id)
    if not evaluation:
        raise HTTPException(404, detail="Evaluation run not found")
    rows = session.scalars(
        select(EvaluationResult)
        .where(EvaluationResult.evaluation_run_id == evaluation_run_id)
        .order_by(EvaluationResult.scenario_id)
    ).all()
    summary = evaluation.summary_json or {}
    stream = io.StringIO(newline="")
    fields = (
        "run_id",
        "dataset_version",
        "dataset_sha256",
        "source_git_sha",
        "strategy",
        "scenario_id",
        "success",
        "latency_ms",
        "failure_category",
        "metrics_json",
        "failure_details_json",
    )
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {
                "run_id": str(evaluation.id),
                "dataset_version": evaluation.dataset_version,
                "dataset_sha256": summary.get("dataset_sha256", ""),
                "source_git_sha": summary.get("source_git_sha", ""),
                "strategy": evaluation.strategy,
                "scenario_id": row.scenario_id,
                "success": row.success,
                "latency_ms": row.latency_ms,
                "failure_category": row.metrics_json.get("failure_category", ""),
                "metrics_json": json.dumps(row.metrics_json, ensure_ascii=False, sort_keys=True),
                "failure_details_json": json.dumps(row.failure_details, ensure_ascii=False),
            }
        )
    return Response(
        stream.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="evaluation-{evaluation_run_id}.csv"'},
    )


@router.post("/evaluations/compare")
def compare_evaluations(body: EvaluationCompare, session: Session = Depends(get_db)) -> dict[str, Any]:
    runs = session.scalars(select(EvaluationRun).where(EvaluationRun.id.in_(body.run_ids))).all()
    by_id = {row.id: row for row in runs}
    if len(by_id) != len(body.run_ids):
        raise HTTPException(404, detail="One or more evaluation runs were not found")
    ordered = [by_id[run_id] for run_id in body.run_ids]
    if any(row.status != "completed" for row in ordered):
        raise HTTPException(409, detail="All compared evaluation runs must be completed")
    dataset_versions = {row.dataset_version for row in ordered}
    dataset_hashes = {(row.summary_json or {}).get("dataset_sha256") for row in ordered}
    if len(dataset_versions) != 1 or len(dataset_hashes) != 1:
        raise HTTPException(422, detail="Compared runs must use the same dataset version and content hash")
    results_by_run: dict[UUID, dict[str, bool]] = {}
    total_rows_by_run: dict[UUID, int] = {}
    for run in ordered:
        rows = session.scalars(
            select(EvaluationResult).where(EvaluationResult.evaluation_run_id == run.id)
        ).all()
        total_rows_by_run[run.id] = len(rows)
        results_by_run[run.id] = {
            row.scenario_id: row.success
            for row in rows
            if row.metrics_json.get(
                "scorable_offline",
                row.metrics_json.get("research_status", "SCORABLE_OFFLINE") == "SCORABLE_OFFLINE",
            )
        }
    scenario_ids = set(results_by_run[ordered[0].id])
    if not scenario_ids or any(set(results_by_run[row.id]) != scenario_ids for row in ordered[1:]):
        raise HTTPException(422, detail="Compared runs must contain the same non-empty scorable scenario set")
    baseline = ordered[0]
    baseline_results = results_by_run[baseline.id]
    comparisons = []
    for candidate in ordered[1:]:
        candidate_results = results_by_run[candidate.id]
        improved = sum(not baseline_results[scenario_id] and candidate_results[scenario_id] for scenario_id in scenario_ids)
        regressed = sum(baseline_results[scenario_id] and not candidate_results[scenario_id] for scenario_id in scenario_ids)
        comparisons.append(
            {
                "baseline_run_id": str(baseline.id),
                "candidate_run_id": str(candidate.id),
                "baseline_strategy": baseline.strategy,
                "candidate_strategy": candidate.strategy,
                "scenario_count": len(scenario_ids),
                "total_scenario_count": total_rows_by_run[baseline.id],
                "scored_scenario_count": len(scenario_ids),
                "baseline_task_success_rate": round(sum(baseline_results.values()) / len(scenario_ids), 4),
                "candidate_task_success_rate": round(sum(candidate_results.values()) / len(scenario_ids), 4),
                "task_success_rate_delta": round((sum(candidate_results.values()) - sum(baseline_results.values())) / len(scenario_ids), 4),
                "paired_improvements": improved,
                "paired_regressions": regressed,
                "paired_ties": len(scenario_ids) - improved - regressed,
            }
        )
    return {
        "dataset_version": ordered[0].dataset_version,
        "dataset_sha256": next(iter(dataset_hashes)),
        "comparison_type": "DESCRIPTIVE_PAIRED_SCENARIO_COMPARISON",
        "statistical_significance": "NOT_COMPUTED",
        "scenario_count": len(scenario_ids),
        "scored_scenario_count": len(scenario_ids),
        "runs": [
            {
                "id": str(row.id),
                "strategy": row.strategy,
                "summary": row.summary_json,
                "configuration": (row.manifest_json or {}).get("configuration", {}),
            }
            for row in ordered
        ],
        "comparisons_to_first_run": comparisons,
    }


def _saved_place_response(row: SavedPlace) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "place_id": row.place_id,
        "place": row.place_json,
        "tags": row.tags,
        "preference_type": row.preference_type,
        "created_at": row.created_at.isoformat(),
    }


def _preference_response(row: UserPreference) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "key": row.key,
        "value": row.value_json,
        "source_type": row.source_type,
        "active": row.active,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


def _evaluation_summary(row: EvaluationRun) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "dataset_version": row.dataset_version,
        "strategy": row.strategy,
        "status": row.status,
        "manifest": row.manifest_json,
        "summary": row.summary_json,
        "failure_reason": row.failure_reason,
        "started_at": row.started_at.isoformat(),
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }


@router.get("/memory/entries")
def list_memory_entries(
    memory_type: MemoryType | None = None,
    include_disabled: bool = True,
    session: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    statement = select(MemoryRecord)
    if memory_type:
        statement = statement.where(MemoryRecord.memory_type == memory_type)
    if not include_disabled:
        statement = statement.where(MemoryRecord.enabled.is_(True))
    rows = session.scalars(statement.order_by(MemoryRecord.updated_at.desc())).all()
    return [_memory_response(row) for row in rows]


@router.get("/memory/entries/{memory_id}")
def get_memory_entry(memory_id: UUID, session: Session = Depends(get_db)) -> dict[str, Any]:
    memory = session.get(MemoryRecord, memory_id)
    if not memory:
        raise HTTPException(404, detail="Memory entry not found")
    return _memory_response(memory)


@router.post("/memory/entries", status_code=201)
def create_memory_entry(body: MemoryCreate, session: Session = Depends(get_db)) -> dict[str, Any]:
    memory = MemoryRecord(
        memory_type=body.memory_type,
        key=body.key.strip(),
        value_json=body.value,
        confidence=Decimal(str(body.confidence)),
        provenance=body.provenance,
        user_confirmed=body.user_confirmed,
        enabled=body.enabled,
        source_ref=body.source_ref,
        tags_json=body.tags,
        expires_at=body.expires_at,
    )
    session.add(memory)
    session.commit()
    session.refresh(memory)
    return _memory_response(memory)


@router.patch("/memory/entries/{memory_id}")
def update_memory_entry(
    memory_id: UUID,
    body: MemoryUpdate,
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    memory = session.get(MemoryRecord, memory_id)
    if not memory:
        raise HTTPException(404, detail="Memory entry not found")
    update = body.model_dump(exclude_unset=True)
    attribute_names = {
        "memory_type": "memory_type",
        "key": "key",
        "value": "value_json",
        "confidence": "confidence",
        "provenance": "provenance",
        "user_confirmed": "user_confirmed",
        "enabled": "enabled",
        "source_ref": "source_ref",
        "tags": "tags_json",
        "expires_at": "expires_at",
    }
    for field, value in update.items():
        if value is None and field not in {"value", "source_ref", "expires_at", "tags"}:
            continue
        if field == "tags" and value is None:
            value = []
        if field == "confidence" and value is not None:
            value = Decimal(str(value))
        setattr(memory, attribute_names[field], value)
    session.commit()
    session.refresh(memory)
    return _memory_response(memory)


@router.delete("/memory/entries/{memory_id}", status_code=204)
def delete_memory_entry(memory_id: UUID, session: Session = Depends(get_db)) -> None:
    memory = session.get(MemoryRecord, memory_id)
    if not memory:
        raise HTTPException(404, detail="Memory entry not found")
    session.delete(memory)
    session.commit()


@router.post("/memory/context-preview")
def preview_memory_context(
    body: ContextPreviewRequest,
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = session.scalars(select(MemoryRecord)).all()
    records = [_memory_response(row) for row in rows]
    try:
        return build_context_preview(body, records)
    except ContextBudgetExceeded as exc:
        raise HTTPException(
            422,
            detail={"message": str(exc), "estimated_tokens": exc.estimated_tokens, "token_budget": exc.token_budget},
        ) from exc
    except EmbeddingModelUnavailable as exc:
        raise HTTPException(503, detail=str(exc)) from exc


@router.post("/memory/evaluate")
def evaluate_memory_context() -> dict[str, Any]:
    return evaluate_memory_context_dataset()
