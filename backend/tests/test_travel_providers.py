from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app import __version__
from app.api.providers import get_travel_providers
from app.config.settings import Settings, live_provider_configuration_blockers
from app.main import app
from app.tools.providers import TravelProviderRegistry, _ProcessRateLimiter


def _live_settings(**overrides: Any) -> Settings:
    return Settings(data_mode="LIVE_READ_ONLY_DATA", live_data_enabled=True, **overrides)


def _no_wait_limiter() -> _ProcessRateLimiter:
    ticks = iter(range(1000))
    return _ProcessRateLimiter(monotonic=lambda: float(next(ticks)), sleep=lambda _delay: None)


def test_live_provider_requests_are_disabled_without_both_explicit_switches() -> None:
    called = False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json=[])

    registry = TravelProviderRegistry(
        Settings(data_mode="LIVE_READ_ONLY_DATA", live_data_enabled=False),
        httpx.Client(transport=httpx.MockTransport(handler)),
        limiter=_no_wait_limiter(),
    )

    result = registry.geocode("Auckland, New Zealand")

    assert result.availability == "DISABLED"
    assert result.data_mode == "LIVE_READ_ONLY_DATA"
    assert result.error is not None and result.error.code == "live_provider_disabled"
    assert called is False


def test_read_only_provider_api_preserves_explicit_disabled_and_live_observations() -> None:
    offline_registry = TravelProviderRegistry(
        Settings(), httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(200, json=[])))
    )
    app.dependency_overrides[get_travel_providers] = lambda: offline_registry
    try:
        with TestClient(app) as client:
            catalog = client.get("/api/providers")
            disabled = client.post("/api/providers/geocode", json={"query": "Auckland, New Zealand"})
    finally:
        app.dependency_overrides.pop(get_travel_providers, None)

    assert catalog.status_code == 200
    assert catalog.json()["live_provider_calls_enabled"] is False
    assert disabled.status_code == 200
    assert disabled.json()["availability"] == "DISABLED"
    assert disabled.json()["data_mode"] == "SIMULATED_DATA"

    live_registry = TravelProviderRegistry(
        _live_settings(),
        httpx.Client(
            transport=httpx.MockTransport(
                lambda _request: httpx.Response(
                    200,
                    json=[{"place_id": 1, "name": "Auckland", "display_name": "Auckland", "lat": "-36.85", "lon": "174.76"}],
                )
            )
        ),
        limiter=_no_wait_limiter(),
    )
    app.dependency_overrides[get_travel_providers] = lambda: live_registry
    try:
        with TestClient(app) as client:
            live = client.post("/api/providers/geocode", json={"query": "Auckland, New Zealand"})
    finally:
        app.dependency_overrides.pop(get_travel_providers, None)

    assert live.status_code == 200
    assert live.json()["data_mode"] == "LIVE_READ_ONLY_DATA"
    assert live.json()["data"][0]["name"] == "Auckland"


def test_nominatim_provenance_request_parameters_and_cache_are_preserved() -> None:
    requests: list[httpx.Request] = []
    now = datetime(2026, 12, 7, tzinfo=timezone.utc)

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json=[
                {
                    "place_id": 123,
                    "name": "Auckland",
                    "display_name": "Auckland, Auckland Region, New Zealand",
                    "lat": "-36.8509",
                    "lon": "174.7645",
                    "osm_type": "relation",
                    "osm_id": 426331,
                    "category": "boundary",
                    "type": "administrative",
                }
            ],
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    registry = TravelProviderRegistry(_live_settings(), client, limiter=_no_wait_limiter(), now=lambda: now)

    first = registry.geocode("Auckland, New Zealand", max_results=3)
    cached = registry.geocode("Auckland, New Zealand", max_results=3)

    assert len(requests) == 1
    assert requests[0].headers["user-agent"].startswith(f"VoyageMind/{__version__} ")
    assert requests[0].url.params["format"] == "jsonv2"
    assert requests[0].url.params["limit"] == "3"
    assert first.data_mode == "LIVE_READ_ONLY_DATA"
    assert first.availability == "AVAILABLE"
    assert first.data[0]["latitude"] == pytest.approx(-36.8509)
    assert first.license == "OpenStreetMap data under ODbL"
    assert first.attribution.startswith("© OpenStreetMap contributors")
    assert first.cache_hit is False
    assert cached.cache_hit is True
    assert cached.freshness == "CACHED_FRESH"
    assert cached.cache_age_seconds == 0


