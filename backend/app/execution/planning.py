from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from sqlalchemy import select

from app.agent.budget import mark_reserved_calls_unknown
from app.agent.multi_agent import MULTI_AGENT_PATTERNS, run_multi_agent_pattern
from app.agent.runtime import _checkpoint_dsn, run_graph, setup_checkpointer
from app.config.settings import LIVE_MODEL_PROVIDERS, settings
from app.domain.schemas import LivePlanningObservation, TripRequest
from app.execution.boundaries import operation_limit
from app.execution.checkpoints import product_checkpointer
from app.execution.lifecycle import (
    finish_interruption,
    flush_before_expiry,
    held_until,
    lock_execution,
    owns_execution,
)
from app.persistence.db import SessionLocal
from app.persistence.models import (
    AgentEvent,
    AgentRun,
    ToolCallRecord,
    Trip,
    TripRevision,
)
from app.planning.live_observations import (
    apply_selected_route_geometry,
    as_agent_observations,
    collect_live_planning_observations,
    normalize_solver_observation_freshness,
    selected_route_geometry_locations,
)
from app.planning.optimizer import (
    SolverConfiguration as PlannerSolverConfiguration,
)
from app.tools.providers import get_travel_providers


def append_event(
    run_id: UUID,
    event_type: str,
    node: str,
    message: str,
    data: dict[str, Any] | None = None,
) -> None:
    event_data = data or {}
    with SessionLocal() as session:
        if lock_execution(session, AgentRun, run_id) is None:
            return
        session.add(
            AgentEvent(
                run_id=run_id,
                event_type=event_type,
                node=node,
                message=message[:1000],
                data_json=event_data,
            )
        )
        if event_type == "tool.call":
            session.add(
                ToolCallRecord(
                    run_id=run_id,
                    name=event_data.get("name", "unknown"),
                    arguments_json=event_data.get("arguments", {}),
                    output_summary=event_data.get("output_summary", "")[:2000],
                    status=event_data.get("status", "failed"),
                    duration_ms=max(0, int(event_data.get("duration_ms", 0))),
                    data_mode=event_data.get("data_mode", "SIMULATED_DATA"),
                    source_json=event_data.get("source", {}),
                )
            )
        session.commit()


def _persist_external_observations(run_id: UUID, observations: list[dict[str, Any]]) -> None:
    with SessionLocal() as session:
        run = lock_execution(session, AgentRun, run_id)
        if run is None:
            return
        result = dict(run.final_result_json or {})
        result["external_observations"] = observations
        run.final_result_json = result
        session.commit()


