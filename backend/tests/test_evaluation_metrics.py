from __future__ import annotations

from app.api.services import _constraint_metrics


def test_constraint_metrics_are_not_applicable_without_a_candidate() -> None:
    metrics = _constraint_metrics(
        candidate_available=False,
        check_map={"route_feasibility": False, "budget_compliance": False},
        preference_satisfaction=False,
    )

    assert metrics == {
        "hard_constraint_satisfaction": None,
        "budget_compliance": None,
        "time_feasibility": None,
        "route_feasibility": None,
        "preference_satisfaction": None,
        "exclusion_compliance": None,
    }


def test_successful_driving_validation_is_route_feasible_without_route_check() -> None:
    metrics = _constraint_metrics(
        candidate_available=True,
        check_map={
            "date_feasibility": True,
            "daily_driving_limit": True,
            "budget_compliance": True,
            "excluded_places": True,
        },
        preference_satisfaction=True,
    )

    assert metrics["hard_constraint_satisfaction"] is True
    assert metrics["route_feasibility"] is True
    assert metrics["time_feasibility"] is True


def test_failed_route_validator_is_reported_for_a_candidate() -> None:
    metrics = _constraint_metrics(
        candidate_available=True,
        check_map={
            "daily_driving_limit": False,
            "route_feasibility": False,
            "budget_compliance": True,
        },
        preference_satisfaction=None,
    )

    assert metrics["hard_constraint_satisfaction"] is False
    assert metrics["route_feasibility"] is False
    assert metrics["budget_compliance"] is True
