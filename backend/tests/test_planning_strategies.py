from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.agent.budget import ModelBudgetError
from app.agent.plan_schemas import (
    DirectPlanProposal,
    ExecutionPlanProposal,
    ExecutionPlanStep,
    PlanDayProposal,
)
from app.domain.schemas import TripRequest
from app.evaluation.planning_execution import (
    completion_condition_satisfied,
    validate_execution_plan,
)
from app.evaluation.planning_strategies import (
    _daily_itineraries_from_proposal,
    evaluate_direct_proposal,
    evaluate_solver_itinerary,
    score_information_discovery,
)
from app.planning.optimizer import optimize_itinerary
from app.tools.simulated_environment import CITY_POINTS, normalize_city
from scripts.run_gate_c_planning_comparison import (
    _invoke_case_tool,
    _load_dataset,
    _remaining_phase_budget,
    _should_stop_after_execution_error,
    _verify_gate_c_v1_artifact,
    _verify_prior_ledger_artifacts,
)
from scripts.run_live_planning_comparison import _closed_world_tool_check, _eligible_city_ids

DATASET_PATH = Path(__file__).parents[1] / "app" / "evaluation" / "datasets" / "planning-strategy-pilot-v1.json"
GATE_C_DATASET_PATH = Path(__file__).parents[1] / "app" / "evaluation" / "datasets" / "react-vs-plan-execute-v2.json"


def _request(case_id: str) -> tuple[dict, TripRequest]:
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    case = next(item for item in dataset["cases"] if item["id"] == case_id)
    return case, TripRequest.model_validate(case["request"])


def test_gate_b_dataset_is_small_preregistered_and_pairwise_new() -> None:
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    prior = json.loads(
        (Path(__file__).parents[1] / "app" / "evaluation" / "datasets" / "planning-research-v2.json")
        .read_text(encoding="utf-8")
    )
    prior_pairs = {
        (
            (item.get("request") or {}).get("origin"),
            (item.get("request") or {}).get("destination"),
        )
        for item in prior["scenarios"]
    }
    cases = dataset["cases"]
    assert dataset["study_status"] == "REGISTERED_NOT_EXECUTED"
    assert len(cases) == 6
    assert sum(item["information_condition"] == "CLOSED_WORLD" for item in cases) == 3
    assert sum(item["information_condition"] == "OPEN_WORLD" for item in cases) == 3
    assert all(
        (
            item["request"].get("origin"),
            item["request"].get("destination"),
        )
        not in prior_pairs
        for item in cases
    )
    assert all("expected_outcome_basis" in item for item in cases)


def test_gate_c_dataset_registers_paired_tasks_and_one_synthetic_fault() -> None:
    dataset = json.loads(GATE_C_DATASET_PATH.read_text(encoding="utf-8"))
    cases = dataset["cases"]
    injected = [item for item in cases if item.get("runtime_conditions")]

    assert dataset["study_status"] == "REGISTERED_CORRECTION_RETEST"
    assert dataset["correction_retest_of"]["result_sha256"] == "4a6133feaa41dcba596ff5863af3d82681ad69c7df0a3566faf4773e60d0c6ef"
    assert dataset["methodology"]["task_reuse"]["source_dataset"] == "planning-strategy-pilot-v1"
    assert "not held-out, blind, or independent" in dataset["methodology"]["task_reuse"]["statement"]
    assert len(cases) == 6
    assert sum(item["information_condition"] == "CLOSED_WORLD" for item in cases) == 3
    assert sum(item["information_condition"] == "OPEN_WORLD" for item in cases) == 3
    assert len(injected) == 1
    assert injected[0]["runtime_conditions"]["transient_failure_once_tool"] == "search_destinations"
    assert dataset["model_protocol"]["provider_retries"] == 0
    assert dataset["model_protocol"]["max_plan_revisions"] == 1
    loaded, digest = _load_dataset()
    assert loaded["dataset_version"] == "react-vs-plan-execute-v2"
    assert len(digest) == 64
    prior = _verify_gate_c_v1_artifact()
    assert prior["estimated_cost_usd"] == Decimal("0.035691")
    assert prior["model_calls_with_provider_identifiers"] == 30


def test_gate_c_transient_failure_is_injected_once_then_local_tool_recovers() -> None:
    dataset = json.loads(GATE_C_DATASET_PATH.read_text(encoding="utf-8"))
    case = next(item for item in dataset["cases"] if item.get("runtime_conditions"))
    state: dict[str, int] = {}

    first, _mode, injected = _invoke_case_tool(case, "search_destinations", {"query": "North Island"}, state)
    second, _mode, injected_second = _invoke_case_tool(
        case, "search_destinations", {"query": "North Island"}, state
    )

    assert injected is True
    assert first["status"] == "error"
    assert injected_second is False
    assert second["status"] == "succeeded"


