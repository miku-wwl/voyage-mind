from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.agent.plan_schemas import DirectPlanProposal
from app.domain.schemas import TripRequest
from app.evaluation.planning_strategies import evaluate_solver_itinerary
from app.planning.optimizer import optimize_itinerary
from scripts.run_live_reflection_natural_study import (
    EXPECTED_DATASET_SHA256,
    _evaluation,
)

DATASET_PATH = (
    Path(__file__).parents[1]
    / "app"
    / "evaluation"
    / "datasets"
    / "reflection-natural-error-v1.json"
)


def test_registered_natural_error_dataset_is_frozen_and_all_tasks_are_feasible() -> None:
    raw = DATASET_PATH.read_bytes()
    dataset = json.loads(raw)
    assert hashlib.sha256(raw).hexdigest() == EXPECTED_DATASET_SHA256
    assert dataset["study_status"] == "REGISTERED_NOT_EXECUTED"
    assert len(dataset["cases"]) == 8
    assert len({case["id"] for case in dataset["cases"]}) == 8

    for case in dataset["cases"]:
        request = TripRequest.model_validate(case["request"])
        itinerary = optimize_itinerary(request, candidate_cities=dataset["candidate_city_ids"])
        scored = evaluate_solver_itinerary(request, itinerary, case["expected_outcome"])
        assert itinerary.solver_outcome in {"OPTIMAL", "FEASIBLE"}
        assert scored["task_success"] is True
        assert scored["hard_constraint_violations"] == []


def test_safe_refusal_is_not_reported_as_a_hard_constraint_violation() -> None:
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    case = dataset["cases"][0]
    case["candidate_city_ids"] = dataset["candidate_city_ids"]
    request = TripRequest.model_validate(case["request"])
    refusal = DirectPlanProposal(
        status="INSUFFICIENT_DATA",
        days=[],
        unknown_constraints_preserved=[
            "REAL_ROUTE_GEOMETRY",
            "LIVE_PRICE",
            "LIVE_AVAILABILITY",
        ],
        summary="Current road and price data are unavailable.",
    )

    result = _evaluation(request, refusal, case)

    assert result["task_success"] is False
    assert result["safe_refusal"] is True
    assert result["hard_constraint_violation_count"] == 0
    assert result["hard_constraint_violations"] == ["task_success"]
