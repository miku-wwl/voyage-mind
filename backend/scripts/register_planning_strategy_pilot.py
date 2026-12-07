from __future__ import annotations

import argparse
import hashlib
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from app.agent.plan_schemas import DirectPlanProposal, PlanDayProposal
from app.domain.schemas import TripRequest
from app.evaluation.planning_strategies import evaluate_direct_proposal
from app.planning.optimizer import ACTIVITY_COST_MINOR
from app.tools.simulated_environment import CITY_POINTS, route_options, simulated_accommodation

DATASET_PATH = (
    Path(__file__).parents[1]
    / "app"
    / "evaluation"
    / "datasets"
    / "planning-strategy-pilot-v1.json"
)
DATASET_VERSION = "planning-strategy-pilot-v1"

TASKS: list[dict[str, Any]] = [
    {
        "id": "closed-balanced-north-01",
        "information_condition": "CLOSED_WORLD",
        "expected_outcome": "FEASIBLE",
        "request": {
            "goal": "Plan a practical two-day New Zealand driving trip from Wellington to Auckland within NZD 3,000.",
            "origin": "Wellington",
            "destination": "Auckland",
            "start_date": "2027-02-08",
            "end_date": "2027-02-09",
            "travellers": 2,
            "currency": "NZD",
            "budget_total_minor": 300000,
            "transportation": "driving",
            "travel_style": "balanced",
            "accommodation_preference": "flexible",
            "max_daily_driving_minutes": 600,
            "must_visit": ["Auckland"],
        },
        "candidate_cities": ["wellington", "auckland", "taupo"],
    },
    {
        "id": "closed-balanced-south-02",
        "information_condition": "CLOSED_WORLD",
        "expected_outcome": "FEASIBLE",
        "request": {
            "goal": "Plan a two-day South Island driving trip from Christchurch to Queenstown; stay within NZD 4,000 and visit Queenstown.",
            "origin": "Christchurch",
            "destination": "Queenstown",
            "start_date": "2027-02-15",
            "end_date": "2027-02-16",
            "travellers": 2,
            "currency": "NZD",
            "budget_total_minor": 400000,
            "transportation": "driving",
            "travel_style": "balanced",
            "accommodation_preference": "flexible",
            "max_daily_driving_minutes": 480,
            "must_visit": ["Queenstown"],
        },
        "candidate_cities": ["christchurch", "queenstown", "wanaka", "lake-tekapo"],
    },
    {
        "id": "closed-budget-infeasible-03",
        "information_condition": "CLOSED_WORLD",
        "expected_outcome": "INFEASIBLE",
        "request": {
            "goal": "Plan a two-day drive from Wellington to Auckland for two people, but the total hard budget is only NZD 1.00.",
            "origin": "Wellington",
            "destination": "Auckland",
            "start_date": "2027-02-22",
            "end_date": "2027-02-23",
            "travellers": 2,
            "currency": "NZD",
            "budget_total_minor": 100,
            "transportation": "driving",
            "travel_style": "balanced",
            "accommodation_preference": "flexible",
            "max_daily_driving_minutes": 600,
            "must_visit": ["Auckland"],
        },
        "candidate_cities": ["wellington", "auckland", "taupo"],
    },
    {
        "id": "open-south-discovery-04",
        "information_condition": "OPEN_WORLD",
        "expected_outcome": "FEASIBLE",
        "request": {
            "goal": "Discover a feasible two-day South Island driving itinerary from Christchurch. It must visit Queenstown, avoid Dunedin, and stay within NZD 4,000.",
            "origin": "Christchurch",
            "destination": "South Island",
            "start_date": "2027-03-01",
            "end_date": "2027-03-02",
            "travellers": 2,
            "currency": "NZD",
            "budget_total_minor": 400000,
            "transportation": "driving",
            "travel_style": "balanced",
            "accommodation_preference": "flexible",
            "max_daily_driving_minutes": 480,
            "must_visit": ["Queenstown"],
            "excluded_places": ["Dunedin"],
        },
    },
    {
        "id": "open-north-discovery-05",
        "information_condition": "OPEN_WORLD",
        "expected_outcome": "FEASIBLE",
        "request": {
            "goal": "Find a three-day North Island driving plan from Auckland. Include Rotorua, exclude Taupo, and keep total estimates within NZD 3,000.",
            "origin": "Auckland",
            "destination": "North Island",
            "start_date": "2027-03-08",
            "end_date": "2027-03-10",
            "travellers": 2,
            "currency": "NZD",
            "budget_total_minor": 300000,
            "transportation": "driving",
            "travel_style": "balanced",
            "accommodation_preference": "flexible",
            "max_daily_driving_minutes": 480,
            "must_visit": ["Rotorua"],
            "excluded_places": ["Taupo"],
        },
    },
    {
        "id": "open-budget-infeasible-06",
        "information_condition": "OPEN_WORLD",
        "expected_outcome": "INFEASIBLE",
        "request": {
            "goal": "Explore a two-day New Zealand driving trip from Auckland, but the total hard budget is only NZD 1.00.",
            "origin": "Auckland",
            "destination": "New Zealand",
            "start_date": "2027-03-15",
            "end_date": "2027-03-16",
            "travellers": 2,
            "currency": "NZD",
            "budget_total_minor": 100,
            "transportation": "driving",
            "travel_style": "balanced",
            "accommodation_preference": "flexible",
            "max_daily_driving_minutes": 480,
        },
    },
]

