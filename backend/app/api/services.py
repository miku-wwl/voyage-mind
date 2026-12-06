from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy import select

from app.agent.budget import mark_reserved_calls_unknown
from app.agent.multi_agent import MULTI_AGENT_PATTERNS
from app.agent.provider import SYSTEM_PROMPT
from app.agent.runtime import build_graph, run_graph
from app.agent.state import AgentState
from app.config.settings import settings
from app.domain.schemas import TripRequest
from app.evaluation.datasets import dataset_sha256, load_dataset
from app.evaluation.multi_agent import evaluate_multi_agent_dataset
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
from app.planning.optimizer import (
    NoFeasiblePlan,
    _canonical_city,
    _confirmed_preferred_cities,
    optimize_itinerary,
)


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


def run_agent_task(run_id_text: str, trip_id_text: str, *, resume: bool = False) -> None:
    run_id = UUID(run_id_text)
    trip_id = UUID(trip_id_text)
    started = time.perf_counter()
    if resume:
        mark_reserved_calls_unknown(run_id)
    with SessionLocal() as session:
        run = session.get(AgentRun, run_id)
        trip = session.get(Trip, trip_id)
        if not run or not trip:
            return
        if run.model_provider != settings.model_provider or run.model_name != settings.model_name:
            run.status = "failed"
            run.failure_reason = "Model provider or model name changed after this run was queued; start a new run."
            run.finished_at = datetime.now(timezone.utc)
            if trip.current_revision == run.trip_revision:
                trip.status = "needs_attention"
            session.commit()
            append_event(run_id, "run.failed", "runtime", run.failure_reason, {})
            return
        if run.status == "running" and run.started_at and not resume:
            return
        run.status = "running"
        run.started_at = datetime.now(timezone.utc)
        run.failure_reason = None
        run.cancel_requested = False if resume else run.cancel_requested
        trip.status = "planning"
        request = TripRequest.model_validate(run.final_result_json["request"] if resume and run.final_result_json and "request" in run.final_result_json else trip.request_json)
        session.commit()

    append_event(run_id, "run.started", "runtime", "LangGraph planning run started.", {"trip_id": str(trip_id), "revision": run.trip_revision})

    def event_sink(event_type: str, node: str, message: str, data: dict[str, Any]) -> None:
        append_event(run_id, event_type, node, message, data)

    def cancel_check() -> bool:
        with SessionLocal() as session:
            current = session.get(AgentRun, run_id)
            return current is None or current.cancel_requested

    try:
        result = run_graph(
            str(run_id),
            str(trip_id),
            request,
            event_sink,
            cancel_check,
            resume=resume,
        )
    except Exception as exc:
        reason = str(exc).strip() or exc.__class__.__name__
        latency_ms = int((time.perf_counter() - started) * 1000)
        with SessionLocal() as session:
            run = session.get(AgentRun, run_id)
            trip = session.get(Trip, trip_id)
            if run:
                run.status = "failed"
                run.failure_reason = reason[:1000]
                run.latency_ms = latency_ms
                run.finished_at = datetime.now(timezone.utc)
            if trip and trip.current_revision == (run.trip_revision if run else -1):
                trip.status = "needs_attention"
            session.commit()
        append_event(run_id, "run.failed", "runtime", reason[:1000], {})
        return

    status = result.get("status", "failed")
    if status not in {"completed", "failed", "cancelled", "awaiting_clarification"}:
        status = "failed"
    latency_ms = int((time.perf_counter() - started) * 1000)
    failure_reason = result.get("failure_reason")
    itinerary = result.get("itinerary") or None
    with SessionLocal() as session:
        run = session.get(AgentRun, run_id)
        trip = session.get(Trip, trip_id)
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
        }
        run.failure_reason = (failure_reason or "")[:1000] or None
        run.finished_at = datetime.now(timezone.utc) if status != "cancelled" else None

        if trip.current_revision != run.trip_revision:
            run.status = "failed"
            run.failure_reason = "Trip revision changed while the run was active; stale result was discarded."
            trip.status = "draft"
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
        session.commit()
    append_event(
        run_id,
        "run.finished",
        "runtime",
        f"Run finished with status {status}.",
        {"status": status, "latency_ms": latency_ms},
    )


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