def _enrich_selected_route_geometry(
    run_id: UUID,
    request: TripRequest,
    itinerary: dict[str, Any],
    observations: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Fetch one bounded map geometry for a route sequence already selected by OR-Tools."""
    geometry_scope = "selected_itinerary_road_geometry"
    existing_index = next(
        (
            index
            for index, item in enumerate(observations)
            if isinstance(item, dict)
            and isinstance(item.get("subject"), dict)
            and item["subject"].get("scope") == geometry_scope
        ),
        None,
    )
    if existing_index is not None:
        existing = observations[existing_index]
        provider_observation = existing.get("observation")
        if isinstance(provider_observation, dict):
            applied, reason = apply_selected_route_geometry(
                itinerary, request, provider_observation
            )
            if not applied and existing.get("status") == "succeeded":
                existing["note"] = (
                    f"{existing.get('note') or ''} {reason} The saved geometry was not reapplied after the selected itinerary changed; the request was not repeated."
                ).strip()
        else:
            existing["note"] = (
                f"{existing.get('note') or ''} A prior geometry request attempt has no persisted response; retry is suppressed by the one-request protocol."
            ).strip()
        return observations

    locations, skip_reason = selected_route_geometry_locations(request, itinerary)
    subject = {
        "scope": geometry_scope,
        "city_ids": ",".join(location[0] for location in locations) if locations else "",
    }
    if not locations:
        observations.append(
            {
                "purpose": "route",
                "subject": subject,
                "status": "skipped",
                "observation": None,
                "note": skip_reason,
                "solver_effect": "ADVISORY_ONLY",
            }
        )
        _persist_external_observations(run_id, observations)
        append_event(
            run_id,
            "planning.route_geometry",
            "map_evidence",
            "Selected route geometry was not requested because the route is not eligible for a bounded live overlay.",
            {"status": "skipped", "reason": skip_reason},
        )
        return observations

    marker = {
        "purpose": "route",
        "subject": subject,
        "status": "unavailable",
        "observation": None,
        "note": "One non-retryable OSRM selected-route geometry attempt was recorded before dispatch.",
        "solver_effect": "ADVISORY_ONLY",
    }
    observations.append(marker)
    _persist_external_observations(run_id, observations)
    append_event(
        run_id,
        "planning.route_geometry_requested",
        "map_evidence",
        "One selected-route geometry request is starting after deterministic route selection.",
        {"city_ids": [location[0] for location in locations], "max_waypoints": 12},
    )

    started = time.perf_counter()
    try:
        provider = get_travel_providers().route_path(locations)
        provider_payload = provider.model_dump(mode="json")
        provider_payload["request_duration_ms"] = max(
            0, int((time.perf_counter() - started) * 1000)
        )
        status = "succeeded" if provider.availability == "AVAILABLE" else "unavailable"
        applied, reason = apply_selected_route_geometry(
            itinerary, request, provider_payload
        )
        if applied:
            note = reason
        elif provider.availability != "AVAILABLE":
            note = "The OSRM geometry request was unavailable; the map retains its explicitly illustrative line."
        else:
            note = f"The provider response was recorded, but the map retains its illustrative line. {reason}"
    except Exception as exc:
        provider_payload = None
        status = "unavailable"
        applied = False
        note = f"The OSRM geometry attempt ended with {exc.__class__.__name__}; no retry was made and the map retains its illustrative line."

    observations[-1] = {
        "purpose": "route",
        "subject": subject,
        "status": status,
        "observation": provider_payload,
        "note": note,
        "solver_effect": "ADVISORY_ONLY",
    }
    _persist_external_observations(run_id, observations)
    append_event(
        run_id,
        "planning.route_geometry",
        "map_evidence",
        note,
        {
            "status": status,
            "geometry_applied": applied,
            "city_ids": [location[0] for location in locations],
            "provider": provider_payload.get("provider") if provider_payload else None,
            "geometry_status": (provider_payload.get("data") or {}).get("geometry_status") if provider_payload else None,
        },
    )
    return observations


def _run_multi_agent_product(
    run_id: str,
    request: TripRequest,
    event_sink: Any,
    cancel_check: Any,
    *,
    resume: bool,
    planning_observations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    os.environ.setdefault("LANGGRAPH_STRICT_MSGPACK", "true")
    with psycopg.connect(
        _checkpoint_dsn(settings.database_connection_url),
        autocommit=True,
        row_factory=dict_row,
        connect_timeout=5,
    ) as connection:
        checkpointer = product_checkpointer(connection, run_id) or setup_checkpointer(connection)
        solver_configuration = PlannerSolverConfiguration(
            time_limit_seconds=settings.solver_time_limit_seconds,
            workers=settings.solver_workers,
            random_seed=settings.solver_random_seed,
        )
        live_settings = settings if settings.model_provider in LIVE_MODEL_PROVIDERS else None
        return run_multi_agent_pattern(
            request.planning_strategy,
            request,
            max_tool_calls=settings.max_tool_calls,
            max_agent_calls=max(8, settings.max_steps * 2),
            max_supervisor_turns=max(4, settings.max_steps),
            worker_timeout_ms=max(1000, settings.timeout_seconds * 1000),
            max_model_calls=max(1, settings.max_steps),
            cancel_check=cancel_check,
            solver_configuration=solver_configuration,
            live_model_settings=live_settings,
            live_run_id=run_id if live_settings is not None else None,
            event_sink=event_sink,
            checkpointer=checkpointer,
            thread_id=run_id,
            resume=resume,
            planning_observations=planning_observations,
        )


def run_agent_task(
    run_id_text: str,
    trip_id_text: str,
    *,
    resume: bool = False,
    research_simulation: dict[str, Any] | None = None,
) -> None:
    run_id = UUID(run_id_text)
    trip_id = UUID(trip_id_text)
    started = time.perf_counter()
    external_observations = []
    strategy = "SINGLE_AGENT_LANGGRAPH"
    with SessionLocal() as session:
        # Serialize the claim with edits to this trip and other deliveries of this job.
        trip = session.get(Trip, trip_id, with_for_update=True)
        run = lock_execution(session, AgentRun, run_id)
        if not trip or not run or run.trip_id != trip_id:
            return
        if run.execution_managed:
            if run.execution_started:
                return
            if run.cancel_requested:
                finish_interruption(session, run)
                session.commit()
                return
            resume = run.resume_pending
        elif run.status != "queued":
            return
        strategy = run.strategy
        managed = run.execution_managed
        if trip.current_revision != run.trip_revision:
            run.status = "failed"
            run.lease_expires_at = None
            run.failure_reason = "Trip revision changed before this run started; start a new run."
            run.finished_at = datetime.now(timezone.utc)
            session.add(AgentEvent(
                run_id=run_id, event_type="run.failed", node="runtime",
                message=run.failure_reason, data_json={"status": run.status},
            ))
            session.commit()
            return
        if run.model_provider != settings.model_provider or run.model_name != settings.model_name:
            run.status = "failed"
            run.lease_expires_at = None
            run.failure_reason = "Model provider or model name changed after this run was queued; start a new run."
            run.finished_at = datetime.now(timezone.utc)
            if trip.current_revision == run.trip_revision:
                trip.status = "needs_attention"
            session.add(AgentEvent(
                run_id=run_id, event_type="run.failed", node="runtime",
                message=run.failure_reason, data_json={"status": run.status},
            ))
            session.commit()
            return
        run.status = "running"
        run.execution_started = True
        run.resume_pending = False
        run.started_at = datetime.now(timezone.utc)
        run.failure_reason = None
        if resume and not run.execution_managed:
            run.cancel_requested = False
        trip.status = "planning"
        previous_result = run.final_result_json or {}
        request = TripRequest.model_validate(previous_result["request"] if resume and "request" in previous_result else trip.request_json)
        trip_revision_number = run.trip_revision
        if resume:
            external_observations = previous_result.get("external_observations", [])
        session.commit()

    def event_sink(event_type: str, node: str, message: str, data: dict[str, Any]) -> None:
        if managed and event_type in {"run.completed", "run.failed", "run.cancelled"}:
            event_type = event_type.replace("run.", "graph.", 1)
            if event_type == "graph.completed":
                message = "The graph validated its candidate. The worker still has to commit the itinerary."
        append_event(run_id, event_type, node, message, data)

    def cancel_check() -> bool:
        with SessionLocal() as session:
            current = session.get(AgentRun, run_id)
            return current is None or current.cancel_requested or not owns_execution(session, current)

    try:
        if resume:
            mark_reserved_calls_unknown(run_id)
        else:
            with operation_limit("tool", settings.tool_deadline_seconds):
                external_observations = [
                    item.model_dump(mode="json")
                    for item in collect_live_planning_observations(request)
                ]
        external_observations = normalize_solver_observation_freshness(external_observations)
        if external_observations and not resume:
            _persist_external_observations(run_id, external_observations)

        if external_observations:
            append_event(
                run_id,
                "planning.external_observations",
                "planning_context",
                "Read-only route/weather evidence was recorded; only fresh observations marked SOLVER_INPUT are passed to the deterministic planner.",
                {
                    "items": [
                        {
                            "purpose": item.get("purpose"),
                            "status": item.get("status"),
                            "provider": (item.get("observation") or {}).get("provider"),
                            "solver_effect": item.get("solver_effect", "ADVISORY_ONLY"),
                        }
                        for item in external_observations
                    ]
                },
            )

        append_event(run_id, "run.started", "runtime", "LangGraph planning run started.", {"trip_id": str(trip_id), "revision": trip_revision_number})

        if strategy in MULTI_AGENT_PATTERNS:
            result = _run_multi_agent_product(
                str(run_id),
                request,
                event_sink,
                cancel_check,
                resume=resume,
                planning_observations=external_observations,
            )
        else:
            result = run_graph(
                str(run_id),
                str(trip_id),
                request,
                event_sink,
                cancel_check,
                resume=resume,
                research_simulation=research_simulation,
                initial_observations=as_agent_observations(
                    [
                        LivePlanningObservation.model_validate(item)
                        for item in external_observations
                    ]
                ),
                initial_planning_observations=external_observations,
            )
    except Exception as exc:
        reason = f"Planning runtime failed ({type(exc).__name__})."
        latency_ms = int((time.perf_counter() - started) * 1000)
        with SessionLocal() as session:
            trip = session.get(Trip, trip_id, with_for_update=True)
            run = lock_execution(session, AgentRun, run_id)
            if not trip or not run:
                return
            expires_at = held_until(run)
            run.status = "failed"
            run.lease_expires_at = None
            run.failure_reason = reason[:1000]
            run.latency_ms = latency_ms
            run.finished_at = datetime.now(timezone.utc)
            if trip.current_revision == run.trip_revision:
                trip.status = "needs_attention"
            session.add(AgentEvent(
                run_id=run_id, event_type="run.failed", node="runtime",
                message=run.failure_reason, data_json={"status": run.status},
            ))
            if flush_before_expiry(session, expires_at):
                session.commit()
        return

    status = result.get("status", "failed")
    if status not in {"completed", "failed", "cancelled", "awaiting_clarification"}:
        status = "failed"
    latency_ms = int((time.perf_counter() - started) * 1000)
    failure_reason = result.get("failure_reason")
    itinerary = result.get("itinerary") or None
    if (
        status == "completed"
        and request.include_live_observations
        and isinstance(itinerary, dict)
    ):
        with operation_limit("tool", settings.tool_deadline_seconds):
            external_observations = _enrich_selected_route_geometry(
                run_id, request, itinerary, external_observations
            )
    if isinstance(itinerary, dict) and external_observations:
        itinerary["external_observations"] = external_observations
    with SessionLocal() as session:
        # Keep the version check and the write to the current trip in one transaction.
        trip = session.get(Trip, trip_id, with_for_update=True)
        run = lock_execution(session, AgentRun, run_id)
        if not run or not trip:
            return
        expires_at = held_until(run)
        if run.execution_managed and run.cancel_requested and status != "cancelled":
            finish_interruption(session, run, trip, reason="forced_cancellation")
            if flush_before_expiry(session, expires_at):
                session.commit()
            return
        run.status = status
        run.lease_expires_at = None
        run.latency_ms = latency_ms
        run.tool_call_count = int(result.get("tool_call_count", run.tool_call_count))
        run.validation_json = result.get("validation_results") or []
        run.final_result_json = {
            "itinerary": itinerary,
            "solver_outcome": result.get("solver_outcome"),
            "missing_information": result.get("missing_information", []),
            "assumptions": result.get("assumptions", []),
            "candidate_cities": result.get("candidate_cities", []),
            "reflection_history": result.get("reflection_history", []),
            "candidate_history": result.get("candidate_history", []),
            "worker_results": result.get("worker_results", []),
            "worker_assembly": result.get("assembly", {}),
            "agent_call_count": result.get("agent_call_count", 0),
            "supervisor_turn_count": result.get("supervisor_turn_count", 0),
            "external_observations": external_observations,
        }
        run.failure_reason = (failure_reason or "")[:1000] or None
        run.finished_at = datetime.now(timezone.utc) if status != "cancelled" else None

        if trip.current_revision != run.trip_revision:
            run.status = "failed"
            run.failure_reason = "Trip revision changed while the run was active; stale result was discarded."
            run.finished_at = datetime.now(timezone.utc)
        elif status == "completed" and itinerary:
            trip.status = "planned"
            trip.itinerary_json = itinerary
            revision = session.scalar(
                select(TripRevision).where(
                    TripRevision.trip_id == trip_id,
                    TripRevision.revision_number == run.trip_revision,
                )
            )
            if revision:
                revision.itinerary_json = itinerary
        elif status == "awaiting_clarification":
            trip.status = "needs_clarification"
        elif status == "cancelled":
            trip.status = "draft"
        else:
            failed_checks = [check for check in result.get("validation_results", []) if not check.get("passed")]
            reason = (failure_reason or "").casefold()
            trip.status = "infeasible" if failed_checks or any(
                marker in reason
                for marker in ("feasible", "budget", "daily driving limit", "excluded", "not in the reference catalog")
            ) else "needs_attention"
        session.add(AgentEvent(
            run_id=run_id, event_type="run.finished", node="runtime",
            message=f"Run finished with status {run.status}.",
            data_json={"status": run.status, "latency_ms": latency_ms},
        ))
        if flush_before_expiry(session, expires_at):
            session.commit()
