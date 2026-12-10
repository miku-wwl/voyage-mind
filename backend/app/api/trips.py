from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.runs import _active_run, _run_response
from app.api.schemas import (
    TripPatch,
)
from app.config.settings import LIVE_MODEL_PROVIDERS, settings
from app.domain.schemas import TripCreate, TripRequest
from app.execution.lifecycle import database_now
from app.execution.signals import notify_queued
from app.persistence.db import get_db
from app.persistence.models import (
    AgentEvent,
    AgentRun,
    Trip,
    TripRevision,
)

router = APIRouter()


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


def _create_run(session: Session, trip: Trip) -> AgentRun:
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
        execution_managed=True,
        execution_queued_at=database_now(session),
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
    notify_queued()
    return run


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
    trip = session.get(Trip, trip_id, with_for_update=True)
    if not trip:
        raise HTTPException(404, detail="Trip not found")
    open_run = session.scalar(select(AgentRun.id).where(
        AgentRun.trip_id == trip_id,
        AgentRun.execution_managed.is_(True),
        (AgentRun.status.in_(("queued", "running")) | (AgentRun.reserved_cost_usd > 0)),
    ).limit(1))
    if open_run is not None:
        raise HTTPException(409, detail="Cancel or finish active planning and reconcile pending usage before deleting this trip.")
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
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    trip = session.get(Trip, trip_id, with_for_update=True)
    if not trip:
        raise HTTPException(404, detail="Trip not found")
    run = _active_run(session, trip) or _create_run(session, trip)
    return _run_response(run)


@router.post("/trips/{trip_id}/replan", status_code=202)
def replan_trip(
    trip_id: UUID,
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
    run = _create_run(session, trip)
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