def test_osrm_route_returns_actual_geometry_and_explicit_units() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "/route/v1/driving/174.76,-36.85;175.28,-37.78" in str(request.url)
        assert request.url.params["geometries"] == "geojson"
        assert request.url.params["overview"] == "simplified"
        return httpx.Response(
            200,
            json={
                "code": "Ok",
                "routes": [
                    {
                        "distance": 103_250.5,
                        "duration": 5_412.1,
                        "geometry": {"type": "LineString", "coordinates": [[174.76, -36.85], [175.28, -37.78]]},
                    }
                ],
            },
        )

    registry = TravelProviderRegistry(
        _live_settings(), httpx.Client(transport=httpx.MockTransport(handler)), limiter=_no_wait_limiter()
    )
    result = registry.route((-36.85, 174.76), (-37.78, 175.28))

    assert result.availability == "AVAILABLE"
    assert result.data["route_type"] == "REAL_ROUTED_GEOMETRY"
    assert result.data["distance_m"] == 103_250
    assert result.data["duration_seconds"] == 5_412
    assert len(result.data["geometry"]["coordinates"]) == 2
    assert result.data["geometry_status"] == "COMPLETE"
    assert result.coordinates == {
        "origin_latitude": -36.85,
        "origin_longitude": 174.76,
        "destination_latitude": -37.78,
        "destination_longitude": 175.28,
    }


def test_osrm_route_matrix_normalizes_missing_paths_and_preserves_city_order() -> None:
    locations = [
        ("auckland", -36.8509, 174.7645),
        ("rotorua", -38.1368, 176.2497),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert "/table/v1/driving/174.7645,-36.8509;176.2497,-38.1368" in str(request.url)
        assert request.url.params["annotations"] == "duration,distance"
        return httpx.Response(
            200,
            json={
                "code": "Ok",
                "durations": [[0, 10_800.4], [None, 0]],
                "distances": [[0, 230_000.2], [None, 0]],
            },
        )

    registry = TravelProviderRegistry(
        _live_settings(), httpx.Client(transport=httpx.MockTransport(handler)), limiter=_no_wait_limiter()
    )
    result = registry.route_matrix(locations)

    assert result.availability == "AVAILABLE"
    assert result.capability == "driving_route_matrix"
    assert result.data["city_ids"] == ["auckland", "rotorua"]
    assert result.data["durations_seconds"] == [[0, 10_800], [None, 0]]
    assert result.data["distances_m"] == [[0, 230_000], [None, 0]]
    assert result.data["unreachable_pairs"] == [{"origin": "rotorua", "destination": "auckland"}]
    assert result.license.startswith("OpenStreetMap data under ODbL")


def test_osrm_selected_route_path_returns_bounded_waypoint_geometry_and_legs() -> None:
    locations = [
        ("queenstown", -45.0311, 168.6625),
        ("te-anau", -45.4141, 167.7172),
        ("milford-sound", -44.673, 167.925),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert "/route/v1/driving/168.6625,-45.0311;167.7172,-45.4141;167.925,-44.673" in str(request.url)
        assert request.url.params["overview"] == "simplified"
        assert request.url.params["geometries"] == "geojson"
        assert request.url.params["steps"] == "false"
        return httpx.Response(
            200,
            json={
                "code": "Ok",
                "routes": [
                    {
                        "distance": 290_000.4,
                        "duration": 14_400.2,
                        "legs": [
                            {"distance": 180_000.1, "duration": 8_000.2},
                            {"distance": 110_000.3, "duration": 6_400.0},
                        ],
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[168.6625, -45.0311], [167.7172, -45.4141], [167.925, -44.673]],
                        },
                    }
                ],
            },
        )

    registry = TravelProviderRegistry(
        _live_settings(), httpx.Client(transport=httpx.MockTransport(handler)), limiter=_no_wait_limiter()
    )
    result = registry.route_path(locations)

    assert result.availability == "AVAILABLE"
    assert result.capability == "selected_route_geometry"
    assert result.data["city_ids"] == ["queenstown", "te-anau", "milford-sound"]
    assert result.data["geometry_status"] == "COMPLETE"
    assert result.data["legs"] == [
        {"distance_m": 180_000, "duration_seconds": 8_000},
        {"distance_m": 110_000, "duration_seconds": 6_400},
    ]


def test_osrm_route_matrix_rejects_non_finite_and_boolean_values() -> None:
    locations = [("auckland", -36.8509, 174.7645), ("rotorua", -38.1368, 176.2497)]

    for bad_value in (float("nan"), float("inf"), True):
        registry = TravelProviderRegistry(
            _live_settings(),
            httpx.Client(
                transport=httpx.MockTransport(
                    lambda _request, bad=bad_value: httpx.Response(
                        200,
                        json={
                            "code": "Ok",
                            "durations": [[0, bad], [3600, 0]],
                            "distances": [[0, 100_000], [100_000, 0]],
                        },
                    )
                )
            ),
            limiter=_no_wait_limiter(),
        )
        result = registry.route_matrix(locations)
        assert result.availability == "UNAVAILABLE"
        assert result.error is not None and result.error.code == "invalid_provider_response"


