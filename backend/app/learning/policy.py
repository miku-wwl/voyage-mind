from __future__ import annotations

from collections import defaultdict
from typing import Any

STRATEGIES = (
    "DETERMINISTIC_OR_TOOLS_BASELINE",
    "LANGGRAPH_FIXTURE_AGENT",
    "MULTI_AGENT_SEQUENTIAL_SPECIALISTS",
    "MULTI_AGENT_SUPERVISOR_WORKERS",
    "MULTI_AGENT_PARALLEL_RESEARCH",
)
FIXED_STRATEGY = "DETERMINISTIC_OR_TOOLS_BASELINE"


def train_category_router(rows_by_strategy: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Fit a transparent category-keyed empirical reward router from TRAIN observations."""
    reward_samples: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    training_scenario_ids: set[str] = set()
    for strategy, rows in rows_by_strategy.items():
        if strategy not in STRATEGIES:
            raise ValueError(f"Unsupported strategy: {strategy}")
        for row in rows:
            metrics = row.get("metrics", {})
            if str(metrics.get("split", "")).upper() != "TRAIN":
                raise ValueError("Policy learning accepts TRAIN rows only.")
            if not metrics.get("scorable_offline", False):
                continue
            reward = metrics.get("reward", {}).get("value")
            category = metrics.get("category")
            if not isinstance(category, str) or not isinstance(reward, (int, float)):
                continue
            reward_samples[category][strategy].append(float(reward))
            training_scenario_ids.add(str(row.get("scenario_id", "")))
    if not reward_samples:
        raise ValueError("No scorable TRAIN reward observations are available.")

    category_strategy: dict[str, str] = {}
    category_means: dict[str, dict[str, float]] = {}
    category_support: dict[str, dict[str, int]] = {}
    for category, by_strategy in sorted(reward_samples.items()):
        means = {
            strategy: sum(values) / len(values)
            for strategy, values in sorted(by_strategy.items())
        }
        # Stable tie-breaker keeps the deterministic baseline preferred on exact ties.
        best = max(STRATEGIES, key=lambda strategy: (means.get(strategy, -2.0), strategy == FIXED_STRATEGY, strategy))
        category_strategy[category] = best
        category_means[category] = {key: round(value, 4) for key, value in means.items()}
        category_support[category] = {key: len(values) for key, values in sorted(by_strategy.items())}
    return {
        "algorithm": "TABULAR_CONTEXTUAL_EMPIRICAL_REWARD_ROUTER",
        "context_features": ["scenario_category"],
        "training_split": "TRAIN",
        "training_scenario_count": len(training_scenario_ids),
        "category_strategy": category_strategy,
        "category_mean_reward": category_means,
        "category_support": category_support,
        "fallback_strategy": FIXED_STRATEGY,
        "weights_updated": False,
    }


def rule_based_strategy(scenario: dict[str, Any]) -> str:
    """A fixed, inspectable heuristic baseline using request shape only."""
    if scenario.get("failure_injection"):
        return "LANGGRAPH_FIXTURE_AGENT"
    if isinstance(scenario.get("replan_request"), dict):
        return "MULTI_AGENT_SEQUENTIAL_SPECIALISTS"
    request = scenario.get("request", {})
    duration = int(request.get("duration_days", 0) or 0)
    destinations = len(request.get("must_visit", []) or [])
    if duration >= 7 or destinations >= 4:
        return "MULTI_AGENT_PARALLEL_RESEARCH"
    return FIXED_STRATEGY

