from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

import httpx

from app.config.settings import Settings
from app.domain.schemas import TripRequest
from app.planning.live_observations import (
    as_agent_observations,
    collect_live_planning_observations,
)
from app.tools.providers import TravelProviderRegistry, _ProcessRateLimiter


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


def test_live_planning_observations_use_public_providers_as_advisory_context() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.host == "router.project-osrm.org":
            return httpx.Response(
                200,
                json={
                    "code": "Ok",
                    "routes": [
                        {
                            "distance": 230_000,
                            "duration": 10_800,
                            "geometry": {
                                "type": "LineString",
                                "coordinates": [[174.7653, -36.8492], [176.2514, -38.1378]],
                            },
                        }
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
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
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    registry = TravelProviderRegistry(
        Settings(data_mode="LIVE_READ_ONLY_DATA", live_data_enabled=True),
        client,
        limiter=_no_wait_limiter(),
        now=lambda: datetime(2026, 12, 8, tzinfo=timezone.utc),
    )

    observations = collect_live_planning_observations(
        _request(), registry=registry, now=datetime(2026, 12, 8, tzinfo=timezone.utc)
    )
    agent_observations = as_agent_observations(observations)

    assert [item.purpose for item in observations] == ["route", "weather"]
    assert [item.status for item in observations] == ["succeeded", "succeeded"]
    assert observations[0].solver_effect == "ADVISORY_ONLY"
    assert observations[0].observation["data"]["duration_seconds"] == 10_800
    assert observations[1].observation["data"]["trip_dates_covered"] == ["2026-12-09", "2026-12-10"]
    assert {request.url.host for request in requests} == {
        "router.project-osrm.org",
        "api.open-meteo.com",
    }
    assert len(requests) == 2
    assert all(item["solver_effect"] == "ADVISORY_ONLY" for item in agent_observations)
    assert all("LIVE_READ_ONLY_DATA" == item["data_mode"] for item in agent_observations)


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
