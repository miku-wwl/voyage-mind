from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

import httpx

from app.config.settings import Settings
from app.domain.schemas import DailyItinerary, TripRequest
from app.planning.assessment import assess_request_constraints
from app.planning.live_observations import (
    apply_selected_route_geometry,
    as_agent_observations,
    collect_live_planning_observations,
    normalize_solver_observation_freshness,
    selected_route_geometry_locations,
    solver_inputs_from_observations,
)
from app.tools.providers import TravelProviderRegistry, _ProcessRateLimiter
from app.tools.simulated_environment import CITY_POINTS


def _no_wait_limiter() -> _ProcessRateLimiter:
    ticks = iter(range(1000))
    return _ProcessRateLimiter(monotonic=lambda: float(next(ticks)), sleep=lambda _delay: None)


def _request(**overrides: Any) -> TripRequest:
    values: dict[str, Any] = {
        "goal": "Plan a short drive from Auckland to Rotorua.",
        "origin": "Auckland",
        "destination": "Rotorua",
        "start_date": date(2026, 12, 9),
        "end_date": date(2026, 12, 10),
        "include_live_observations": True,
    }
    values.update(overrides)
    return TripRequest(**values)


def test_fresh_live_planning_observations_feed_route_and_weather_solver_inputs() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.host == "router.project-osrm.org":
            count = len(CITY_POINTS)
            return httpx.Response(
                200,
                json={
                    "code": "Ok",
                    "durations": [[0 if i == j else 10_800 for j in range(count)] for i in range(count)],
                    "distances": [[0 if i == j else 230_000 for j in range(count)] for i in range(count)],
                },
            )
        return httpx.Response(
            200,
            json=[
                {
                "latitude": -38.1378,
                "longitude": 176.2514,
                "timezone": "Pacific/Auckland",
                "daily": {
                    "time": ["2026-12-08", "2026-12-09", "2026-12-10"],
                    "weather_code": [2, 61, 3],
                    "temperature_2m_max": [21, 19, 20],
                    "temperature_2m_min": [13, 12, 13],
                    "precipitation_probability_max": [5, 70, 15],
                },
                }
                for _city_id in CITY_POINTS
            ],
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    registry = TravelProviderRegistry(
        Settings(data_mode="LIVE_READ_ONLY_DATA", live_data_enabled=True),
        client,
        limiter=_no_wait_limiter(),
        now=lambda: datetime(2026, 12, 8, 0, 0, 2, tzinfo=timezone.utc),
    )

    observations = collect_live_planning_observations(
        _request(), registry=registry, now=datetime(2026, 12, 8, tzinfo=timezone.utc)
    )
    agent_observations = as_agent_observations(observations)
    route_matrix, weather_forecasts = solver_inputs_from_observations(
        [item.model_dump(mode="json") for item in observations],
        now=datetime(2026, 12, 8, 0, 0, 2, tzinfo=timezone.utc),
    )

    assert [item.purpose for item in observations] == ["route", "weather"]
    assert [item.status for item in observations] == ["succeeded", "succeeded"]
    assert observations[0].solver_effect == "SOLVER_INPUT"
    assert observations[0].observation["data"]["durations_seconds"][0][1] == 10_800
    assert observations[1].solver_effect == "SOLVER_INPUT"
    assert observations[1].observation["data"]["city_forecasts"][0]["forecast"]["trip_dates_covered"] == ["2026-12-09", "2026-12-10"]
    assert len(route_matrix) == len(CITY_POINTS) * (len(CITY_POINTS) - 1)
    assert route_matrix[("auckland", "rotorua")]["duration_seconds"] == 10_800
    assert weather_forecasts[("auckland", "2026-12-09")] == {
        "precipitation_probability_percent": 70,
        "timezone": "Pacific/Auckland",
        "weather_code": 61,
        "retrieved_at": "2026-12-08T00:00:02+00:00",
    }
    assert {request.url.host for request in requests} == {
        "router.project-osrm.org",
        "api.open-meteo.com",
    }
    assert len(requests) == 2
    assert all(item["solver_effect"] == "SOLVER_INPUT" for item in agent_observations)
    assert all("LIVE_READ_ONLY_DATA" == item["data_mode"] for item in agent_observations)


def test_stale_live_observations_are_excluded_from_solver_inputs() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        count = len(CITY_POINTS)
        if request.url.host == "router.project-osrm.org":
            return httpx.Response(
                200,
                json={
                    "code": "Ok",
                    "durations": [[0 if i == j else 3600 for j in range(count)] for i in range(count)],
                    "distances": [[0 if i == j else 100_000 for j in range(count)] for i in range(count)],
                },
            )
        forecast = {
            "latitude": -36.85,
            "longitude": 174.76,
            "timezone": "Pacific/Auckland",
            "daily": {
                "time": ["2026-12-09"],
                "weather_code": [1],
                "temperature_2m_max": [20],
                "temperature_2m_min": [12],
                "precipitation_probability_max": [10],
            },
        }
        return httpx.Response(200, json=[forecast for _ in CITY_POINTS])

    registry = TravelProviderRegistry(
        Settings(data_mode="LIVE_READ_ONLY_DATA", live_data_enabled=True),
        httpx.Client(transport=httpx.MockTransport(handler)),
        limiter=_no_wait_limiter(),
        now=lambda: datetime(2026, 12, 8, tzinfo=timezone.utc),
    )
    observations = [
        item.model_dump(mode="json")
        for item in collect_live_planning_observations(
            _request(start_date=date(2026, 12, 9), end_date=date(2026, 12, 9)),
            registry=registry,
            now=datetime(2026, 12, 8, tzinfo=timezone.utc),
        )
    ]
    for item in observations:
        item["observation"]["retrieved_at"] = "2026-12-07T21:00:00+00:00"

    normalized = normalize_solver_observation_freshness(
        observations,
        now=datetime(2026, 12, 8, tzinfo=timezone.utc),
    )
    route_matrix, weather_forecasts = solver_inputs_from_observations(
        normalized,
        now=datetime(2026, 12, 8, tzinfo=timezone.utc),
    )

    assert route_matrix == {}
    assert weather_forecasts == {}
    assert all(item["solver_effect"] == "ADVISORY_ONLY" for item in normalized)
    assert all("expired" in item["note"] for item in normalized)


def test_live_observation_opt_in_is_required_before_any_network_request() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("opt-out requests must not call a provider")

    registry = TravelProviderRegistry(
        Settings(data_mode="LIVE_READ_ONLY_DATA", live_data_enabled=True),
        httpx.Client(transport=httpx.MockTransport(handler)),
        limiter=_no_wait_limiter(),
    )

    observations = collect_live_planning_observations(
        _request(include_live_observations=False), registry=registry
    )

    assert observations == []


def test_forecast_outside_horizon_and_unsupported_transport_are_skipped() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("out-of-scope public calls must not be made")

    registry = TravelProviderRegistry(
        Settings(data_mode="LIVE_READ_ONLY_DATA", live_data_enabled=True),
        httpx.Client(transport=httpx.MockTransport(handler)),
        limiter=_no_wait_limiter(),
    )
    observations = collect_live_planning_observations(
        _request(
            transportation="flight",
            start_date=date(2027, 1, 5),
            end_date=date(2027, 1, 7),
        ),
        registry=registry,
        now=datetime(2026, 12, 8, tzinfo=timezone.utc),
    )

    assert [item.status for item in observations] == ["skipped", "skipped"]
    assert all(item.observation is None for item in observations)


def test_selected_route_geometry_replaces_illustration_only_for_matching_live_path() -> None:
    retrieved_at = datetime.now(timezone.utc)
    request = _request(origin="Queenstown", destination="Milford Sound", end_date=date(2026, 12, 9))
    itinerary = {
        "days": [
            {
                "city": "Milford Sound",
                "route_data_mode": "LIVE_READ_ONLY_DATA",
                "driving_distance_m": 231_000,
            }
        ],
        "geojson": {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"route_type": "STRAIGHT_LINE_ILLUSTRATION"},
                    "geometry": {"type": "LineString", "coordinates": [[168.66, -45.03], [167.92, -44.67]]},
                }
            ],
        },
        "limitations": ["The map line is a straight-line illustration, not a routed road geometry."],
    }
    locations, reason = selected_route_geometry_locations(request, itinerary)
    assert reason == ""
    assert locations is not None
    assert [item[0] for item in locations] == ["queenstown", "milford-sound"]

    provider_observation = {
        "provider": "osrm_demo",
        "capability": "selected_route_geometry",
        "availability": "AVAILABLE",
        "freshness": "FRESH",
        "source_uri": "https://router.project-osrm.org/route/v1/driving/",
        "source_title": "OSRM road geometry for the selected itinerary path",
        "license": "OpenStreetMap data under ODbL; OSRM software under BSD-2-Clause",
        "attribution": "© OpenStreetMap contributors (ODbL); routing by OSRM",
        "requested_at": retrieved_at.isoformat(),
        "retrieved_at": retrieved_at.isoformat(),
        "cache_ttl_seconds": 3600,
        "data": {
            "city_ids": ["queenstown", "milford-sound"],
            "geometry_status": "COMPLETE",
            "geometry": {"type": "LineString", "coordinates": [[168.6625, -45.0311], [167.925, -44.673]]},
        },
    }
    applied, detail = apply_selected_route_geometry(itinerary, request, provider_observation)

    assert applied is True
    assert "matches" in detail
    route = itinerary["geojson"]["features"][0]
    assert route["properties"]["route_type"] == "REAL_ROUTED_GEOMETRY"
    assert route["properties"]["city_ids"] == ["queenstown", "milford-sound"]
    assert route["geometry"]["coordinates"][0] == [168.6625, -45.0311]
    assert itinerary["limitations"] == []


