from __future__ import annotations

import math
import os
import statistics
import time
from datetime import datetime, timezone
from typing import Any

from app.agent.multi_agent import (
    AGENT_CONTRACTS,
    MULTI_AGENT_PATTERNS,
    SharedBatchLedger,
    run_multi_agent_pattern,
)
from app.domain.schemas import TripRequest
from app.evaluation.datasets import dataset_sha256, load_dataset
from app.planning.optimizer import _canonical_city, _confirmed_preferred_cities

DEFAULT_TOOL_BUDGET = 8
DEFAULT_AGENT_BUDGET = 24
PARALLEL_EFFICIENCY_DEFINITION = (
    "sum of measured local worker service time divided by (worker span × workers with recorded service time); "
    "CPU-only deterministic tools make this a scheduling diagnostic, not travel-provider speedup"
)
WORKER_TIMEOUT_SEMANTICS = (
    "the coordinator returns at the configured deadline and requests future cancellation; "
    "Python cannot forcibly stop an already-running synchronous tool, so each blocking adapter must also set its own I/O timeout"
)


def _rate(rows: list[dict[str, Any]], key: str) -> float | None:
    values = [row["metrics"][key] for row in rows if row.get("metrics", {}).get(key) is not None]
    return round(sum(bool(value) for value in values) / len(values), 4) if values else None


def _check_metrics(result: dict[str, Any], preference_satisfaction: bool | None) -> dict[str, bool | None]:
    checks = result.get("validation_results", [])
    if not result.get("cities"):
        return {
            "hard_constraint_satisfaction": None,
            "budget_compliance": None,
            "time_feasibility": None,
            "route_feasibility": None,
            "preference_satisfaction": None,
            "exclusion_compliance": None,
        }
    check_map = {item["name"]: item["passed"] for item in checks}
    return {
        "hard_constraint_satisfaction": all(check_map.values()) if check_map else None,
        "budget_compliance": check_map.get("budget_compliance"),
        "time_feasibility": check_map.get("daily_driving_limit"),
        "route_feasibility": check_map.get("route_feasibility", check_map.get("daily_driving_limit")),
        "preference_satisfaction": preference_satisfaction,
        "exclusion_compliance": check_map.get("excluded_places"),
    }


def _run_case(
    pattern: str,
    scenario: dict[str, Any],
    request: TripRequest,
    batch_ledger: SharedBatchLedger,
) -> dict[str, Any]:
    return run_multi_agent_pattern(pattern, request, scenario, batch_ledger=batch_ledger)


