from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal, Mapping

from ortools.sat.python import cp_model

from app.domain.schemas import (
    AccommodationEstimate,
    ConstraintAssessment,
    ConstraintCheck,
    DailyItinerary,
    DataMode,
    ItineraryActivity,
    SolverOutcome,
    SourceReference,
    TripItinerary,
    TripRequest,
)
from app.planning.assessment import assess_request_constraints, derive_feasibility_statuses
from app.tools.simulated_environment import (
    CITY_POINTS,
    normalize_city,
    route_options,
    simulated_accommodation,
)

ACTIVITY_COST_MINOR = 2_500
LIVE_DRIVING_TIME_OBJECTIVE_WEIGHT = 100
HIGH_PRECIPITATION_RISK_THRESHOLD = 60
HIGH_WEATHER_RISK_OBJECTIVE_PENALTY = 50_000


@dataclass(frozen=True)
class SolverConfiguration:
    time_limit_seconds: float = 2.0
    workers: int = 1
    random_seed: int = 0

    def __post_init__(self) -> None:
        if not 0 < self.time_limit_seconds <= 10:
            raise ValueError("Solver time limit must be greater than zero and at most 10 seconds")
        if not 1 <= self.workers <= 4:
            raise ValueError("Solver worker count must be between 1 and 4")
        if not 0 <= self.random_seed <= 2_147_483_647:
            raise ValueError("Solver random seed must be a non-negative 32-bit integer")


class NoFeasiblePlan(ValueError):
    def __init__(
        self,
        reason: str,
        checks: list[ConstraintCheck] | None = None,
        outcome: SolverOutcome = "UNKNOWN",
    ):
        super().__init__(reason)
        self.checks = checks or []
        self.outcome = outcome


@dataclass(frozen=True)
class Route:
    origin: str
    destination: str
    distance_m: int
    travel_minutes: int
    driving_minutes: int
    cost_minor: int
    geometry: dict
    availability_status: Literal["CONFIRMED", "UNVERIFIED", "UNAVAILABLE", "NOT_APPLICABLE"]
    data_mode: DataMode = "SIMULATED_DATA"
    source: SourceReference | None = None


def _route(origin: str, destination: str, transportation: str) -> Route:
    if origin.casefold() == destination.casefold():
        return Route(
            origin,
            destination,
            0,
            0,
            0,
            0,
            {"type": "FeatureCollection", "features": []},
            "NOT_APPLICABLE",
        )
    raw = route_options(origin, destination, transportation)
    return Route(
        origin=raw["origin"],
        destination=raw["destination"],
        distance_m=raw["distance_m"],
        travel_minutes=raw["duration_minutes"],
        driving_minutes=(
            raw["duration_minutes"]
            if transportation == "driving"
            else int(raw["duration_minutes"] * 0.6)
            if transportation == "mixed"
            else 0
        ),
        cost_minor=raw["estimated_cost_minor"],
        geometry=raw["geometry"],
        availability_status=raw["availability_status"],
    )


def _route_with_live_matrix(
    origin: str,
    destination: str,
    transportation: str,
    live_route_matrix: Mapping[tuple[str, str], Mapping[str, Any]],
) -> Route:
    simulated = _route(origin, destination, transportation)
    evidence = live_route_matrix.get((origin, destination))
    if not evidence:
        return simulated
    status = evidence.get("availability_status")
    if status == "UNAVAILABLE":
        return Route(
            origin=simulated.origin,
            destination=simulated.destination,
            distance_m=simulated.distance_m,
            travel_minutes=simulated.travel_minutes,
            driving_minutes=simulated.driving_minutes,
            cost_minor=simulated.cost_minor,
            geometry=simulated.geometry,
            availability_status="UNAVAILABLE",
            data_mode="LIVE_READ_ONLY_DATA",
            source=SourceReference.model_validate(evidence["source"]) if evidence.get("source") else None,
        )
    seconds = evidence.get("duration_seconds")
    distance_m = evidence.get("distance_m")
    if (
        status != "CONFIRMED"
        or not isinstance(seconds, int)
        or seconds < 0
        or not isinstance(distance_m, int)
        or distance_m < 0
    ):
        return simulated
    travel_minutes = (seconds + 59) // 60
    return Route(
        origin=simulated.origin,
        destination=simulated.destination,
        distance_m=distance_m,
        travel_minutes=travel_minutes,
        driving_minutes=(
            travel_minutes
            if transportation == "driving"
            else int(travel_minutes * 0.6)
            if transportation == "mixed"
            else 0
        ),
        cost_minor=simulated.cost_minor,
        geometry=simulated.geometry,
        availability_status="CONFIRMED",
        data_mode="LIVE_READ_ONLY_DATA",
        source=SourceReference.model_validate(evidence["source"]) if evidence.get("source") else None,
    )