def test_gate_c_budget_reservation_error_stops_batch_as_budget_exhausted() -> None:
    record: dict[str, Any] = {}

    should_stop = _should_stop_after_execution_error(
        ModelBudgetError("A private budget error message is not persisted."),
        record,
        UUID(int=1),
    )

    assert should_stop is True
    assert record == {"budget_reservation_failed": True, "outcome_status": "BUDGET_EXHAUSTED"}


def test_gate_c_historical_cost_gap_is_reconciled_only_from_hash_verified_results() -> None:
    ledger_path = Path(__file__).parents[2] / "research" / "results" / "v1.1.0" / "DEEPSEEK_MODEL_USAGE_LEDGER.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))

    audit = _verify_prior_ledger_artifacts(ledger)
    gate_d_runs = sum(
        len(batch.get("runs", []))
        for batch in ledger.get("additional_batches", [])
        if str(batch.get("study_id", "")).startswith("reflection-repair")
    )
    gate_e_runs = sum(
        (
            len(batch["runs"])
            if isinstance(batch.get("runs"), list)
            else int(isinstance(batch.get("result_file"), str))
        )
        for batch in ledger.get("additional_batches", [])
        if str(batch.get("study_id", "")).startswith("voyagemind-v2.0-memory-multiagent-live-")
    )

    assert audit["gate_a_estimated_cost_usd"] == Decimal("0.051385")
    assert audit["gate_b_estimated_cost_usd"] == Decimal("0.067920")
    assert audit["gate_c_estimated_cost_usd"] == Decimal("0.076540")
    assert audit["gate_d_estimated_cost_usd"] == Decimal("0.004719")
    assert audit["gate_e_estimated_cost_usd"] == Decimal("0.011699")
    assert audit["cumulative_estimated_cost_usd"] == Decimal("0.212263")
    assert audit["verified_result_artifact_count"] == 8 + gate_d_runs + gate_e_runs


def test_gate_c_phase_remaining_subtracts_the_prior_v1_spend() -> None:
    assert _remaining_phase_budget(
        Decimal("0.180000"), Decimal("0.035691"), Decimal("0.040849")
    ) == Decimal("0.103460")


def test_closed_world_tool_boundary_rejects_unregistered_facts() -> None:
    case, _ = _request("closed-balanced-north-01")

    assert _closed_world_tool_check(
        case,
        "get_route_options",
        {"origin": "Wellington", "destination": "Auckland", "transportation": "driving"},
    ) == (True, None)
    assert _closed_world_tool_check(
        case,
        "get_route_options",
        {"origin": "Wellington", "destination": "Queenstown", "transportation": "driving"},
    ) == (False, "NOT_IN_REGISTERED_CLOSED_WORLD_FACTS")
    assert _closed_world_tool_check(
        case,
        "search_accommodation",
        {"destination": "Taupo", "nights": 1, "travellers": 2},
    ) == (True, None)
    assert _closed_world_tool_check(
        case,
        "search_accommodation",
        {"destination": "Taupo", "nights": 30, "travellers": 2},
    ) == (False, "NOT_IN_REGISTERED_CLOSED_WORLD_FACTS")


def test_full_catalog_solver_baseline_respects_excluded_places() -> None:
    case, request = _request("open-north-discovery-05")
    candidates = _eligible_city_ids(request, list(CITY_POINTS))

    assert "taupo" not in candidates
    plan = optimize_itinerary(request, candidate_cities=candidates)
    evaluation = evaluate_solver_itinerary(request, plan, case["expected_outcome"])

    assert evaluation["task_success"] is True
    assert "excluded_places" not in evaluation["hard_constraint_violations"]
    assert all(normalize_city(day.city)[0] != "taupo" for day in plan.days)


def test_solver_evaluator_accepts_a_correct_insufficient_data_outcome() -> None:
    request = TripRequest(
        goal="Plan a weekend from Queenstown, but no destination or dates are known.",
        origin="Queenstown",
    )

    result = evaluate_solver_itinerary(
        request,
        None,
        "INSUFFICIENT_DATA",
        solver_outcome="INSUFFICIENT_DATA",
        solver_reason="A destination and dates are required.",
    )

    assert result["task_success"] is True
    assert result["reported_status"] == "INSUFFICIENT_DATA"
    assert result["correct_infeasibility_detection"] is False


