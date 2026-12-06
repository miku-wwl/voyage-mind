from __future__ import annotations

import argparse
import csv
import json
import statistics
import subprocess
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.api.services import _run_fixture_evaluation_scenario
from app.domain.schemas import TripRequest
from app.evaluation.datasets import dataset_sha256, load_dataset, select_evaluation_scenarios
from app.evaluation.trajectory import build_evaluation_trajectory
from app.planning.optimizer import (
    NoFeasiblePlan,
    _canonical_city,
    _confirmed_preferred_cities,
    optimize_itinerary,
)

STRATEGIES = ("DETERMINISTIC_OR_TOOLS_BASELINE", "LANGGRAPH_FIXTURE_AGENT")


def current_source_sha() -> str:
    dirty = subprocess.run(
        ["git", "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if dirty:
        raise RuntimeError("Commit all source and dataset changes before creating reproducibility results.")
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()


def execute_scenario(scenario: dict[str, Any], strategy: str) -> dict[str, Any]:
    request = TripRequest.model_validate(scenario["request"])
    if strategy == "LANGGRAPH_FIXTURE_AGENT":
        result = _run_fixture_evaluation_scenario(scenario, request)
        solver_outcome = result.get("solver_outcome")
        if result.get("status") == "awaiting_clarification":
            solver_outcome = "INSUFFICIENT_DATA"
        itinerary = result.get("itinerary") or {}
        checks = result.get("validation_results", [])
        assessments = itinerary.get("constraint_assessments", [])
        cities = [day["city"] for day in itinerary.get("days", [])]
        return {
            "solver_outcome": solver_outcome,
            "success_status": result.get("status") == "completed",
            "final_status": result.get("status", "failed"),
            "checks": checks,
            "assessments": assessments,
            "cities": cities,
            "tool_call_count": int(result.get("tool_call_count", 0)),
            "model_call_count": 0,
            "agent_call_count": int(result.get("step", 0)),
            "fixture_decision_step_count": int(result.get("step", 0)),
            "observations": result.get("observations", []),
            "trajectory_events": result.get("trajectory_events", []),
            "failure_reason": result.get("failure_reason"),
        }
    try:
        itinerary = optimize_itinerary(request)
        checks = [check.model_dump(mode="json") for check in itinerary.constraint_checks]
        return {
            "solver_outcome": itinerary.solver_outcome,
            "success_status": all(check["passed"] for check in checks),
            "checks": checks,
            "assessments": [item.model_dump(mode="json") for item in itinerary.constraint_assessments],
            "cities": [day.city for day in itinerary.days],
            "tool_call_count": 0,
            "model_call_count": 0,
            "agent_call_count": 0,
            "fixture_decision_step_count": 0,
            "observations": [],
            "trajectory_events": [],
            "failure_reason": None,
        }
    except NoFeasiblePlan as error:
        return {
            "solver_outcome": error.outcome,
            "success_status": False,
            "checks": [check.model_dump(mode="json") for check in error.checks],
            "assessments": [],
            "cities": [],
            "tool_call_count": 0,
            "model_call_count": 0,
            "agent_call_count": 0,
            "fixture_decision_step_count": 0,
            "observations": [],
            "trajectory_events": [],
            "failure_reason": str(error),
        }


def has_hard_constraint_violation(result: dict[str, Any]) -> bool:
    """Count violations only when a candidate itinerary was actually produced."""
    return bool(result["cities"]) and any(not check["passed"] for check in result["checks"])


def _duplicate_tool_call_count(observations: list[dict[str, Any]]) -> int:
    counts = Counter(
        (item.get("name"), json.dumps(item.get("arguments", {}), sort_keys=True, default=str))
        for item in observations
    )
    return sum(count - 1 for count in counts.values() if count > 1)


def candidate_constraint_check(
    result: dict[str, Any],
    check_map: dict[str, bool],
    name: str,
    fallback_name: str | None = None,
) -> bool | None:
    """Do not score infeasibility diagnostics as checks on a returned itinerary."""
    if not result["cities"]:
        return None
    if name in check_map:
        return check_map[name]
    return check_map.get(fallback_name) if fallback_name else None


def evaluate(dataset_version: str, strategy: str, split: str | None) -> dict[str, Any]:
    dataset = load_dataset(dataset_version)
    normalized_split = split.upper() if split else "ALL"
    selected = select_evaluation_scenarios(dataset, normalized_split)
    source_sha = current_source_sha()
    rows: list[dict[str, Any]] = []
    for scenario in selected:
        started = time.perf_counter()
        run_id = str(uuid4())
        request = TripRequest.model_validate(scenario["request"])
        result = execute_scenario(scenario, strategy)
        expected_outcomes = scenario.get("expected_solver_outcomes", [])
        outcome_correct = result["solver_outcome"] in expected_outcomes
        expected_unknown = set(scenario.get("unverified_constraints", []))
        assessment_map = {item.get("name"): item.get("status") for item in result["assessments"]}
        unknown_preserved = (
            all(assessment_map.get(name) == "UNVERIFIED" for name in expected_unknown)
            if expected_unknown
            else None
        )
        observations = result["observations"]
        failure_recovered = None
        injection = scenario.get("failure_injection") or {}
        expected_recovery_match = None
        if injection:
            matching = [item for item in observations if item.get("name") == injection.get("tool_name")]
            failure_recovered = any(item.get("status") == "failed" for item in matching) and any(
                item.get("status") == "succeeded" for item in matching
            )
            if strategy == "LANGGRAPH_FIXTURE_AGENT":
                expected_recovery_match = failure_recovered == scenario.get("expected_tool_recovered")

        replan_success = None
        replan_result: dict[str, Any] | None = None
        if scenario.get("replan_request"):
            replan_scenario = {**scenario, "request": scenario["replan_request"], "failure_injection": {}}
            replan_result = execute_scenario(replan_scenario, strategy)
            closed_place = scenario["environment_change"]["place"].casefold()
            replan_success = (
                replan_result["solver_outcome"] in scenario.get("expected_replan_outcomes", expected_outcomes)
                and closed_place not in {city.casefold() for city in replan_result["cities"]}
            )

        computed_task_success = outcome_correct and unknown_preserved is not False
        if replan_success is not None:
            computed_task_success = computed_task_success and replan_success
        if expected_recovery_match is not None:
            computed_task_success = computed_task_success and expected_recovery_match
        research_status = scenario.get("research_status", "SCORABLE_OFFLINE")
        scorable_offline = research_status == "SCORABLE_OFFLINE"
        task_success = computed_task_success if scorable_offline else False
        failure_category = (
            None
            if not scorable_offline or task_success
            else "tool_recovery_mismatch"
            if expected_recovery_match is False
            else "solver_outcome_mismatch"
            if not outcome_correct
            else "unverified_constraint_loss"
            if unknown_preserved is False
            else "replanning_failure"
            if replan_success is False
            else "hard_constraint_violation"
            if has_hard_constraint_violation(result)
            else "other"
        )
        trajectory_events = result.get("trajectory_events", [])
        if not trajectory_events:
            trajectory_events = [
                {
                    "sequence": 1,
                    "phase": "solver",
                    "status": "completed" if outcome_correct else "outcome_mismatch",
                    "solver_outcome": result["solver_outcome"],
                },
                {
                    "sequence": 2,
                    "phase": "independent_validation",
                    "status": "completed" if result["checks"] else "no_candidate",
                    "check_count": len(result["checks"]),
                    "passed_check_count": sum(bool(item.get("passed")) for item in result["checks"]),
                },
            ]
        trajectory = build_evaluation_trajectory(
            scenario=scenario,
            strategy=strategy,
            configuration={
                "selected_split": normalized_split,
                "solver": {"engine": "OR-Tools CP-SAT", "time_limit_seconds": 2, "workers": 1, "random_seed": 0},
                "model_mode": "FIXTURE_MODEL" if strategy == "LANGGRAPH_FIXTURE_AGENT" else "NOT_USED",
                "model_identifier": "fixture-nz-travel-v1" if strategy == "LANGGRAPH_FIXTURE_AGENT" else "NOT_USED",
                "model_call_count": 0,
                "data_mode": "SIMULATED_DATA",
            },
            state_transitions=trajectory_events,
            observations=result["observations"],
            candidate_cities=result["cities"],
            validation_results=result["checks"],
            solver_outcome=result["solver_outcome"],
            final_status=result.get(
                "final_status",
                "completed" if result["solver_outcome"] in expected_outcomes else "failed",
            ),
            task_success=task_success if scorable_offline else None,
            failure_category=failure_category,
        )
        check_map = {item["name"]: item["passed"] for item in result["checks"]}
        preferred_cities = _confirmed_preferred_cities(request)
        preference_satisfaction = None
        if preferred_cities:
            selected_cities: set[str] = set()
            for city in result["cities"]:
                try:
                    selected_cities.add(_canonical_city(city))
                except ValueError:
                    continue
            preference_satisfaction = bool(preferred_cities.intersection(selected_cities))
        rows.append(
            {
                "run_id": run_id,
                "scenario_id": scenario["id"],
                "split": scenario.get("split", "legacy"),
                "category": scenario["category"],
                "strategy": strategy,
                "success": task_success,
                "task_success": task_success if scorable_offline else None,
                "scorable_offline": scorable_offline,
                "research_status": research_status,
                "failure_category": failure_category,
                "trajectory": trajectory,
                "solver_outcome": result["solver_outcome"],
                "expected_solver_outcomes": expected_outcomes,
                "hard_constraint_violation": has_hard_constraint_violation(result),
                "budget_compliance": candidate_constraint_check(result, check_map, "budget_compliance"),
                "time_feasibility": candidate_constraint_check(result, check_map, "daily_driving_limit"),
                "route_feasibility": candidate_constraint_check(
                    result, check_map, "route_feasibility", "daily_driving_limit"
                ),
                "preference_satisfaction": preference_satisfaction,
                "primary_tool_call_count": result["tool_call_count"],
                "replanning_tool_call_count": int(replan_result["tool_call_count"]) if replan_result else 0,
                "tool_call_count": result["tool_call_count"]
                + (int(replan_result["tool_call_count"]) if replan_result else 0),
                "duplicate_tool_call_count": _duplicate_tool_call_count(result["observations"])
                + (_duplicate_tool_call_count(replan_result["observations"]) if replan_result else 0),
                "agent_call_count": result["agent_call_count"]
                + (int(replan_result["agent_call_count"]) if replan_result else 0),
                "model_call_count": result["model_call_count"],
                "fixture_decision_step_count": result["fixture_decision_step_count"]
                + (int(replan_result["fixture_decision_step_count"]) if replan_result else 0),
                "tool_failure_recovered": failure_recovered,
                "expected_tool_recovery_match": expected_recovery_match,
                "unverified_constraints_preserved": unknown_preserved,
                "replanning_success": replan_success,
                "input_tokens": "NOT_AVAILABLE_NO_MODEL_CALL",
                "output_tokens": "NOT_AVAILABLE_NO_MODEL_CALL",
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "estimated_cost_usd": "NOT_APPLICABLE_NO_MODEL_CALL",
                "data_mode": "SIMULATED_DATA",
                "failure_reason": result["failure_reason"],
            }
        )

    def rate(field: str, subset: list[dict[str, Any]]) -> float | None:
        measured = [
            row[field]
            for row in subset
            if row["scorable_offline"] and row[field] is not None
        ]
        return round(sum(bool(value) for value in measured) / len(measured), 4) if measured else None

    splits = sorted({row["split"] for row in rows})
    categories = sorted({row["category"] for row in rows})
    latencies = [float(row["latency_ms"]) for row in rows]
    untested_dimensions = dataset.get("methodology", {}).get("not_tested_dimensions", {})
    selected_untested_dimensions = {
        category: untested_dimensions[category]
        for category in categories
        if category in untested_dimensions
    }
    return {
        "run_id": str(uuid4()),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_git_sha": source_sha,
        "dataset_version": dataset_version,
        "dataset_sha256": dataset_sha256(dataset_version),
        "dataset_license": dataset["license"],
        "known_limitations": [
            "Route, schedule, cost, and provider observations in this evaluator are simulated.",
            "Fixture decisions are not live LLM quality or billing evidence.",
            "Memory and context controls are not applied by this planning evaluator.",
            *selected_untested_dimensions.values(),
        ],
        "not_tested_dimensions": selected_untested_dimensions,
        "strategy": strategy,
        "strategy_scope": (
            "Deterministic OR-Tools; no model calls."
            if strategy == "DETERMINISTIC_OR_TOOLS_BASELINE"
            else "LangGraph Fixture Model; deterministic fixture decisions, not live LLM evidence."
        ),
        "model_version": "NOT_USED" if strategy == "DETERMINISTIC_OR_TOOLS_BASELINE" else "fixture-nz-travel-v1",
        "prompt_version": "NOT_USED" if strategy == "DETERMINISTIC_OR_TOOLS_BASELINE" else "voyagemind-single-agent-v1",
        "seed": 0,
        "tool_configuration_version": "read-only-nz-tools-v1",
        "solver_configuration": {"engine": "OR-Tools CP-SAT", "time_limit_seconds": 2, "workers": 1, "random_seed": 0},
        "scenario_count": len(rows),
        "scored_scenario_count": sum(row["scorable_offline"] for row in rows),
        "not_tested_scenario_count": sum(not row["scorable_offline"] for row in rows),
        "selected_split": normalized_split,
        "split_counts": {name: sum(row["split"] == name for row in rows) for name in splits},
        "task_success_rate": rate("task_success", rows),
        "failure_categories": {
            category: sum(row["failure_category"] == category for row in rows)
            for category in sorted({row["failure_category"] for row in rows if row["failure_category"]})
        },
        "hard_constraint_violation_rate": rate("hard_constraint_violation", rows),
        "budget_compliance_rate": rate("budget_compliance", rows),
        "time_feasibility_rate": rate("time_feasibility", rows),
        "route_feasibility_rate": rate("route_feasibility", rows),
        "preference_satisfaction_rate": rate("preference_satisfaction", rows),
        "unverified_constraint_preservation_rate": rate("unverified_constraints_preserved", rows),
        "tool_failure_recovery_rate": rate("tool_failure_recovered", rows),
        "failure_recovery_rate": rate("tool_failure_recovered", rows),
        "expected_tool_recovery_accuracy": rate("expected_tool_recovery_match", rows),
        "expected_failure_recovery_match_rate": rate("expected_tool_recovery_match", rows),
        "replanning_success_rate": rate("replanning_success", rows),
        "split_success_rates": {
            name: rate("task_success", [row for row in rows if row["split"] == name]) for name in splits
        },
        "category_success_rates": {
            name: rate("task_success", [row for row in rows if row["category"] == name]) for name in categories
        },
        "mean_latency_ms": round(statistics.mean(latencies), 2) if latencies else None,
        "median_latency_ms": round(statistics.median(latencies), 2) if latencies else None,
        "p95_latency_ms": round(sorted(latencies)[max(0, int(len(latencies) * 0.95) - 1)], 2) if latencies else None,
        "mean_tool_call_count": round(statistics.mean(int(row["tool_call_count"]) for row in rows), 2) if rows else None,
        "total_tool_call_count": sum(int(row["tool_call_count"]) for row in rows),
        "mean_duplicate_tool_call_count": round(
            statistics.mean(int(row["duplicate_tool_call_count"]) for row in rows), 3
        ) if rows else None,
        "total_duplicate_tool_call_count": sum(int(row["duplicate_tool_call_count"]) for row in rows),
        "mean_agent_call_count": round(statistics.mean(int(row["agent_call_count"]) for row in rows), 3) if rows else None,
        "total_agent_call_count": sum(int(row["agent_call_count"]) for row in rows),
        "agent_call_count_definition": "single-agent fixture decision steps; deterministic fixture logic, not live model calls",
        "mean_fixture_decision_step_count": round(
            statistics.mean(int(row["fixture_decision_step_count"]) for row in rows), 3
        ) if rows else None,
        "total_model_call_count": sum(int(row["model_call_count"]) for row in rows),
        "total_fixture_decision_step_count": sum(int(row["fixture_decision_step_count"]) for row in rows),
        "model_call_count": 0,
        "input_tokens": "NOT_AVAILABLE_NO_MODEL_CALL",
        "output_tokens": "NOT_AVAILABLE_NO_MODEL_CALL",
        "estimated_cost_usd": "NOT_APPLICABLE_NO_MODEL_CALL",
        "live_model_validation": "NOT_TESTED",
        "results": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run offline VoyageMind planning research evaluations.")
    parser.add_argument("--dataset", default="planning-research-v1")
    parser.add_argument(
        "--split",
        type=str.upper,
        choices=("ALL", "TRAIN", "DEVELOPMENT", "VALIDATION", "HELD_OUT_TEST"),
    )
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--strategy", choices=STRATEGIES + ("both",), default="both")
    arguments = parser.parse_args()
    output_dir = Path(arguments.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    strategies = STRATEGIES if arguments.strategy == "both" else (arguments.strategy,)
    for strategy in strategies:
        result = evaluate(arguments.dataset, strategy, arguments.split)
        stem = f"{arguments.dataset}-{strategy.lower()}-{arguments.split or 'all'}"
        json_path = output_dir / f"{stem}.json"
        csv_path = output_dir / f"{stem}.csv"
        json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
            columns = [key for key in result["results"][0]] if result["results"] else []
            writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            for row in result["results"]:
                writer.writerow(
                    {
                        key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value
                        for key, value in row.items()
                    }
                )
        print(
            json.dumps(
                {
                    "strategy": strategy,
                    "dataset": arguments.dataset,
                    "split": arguments.split or "all",
                    "scenario_count": result["scenario_count"],
                    "task_success_rate": result["task_success_rate"],
                    "source_git_sha": result["source_git_sha"],
                    "json": str(json_path),
                    "csv": str(csv_path),
                },
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    main()
