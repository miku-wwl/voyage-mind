from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.agent.strategies import strategy_catalog
from app.api.services import _run_fixture_evaluation_scenario
from app.config.settings import Settings
from app.domain.schemas import TripRequest
from app.evaluation.datasets import dataset_sha256, load_dataset, select_evaluation_scenarios
from app.evaluation.dspy_optimization import build_dspy_optimization_plan
from app.main import app
from app.persistence.db import get_db
from app.planning.assessment import derive_feasibility_statuses, transport_availability_requested
from app.planning.optimizer import NoFeasiblePlan, optimize_itinerary
from scripts.evaluate_planning_research import (
    candidate_constraint_check,
    execute_scenario,
    has_hard_constraint_violation,
)


def test_original_reference_dataset_is_frozen() -> None:
    dataset = load_dataset("nz-reference-v1")

    assert len(dataset["scenarios"]) == 30
    assert dataset_sha256("nz-reference-v1") == (
        "cf4a61789e464532757592074fbacb476e6ba54592b13c8c9e538a378cfebf0f"
    )


def test_planning_research_dataset_has_disjoint_splits_and_auditable_labels() -> None:
    dataset = load_dataset("planning-research-v1")
    scenarios = dataset["scenarios"]

    assert len(scenarios) == 72
    assert len({scenario["id"] for scenario in scenarios}) == 72
    assert dataset_sha256("planning-research-v1") == (
        "7bb1f57235ce7e307d38e9728b54e3f1c246085c7b125e13a40357cca90d519b"
    )
    assert {
        split: sum(scenario["split"] == split for scenario in scenarios)
        for split in ("development", "validation", "held_out_test")
    } == {"development": 24, "validation": 24, "held_out_test": 24}
    assert {scenario["category"] for scenario in scenarios} == {
        "basic_and_multi_city",
        "tight_budget",
        "driving_limit",
        "walking_limit",
        "opening_hours",
        "activity_duration",
        "transport_schedule",
        "preference_and_exclusion_conflict",
        "tool_failure_recovery",
        "dynamic_replanning",
        "insufficient_data",
    }

    for scenario in scenarios:
        request = TripRequest.model_validate(scenario["request"])
        try:
            itinerary = optimize_itinerary(request)
            outcome = itinerary.solver_outcome
            assessments = {item.name: item.status for item in itinerary.constraint_assessments}
        except NoFeasiblePlan as error:
            outcome = error.outcome
            assessments = {}
        assert outcome in scenario["expected_solver_outcomes"], scenario["id"]
        assert set(scenario["unverified_constraints"]).issubset(
            {name for name, status in assessments.items() if status == "UNVERIFIED"}
        ), scenario["id"]

        if scenario["replan_request"]:
            revised = optimize_itinerary(TripRequest.model_validate(scenario["replan_request"]))
            closed_place = scenario["environment_change"]["place"]
            assert closed_place not in {day.city for day in revised.days}, scenario["id"]


def test_fixture_run_records_observable_trajectory_without_raw_messages() -> None:
    dataset = load_dataset("planning-research-v2")
    scenario = next(
        item
        for item in dataset["scenarios"]
        if item["split"] == "VALIDATION" and item["research_status"] == "SCORABLE_OFFLINE"
    )
    result = _run_fixture_evaluation_scenario(scenario, TripRequest.model_validate(scenario["request"]))

    assert result["trajectory_events"]
    assert all("messages" not in event and "reasoning" not in event for event in result["trajectory_events"])


def test_planning_research_v2_has_disjoint_splits_and_correct_solver_labels() -> None:
    dataset = load_dataset("planning-research-v2")
    scenarios = dataset["scenarios"]
    splits = ("TRAIN", "DEVELOPMENT", "VALIDATION", "HELD_OUT_TEST")

    assert len(scenarios) == 136
    assert len({scenario["id"] for scenario in scenarios}) == len(scenarios)
    assert len({scenario["request"]["goal"] for scenario in scenarios}) == len(scenarios)
    assert len({scenario["leakage_group"] for scenario in scenarios}) == len(scenarios)
    assert dataset_sha256("planning-research-v2") == (
        "af25349dcd4365e7d10f5f877f3afca7cd66a28c2a47cd0bede570f69c2a3d8d"
    )
    assert {
        split: sum(scenario["split"] == split for scenario in scenarios)
        for split in splits
    } == {split: 34 for split in splits}
    assert all(
        {scenario["split"] for scenario in scenarios if scenario["category"] == category} == set(splits)
        for category in {scenario["category"] for scenario in scenarios}
    )
    assert dataset["methodology"]["source_datasets_preserved"] == [
        "nz-reference-v1",
        "planning-research-v1",
    ]
    groups_by_split = {
        split: {scenario["leakage_group"] for scenario in scenarios if scenario["split"] == split}
        for split in splits
    }
    for index, left in enumerate(splits):
        for right in splits[index + 1 :]:
            assert groups_by_split[left].isdisjoint(groups_by_split[right])

    for scenario in scenarios:
        request = TripRequest.model_validate(scenario["request"])
        try:
            outcome = optimize_itinerary(request).solver_outcome
        except NoFeasiblePlan as error:
            outcome = error.outcome
        assert outcome in scenario["expected_solver_outcomes"], scenario["id"]


