from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from time import perf_counter
from typing import Any, Literal

from app.domain.schemas import LivePlanningObservation, TripRequest
from app.tools.providers import ProviderObservation, TravelProviderRegistry, get_travel_providers
from app.tools.simulated_environment import CITY_POINTS, normalize_city

MAX_FORECAST_DAYS = 16
HIGH_PRECIPITATION_RISK_THRESHOLD = 60


def _skipped(
    purpose: Literal["route", "weather"],
    subject: dict[str, str],
    note: str,
) -> LivePlanningObservation:
    return LivePlanningObservation(
        purpose=purpose,
        subject=subject,
        status="skipped",
        note=note,
    )


def _provider_is_fresh(observation: ProviderObservation, now: datetime) -> bool:
    if observation.availability != "AVAILABLE":
        return False
    if observation.freshness not in {"FRESH", "CACHED_FRESH"}:
        return False
    retrieved_at = observation.retrieved_at
    if retrieved_at is None:
        return False
    age = (now.astimezone(timezone.utc) - retrieved_at.astimezone(timezone.utc)).total_seconds()
    return 0 <= age <= observation.cache_ttl_seconds


def _freshness_reference_time(
    observation: ProviderObservation, started_at: datetime
) -> datetime:
    """Do not compare a just-retrieved response with the pre-request timestamp."""
    retrieved_at = observation.retrieved_at
    if retrieved_at is None:
        return started_at
    return max(started_at.astimezone(timezone.utc), retrieved_at.astimezone(timezone.utc))


