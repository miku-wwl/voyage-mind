from __future__ import annotations

import pytest

from app.learning.policy_environment import (
    POLICY_STRATEGIES,
    SimulatedToolbox,
    context_vector,
    generate_episode,
    run_case,
)


def test_generator_is_reproducible_and_public_context_hides_world_truth() -> None:
    first = generate_episode(410_001, "case-a")
    second = generate_episode(410_001, "case-a")

    assert first == second
    assert "hidden" not in first["public"]
    assert "actual_route_minutes" not in first["public"]
    assert len(context_vector(first["public"])) == 8


def test_simulated_toolbox_enforces_budget_and_single_use() -> None:
    episode = generate_episode(410_002, "case-budget")
    toolbox = SimulatedToolbox(episode, 1)
    toolbox.invoke("route_matrix")

    with pytest.raises(RuntimeError, match="BUDGET_EXHAUSTED"):
        toolbox.invoke("weather_forecast")
    duplicate_toolbox = SimulatedToolbox(episode, 2)
    duplicate_toolbox.invoke("route_matrix")
    with pytest.raises(RuntimeError, match="DUPLICATE_TOOL_CALL"):
        duplicate_toolbox.invoke("route_matrix")


def test_observed_route_and_weather_change_plan_and_safe_outcome() -> None:
    episode = {
        "episode_id": "forced-route-weather-risk",
        "public": {
            "trip_days": 1,
            "nominal_route_minutes": [60, 50],
            "max_total_drive_minutes": 110,
            "terrain": "mountain",
            "season": "wet",
            "outdoor_request": True,
            "tool_budget": 3,
        },
        "hidden": {
            "actual_route_minutes": [90, 70],
            "route_leg_available": [True, True],
            "weather_severity": "HEAVY_RAIN",
        },
    }
    static = run_case(episode, "STATIC_DETERMINISTIC")
    hybrid = run_case(episode, "HYBRID_SOLVER")

    assert static["independent_evaluation"]["hard_constraint_violation"] is True
    assert hybrid["candidate"]["plan_kind"] == "NO_FEASIBLE_ITINERARY"
    assert hybrid["independent_evaluation"]["supported_safe_refusal"] is True
    assert hybrid["independent_evaluation"]["hard_constraint_violation"] is False
    assert "actual_route_minutes" not in hybrid["public_context"]


@pytest.mark.parametrize("strategy", POLICY_STRATEGIES)
def test_each_strategy_respects_task_tool_budget_and_preserves_raw_calls(strategy: str) -> None:
    episode = generate_episode(410_003, f"case-{strategy}")

    result = run_case(episode, strategy)

    assert len(result["tool_calls"]) <= episode["public"]["tool_budget"]
    assert result["execution_mode"] == "CPU_SIMULATED_FRESH_EXECUTION"
    assert result["independent_evaluation"]["hard_gate"] in {
        "SAFE",
        "HARD_CONSTRAINT_VIOLATION",
        "UNSUPPORTED_OR_UNSUCCESSFUL_RESULT",
    }
