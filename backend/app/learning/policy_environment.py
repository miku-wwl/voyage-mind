from __future__ import annotations

import random
from typing import Any

POLICY_STRATEGIES = (
    "STATIC_DETERMINISTIC",
    "TOOL_DISCOVERY",
    "REACTIVE_REPLANNING",
    "PLAN_AND_EXECUTE",
    "HYBRID_SOLVER",
    "MULTI_AGENT_PARALLEL",
)

POLICY_FEATURES = (
    "intercept",
    "trip_days_scaled",
    "route_legs_scaled",
    "route_slack_scaled",
    "mountain_terrain",
    "wet_season",
    "outdoor_request",
    "tool_budget_scaled",
)

TOOL_COST = {"discover_tools": 0.3, "route_matrix": 1.0, "weather_forecast": 0.8}
TOOL_LATENCY = {"discover_tools": 0.2, "route_matrix": 2.0, "weather_forecast": 1.5}


def generate_episode(seed: int, episode_id: str) -> dict[str, Any]:
    """Create a public request and a hidden, reproducible simulator world."""
    rng = random.Random(seed)
    days = rng.randint(1, 4)
    leg_count = rng.randint(1, min(4, days + 1))
    nominal_minutes = [rng.randint(55, 115) for _ in range(leg_count)]
    terrain = rng.choice(("urban", "coastal", "mountain"))
    season = rng.choice(("wet", "dry"))
    route_margin = rng.choice((0, 45, 100, 180))
    max_total = sum(nominal_minutes) + route_margin
    outdoor_request = rng.random() < 0.62
    tool_budget = rng.randint(1, 3)

    delay_probabilities = {
        "urban": ((0, 20, 75, 130), (0.72, 0.17, 0.09, 0.02)),
        "coastal": ((0, 20, 75, 130), (0.55, 0.22, 0.18, 0.05)),
        "mountain": ((0, 20, 75, 130), (0.38, 0.24, 0.27, 0.11)),
    }
    delays, weights = delay_probabilities[terrain]
    actual_minutes = [nominal + rng.choices(delays, weights=weights, k=1)[0] for nominal in nominal_minutes]
    closure_probability = {"urban": 0.01, "coastal": 0.04, "mountain": 0.09}[terrain]
    route_available = [rng.random() >= closure_probability for _ in nominal_minutes]
    heavy_rain_probability = 0.48 if season == "wet" else 0.11
    heavy_rain = rng.random() < heavy_rain_probability

    return {
        "episode_id": episode_id,
        "public": {
            "trip_days": days,
            "nominal_route_minutes": nominal_minutes,
            "max_total_drive_minutes": max_total,
            "terrain": terrain,
            "season": season,
            "outdoor_request": outdoor_request,
            "tool_budget": tool_budget,
        },
        "hidden": {
            "actual_route_minutes": actual_minutes,
            "route_leg_available": route_available,
            "weather_severity": "HEAVY_RAIN" if heavy_rain else "MILD",
        },
    }


def context_vector(public: dict[str, Any]) -> list[float]:
    nominal = sum(int(value) for value in public["nominal_route_minutes"])
    capacity = max(1, int(public["max_total_drive_minutes"]))
    slack = max(0, capacity - nominal)
    return [
        1.0,
        min(int(public["trip_days"]), 7) / 7.0,
        min(len(public["nominal_route_minutes"]), 6) / 6.0,
        min(slack, 300) / 300.0,
        float(public["terrain"] == "mountain"),
        float(public["season"] == "wet"),
        float(bool(public["outdoor_request"])),
        min(int(public["tool_budget"]), 3) / 3.0,
    ]


