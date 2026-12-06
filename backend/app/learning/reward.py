from __future__ import annotations

from typing import Any

REWARD_VERSION = "voyagemind-reward-v1"
REWARD_WEIGHTS = {
    "task_completion": 0.25,
    "hard_constraint_satisfaction": 0.30,
    "budget_compliance": 0.10,
    "time_feasibility": 0.10,
    "route_feasibility": 0.05,
    "preference_satisfaction": 0.05,
    "tool_efficiency": 0.05,
    "cost_efficiency": 0.05,
    "replanning_quality": 0.05,
}


def compute_reward(
    metrics: dict[str, Any],
    *,
    candidate_available: bool,
    task_requires_candidate: bool = True,
    max_tool_calls: int = 8,
    cost_budget_usd: float | None = None,
) -> dict[str, Any]:
    """Calculate a bounded reward while making hard violations non-compensable."""
    scorable = bool(metrics.get("scorable_offline", True))
    if not scorable:
        return {
            "version": REWARD_VERSION,
            "status": "NOT_SCORED",
            "value": None,
            "hard_gate": "NOT_TESTED",
            "components": {},
            "weights": REWARD_WEIGHTS,
        }

    components: dict[str, dict[str, Any]] = {}

    def add(name: str, value: float | None, note: str) -> None:
        if value is not None:
            components[name] = {
                "value": round(max(0.0, min(1.0, value)), 4),
                "weight": REWARD_WEIGHTS[name],
                "note": note,
            }

    task_success = metrics.get("task_success")
    add("task_completion", float(task_success) if isinstance(task_success, bool) else None, "Correct task outcome.")

    hard_satisfaction = metrics.get("hard_constraint_satisfaction")
    hard_violation = metrics.get("hard_constraint_violation") is True or hard_satisfaction is False
    if candidate_available and isinstance(hard_satisfaction, bool):
        add("hard_constraint_satisfaction", float(hard_satisfaction), "Independent hard-constraint checks.")

    for key in ("budget_compliance", "time_feasibility", "route_feasibility", "preference_satisfaction"):
        value = metrics.get(key)
        add(key, float(value) if isinstance(value, bool) else None, "Observed evaluation metric.")

    tool_count = metrics.get("tool_call_count")
    if isinstance(tool_count, (int, float)) and tool_count >= 0:
        denominator = max(1, max_tool_calls)
        add("tool_efficiency", 1.0 - min(float(tool_count) / denominator, 1.0), "Lower bounded tool use scores higher.")

    estimated_cost = metrics.get("estimated_cost_usd")
    if isinstance(estimated_cost, (int, float)) and cost_budget_usd and cost_budget_usd > 0:
        add("cost_efficiency", 1.0 - min(float(estimated_cost) / cost_budget_usd, 1.0), "Measured cost relative to configured budget.")

    replanning = metrics.get("replanning_success")
    add("replanning_quality", float(replanning) if isinstance(replanning, bool) else None, "Observed replanning outcome.")

    active_weight = sum(float(item["weight"]) for item in components.values())
    weighted_score = (
        sum(float(item["value"]) * float(item["weight"]) for item in components.values()) / active_weight
        if active_weight
        else 0.0
    )
    value = 2.0 * weighted_score - 1.0
    gate = "OPEN"
    if hard_violation:
        value = -1.0
        gate = "HARD_CONSTRAINT_VIOLATION"
    elif not candidate_available and task_requires_candidate:
        value = min(value, -0.25)
        gate = "NO_CANDIDATE_PLAN"

    return {
        "version": REWARD_VERSION,
        "status": "SCORED",
        "value": round(max(-1.0, min(1.0, value)), 4),
        "hard_gate": gate,
        "components": components,
        "weights": REWARD_WEIGHTS,
        "method": "weighted mean of observed normalized components mapped to [-1, 1]; hard constraints are a non-compensable gate",
    }