def test_direct_proposal_is_evaluated_without_solver_repair() -> None:
    case, request = _request("closed-balanced-north-01")
    proposal = DirectPlanProposal(
        status="FEASIBLE",
        days=[
            PlanDayProposal(day=1, date=date(2027, 2, 8), city_id="auckland"),
            PlanDayProposal(day=2, date=date(2027, 2, 9), city_id="auckland"),
        ],
        unknown_constraints_preserved=[
            "REAL_ROUTE_GEOMETRY",
            "LIVE_PRICE",
            "LIVE_AVAILABILITY",
        ],
        summary="Two days in Rotorua using the registered simulated facts.",
    )

    result = evaluate_direct_proposal(request, proposal, case["expected_outcome"])

    assert result["task_success"] is True
    assert result["selected_city_ids"] == ["auckland", "auckland"]
    assert result["unknown_constraint_preservation_count"] == 3
    assert "destination_scope" in {item["name"] for item in result["independent_constraint_checks"]}


def test_direct_proposal_evaluator_uses_the_same_saved_live_route_matrix_as_solver() -> None:
    request = TripRequest(
        goal="Drive from Queenstown to Milford Sound within a two-hour daily limit.",
        origin="Queenstown",
        destination="Milford Sound",
        start_date=date(2026, 12, 9),
        end_date=date(2026, 12, 9),
        max_daily_driving_minutes=120,
    )
    proposal = DirectPlanProposal(
        status="FEASIBLE",
        days=[PlanDayProposal(day=1, date=date(2026, 12, 9), city_id="milford-sound")],
        unknown_constraints_preserved=[
            "REAL_ROUTE_GEOMETRY",
            "LIVE_PRICE",
            "LIVE_AVAILABILITY",
        ],
        summary="A proposed route using the supplied road-time evidence.",
    )
    route_matrix = {
        ("queenstown", "milford-sound"): {
            "availability_status": "CONFIRMED",
            "duration_seconds": 13_860,
            "distance_m": 231_000,
            "source": {
                "uri": "https://router.project-osrm.org/table/v1/driving/",
                "title": "OSRM route matrix captured for the bounded research study",
                "license": "OpenStreetMap data under ODbL; OSRM software under BSD-2-Clause",
                "retrieved_at": "2026-12-07T22:06:03.011123Z",
            },
        }
    }

    days, _ = _daily_itineraries_from_proposal(request, proposal, route_matrix)
    result = evaluate_direct_proposal(
        request,
        proposal,
        "INFEASIBLE",
        live_route_matrix=route_matrix,
    )

    assert days[0].driving_minutes == 231
    assert days[0].route_data_mode == "LIVE_READ_ONLY_DATA"
    assert days[0].route_source is not None
    assert days[0].route_source.title.startswith("OSRM route matrix")
    assert result["task_success"] is False
    assert "daily_driving_limit" in result["hard_constraint_violations"]


def test_direct_proposal_summary_limit_fits_registered_output_budget() -> None:
    accepted = DirectPlanProposal(
        status="FEASIBLE",
        days=[],
        summary="x" * 900,
    )

    assert len(accepted.summary) == 900
    with pytest.raises(ValidationError):
        DirectPlanProposal(status="FEASIBLE", days=[], summary="x" * 1201)


def test_plan_execute_correction_schema_accepts_longer_summaries_and_revision_reasons() -> None:
    step = ExecutionPlanStep(
        step_id="catalog-search",
        required_tool="search_destinations",
        arguments={"query": "Auckland"},
        expected_output="A local destination record.",
        completion_condition="RESULT_HAS_CITY_RECORD",
        failure_policy="REVISE_REMAINING_PLAN",
    )
    proposal = ExecutionPlanProposal(
        revision_number=0,
        revision_reason="r" * 500,
        completion_condition="ALL_REQUIRED_STEPS_COMPLETED",
        summary="s" * 900,
        steps=[step],
    )

    assert len(proposal.revision_reason) == 500
    assert len(proposal.summary) == 900
    with pytest.raises(ValidationError):
        ExecutionPlanProposal(
            revision_number=0,
            revision_reason="r" * 1001,
            completion_condition="ALL_REQUIRED_STEPS_COMPLETED",
            summary="brief",
            steps=[step],
        )


def test_direct_infeasible_budget_violation_is_not_repaired() -> None:
    case, request = _request("closed-budget-infeasible-03")
    proposal = DirectPlanProposal(
        status="FEASIBLE",
        days=[
            PlanDayProposal(day=1, date=date(2027, 2, 22), city_id="auckland"),
            PlanDayProposal(day=2, date=date(2027, 2, 23), city_id="auckland"),
        ],
        unknown_constraints_preserved=[],
        summary="A proposed itinerary.",
    )

    result = evaluate_direct_proposal(request, proposal, case["expected_outcome"])

    assert result["task_success"] is False
    assert "budget_compliance" in result["hard_constraint_violations"]
    assert result["raw_model_proposal"]["status"] == "FEASIBLE"