def evaluate_multi_agent_dataset(
    dataset_version: str,
    pattern: str,
    *,
    source_git_sha: str | None = None,
) -> dict[str, Any]:
    if pattern not in MULTI_AGENT_PATTERNS:
        raise ValueError(f"Unknown multi-agent pattern: {pattern}")
    if dataset_version != "planning-research-v1":
        raise ValueError("Multi-agent comparison currently requires the shared planning-research-v1 task environment.")
    dataset = load_dataset(dataset_version)
    execution_count = len(dataset["scenarios"]) + sum(
        isinstance(scenario.get("replan_request"), dict) for scenario in dataset["scenarios"]
    )
    batch_ledger = SharedBatchLedger(
        max_tool_calls=DEFAULT_TOOL_BUDGET * execution_count,
        max_agent_calls=DEFAULT_AGENT_BUDGET * execution_count,
    )
    rows: list[dict[str, Any]] = []
    for scenario in dataset["scenarios"]:
        started = time.perf_counter()
        request = TripRequest.model_validate(scenario["request"])
        result = _run_case(pattern, scenario, request, batch_ledger)
        expected_outcomes = scenario.get("expected_solver_outcomes", [])
        outcome_correct = result.get("solver_outcome") in expected_outcomes
        expected_unverified = set(scenario.get("unverified_constraints", []))
        assessments = result.get("constraint_assessments", [])
        assessment_map = {item.get("name"): item.get("status") for item in assessments}
        unknown_preserved = (
            all(assessment_map.get(name) == "UNVERIFIED" for name in expected_unverified)
            if expected_unverified
            else None
        )

        injection = scenario.get("failure_injection") or {}
        failure_recovered: bool | None = None
        recovery_match: bool | None = None
        if injection:
            attempts = [
                item for item in result.get("observations", [])
                if item.get("name") == injection.get("tool_name")
            ]
            failure_recovered = any(item.get("status") != "succeeded" for item in attempts) and any(
                item.get("status") == "succeeded" for item in attempts
            )
            expected_recovered = scenario.get("expected_tool_recovered")
            recovery_match = failure_recovered == expected_recovered if isinstance(expected_recovered, bool) else None

        replan_success: bool | None = None
        replanned: dict[str, Any] | None = None
        replan_request_data = scenario.get("replan_request")
        if isinstance(replan_request_data, dict):
            replan_scenario = {**scenario, "failure_injection": {}}
            replanned = _run_case(
                pattern,
                replan_scenario,
                TripRequest.model_validate(replan_request_data),
                batch_ledger,
            )
            expected_replan_outcomes = scenario.get("expected_replan_outcomes", expected_outcomes)
            closed_place = str((scenario.get("environment_change") or {}).get("place") or "").casefold()
            replan_cities = {city.casefold() for city in replanned.get("cities", [])}
            replan_success = (
                replanned.get("solver_outcome") in expected_replan_outcomes
                and (not closed_place or closed_place not in replan_cities)
            )

        preferred_cities = _confirmed_preferred_cities(request)
        selected_cities: set[str] = set()
        for city in result.get("cities", []):
            try:
                selected_cities.add(_canonical_city(city))
            except ValueError:
                continue
        preference_satisfaction = (
            bool(preferred_cities.intersection(selected_cities)) if preferred_cities else None
        )
        candidate_available = bool(result.get("cities"))
        hard_constraint_violation = candidate_available and any(
            not item["passed"] for item in result.get("validation_results", [])
        )
        task_success = outcome_correct and unknown_preserved is not False
        if replan_success is not None:
            task_success = task_success and replan_success
        if recovery_match is not None:
            task_success = task_success and recovery_match
        latency_ms = round((time.perf_counter() - started) * 1000, 3)
        metrics = {
            "task_success": task_success,
            "hard_constraint_violation": hard_constraint_violation,
            "solver_outcome": result.get("solver_outcome"),
            "expected_solver_outcomes": expected_outcomes,
            "infeasible_detection_correct": outcome_correct,
            "unverified_constraints_preserved": unknown_preserved,
            "primary_tool_call_count": result["tool_call_count"],
            "replanning_tool_call_count": int(replanned["tool_call_count"]) if replanned else 0,
            "tool_call_count": result["tool_call_count"] + (int(replanned["tool_call_count"]) if replanned else 0),
            "primary_duplicate_tool_call_count": result["duplicate_tool_call_count"],
            "replanning_duplicate_tool_call_count": int(replanned["duplicate_tool_call_count"]) if replanned else 0,
            "duplicate_tool_call_count": result["duplicate_tool_call_count"]
            + (int(replanned["duplicate_tool_call_count"]) if replanned else 0),
            "primary_agent_call_count": result["agent_call_count"],
            "replanning_agent_call_count": int(replanned["agent_call_count"]) if replanned else 0,
            "agent_call_count": result["agent_call_count"] + (int(replanned["agent_call_count"]) if replanned else 0),
            "specialist_call_count": result["specialist_call_count"]
            + (int(replanned["specialist_call_count"]) if replanned else 0),
            "supervisor_turn_count": result["supervisor_turn_count"]
            + (int(replanned["supervisor_turn_count"]) if replanned else 0),
            "model_call_count": 0,
            "synthetic_context_char_count": result["synthetic_context_char_count"]
            + (int(replanned["synthetic_context_char_count"]) if replanned else 0),
            "synthetic_context_token_estimate": result["synthetic_context_token_estimate"]
            + (int(replanned["synthetic_context_token_estimate"]) if replanned else 0),
            "parallel_efficiency": result["parallel_efficiency"],
            "replanning_parallel_efficiency": replanned["parallel_efficiency"] if replanned else None,
            "latency_ms": latency_ms,
            "data_mode": "SIMULATED_DATA",
            **_check_metrics(result, preference_satisfaction),
            "initial_state_feasible": None,
            "replanning_success": replan_success,
            "tool_failure_recovered": failure_recovered,
            "expected_tool_recovery_match": recovery_match,
            "worker_statuses": [
                {"role": item.get("role"), "status": item.get("status"), "attempt_count": item.get("attempt_count", 1)}
                for item in result.get("worker_results", [])
            ],
        }
        failures = [
            f"{item['name']} failed: {item.get('result', {}).get('error', 'tool error')}"
            for item in result.get("observations", [])
            if item.get("status") != "succeeded"
        ]
        if result.get("failure_reason"):
            failures.insert(0, str(result["failure_reason"]))
        rows.append(
            {
                "scenario_id": scenario["id"],
                "split": scenario.get("split", "legacy"),
                "category": scenario["category"],
                "pattern": pattern,
                "success": task_success,
                "metrics": metrics,
                "failure_details": failures,
                "latency_ms": latency_ms,
            }
        )

    latencies = [float(row["latency_ms"]) for row in rows]
    numeric_efficiencies = [
        float(row["metrics"][key])
        for row in rows
        for key in ("parallel_efficiency", "replanning_parallel_efficiency")
        if row["metrics"][key] is not None
    ]
    splits = sorted({str(row["split"]) for row in rows})
    categories = sorted({str(row["category"]) for row in rows})
    injected_rows = [row for row in rows if row["metrics"]["tool_failure_recovered"] is not None]
    batch_usage = batch_ledger.snapshot()
    summary = {
        "scenario_count": len(rows),
        "pattern": pattern,
        "source_git_sha": source_git_sha or os.environ.get("VOYAGEMIND_SOURCE_GIT_SHA") or "NOT_RECORDED",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset_version": dataset_version,
        "dataset_sha256": dataset_sha256(dataset_version),
        "dataset_license": dataset["license"],
        "split_counts": {split: sum(row["split"] == split for row in rows) for split in splits},
        "task_success_rate": _rate(rows, "task_success"),
        "hard_constraint_violation_rate": _rate(rows, "hard_constraint_violation"),
        "budget_compliance_rate": _rate(rows, "budget_compliance"),
        "time_feasibility_rate": _rate(rows, "time_feasibility"),
        "route_feasibility_rate": _rate(rows, "route_feasibility"),
        "preference_satisfaction_rate": _rate(rows, "preference_satisfaction"),
        "unverified_constraint_preservation_rate": _rate(rows, "unverified_constraints_preserved"),
        "failure_recovery_rate": _rate(rows, "tool_failure_recovered"),
        "failure_recovery_case_count": len(injected_rows),
        "expected_failure_recovery_match_rate": _rate(rows, "expected_tool_recovery_match"),
        "replanning_success_rate": _rate(rows, "replanning_success"),
        "category_success_rates": {
            category: _rate([row for row in rows if row["category"] == category], "task_success")
            for category in categories
        },
        "split_success_rates": {
            split: _rate([row for row in rows if row["split"] == split], "task_success")
            for split in splits
        },
        "total_agent_call_count": batch_usage["agent_call_count"],
        "mean_agent_call_count": round(statistics.mean(int(row["metrics"]["agent_call_count"]) for row in rows), 3),
        "agent_call_count_definition": "reserved specialist, supervisor, solver, assembly, and validation node invocations; not LLM calls",
        "total_specialist_call_count": sum(int(row["metrics"]["specialist_call_count"]) for row in rows),
        "total_tool_call_count": batch_usage["tool_call_count"],
        "mean_tool_call_count": round(statistics.mean(int(row["metrics"]["tool_call_count"]) for row in rows), 3),
        "total_duplicate_tool_call_count": sum(int(row["metrics"]["duplicate_tool_call_count"]) for row in rows),
        "mean_duplicate_tool_call_count": round(
            statistics.mean(int(row["metrics"]["duplicate_tool_call_count"]) for row in rows), 3
        ),
        "total_model_call_count": 0,
        "mean_synthetic_context_token_estimate": round(
            statistics.mean(int(row["metrics"]["synthetic_context_token_estimate"]) for row in rows), 3
        ),
        "synthetic_token_estimate_method": "serialized structured worker/context characters divided by four; not model token usage",
        "mean_latency_ms": round(statistics.mean(latencies), 3) if latencies else None,
        "median_latency_ms": round(statistics.median(latencies), 3) if latencies else None,
        "p95_latency_ms": round(sorted(latencies)[max(0, math.ceil(len(latencies) * 0.95) - 1)], 3) if latencies else None,
        "mean_parallel_efficiency": round(statistics.mean(numeric_efficiencies), 4) if numeric_efficiencies else None,
        "parallel_efficiency_definition": PARALLEL_EFFICIENCY_DEFINITION,
        "worker_timeout_semantics": WORKER_TIMEOUT_SEMANTICS,
        "shared_budget_per_scenario": {
            "max_tool_calls": DEFAULT_TOOL_BUDGET,
            "max_agent_calls": DEFAULT_AGENT_BUDGET,
            "workers_share_one_ledger": True,
        },
        "shared_batch_budget": {
            **batch_usage,
            "workers_share_one_ledger": True,
            "budget_basis": "per-scenario limits multiplied by primary and dynamic-replan execution count",
        },
        "worker_contract_roles": [contract.label for role, contract in AGENT_CONTRACTS.items() if role != "supervisor"],
        "tool_configuration_version": "read-only-nz-tools-v1",
        "model_call_count": 0,
        "input_tokens": "NOT_AVAILABLE_NO_MODEL_CALL",
        "output_tokens": "NOT_AVAILABLE_NO_MODEL_CALL",
        "estimated_cost_usd": "NOT_APPLICABLE_NO_MODEL_CALL",
        "live_model_validation": "NOT_TESTED",
        "data_mode": "SIMULATED_DATA",
    }
    return {"summary": summary, "results": rows}
