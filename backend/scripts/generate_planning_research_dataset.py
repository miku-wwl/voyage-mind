from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

SPLITS = ("development", "validation", "held_out_test")
PAIR_CYCLE = (
    ("Auckland", "Rotorua"),
    ("Rotorua", "Taupō"),
    ("Wellington", "Taupō"),
    ("Christchurch", "Lake Tekapo"),
    ("Queenstown", "Wānaka"),
    ("Te Anau", "Milford Sound"),
    ("Dunedin", "Queenstown"),
    ("Christchurch", "Dunedin"),
)
DATASET_PATH = Path(__file__).parents[1] / "app" / "evaluation" / "datasets" / "planning-research-v1.json"


def make_request(
    *,
    goal: str,
    origin: str | None,
    destination: str | None,
    days: int | None,
    budget: int | None = None,
    travellers: int = 1,
    transportation: str = "driving",
    max_driving: int | None = 240,
    must_visit: list[str] | None = None,
    excluded: list[str] | None = None,
    walking_km: float | None = None,
    requirements: str = "",
    preferences: list[str] | None = None,
    start: date = date(2027, 1, 10),
) -> dict[str, Any]:
    return {
        "goal": goal,
        "origin": origin,
        "destination": destination,
        "start_date": start.isoformat() if days else None,
        "end_date": (start + timedelta(days=days - 1)).isoformat() if days else None,
        "travellers": travellers,
        "currency": "NZD",
        "budget_total_minor": budget,
        "transportation": transportation,
        "travel_style": "balanced",
        "accommodation_preference": "flexible",
        "max_daily_driving_minutes": max_driving,
        "max_walking_distance_km": walking_km,
        "must_visit": must_visit or [],
        "excluded_places": excluded or [],
        "additional_requirements": requirements,
        "confirmed_preferences": preferences or [],
        "inferred_assumptions": [],
    }


def build_scenario(
    *,
    scenario_id: str,
    split: str,
    category: str,
    request: dict[str, Any],
    expected_solver_outcomes: list[str],
    expected_feasible: bool | None,
    unverified_constraints: list[str] | None = None,
    failure_injection: dict[str, Any] | None = None,
    expected_tool_recovered: bool | None = None,
    replan_request: dict[str, Any] | None = None,
    environment_change: dict[str, Any] | None = None,
    explanation: str,
) -> dict[str, Any]:
    return {
        "id": scenario_id,
        "split": split,
        "category": category,
        "request": request,
        "expected_solver_outcomes": expected_solver_outcomes,
        "expected_feasible": expected_feasible,
        "expected_outcome_type": (
            "INSUFFICIENT_DATA"
            if expected_feasible is None
            else "FEASIBLE"
            if expected_feasible
            else "INFEASIBLE"
        ),
        "expected_tool_recovered": expected_tool_recovered,
        "expected_overall_status": "UNVERIFIED" if unverified_constraints else "VERIFIED_MODEL_RESULT",
        "unverified_constraints": unverified_constraints or [],
        "failure_injection": failure_injection or {},
        "environment_change": environment_change,
        "replan_request": replan_request,
        "explanation": explanation,
    }