def test_v2_all_evaluations_seal_the_held_out_test_split() -> None:
    dataset = load_dataset("planning-research-v2")

    selected = select_evaluation_scenarios(dataset, "ALL")

    assert len(selected) == 102
    assert {scenario["split"] for scenario in selected} == {
        "TRAIN",
        "DEVELOPMENT",
        "VALIDATION",
    }
    with pytest.raises(ValueError, match="HELD_OUT_TEST is sealed"):
        select_evaluation_scenarios(dataset, "HELD_OUT_TEST")


def test_live_model_evaluation_is_rejected_without_spending() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/evaluations",
            json={
                "dataset_version": "planning-research-v2",
                "strategy": "LANGGRAPH_FIXTURE_AGENT",
                "configuration": {"model_mode": "LIVE_MODEL"},
            },
        )

    assert response.status_code == 409
    assert "PENDING_AUTHORIZATION" in response.json()["detail"]


def test_held_out_evaluation_is_rejected_until_candidate_freeze() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/evaluations",
            json={
                "dataset_version": "planning-research-v2",
                "strategy": "DETERMINISTIC_OR_TOOLS_BASELINE",
                "configuration": {"selected_split": "HELD_OUT_TEST"},
            },
        )

    assert response.status_code == 409
    assert "HELD_OUT_TEST is sealed" in response.json()["detail"]


def test_dspy_plan_is_zero_call_and_excludes_validation_and_test_examples() -> None:
    plan = build_dspy_optimization_plan()
    dataset = load_dataset("planning-research-v2")
    scenario_ids = {
        split: {
            scenario["id"]
            for scenario in dataset["scenarios"]
            if scenario["split"] == split
        }
        for split in ("TRAIN", "DEVELOPMENT", "VALIDATION", "HELD_OUT_TEST")
    }

    assert plan["status"] == "PENDING_AUTHORIZATION"
    assert plan["execution_status"] == "NOT_EXECUTED"
    assert plan["live_model_calls"] == 0
    assert plan["estimated_cost_usd"] == "0"
    assert set(plan["train_scenario_ids"]) == scenario_ids["TRAIN"]
    assert set(plan["development_scenario_ids"]) == scenario_ids["DEVELOPMENT"]
    assert not (set(plan["train_scenario_ids"]) & scenario_ids["HELD_OUT_TEST"])
    assert plan["validation_scenario_ids_in_plan"] is False
    assert plan["held_out_scenario_ids_in_plan"] is False


