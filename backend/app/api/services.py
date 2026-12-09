from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import psycopg
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from sqlalchemy import select

from app.agent.budget import mark_reserved_calls_unknown
from app.agent.multi_agent import MULTI_AGENT_PATTERNS, run_multi_agent_pattern
from app.agent.provider import SYSTEM_PROMPT
from app.agent.runtime import _checkpoint_dsn, build_graph, run_graph
from app.agent.state import AgentState
from app.api.schemas import EvaluationConfiguration
from app.config.settings import LIVE_MODEL_PROVIDERS, settings
from app.domain.schemas import LivePlanningObservation, TripRequest
from app.evaluation.datasets import dataset_sha256, load_dataset, select_evaluation_scenarios
from app.evaluation.multi_agent import evaluate_multi_agent_dataset
from app.evaluation.trajectory import build_evaluation_trajectory
from app.learning.reward import compute_reward
from app.persistence.db import SessionLocal
from app.persistence.models import (
    AgentEvent,
    AgentRun,
    EvaluationResult,
    EvaluationRun,
    ToolCallRecord,
    Trip,
    TripRevision,
)
from app.planning.assessment import derive_feasibility_statuses
from app.planning.live_observations import (
    apply_selected_route_geometry,
    as_agent_observations,
    collect_live_planning_observations,
    normalize_solver_observation_freshness,
    selected_route_geometry_locations,
)
from app.planning.optimizer import (
    NoFeasiblePlan,
    _canonical_city,
    _confirmed_preferred_cities,
    optimize_itinerary,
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
        run = session.get(AgentRun, run_id)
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
        checkpointer = PostgresSaver(connection)
        checkpointer.setup()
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
        run = session.get(AgentRun, run_id)
        if not trip or not run or run.trip_id != trip_id or run.status != "queued":
            return
        strategy = run.strategy
        if trip.current_revision != run.trip_revision:
            run.status = "failed"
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
        run.started_at = datetime.now(timezone.utc)
        run.failure_reason = None
        run.cancel_requested = False if resume else run.cancel_requested
        trip.status = "planning"
        previous_result = run.final_result_json or {}
        request = TripRequest.model_validate(previous_result["request"] if resume and "request" in previous_result else trip.request_json)
        trip_revision_number = run.trip_revision
        if resume:
            external_observations = previous_result.get("external_observations", [])
        session.commit()

    def event_sink(event_type: str, node: str, message: str, data: dict[str, Any]) -> None:
        append_event(run_id, event_type, node, message, data)

    def cancel_check() -> bool:
        with SessionLocal() as session:
            current = session.get(AgentRun, run_id)
            return current is None or current.cancel_requested

    try:
        if resume:
            mark_reserved_calls_unknown(run_id)
        else:
            external_observations = [
                item.model_dump(mode="json")
                for item in collect_live_planning_observations(request)
            ]
        external_observations = normalize_solver_observation_freshness(external_observations)
        if external_observations and not resume:
            with SessionLocal() as session:
                run = session.get(AgentRun, run_id)
                if run is not None:
                    run.final_result_json = {"external_observations": external_observations}
                    session.commit()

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
            run = session.get(AgentRun, run_id)
            if not trip or not run:
                return
            run.status = "failed"
            run.failure_reason = reason[:1000]
            run.latency_ms = latency_ms
            run.finished_at = datetime.now(timezone.utc)
            if trip.current_revision == run.trip_revision:
                trip.status = "needs_attention"
            session.add(AgentEvent(
                run_id=run_id, event_type="run.failed", node="runtime",
                message=run.failure_reason, data_json={"status": run.status},
            ))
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
        external_observations = _enrich_selected_route_geometry(
            run_id, request, itinerary, external_observations
        )
    if isinstance(itinerary, dict) and external_observations:
        itinerary["external_observations"] = external_observations
    with SessionLocal() as session:
        # Keep the version check and the write to the current trip in one transaction.
        trip = session.get(Trip, trip_id, with_for_update=True)
        run = session.get(AgentRun, run_id)
        if not run or not trip:
            return
        run.status = status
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
        session.commit()


def _constraint_metrics(
    *,
    candidate_available: bool,
    check_map: dict[str, bool],
    preference_satisfaction: bool | None,
) -> dict[str, bool | None]:
    if not candidate_available:
        return {
            "hard_constraint_satisfaction": None,
            "budget_compliance": None,
            "time_feasibility": None,
            "route_feasibility": None,
            "preference_satisfaction": None,
            "exclusion_compliance": None,
        }
    return {
        "hard_constraint_satisfaction": all(check_map.values()) if check_map else None,
        "budget_compliance": check_map.get("budget_compliance"),
        "time_feasibility": check_map.get("daily_driving_limit"),
        "route_feasibility": check_map.get("route_feasibility", check_map.get("daily_driving_limit")),
        "preference_satisfaction": preference_satisfaction,
        "exclusion_compliance": check_map.get("excluded_places"),
    }


def _selected_scenarios(dataset: dict[str, Any], selected_split: str) -> list[dict[str, Any]]:
    return select_evaluation_scenarios(dataset, selected_split)


def _experiment_metadata(
    *,
    evaluation_id: UUID,
    version: str,
    strategy: str,
    configuration: EvaluationConfiguration,
    dataset: dict[str, Any],
    scenarios: list[dict[str, Any]],
    source_git_sha: str,
) -> dict[str, Any]:
    scenario_ids = sorted(str(scenario["id"]) for scenario in scenarios)
    ids_payload = json.dumps(scenario_ids, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    applied = ["dataset", "strategy", "selected_split", "solver_configuration"]
    if strategy == "LANGGRAPH_FIXTURE_AGENT":
        applied.extend(["max_steps", "max_tool_calls", "model_mode"])
    elif strategy.startswith("MULTI_AGENT_"):
        applied.extend(["max_tool_calls", "max_steps"])
    else:
        applied.append("solver_configuration")
    methodology = dataset.get("methodology", {})
    untested_dimensions = methodology.get("not_tested_dimensions", {})
    selected_categories = sorted({str(scenario.get("category", "unknown")) for scenario in scenarios})
    selected_untested_dimensions = {
        category: untested_dimensions[category]
        for category in selected_categories
        if category in untested_dimensions
    }
    known_limitations = [
        "All route, schedule, price, and provider observations in this evaluation are simulated.",
        "Offline fixture decisions are not evidence of live LLM quality or billing.",
        "Memory and context controls are recorded but not applied by this planning evaluator.",
    ]
    known_limitations.extend(selected_untested_dimensions.values())
    return {
        "experiment_id": str(evaluation_id),
        "dataset_version": version,
        "dataset_sha256": dataset_sha256(version),
        "selected_split": configuration.selected_split,
        "selected_scenario_count": len(scenarios),
        "selected_scenario_ids_sha256": hashlib.sha256(ids_payload).hexdigest(),
        "source_git_sha": source_git_sha,
        "model_mode": configuration.model_mode if strategy == "LANGGRAPH_FIXTURE_AGENT" else "NOT_USED",
        "model_identifier": configuration.model_identifier if strategy == "LANGGRAPH_FIXTURE_AGENT" else "NOT_USED",
        "prompt_version": configuration.prompt_version if strategy == "LANGGRAPH_FIXTURE_AGENT" else "NOT_USED",
        "tool_mode": configuration.tool_mode,
        "tool_configuration_version": "simulated-nz-tools-v1",
        "memory_strategy": configuration.memory_strategy,
        "context_strategy": configuration.context_strategy,
        "solver_configuration": {
            "engine": "OR-Tools CP-SAT",
            **configuration.solver.model_dump(mode="json"),
        },
        "runtime_limits": {
            "max_steps": configuration.max_steps,
            "max_tool_calls": configuration.max_tool_calls,
        },
        "budgets": {
            "token_budget": configuration.token_budget,
            "cost_budget_usd": str(configuration.cost_budget_usd),
            "budget_enforcement": "NOT_APPLICABLE_NO_LIVE_MODEL_CALL",
            "estimated_cost_usd": 0,
            "confirmed_billing_usd": 0,
        },
        "applied_controls": applied,
        "not_applied_controls": ["memory_strategy", "context_strategy", "token_budget", "cost_budget_usd"],
        "known_limitations": known_limitations,
        "not_tested_dimensions": selected_untested_dimensions,
        "dataset_license": dataset["license"],
    }


def run_evaluation_task(evaluation_run_id_text: str) -> None:
    evaluation_run_id = UUID(evaluation_run_id_text)
    with SessionLocal() as session:
        evaluation = session.get(EvaluationRun, evaluation_run_id)
        if not evaluation:
            return
        version = evaluation.dataset_version
        strategy = evaluation.strategy
        manifest = dict(evaluation.manifest_json or {})
    configuration = EvaluationConfiguration.model_validate(manifest.get("configuration", {}))
    source_git_sha = str(
        manifest.get("source_git_sha")
        or os.environ.get("VOYAGEMIND_SOURCE_GIT_SHA")
        or os.environ.get("GITHUB_SHA")
        or "NOT_RECORDED"
    )
    try:
        dataset = load_dataset(version)
        scenarios = _selected_scenarios(dataset, configuration.selected_split)
        experiment_metadata = _experiment_metadata(
            evaluation_id=evaluation_run_id,
            version=version,
            strategy=strategy,
            configuration=configuration,
            dataset=dataset,
            scenarios=scenarios,
            source_git_sha=source_git_sha,
        )
    except Exception as exc:
        with SessionLocal() as session:
            evaluation = session.get(EvaluationRun, evaluation_run_id)
            if evaluation:
                evaluation.status = "failed"
                evaluation.failure_reason = (str(exc) or exc.__class__.__name__)[:1000]
                evaluation.finished_at = datetime.now(timezone.utc)
                session.commit()
        return
    if strategy in MULTI_AGENT_PATTERNS:
        try:
            report = evaluate_multi_agent_dataset(
                version,
                strategy,
                source_git_sha=source_git_sha,
                selected_split=configuration.selected_split,
                max_tool_calls=configuration.max_tool_calls,
                max_agent_calls=configuration.max_steps,
                solver_configuration=PlannerSolverConfiguration(**configuration.solver.model_dump()),
            )
            report["summary"].update(experiment_metadata)
            with SessionLocal() as session:
                evaluation = session.get(EvaluationRun, evaluation_run_id)
                if not evaluation:
                    return
                for row in report["results"]:
                    session.add(
                        EvaluationResult(
                            evaluation_run_id=evaluation_run_id,
                            scenario_id=row["scenario_id"],
                            success=row["success"],
                            metrics_json=row["metrics"],
                            failure_details=row["failure_details"],
                            latency_ms=int(float(row["latency_ms"])),
                        )
                    )
                evaluation.summary_json = report["summary"]
                evaluation.manifest_json = {**manifest, "executed": experiment_metadata}
                evaluation.status = "completed"
                evaluation.finished_at = datetime.now(timezone.utc)
                session.commit()
        except Exception as exc:
            with SessionLocal() as session:
                evaluation = session.get(EvaluationRun, evaluation_run_id)
                if evaluation:
                    evaluation.status = "failed"
                    evaluation.failure_reason = (str(exc) or exc.__class__.__name__)[:1000]
                    evaluation.finished_at = datetime.now(timezone.utc)
                    session.commit()
        return
    rows: list[dict[str, Any]] = []
    try:
        solver_configuration = PlannerSolverConfiguration(**configuration.solver.model_dump())
        for scenario in scenarios:
            timer = time.perf_counter()
            request = TripRequest.model_validate(scenario["request"])
            expected = scenario.get("expected_feasible")
            failure_details: list[str] = []
            checks: list[dict[str, Any]] = []
            constraint_assessments: list[dict[str, Any]] = []
            feasible = False
            solver_outcome: str | None = None
            tool_call_count = 0
            observations: list[dict[str, Any]] = []
            trajectory_events: list[dict[str, Any]] = []
            itinerary_cities: list[str] = []
            initial_feasible: bool | None = None
            replanning_success: bool | None = None
            if strategy == "LANGGRAPH_FIXTURE_AGENT":
                result = _run_fixture_evaluation_scenario(scenario, request, configuration)
                feasible = result.get("status") == "completed"
                solver_outcome = result.get("solver_outcome")
                if result.get("status") == "awaiting_clarification":
                    solver_outcome = "INSUFFICIENT_DATA"
                checks = result.get("validation_results", [])
                constraint_assessments = result.get("itinerary", {}).get("constraint_assessments", [])
                tool_call_count = int(result.get("tool_call_count", 0))
                observations = result.get("observations", [])
                trajectory_events = result.get("trajectory_events", [])
                itinerary_cities = [day["city"] for day in result.get("itinerary", {}).get("days", [])]
                if not feasible:
                    failure_details = [result.get("failure_reason") or "Fixture agent did not produce a validated itinerary."]
                    failure_details.extend(check["detail"] for check in checks if not check["passed"])
                for observation in result.get("observations", []):
                    if observation.get("status") == "failed":
                        failure_details.append(f"{observation['name']} failed: {observation['result'].get('error', 'tool error')}")
            else:
                try:
                    itinerary = optimize_itinerary(request, solver_configuration=solver_configuration)
                    solver_outcome = itinerary.solver_outcome
                    checks = [check.model_dump(mode="json") for check in itinerary.constraint_checks]
                    constraint_assessments = [
                        item.model_dump(mode="json") for item in itinerary.constraint_assessments
                    ]
                    feasible = all(check["passed"] for check in checks)
                    itinerary_cities = [day.city for day in itinerary.days]
                    if not feasible:
                        failure_details = [check["detail"] for check in checks if not check["passed"]]
                except NoFeasiblePlan as exc:
                    solver_outcome = exc.outcome
                    checks = [check.model_dump(mode="json") for check in exc.checks]
                    failure_details = [str(exc), *[check["detail"] for check in checks]]
            if scenario.get("category") == "dynamic_replanning" and "initial_request" in scenario:
                try:
                    initial_plan = optimize_itinerary(
                        TripRequest.model_validate(scenario["initial_request"]),
                        solver_configuration=solver_configuration,
                    )
                    initial_feasible = all(check.passed for check in initial_plan.constraint_checks)
                except NoFeasiblePlan:
                    initial_feasible = False
            replan_request_data = scenario.get("replan_request")
            if isinstance(replan_request_data, dict):
                replan_request = TripRequest.model_validate(replan_request_data)
                replan_cities: list[str] = []
                if strategy == "LANGGRAPH_FIXTURE_AGENT":
                    replanned = _run_fixture_evaluation_scenario(scenario, replan_request, configuration)
                    replanned_outcome = replanned.get("solver_outcome")
                    replan_cities = [
                        day["city"] for day in replanned.get("itinerary", {}).get("days", [])
                    ]
                else:
                    try:
                        replanned_itinerary = optimize_itinerary(
                            replan_request,
                            solver_configuration=solver_configuration,
                        )
                        replanned_outcome = replanned_itinerary.solver_outcome
                        replan_cities = [day.city for day in replanned_itinerary.days]
                    except NoFeasiblePlan as exc:
                        replanned_outcome = exc.outcome
                expected_replan_outcomes = scenario.get("expected_replan_outcomes")
                if not isinstance(expected_replan_outcomes, list):
                    expected_replan_outcomes = scenario.get("expected_solver_outcomes")
                if not isinstance(expected_replan_outcomes, list):
                    expected_feasible = scenario.get("expected_feasible")
                    expected_replan_outcomes = (
                        ["OPTIMAL", "FEASIBLE"]
                        if expected_feasible is True
                        else ["INFEASIBLE"]
                        if expected_feasible is False
                        else ["INSUFFICIENT_DATA"]
                    )
                closed_place = (scenario.get("environment_change") or {}).get("place")
                replanning_success = (
                    replanned_outcome in expected_replan_outcomes
                    and (not closed_place or str(closed_place).casefold() not in {
                        city.casefold() for city in replan_cities
                    })
                )
            preferred_cities = _confirmed_preferred_cities(request)
            preference_satisfaction = None
            if preferred_cities:
                selected_cities = set()
                for city in itinerary_cities:
                    try:
                        selected_cities.add(_canonical_city(city))
                    except ValueError:
                        continue
                preference_satisfaction = bool(preferred_cities.intersection(selected_cities))
            injected_failure = scenario.get("failure_injection")
            failure_recovered = None
            if isinstance(injected_failure, dict):
                failed_tool = injected_failure.get("tool_name")
                attempts = [item for item in observations if item.get("name") == failed_tool]
                failure_recovered = any(item.get("status") == "failed" for item in attempts) and any(
                    item.get("status") == "succeeded" for item in attempts
                )
            expected_tool_recovery_match = (
                failure_recovered == scenario["expected_tool_recovered"]
                if strategy == "LANGGRAPH_FIXTURE_AGENT"
                and scenario.get("expected_tool_recovered") is not None
                else None
            )
            latency_ms = int((time.perf_counter() - timer) * 1000)
            check_map = {check["name"]: check["passed"] for check in checks}
            expected_solver_outcomes = scenario.get("expected_solver_outcomes")
            outcome_correct = (
                solver_outcome in expected_solver_outcomes
                if isinstance(expected_solver_outcomes, list)
                else feasible == expected
            )
            expected_unverified = set(scenario.get("unverified_constraints", []))
            assessment_map = {item.get("name"): item.get("status") for item in constraint_assessments}
            solver_status, model_feasibility_status, real_world_feasibility_status = (
                derive_feasibility_statuses(
                    solver_outcome,
                    checks,
                    constraint_assessments,
                )
            )
            unverified_preserved = (
                all(assessment_map.get(name) == "UNVERIFIED" for name in expected_unverified)
                if expected_unverified
                else None
            )
            computed_task_success = outcome_correct and unverified_preserved is not False
            if replanning_success is not None:
                computed_task_success = computed_task_success and replanning_success
            if expected_tool_recovery_match is not None:
                computed_task_success = computed_task_success and expected_tool_recovery_match
            scorable_offline = scenario.get("research_status", "SCORABLE_OFFLINE") == "SCORABLE_OFFLINE"
            task_success = computed_task_success if scorable_offline else False
            if scenario.get("category") == "dynamic_replanning" and not isinstance(
                scenario.get("replan_request"), dict
            ):
                # The frozen v0.1.0 dataset records only the changed request, not a before/after pair.
                replanning_success = task_success
            failure_category = (
                None
                if not scorable_offline
                else None
                if task_success
                else "tool_recovery_mismatch"
                if expected_tool_recovery_match is False
                else "solver_outcome_mismatch"
                if not outcome_correct
                else "unverified_constraint_loss"
                if unverified_preserved is False
                else "hard_constraint_violation"
                if any(not item["passed"] for item in checks)
                else "replanning_failure"
                if replanning_success is False
                else "other"
            )
            if not trajectory_events:
                trajectory_events = [
                    {
                        "sequence": 1,
                        "phase": "solver",
                        "status": "completed"
                        if solver_outcome in {"OPTIMAL", "FEASIBLE"}
                        else "no_candidate",
                        "solver_outcome": solver_outcome,
                        "solver_status": solver_status,
                        "model_feasibility_status": model_feasibility_status,
                        "real_world_feasibility_status": real_world_feasibility_status,
                    },
                    {
                        "sequence": 2,
                        "phase": "independent_validation",
                        "status": "completed" if checks else "no_candidate",
                        "check_count": len(checks),
                        "passed_check_count": sum(bool(item.get("passed")) for item in checks),
                    },
                ]
            constraint_metrics = _constraint_metrics(
                candidate_available=bool(itinerary_cities),
                check_map=check_map,
                preference_satisfaction=preference_satisfaction,
            )
            reward_metrics = {
                "task_success": task_success if scorable_offline else None,
                "scorable_offline": scorable_offline,
                **constraint_metrics,
                "hard_constraint_violation": constraint_metrics["hard_constraint_satisfaction"] is False,
                "tool_call_count": tool_call_count,
                "replanning_success": replanning_success,
            }
            reward = compute_reward(
                reward_metrics,
                candidate_available=bool(itinerary_cities),
                task_requires_candidate=(
                    scenario.get("expected_outcome_type") == "FEASIBLE"
                    or scenario.get("expected_feasible") is True
                ),
                max_tool_calls=configuration.max_tool_calls,
                cost_budget_usd=float(configuration.cost_budget_usd),
            )
            trajectory = build_evaluation_trajectory(
                scenario=scenario,
                strategy=strategy,
                configuration=configuration.model_dump(mode="json"),
                state_transitions=trajectory_events,
                observations=observations,
                candidate_cities=itinerary_cities,
                validation_results=checks,
                solver_outcome=solver_outcome,
                final_status="completed" if feasible else "failed_or_no_candidate",
                task_success=task_success if scorable_offline else None,
                failure_category=failure_category,
                reward=reward,
            )
            rows.append(
                {
                    "scenario_id": scenario["id"],
                    "success": task_success,
                    "failure_details": failure_details,
                    "latency_ms": latency_ms,
                    "metrics": {
                        "task_success": task_success if scorable_offline else None,
                        "scorable_offline": scorable_offline,
                        **constraint_metrics,
                        "tool_call_count": tool_call_count,
                        "latency_ms": latency_ms,
                        "data_mode": "SIMULATED_DATA",
                        "expected_outcome_type": scenario.get(
                            "expected_outcome_type",
                            "FEASIBLE" if expected is True else "INFEASIBLE" if expected is False else "INSUFFICIENT_DATA",
                        ),
                        "solver_outcome": solver_outcome,
                        "infeasible_detection_correct": outcome_correct,
                        "unverified_constraints_preserved": unverified_preserved,
                        "constraint_assessments": constraint_assessments,
                        "split": scenario.get("split", "legacy"),
                        "category": scenario["category"],
                        "initial_state_feasible": initial_feasible,
                        "replanning_success": replanning_success,
                        "tool_failure_recovered": failure_recovered,
                        "expected_tool_recovery_match": expected_tool_recovery_match,
                        "failure_category": failure_category,
                        "research_status": scenario.get("research_status", "SCORABLE_OFFLINE"),
                        "reward": reward,
                        "trajectory": trajectory,
                    },
                }
            )
        metric_names = [
            "task_success",
            "hard_constraint_satisfaction",
            "budget_compliance",
            "time_feasibility",
            "route_feasibility",
            "preference_satisfaction",
        ]
        feasible_rows = [row for row in rows if row["metrics"]["expected_outcome_type"] == "FEASIBLE"]
        infeasible_rows = [row for row in rows if row["metrics"]["expected_outcome_type"] == "INFEASIBLE"]
        insufficient_rows = [row for row in rows if row["metrics"]["expected_outcome_type"] == "INSUFFICIENT_DATA"]
        categories = sorted({str(row["metrics"]["category"]) for row in rows})
        splits = sorted({str(row["metrics"]["split"]) for row in rows})
        summary = {
            "scenario_count": len(rows),
            "strategy": strategy,
            "source_git_sha": source_git_sha,
            "dataset_sha256": dataset_sha256(version),
            "dataset_license": dataset["license"],
            "selected_split": configuration.selected_split,
            "dataset_split_counts": {split: sum(row["metrics"]["split"] == split for row in rows) for split in splits},
            "solver_outcome_counts": {
                outcome: sum(row["metrics"]["solver_outcome"] == outcome for row in rows)
                for outcome in sorted({str(row["metrics"]["solver_outcome"]) for row in rows})
            },
            "model_provider": "FIXTURE_MODEL" if strategy == "LANGGRAPH_FIXTURE_AGENT" else "NOT_USED",
            "model_name": configuration.model_identifier if strategy == "LANGGRAPH_FIXTURE_AGENT" else "NOT_USED",
            "prompt_version": configuration.prompt_version if strategy == "LANGGRAPH_FIXTURE_AGENT" else "NOT_USED",
            "tool_configuration_version": "simulated-nz-tools-v1",
            "solver_configuration": experiment_metadata["solver_configuration"],
            "failure_categories": {
                category: sum(row["metrics"]["failure_category"] == category for row in rows)
                for category in sorted({row["metrics"]["failure_category"] for row in rows if row["metrics"]["failure_category"]})
            },
            **{
                f"{name}_rate": round(
                    sum(bool(row["metrics"][name]) for row in rows if row["metrics"][name] is not None)
                    / max(1, sum(1 for row in rows if row["metrics"][name] is not None)),
                    4,
                )
                for name in metric_names
            },
            "scored_scenario_count": sum(bool(row["metrics"].get("scorable_offline")) for row in rows),
            "not_tested_scenario_count": sum(not bool(row["metrics"].get("scorable_offline")) for row in rows),
            "normal_task_success_rate": round(sum(bool(row["success"]) for row in feasible_rows if row["metrics"].get("scorable_offline")) / max(1, sum(bool(row["metrics"].get("scorable_offline")) for row in feasible_rows)), 4),
            "infeasible_detection_rate": round(sum(bool(row["success"]) for row in infeasible_rows if row["metrics"].get("scorable_offline")) / max(1, sum(bool(row["metrics"].get("scorable_offline")) for row in infeasible_rows)), 4),
            "insufficient_data_detection_rate": round(
                sum(bool(row["success"]) for row in insufficient_rows if row["metrics"].get("scorable_offline"))
                / max(1, sum(bool(row["metrics"].get("scorable_offline")) for row in insufficient_rows)), 4
            ),
            "unverified_constraint_preservation_rate": round(
                sum(bool(row["metrics"]["unverified_constraints_preserved"]) for row in rows if row["metrics"]["unverified_constraints_preserved"] is not None)
                / max(1, sum(1 for row in rows if row["metrics"]["unverified_constraints_preserved"] is not None)),
                4,
            ),
            "split_success_rates": {
                split: round(
                    sum(bool(row["success"]) for row in rows if row["metrics"]["split"] == split and row["metrics"].get("scorable_offline"))
                    / max(1, sum(1 for row in rows if row["metrics"]["split"] == split and row["metrics"].get("scorable_offline"))),
                    4,
                )
                for split in splits
            },
            "replanning_success_rate": round(
                sum(bool(row["metrics"]["replanning_success"]) for row in rows if row["metrics"]["replanning_success"] is not None)
                / max(1, sum(1 for row in rows if row["metrics"]["replanning_success"] is not None)),
                4,
            ),
            "replanning_metric_scope": (
                "Legacy dynamic-replanning rows score expected feasibility for the changed request; no before/after request pair is encoded."
                if version == "nz-reference-v1"
                else "Rows with explicit replan_request are re-solved after the authored environment change."
            ),
            "tool_recovery_rate": (
                round(
                    sum(bool(row["metrics"]["tool_failure_recovered"]) for row in rows if row["metrics"]["tool_failure_recovered"] is not None)
                    / max(1, sum(1 for row in rows if row["metrics"]["tool_failure_recovered"] is not None)),
                    4,
                )
                if strategy == "LANGGRAPH_FIXTURE_AGENT"
                else "not measured by the deterministic solver"
            ),
            "expected_tool_recovery_accuracy": (
                round(
                    sum(bool(row["metrics"]["expected_tool_recovery_match"]) for row in rows if row["metrics"]["expected_tool_recovery_match"] is not None)
                    / max(1, sum(1 for row in rows if row["metrics"]["expected_tool_recovery_match"] is not None)),
                    4,
                )
                if strategy == "LANGGRAPH_FIXTURE_AGENT"
                else "not applicable to the deterministic solver"
            ),
            "category_success_rates": {
                category: (
                    round(
                        sum(bool(row["success"]) for row in rows if row["metrics"]["category"] == category and row["metrics"].get("scorable_offline"))
                        / scored_count,
                        4,
                    )
                    if (scored_count := sum(1 for row in rows if row["metrics"]["category"] == category and row["metrics"].get("scorable_offline")))
                    else None
                )
                for category in categories
            },
            "mean_tool_call_count": round(sum(int(row["metrics"]["tool_call_count"]) for row in rows) / max(1, len(rows)), 2),
            "mean_latency_ms": round(sum(row["latency_ms"] for row in rows) / max(1, len(rows)), 2),
            "token_usage": "not available in fixture and deterministic modes",
            "estimated_model_cost_usd": "not applicable; no live model call was made",
            "live_model_validation": "NOT_TESTED",
        }
        summary.update(experiment_metadata)
        with SessionLocal() as session:
            evaluation = session.get(EvaluationRun, evaluation_run_id)
            if not evaluation:
                return
            for row in rows:
                session.add(
                    EvaluationResult(
                        evaluation_run_id=evaluation_run_id,
                        scenario_id=row["scenario_id"],
                        success=row["success"],
                        metrics_json=row["metrics"],
                        failure_details=row["failure_details"],
                        latency_ms=row["latency_ms"],
                    )
                )
            evaluation.summary_json = summary
            evaluation.manifest_json = {**manifest, "executed": experiment_metadata}
            evaluation.status = "completed"
            evaluation.finished_at = datetime.now(timezone.utc)
            session.commit()
    except Exception as exc:
        with SessionLocal() as session:
            evaluation = session.get(EvaluationRun, evaluation_run_id)
            if evaluation:
                evaluation.status = "failed"
                evaluation.failure_reason = (str(exc) or exc.__class__.__name__)[:1000]
                evaluation.finished_at = datetime.now(timezone.utc)
                session.commit()


def _run_fixture_evaluation_scenario(
    scenario: dict[str, Any],
    request: TripRequest,
    configuration: EvaluationConfiguration | None = None,
) -> dict[str, Any]:
    config = configuration or EvaluationConfiguration()
    fixture_settings = settings.model_copy(update={
        "model_mode": "FIXTURE_MODEL",
        "model_provider": "FIXTURE_MODEL",
        "model_name": config.model_identifier,
        "max_steps": config.max_steps,
        "max_tool_calls": config.max_tool_calls,
        "solver_time_limit_seconds": config.solver.time_limit_seconds,
        "solver_workers": config.solver.workers,
        "solver_random_seed": config.solver.random_seed,
    })
    run_id = str(uuid4())
    injected = scenario.get("failure_injection", {})
    failures = {}
    if isinstance(injected, dict):
        tool_name = injected.get("tool_name")
        count = injected.get("fail_count", 0)
        if isinstance(tool_name, str) and isinstance(count, int) and count > 0:
            failures[tool_name] = count
    trajectory_events: list[dict[str, Any]] = []

    def capture_event(event_type: str, node: str, message: str, data: dict[str, Any]) -> None:
        allowed_data_keys = {
            "tool_name",
            "arguments",
            "solver_outcome",
            "validation_results",
            "fields",
            "candidate_cities",
            "city_count",
            "max_steps",
            "max_tool_calls",
            "error",
            "replan_count",
            "count",
            "tool_call_count",
            "missing_information",
        }
        trajectory_events.append(
            {
                "sequence": len(trajectory_events) + 1,
                "event": event_type,
                "node": node,
                "summary": message,
                "data": {key: value for key, value in data.items() if key in allowed_data_keys},
            }
        )

    graph = build_graph(
        settings=fixture_settings,
        event_sink=capture_event,
        checkpointer=MemorySaver(),
    )
    state: AgentState = {
        "schema_version": 1,
        "run_id": run_id,
        "trip_id": str(uuid4()),
        "request": request.model_dump(mode="json"),
        "messages": [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=request.goal)],
        "step": 0,
        "tool_call_count": 0,
        "observations": [],
        "simulated_tool_failures": failures,
        "candidate_cities": [],
        "assumptions": [],
        "validation_results": [],
        "missing_information": [],
        "replan_count": 0,
        "status": "running",
        "failure_reason": None,
    }
    result = dict(graph.invoke(state, config={"configurable": {"thread_id": run_id}, "recursion_limit": 60}))
    result["trajectory_events"] = trajectory_events
    return result