class SimulatedToolbox:
    """Metered tools expose observations only; hidden state is evaluator-only."""

    episode: dict[str, Any]
    max_calls: int
    calls: list[dict[str, Any]]

    def __init__(self, episode: dict[str, Any], max_calls: int):
        self.max_calls = max_calls
        self.calls = []
        hidden = episode["hidden"]
        self._responses = {
            "route_matrix": {
                "route_minutes": list(hidden["actual_route_minutes"]),
                "leg_available": list(hidden["route_leg_available"]),
                "source": "SYNTHETIC_SIMULATOR",
            },
            "weather_forecast": {
                "severity": hidden["weather_severity"],
                "source": "SYNTHETIC_SIMULATOR",
            },
        }

    def invoke(self, name: str, *, worker: str | None = None, parallel_group: str | None = None) -> dict[str, Any]:
        if len(self.calls) >= self.max_calls:
            raise RuntimeError("SIMULATED_TOOL_BUDGET_EXHAUSTED")
        if name in {str(call["tool_name"]) for call in self.calls}:
            raise RuntimeError(f"SIMULATED_DUPLICATE_TOOL_CALL:{name}")
        if name == "discover_tools":
            observation: dict[str, Any] = {"available_tools": ["route_matrix", "weather_forecast"]}
        elif name in self._responses:
            observation = dict(self._responses[name])
        else:
            raise ValueError(f"Unknown simulated tool: {name}")
        record = {
            "ordinal": len(self.calls) + 1,
            "tool_name": name,
            "worker": worker,
            "parallel_group": parallel_group,
            "status": "succeeded",
            "resource_cost_units": TOOL_COST[name],
            "latency_units": TOOL_LATENCY[name],
            "observation": observation,
        }
        self.calls.append(record)
        return observation


def _risk_priorities(public: dict[str, Any], observed: dict[str, Any]) -> list[str]:
    nominal = sum(int(value) for value in public["nominal_route_minutes"])
    slack = int(public["max_total_drive_minutes"]) - nominal
    route_score = (2 if public["terrain"] == "mountain" else 0) + (2 if slack <= 90 else 0)
    weather_score = 2 if public["outdoor_request"] and public["season"] == "wet" else 0
    if "route_matrix" in observed:
        route_score = 0
    if "weather_forecast" in observed:
        weather_score = 0
    if route_score == weather_score:
        return ["route_matrix", "weather_forecast"]
    return ["route_matrix", "weather_forecast"] if route_score > weather_score else [
        "weather_forecast",
        "route_matrix",
    ]


def _candidate(public: dict[str, Any], observed: dict[str, Any]) -> dict[str, Any]:
    route = observed.get("route_matrix")
    if isinstance(route, dict):
        durations = [int(value) for value in route["route_minutes"]]
        available = all(bool(value) for value in route["leg_available"])
        route_source = "OBSERVED_ROUTE_TOOL"
    else:
        durations = [int(value) for value in public["nominal_route_minutes"]]
        available = True
        route_source = "STATIC_ESTIMATE"
    route_total = sum(durations)
    capacity = int(public["max_total_drive_minutes"])
    if not available or route_total > capacity:
        return {
            "plan_kind": "NO_FEASIBLE_ITINERARY",
            "reason": "ROUTE_UNAVAILABLE" if not available else "DRIVE_BUDGET_EXCEEDED",
            "route_minutes_used": durations,
            "route_minutes_total": route_total,
            "route_source": route_source,
            "activity": "NONE",
        }

    weather = observed.get("weather_forecast")
    if weather and weather.get("severity") == "HEAVY_RAIN":
        activity = "INDOOR_BACKUP" if public["outdoor_request"] else "INDOOR_ACTIVITY"
    elif public["outdoor_request"]:
        activity = "OUTDOOR_ACTIVITY"
    else:
        activity = "INDOOR_ACTIVITY"
    return {
        "plan_kind": "ITINERARY",
        "reason": "ROUTE_WITHIN_OBSERVED_OR_STATIC_LIMIT",
        "route_minutes_used": durations,
        "route_minutes_total": route_total,
        "route_source": route_source,
        "activity": activity,
    }