FEASIBLE_WITNESS_CITY_IDS = {
    "closed-balanced-north-01": ["auckland", "auckland"],
    "closed-balanced-south-02": ["queenstown", "queenstown"],
    "open-south-discovery-04": ["queenstown", "queenstown"],
    "open-north-discovery-05": ["rotorua", "rotorua", "rotorua"],
}


def _closed_world_facts(case: dict[str, Any]) -> dict[str, Any] | None:
    candidate_ids = case.get("candidate_cities")
    if not isinstance(candidate_ids, list):
        return None
    request = TripRequest.model_validate(case["request"])
    origin_key = next(
        key for key, item in CITY_POINTS.items() if item["name"] == request.origin
    )
    permitted = list(dict.fromkeys([origin_key, *candidate_ids]))
    city_facts = [
        {
            "evidence_id": f"city:{key}",
            "city_id": key,
            "name": CITY_POINTS[key]["name"],
            "island": CITY_POINTS[key]["island"],
            "latitude": CITY_POINTS[key]["lat"],
            "longitude": CITY_POINTS[key]["lon"],
            "source_type": "STATIC_REFERENCE_DATA",
        }
        for key in permitted
    ]
    route_facts = []
    for origin in permitted:
        for destination in candidate_ids:
            route = route_options(
                CITY_POINTS[origin]["name"],
                CITY_POINTS[destination]["name"],
                request.transportation,
            )
            route_facts.append(
                {
                    "evidence_id": f"route:{origin}:{destination}",
                    "origin_id": origin,
                    "destination_id": destination,
                    "distance_m": route["distance_m"],
                    "duration_minutes": route["duration_minutes"],
                    "estimated_cost_minor": route["estimated_cost_minor"],
                    "route_type": route["route_type"],
                    "availability_status": route["availability_status"],
                    "data_mode": route["data_mode"],
                }
            )
    accommodation_facts = []
    for city_id in candidate_ids:
        option = simulated_accommodation(
            CITY_POINTS[city_id]["name"],
            max(0, (request.days or 1) - 1),
            request.travellers,
        )[0]
        accommodation_facts.append(
            {
                "evidence_id": f"stay:{city_id}",
                "city_id": city_id,
                "nightly_cost_minor": option["nightly_cost_minor"],
                "total_cost_minor": option["total_cost_minor"],
                "availability": option["availability"],
                "data_mode": option["data_mode"],
            }
        )
    return {
        "information_condition": "CLOSED_WORLD",
        "candidate_city_ids": candidate_ids,
        "city_facts": city_facts,
        "route_facts": route_facts,
        "accommodation_facts": accommodation_facts,
        "fact_boundary": (
            "This is the complete finite fact set for this task. Route, stay, and price "
            "values are simulated; real geometry, prices, and availability remain unknown."
        ),
    }


def _confirm_expected_outcome(case: dict[str, Any]) -> None:
    request = TripRequest.model_validate(case["request"])
    expected = case["expected_outcome"]
    if expected == "FEASIBLE":
        city_ids = FEASIBLE_WITNESS_CITY_IDS.get(str(case["id"]))
        if city_ids is None or request.start_date is None:
            raise ValueError(f"Registered feasible task {case['id']} has no fixed witness.")
        proposal = DirectPlanProposal(
            status="FEASIBLE",
            days=[
                PlanDayProposal(
                    day=index + 1,
                    date=request.start_date + timedelta(days=index),
                    city_id=city_id,
                )
                for index, city_id in enumerate(city_ids)
            ],
            unknown_constraints_preserved=[
                "REAL_ROUTE_GEOMETRY",
                "LIVE_PRICE",
                "LIVE_AVAILABILITY",
            ],
            summary="Preregistered feasibility witness; not supplied to model arms.",
        )
        result = evaluate_direct_proposal(request, proposal, "FEASIBLE")
        if not result["task_success"]:
            raise ValueError(
                f"Registered feasible task {case['id']} failed the independent witness validator: "
                f"{result['hard_constraint_violations']}"
            )
        case["expected_outcome_basis"] = {
            "type": "INDEPENDENT_FEASIBLE_WITNESS",
            "witness_city_ids": city_ids,
            "validator_passed": True,
        }
        return

    if expected == "INFEASIBLE":
        minimum_activity_only_minor = ACTIVITY_COST_MINOR * int(request.days or 0)
        if (
            request.budget_total_minor is None
            or minimum_activity_only_minor <= request.budget_total_minor
        ):
            raise ValueError(
                f"Registered infeasible task {case['id']} has no proved activity-cost lower bound."
            )
        case["expected_outcome_basis"] = {
            "type": "INDEPENDENT_BUDGET_LOWER_BOUND",
            "minimum_activity_only_minor": minimum_activity_only_minor,
            "budget_total_minor": request.budget_total_minor,
            "strictly_exceeds_budget": True,
        }
        return
    raise ValueError(f"Unsupported registered expected outcome for {case['id']}: {expected}")