def test_osrm_oversized_geometry_is_omitted_with_distance_time_only_label() -> None:
    coordinates = [[174.76 + index / 100_000, -36.85] for index in range(1501)]
    registry = TravelProviderRegistry(
        _live_settings(),
        httpx.Client(
            transport=httpx.MockTransport(
                lambda _request: httpx.Response(
                    200,
                    json={
                        "code": "Ok",
                        "routes": [
                            {
                                "distance": 50_000,
                                "duration": 3600,
                                "geometry": {"type": "LineString", "coordinates": coordinates},
                            }
                        ],
                    },
                )
            )
        ),
        limiter=_no_wait_limiter(),
    )

    result = registry.route((-36.85, 174.76), (-37.0, 175.0))

    assert result.data["geometry"] is None
    assert result.data["geometry_truncated"] is True
    assert result.data["geometry_status"] == "OMITTED_RESPONSE_POINT_LIMIT"
    assert result.data["route_type"] == "REAL_ROUTE_DISTANCE_TIME_ONLY"
    assert "only the routed distance and duration" in result.data["geometry_notice"]
    assert result.coordinates == {
        "origin_latitude": -36.85,
        "origin_longitude": 174.76,
        "destination_latitude": -37.0,
        "destination_longitude": 175.0,
    }


def test_weather_forecast_has_units_window_and_failure_is_sanitized() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "latitude": -36.85,
                "longitude": 174.76,
                "elevation": 24,
                "timezone": "Pacific/Auckland",
                "daily": {
                    "time": ["2026-12-07", "2026-12-08"],
                    "weather_code": [2, 61],
                    "temperature_2m_max": [21.1, 20.4],
                    "temperature_2m_min": [14.5, 15.1],
                    "precipitation_probability_max": [10, 55],
                },
            },
        )

    registry = TravelProviderRegistry(
        _live_settings(), httpx.Client(transport=httpx.MockTransport(handler)), limiter=_no_wait_limiter()
    )
    result = registry.weather(-36.85, 174.76, forecast_days=2)

    assert result.data_mode == "LIVE_READ_ONLY_DATA"
    assert result.forecast_window == {"start": "2026-12-07", "end": "2026-12-08"}
    assert result.units["temperature"] == "°C"
    assert result.data["daily"][1]["precipitation_probability_max"] == 55
    assert result.license == "CC BY 4.0"

    failed = TravelProviderRegistry(
        _live_settings(),
        httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(503, text="secret upstream detail"))),
        limiter=_no_wait_limiter(),
    ).weather(-36.85, 174.76)
    assert failed.availability == "UNAVAILABLE"
    assert failed.error is not None and failed.error.code == "http_503"
    assert "secret upstream detail" not in failed.model_dump_json()


