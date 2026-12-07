from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from app.domain.schemas import (
    ConstraintAssessment,
    ConstraintCheck,
    DailyItinerary,
    ModelFeasibilityStatus,
    RealWorldFeasibilityStatus,
    SolverOutcome,
    SolverStatus,
    TripRequest,
)

_TRANSPORT_TERMS = r"(?:transport(?:ation)?|transit|bus|train|ferry|flight|service(?:s)?)"
_AVAILABILITY_TERMS = r"(?:available|availability|operate|operating|operates|run|runs|running|schedule|schedules|timetable|timetables|confirmed|confirm|disruption|cancelled|cancellation)"
_TRANSPORT_AVAILABILITY_PATTERN = re.compile(
    rf"\b{_TRANSPORT_TERMS}\b.{{0,120}}\b{_AVAILABILITY_TERMS}\b"
    rf"|\b{_AVAILABILITY_TERMS}\b.{{0,120}}\b{_TRANSPORT_TERMS}\b",
    re.IGNORECASE,
)


def transport_availability_requested(request: TripRequest) -> bool:
    """Return whether the request needs date-specific transport evidence."""
    if request.transportation in {"public_transit", "flight", "mixed"}:
        return True
    request_text = f"{request.goal}\n{request.additional_requirements}"
    return bool(_TRANSPORT_AVAILABILITY_PATTERN.search(request_text))


def derive_feasibility_statuses(
    solver_outcome: str | None,
    checks: Sequence[ConstraintCheck | Mapping[str, Any]],
    assessments: Sequence[ConstraintAssessment | Mapping[str, Any]],
) -> tuple[SolverStatus, ModelFeasibilityStatus, RealWorldFeasibilityStatus]:
    """Report solver search, independent model validation, and real-world evidence separately."""
    outcome: SolverOutcome
    if solver_outcome == "OPTIMAL":
        outcome = "OPTIMAL"
    elif solver_outcome == "FEASIBLE":
        outcome = "FEASIBLE"
    elif solver_outcome == "INFEASIBLE":
        outcome = "INFEASIBLE"
    elif solver_outcome == "TIMEOUT":
        outcome = "TIMEOUT"
    elif solver_outcome == "INSUFFICIENT_DATA":
        outcome = "INSUFFICIENT_DATA"
    else:
        outcome = "UNKNOWN"
    solver_status: SolverStatus
    if outcome == "OPTIMAL":
        solver_status = "SOLVER_OPTIMAL"
    elif outcome == "FEASIBLE":
        solver_status = "SOLVER_FEASIBLE"
    else:
        solver_status = outcome

    def field(value: Any, name: str) -> Any:
        return value.get(name) if isinstance(value, Mapping) else getattr(value, name, None)

    failed_checks = any(field(check, "passed") is not True for check in checks)
    has_unknown_evidence = any(field(item, "status") == "UNVERIFIED" for item in assessments)

    if outcome == "INSUFFICIENT_DATA":
        model_status: ModelFeasibilityStatus = "INSUFFICIENT_DATA"
        real_world_status: RealWorldFeasibilityStatus = "INSUFFICIENT_DATA"
    elif outcome == "INFEASIBLE" or failed_checks or any(
        field(item, "status") == "VIOLATED" and field(item, "hard") is not False
        for item in assessments
    ):
        model_status = "MODEL_INFEASIBLE"
        real_world_status = "NOT_ASSESSED"
    elif outcome in {"OPTIMAL", "FEASIBLE"}:
        model_status = "MODEL_FEASIBLE"
        real_world_status = (
            "REAL_WORLD_FEASIBILITY_UNVERIFIED"
            if has_unknown_evidence
            else "REAL_WORLD_FEASIBILITY_VERIFIED"
        )
    else:
        model_status = "NOT_EVALUATED"
        real_world_status = "NOT_ASSESSED"
    return solver_status, model_status, real_world_status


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
    request_text = f"{request.goal}\n{requirements}"
    lowered = request_text.casefold()

    route_availability_statuses = {day.route_availability_status for day in days}
    transport_availability_required = transport_availability_requested(request)
    if not transport_availability_required:
        transport_assessment_status: Literal["SATISFIED", "VIOLATED", "UNVERIFIED", "NOT_APPLICABLE"] = "NOT_APPLICABLE"
        transport_detail = "No timetable-based transport availability check was requested."
    elif "UNAVAILABLE" in route_availability_statuses:
        transport_assessment_status = "VIOLATED"
        transport_detail = "At least one selected route candidate is explicitly marked unavailable."
    else:
        transport_assessment_status = "UNVERIFIED"
        transport_detail = (
            "The request requires date-specific transport availability, but route-network data do not confirm schedules, closures, or service operation."
        )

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
                status=transport_assessment_status,
                hard=True,
                detail=transport_detail,
                evidence=(
                    [f"route_candidate_availability:{status.casefold()}" for status in sorted(route_availability_statuses)]
                    or ["no_route_candidate"]
                    if transport_availability_required
                    else []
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
                status=(
                    "NOT_APPLICABLE"
                    if not days or not any(day.driving_distance_m > 0 for day in days)
                    else "SATISFIED"
                    if all(
                        day.route_data_mode == "LIVE_READ_ONLY_DATA"
                        for day in days
                        if day.driving_distance_m > 0
                    )
                    else "UNVERIFIED"
                ),
                hard=False,
                detail=(
                    "Selected road segments use provider-routed distance and duration; the result does not include live traffic, closures, or a detailed road polyline."
                    if days and all(
                        day.route_data_mode == "LIVE_READ_ONLY_DATA"
                        for day in days
                        if day.driving_distance_m > 0
                    ) and any(day.driving_distance_m > 0 for day in days)
                    else "Route feasibility uses deterministic simulated estimates because fresh route-matrix cells were not available for every selected segment."
                    if days and any(day.driving_distance_m > 0 for day in days)
                    else f"No candidate route is available to assess ({solver_outcome})."
                ),
                evidence=[
                    f"route_data_mode:{day.route_data_mode.casefold()}"
                    for day in days
                    if day.driving_distance_m > 0
                ],
            ),
            ConstraintAssessment(
                name="route_operational_conditions",
                status=(
                    "UNVERIFIED"
                    if any(day.route_data_mode == "LIVE_READ_ONLY_DATA" for day in days)
                    else "NOT_APPLICABLE"
                ),
                hard=False,
                detail=(
                    "Live route-network distances and durations do not provide traffic, road-closure, or access-condition confirmation."
                    if any(day.route_data_mode == "LIVE_READ_ONLY_DATA" for day in days)
                    else "No live road-route matrix was used."
                ),
                evidence=["live_route_matrix_excludes_conditions"]
                if any(day.route_data_mode == "LIVE_READ_ONLY_DATA" for day in days)
                else [],
            ),
        ]
    )
    return result