def _canonical_city(value: str) -> str:
    return normalize_city(value)[0]


def _confirmed_preferred_cities(request: TripRequest) -> set[str]:
    values: list[str] = []
    for preference in request.confirmed_preferences:
        if preference.startswith("preferred_destinations="):
            raw = preference.split("=", maxsplit=1)[1]
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = raw
            if isinstance(parsed, str):
                values.append(parsed)
            elif isinstance(parsed, list):
                values.extend(item for item in parsed if isinstance(item, str))
        elif "=" not in preference:
            values.append(preference)
    result: set[str] = set()
    for value in values:
        try:
            result.add(_canonical_city(value))
        except ValueError:
            continue
    return result


def optimize_itinerary(
    request: TripRequest,
    candidate_cities: list[str] | None = None,
    accommodation_nightly_minor: int | None = None,
    *,
    solver_configuration: SolverConfiguration | None = None,
    live_route_matrix: Mapping[tuple[str, str], Mapping[str, Any]] | None = None,
    weather_forecasts: Mapping[tuple[str, str], Mapping[str, Any]] | None = None,
) -> TripItinerary:
    """Choose a deterministic day-by-day route using OR-Tools CP-SAT."""
    days = request.days
    if not days:
        raise NoFeasiblePlan(
            "Start and end dates are required before planning can continue.",
            outcome="INSUFFICIENT_DATA",
        )
    if not request.destination:
        raise NoFeasiblePlan(
            "A destination is required before planning can continue.",
            outcome="INSUFFICIENT_DATA",
        )

    destination_query = request.destination
    try:
        target_city = _canonical_city(destination_query)
    except ValueError:
        target_city = None

    if target_city and any(
        excluded.casefold() in CITY_POINTS[target_city]["name"].casefold()
        or CITY_POINTS[target_city]["name"].casefold() in excluded.casefold()
        for excluded in request.excluded_places
    ):
        raise NoFeasiblePlan(
            f"Required destination {CITY_POINTS[target_city]['name']} is excluded by the request.",
            [ConstraintCheck(name="excluded_places", passed=False, detail="The requested destination is also excluded.")],
            outcome="INFEASIBLE",
        )

    candidates = candidate_cities or list(CITY_POINTS)
    keys = []
    for city in candidates:
        try:
            key = _canonical_city(city)
        except ValueError:
            continue
        if key not in keys and not any(
            excluded.casefold() in CITY_POINTS[key]["name"].casefold()
            for excluded in request.excluded_places
        ):
            keys.append(key)
    if target_city and target_city not in keys:
        keys.insert(0, target_city)
    if not keys:
        raise NoFeasiblePlan(
            "No destination in the reference catalog satisfies the request.",
            outcome="INSUFFICIENT_DATA",
        )

    origin_key = None
    if request.origin:
        try:
            origin_key = _canonical_city(request.origin)
        except ValueError:
            raise NoFeasiblePlan(
                f"Origin {request.origin!r} is not in the reference catalog.",
                outcome="INSUFFICIENT_DATA",
            )

    # A region (e.g. South Island) keeps the tool's returned candidate set. A named
    # city is a hard destination, while later days may visit nearby catalog cities.
    if target_city:
        keys = [target_city, *[key for key in keys if key != target_city]]
    if len(keys) > 11:
        keys = keys[:11]
    preferred_cities = _confirmed_preferred_cities(request).intersection(keys)
    nightly_stay_costs = {
        city: (
            accommodation_nightly_minor
            if accommodation_nightly_minor is not None
            else int(simulated_accommodation(CITY_POINTS[city]["name"], 1, request.travellers)[0]["nightly_cost_minor"])
        )
        for city in keys
    }

    model = cp_model.CpModel()
    visit = {
        (day, city): model.new_bool_var(f"visit_{day}_{city}")
        for day in range(days)
        for city in keys
    }
    for day in range(days):
        model.add_exactly_one(visit[(day, city)] for city in keys)

    transitions: dict[tuple[int, str, str], cp_model.IntVar] = {}
    route_cache: dict[tuple[str, str], Route] = {}
    live_routes = live_route_matrix or {}
    forecasts = weather_forecasts or {}

    def get_route(origin: str, destination: str) -> Route:
        key = (origin, destination)
        if key not in route_cache:
            route_cache[key] = _route_with_live_matrix(
                origin, destination, request.transportation, live_routes
            )
        return route_cache[key]

    if origin_key:
        if target_city:
            direct_route = get_route(origin_key, target_city)
            if direct_route.availability_status == "UNAVAILABLE":
                raise NoFeasiblePlan(
                    "The live route matrix reports no driving route for the required first transfer.",
                    [ConstraintCheck(name="route_feasibility", passed=False, detail="The selected provider route matrix has no path for the required first transfer.")],
                    outcome="INFEASIBLE",
                )
            if (
                request.transportation in {"driving", "mixed"}
                and request.max_daily_driving_minutes is not None
                and direct_route.driving_minutes > request.max_daily_driving_minutes
            ):
                route_measurement = (
                    "live road-network"
                    if direct_route.data_mode == "LIVE_READ_ONLY_DATA"
                    else "simulated"
                )
                raise NoFeasiblePlan(
                    "The first transfer exceeds the requested daily driving limit.",
                    [ConstraintCheck(name="route_feasibility", passed=False, detail=f"First transfer requires {direct_route.driving_minutes} {route_measurement} driving minutes; limit is {request.max_daily_driving_minutes}.")],
                    outcome="INFEASIBLE",
                )
            minimum_nightly = min(nightly_stay_costs.values()) if nightly_stay_costs else 0
            minimum_required = direct_route.cost_minor + minimum_nightly * max(0, days - 1) + ACTIVITY_COST_MINOR * days
            if request.budget_total_minor is not None and minimum_required > request.budget_total_minor:
                raise NoFeasiblePlan(
                    "The minimum simulated transfer, stay, and activity estimate exceeds the requested budget.",
                    [ConstraintCheck(name="budget_compliance", passed=False, detail=f"Minimum modeled estimate is {minimum_required} minor units; budget is {request.budget_total_minor}.")],
                    outcome="INFEASIBLE",
                )
        for city in keys:
            route = get_route(origin_key, city)
            if route.availability_status == "UNAVAILABLE":
                model.add(visit[(0, city)] == 0)
            if request.transportation in {"driving", "mixed"} and request.max_daily_driving_minutes is not None:
                if route.driving_minutes > request.max_daily_driving_minutes:
                    model.add(visit[(0, city)] == 0)
    for day in range(1, days):
        arcs = []
        for previous in keys:
            for current in keys:
                arc = model.new_bool_var(f"move_{day}_{previous}_{current}")
                transitions[(day, previous, current)] = arc
                arcs.append(arc)
                model.add(arc <= visit[(day - 1, previous)])
                model.add(arc <= visit[(day, current)])
                route = get_route(previous, current)
                if (
                    route.availability_status == "UNAVAILABLE"
                    or
                    request.transportation in {"driving", "mixed"}
                    and request.max_daily_driving_minutes is not None
                    and route.driving_minutes > request.max_daily_driving_minutes
                ):
                    model.add(arc == 0)
        model.add_exactly_one(arcs)
        for previous in keys:
            model.add(
                sum(transitions[(day, previous, current)] for current in keys)
                == visit[(day - 1, previous)]
            )
        for current in keys:
            model.add(
                sum(transitions[(day, previous, current)] for previous in keys)
                == visit[(day, current)]
            )

    if target_city:
        model.add(visit[(0, target_city)] == 1)

    for required in request.must_visit:
        try:
            required_key = _canonical_city(required)
        except ValueError:
            raise NoFeasiblePlan(
                f"Required place {required!r} is not in the reference catalog.",
                outcome="INSUFFICIENT_DATA",
            )
        if required_key not in keys:
            raise NoFeasiblePlan(
                f"Required place {required!r} was excluded or unavailable.",
                outcome="INFEASIBLE",
            )
        model.add(sum(visit[(day, required_key)] for day in range(days)) >= 1)

    route_cost_terms = []
    if origin_key:
        for city in keys:
            route = get_route(origin_key, city)
            route_cost_terms.append(route.cost_minor * visit[(0, city)])
    for (day, previous, current), arc in transitions.items():
        route_cost_terms.append(get_route(previous, current).cost_minor * arc)
    nights = max(0, days - 1)
    lodging_cost_terms = [
        nightly_stay_costs[city] * visit[(day, city)]
        for day in range(nights)
        for city in keys
    ]
    activity_cost = ACTIVITY_COST_MINOR * days
    total_budget = (
        sum(route_cost_terms) + sum(lodging_cost_terms) + activity_cost
    )
    if request.budget_total_minor is not None:
        model.add(total_budget <= request.budget_total_minor)

    unique_city = {city: model.new_bool_var(f"unique_{city}") for city in keys}
    for city in keys:
        for day in range(days):
            model.add(visit[(day, city)] <= unique_city[city])
        model.add(unique_city[city] <= sum(visit[(day, city)] for day in range(days)))
    variety_reward = sum(
        30_000 * unique_city[city]
        for city in keys
        if city != target_city
    )
    preference_reward = sum(80_000 * unique_city[city] for city in preferred_cities)
    weather_penalty_terms = []
    live_time_terms = []
    if forecasts:
        for day in range(days):
            trip_date = (
                (request.start_date + timedelta(days=day)).isoformat()
                if request.start_date
                else None
            )
            for city in keys:
                forecast = forecasts.get((city, trip_date)) if trip_date else None
                precipitation = (
                    forecast.get("precipitation_probability_percent")
                    if isinstance(forecast, Mapping)
                    else None
                )
                if not isinstance(precipitation, int) or precipitation >= HIGH_PRECIPITATION_RISK_THRESHOLD:
                    # In partial forecasts, UNKNOWN is not scored as safer than HIGH risk.
                    weather_penalty_terms.append(
                        HIGH_WEATHER_RISK_OBJECTIVE_PENALTY * visit[(day, city)]
                    )
    if live_routes:
        if origin_key:
            for city in keys:
                route = get_route(origin_key, city)
                if route.data_mode == "LIVE_READ_ONLY_DATA":
                    live_time_terms.append(
                        LIVE_DRIVING_TIME_OBJECTIVE_WEIGHT
                        * route.driving_minutes
                        * visit[(0, city)]
                    )
        for (day, previous, current), arc in transitions.items():
            route = get_route(previous, current)
            if route.data_mode == "LIVE_READ_ONLY_DATA":
                live_time_terms.append(
                    LIVE_DRIVING_TIME_OBJECTIVE_WEIGHT * route.driving_minutes * arc
                )
    model.minimize(
        sum(route_cost_terms)
        + sum(live_time_terms)
        + sum(weather_penalty_terms)
        - variety_reward
        - preference_reward
    )

    config = solver_configuration or SolverConfiguration()
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = config.time_limit_seconds
    solver.parameters.num_search_workers = config.workers
    solver.parameters.random_seed = config.random_seed
    status = solver.solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        outcome: SolverOutcome = (
            "INFEASIBLE"
            if status == cp_model.INFEASIBLE
            else "TIMEOUT"
            if status == cp_model.UNKNOWN and solver.wall_time >= 1.9
            else "UNKNOWN"
        )
        checks = [
            ConstraintCheck(name="route_feasibility", passed=False, detail="No route sequence fits the daily travel limit."),
            ConstraintCheck(name="budget_compliance", passed=False, detail="No route sequence fits within the requested budget."),
        ]
        raise NoFeasiblePlan(
            "The solver did not produce a feasible route under the hard constraints.",
            checks,
            outcome=outcome,
        )
    solver_outcome: SolverOutcome = "OPTIMAL" if status == cp_model.OPTIMAL else "FEASIBLE"

    selected = [next(city for city in keys if solver.value(visit[(day, city)])) for day in range(days)]
    routes: list[Route] = []
    route_origin = origin_key
    for city in selected:
        if route_origin:
            routes.append(get_route(route_origin, city))
        else:
            routes.append(_route(city, city, "driving"))
        route_origin = city

    daily: list[DailyItinerary] = []
    features = []
    coordinates = []
    if origin_key:
        origin_city = CITY_POINTS[origin_key]
        coordinates.append([origin_city["lon"], origin_city["lat"]])
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "city": origin_city["name"],
                    "role": "origin",
                    "data_mode": "STATIC_REFERENCE_DATA",
                    "source_entity": origin_city["qid"],
                },
                "geometry": {"type": "Point", "coordinates": coordinates[-1]},
            }
        )
    for index, (city_key, route) in enumerate(zip(selected, routes, strict=True)):
        city_record = CITY_POINTS[city_key]
        date_value = request.start_date + timedelta(days=index) if request.start_date else None
        activity = ItineraryActivity(
            title=f"Explore {city_record['name']} at your own pace",
            description=(
                "Generic planning placeholder based on a city reference point; "
                "verify specific venues and opening hours before travel."
            ),
            place_id=city_key,
            start_time="10:00",
            duration_minutes=180,
            estimated_cost_minor=ACTIVITY_COST_MINOR,
            data_mode="SIMULATED_DATA",
        )
        accommodation = None
        nightly_cost = 0
        if index < nights:
            option = simulated_accommodation(city_record["name"], 1, request.travellers)[0]
            nightly_cost = nightly_stay_costs[city_key]
            accommodation = AccommodationEstimate(
                name=option["name"],
                city=city_record["name"],
                nightly_cost_minor=nightly_cost,
                nights=1,
                estimated_total_minor=nightly_cost,
                data_mode="SIMULATED_DATA",
                source=SourceReference.model_validate(option["source"]),
            )
        daily.append(
            DailyItinerary(
                day=index + 1,
                date=date_value,
                city=city_record["name"],
                activities=[activity],
                accommodation=accommodation,
                travel_minutes=route.travel_minutes,
                driving_minutes=route.driving_minutes,
                driving_distance_m=route.distance_m,
                route_availability_status=route.availability_status,
                route_data_mode=route.data_mode,
                route_source=route.source,
                weather_risk_status=(
                    "UNKNOWN"
                    if not isinstance(forecasts.get((city_key, date_value.isoformat() if date_value else "")), Mapping)
                    else "HIGH"
                    if int(forecasts[(city_key, date_value.isoformat())]["precipitation_probability_percent"])
                    >= HIGH_PRECIPITATION_RISK_THRESHOLD
                    else "LOW"
                ),
                precipitation_probability_percent=(
                    int(forecasts[(city_key, date_value.isoformat())]["precipitation_probability_percent"])
                    if date_value
                    and isinstance(forecasts.get((city_key, date_value.isoformat())), Mapping)
                    else None
                ),
                weather_timezone=(
                    str(forecasts[(city_key, date_value.isoformat())]["timezone"])
                    if date_value
                    and isinstance(forecasts.get((city_key, date_value.isoformat())), Mapping)
                    and forecasts[(city_key, date_value.isoformat())].get("timezone")
                    else None
                ),
                estimated_budget_minor=route.cost_minor + ACTIVITY_COST_MINOR + nightly_cost,
            )
        )
        point = [city_record["lon"], city_record["lat"]]
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "city": city_record["name"],
                    "day": index + 1,
                    "data_mode": "STATIC_REFERENCE_DATA",
                    "source_entity": city_record["qid"],
                },
                "geometry": {"type": "Point", "coordinates": point},
            }
        )
        if not coordinates or coordinates[-1] != point:
            coordinates.append(point)
    if len(coordinates) > 1:
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "route_type": "STRAIGHT_LINE_ILLUSTRATION",
                    "data_mode": "SIMULATED_DATA",
                    "notice": "Illustrative line only; not a routed road geometry.",
                },
                "geometry": {"type": "LineString", "coordinates": coordinates},
            }
        )

    computed_total = sum(day.estimated_budget_minor for day in daily)
    checks = validate_itinerary(request, daily, computed_total)
    assessments = assess_request_constraints(request, daily, checks, solver_outcome)
    selected_weather = [day for day in daily if day.weather_risk_status != "UNKNOWN"]
    unknown_weather = [day for day in daily if day.weather_risk_status == "UNKNOWN"]
    assessments.append(
        ConstraintAssessment(
            name="weather_forecast_coverage",
            status="UNVERIFIED" if unknown_weather else "SATISFIED",
            hard=False,
            detail=(
                "Weather forecast is UNKNOWN for "
                + ", ".join(f"{day.city} on {day.date}" for day in unknown_weather)
                + "; missing, stale, and out-of-window data remain UNKNOWN. In a partial forecast matrix, UNKNOWN candidate dates receive the same conservative penalty as high-risk dates; without any usable forecast, no weather penalty is applied."
                if unknown_weather
                else "Each planned city-day had a fresh location-specific local-date forecast; the forecast remains an estimate, not a guarantee."
            ),
            evidence=[
                f"forecast:{day.city}:{day.date}:{day.weather_risk_status.lower()}"
                for day in selected_weather
            ]
            + [f"forecast:{day.city}:{day.date}:unknown" for day in unknown_weather],
        )
    )
    solver_status, model_feasibility_status, real_world_feasibility_status = (
        derive_feasibility_statuses(solver_outcome, checks, assessments)
    )
    return TripItinerary(
        summary=f"{days}-day plan with {len(set(selected))} reference city stop(s).",
        days=daily,
        total_budget_minor=computed_total,
        currency=request.currency,
        constraint_checks=checks,
        constraint_assessments=assessments,
        solver_outcome=solver_outcome,
        solver_status=solver_status,
        model_feasibility_status=model_feasibility_status,
        real_world_feasibility_status=real_world_feasibility_status,
        assumptions=[
            "Accommodation and activity costs are synthetic estimates, not live prices or availability.",
            "Only city reference coordinates are provided; confirm specific venues independently.",
            *(["Active confirmed destination preferences were considered as soft optimization rewards."] if preferred_cities else []),
            *(["Fresh routed driving times informed hard travel limits and a route-time tie-breaker; budget prices remain simulated."] if live_routes else []),
            *([f"Fresh local-date precipitation forecasts at or above {HIGH_PRECIPITATION_RISK_THRESHOLD}% received a non-budget planning penalty; weather is not guaranteed."] if selected_weather else []),
        ],
        limitations=[
            *(["Selected routes use provider road-network distance and duration; OSRM demo data do not include live traffic, closures, or access guarantees."] if any(day.route_data_mode == "LIVE_READ_ONLY_DATA" for day in daily) else ["Travel times use a deterministic distance multiplier and are not road-route data."]),
            "The map line is a straight-line illustration, not a routed road geometry.",
            *(["Weather is a short-lived forecast; missing, stale, and out-of-window city-days are UNKNOWN."] if selected_weather or unknown_weather else ["Weather, flight schedules, inventory, accessibility, and opening hours are not queried."]),
        ],
        sources=[
            # Each displayed city marker carries its individual entity source in GeoJSON.
            # This top-level reference identifies the data collection query.
            SourceReference(
                uri=env_query_uri(),
                title="Wikidata Query Service reference coordinates",
                license="CC0 1.0",
            )
        ],
        geojson={"type": "FeatureCollection", "features": features},
        data_mode="SIMULATED_DATA",
    )


