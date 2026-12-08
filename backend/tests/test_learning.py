from __future__ import annotations

import pytest

from app.api.learning import learning_summary
from app.learning.agent_lightning import HANDOFF_SCHEMA, build_agent_lightning_handoff
from app.learning.policy import FIXED_STRATEGY, STRATEGIES, train_category_router
from app.learning.reward import REWARD_VERSION, compute_reward


def test_learning_summary_distinguishes_open_v1_from_sealed_v2() -> None:
    summary = learning_summary()

    assert summary["held_out_test"] == "v2 SEALED; v1 OPENED"
    assert "not blind or independent" in summary["held_out_test_note"]


def test_hard_constraint_violation_is_a_non_compensable_reward_gate() -> None:
    reward = compute_reward(
        {
            "scorable_offline": True,
            "task_success": True,
            "hard_constraint_violation": True,
            "hard_constraint_satisfaction": False,
            "tool_call_count": 0,
            "estimated_cost_usd": 0,
        },
        candidate_available=True,
        task_requires_candidate=True,
        max_tool_calls=8,
        cost_budget_usd=1,
    )

    assert reward["version"] == REWARD_VERSION
    assert reward["hard_gate"] == "HARD_CONSTRAINT_VIOLATION"
    assert reward["value"] == -1.0


def test_missing_plan_cannot_earn_positive_reward_for_feasible_task() -> None:
    reward = compute_reward(
        {"scorable_offline": True, "task_success": False, "tool_call_count": 0},
        candidate_available=False,
        task_requires_candidate=True,
    )

    assert reward["hard_gate"] == "NO_CANDIDATE_PLAN"
    assert reward["value"] <= -0.25


def test_correct_infeasible_detection_is_not_penalized_as_missing_plan() -> None:
    reward = compute_reward(
        {"scorable_offline": True, "task_success": True, "tool_call_count": 1},
        candidate_available=False,
        task_requires_candidate=False,
    )

    assert reward["hard_gate"] == "OPEN"
    assert reward["value"] > 0


def test_unscored_scenarios_do_not_receive_synthetic_reward() -> None:
    reward = compute_reward(
        {"scorable_offline": False, "task_success": None},
        candidate_available=False,
    )

    assert reward["status"] == "NOT_SCORED"
    assert reward["value"] is None


def test_category_router_learns_from_train_rows_and_uses_fixed_tie_break() -> None:
    rows = {
        strategy: [
            {
                "scenario_id": "train-1",
                "metrics": {
                    "split": "TRAIN",
                    "category": "tight_budget",
                    "scorable_offline": True,
                    "reward": {"value": 0.8 if strategy == "LANGGRAPH_FIXTURE_AGENT" else 0.2},
                },
            }
        ]
        for strategy in STRATEGIES
    }
    policy = train_category_router(rows)

    assert policy["training_split"] == "TRAIN"
    assert policy["training_scenario_count"] == 1
    assert policy["category_strategy"]["tight_budget"] == "LANGGRAPH_FIXTURE_AGENT"
    assert policy["fallback_strategy"] == FIXED_STRATEGY
    assert policy["weights_updated"] is False


def test_category_router_rejects_validation_leakage() -> None:
    with pytest.raises(ValueError, match="TRAIN rows only"):
        train_category_router(
            {
                strategy: [
                    {
                        "scenario_id": "validation-1",
                        "metrics": {
                            "split": "VALIDATION",
                            "category": "tight_budget",
                            "scorable_offline": True,
                            "reward": {"value": 0.8},
                        },
                    }
                ]
                for strategy in STRATEGIES
            }
        )


def test_agent_lightning_handoff_is_train_only_and_not_mislabeled_as_native_training_data() -> None:
    handoff = build_agent_lightning_handoff(
        run_id="run-1",
        dataset_version="planning-research-v2",
        dataset_sha256="a" * 64,
        source_git_sha="b" * 40,
        strategy="LANGGRAPH_FIXTURE_AGENT",
        scenario_id="train-1",
        metrics={
            "split": "TRAIN",
            "scorable_offline": True,
            "category": "budget_constraints",
            "data_mode": "SIMULATED_DATA",
            "task_success": True,
            "model_call_count": 0,
            "reward": {"value": 0.75, "version": REWARD_VERSION, "hard_gate": "OPEN"},
            "trajectory": {
                "state_transitions": [{"sequence": 1, "phase": "validation", "status": "completed", "summary": "omit"}],
                "tool_calls": [{"tool": "route_lookup", "status": "succeeded", "arguments": {"private": "omit"}}],
            },
        },
    )

    assert handoff["schema"] == HANDOFF_SCHEMA
    assert handoff["training_eligible"] is False
    assert handoff["native_agent_lightning_payload"] is False
    assert "NO_MODEL_REQUEST_EVENTS" in handoff["training_exclusion_reasons"]
    serialized = str(handoff)
    assert "private" not in serialized
    assert "summary" not in serialized


def test_agent_lightning_handoff_rejects_held_out_cases() -> None:
    with pytest.raises(ValueError, match="TRAIN records"):
        build_agent_lightning_handoff(
            run_id="run-1",
            dataset_version="planning-research-v2",
            dataset_sha256="a" * 64,
            source_git_sha="b" * 40,
            strategy="LANGGRAPH_FIXTURE_AGENT",
            scenario_id="held-out-1",
            metrics={"split": "HELD_OUT_TEST", "scorable_offline": True},
        )