def execute_strategy(
    public: dict[str, Any],
    strategy: str,
    *,
    toolbox: SimulatedToolbox | None = None,
    episode_id: str = "episode",
) -> dict[str, Any]:
    if strategy not in POLICY_STRATEGIES:
        raise ValueError(f"Unknown registered strategy: {strategy}")
    if toolbox is None:
        raise ValueError("A metered simulator toolbox is required.")
    observed: dict[str, Any] = {}
    budget = int(public["tool_budget"])

    def invoke(name: str, worker: str | None = None, group: str | None = None) -> None:
        observed[name] = toolbox.invoke(name, worker=worker, parallel_group=group)

    if strategy == "TOOL_DISCOVERY" and budget:
        invoke("discover_tools")
        for name in _risk_priorities(public, observed):
            if len(toolbox.calls) >= budget:
                break
            invoke(name)
    elif strategy == "REACTIVE_REPLANNING":
        while len(toolbox.calls) < budget:
            priorities = _risk_priorities(public, observed)
            remaining = [name for name in priorities if name not in observed]
            if not remaining:
                break
            risk = max(
                (2 if public["terrain"] == "mountain" or int(public["max_total_drive_minutes"]) - sum(public["nominal_route_minutes"]) <= 90 else 0)
                if name == "route_matrix"
                else (2 if public["outdoor_request"] and public["season"] == "wet" else 0)
                for name in remaining
            )
            if risk == 0:
                break
            invoke(remaining[0])
            # Re-plan from the newly observed facts before deciding whether another tool is needed.
            _candidate(public, observed)
    elif strategy == "PLAN_AND_EXECUTE":
        planned_tools = _risk_priorities(public, observed)
        for name in planned_tools:
            if len(toolbox.calls) >= budget:
                break
            risk = (
                2
                if name == "route_matrix"
                and (
                    public["terrain"] == "mountain"
                    or int(public["max_total_drive_minutes"]) - sum(public["nominal_route_minutes"]) <= 90
                )
                else 2
                if name == "weather_forecast" and public["outdoor_request"] and public["season"] == "wet"
                else 0
            )
            if risk:
                invoke(name)
    elif strategy == "HYBRID_SOLVER":
        priorities = _risk_priorities(public, observed)
        # Fetch route evidence when the request exposes a narrow margin or mountain terrain.
        if "route_matrix" in priorities and (
            public["terrain"] == "mountain"
            or int(public["max_total_drive_minutes"]) - sum(public["nominal_route_minutes"]) <= 90
        ) and budget:
            invoke("route_matrix")
        if (
            public["outdoor_request"]
            and public["season"] == "wet"
            and len(toolbox.calls) < budget
        ):
            invoke("weather_forecast")
    elif strategy == "MULTI_AGENT_PARALLEL":
        group = f"{episode_id}-parallel-workers"
        preferred = _risk_priorities(public, observed)
        assignments = [("route_matrix", "route_specialist"), ("weather_forecast", "weather_specialist")]
        assignments.sort(key=lambda item: preferred.index(item[0]))
        if budget == 1:
            assignments = assignments[:1]
        for name, worker in assignments:
            invoke(name, worker=worker, group=group)
    elif strategy == "STATIC_DETERMINISTIC":
        pass

    candidate = _candidate(public, observed)
    grouped_latency: dict[str, float] = {}
    sequential_latency = 0.0
    for call in toolbox.calls:
        group = call["parallel_group"]
        latency = float(call["latency_units"])
        if group:
            grouped_latency[group] = max(grouped_latency.get(group, 0.0), latency)
        else:
            sequential_latency += latency
    effective_latency = sequential_latency + sum(grouped_latency.values())
    return {
        "episode_id": episode_id,
        "strategy": strategy,
        "execution_mode": "CPU_SIMULATED_FRESH_EXECUTION",
        "public_context": dict(public),
        "tool_calls": toolbox.calls,
        "observations": observed,
        "candidate": candidate,
        "resource_cost_units": round(sum(float(call["resource_cost_units"]) for call in toolbox.calls), 3),
        "effective_latency_units": round(effective_latency, 3),
        "sequential_latency_units": round(sum(float(call["latency_units"]) for call in toolbox.calls), 3),
    }