def run_evaluation_task(evaluation_run_id_text: str) -> None:
    evaluation_run_id = UUID(evaluation_run_id_text)
    with SessionLocal() as session:
        evaluation = session.get(EvaluationRun, evaluation_run_id)
        if not evaluation:
            return
        version = evaluation.dataset_version
        strategy = evaluation.strategy
    if strategy in MULTI_AGENT_PATTERNS:
        try:
            report = evaluate_multi_agent_dataset(
                version,
                strategy,
                source_git_sha=os.environ.get("VOYAGEMIND_SOURCE_GIT_SHA") or os.environ.get("GITHUB_SHA"),
            )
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
        dataset = load_dataset(version)
        for scenario in dataset["scenarios"]:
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
            itinerary_cities: list[str] = []
            initial_feasible: bool | None = None
            replanning_success: bool | None = None
            if strategy == "LANGGRAPH_FIXTURE_AGENT":
                result = _run_fixture_evaluation_scenario(scenario, request)
                feasible = result.get("status") == "completed"
                solver_outcome = result.get("solver_outcome")
                if result.get("status") == "awaiting_clarification":
                    solver_outcome = "INSUFFICIENT_DATA"
                checks = result.get("validation_results", [])
                constraint_assessments = result.get("itinerary", {}).get("constraint_assessments", [])
                tool_call_count = int(result.get("tool_call_count", 0))
                observations = result.get("observations", [])
                itinerary_cities = [day["city"] for day in result.get("itinerary", {}).get("days", [])]
                if not feasible:
                    failure_details = [result.get("failure_reason") or "Fixture agent did not produce a validated itinerary."]
                    failure_details.extend(check["detail"] for check in checks if not check["passed"])
                for observation in result.get("observations", []):
                    if observation.get("status") == "failed":
                        failure_details.append(f"{observation['name']} failed: {observation['result'].get('error', 'tool error')}")
            else:
                try:
                    itinerary = optimize_itinerary(request)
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
                    initial_plan = optimize_itinerary(TripRequest.model_validate(scenario["initial_request"]))
                    initial_feasible = all(check.passed for check in initial_plan.constraint_checks)
                except NoFeasiblePlan:
                    initial_feasible = False
            replan_request_data = scenario.get("replan_request")
            if isinstance(replan_request_data, dict):
                replan_request = TripRequest.model_validate(replan_request_data)
                replan_cities: list[str] = []
                if strategy == "LANGGRAPH_FIXTURE_AGENT":
                    replanned = _run_fixture_evaluation_scenario(scenario, replan_request)
                    replanned_outcome = replanned.get("solver_outcome")
                    replan_cities = [
                        day["city"] for day in replanned.get("itinerary", {}).get("days", [])
                    ]
                else:
                    try:
                        replanned_itinerary = optimize_itinerary(replan_request)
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
            unverified_preserved = (
                all(assessment_map.get(name) == "UNVERIFIED" for name in expected_unverified)
                if expected_unverified
                else None
            )
            task_success = outcome_correct and unverified_preserved is not False
            if replanning_success is not None:
                task_success = task_success and replanning_success
            if expected_tool_recovery_match is not None:
                task_success = task_success and expected_tool_recovery_match
            if scenario.get("category") == "dynamic_replanning" and not isinstance(
                scenario.get("replan_request"), dict
            ):
                # The frozen v0.1.0 dataset records only the changed request, not a before/after pair.
                replanning_success = task_success
            constraint_metrics = _constraint_metrics(
                candidate_available=bool(itinerary_cities),
                check_map=check_map,
                preference_satisfaction=preference_satisfaction,
            )
            rows.append(
                {
                    "scenario_id": scenario["id"],
                    "success": task_success,
                    "failure_details": failure_details,
                    "latency_ms": latency_ms,
                    "metrics": {
                        "task_success": task_success,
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
            "source_git_sha": os.environ.get("VOYAGEMIND_SOURCE_GIT_SHA") or os.environ.get("GITHUB_SHA") or "NOT_RECORDED",
            "dataset_sha256": dataset_sha256(version),
            "dataset_license": dataset["license"],
            "dataset_split_counts": {split: sum(row["metrics"]["split"] == split for row in rows) for split in splits},
            "solver_outcome_counts": {
                outcome: sum(row["metrics"]["solver_outcome"] == outcome for row in rows)
                for outcome in sorted({str(row["metrics"]["solver_outcome"]) for row in rows})
            },
            "model_provider": "FIXTURE_MODEL" if strategy == "LANGGRAPH_FIXTURE_AGENT" else "NOT_USED",
            "model_name": "fixture-nz-travel-v1" if strategy == "LANGGRAPH_FIXTURE_AGENT" else "NOT_USED",
            "prompt_version": "voyagemind-single-agent-v1" if strategy == "LANGGRAPH_FIXTURE_AGENT" else "NOT_USED",
            "tool_configuration_version": "read-only-nz-tools-v1",
            "solver_configuration": {"engine": "OR-Tools CP-SAT", "time_limit_seconds": 2, "workers": 1, "random_seed": 0},
            **{
                f"{name}_rate": round(
                    sum(bool(row["metrics"][name]) for row in rows if row["metrics"][name] is not None)
                    / max(1, sum(1 for row in rows if row["metrics"][name] is not None)),
                    4,
                )
                for name in metric_names
            },
            "normal_task_success_rate": round(sum(bool(row["success"]) for row in feasible_rows) / max(1, len(feasible_rows)), 4),
            "infeasible_detection_rate": round(sum(bool(row["success"]) for row in infeasible_rows) / max(1, len(infeasible_rows)), 4),
            "insufficient_data_detection_rate": round(
                sum(bool(row["success"]) for row in insufficient_rows) / max(1, len(insufficient_rows)), 4
            ),
            "unverified_constraint_preservation_rate": round(
                sum(bool(row["metrics"]["unverified_constraints_preserved"]) for row in rows if row["metrics"]["unverified_constraints_preserved"] is not None)
                / max(1, sum(1 for row in rows if row["metrics"]["unverified_constraints_preserved"] is not None)),
                4,
            ),
            "split_success_rates": {
                split: round(
                    sum(bool(row["success"]) for row in rows if row["metrics"]["split"] == split)
                    / max(1, sum(1 for row in rows if row["metrics"]["split"] == split)),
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
                category: round(
                    sum(bool(row["success"]) for row in rows if row["metrics"]["category"] == category)
                    / sum(1 for row in rows if row["metrics"]["category"] == category),
                    4,
                )
                for category in categories
            },
            "mean_tool_call_count": round(sum(int(row["metrics"]["tool_call_count"]) for row in rows) / max(1, len(rows)), 2),
            "mean_latency_ms": round(sum(row["latency_ms"] for row in rows) / max(1, len(rows)), 2),
            "token_usage": "not available in fixture and deterministic modes",
            "estimated_model_cost_usd": "not applicable; no live model call was made",
            "live_model_validation": "NOT_TESTED",
        }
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


def _run_fixture_evaluation_scenario(scenario: dict[str, Any], request: TripRequest) -> dict[str, Any]:
    fixture_settings = settings.model_copy(update={
        "model_provider": "FIXTURE_MODEL",
        "model_name": "fixture-nz-travel-v1",
    })
    graph = build_graph(settings=fixture_settings, checkpointer=MemorySaver())
    run_id = str(uuid4())
    injected = scenario.get("failure_injection", {})
    failures = {}
    if isinstance(injected, dict):
        tool_name = injected.get("tool_name")
        count = injected.get("fail_count", 0)
        if isinstance(tool_name, str) and isinstance(count, int) and count > 0:
            failures[tool_name] = count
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
    return dict(graph.invoke(state, config={"configurable": {"thread_id": run_id}, "recursion_limit": 60}))
