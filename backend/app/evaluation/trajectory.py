from __future__ import annotations

from typing import Any

_TOOL_RESULT_KEYS = (
    "error",
    "data_mode",
    "count",
    "city",
    "name",
    "route",
    "distance_m",
    "travel_minutes",
    "weather",
    "forecast",
    "source",
)


def summarize_tool_observation(observation: dict[str, Any]) -> dict[str, Any]:
    result = observation.get("result")
    if isinstance(result, dict):
        summary = {key: result[key] for key in _TOOL_RESULT_KEYS if key in result}
        if "items" in result and isinstance(result["items"], list):
            summary["item_count"] = len(result["items"])
    elif isinstance(result, list):
        summary = {"item_count": len(result)}
    else:
        summary = {"result_type": type(result).__name__}
    return {
        "tool": observation.get("name"),
        "arguments": observation.get("arguments", {}),
        "status": observation.get("status"),
        "duration_ms": observation.get("duration_ms"),
        "data_mode": observation.get("data_mode", "SIMULATED_DATA"),
        "result_summary": summary,
    }


def build_evaluation_trajectory(
    *,
    scenario: dict[str, Any],
    strategy: str,
    configuration: dict[str, Any],
    state_transitions: list[dict[str, Any]],
    observations: list[dict[str, Any]],
    candidate_cities: list[str],
    validation_results: list[dict[str, Any]],
    solver_outcome: str | None,
    final_status: str,
    task_success: bool | None,
    failure_category: str | None,
    reward: dict[str, Any] | None = None,
) -> dict[str, Any]:
    request = scenario.get("request", {})
    return {
        "task": {
            "scenario_id": scenario.get("id"),
            "category": scenario.get("category"),
            "split": scenario.get("split"),
            "goal": request.get("goal"),
        },
        "agent_configuration": {"strategy": strategy, **configuration},
        "state_transitions": state_transitions,
        "tool_calls": [summarize_tool_observation(item) for item in observations],
        "candidate_plan": {"cities": candidate_cities, "day_count": len(candidate_cities)},
        "validation": validation_results,
        "reward_components": reward or {"status": "NOT_CONFIGURED"},
        "final_outcome": {
            "status": final_status,
            "solver_outcome": solver_outcome,
            "task_success": task_success,
            "failure_category": failure_category,
        },
        "reasoning_capture": "observable summaries only; hidden model chain-of-thought is not collected",
    }
