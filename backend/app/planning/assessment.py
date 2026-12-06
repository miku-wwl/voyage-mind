from __future__ import annotations

import re

from app.domain.schemas import (
    ConstraintAssessment,
    ConstraintCheck,
    DailyItinerary,
    SolverOutcome,
    TripRequest,
)


def assess_request_constraints(
    request: TripRequest,
    days: list[DailyItinerary],
    checks: list[ConstraintCheck],
    solver_outcome: SolverOutcome,
) -> list[ConstraintAssessment]:
    """Make verification limits explicit without treating missing data as success."""
    result = [
        ConstraintAssessment(
            name=check.name,
            status="SATISFIED" if check.passed else "VIOLATED",
            hard=True,
            detail=check.detail,
            evidence=[check.name],
        )
        for check in checks
    ]
    requirements = request.additional_requirements.strip()
    lowered = requirements.casefold()

    result.extend(
        [
            ConstraintAssessment(
                name="maximum_walking_distance",
                status="UNVERIFIED" if request.max_walking_distance_km is not None else "NOT_APPLICABLE",
                hard=True,
                detail=(
                    "A walking limit was requested, but the current environment has no pedestrian-route measurements."
                    if request.max_walking_distance_km is not None
                    else "No maximum walking distance was requested."
                ),
            ),
            ConstraintAssessment(
                name="free_text_requirements",
                status="UNVERIFIED" if requirements else "NOT_APPLICABLE",
                hard=None,
                detail=(
                    "Additional requirements need a reviewed structured interpretation before they can be verified."
                    if requirements
                    else "No additional free-text requirements were supplied."
                ),
            ),
            ConstraintAssessment(
                name="opening_hours",
                status=(
                    "UNVERIFIED"
                    if re.search(r"\b(open|opening hours|close|closed|operating hours)\b", lowered)
                    else "NOT_APPLICABLE"
                ),
                hard=True,
                detail=(
                    "Opening-hour requirements cannot be checked because venue schedules are not available."
                    if re.search(r"\b(open|opening hours|close|closed|operating hours)\b", lowered)
                    else "No opening-hours requirement was detected in the request."
                ),
            ),
            ConstraintAssessment(
                name="activity_duration",
                status=(
                    "UNVERIFIED"
                    if re.search(r"\b(activity|activities|duration|spend\s+\d+\s+(?:hours?|minutes?))\b", lowered)
                    else "NOT_APPLICABLE"
                ),
                hard=True,
                detail=(
                    "A requested activity duration needs a structured activity schedule to verify."
                    if re.search(r"\b(activity|activities|duration|spend\s+\d+\s+(?:hours?|minutes?))\b", lowered)
                    else "No activity-duration requirement was detected in the request."
                ),
            ),
            ConstraintAssessment(
                name="accommodation_continuity",
                status=(
                    "UNVERIFIED"
                    if re.search(r"same (?:accommodation|hotel|lodge|place to stay)", lowered)
                    else "NOT_APPLICABLE"
                ),
                hard=True,
                detail=(
                    "A request to stay at the same accommodation needs a verified night-by-night lodging assignment."
                    if re.search(r"same (?:accommodation|hotel|lodge|place to stay)", lowered)
                    else "No accommodation-continuity requirement was detected."
                ),
            ),
            ConstraintAssessment(
                name="transport_availability",
                status=(
                    "UNVERIFIED"
                    if request.transportation in {"public_transit", "flight", "mixed"}
                    else "NOT_APPLICABLE"
                ),
                hard=True,
                detail=(
                    "The simulated transport estimate does not verify live schedules, service availability, or disruptions."
                    if request.transportation in {"public_transit", "flight", "mixed"}
                    else "No timetable-based transport availability check was requested."
                ),
            ),
            ConstraintAssessment(
                name="estimated_price_data",
                status="UNVERIFIED" if request.budget_total_minor is not None else "NOT_APPLICABLE",
                hard=False,
                detail=(
                    "Budget compliance is checked against simulated estimates; current prices and inventory are not queried."
                    if request.budget_total_minor is not None
                    else "No total budget was supplied."
                ),
            ),
            ConstraintAssessment(
                name="route_data_quality",
                status="UNVERIFIED" if days else "NOT_APPLICABLE",
                hard=False,
                detail=(
                    "Route feasibility is checked against deterministic simulated estimates, not live routed geometry or conditions."
                    if days
                    else f"No candidate route is available to assess ({solver_outcome})."
                ),
            ),
        ]
    )
    return result
