from __future__ import annotations

import pytest

from app.learning.contextual_bandit import LinUCB
from scripts.run_cpu_policy_learning import FEATURE_NAMES, _input_context


def test_linucb_learns_the_higher_reward_action_for_a_repeated_context() -> None:
    policy = LinUCB(actions=("solver", "fixture"), dimension=2, alpha=0.0)
    for _ in range(8):
        policy.update("solver", (1.0, 0.25), -0.5)
        policy.update("fixture", (1.0, 0.25), 0.75)

    action, _ = policy.choose((1.0, 0.25))

    assert action == "fixture"
    assert policy.summary()["arms"]["fixture"]["observation_count"] == 8


def test_linucb_explores_unobserved_action_when_confidence_is_higher() -> None:
    policy = LinUCB(actions=("solver", "fixture"), dimension=1, alpha=0.6)
    policy.update("solver", (1.0,), -0.5)

    action, scores = policy.choose((1.0,))

    assert action == "fixture"
    assert scores[1]["exploration_bonus"] > scores[0]["exploration_bonus"]


def test_linucb_breaks_initial_tie_by_registered_action_order() -> None:
    policy = LinUCB(actions=("first", "second"), dimension=1)

    action, _ = policy.choose((1.0,))

    assert action == "first"


def test_linucb_rejects_unknown_actions_and_invalid_rewards() -> None:
    policy = LinUCB(actions=("solver",), dimension=1)

    with pytest.raises(ValueError, match="Unknown action"):
        policy.update("fixture", (1.0,), 0.0)
    with pytest.raises(ValueError, match=r"within \[-1, 1\]"):
        policy.update("solver", (1.0,), 1.1)


def test_linucb_rejects_invalid_context_vectors() -> None:
    policy = LinUCB(actions=("solver",), dimension=2)

    with pytest.raises(ValueError, match="Expected 2 context values"):
        policy.choose((1.0,))
    with pytest.raises(ValueError, match="finite"):
        policy.choose((1.0, float("nan")))


def test_linucb_confidence_shrinks_after_observing_the_same_context() -> None:
    policy = LinUCB(actions=("solver",), dimension=2)
    before = policy.scores((1.0, 0.5))[0]["exploration_bonus"]
    policy.update("solver", (1.0, 0.5), 0.2)
    after = policy.scores((1.0, 0.5))[0]["exploration_bonus"]

    assert float(after) < float(before)


def test_context_marks_missing_date_range_without_using_hidden_labels() -> None:
    request = {
        "goal": "Plan a short trip.",
        "start_date": None,
        "end_date": None,
        "travellers": 2,
        "must_visit": [],
        "excluded_places": [],
        "confirmed_preferences": [],
        "additional_requirements": "",
        "max_walking_distance_km": None,
        "max_daily_driving_minutes": 240,
    }
    first = {"request": request, "expected_feasible": True, "category": "A"}
    second = {"request": request, "expected_feasible": False, "category": "B"}

    context, bucket = _input_context(first)
    other_context, _ = _input_context(second)

    assert len(context) == len(FEATURE_NAMES)
    assert context == other_context
    assert context[1] == 0.0
    assert context[-1] == 0.0
    assert bucket == "explicit_information_uncertainty"