def normalize_solver_observation_freshness(
    observations: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Downgrade expired evidence before it is shown as a solver input."""
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    normalized: list[dict[str, Any]] = []
    for item in observations:
        if not isinstance(item, dict):
            continue
        row = dict(item)
        provider_payload = row.get("observation")
        if row.get("solver_effect") != "SOLVER_INPUT" or not isinstance(provider_payload, dict):
            normalized.append(row)
            continue
        try:
            provider = ProviderObservation.model_validate(provider_payload)
            fresh = _provider_is_fresh(provider, current)
        except (TypeError, ValueError):
            fresh = False
        if not fresh:
            row["solver_effect"] = "ADVISORY_ONLY"
            note = str(row.get("note") or "")
            expiry_note = "Evidence expired or failed freshness validation before planning; its route/weather values were excluded and affected weather remains UNKNOWN."
            row["note"] = f"{note} {expiry_note}".strip()
        normalized.append(row)
    return normalized


def solver_inputs_from_observations(
    observations: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> tuple[dict[tuple[str, str], dict[str, Any]], dict[tuple[str, str], dict[str, Any]]]:
    """Extract only fresh, schema-valid route and local-date weather evidence."""
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    route_matrix: dict[tuple[str, str], dict[str, Any]] = {}
    weather_forecasts: dict[tuple[str, str], dict[str, Any]] = {}
    for item in observations:
        if not isinstance(item, dict) or not isinstance(item.get("observation"), dict):
            continue
        if item.get("solver_effect") != "SOLVER_INPUT":
            continue
        provider = item["observation"]
        if provider.get("availability") != "AVAILABLE":
            continue
        if provider.get("freshness") not in {"FRESH", "CACHED_FRESH"}:
            continue
        retrieved_text = provider.get("retrieved_at")
        try:
            retrieved_at = datetime.fromisoformat(str(retrieved_text).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        if retrieved_at.tzinfo is None:
            continue
        try:
            ttl = int(provider.get("cache_ttl_seconds", 0))
        except (TypeError, ValueError):
            continue
        age = (current - retrieved_at.astimezone(timezone.utc)).total_seconds()
        if ttl <= 0 or age < 0 or age > ttl:
            continue
        data = provider.get("data")
        if not isinstance(data, dict):
            continue

        if provider.get("capability") == "driving_route_matrix":
            city_ids = data.get("city_ids")
            durations = data.get("durations_seconds")
            distances = data.get("distances_m")
            if not isinstance(city_ids, list) or not isinstance(durations, list) or not isinstance(distances, list):
                continue
            count = len(city_ids)
            if not count or len(durations) != count or len(distances) != count:
                continue
            valid = True
            for i, origin in enumerate(city_ids):
                if not isinstance(origin, str) or not isinstance(durations[i], list) or not isinstance(distances[i], list):
                    valid = False
                    break
                if len(durations[i]) != count or len(distances[i]) != count:
                    valid = False
                    break
                for j, destination in enumerate(city_ids):
                    if i == j or not isinstance(destination, str):
                        continue
                    duration = durations[i][j]
                    distance = distances[i][j]
                    pair = (origin, destination)
                    if duration is None or distance is None:
                        route_matrix[pair] = {
                            "availability_status": "UNAVAILABLE",
                            "source": {
                                "uri": provider.get("source_uri", ""),
                                "title": provider.get("source_title", "OSRM driving route matrix"),
                                "license": provider.get("license", "OpenStreetMap data under ODbL; OSRM software under BSD-2-Clause"),
                                "retrieved_at": retrieved_at.isoformat(),
                            },
                        }
                    elif (
                        isinstance(duration, int)
                        and isinstance(distance, int)
                        and duration >= 0
                        and distance >= 0
                    ):
                        route_matrix[pair] = {
                            "availability_status": "CONFIRMED",
                            "duration_seconds": duration,
                            "distance_m": distance,
                            "source": {
                                "uri": provider.get("source_uri", ""),
                                "title": provider.get("source_title", "OSRM driving route matrix"),
                                "license": provider.get("license", "OpenStreetMap data under ODbL; OSRM software under BSD-2-Clause"),
                                "retrieved_at": retrieved_at.isoformat(),
                            },
                        }
                    else:
                        valid = False
                        break
                if not valid:
                    break
            if not valid:
                for pair in list(route_matrix):
                    if pair[0] in city_ids and pair[1] in city_ids:
                        route_matrix.pop(pair, None)
            continue

        if provider.get("capability") != "weather_forecast_matrix":
            continue
        city_forecasts = data.get("city_forecasts")
        if not isinstance(city_forecasts, list):
            continue
        for city_forecast in city_forecasts:
            if not isinstance(city_forecast, dict):
                continue
            city_id = city_forecast.get("city_id")
            forecast = city_forecast.get("forecast")
            if not isinstance(city_id, str) or not isinstance(forecast, dict):
                continue
            daily = forecast.get("daily")
            if not isinstance(daily, list):
                continue
            local_timezone = forecast.get("timezone")
            for row in daily:
                if not isinstance(row, dict) or not isinstance(row.get("date"), str):
                    continue
                try:
                    date.fromisoformat(row["date"])
                except ValueError:
                    continue
                precipitation = row.get("precipitation_probability_max")
                if not isinstance(precipitation, (int, float)) or not 0 <= precipitation <= 100:
                    continue
                weather_forecasts[(city_id, row["date"])] = {
                    "precipitation_probability_percent": round(precipitation),
                    "timezone": local_timezone if isinstance(local_timezone, str) else None,
                    "weather_code": row.get("weather_code"),
                    "retrieved_at": retrieved_at.isoformat(),
                }
    return route_matrix, weather_forecasts


def collect_live_planning_observations(
    request: TripRequest,
    *,
    registry: TravelProviderRegistry | None = None,
    now: datetime | None = None,
) -> list[LivePlanningObservation]:
    """Fetch at most one bounded route matrix and one multi-city forecast.

    Requests are opt-in. Coordinates come only from the fixed New Zealand city
    catalog; arbitrary addresses are never geocoded. Provider failures and
    out-of-window dates remain unknown and are not passed to the solver.
    """
    if not request.include_live_observations:
        return []

    providers = registry or get_travel_providers()
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    today = current.date()
    locations = [
        (city_id, float(city["lat"]), float(city["lon"]))
        for city_id, city in CITY_POINTS.items()
    ]
    observations: list[LivePlanningObservation] = []
    try:
        _, destination = normalize_city(request.destination or "")
    except ValueError:
        destination = None

    route_subject = {
        "origin": request.origin or "",
        "destination": destination["name"] if destination else (request.destination or ""),
        "scope": "bounded_new_zealand_city_candidate_matrix",
    }
    if request.transportation not in {"driving", "mixed"}:
        observations.append(
            _skipped(
                "route",
                route_subject,
                "The bounded OSRM matrix covers driving only; other transport modes remain unchanged.",
            )
        )
    else:
        started = perf_counter()
        route = providers.route_matrix(locations)
        payload = route.model_dump(mode="json")
        payload["request_duration_ms"] = max(0, int((perf_counter() - started) * 1000))
        usable = _provider_is_fresh(route, _freshness_reference_time(route, current))
        observations.append(
            LivePlanningObservation(
                purpose="route",
                subject=route_subject,
                status="succeeded" if route.availability == "AVAILABLE" else "unavailable",
                observation=payload,
                note=(
                    "A fresh OSRM driving distance/time matrix is passed to OR-Tools for route feasibility and selection. "
                    "It does not include live traffic, road closures, or guarantee access; the displayed map line remains illustrative."
                    if usable
                    else "Route matrix is unavailable or stale; the solver keeps deterministic simulated route estimates."
                ),
                solver_effect="SOLVER_INPUT" if usable else "ADVISORY_ONLY",
            )
        )

    date_subject = {
        "destination": destination["name"] if destination else (request.destination or ""),
        "start_date": request.start_date.isoformat() if request.start_date else "",
        "end_date": request.end_date.isoformat() if request.end_date else "",
    }
    if destination is None:
        observations.append(
            _skipped(
                "weather",
                date_subject,
                "Weather lookup requires an exact destination city from the New Zealand reference catalog; no geocoding request was sent.",
            )
        )
    elif request.start_date is None or request.end_date is None:
        observations.append(
            _skipped("weather", date_subject, "Trip dates are required to match a forecast to the trip; daily weather risk is UNKNOWN.")
        )
    elif request.end_date < today:
        observations.append(
            _skipped("weather", date_subject, "Trip dates are in the past; no forecast request was sent and daily weather risk is UNKNOWN.")
        )
    else:
        horizon_end = today + timedelta(days=MAX_FORECAST_DAYS - 1)
        if request.start_date > horizon_end:
            observations.append(
                _skipped(
                    "weather",
                    date_subject,
                    f"Trip starts outside the provider's current {MAX_FORECAST_DAYS}-day forecast horizon; daily weather risk is UNKNOWN.",
                )
            )
        else:
            forecast_days = min(
                MAX_FORECAST_DAYS,
                max(1, (min(request.end_date, horizon_end) - today).days + 1),
            )
            started = perf_counter()
            weather = providers.weather_matrix(locations, forecast_days=forecast_days)
            payload = weather.model_dump(mode="json")
            data = payload.get("data")
            if isinstance(data, dict):
                requested_start = request.start_date.isoformat()
                requested_end = request.end_date.isoformat()
                data["requested_trip_date_range"] = {"start": requested_start, "end": requested_end}
                city_forecasts = data.get("city_forecasts", [])
                if isinstance(city_forecasts, list):
                    for city_forecast in city_forecasts:
                        forecast = city_forecast.get("forecast") if isinstance(city_forecast, dict) else None
                        daily = forecast.get("daily", []) if isinstance(forecast, dict) else []
                        covered = [
                            row["date"]
                            for row in daily
                            if isinstance(row, dict)
                            and isinstance(row.get("date"), str)
                            and requested_start <= row["date"] <= requested_end
                        ]
                        if isinstance(forecast, dict):
                            forecast["trip_dates_covered"] = covered
                            forecast["trip_dates_unknown"] = [
                                (request.start_date + timedelta(days=offset)).isoformat()
                                for offset in range(request.days or 0)
                                if (request.start_date + timedelta(days=offset)).isoformat() not in covered
                            ]
            payload["request_duration_ms"] = max(0, int((perf_counter() - started) * 1000))
            usable = _provider_is_fresh(weather, _freshness_reference_time(weather, current))
            observations.append(
                LivePlanningObservation(
                    purpose="weather",
                    subject={**date_subject, "city_count": str(len(locations))},
                    status="succeeded" if weather.availability == "AVAILABLE" else "unavailable",
                    observation=payload,
                    note=(
                        f"Fresh location-specific local-date forecasts are solver inputs. A day with precipitation probability at least {HIGH_PRECIPITATION_RISK_THRESHOLD}% receives a non-budget risk penalty; missing, stale, and uncovered dates stay UNKNOWN. Forecasts are estimates, not guarantees."
                        if usable
                        else "Forecast matrix is unavailable or stale; weather risk for affected city-days is UNKNOWN and has no solver penalty."
                    ),
                    solver_effect="SOLVER_INPUT" if usable else "ADVISORY_ONLY",
                )
            )

    return observations


def selected_route_geometry_locations(
    request: TripRequest,
    itinerary: dict[str, Any],
) -> tuple[list[tuple[str, float, float]] | None, str]:
    """Return bounded catalog waypoints for fresh live road legs only.

    Same-city, zero-distance itinerary days are valid stops rather than road legs;
    they are omitted from the geometry waypoint sequence.
    """
    if request.transportation not in {"driving", "mixed"}:
        return None, "Selected route geometry is only available for driving routes."
    if not request.origin:
        return None, "A catalog origin is required to request selected road geometry."
    try:
        origin_id, _ = normalize_city(request.origin)
    except ValueError:
        return None, "The origin is outside the static city reference catalog."
    days = itinerary.get("days")
    if not isinstance(days, list) or not days:
        return None, "The planner did not return a selected daily route sequence."
    city_ids = [origin_id]
    for day in days:
        if not isinstance(day, dict):
            return None, "The selected daily route sequence contains an invalid segment."
        try:
            city_id, _ = normalize_city(str(day.get("city", "")))
        except ValueError:
            return None, "A selected itinerary stop is outside the static city reference catalog."
        raw_distance = day.get("driving_distance_m")
        distance_m = (
            raw_distance
            if isinstance(raw_distance, (int, float)) and not isinstance(raw_distance, bool)
            else None
        )
        if city_id == city_ids[-1]:
            if distance_m is not None and distance_m != 0:
                return None, "A same-city stop has a nonzero driving distance; no geometry was requested."
            continue
        if distance_m is not None and distance_m <= 0:
            return None, "A selected road leg has no positive driving distance."
        if day.get("route_data_mode") != "LIVE_READ_ONLY_DATA":
            return None, "A selected road leg used simulated or unavailable routing; no mixed-source road line was requested."
        city_ids.append(city_id)
    if not 2 <= len(city_ids) <= 12:
        return None, "The selected path is outside the provider's bounded 2–12 waypoint geometry request."
    return [
        (city_id, float(CITY_POINTS[city_id]["lat"]), float(CITY_POINTS[city_id]["lon"]))
        for city_id in city_ids
    ], ""


def apply_selected_route_geometry(
    itinerary: dict[str, Any],
    request: TripRequest,
    provider_observation: dict[str, Any],
    *,
    now: datetime | None = None,
) -> tuple[bool, str]:
    """Replace the illustrative map line only when fresh geometry matches selected stops."""
    locations, reason = selected_route_geometry_locations(request, itinerary)
    if not locations:
        return False, reason
    city_ids = [location[0] for location in locations]
    try:
        retrieved_at = datetime.fromisoformat(
            str(provider_observation.get("retrieved_at", "")).replace("Z", "+00:00")
        )
        cache_ttl = int(provider_observation.get("cache_ttl_seconds", 0))
        current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        age = (current - retrieved_at.astimezone(timezone.utc)).total_seconds()
        fresh_by_time = retrieved_at.tzinfo is not None and cache_ttl > 0 and 0 <= age <= cache_ttl
    except (OverflowError, TypeError, ValueError):
        fresh_by_time = False
    data = provider_observation.get("data")
    if (
        provider_observation.get("availability") != "AVAILABLE"
        or provider_observation.get("capability") != "selected_route_geometry"
        or provider_observation.get("freshness") not in {"FRESH", "CACHED_FRESH"}
        or not fresh_by_time
        or not isinstance(data, dict)
        or data.get("city_ids") != city_ids
        or data.get("geometry_status") != "COMPLETE"
    ):
        return False, "The provider did not return fresh complete geometry for the selected city sequence."
    geometry = data.get("geometry")
    coordinates = geometry.get("coordinates") if isinstance(geometry, dict) else None
    if (
        not isinstance(geometry, dict)
        or geometry.get("type") != "LineString"
        or not isinstance(coordinates, list)
        or len(coordinates) < 2
        or len(coordinates) > 1500
    ):
        return False, "The provider geometry did not pass the bounded LineString check."

    geojson = itinerary.get("geojson")
    features = geojson.get("features") if isinstance(geojson, dict) else None
    if not isinstance(features, list):
        return False, "The itinerary has no GeoJSON feature collection to update."
    route_feature = {
        "type": "Feature",
        "properties": {
            "route_type": "REAL_ROUTED_GEOMETRY",
            "data_mode": "LIVE_READ_ONLY_DATA",
            "provider": provider_observation.get("provider"),
            "source_uri": provider_observation.get("source_uri"),
            "source_title": provider_observation.get("source_title"),
            "license": provider_observation.get("license"),
            "attribution": provider_observation.get("attribution"),
            "retrieved_at": provider_observation.get("retrieved_at"),
            "city_ids": city_ids,
            "notice": "OSRM simplified road geometry follows the selected itinerary waypoints; it is not live traffic or a navigation guarantee.",
        },
        "geometry": geometry,
    }
    line_index = next(
        (
            index
            for index, feature in enumerate(features)
            if isinstance(feature, dict)
            and isinstance(feature.get("properties"), dict)
            and feature["properties"].get("route_type") == "STRAIGHT_LINE_ILLUSTRATION"
            and isinstance(feature.get("geometry"), dict)
            and feature["geometry"].get("type") == "LineString"
        ),
        None,
    )
    if line_index is None:
        features.append(route_feature)
    else:
        features[line_index] = route_feature
    limitations = itinerary.get("limitations")
    if isinstance(limitations, list):
        itinerary["limitations"] = [
            item
            for item in limitations
            if item != "The map line is a straight-line illustration, not a routed road geometry."
        ]
    return True, "Fresh OSRM road geometry matches the solver-selected catalog waypoint sequence."


def as_agent_observations(
    observations: list[LivePlanningObservation],
) -> list[dict[str, Any]]:
    """Adapt provider evidence to the existing graph observation envelope."""
    result: list[dict[str, Any]] = []
    for item in observations:
        provider = item.observation or {}
        result.append(
            {
                "name": f"live_{item.purpose}_observation",
                "arguments": item.subject,
                "result": provider or {"note": item.note, "availability": "SKIPPED"},
                "status": "succeeded" if item.status == "succeeded" else "failed",
                "duration_ms": int(provider.get("request_duration_ms", 0)),
                "data_mode": provider.get("data_mode", "LIVE_READ_ONLY_DATA"),
                "source": {
                    "uri": provider.get("source_uri", ""),
                    "title": provider.get("source_title", "VoyageMind live travel observation"),
                    "license": provider.get("license", "Not applicable; no provider request was made."),
                    "retrieved_at": provider.get("retrieved_at") or provider.get("requested_at"),
                },
                "solver_effect": item.solver_effect,
                "note": item.note,
            }
        )
    return result