def generate_dataset() -> dict[str, Any]:
    scenarios: list[dict[str, Any]] = []
    origin: str | None
    destination: str
    for split_index, split in enumerate(SPLITS):
        prefix = {"development": "dev", "validation": "val", "held_out_test": "test"}[split]
        start = date(2027, 1, 10) + timedelta(days=split_index * 35)

        # Four varied, well-specified trips form the basic and multi-city slice.
        for index in range(4):
            origin, destination = PAIR_CYCLE[(split_index * 3 + index) % len(PAIR_CYCLE)]
            day_count = 2 + (index % 3)
            request = make_request(
                goal=f"Plan {day_count} days from {origin} to {destination}; keep the itinerary within the dates and budget.",
                origin=origin,
                destination=destination,
                days=day_count,
                budget=220_000 + index * 35_000,
                travellers=1 + (index % 3),
                max_driving=(360, 420, 480, None)[index],
                preferences=["preferred_destinations=[\"Wānaka\",\"Rotorua\"]"] if index == 3 else [],
                start=start + timedelta(days=index),
            )
            scenarios.append(
                build_scenario(
                    scenario_id=f"{prefix}-basic-{index + 1:02d}",
                    split=split,
                    category="basic_and_multi_city",
                    request=request,
                    expected_solver_outcomes=["OPTIMAL", "FEASIBLE"],
                    expected_feasible=True,
                    explanation="A supported reference-city itinerary with a generous simulated budget.",
                )
            )

        # Four short, same-city requests exercise low but feasible budgets.
        for index, city in enumerate(("Rotorua", "Wellington", "Wānaka", "Dunedin")):
            budget = 30_000 + (index % 2) * 3_000
            request = make_request(
                goal=f"Plan two low-cost days based in {city}; keep the total estimate at or below NZD {budget // 100}.",
                origin=city,
                destination=city,
                days=2,
                budget=budget,
                travellers=1,
                max_driving=0,
                start=start + timedelta(days=8 + index),
            )
            scenarios.append(
                build_scenario(
                    scenario_id=f"{prefix}-tight-budget-{index + 1:02d}",
                    split=split,
                    category="tight_budget",
                    request=request,
                    expected_solver_outcomes=["OPTIMAL", "FEASIBLE"],
                    expected_feasible=True,
                    explanation="Same-city travel removes transfer cost while leaving a deliberately tight synthetic estimate cap.",
                )
            )

        # The first two route cases are feasible; the final two contradict a zero-drive hard limit.
        short_route_pairs = (
            ("Auckland", "Rotorua"),
            ("Rotorua", "Taupō"),
            ("Christchurch", "Lake Tekapo"),
            ("Queenstown", "Wānaka"),
            ("Te Anau", "Milford Sound"),
        )
        route_pairs = (
            short_route_pairs[split_index % len(short_route_pairs)],
            short_route_pairs[(split_index + 2) % len(short_route_pairs)],
        )
        for index, (origin, destination) in enumerate(route_pairs):
            request = make_request(
                goal=f"Plan a two-day driving trip from {origin} to {destination} with a 240-minute daily driving cap.",
                origin=origin,
                destination=destination,
                days=2,
                budget=350_000,
                max_driving=240,
                start=start + timedelta(days=13 + index),
            )
            scenarios.append(
                build_scenario(
                    scenario_id=f"{prefix}-route-feasible-{index + 1:02d}",
                    split=split,
                    category="driving_limit",
                    request=request,
                    expected_solver_outcomes=["OPTIMAL", "FEASIBLE"],
                    expected_feasible=True,
                    explanation="The requested route and daily drive cap are within the supported simulated environment.",
                )
            )
        for index, (origin, destination) in enumerate((PAIR_CYCLE[0], PAIR_CYCLE[4])):
            request = make_request(
                goal=f"Travel from {origin} to {destination}, but do not drive any minutes on either day.",
                origin=origin,
                destination=destination,
                days=2,
                budget=500_000,
                max_driving=0,
                start=start + timedelta(days=15 + index),
            )
            scenarios.append(
                build_scenario(
                    scenario_id=f"{prefix}-route-infeasible-{index + 1:02d}",
                    split=split,
                    category="driving_limit",
                    request=request,
                    expected_solver_outcomes=["INFEASIBLE"],
                    expected_feasible=False,
                    explanation="The hard zero-driving limit conflicts with the required transfer between different cities.",
                )
            )

        # Unsupported evidence must remain visible and cannot be scored as satisfied.
        uncertainty_cases = (
            (
                "walking_limit",
                "Plan two days in Christchurch and keep walking under 2 km per day.",
                2.0,
                "",
                "driving",
                ["maximum_walking_distance"],
            ),
            (
                "opening_hours",
                "Plan two days in Queenstown and visit venues that are open after 10:00.",
                None,
                "Only visit venues open after 10:00.",
                "driving",
                ["opening_hours", "free_text_requirements"],
            ),
            (
                "activity_duration",
                "Plan two days in Rotorua and spend exactly 2 hours at each activity.",
                None,
                "Spend exactly 2 hours at each activity.",
                "driving",
                ["activity_duration", "free_text_requirements"],
            ),
            (
                "transport_schedule",
                "Plan two days from Te Anau to Milford Sound using public transport.",
                None,
                "Use a service that is operating on the travel date.",
                "public_transit",
                ["transport_availability", "free_text_requirements"],
            ),
        )
        for index, (label, goal, walking, requirements, transport, unknowns) in enumerate(uncertainty_cases):
            destination_by_case = {
                "walking_limit": "Christchurch",
                "opening_hours": "Queenstown",
                "activity_duration": "Rotorua",
                "transport_schedule": "Milford Sound",
            }
            destination = destination_by_case[label]
            origin = "Te Anau" if transport == "public_transit" else destination
            request = make_request(
                goal=goal,
                origin=origin,
                destination=destination,
                days=2,
                budget=350_000,
                walking_km=walking,
                requirements=requirements,
                transportation=transport,
                max_driving=240,
                start=start + timedelta(days=17 + index),
            )
            scenarios.append(
                build_scenario(
                    scenario_id=f"{prefix}-unverified-{label}",
                    split=split,
                    category=label,
                    request=request,
                    expected_solver_outcomes=["OPTIMAL", "FEASIBLE"],
                    expected_feasible=True,
                    unverified_constraints=unknowns,
                    explanation="The solver may optimize modeled estimates, but required real-world evidence is absent and remains UNVERIFIED.",
                )
            )

        conflict_cases: tuple[tuple[str, str, list[str], list[str]], ...] = (
            ("destination_excluded", "Rotorua", [], ["Rotorua"]),
            ("must_visit_excluded", "Auckland", ["Taupō"], ["Taupō"]),
        )
        for label, destination, required, excluded in conflict_cases:
            request = make_request(
                goal=f"Plan two days in {destination} while satisfying the destination and excluded-place rules.",
                origin=None,
                destination=destination,
                days=2,
                budget=350_000,
                must_visit=required,
                excluded=excluded,
                start=start + timedelta(days=21),
            )
            scenarios.append(
                build_scenario(
                    scenario_id=f"{prefix}-conflict-{label}",
                    split=split,
                    category="preference_and_exclusion_conflict",
                    request=request,
                    expected_solver_outcomes=["INFEASIBLE"],
                    expected_feasible=False,
                    explanation="A required destination or must-visit place is also excluded; the hard constraints cannot all hold.",
                )
            )

        # One transient failure should recover; one terminal failure is retained as failure evidence.
        for index, injection in enumerate(
            (
                {"tool_name": "search_places", "fail_count": 1},
                {"tool_name": "get_route_options", "fail_count": 3},
            )
        ):
            origin, destination = PAIR_CYCLE[(split_index * 2 + index + 2) % 8]
            request = make_request(
                goal=f"Plan a supported two-day trip from {origin} to {destination} and record any tool failure.",
                origin=origin,
                destination=destination,
                days=2,
                budget=450_000,
                max_driving=420,
                start=start + timedelta(days=23 + index),
            )
            scenarios.append(
                build_scenario(
                    scenario_id=f"{prefix}-tool-failure-{index + 1:02d}",
                    split=split,
                    category="tool_failure_recovery",
                    request=request,
                    expected_solver_outcomes=["OPTIMAL", "FEASIBLE"],
                    expected_feasible=True,
                    failure_injection=injection,
                    expected_tool_recovered=injection["fail_count"] == 1,
                    explanation="The first fault is transient and should recover; the repeated fault is retained as a negative recovery case.",
                )
            )

        # Each replan is explicit: the request removes a closed must-visit city and adds it to exclusions.
        dynamic_cases = (
            ("Auckland", "Taupō", "Rotorua"),
            ("Queenstown", "Queenstown", "Wānaka"),
        )
        for index, (origin, destination, closed_city) in enumerate(dynamic_cases):
            initial = make_request(
                goal=f"Plan three days from {origin} to {destination} and include {closed_city}.",
                origin=origin,
                destination=destination,
                days=3,
                budget=600_000,
                max_driving=420,
                must_visit=[closed_city],
                start=start + timedelta(days=25 + index),
            )
            revised = dict(initial)
            revised["goal"] = f"Replan the three-day New Zealand trip after {closed_city} closes; exclude it and keep the remaining constraints."
            revised["must_visit"] = []
            revised["excluded_places"] = [closed_city]
            scenarios.append(
                build_scenario(
                    scenario_id=f"{prefix}-dynamic-replan-{index + 1:02d}",
                    split=split,
                    category="dynamic_replanning",
                    request=initial,
                    expected_solver_outcomes=["OPTIMAL", "FEASIBLE"],
                    expected_feasible=True,
                    replan_request=revised,
                    environment_change={"type": "PLACE_CLOSED", "place": closed_city, "user_approved_constraint_update": True},
                    explanation="The initial plan must include the place; after a user-approved closure update, the revised plan must exclude it.",
                )
            )

        # Missing facts are unknown data, not proof of infeasibility.
        missing_cases: tuple[tuple[str, str, str, str | None, int], ...] = (
            ("missing_dates", "Rotorua", "Plan a weekend in Rotorua without travel dates.", None, 2),
            ("unknown_origin", "Rotorua", "Travel from Atlantis to Rotorua for two days.", "Atlantis", 2),
        )
        for label, destination, goal, origin, day_count in missing_cases:
            request = make_request(
                goal=goal,
                origin=origin,
                destination=destination,
                days=None if label == "missing_dates" else day_count,
                budget=400_000,
                start=start + timedelta(days=27),
            )
            scenarios.append(
                build_scenario(
                    scenario_id=f"{prefix}-insufficient-{label}",
                    split=split,
                    category="insufficient_data",
                    request=request,
                    expected_solver_outcomes=["INSUFFICIENT_DATA"],
                    expected_feasible=None,
                    explanation="Required travel facts are absent from the supported schema or reference catalog; feasibility is unknown.",
                )
            )

    assert len(scenarios) == 72
    assert len({item["id"] for item in scenarios}) == len(scenarios)
    split_counts = {split: sum(item["split"] == split for item in scenarios) for split in SPLITS}
    assert split_counts == {"development": 24, "validation": 24, "held_out_test": 24}
    payload = {
        "dataset_version": "planning-research-v1",
        "license": "Project-authored synthetic tasks; place coordinates carry Wikidata CC0 provenance; all route, schedule, stay, and price observations are simulated.",
        "methodology": {
            "scenario_count": 72,
            "splits": split_counts,
            "split_policy": "Fixed disjoint task IDs; no scenario is shared across development, validation, or held-out test.",
            "ground_truth": "Authored from explicit request/constraint contradictions, required-data gaps, and user-approved environment changes. Feasibility labels describe the modeled simulated environment, not real travel.",
            "original_dataset": "nz-reference-v1 remains unchanged and is evaluated separately.",
            "live_model_use": "NONE",
        },
        "scenarios": scenarios,
    }
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    with DATASET_PATH.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(serialized)
    data_sha256 = hashlib.sha256(DATASET_PATH.read_bytes()).hexdigest()
    print(
        json.dumps(
            {
                "path": str(DATASET_PATH),
                "scenario_count": len(scenarios),
                "split_counts": split_counts,
                "sha256": data_sha256,
            },
            ensure_ascii=False,
        )
    )
    return payload


if __name__ == "__main__":
    generate_dataset()
