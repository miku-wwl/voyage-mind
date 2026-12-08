from __future__ import annotations

from app.domain.schemas import TripRequest
from app.evaluation.gate_e_protocols import load_registered_protocol
from app.evaluation.planning_strategies import evaluate_solver_itinerary
from app.planning.optimizer import optimize_itinerary
from scripts.run_live_memory_multiagent import _planned_arms


def test_v11_registers_two_fresh_tasks_and_reaches_six_live_validation_tasks() -> None:
    protocols = [
        load_registered_protocol(protocol_id)
        for protocol_id in (
            "GATE_E_V9_FRESH_MEMORY_MULTIAGENT_VALIDATION",
            "GATE_E_V10_NO_CUE_MEMORY_MULTIAGENT_VALIDATION",
            "GATE_E_V11_FINAL_MULTIAGENT_VALIDATION",
        )
    ]
    v11 = protocols[-1]
    prior_ids = {
        case["id"]
        for protocol in protocols[:-1]
        for key in ("multiagent_scenarios", "memory_scenarios")
        for case in protocol.dataset[key]
    }
    new_ids = {case["id"] for case in v11.dataset["multiagent_scenarios"]}

    assert v11.protocol["status"] == "REGISTERED_NOT_EXECUTED"
    assert v11.protocol["depends_on"] == ["GATE_E_V10_NO_CUE_MEMORY_MULTIAGENT_VALIDATION"]
    assert new_ids.isdisjoint(prior_ids)
    assert prior_ids.issubset(set(v11.protocol["history_exclusions"]))
    assert len(v11.dataset["multiagent_scenarios"]) == 2
    assert len(v11.dataset["memory_scenarios"]) == 0
    assert len(_planned_arms(v11)) == 8
    assert all(len(protocol.dataset["multiagent_scenarios"]) == 2 for protocol in protocols)
    assert all(
        len(protocol.protocol["arms"]["multiagent_patterns"]) == 4
        for protocol in protocols
    )


def test_v11_fresh_tasks_have_offline_feasibility_witnesses() -> None:
    protocol = load_registered_protocol("GATE_E_V11_FINAL_MULTIAGENT_VALIDATION")

    for case in protocol.dataset["multiagent_scenarios"]:
        request = TripRequest.model_validate(case["request"])
        itinerary = optimize_itinerary(request, case["candidate_city_ids"])
        result = evaluate_solver_itinerary(request, itinerary, case["expected_outcome"])

        assert result["task_success"] is True, case["id"]
        assert result["hard_constraint_violations"] == [], case["id"]