def test_dspy_plan_rejects_cross_split_leakage_groups(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.evaluation import dspy_optimization

    dataset = load_dataset("planning-research-v2")
    rows = [dict(scenario) for scenario in dataset["scenarios"]]
    train = next(row for row in rows if row["split"] == "TRAIN")
    development = next(row for row in rows if row["split"] == "DEVELOPMENT")
    train["leakage_group"] = development["leakage_group"]
    monkeypatch.setattr(dspy_optimization, "load_dataset", lambda _version: dataset | {"scenarios": rows})

    with pytest.raises(ValueError, match="leakage groups must be disjoint"):
        dspy_optimization.build_dspy_optimization_plan()


def test_dspy_example_builder_filters_unscorable_scenarios_and_protects_test_split() -> None:
    pytest.importorskip("dspy")
    from app.evaluation.dspy_optimization import build_dspy_examples

    train_examples = build_dspy_examples("planning-research-v2", "TRAIN")
    validation_examples = build_dspy_examples(
        "planning-research-v2", "VALIDATION", candidate_frozen=True
    )

    assert len(train_examples) == 26
    assert len(validation_examples) == 26
    with pytest.raises(ValueError, match="only after the candidate prompt is frozen"):
        build_dspy_examples("planning-research-v2", "VALIDATION")
    with pytest.raises(ValueError, match="cannot read HELD_OUT_TEST"):
        build_dspy_examples("planning-research-v2", "HELD_OUT_TEST", candidate_frozen=True)


def test_dspy_budget_guard_rejects_before_the_provider_call() -> None:
    pytest.importorskip("dspy")
    from decimal import Decimal

    from app.evaluation.dspy_optimization import build_budget_guarded_dspy_lm

    lm = build_budget_guarded_dspy_lm(
        model="openai/gpt-5.4-mini-2026-03-17",
        api_key="test-only-not-a-real-key",
        api_base="https://api.openai.com/v1",
        max_model_calls=1,
        cost_budget_usd=Decimal("0.000000000001"),
        input_usd_per_million_tokens=Decimal("0.75"),
        output_usd_per_million_tokens=Decimal("4.50"),
        max_output_tokens=16_000,
    )

    with pytest.raises(RuntimeError, match="cost budget exhausted before provider request"):
        lm("synthetic prompt that cannot fit in the configured budget")

    assert lm.budget_snapshot()["model_call_count"] == 0


def test_fixture_dataset_records_recovery_and_non_recovery() -> None:
    dataset = load_dataset("planning-research-v1")
    scenarios = [item for item in dataset["scenarios"] if item["category"] == "tool_failure_recovery"]

    for scenario in scenarios:
        request = TripRequest.model_validate(scenario["request"])
        result = _run_fixture_evaluation_scenario(scenario, request)
        tool_name = scenario["failure_injection"]["tool_name"]
        attempts = [item["status"] for item in result["observations"] if item["name"] == tool_name]
        recovered = "failed" in attempts and "succeeded" in attempts

        assert result["solver_outcome"] in scenario["expected_solver_outcomes"]
        assert result["status"] == "completed"
        assert recovered is scenario["expected_tool_recovered"]


def test_fixture_strategy_matches_planning_research_outcomes_and_uncertainty() -> None:
    dataset = load_dataset("planning-research-v1")
    for scenario in dataset["scenarios"]:
        request = TripRequest.model_validate(scenario["request"])
        result = _run_fixture_evaluation_scenario(scenario, request)
        outcome = result.get("solver_outcome")
        if result.get("status") == "awaiting_clarification":
            outcome = "INSUFFICIENT_DATA"
        assessments = {
            item["name"]: item["status"]
            for item in result.get("itinerary", {}).get("constraint_assessments", [])
        }

        assert outcome in scenario["expected_solver_outcomes"], scenario["id"]
        assert all(assessments.get(name) == "UNVERIFIED" for name in scenario["unverified_constraints"]), scenario["id"]

        if scenario.get("replan_request"):
            revised_scenario = {**scenario, "failure_injection": {}}
            revised = _run_fixture_evaluation_scenario(
                revised_scenario,
                TripRequest.model_validate(scenario["replan_request"]),
            )
            closed_place = scenario["environment_change"]["place"]
            assert revised.get("solver_outcome") in scenario.get(
                "expected_replan_outcomes", scenario["expected_solver_outcomes"]
            ), scenario["id"]
            assert closed_place not in {
                day["city"] for day in revised.get("itinerary", {}).get("days", [])
            }, scenario["id"]


def test_fixture_dynamic_replanning_avoids_a_user_reported_closure() -> None:
    dataset = load_dataset("planning-research-v1")
    scenario = next(item for item in dataset["scenarios"] if item["category"] == "dynamic_replanning")
    initial = _run_fixture_evaluation_scenario(scenario, TripRequest.model_validate(scenario["request"]))
    revised = _run_fixture_evaluation_scenario(
        {**scenario, "failure_injection": {}},
        TripRequest.model_validate(scenario["replan_request"]),
    )
    closed_place = scenario["environment_change"]["place"]

    assert initial["status"] == "completed"
    assert revised["status"] == "completed"
    assert closed_place not in {day["city"] for day in revised["itinerary"]["days"]}


def test_fixture_distinguishes_missing_data_from_infeasibility() -> None:
    dataset = load_dataset("planning-research-v1")
    scenario = next(
        item for item in dataset["scenarios"] if item["id"].endswith("insufficient-unknown_origin")
    )
    result = _run_fixture_evaluation_scenario(scenario, TripRequest.model_validate(scenario["request"]))

    assert result["status"] == "failed"
    assert result["solver_outcome"] == "INSUFFICIENT_DATA"


def test_reproducibility_runner_labels_missing_dates_as_insufficient_data() -> None:
    dataset = load_dataset("planning-research-v1")
    scenario = next(item for item in dataset["scenarios"] if item["id"].endswith("missing_dates"))
    result = execute_scenario(
        scenario,
        "LANGGRAPH_FIXTURE_AGENT",
    )

    assert result["solver_outcome"] == "INSUFFICIENT_DATA"


def test_infeasibility_diagnostics_are_not_candidate_constraint_violations() -> None:
    diagnostic_only = {"cities": [], "checks": [{"name": "route_feasibility", "passed": False}]}
    invalid_candidate = {"cities": ["Rotorua"], "checks": [{"name": "budget_compliance", "passed": False}]}

    assert has_hard_constraint_violation(diagnostic_only) is False
    assert has_hard_constraint_violation(invalid_candidate) is True


def test_route_and_budget_diagnostics_are_not_candidate_feasibility_scores() -> None:
    diagnostic_only = {"cities": []}
    check_map = {"route_feasibility": False, "budget_compliance": False}

    assert candidate_constraint_check(diagnostic_only, check_map, "route_feasibility") is None
    assert candidate_constraint_check(diagnostic_only, check_map, "budget_compliance") is None


def test_solver_reports_only_a_solver_proven_status() -> None:
    request = TripRequest(
        goal="Plan a two-day Auckland to Rotorua trip.",
        origin="Auckland",
        destination="Rotorua",
        start_date="2027-01-10",
        end_date="2027-01-11",
        budget_total_minor=300_000,
    )

    result = optimize_itinerary(request)

    assert result.solver_outcome in {"OPTIMAL", "FEASIBLE"}
    assert any(item.name == "route_data_quality" and item.status == "UNVERIFIED" for item in result.constraint_assessments)


def test_unsupported_hard_requirements_remain_unverified() -> None:
    request = TripRequest(
        goal="Plan a Rotorua visit with a short walk.",
        destination="Rotorua",
        start_date="2027-01-10",
        end_date="2027-01-11",
        budget_total_minor=150_000,
        max_walking_distance_km=3,
        additional_requirements="Only visit venues open after 10:00 and spend 2 hours at the activity.",
    )

    itinerary = optimize_itinerary(request)
    assessments = {item.name: item for item in itinerary.constraint_assessments}

    assert assessments["maximum_walking_distance"].status == "UNVERIFIED"
    assert assessments["free_text_requirements"].status == "UNVERIFIED"
    assert assessments["free_text_requirements"].hard is None
    assert assessments["opening_hours"].status == "UNVERIFIED"
    assert assessments["activity_duration"].status == "UNVERIFIED"
    assert assessments["estimated_price_data"].status == "UNVERIFIED"


def test_transport_availability_requirement_is_preserved_for_driving_cases() -> None:
    dataset = load_dataset("planning-research-v2")
    cases = [
        scenario
        for scenario in dataset["scenarios"]
        if scenario["id"] in {"lab-validation-13-01", "lab-validation-13-02"}
    ]

    assert len(cases) == 2
    for scenario in cases:
        request = TripRequest.model_validate(scenario["request"])
        itinerary = optimize_itinerary(request)
        assessments = {item.name: item for item in itinerary.constraint_assessments}

        assert request.transportation == "driving"
        assert transport_availability_requested(request)
        assert assessments["transport_availability"].status == "UNVERIFIED"
        assert assessments["free_text_requirements"].status == "UNVERIFIED"
        assert all(day.route_availability_status == "UNVERIFIED" for day in itinerary.days)
        assert itinerary.solver_status == "SOLVER_OPTIMAL"
        assert itinerary.model_feasibility_status == "MODEL_FEASIBLE"
        assert itinerary.real_world_feasibility_status == "REAL_WORLD_FEASIBILITY_UNVERIFIED"


def test_feasibility_statuses_keep_solver_model_and_world_evidence_separate() -> None:
    request = TripRequest(
        goal="Plan a short Rotorua visit.",
        destination="Rotorua",
        start_date="2027-01-10",
        end_date="2027-01-11",
    )
    itinerary = optimize_itinerary(request)

    assert itinerary.solver_status == "SOLVER_OPTIMAL"
    assert itinerary.solver_outcome == "OPTIMAL"
    assert itinerary.model_feasibility_status == "MODEL_FEASIBLE"
    assert itinerary.real_world_feasibility_status == "REAL_WORLD_FEASIBILITY_UNVERIFIED"
    assert derive_feasibility_statuses("INSUFFICIENT_DATA", [], []) == (
        "INSUFFICIENT_DATA",
        "INSUFFICIENT_DATA",
        "INSUFFICIENT_DATA",
    )


def test_driving_request_without_availability_requirement_does_not_invent_one() -> None:
    request = TripRequest(
        goal="Plan a two-day Rotorua visit.",
        destination="Rotorua",
        start_date="2027-01-10",
        end_date="2027-01-11",
    )

    assert not transport_availability_requested(request)
    itinerary = optimize_itinerary(request)
    assessments = {item.name: item for item in itinerary.constraint_assessments}
    assert assessments["transport_availability"].status == "NOT_APPLICABLE"


def test_missing_trip_dates_are_not_reported_as_infeasible() -> None:
    request = TripRequest(goal="Plan a short trip to Rotorua.", destination="Rotorua")

    with pytest.raises(NoFeasiblePlan) as error:
        optimize_itinerary(request)

    assert error.value.outcome == "INSUFFICIENT_DATA"


def test_strategy_inventory_does_not_claim_live_validation() -> None:
    catalog = strategy_catalog(Settings(model_provider="FIXTURE_MODEL"))
    by_id = {item["id"]: item for item in catalog}

    assert set(by_id) == {
        "DETERMINISTIC_SOLVER",
        "LLM_DIRECT",
        "LLM_TOOL_CALLING_NO_SOLVER",
        "LLM_TOOL_CALLING",
        "REACT",
        "PLAN_AND_EXECUTE",
        "REFLECTION",
        "HYBRID_LLM_OR_TOOLS",
    }
    assert by_id["DETERMINISTIC_SOLVER"]["readiness"] == "READY_OFFLINE"
    assert by_id["LLM_DIRECT"]["readiness"] == "READY_WITH_FIXTURE"
    assert by_id["LLM_TOOL_CALLING_NO_SOLVER"]["readiness"] == "READY_WITH_FIXTURE"
    assert by_id["HYBRID_LLM_OR_TOOLS"]["readiness"] == "READY_WITH_FIXTURE"
    assert by_id["PLAN_AND_EXECUTE"]["implementation"] == "IMPLEMENTED"
    assert by_id["PLAN_AND_EXECUTE"]["readiness"] == "READY_WITH_FIXTURE"
    assert "not an independent comparison arm" in by_id["LLM_TOOL_CALLING"]["execution_note"]
    assert "bounded incremental action-observation turns" in by_id["REACT"]["execution_note"]
    assert all(item["live_model_validation"] == "NOT_TESTED" for item in catalog)


def test_strategy_catalog_is_exposed_without_a_database_dependency() -> None:
    with TestClient(app) as client:
        response = client.get("/api/strategies")

    assert response.status_code == 200
    catalog = {item["id"]: item for item in response.json()}
    assert catalog["DETERMINISTIC_SOLVER"]["readiness"] == "READY_OFFLINE"
    assert catalog["LLM_DIRECT"]["readiness"] == "READY_WITH_FIXTURE"
    assert catalog["LLM_TOOL_CALLING_NO_SOLVER"]["readiness"] == "READY_WITH_FIXTURE"


def test_planning_research_dataset_can_be_started_through_the_api(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeSession:
        evaluation = None

        def add(self, evaluation: object) -> None:
            self.evaluation = evaluation
            evaluation.id = uuid4()  # type: ignore[attr-defined]
            evaluation.started_at = datetime.now(timezone.utc)  # type: ignore[attr-defined]

        def commit(self) -> None:
            pass

        def refresh(self, evaluation: object) -> None:
            assert evaluation is self.evaluation

    fake_session = FakeSession()

    def override_get_db():
        yield fake_session

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.api.router.run_evaluation_task", lambda _evaluation_id: None)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/evaluations",
                json={
                    "dataset_version": "planning-research-v1",
                    "strategy": "DETERMINISTIC_OR_TOOLS_BASELINE",
                },
            )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 202
    assert response.json()["dataset_version"] == "planning-research-v1"
