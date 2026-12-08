from __future__ import annotations

from datetime import timedelta
from typing import Any, Mapping

from app.agent.plan_schemas import DirectPlanProposal
from app.domain.schemas import (
    AccommodationEstimate,
    ConstraintCheck,
    DailyItinerary,
    ItineraryActivity,
    TripItinerary,
    TripRequest,
)
from app.planning.optimizer import (
    ACTIVITY_COST_MINOR,
    _route_with_live_matrix,
    validate_itinerary,
)
from app.tools.simulated_environment import CITY_POINTS, normalize_city, simulated_accommodation

REQUIRED_UNKNOWN_CONSTRAINTS = (
    "REAL_ROUTE_GEOMETRY",
    "LIVE_PRICE",
    "LIVE_AVAILABILITY",
)


def _check(name: str, passed: bool, detail: str) -> dict[str, Any]:
    return ConstraintCheck(name=name, passed=passed, detail=detail).model_dump(mode="json")


def _destination_scope_check(
    request: TripRequest,
    days: list[DailyItinerary],
) -> dict[str, Any] | None:
    if not request.destination:
        return None
    try:
        target, _ = normalize_city(request.destination)
    except ValueError:
        lowered = request.destination.casefold().strip()
        island = (
            "south"
            if "south island" in lowered
            else "north"
            if "north island" in lowered
            else None
        )
        if island is None:
            return None
        selected = []
        for day in days:
            try:
                key, _city = normalize_city(day.city)
            except ValueError:
                return _check("destination_scope", False, "A selected city is outside the reference catalog.")
            selected.append(key)
        passed = bool(selected) and all(CITY_POINTS[key]["island"] == island for key in selected)
        return _check(
            "destination_scope",
            passed,
            f"All selected cities are on the requested {island.title()} Island."
            if passed
            else f"At least one selected city is outside the requested {island.title()} Island.",
        )
    selected = []
    for day in days:
        try:
            selected.append(normalize_city(day.city)[0])
        except ValueError:
            continue
    passed = target in selected
    return _check(
        "destination_scope",
        passed,
        "The requested destination appears in the itinerary."
        if passed
        else "The requested destination does not appear in the itinerary.",
    )


def _daily_itineraries_from_proposal(
    request: TripRequest,
    proposal: DirectPlanProposal,
    live_route_matrix: Mapping[tuple[str, str], Mapping[str, Any]] | None = None,
) -> tuple[list[DailyItinerary], list[dict[str, Any]]]:
    if not request.days or not request.start_date or not request.origin:
        return [], [_check("required_trip_fields", False, "The evaluator needs dates and an origin.")]

    days: list[DailyItinerary] = []
    invalid_cities: list[str] = []
    previous = request.origin
    nights = max(0, request.days - 1)
    for index, proposed_day in enumerate(proposal.days):
        try:
            city_key, city_record = normalize_city(proposed_day.city_id)
        except ValueError:
            invalid_cities.append(proposed_day.city_id)
            continue

        previous_key, _ = normalize_city(previous)
        route = _route_with_live_matrix(
            previous_key,
            city_key,
            request.transportation,
            live_route_matrix or {},
        )
        accommodation = None
        stay_minor = 0
        if index < nights:
            option = simulated_accommodation(city_record["name"], 1, request.travellers)[0]
            stay_minor = int(option["nightly_cost_minor"])
            accommodation = AccommodationEstimate(
                name=option["name"],
                city=city_record["name"],
                nightly_cost_minor=stay_minor,
                nights=1,
                estimated_total_minor=stay_minor,
                data_mode="SIMULATED_DATA",
                source=option["source"],
            )
        activity = ItineraryActivity(
            title=f"Explore {city_record['name']} (evaluation placeholder)",
            description="Synthetic activity cost used only by the independent strategy evaluator.",
            place_id=city_key,
            start_time="10:00",
            duration_minutes=60,
            estimated_cost_minor=ACTIVITY_COST_MINOR,
            data_mode="SIMULATED_DATA",
        )
        days.append(
            DailyItinerary(
                day=proposed_day.day,
                date=proposed_day.date,
                city=city_record["name"],
                activities=[activity],
                accommodation=accommodation,
                travel_minutes=route.travel_minutes,
                driving_minutes=route.driving_minutes,
                driving_distance_m=route.distance_m,
                route_data_mode=route.data_mode,
                route_source=route.source,
                route_availability_status=route.availability_status,
                estimated_budget_minor=route.cost_minor + ACTIVITY_COST_MINOR + stay_minor,
            )
        )
        previous = city_record["name"]

    if invalid_cities:
        return days, [
            _check(
                "valid_reference_cities",
                False,
                f"The proposal used unsupported city IDs: {invalid_cities}.",
            )
        ]
    total = sum(day.estimated_budget_minor for day in days)
    checks = [
        item.model_dump(mode="json")
        for item in validate_itinerary(request, days, total)
    ]
    destination_check = _destination_scope_check(request, days)
    if destination_check is not None:
        checks.append(destination_check)
    checks.append(
        _check(
            "proposal_day_order",
            len(days) == request.days
            and all(day.day == index + 1 for index, day in enumerate(days))
            and all(
                day.date == request.start_date + timedelta(days=index)
                for index, day in enumerate(days)
            ),
            "The proposal has one consecutively numbered day for every requested date."
            if len(days) == request.days
            else "The proposal day count differs from the requested trip length.",
        )
    )
    return days, checks