def test_same_city_zero_distance_stop_does_not_block_live_road_geometry() -> None:
    request = _request(origin="Queenstown", destination="Milford Sound")
    itinerary = {
        "days": [
            {
                "city": "Queenstown",
                "route_data_mode": "SIMULATED_DATA",
                "driving_distance_m": 0,
            },
            {
                "city": "Milford Sound",
                "route_data_mode": "LIVE_READ_ONLY_DATA",
                "driving_distance_m": 231_000,
            },
        ]
    }

    locations, reason = selected_route_geometry_locations(request, itinerary)

    assert reason == ""
    assert locations is not None
    assert [item[0] for item in locations] == ["queenstown", "milford-sound"]


def test_mixed_route_assessment_does_not_label_live_segments_as_simulated() -> None:
    request = _request()
    days = [
        DailyItinerary(
            day=1,
            city="Rotorua",
            activities=[],
            travel_minutes=231,
            driving_minutes=231,
            driving_distance_m=231_000,
            route_data_mode="LIVE_READ_ONLY_DATA",
            estimated_budget_minor=0,
        ),
        DailyItinerary(
            day=2,
            city="Taupō",
            activities=[],
            travel_minutes=81,
            driving_minutes=81,
            driving_distance_m=81_000,
            route_data_mode="SIMULATED_DATA",
            estimated_budget_minor=0,
        ),
    ]

    result = assess_request_constraints(request, days, [], "INFEASIBLE")
    route_quality = next(item for item in result if item.name == "route_data_quality")

    assert route_quality.status == "UNVERIFIED"
    assert "1 of 2 selected driving segments" in route_quality.detail
    assert "remaining segments use deterministic simulated estimates" in route_quality.detail


def test_selected_route_geometry_is_rejected_when_path_or_source_does_not_match() -> None:
    request = _request(origin="Queenstown", destination="Milford Sound", end_date=date(2026, 12, 9))
    itinerary = {
        "days": [{"city": "Milford Sound", "route_data_mode": "LIVE_READ_ONLY_DATA"}],
        "geojson": {"type": "FeatureCollection", "features": []},
    }
    mismatched = {
        "availability": "AVAILABLE",
        "capability": "selected_route_geometry",
        "freshness": "FRESH",
        "data": {
            "city_ids": ["auckland", "milford-sound"],
            "geometry_status": "COMPLETE",
            "geometry": {"type": "LineString", "coordinates": [[174.76, -36.85], [167.925, -44.673]]},
        },
    }
    applied, _ = apply_selected_route_geometry(itinerary, request, mismatched)
    assert applied is False
    assert itinerary["geojson"]["features"] == []

    simulated = {"days": [{"city": "Milford Sound", "route_data_mode": "SIMULATED_DATA"}]}
    locations, reason = selected_route_geometry_locations(request, simulated)
    assert locations is None
    assert "simulated" in reason
