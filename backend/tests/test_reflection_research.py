from __future__ import annotations

from datetime import timedelta

from app.agent.plan_schemas import DirectPlanProposal, PlanDayProposal
from app.domain.schemas import TripRequest
from app.tools.simulated_environment import normalize_city
from scripts.run_live_reflection_study import (
    _apply_seed_mutation,
    _evaluate,
    _feedback,
    _load_dataset,
)


def test_gate_d_dataset_is_frozen_as_four_seeded_synthetic_tasks() -> None:
    dataset, digest = _load_dataset()
    assert dataset["study_status"] == "REGISTERED_NOT_EXECUTED"
    assert len(dataset["cases"]) == 4
    assert len(digest) == 64
    assert "does not estimate natural model error frequency" in dataset["methodology"]["task_reuse"]


def test_gate_d_registered_seed_mutations_produce_only_generic_validator_feedback() -> None:
    dataset, _digest = _load_dataset()
    expected = {
        "reflection-excluded-city-01": "excluded_places",
        "reflection-required-stop-02": "must_visit_places",
        "reflection-date-order-03": "proposal_day_order",
        "reflection-excluded-city-04": "excluded_places",
    }
    for case in dataset["cases"]:
        request = TripRequest.model_validate(case["request"])
        city_id, _city = normalize_city(request.destination or "")
        days = [
            PlanDayProposal(day=index + 1, date=request.start_date + timedelta(days=index), city_id=city_id)
            for index in range(request.days or 0)
        ]
        base = DirectPlanProposal(status="FEASIBLE", days=days, unknown_constraints_preserved=["REAL_ROUTE_GEOMETRY", "LIVE_PRICE", "LIVE_AVAILABILITY"], summary="Synthetic candidate.")
        seeded, mutation_log = _apply_seed_mutation(base, case["seed_mutation"])
        assert seeded is not None and mutation_log["applied"] is True
        evaluation = _evaluate(request, seeded, case)
        assert expected[case["id"]] in evaluation["hard_constraint_violations"]
        feedback = _feedback(evaluation)
        assert {item["failed_check"] for item in feedback} == set(evaluation["hard_constraint_violations"])
        assert all(set(item) == {"failed_check", "message"} for item in feedback)
        assert all("destination" not in item["message"].casefold() and "expected" not in item["message"].casefold() for item in feedback)

def test_gate_d_each_task_has_an_independent_feasible_witness() -> None:
    dataset, _digest = _load_dataset()
    witnesses = {
        "reflection-excluded-city-01": ["rotorua", "taupo", "taupo"],
        "reflection-required-stop-02": ["wanaka", "queenstown", "queenstown"],
        "reflection-date-order-03": ["rotorua", "rotorua"],
        "reflection-excluded-city-04": ["queenstown", "dunedin", "dunedin"],
    }
    for case in dataset["cases"]:
        request = TripRequest.model_validate(case["request"])
        days = [
            PlanDayProposal(day=index + 1, date=request.start_date + timedelta(days=index), city_id=city_id)
            for index, city_id in enumerate(witnesses[case["id"]])
        ]
        proposal = DirectPlanProposal(
            status="FEASIBLE",
            days=days,
            unknown_constraints_preserved=["REAL_ROUTE_GEOMETRY", "LIVE_PRICE", "LIVE_AVAILABILITY"],
            summary="Registered synthetic feasibility witness.",
        )
        assert _evaluate(request, proposal, case)["task_success"] is True