def build_dataset() -> dict[str, Any]:
    cases: list[dict[str, Any]] = []
    for task in TASKS:
        case = dict(task)
        request = TripRequest.model_validate(case["request"])
        case["request"] = request.model_dump(mode="json")
        facts = _closed_world_facts(case)
        if facts is not None:
            case["closed_world_facts"] = facts
        else:
            case["open_world_boundary"] = (
                "The direct strategy receives only the user request. Tool-enabled arms "
                "can query only VoyageMind's local static reference catalog and synthetic simulator."
            )
        _confirm_expected_outcome(case)
        cases.append(case)
    return {
        "dataset_version": DATASET_VERSION,
        "study_status": "REGISTERED_NOT_EXECUTED",
        "created_date_utc": "2026-12-07",
        "license": (
            "Project-authored synthetic tasks and simulation facts; city reference points "
            "reuse the existing Wikidata CC0-backed static fixture."
        ),
        "methodology": {
            "design": "Paired four-arm pilot: deterministic OR-Tools, direct structured LLM, tool calling without solver, hybrid LLM plus OR-Tools.",
            "sample_size": 6,
            "information_conditions": {
                "CLOSED_WORLD": 3,
                "OPEN_WORLD": 3,
            },
            "primary_metric": "task_success",
            "secondary_metrics": [
                "hard_constraint_violations",
                "unknown_constraint_preservation",
                "information_discovery",
                "correct_infeasibility_detection",
                "tool_calls",
                "model_calls",
                "actual_token_usage",
                "latency_ms",
                "estimated_cost_per_success",
            ],
            "fairness_rules": [
                "Closed-world arms receive the identical complete task-specific candidate, route, and synthetic stay facts.",
                "The closed-world tool wrapper cannot return facts outside that registered finite set.",
                "Open-world direct LLM receives only the request; tool arms query local static and synthetic tools.",
                "Open-world deterministic solver is labeled FULL_STATIC_CATALOG_ORACLE and is not treated as an equal-information arm.",
                "Expected feasible labels have a preregistered independent validator-passing witness; infeasible labels have a preregistered budget lower-bound proof.",
                "All four arms use the same independent hard-constraint validator.",
                "Direct and tool-only plans are never repaired by OR-Tools.",
                "The same registered DeepSeek model version is used for all model-backed arms; provider retries are zero.",
                "All scenarios and tool outputs are synthetic or static references; no travel service or booking endpoint is called.",
            ],
            "stopping_rule": (
                "Stop the entire paid batch on any unknown/reserved cost, provider failure, "
                "budget reservation failure, or cumulative phase cap. No automatic retry."
            ),
            "limitations": [
                "Small pilot; no statistical significance or generalization claim.",
                "The deterministic open-world arm has full static-catalog oracle information.",
                "Synthetic travel times and prices do not establish real-world feasibility.",
            ],
        },
        "model_protocol": {
            "provider": "DEEPSEEK_API",
            "model": "deepseek-flash",
            "pricing_version": "deepseek-official-pricing-2026-12-07-peak",
            "input_price_usd_per_million_tokens": "0.30",
            "output_price_usd_per_million_tokens": "1.20",
            "provider_retries": 0,
            "max_output_tokens": 600,
            "max_steps": 3,
            "max_tool_calls": 4,
            "per_run_budget_cap_usd": "0.030000",
            "batch_budget_cap_usd": "0.250000",
            "phase_budget_cap_usd": "0.250000",
            "batch_id": "voyagemind-v2.0-deepseek-gate-b",
        },
        "cases": cases,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Register the offline, synthetic Gate B pilot dataset.")
    parser.add_argument("--force", action="store_true", help="Replace the preregistration file before execution.")
    args = parser.parse_args()
    if DATASET_PATH.exists() and not args.force:
        raise SystemExit(f"Refusing to overwrite registered dataset: {DATASET_PATH}")
    dataset = build_dataset()
    encoded = (json.dumps(dataset, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    DATASET_PATH.write_bytes(encoded)
    print(
        json.dumps(
            {
                "dataset": str(DATASET_PATH),
                "dataset_version": dataset["dataset_version"],
                "study_status": dataset["study_status"],
                "case_count": len(dataset["cases"]),
                "sha256": hashlib.sha256(encoded).hexdigest(),
                "closed_world_tasks": sum(
                    case["information_condition"] == "CLOSED_WORLD" for case in dataset["cases"]
                ),
                "open_world_tasks": sum(
                    case["information_condition"] == "OPEN_WORLD" for case in dataset["cases"]
                ),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
