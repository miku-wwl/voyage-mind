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


def test_v9_registers_fresh_four_pattern_and_five_memory_strategy_validation() -> None:
    prior = [
        load_registered_protocol(protocol_id)
        for protocol_id in (
            "GATE_E_V6_DEVELOPMENT",
            "GATE_E_V7_VALIDATION",
            "GATE_E_V8_FRESH_MEMORY_SUPERVISOR_DEVELOPMENT",
        )
    ]
    v9 = load_registered_protocol("GATE_E_V9_FRESH_MEMORY_MULTIAGENT_VALIDATION")
    prior_ids = {
        case["id"]
        for protocol in prior
        for key in ("multiagent_scenarios", "memory_scenarios")
        for case in protocol.dataset[key]
    }
    v9_ids = {
        case["id"]
        for key in ("multiagent_scenarios", "memory_scenarios")
        for case in v9.dataset[key]
    }

    assert v9.protocol["status"] == "REGISTERED_NOT_EXECUTED"
    assert v9.protocol["depends_on"] == ["GATE_E_V8_FRESH_MEMORY_SUPERVISOR_DEVELOPMENT"]
    assert v9_ids.isdisjoint(prior_ids)
    assert prior_ids.issubset(set(v9.protocol["history_exclusions"]))
    assert v9.protocol["arms"]["multiagent_patterns"] == [
        "DIRECT_LLM_BASELINE",
        "MULTI_AGENT_SEQUENTIAL_SPECIALISTS",
        "MULTI_AGENT_SUPERVISOR_WORKERS",
        "MULTI_AGENT_PARALLEL_RESEARCH",
    ]
    assert set(v9.protocol["arms"]["memory_strategies"]) == {
        "NO_MEMORY",
        "STRUCTURED_MEMORY",
        "LEXICAL_MEMORY",
        "EMBEDDING_MEMORY",
        "HYBRID_MEMORY",
    }
    assert v9.protocol["maximum_model_calls"] == 60
    assert Decimal(v9.protocol["batch_cap_usd"]) == Decimal("0.070000")
    assert len(v9.dataset["multiagent_scenarios"]) == 2
    assert len(v9.dataset["memory_scenarios"]) == 2
    assert len(_planned_arms(v9)) == 22


def test_v9_fresh_multiagent_tasks_have_offline_feasibility_witnesses() -> None:
    protocol = load_registered_protocol("GATE_E_V9_FRESH_MEMORY_MULTIAGENT_VALIDATION")

    for case in protocol.dataset["multiagent_scenarios"]:
        request = TripRequest.model_validate(case["request"])
        itinerary = optimize_itinerary(request, case["candidate_city_ids"])
        result = evaluate_solver_itinerary(request, itinerary, case["expected_outcome"])

        assert result["task_success"] is True, case["id"]
        assert result["hard_constraint_violations"] == [], case["id"]


def test_v9_memory_challenges_distinguish_stale_and_conflicting_preferences() -> None:
    protocol = load_registered_protocol("GATE_E_V9_FRESH_MEMORY_MULTIAGENT_VALIDATION")
    fixture_path = (
        REPO_ROOT
        / "backend"
        / "app"
        / "memory"
        / "datasets"
        / "memory-context-v1.json"
    )
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))["context_fixture"]
    cases = {case["id"]: case for case in protocol.dataset["memory_scenarios"]}
    synonym = cases["gate-e-v9-memory-quiet-water-synonym-09"]
    conflict = cases["gate-e-v9-memory-transport-conflict-10"]

    synonym_request = _fixture_request(synonym, fixture).model_copy(
        update={"memory_strategy": "STRUCTURED_MEMORY"}
    )
    synonym_preview = build_context_preview(
        synonym_request,
        synonym["memories"],
        include_embeddings=False,
    )
    synonym_ids = {item["id"] for item in synonym_preview["context"]["memories"]}
    assert synonym_ids == {"gate-e-v9-memory-gentle-waterfront"}
    assert "gate-e-v9-memory-expired-bike" not in synonym_ids
    assert synonym_preview["effective_preferences"]["activity_style"]

    conflict_request = _fixture_request(conflict, fixture).model_copy(
        update={"memory_strategy": "STRUCTURED_MEMORY"}
    )
    conflict_preview = build_context_preview(
        conflict_request,
        conflict["memories"],
        include_embeddings=False,
    )
    conflict_ids = {item["id"] for item in conflict_preview["context"]["memories"]}
    assert conflict_ids == {
        "gate-e-v9-memory-drive-preference",
        "gate-e-v9-memory-transit-preference",
    }
    assert "gate-e-v9-memory-expired-flight" not in conflict_ids
    assert len(conflict_preview["memory_conflicts"]) == 1
    assert "preferred_transportation" not in conflict_preview["effective_preferences"]
    assert all(
        item["application_status"] == "CONFLICT_REQUIRES_CONFIRMATION"
        for item in conflict_preview["context"]["memories"]
    )