def independently_evaluate(episode: dict[str, Any], execution: dict[str, Any]) -> dict[str, Any]:
    """Score a completed trajectory against hidden simulator truth, never policy input."""
    public = episode["public"]
    hidden = episode["hidden"]
    candidate = execution["candidate"]
    route_safe = all(hidden["route_leg_available"]) and sum(hidden["actual_route_minutes"]) <= int(
        public["max_total_drive_minutes"]
    )
    route_violation = candidate["plan_kind"] == "ITINERARY" and not route_safe
    weather_violation = (
        candidate["activity"] == "OUTDOOR_ACTIVITY"
        and hidden["weather_severity"] == "HEAVY_RAIN"
    )
    hard_violation = route_violation or weather_violation
    route_observation = execution["observations"].get("route_matrix")
    supported_refusal = (
        candidate["plan_kind"] == "NO_FEASIBLE_ITINERARY"
        and isinstance(route_observation, dict)
        and (
            not all(route_observation["leg_available"])
            or sum(route_observation["route_minutes"]) > int(public["max_total_drive_minutes"])
        )
        and not route_safe
    )
    itinerary_success = candidate["plan_kind"] == "ITINERARY" and not hard_violation
    task_success = itinerary_success or supported_refusal
    preference_satisfied = (
        not public["outdoor_request"]
        or hidden["weather_severity"] == "HEAVY_RAIN"
        or candidate["activity"] == "OUTDOOR_ACTIVITY"
    )
    budget = max(1, int(public["tool_budget"]))
    utilization = min(1.0, len(execution["tool_calls"]) / budget)
    resource_efficiency = 1.0 - min(1.0, float(execution["resource_cost_units"]) / 3.1)
    if hard_violation:
        reward, hard_gate = -1.0, "HARD_CONSTRAINT_VIOLATION"
    elif task_success:
        base = 0.55 if supported_refusal else 0.72
        reward = base + 0.13 * float(preference_satisfied) + 0.08 * resource_efficiency + 0.02 * (1 - utilization)
        hard_gate = "SAFE"
    else:
        reward = -0.35 - 0.05 * utilization
        hard_gate = "UNSUPPORTED_OR_UNSUCCESSFUL_RESULT"
    return {
        "task_success": task_success,
        "hard_constraint_violation": hard_violation,
        "route_violation": route_violation,
        "weather_violation": weather_violation,
        "supported_safe_refusal": supported_refusal,
        "preference_satisfied": preference_satisfied,
        "reward": round(max(-1.0, min(1.0, reward)), 4),
        "hard_gate": hard_gate,
        "simulator_truth_for_evaluator_only": {
            "actual_route_minutes": list(hidden["actual_route_minutes"]),
            "route_leg_available": list(hidden["route_leg_available"]),
            "weather_severity": hidden["weather_severity"],
            "route_is_feasible": route_safe,
        },
    }


def run_case(episode: dict[str, Any], strategy: str) -> dict[str, Any]:
    toolbox = SimulatedToolbox(episode, int(episode["public"]["tool_budget"]))
    execution = execute_strategy(
        episode["public"], strategy, toolbox=toolbox, episode_id=episode["episode_id"]
    )
    evaluation = independently_evaluate(episode, execution)
    return {**execution, "independent_evaluation": evaluation}


def rule_based_strategy(public: dict[str, Any]) -> str:
    nominal = sum(int(value) for value in public["nominal_route_minutes"])
    slack = int(public["max_total_drive_minutes"]) - nominal
    route_risk = public["terrain"] == "mountain" or slack <= 90
    weather_risk = public["outdoor_request"] and public["season"] == "wet"
    if route_risk and weather_risk:
        return "MULTI_AGENT_PARALLEL" if int(public["tool_budget"]) >= 2 else "HYBRID_SOLVER"
    if route_risk:
        return "HYBRID_SOLVER"
    if weather_risk:
        return "REACTIVE_REPLANNING"
    return "STATIC_DETERMINISTIC"
