from __future__ import annotations

from app.learning.policy_environment import generate_episode
from scripts.run_cpu_experience_guided_v1 import (
    _experience_guidance,
    _frozen_policy_action,
    extract_experience,
    retrieve_experiences,
)


def _trajectory() -> dict[str, object]:
    episode = generate_episode(1_000_101, "historical-task-answer-should-not-leak")
    return {
        "episode_id": episode["episode_id"],
        "strategy": "HYBRID_SOLVER",
        "public_context": episode["public"],
        "tool_calls": [{"tool_name": "route_matrix"}],
        "observations": {"route_matrix": {"source": "SYNTHETIC_SIMULATOR"}},
        "independent_evaluation": {
            "task_success": True,
            "hard_constraint_violation": False,
            "route_violation": False,
            "weather_violation": False,
            "supported_safe_refusal": False,
            "reward": 0.8,
            "simulator_truth_for_evaluator_only": {
                "actual_route_minutes": [999],
                "weather_severity": "HIDDEN",
            },
        },
    }


def test_experience_extraction_keeps_general_feedback_without_task_answer() -> None:
    experience = extract_experience(
        _trajectory(), experience_id="experience-1", source_split="TRAIN"
    )

    assert experience["source_task_id_retained"] is False
    assert experience["historical_task_answer_retained"] is False
    assert experience["tool_sequence"] == ["route_matrix"]
    assert "simulator_truth_for_evaluator_only" not in experience
    assert "episode_id" not in experience


def test_retrieval_is_context_ranked_bounded_and_does_not_copy_task_ids() -> None:
    trajectory = _trajectory()
    public = trajectory["public_context"]
    experiences = [
        extract_experience(trajectory, experience_id=f"experience-{i}", source_split="TRAIN")
        for i in range(8)
    ]

    retrieved = retrieve_experiences(public, experiences, top_k=5)

    assert len(retrieved) == 5
    assert all("episode_id" not in item for item in retrieved)
    assert all("historical-task-answer-should-not-leak" not in str(item) for item in retrieved)
    assert [item["similarity"] for item in retrieved] == sorted(
        [item["similarity"] for item in retrieved], reverse=True
    )


def test_experience_guidance_uses_only_retrieved_outcomes_and_registry_actions() -> None:
    retrieved = [
        {
            "similarity": 0.9,
            "strategy": "HYBRID_SOLVER",
            "outcome": {"reward": 0.8},
        },
        {
            "similarity": 0.8,
            "strategy": "STATIC_DETERMINISTIC",
            "outcome": {"reward": -1.0},
        },
    ]

    strategy, evidence = _experience_guidance(retrieved, "STATIC_DETERMINISTIC")

    assert strategy == "HYBRID_SOLVER"
    assert evidence["status"] == "RETRIEVED_OUTCOME_WEIGHTED_ACTION"


def test_frozen_v3_checkpoint_action_uses_only_public_feature_scores() -> None:
    episode = generate_episode(1_000_102, "new-task")
    checkpoint = {
        "coefficients_by_action": {
            "STATIC_DETERMINISTIC": [1.0] + [0.0] * 7,
            "TOOL_DISCOVERY": [0.0] * 8,
            "REACTIVE_REPLANNING": [0.0] * 8,
            "PLAN_AND_EXECUTE": [0.0] * 8,
            "HYBRID_SOLVER": [0.0] * 8,
            "MULTI_AGENT_PARALLEL": [0.0] * 8,
        }
    }

    action, scores = _frozen_policy_action(episode["public"], checkpoint)

    assert action == "STATIC_DETERMINISTIC"
    assert scores[action] == 1.0