def test_open_meteo_weather_matrix_maps_local_time_forecasts_to_city_ids() -> None:
    locations = [("auckland", -36.85, 174.76), ("rotorua", -38.13, 176.25)]
    payload = [
        {
            "latitude": latitude,
            "longitude": longitude,
            "timezone": timezone_name,
            "daily": {
                "time": ["2026-12-09"],
                "weather_code": [61],
                "temperature_2m_max": [19],
                "temperature_2m_min": [12],
                "precipitation_probability_max": [70],
            },
        }
        for (_city_id, latitude, longitude), timezone_name in zip(
            locations, ["Pacific/Auckland", "Pacific/Auckland"], strict=True
        )
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["latitude"] == "-36.85,-38.13"
        assert request.url.params["longitude"] == "174.76,176.25"
        assert request.url.params["timezone"] == "auto"
        return httpx.Response(200, json=payload)

    registry = TravelProviderRegistry(
        _live_settings(), httpx.Client(transport=httpx.MockTransport(handler)), limiter=_no_wait_limiter()
    )
    result = registry.weather_matrix(locations, forecast_days=1)

    assert result.availability == "AVAILABLE"
    assert result.capability == "weather_forecast_matrix"
    assert [item["city_id"] for item in result.data["city_forecasts"]] == ["auckland", "rotorua"]
    assert result.data["city_forecasts"][1]["forecast"]["timezone"] == "Pacific/Auckland"
    assert result.data["city_forecasts"][0]["forecast"]["daily"][0]["precipitation_probability_max"] == 70


def test_coordinate_and_forecast_bounds_fail_before_network() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("invalid input must not make a network request")

    registry = TravelProviderRegistry(
        _live_settings(), httpx.Client(transport=httpx.MockTransport(handler)), limiter=_no_wait_limiter()
    )
    with pytest.raises(ValueError, match="valid WGS84"):
        registry.weather(91, 174)
    with pytest.raises(ValueError, match="forecast_days"):
        registry.weather(-36.85, 174.76, forecast_days=17)


def test_legacy_model_provider_and_browser_allowlist_validation() -> None:
    assert Settings(model_provider="OPENAI_COMPATIBLE").model_mode == "LIVE_MODEL"
    for provider in ("DEEPSEEK_API", "LOCAL_MODEL", "AWS_BEDROCK"):
        assert Settings(model_provider=provider).model_mode == "LIVE_MODEL"
    with pytest.raises(ValueError, match="loopback HTTP origins"):
        Settings(browser_allowed_origins=["https://example.com"])


def test_unified_live_provider_settings_validate_without_exposing_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("VOYAGEMIND_DEEPSEEK_API_KEY", raising=False)
    bedrock = Settings(
        model_mode="LIVE_MODEL",
        model_provider="AWS_BEDROCK",
        model_name="global.amazon.nova-2-lite-v1:0",
        aws_region="ap-southeast-2",
        max_cost_usd=Decimal("0.20"),
        max_batch_cost_usd=Decimal("4.00"),
        model_input_usd_per_million_tokens=Decimal("0.32"),
        model_output_usd_per_million_tokens=Decimal("2.63"),
        model_pricing_version="aws-bedrock-pricelist-test",
    )
    local = Settings(
        model_mode="LIVE_MODEL",
        model_provider="LOCAL_MODEL",
        api_base="http://127.0.0.1:1234/v1",
        max_cost_usd=Decimal("0.20"),
        max_batch_cost_usd=Decimal("4.00"),
        model_input_usd_per_million_tokens=Decimal("0"),
        model_output_usd_per_million_tokens=Decimal("0"),
        model_pricing_version="local-zero-cost-v1",
    )
    deepseek_missing_key = Settings(model_mode="LIVE_MODEL", model_provider="DEEPSEEK_API")

    assert live_provider_configuration_blockers(bedrock) == []
    assert live_provider_configuration_blockers(local) == []
    blockers = live_provider_configuration_blockers(deepseek_missing_key)
    assert len(blockers) == 4
    assert any("DEEPSEEK_API_KEY" in blocker for blocker in blockers)
    assert all("unit-test-key" not in blocker for blocker in blockers)


def test_provider_catalog_discloses_mode_terms_and_evaluation_bounds() -> None:
    catalog = TravelProviderRegistry(Settings()).catalog()

    assert catalog["model_mode"] == "FIXTURE_MODEL"
    assert catalog["data_mode"] == "SIMULATED_DATA"
    assert catalog["live_provider_calls_enabled"] is False
    by_id = {provider["id"]: provider for provider in catalog["providers"]}
    assert set(by_id) == {"nominatim", "osrm_demo", "open_meteo"}
    assert all(provider["enabled"] is False for provider in by_id.values())
    assert "commercial" in by_id["open_meteo"]["commercial_use"]


def test_model_and_data_modes_are_independent_with_legacy_mapping(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VOYAGEMIND_MODEL_MODE", raising=False)
    monkeypatch.delenv("VOYAGEMIND_MODEL_PROVIDER", raising=False)

    fixture_with_live_data = Settings(
        model_mode="FIXTURE_MODEL", data_mode="LIVE_READ_ONLY_DATA", live_data_enabled=True
    )
    live_model_with_simulation = Settings(model_mode="LIVE_MODEL", data_mode="SIMULATED_DATA")
    legacy_live_model = Settings(model_provider="OPENAI_COMPATIBLE")

    assert fixture_with_live_data.model_mode == "FIXTURE_MODEL"
    assert fixture_with_live_data.model_provider == "FIXTURE_MODEL"
    assert live_model_with_simulation.model_mode == "LIVE_MODEL"
    assert live_model_with_simulation.model_provider == "OPENAI_COMPATIBLE"
    assert live_model_with_simulation.data_mode == "SIMULATED_DATA"
    assert legacy_live_model.model_mode == "LIVE_MODEL"


def test_cache_expires_at_provider_ttl() -> None:
    requests = 0
    now = datetime(2026, 12, 7, tzinfo=timezone.utc)

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(200, json=[])

    clock = [now]
    registry = TravelProviderRegistry(
        _live_settings(),
        httpx.Client(transport=httpx.MockTransport(handler)),
        limiter=_no_wait_limiter(),
        now=lambda: clock[0],
    )
    registry.geocode("Rotorua, New Zealand")
    clock[0] += timedelta(days=2)
    expired = registry.geocode("Rotorua, New Zealand")

    assert requests == 2
    assert expired.cache_hit is False
