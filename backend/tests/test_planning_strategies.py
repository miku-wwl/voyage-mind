from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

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

DATASET_PATH = Path(__file__).parent / "fixtures" / "planning-strategy-regressions.json"


def _request(case_id: str) -> tuple[dict, TripRequest]:
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    case = next(item for item in dataset["cases"] if item["id"] == case_id)
    return case, TripRequest.model_validate(case["request"])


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
            "tool_output": {
                "status": "succeeded",
                "result": [{"id": "queenstown"}, {"id": "wanaka"}],
            },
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
