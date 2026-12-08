from __future__ import annotations

import json
from decimal import Decimal

from app.domain.schemas import TripRequest
from app.evaluation.gate_e_protocols import REPO_ROOT, load_registered_protocol
from app.evaluation.planning_strategies import evaluate_solver_itinerary
from app.memory.context import build_context_preview
from app.planning.optimizer import optimize_itinerary
from scripts.run_live_memory_multiagent import _planned_arms
from scripts.run_live_memory_multiagent_gate_e import _fixture_request


def test_v10_is_fresh_no_cue_memory_and_four_pattern_protocol() -> None:
    prior = [
        load_registered_protocol(protocol_id)
        for protocol_id in (
            "GATE_E_V6_DEVELOPMENT",
            "GATE_E_V7_VALIDATION",
            "GATE_E_V8_FRESH_MEMORY_SUPERVISOR_DEVELOPMENT",
            "GATE_E_V9_FRESH_MEMORY_MULTIAGENT_VALIDATION",
        )
    ]
    v10 = load_registered_protocol("GATE_E_V10_NO_CUE_MEMORY_MULTIAGENT_VALIDATION")
    prior_ids = {
        case["id"]
        for protocol in prior
        for key in ("multiagent_scenarios", "memory_scenarios")
        for case in protocol.dataset[key]
    }
    new_ids = {
        case["id"]
        for key in ("multiagent_scenarios", "memory_scenarios")
        for case in v10.dataset[key]
    }

    assert v10.protocol["status"] == "REGISTERED_NOT_EXECUTED"
    assert v10.protocol["depends_on"] == ["GATE_E_V9_FRESH_MEMORY_MULTIAGENT_VALIDATION"]
    assert new_ids.isdisjoint(prior_ids)
    assert prior_ids.issubset(set(v10.protocol["history_exclusions"]))
    assert v10.protocol["maximum_model_calls"] == 60
    assert Decimal(v10.protocol["batch_cap_usd"]) == Decimal("0.035000")
    assert len(v10.dataset["multiagent_scenarios"]) == 2
    assert len(v10.dataset["memory_scenarios"]) == 1
    assert len(_planned_arms(v10)) == 15


def test_v10_new_multiagent_tasks_have_offline_feasibility_witnesses() -> None:
    protocol = load_registered_protocol("GATE_E_V10_NO_CUE_MEMORY_MULTIAGENT_VALIDATION")

    for case in protocol.dataset["multiagent_scenarios"]:
        request = TripRequest.model_validate(case["request"])
        itinerary = optimize_itinerary(request, case["candidate_city_ids"])
        result = evaluate_solver_itinerary(request, itinerary, case["expected_outcome"])

        assert result["task_success"] is True, case["id"]
        assert result["hard_constraint_violations"] == [], case["id"]


def test_v10_neutral_request_allows_retrieved_memory_to_change_the_decision() -> None:
    protocol = load_registered_protocol("GATE_E_V10_NO_CUE_MEMORY_MULTIAGENT_VALIDATION")
    case = protocol.dataset["memory_scenarios"][0]
    prompt_text = json.dumps(
        {"goal": case["goal"], "current_request": case["current_request"]},
        ensure_ascii=False,
    ).casefold()
    assert not any(term in prompt_text for term in ("bird", "wetland", "flat walk", "lake"))

    fixture = json.loads(
        (
            REPO_ROOT
            / "backend"
            / "app"
            / "memory"
            / "datasets"
            / "memory-context-v1.json"
        ).read_text(encoding="utf-8")
    )["context_fixture"]
    request = _fixture_request(case, fixture)
    no_memory = build_context_preview(
        request.model_copy(update={"memory_strategy": "NO_MEMORY"}),
        case["memories"],
        include_embeddings=False,
    )
    structured = build_context_preview(
        request.model_copy(update={"memory_strategy": "STRUCTURED_MEMORY"}),
        case["memories"],
        include_embeddings=False,
    )
    no_memory_ids = {item["id"] for item in no_memory["context"]["memories"]}
    structured_ids = {item["id"] for item in structured["context"]["memories"]}
    assert no_memory_ids == set()
    assert structured_ids == {"gate-e-v10-memory-flat-birdwalks"}
    assert "gate-e-v10-memory-expired-nightlife" not in structured_ids
    assert structured["effective_preferences"]["activity_style"]