def env_query_uri() -> str:
    return "https://query.wikidata.org/sparql"


def validate_itinerary(
    request: TripRequest,
    days: list[DailyItinerary],
    total_budget_minor: int,
) -> list[ConstraintCheck]:
    """Independent hard-constraint checks; does not trust CP-SAT's status."""
    checks: list[ConstraintCheck] = []
    expected_dates = (
        [request.start_date + timedelta(days=index) for index in range(request.days)]
        if request.start_date and request.days
        else []
    )
    date_ok = bool(
        request.start_date
        and request.end_date
        and len(days) == request.days
        and all(day.day == index + 1 and day.date == expected_dates[index] for index, day in enumerate(days))
    )
    checks.append(
        ConstraintCheck(
            name="date_feasibility",
            passed=date_ok,
            detail="One itinerary day exists for each requested date." if date_ok else "Dates are missing or day count differs.",
        )
    )
    max_drive = request.max_daily_driving_minutes
    route_ok = max_drive is None or all(day.driving_minutes <= max_drive for day in days)
    checks.append(
        ConstraintCheck(
            name="daily_driving_limit",
            passed=route_ok,
            detail=(
                f"All daily driving estimates are at most {max_drive} minutes."
                if route_ok
                else f"At least one day exceeds the {max_drive}-minute driving limit."
            ),
        )
    )
    unavailable_routes = [
        day.day for day in days if day.route_availability_status == "UNAVAILABLE"
    ]
    if unavailable_routes:
        checks.append(
            ConstraintCheck(
                name="transport_candidate_availability",
                passed=False,
                detail=f"Selected route candidates are unavailable on itinerary day(s): {unavailable_routes}.",
            )
        )
    daily_total = sum(day.estimated_budget_minor for day in days)
    accounting_ok = daily_total == total_budget_minor
    checks.append(
        ConstraintCheck(
            name="budget_accounting",
            passed=accounting_ok,
            detail="The total matches the sum of daily budget estimates." if accounting_ok else "The reported total does not match the daily estimates.",
        )
    )
    budget_ok = request.budget_total_minor is None or daily_total <= request.budget_total_minor
    checks.append(
        ConstraintCheck(
            name="budget_compliance",
            passed=budget_ok,
            detail=(
                "The simulated estimate is within the requested budget."
                if budget_ok
                else "The simulated estimate exceeds the requested budget."
            ),
        )
    )
    excluded_keys = set()
    for item in request.excluded_places:
        try:
            excluded_keys.add(_canonical_city(item))
        except ValueError:
            continue
    selected_keys = {_canonical_city(day.city) for day in days}
    exclusion_ok = not selected_keys.intersection(excluded_keys)
    checks.append(
        ConstraintCheck(
            name="excluded_places",
            passed=exclusion_ok,
            detail="No excluded city is selected." if exclusion_ok else "An excluded city appears in the itinerary.",
        )
    )
    required_keys = set()
    for item in request.must_visit:
        try:
            required_keys.add(_canonical_city(item))
        except ValueError:
            continue
    required_ok = required_keys.issubset(selected_keys)
    checks.append(
        ConstraintCheck(
            name="must_visit_places",
            passed=required_ok,
            detail="All required places appear in the itinerary." if required_ok else "At least one required place is missing.",
        )
    )
    return checks