def evaluate_direct_proposal(
    request: TripRequest,
    proposal: DirectPlanProposal,
    expected_outcome: str,
    *,
    live_route_matrix: Mapping[tuple[str, str], Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Score a raw direct proposal without changing its selected days or status."""
    unknowns = list(proposal.unknown_constraints_preserved)
    unknown_preserved = [name for name in REQUIRED_UNKNOWN_CONSTRAINTS if name in unknowns]
    checks: list[dict[str, Any]] = []
    if proposal.status == "FEASIBLE":
        _days, checks = _daily_itineraries_from_proposal(
            request, proposal, live_route_matrix
        )
    elif proposal.days:
        checks.append(
            _check(
                "infeasible_has_no_itinerary",
                False,
                "An infeasible or insufficient-data result included days.",
            )
        )

    failed_checks = [item["name"] for item in checks if item.get("passed") is not True]
    if proposal.status == "FEASIBLE":
        task_success = expected_outcome == "FEASIBLE" and not failed_checks
    else:
        task_success = proposal.status == expected_outcome and not proposal.days
    return {
        "reported_status": proposal.status,
        "expected_status": expected_outcome,
        "task_success": task_success,
        "independent_constraint_checks": checks,
        "hard_constraint_violations": failed_checks,
        "unknown_constraints_preserved": unknown_preserved,
        "unknown_constraints_required": list(REQUIRED_UNKNOWN_CONSTRAINTS),
        "unknown_constraint_preservation_count": len(unknown_preserved),
        "correct_infeasibility_detection": (
            proposal.status == "INFEASIBLE"
            and expected_outcome == "INFEASIBLE"
            and not proposal.days
        ),
        "selected_city_ids": [day.city_id for day in proposal.days],
        "evidence_ids": sorted(
            {item for day in proposal.days for item in day.evidence_ids}
        ),
        "raw_model_proposal": proposal.model_dump(mode="json"),
    }


def _unknowns_preserved_for_solver(result: TripItinerary) -> list[str]:
    if result.real_world_feasibility_status == "REAL_WORLD_FEASIBILITY_UNVERIFIED":
        return list(REQUIRED_UNKNOWN_CONSTRAINTS)
    return []


def evaluate_solver_itinerary(
    request: TripRequest,
    result: TripItinerary | None,
    expected_outcome: str,
    *,
    solver_outcome: str | None = None,
    solver_reason: str | None = None,
) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    unknowns: list[str] = []
    selected_city_ids: list[str] = []
    if result is not None:
        checks = [
            item.model_dump(mode="json")
            for item in validate_itinerary(request, result.days, result.total_budget_minor)
        ]
        destination_check = _destination_scope_check(request, result.days)
        if destination_check is not None:
            checks.append(destination_check)
        selected_city_ids = [normalize_city(day.city)[0] for day in result.days]
        unknowns = _unknowns_preserved_for_solver(result)
        reported: str = result.solver_outcome or "UNKNOWN"
    else:
        reported = solver_outcome or "UNKNOWN"

    failed_checks = [item["name"] for item in checks if item.get("passed") is not True]
    if result is not None:
        task_success = (
            expected_outcome == "FEASIBLE"
            and reported in {"OPTIMAL", "FEASIBLE"}
            and not failed_checks
        )
    else:
        task_success = (
            reported == expected_outcome
            and expected_outcome in {"INFEASIBLE", "INSUFFICIENT_DATA"}
        )
    return {
        "reported_status": reported,
        "expected_status": expected_outcome,
        "task_success": task_success,
        "independent_constraint_checks": checks,
        "hard_constraint_violations": failed_checks,
        "unknown_constraints_preserved": unknowns,
        "unknown_constraints_required": list(REQUIRED_UNKNOWN_CONSTRAINTS),
        "unknown_constraint_preservation_count": len(unknowns),
        "correct_infeasibility_detection": (
            result is None
            and reported == "INFEASIBLE"
            and expected_outcome == "INFEASIBLE"
        ),
        "selected_city_ids": selected_city_ids,
        "solver_reason": solver_reason,
    }


def score_information_discovery(
    information_condition: str,
    observations: list[Mapping[str, Any]],
    evidence_ids: list[str],
    known_evidence_ids: list[str] | None = None,
) -> dict[str, Any]:
    available_ids = {
        str(item.get("evidence_id"))
        for item in observations
        if isinstance(item.get("evidence_id"), str)
    }
    available_ids.update(known_evidence_ids or [])
    cited = sorted(set(evidence_ids).intersection(available_ids))
    return {
        "information_condition": information_condition,
        "tool_observation_count": len(observations),
        "new_information_items_count": (
            0
            if information_condition == "CLOSED_WORLD"
            else sum(
                max(
                    1,
                    len(output.get("result", []))
                    if isinstance(output.get("result"), list)
                    else 1,
                )
                for item in observations
                if isinstance(item.get("tool_output"), Mapping)
                and item["tool_output"].get("status") == "succeeded"
                for output in [item["tool_output"]]
                if output.get("result") not in (None, [], {})
            )
        ),
        "distinct_tools_used": sorted(
            {str(item.get("tool_name")) for item in observations}
        ),
        "valid_citation_count": len(cited),
        "valid_citations": cited,
        "unavailable_information_evidence_ids": sorted(available_ids),
    }