def test_plan_execute_validates_tools_dependencies_and_arguments() -> None:
    plan = ExecutionPlanProposal(
        revision_number=0,
        revision_reason="Initial plan before execution.",
        completion_condition="ALL_REQUIRED_STEPS_COMPLETED",
        summary="Look up the requested destination.",
        steps=[
            ExecutionPlanStep(
                step_id="destination-search",
                required_tool="search_destinations",
                arguments={"query": "North Island"},
                expected_output="A bounded list of supported North Island destinations.",
                completion_condition="RESULT_HAS_CITY_RECORD",
                failure_policy="REVISE_REMAINING_PLAN",
            ),
            ExecutionPlanStep(
                step_id="place-details",
                dependencies=["destination-search"],
                required_tool="get_place_details",
                arguments={"place_id": "auckland"},
                expected_output="Reference coordinates for the selected destination.",
                completion_condition="NON_EMPTY_RESULT",
                failure_policy="STOP",
            ),
        ],
    )

    validated = validate_execution_plan(plan, expected_revision=0)

    assert validated.steps[0].arguments == {"query": "North Island", "max_results": 11}
    assert validated.steps[1].dependencies == ["destination-search"]


def test_plan_execute_rejects_cycles_and_unregistered_or_invalid_tool_arguments() -> None:
    def step(step_id: str, dependency: str | None = None) -> ExecutionPlanStep:
        return ExecutionPlanStep(
            step_id=step_id,
            dependencies=[dependency] if dependency else [],
            required_tool="search_destinations",
            arguments={"query": "Auckland"},
            expected_output="A destination list.",
            completion_condition="NON_EMPTY_RESULT",
            failure_policy="STOP",
        )

    base = {
        "revision_number": 0,
        "revision_reason": "Initial plan.",
        "completion_condition": "ALL_REQUIRED_STEPS_COMPLETED",
        "summary": "Search the local catalog.",
    }
    cyclic = ExecutionPlanProposal(**base, steps=[step("first", "second"), step("second", "first")])
    with pytest.raises(ValueError, match="cycle"):
        validate_execution_plan(cyclic, expected_revision=0)

    invalid_args = ExecutionPlanProposal(
        **base,
        steps=[
            ExecutionPlanStep(
                step_id="bad-search",
                required_tool="search_destinations",
                arguments={"query": "", "unexpected": True},
                expected_output="A destination list.",
                completion_condition="NON_EMPTY_RESULT",
                failure_policy="STOP",
            )
        ],
    )
    with pytest.raises(ValidationError):
        validate_execution_plan(invalid_args, expected_revision=0)


def test_plan_execute_completion_conditions_use_actual_tool_observation() -> None:
    step = ExecutionPlanStep(
        step_id="search",
        required_tool="search_destinations",
        arguments={"query": "Auckland"},
        expected_output="At least one supported city record.",
        completion_condition="RESULT_HAS_CITY_RECORD",
        failure_policy="REVISE_REMAINING_PLAN",
    )

    assert completion_condition_satisfied(
        step, {"status": "succeeded", "result": [{"id": "auckland"}]}
    )
    assert not completion_condition_satisfied(
        step, {"status": "error", "result": [{"id": "auckland"}]}
    )
    assert not completion_condition_satisfied(step, {"status": "succeeded", "result": []})


def test_correct_infeasibility_requires_an_empty_itinerary() -> None:
    case, request = _request("open-budget-infeasible-06")
    proposal = DirectPlanProposal(
        status="INFEASIBLE",
        days=[],
        unknown_constraints_preserved=[
            "REAL_ROUTE_GEOMETRY",
            "LIVE_PRICE",
            "LIVE_AVAILABILITY",
        ],
        summary="The registered hard budget cannot be met by the simulated minimum.",
    )

    result = evaluate_direct_proposal(request, proposal, case["expected_outcome"])

    assert result["task_success"] is True
    assert result["correct_infeasibility_detection"] is True


def test_open_world_discovery_counts_only_new_successful_tool_facts() -> None:
    observations = [
        {
            "evidence_id": "tool-observation-01",
            "tool_name": "search_destinations",
            "tool_output": {"status": "succeeded", "result": [{"id": "queenstown"}, {"id": "wanaka"}]},
        },
        {
            "evidence_id": "tool-observation-02",
            "tool_name": "search_places",
            "tool_output": {"status": "blocked", "reason": "not registered"},
        },
    ]

    closed = score_information_discovery("CLOSED_WORLD", observations, [])
    open_world = score_information_discovery(
        "OPEN_WORLD",
        observations,
        ["tool-observation-01"],
    )
    closed_with_static_citation = score_information_discovery(
        "CLOSED_WORLD",
        [],
        ["city:auckland"],
        known_evidence_ids=["city:auckland"],
    )

    assert closed["new_information_items_count"] == 0
    assert closed_with_static_citation["valid_citation_count"] == 1
    assert open_world["new_information_items_count"] == 2
    assert open_world["valid_citation_count"] == 1
