from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as DatabaseTimeout
from sqlalchemy.orm import Session

from app.execution.lifecycle import database_now
from app.execution.signals import listen_for_events, notify_queued, wait_for_events
from app.persistence.db import SessionLocal, get_db
from app.persistence.models import (
    AgentEvent,
    AgentRun,
    ModelCallAttempt,
    ToolCallRecord,
    Trip,
)

router = APIRouter()
TERMINAL_RUN_STATUSES = {"completed", "failed", "cancelled", "awaiting_clarification"}


def _active_run(session: Session, trip: Trip) -> AgentRun | None:
    return session.scalar(
        select(AgentRun)
        .where(
            AgentRun.trip_id == trip.id,
            AgentRun.trip_revision == trip.current_revision,
            AgentRun.execution_managed.is_(True),
            AgentRun.status.in_(("queued", "running")),
        )
        .order_by(AgentRun.created_at.desc(), AgentRun.id)
        .limit(1)
    )


def _run_response(run: AgentRun) -> dict[str, Any]:
    return {
        "id": str(run.id),
        "trip_id": str(run.trip_id),
        "trip_revision": run.trip_revision,
        "strategy": run.strategy,
        "model_provider": run.model_provider,
        "model_name": run.model_name,
        "status": run.status,
        "execution_managed": run.execution_managed,
        "execution_attempt": run.execution_attempt,
        "execution_started": run.execution_started,
        "recovery_status": run.recovery_status,
        "execution_failure_kind": run.execution_failure_kind,
        "execution_queued_at": run.execution_queued_at.isoformat() if run.execution_queued_at else None,
        "execution_claimed_at": run.execution_claimed_at.isoformat() if run.execution_claimed_at else None,
        "execution_deadline_at": run.execution_deadline_at.isoformat() if run.execution_deadline_at else None,
        "cancel_requested": run.cancel_requested,
        "can_resume": run.status == "cancelled" and run.recovery_status != "cancelled_without_checkpoint" and (
            run.execution_started or run.resume_pending or (not run.execution_managed and run.started_at is not None)
        ),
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
    def check_run() -> None:
        with SessionLocal() as session:
            if not session.get(AgentRun, run_id):
                raise HTTPException(404, detail="Agent run not found")

    await asyncio.to_thread(check_run)
    try:
        cursor = max(after, int(last_event_id_header or 0))
    except ValueError:
        cursor = after

    batch_size = 200

    def fetch_events(after_id: int) -> tuple[bool, list[AgentEvent]]:
        with SessionLocal() as event_session:
            # A worker commits status and its terminal event together. Read the
            # status first to avoid exiting before that event is visible.
            status = event_session.scalar(select(AgentRun.status).where(AgentRun.id == run_id))
            terminal = status is None or status in TERMINAL_RUN_STATUSES
            rows = event_session.scalars(
                select(AgentEvent)
                .where(AgentEvent.run_id == run_id, AgentEvent.id > after_id)
                .order_by(AgentEvent.id)
                .limit(batch_size)
            ).all()
            return terminal, list(rows)

    async def event_stream():
        nonlocal cursor
        last_heartbeat = asyncio.get_running_loop().time()
        while True:
            notification = listen_for_events()
            try:
                terminal, rows = await asyncio.to_thread(fetch_events, cursor)
            except (OperationalError, DatabaseTimeout):
                # Keep the cursor. EventSource can also reconnect using its last ID.
                terminal, rows = False, []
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
            if terminal and len(rows) < batch_size:
                break
            if len(rows) == batch_size:
                continue
            now = asyncio.get_running_loop().time()
            if now - last_heartbeat > 15:
                yield ": heartbeat\n\n"
                last_heartbeat = now
            await wait_for_events(notification, 0.5)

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
    if run.status == "queued" and run.execution_managed:
        run.cancel_requested = True
        run.status = "cancelled"
        run.finished_at = datetime.now(timezone.utc)
        session.add(AgentEvent(
            run_id=run_id, event_type="run.finished", node="api",
            message="Run cancelled before it began.", data_json={"status": run.status},
        ))
        session.commit()
        notify_queued()
        return _run_response(run)
    if run.status != "running":
        raise HTTPException(409, detail=f"Run is {run.status}; only active runs can be cancelled")
    if run.cancel_requested:
        return _run_response(run)
    run.cancel_requested = True
    session.add(
        AgentEvent(run_id=run.id, event_type="cancel.requested", node="api", message="Cancellation requested.", data_json={})
    )
    session.commit()
    notify_queued()
    return _run_response(run)


@router.post("/runs/{run_id}/resume", status_code=202)
def resume_run(
    run_id: UUID,
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    run = session.get(AgentRun, run_id)
    if not run:
        raise HTTPException(404, detail="Agent run not found")
    trip = session.get(Trip, run.trip_id, with_for_update=True)
    run = session.get(AgentRun, run_id, with_for_update=True, populate_existing=True)
    if not run:
        raise HTTPException(404, detail="Agent run not found")
    if run.status != "cancelled":
        raise HTTPException(409, detail="Only a cancelled checkpointed run can be resumed")
    if run.recovery_status == "cancelled_without_checkpoint":
        raise HTTPException(409, detail="Forced cancellation cannot be resumed; start a new run instead")
    if not trip or trip.current_revision != run.trip_revision:
        raise HTTPException(409, detail="Trip revision changed after this run was cancelled; start a new run instead")
    if not run.execution_managed:
        api_event = session.scalar(select(AgentEvent.id).where(
            AgentEvent.run_id == run_id, AgentEvent.node == "api", AgentEvent.event_type == "run.queued",
        ).limit(1))
        if api_event is None or run.started_at is None:
            raise HTTPException(409, detail="No product checkpoint can be resumed for this run")
        run.execution_managed = True
    elif not run.execution_started and not run.resume_pending:
        raise HTTPException(409, detail="Run was cancelled before execution; start a new run instead")
    if _active_run(session, trip):
        raise HTTPException(409, detail="This trip revision already has an active run")
    run.cancel_requested = False
    run.status = "queued"
    run.resume_pending = True
    run.execution_started = False
    run.execution_queued_at = database_now(session)
    run.execution_claimed_at = None
    run.execution_deadline_at = None
    run.execution_failure_kind = None
    run.recovery_status = None
    run.finished_at = None
    session.add(
        AgentEvent(run_id=run.id, event_type="run.resuming", node="api", message="Resuming from the persisted LangGraph checkpoint.", data_json={})
    )
    session.commit()
    notify_queued()
    return _run_response(run)
