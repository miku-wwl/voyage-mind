from __future__ import annotations

import hashlib
import json
import math
import threading
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Callable, Literal, Protocol

import httpx
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app import __version__
from app.config.settings import Settings, settings
from app.execution.lifecycle import current_claim, database_now, lock_execution
from app.persistence.db import SessionLocal
from app.persistence.models import AgentRun

NOMINATIM_BASE = "https://nominatim.openstreetmap.org"
OSRM_BASE = "https://router.project-osrm.org"
OPEN_METEO_BASE = "https://api.open-meteo.com"
NOMINATIM_POLICY = "https://operations.osmfoundation.org/policies/nominatim/"
OSRM_USAGE_POLICY = "https://github.com/Project-OSRM/osrm-backend/wiki/Demo-server"
OPEN_METEO_PRICING = "https://open-meteo.com/en/pricing"
OPEN_METEO_LICENSE = "https://creativecommons.org/licenses/by/4.0/"
TRAVEL_PROVIDER_USER_AGENT = (
    f"VoyageMind/{__version__} (read-only travel research; https://github.com/miku-wwl/voyage-mind)"
)


class ProviderError(BaseModel):
    code: str
    message: str
    retryable: bool = False


class ProviderObservation(BaseModel):
    provider: str
    capability: str
    availability: Literal["AVAILABLE", "UNAVAILABLE", "DISABLED"]
    data_mode: Literal["SIMULATED_DATA", "STATIC_REFERENCE_DATA", "LIVE_READ_ONLY_DATA"]
    requested_at: datetime
    retrieved_at: datetime | None = None
    request_parameters: dict[str, Any]
    coordinates: dict[str, float] | None = None
    units: dict[str, str] = Field(default_factory=dict)
    source_uri: str
    source_title: str
    license: str
    attribution: str
    cache_ttl_seconds: int
    cache_hit: bool = False
    cache_age_seconds: int | None = None
    freshness: Literal["FRESH", "CACHED_FRESH", "UNKNOWN", "STALE"] = "UNKNOWN"
    forecast_window: dict[str, str] | None = None
    data: Any | None = None
    error: ProviderError | None = None
    limitations: list[str] = Field(default_factory=list)


class CacheEntry(BaseModel):
    stored_at: datetime
    data: Any


class _CallBudgetExceeded(RuntimeError):
    pass


class _RateLimitUnavailable(RuntimeError):
    pass


class _RateLimiter(Protocol):
    def acquire(self, provider: str, minimum_interval: float, daily_cap: int) -> None: ...


class _ProcessRateLimiter:
    """Isolated registry pacing for standalone research and local test clients."""

    def __init__(self, monotonic: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self._monotonic = monotonic
        self._sleep = sleep
        self._lock = threading.Lock()
        self._last_call: dict[str, float] = {}
        self._daily_counts: dict[tuple[str, str], int] = {}

    def acquire(self, provider: str, minimum_interval: float, daily_cap: int) -> None:
        with self._lock:
            today = datetime.now(timezone.utc).date().isoformat()
            budget_key = (provider, today)
            if self._daily_counts.get(budget_key, 0) >= daily_cap:
                raise _CallBudgetExceeded
            now = self._monotonic()
            delay = minimum_interval - (now - self._last_call.get(provider, float("-inf")))
            if delay > 0:
                self._sleep(delay)
            self._last_call[provider] = self._monotonic()
            self._daily_counts[budget_key] = self._daily_counts.get(budget_key, 0) + 1


_SHARED_RATE_LIMITER = _ProcessRateLimiter()


class _DatabaseRateLimiter:
    """Share public-service pacing across the API explorer and execution processes."""

    def acquire(self, provider: str, minimum_interval: float, daily_cap: int) -> None:
        try:
            self._acquire(provider, minimum_interval, daily_cap)
        except SQLAlchemyError as exc:
            raise _RateLimitUnavailable from exc

    def _acquire(self, provider: str, minimum_interval: float, daily_cap: int) -> None:
        limit = time.monotonic() + settings.live_provider_timeout_seconds
        while True:
            with SessionLocal.begin() as session:
                stamp = database_now(session)
                today = stamp.astimezone(timezone.utc).date()
                session.execute(text("""
                    INSERT INTO travel_provider_limits (provider, utc_day, used)
                    VALUES (:provider, :today, 0) ON CONFLICT (provider) DO NOTHING
                """), {"provider": provider, "today": today})
                quota = session.execute(text("""
                    SELECT utc_day, used, last_dispatch_at
                    FROM travel_provider_limits WHERE provider = :provider FOR UPDATE
                """), {"provider": provider}).one()
                stamp = database_now(session)
                today = stamp.astimezone(timezone.utc).date()
                used = quota.used if quota.utc_day == today else 0
                if used >= daily_cap:
                    raise _CallBudgetExceeded
                previous = quota.last_dispatch_at
                delay = minimum_interval - (stamp - previous).total_seconds() if previous else 0.0
                if delay <= 0:
                    claim = current_claim()
                    if claim is not None:
                        run = lock_execution(session, AgentRun, claim.run_id) if claim.model is AgentRun else None
                        if run is None or run.cancel_requested:
                            raise _RateLimitUnavailable
                    session.execute(text("""
                        UPDATE travel_provider_limits SET utc_day = :today, used = :used,
                        last_dispatch_at = :stamp WHERE provider = :provider
                    """), {"provider": provider, "today": today, "used": used + 1, "stamp": stamp})
                    return
            if time.monotonic() + delay > limit:
                raise _RateLimitUnavailable
            time.sleep(delay)


class TravelProviderRegistry:
    """Read-only, provenance-preserving adapters. Network access is opt-in per settings."""

    def __init__(
        self,
        config: Settings | None = None,
        client: httpx.Client | None = None,
        *,
        limiter: _RateLimiter | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.config = config or settings
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(self.config.live_provider_timeout_seconds),
            follow_redirects=False,
            headers={
                "Accept": "application/json",
                "User-Agent": TRAVEL_PROVIDER_USER_AGENT,
            },
        )
        self._owns_client = client is None
        self._limiter = limiter or _SHARED_RATE_LIMITER
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._cache: dict[str, CacheEntry] = {}
        self._cache_lock = threading.Lock()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def catalog(self) -> dict[str, Any]:
        enabled = self.config.data_mode == "LIVE_READ_ONLY_DATA" and self.config.live_data_enabled
        providers = [
            {
                "id": "nominatim",
                "capabilities": ["geocoding", "reverse_geocoding", "place_search"],
                "mode": "LIVE_READ_ONLY_DATA",
                "enabled": enabled,
                "endpoint": NOMINATIM_BASE,
                "terms_url": NOMINATIM_POLICY,
                "license": "OpenStreetMap data under ODbL; attribution required",
                "commercial_use": "Check current OSMF terms and ODbL obligations before commercial use.",
                "rate_limit": "At most 1 request/second for the application; cached results required.",
                "cache_ttl_seconds": 86_400,
            },
            {
                "id": "osrm_demo",
                "capabilities": ["driving_route", "driving_route_matrix", "selected_route_geometry", "route_distance", "route_duration", "route_geometry"],
                "mode": "LIVE_READ_ONLY_DATA",
                "enabled": enabled,
                "endpoint": OSRM_BASE,
                "terms_url": OSRM_USAGE_POLICY,
                "license": "OpenStreetMap data under ODbL; OSRM software under BSD-2-Clause",
                "commercial_use": "Demo service is for reasonable non-commercial use; no uptime guarantee.",
                "rate_limit": "At most 1 request/second; low-volume demonstration only.",
                "cache_ttl_seconds": 3_600,
            },
            {
                "id": "open_meteo",
                "capabilities": ["weather_forecast"],
                "mode": "LIVE_READ_ONLY_DATA",
                "enabled": enabled,
                "endpoint": OPEN_METEO_BASE,
                "terms_url": OPEN_METEO_PRICING,
                "license": "Weather data CC BY 4.0; attribution required",
                "commercial_use": "Free endpoint is for non-commercial evaluation/prototyping; commercial use needs a paid licence.",
                "rate_limit": "Free non-commercial tier limits apply; this app caps calls at 100/provider/day and forecasts at 16 days.",
                "cache_ttl_seconds": 900,
            },
        ]
        return {
            "model_mode": self.config.model_mode,
            "data_mode": self.config.data_mode,
            "live_provider_calls_enabled": enabled,
            "providers": providers,
            "notice": "Live route and weather data affect planning only when the user opts in and the evidence is fresh; prices, schedules, traffic, and access conditions remain unverified.",
        }

    def geocode(self, query: str, max_results: int = 5) -> ProviderObservation:
        clean_query = query.strip()
        if not clean_query or len(clean_query) > 150:
            raise ValueError("query must contain 1 to 150 characters")
        if not 1 <= max_results <= 5:
            raise ValueError("max_results must be between 1 and 5")
        params = {"q": clean_query, "format": "jsonv2", "limit": max_results, "addressdetails": 1}
        return self._request_observation(
            provider="nominatim",
            capability="geocoding",
            url=f"{NOMINATIM_BASE}/search",
            params=params,
            cache_ttl=86_400,
            minimum_interval=1.05,
            license="OpenStreetMap data under ODbL",
            source_title="OpenStreetMap Nominatim geocoding",
            attribution="© OpenStreetMap contributors (ODbL)",
            result_transform=self._normalize_nominatim_search,
            rate_limit_message="Nominatim's public service permits at most one request per second.",
            headers={"User-Agent": TRAVEL_PROVIDER_USER_AGENT},
        )

    def reverse_geocode(self, latitude: float, longitude: float) -> ProviderObservation:
        self._validate_coordinates(latitude, longitude)
        params = {"lat": latitude, "lon": longitude, "format": "jsonv2", "addressdetails": 1}
        return self._request_observation(
            provider="nominatim",
            capability="reverse_geocoding",
            url=f"{NOMINATIM_BASE}/reverse",
            params=params,
            coordinates={"latitude": latitude, "longitude": longitude},
            cache_ttl=86_400,
            minimum_interval=1.05,
            license="OpenStreetMap data under ODbL",
            source_title="OpenStreetMap Nominatim reverse geocoding",
            attribution="© OpenStreetMap contributors (ODbL)",
            result_transform=self._normalize_nominatim_reverse,
            rate_limit_message="Nominatim's public service permits at most one request per second.",
            headers={"User-Agent": TRAVEL_PROVIDER_USER_AGENT},
        )

    def route(self, origin: tuple[float, float], destination: tuple[float, float]) -> ProviderObservation:
        self._validate_coordinates(*origin)
        self._validate_coordinates(*destination)
        coordinates = {
            "origin_latitude": origin[0],
            "origin_longitude": origin[1],
            "destination_latitude": destination[0],
            "destination_longitude": destination[1],
        }
        coordinate_path = f"{origin[1]},{origin[0]};{destination[1]},{destination[0]}"
        params = {"overview": "simplified", "geometries": "geojson", "steps": "false"}
        return self._request_observation(
            provider="osrm_demo",
            capability="driving_route",
            url=f"{OSRM_BASE}/route/v1/driving/{coordinate_path}",
            params=params,
            coordinates=coordinates,
            cache_ttl=3_600,
            minimum_interval=1.05,
            license="OpenStreetMap data under ODbL; OSRM software under BSD-2-Clause",
            source_title="OSRM driving route over OpenStreetMap data",
            attribution="© OpenStreetMap contributors (ODbL); routing by OSRM",
            result_transform=self._normalize_osrm_route,
            rate_limit_message="The public OSRM demo is limited to light use at no more than one request per second.",
        )

    def route_matrix(
        self, locations: list[tuple[str, float, float]]
    ) -> ProviderObservation:
        """Fetch one bounded OSRM driving duration/distance matrix for known cities."""
        if not 2 <= len(locations) <= 12:
            raise ValueError("route matrix must contain between 2 and 12 locations")
        city_ids = [city_id for city_id, _latitude, _longitude in locations]
        if len(set(city_ids)) != len(city_ids) or any(not city_id or len(city_id) > 64 for city_id in city_ids):
            raise ValueError("route matrix city IDs must be unique non-empty values")
        for _city_id, latitude, longitude in locations:
            self._validate_coordinates(latitude, longitude)
        coordinate_path = ";".join(
            f"{longitude},{latitude}" for _city_id, latitude, longitude in locations
        )
        params = {"annotations": "duration,distance"}
        return self._request_observation(
            provider="osrm_demo",
            capability="driving_route_matrix",
            url=f"{OSRM_BASE}/table/v1/driving/{coordinate_path}",
            params=params,
            cache_ttl=3_600,
            minimum_interval=1.05,
            license="OpenStreetMap data under ODbL; OSRM software under BSD-2-Clause",
            source_title="OSRM driving route matrix over OpenStreetMap data",
            attribution="© OpenStreetMap contributors (ODbL); routing by OSRM",
            result_transform=lambda payload: self._normalize_osrm_table(payload, city_ids),
            rate_limit_message="The public OSRM demo is limited to light use at no more than one request per second.",
        )

    def route_path(
        self, locations: list[tuple[str, float, float]]
    ) -> ProviderObservation:
        """Fetch one simplified road geometry for the solver-selected waypoint sequence."""
        if not 2 <= len(locations) <= 12:
            raise ValueError("route path must contain between 2 and 12 locations")
        city_ids = [city_id for city_id, _latitude, _longitude in locations]
        if any(not city_id or len(city_id) > 64 for city_id in city_ids):
            raise ValueError("route path city IDs must be non-empty values")
        for _city_id, latitude, longitude in locations:
            self._validate_coordinates(latitude, longitude)
        coordinate_path = ";".join(
            f"{longitude},{latitude}" for _city_id, latitude, longitude in locations
        )
        params = {"overview": "simplified", "geometries": "geojson", "steps": "false"}
        return self._request_observation(
            provider="osrm_demo",
            capability="selected_route_geometry",
            url=f"{OSRM_BASE}/route/v1/driving/{coordinate_path}",
            params=params,
            cache_ttl=3_600,
            minimum_interval=1.05,
            license="OpenStreetMap data under ODbL; OSRM software under BSD-2-Clause",
            source_title="OSRM road geometry for the selected itinerary path",
            attribution="© OpenStreetMap contributors (ODbL); routing by OSRM",
            result_transform=lambda payload: self._normalize_osrm_route_path(payload, city_ids),
            rate_limit_message="The public OSRM demo is limited to light use at no more than one request per second.",
        )

    def weather(self, latitude: float, longitude: float, forecast_days: int = 3) -> ProviderObservation:
        self._validate_coordinates(latitude, longitude)
        if not 1 <= forecast_days <= 16:
            raise ValueError("forecast_days must be between 1 and 16")
        params = {
            "latitude": latitude,
            "longitude": longitude,
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "forecast_days": forecast_days,
            "timezone": "auto",
            "temperature_unit": "celsius",
            "models": "best_match",
        }
        return self._request_observation(
            provider="open_meteo",
            capability="weather_forecast",
            url=f"{OPEN_METEO_BASE}/v1/forecast",
            params=params,
            coordinates={"latitude": latitude, "longitude": longitude},
            units={"temperature": "°C", "precipitation_probability": "%"},
            cache_ttl=900,
            minimum_interval=0.0,
            license="CC BY 4.0",
            source_title="Open-Meteo weather forecast",
            attribution="Weather data by Open-Meteo; underlying sources vary by forecast model.",
            result_transform=self._normalize_open_meteo,
            rate_limit_message="The free tier has provider-defined rate limits; VoyageMind caps this app to 100 requests per provider per day.",
        )

    def weather_matrix(
        self,
        locations: list[tuple[str, float, float]],
        forecast_days: int = 3,
    ) -> ProviderObservation:
        """Fetch local-time forecasts for a bounded set of reference cities in one request."""
        if not 1 <= len(locations) <= 11:
            raise ValueError("weather matrix must contain between 1 and 11 locations")
        city_ids = [city_id for city_id, _latitude, _longitude in locations]
        if len(set(city_ids)) != len(city_ids) or any(not city_id or len(city_id) > 64 for city_id in city_ids):
            raise ValueError("weather matrix city IDs must be unique non-empty values")
        if not 1 <= forecast_days <= 16:
            raise ValueError("forecast_days must be between 1 and 16")
        for _city_id, latitude, longitude in locations:
            self._validate_coordinates(latitude, longitude)
        params = {
            "latitude": ",".join(str(latitude) for _city_id, latitude, _longitude in locations),
            "longitude": ",".join(str(longitude) for _city_id, _latitude, longitude in locations),
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "forecast_days": forecast_days,
            "timezone": "auto",
            "temperature_unit": "celsius",
            "models": "best_match",
        }
        return self._request_observation(
            provider="open_meteo",
            capability="weather_forecast_matrix",
            url=f"{OPEN_METEO_BASE}/v1/forecast",
            params=params,
            cache_ttl=900,
            minimum_interval=0.0,
            license="CC BY 4.0",
            source_title="Open-Meteo local-time city weather forecast matrix",
            attribution="Weather data by Open-Meteo; underlying sources vary by forecast model.",
            result_transform=lambda payload: self._normalize_open_meteo_matrix(payload, city_ids),
            rate_limit_message="The free tier has provider-defined rate limits; VoyageMind caps this app to 100 requests per provider per day.",
        )

    def _request_observation(
        self,
        *,
        provider: str,
        capability: str,
        url: str,
        params: dict[str, Any],
        cache_ttl: int,
        minimum_interval: float,
        license: str,
        source_title: str,
        attribution: str,
        result_transform: Callable[[Any], Any],
        rate_limit_message: str,
        coordinates: dict[str, float] | None = None,
        units: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> ProviderObservation:
        now = self._now()
        cache_key = hashlib.sha256(
            json.dumps({"provider": provider, "url": url, "params": params}, sort_keys=True).encode()
        ).hexdigest()
        if self.config.data_mode != "LIVE_READ_ONLY_DATA" or not self.config.live_data_enabled:
            return ProviderObservation(
                provider=provider,
                capability=capability,
                availability="DISABLED",
                data_mode=self.config.data_mode,
                requested_at=now,
                request_parameters=params,
                coordinates=coordinates,
                units=units or {},
                source_uri=url.split("?", maxsplit=1)[0],
                source_title=source_title,
                license=license,
                attribution=attribution,
                cache_ttl_seconds=cache_ttl,
                freshness="UNKNOWN",
                error=ProviderError(
                    code="live_provider_disabled",
                    message="Live providers require DATA_MODE=LIVE_READ_ONLY_DATA and LIVE_DATA_ENABLED=true.",
                ),
                limitations=[rate_limit_message],
            )

        with self._cache_lock:
            entry = self._cache.get(cache_key)
            if entry and now - entry.stored_at <= timedelta(seconds=cache_ttl):
                age = max(0, int((now - entry.stored_at).total_seconds()))
                return ProviderObservation(
                    provider=provider,
                    capability=capability,
                    availability="AVAILABLE",
                    data_mode="LIVE_READ_ONLY_DATA",
                    requested_at=now,
                    retrieved_at=entry.stored_at,
                    request_parameters=params,
                    coordinates=coordinates,
                    units=units or {},
                    source_uri=url.split("?", maxsplit=1)[0],
                    source_title=source_title,
                    license=license,
                    attribution=attribution,
                    cache_ttl_seconds=cache_ttl,
                    cache_hit=True,
                    cache_age_seconds=age,
                    freshness="CACHED_FRESH",
                    data=entry.data,
                    limitations=[rate_limit_message],
                )

        try:
            self._limiter.acquire(provider, minimum_interval, daily_cap=100)
            response = self._client.get(url, params=params, headers=headers)
            if response.status_code != 200:
                return self._failure(
                    provider,
                    capability,
                    params,
                    coordinates,
                    units,
                    url,
                    source_title,
                    license,
                    attribution,
                    cache_ttl,
                    ProviderError(
                        code=f"http_{response.status_code}",
                        message="The read-only provider returned a non-success status.",
                        retryable=response.status_code in {429, 500, 502, 503, 504},
                    ),
                    rate_limit_message,
                )
            if len(response.content) > 2_000_000:
                raise ValueError("provider_response_too_large")
            parsed = result_transform(response.json())
        except _CallBudgetExceeded:
            error = ProviderError(code="daily_call_cap", message="VoyageMind's daily cap for this public provider was reached.")
        except _RateLimitUnavailable:
            error = ProviderError(code="provider_pacing_unavailable", message="The read-only provider could not be called within its shared pacing limit.", retryable=True)
        except httpx.TimeoutException:
            error = ProviderError(code="provider_timeout", message="The provider did not respond before the configured timeout.", retryable=True)
        except httpx.HTTPError:
            error = ProviderError(code="provider_network_error", message="The provider request failed before a usable response was received.", retryable=True)
        except (ValueError, TypeError, KeyError, IndexError, OverflowError, json.JSONDecodeError):
            error = ProviderError(code="invalid_provider_response", message="The provider response did not match the expected schema.", retryable=False)
        else:
            retrieved = self._now()
            with self._cache_lock:
                self._cache[cache_key] = CacheEntry(stored_at=retrieved, data=parsed)
            return ProviderObservation(
                provider=provider,
                capability=capability,
                availability="AVAILABLE",
                data_mode="LIVE_READ_ONLY_DATA",
                requested_at=now,
                retrieved_at=retrieved,
                request_parameters=params,
                coordinates=coordinates,
                units=units or {},
                source_uri=url.split("?", maxsplit=1)[0],
                source_title=source_title,
                license=license,
                attribution=attribution,
                cache_ttl_seconds=cache_ttl,
                freshness="FRESH",
                forecast_window=self._forecast_window(parsed) if capability == "weather_forecast" else None,
                data=parsed,
                limitations=[rate_limit_message, "External observations enter planning only when the user opts in and the values pass freshness checks."],
            )
        return self._failure(
            provider,
            capability,
            params,
            coordinates,
            units,
            url,
            source_title,
            license,
            attribution,
            cache_ttl,
            error,
            rate_limit_message,
        )

    def _failure(
        self,
        provider: str,
        capability: str,
        params: dict[str, Any],
        coordinates: dict[str, float] | None,
        units: dict[str, str] | None,
        url: str,
        source_title: str,
        license: str,
        attribution: str,
        cache_ttl: int,
        error: ProviderError,
        limitation: str,
    ) -> ProviderObservation:
        return ProviderObservation(
            provider=provider,
            capability=capability,
            availability="UNAVAILABLE",
            data_mode="LIVE_READ_ONLY_DATA",
            requested_at=self._now(),
            request_parameters=params,
            coordinates=coordinates,
            units=units or {},
            source_uri=url.split("?", maxsplit=1)[0],
            source_title=source_title,
            license=license,
            attribution=attribution,
            cache_ttl_seconds=cache_ttl,
            freshness="UNKNOWN",
            error=error,
            limitations=[limitation],
        )

    @staticmethod
    def _normalize_nominatim_search(payload: Any) -> list[dict[str, Any]]:
        if not isinstance(payload, list):
            raise ValueError("invalid_provider_response")
        return [
            {
                "place_id": str(row["place_id"]),
                "name": str(row.get("name") or row.get("display_name", ""))[:180],
                "display_name": str(row.get("display_name", ""))[:500],
                "latitude": float(row["lat"]),
                "longitude": float(row["lon"]),
                "osm_type": str(row.get("osm_type", "")),
                "osm_id": int(row["osm_id"]) if row.get("osm_id") is not None else None,
                "category": str(row.get("category", "")),
                "type": str(row.get("type", "")),
            }
            for row in payload[:5]
            if isinstance(row, dict) and row.get("lat") is not None and row.get("lon") is not None
        ]

    @staticmethod
    def _normalize_nominatim_reverse(payload: Any) -> dict[str, Any]:
        if not isinstance(payload, dict) or payload.get("lat") is None or payload.get("lon") is None:
            raise ValueError("invalid_provider_response")
        return {
            "name": str(payload.get("name") or payload.get("display_name", ""))[:180],
            "display_name": str(payload.get("display_name", ""))[:500],
            "latitude": float(payload["lat"]),
            "longitude": float(payload["lon"]),
            "osm_type": str(payload.get("osm_type", "")),
            "osm_id": int(payload["osm_id"]) if payload.get("osm_id") is not None else None,
            "category": str(payload.get("category", "")),
            "type": str(payload.get("type", "")),
        }

    @staticmethod
    def _normalize_osrm_route(payload: Any) -> dict[str, Any]:
        if not isinstance(payload, dict) or payload.get("code") != "Ok":
            raise ValueError("invalid_provider_response")
        routes = payload.get("routes")
        if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
            raise ValueError("invalid_provider_response")
        route = routes[0]
        geometry = route.get("geometry")
        if not isinstance(geometry, dict) or geometry.get("type") != "LineString":
            raise ValueError("invalid_provider_response")
        coordinates = geometry.get("coordinates")
        if not isinstance(coordinates, list) or len(coordinates) < 2:
            raise ValueError("invalid_provider_response")
        distance = route.get("distance")
        duration = route.get("duration")
        if (
            not isinstance(distance, (int, float))
            or isinstance(distance, bool)
            or not math.isfinite(float(distance))
            or distance < 0
            or not isinstance(duration, (int, float))
            or isinstance(duration, bool)
            or not math.isfinite(float(duration))
            or duration < 0
        ):
            raise ValueError("invalid_provider_response")
        normalized_coordinates: list[list[float]] = []
        for point in coordinates:
            if not isinstance(point, list) or len(point) < 2:
                raise ValueError("invalid_provider_response")
            longitude, latitude = point[0], point[1]
            if (
                not isinstance(longitude, (int, float))
                or isinstance(longitude, bool)
                or not math.isfinite(float(longitude))
                or not -180 <= longitude <= 180
                or not isinstance(latitude, (int, float))
                or isinstance(latitude, bool)
                or not math.isfinite(float(latitude))
                or not -90 <= latitude <= 90
            ):
                raise ValueError("invalid_provider_response")
            normalized_coordinates.append([float(longitude), float(latitude)])
        geometry_truncated = len(coordinates) > 1500
        return {
            "distance_m": round(float(distance)),
            "duration_seconds": round(float(duration)),
            "geometry": (
                None
                if geometry_truncated
                else {"type": "LineString", "coordinates": normalized_coordinates}
            ),
            "geometry_truncated": geometry_truncated,
            "geometry_status": "OMITTED_RESPONSE_POINT_LIMIT" if geometry_truncated else "COMPLETE",
            "geometry_notice": (
                "Provider returned a route, but its detailed geometry was omitted to bound the response; use only the routed distance and duration."
                if geometry_truncated
                else "Simplified road geometry returned by OSRM."
            ),
            "route_type": "REAL_ROUTE_DISTANCE_TIME_ONLY" if geometry_truncated else "REAL_ROUTED_GEOMETRY",
        }

    @staticmethod
    def _normalize_osrm_table(payload: Any, city_ids: list[str]) -> dict[str, Any]:
        if not isinstance(payload, dict) or payload.get("code") != "Ok":
            raise ValueError("invalid_provider_response")
        durations = payload.get("durations")
        distances = payload.get("distances")
        count = len(city_ids)
        if not isinstance(durations, list) or not isinstance(distances, list):
            raise ValueError("invalid_provider_response")
        if len(durations) != count or len(distances) != count:
            raise ValueError("invalid_provider_response")

        def normalize_matrix(values: list[Any]) -> list[list[int | None]]:
            normalized: list[list[int | None]] = []
            for row in values:
                if not isinstance(row, list) or len(row) != count:
                    raise ValueError("invalid_provider_response")
                normalized_row: list[int | None] = []
                for value in row:
                    if value is None:
                        normalized_row.append(None)
                    elif (
                        isinstance(value, (int, float))
                        and not isinstance(value, bool)
                        and math.isfinite(float(value))
                        and value >= 0
                    ):
                        normalized_row.append(round(value))
                    else:
                        raise ValueError("invalid_provider_response")
                normalized.append(normalized_row)
            return normalized

        duration_matrix = normalize_matrix(durations)
        distance_matrix = normalize_matrix(distances)
        unreachable = [
            {"origin": city_ids[i], "destination": city_ids[j]}
            for i in range(count)
            for j in range(count)
            if i != j and (duration_matrix[i][j] is None or distance_matrix[i][j] is None)
        ]
        return {
            "city_ids": city_ids,
            "durations_seconds": duration_matrix,
            "distances_m": distance_matrix,
            "unreachable_pairs": unreachable,
        }

    @classmethod
    def _normalize_osrm_route_path(
        cls, payload: Any, city_ids: list[str]
    ) -> dict[str, Any]:
        if not isinstance(payload, dict) or payload.get("code") != "Ok":
            raise ValueError("invalid_provider_response")
        routes = payload.get("routes")
        if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
            raise ValueError("invalid_provider_response")
        route = routes[0]
        legs = route.get("legs")
        if not isinstance(legs, list) or len(legs) != len(city_ids) - 1:
            raise ValueError("invalid_provider_response")
        normalized_legs = []
        for leg in legs:
            if not isinstance(leg, dict):
                raise ValueError("invalid_provider_response")
            distance = leg.get("distance")
            duration = leg.get("duration")
            if (
                not isinstance(distance, (int, float))
                or isinstance(distance, bool)
                or not math.isfinite(float(distance))
                or not isinstance(duration, (int, float))
                or isinstance(duration, bool)
                or not math.isfinite(float(duration))
                or distance < 0
                or duration < 0
            ):
                raise ValueError("invalid_provider_response")
            normalized_legs.append(
                {"distance_m": round(distance), "duration_seconds": round(duration)}
            )
        normalized = cls._normalize_osrm_route(payload)
        return {
            "city_ids": city_ids,
            "distance_m": normalized["distance_m"],
            "duration_seconds": normalized["duration_seconds"],
            "geometry": normalized["geometry"],
            "geometry_status": normalized["geometry_status"],
            "geometry_notice": normalized["geometry_notice"],
            "legs": normalized_legs,
        }

    @staticmethod
    def _normalize_open_meteo(payload: Any) -> dict[str, Any]:
        if not isinstance(payload, dict) or not isinstance(payload.get("daily"), dict):
            raise ValueError("invalid_provider_response")
        daily = payload["daily"]
        dates = daily.get("time")
        if not isinstance(dates, list):
            raise ValueError("invalid_provider_response")
        fields = (
            "weather_code",
            "temperature_2m_max",
            "temperature_2m_min",
            "precipitation_probability_max",
        )
        rows = []
        for index, forecast_date in enumerate(dates):
            if not isinstance(forecast_date, str):
                raise ValueError("invalid_provider_response")
            row: dict[str, Any] = {"date": str(forecast_date)}
            for field in fields:
                values = daily.get(field)
                value = values[index] if isinstance(values, list) and index < len(values) else None
                if value is not None:
                    if field == "weather_code":
                        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                            raise ValueError("invalid_provider_response")
                    elif (
                        not isinstance(value, (int, float))
                        or isinstance(value, bool)
                        or not math.isfinite(float(value))
                    ):
                        raise ValueError("invalid_provider_response")
                    if field == "precipitation_probability_max" and not 0 <= value <= 100:
                        raise ValueError("invalid_provider_response")
                row[field] = value
            rows.append(row)
        latitude = payload.get("latitude")
        longitude = payload.get("longitude")
        if (
            not isinstance(latitude, (int, float))
            or isinstance(latitude, bool)
            or not math.isfinite(float(latitude))
            or not -90 <= latitude <= 90
            or not isinstance(longitude, (int, float))
            or isinstance(longitude, bool)
            or not math.isfinite(float(longitude))
            or not -180 <= longitude <= 180
            or not isinstance(payload.get("timezone"), str)
            or not payload["timezone"]
        ):
            raise ValueError("invalid_provider_response")
        return {
            "latitude": float(latitude),
            "longitude": float(longitude),
            "timezone": payload["timezone"],
            "elevation_m": float(payload["elevation"]) if payload.get("elevation") is not None else None,
            "daily": rows,
            "forecast_window_start": rows[0]["date"] if rows else None,
            "forecast_window_end": rows[-1]["date"] if rows else None,
        }

    @classmethod
    def _normalize_open_meteo_matrix(
        cls, payload: Any, city_ids: list[str]
    ) -> dict[str, Any]:
        if len(city_ids) == 1 and isinstance(payload, dict):
            payloads = [payload]
        elif isinstance(payload, list):
            payloads = payload
        else:
            raise ValueError("invalid_provider_response")
        if len(payloads) != len(city_ids):
            raise ValueError("invalid_provider_response")
        return {
            "city_forecasts": [
                {"city_id": city_id, "forecast": cls._normalize_open_meteo(item)}
                for city_id, item in zip(city_ids, payloads, strict=True)
            ]
        }

    @staticmethod
    def _forecast_window(data: Any) -> dict[str, str] | None:
        if not isinstance(data, dict) or not data.get("forecast_window_start") or not data.get("forecast_window_end"):
            return None
        return {"start": data["forecast_window_start"], "end": data["forecast_window_end"]}

    @staticmethod
    def _validate_coordinates(latitude: float, longitude: float) -> None:
        if not (-90 <= latitude <= 90) or not (-180 <= longitude <= 180):
            raise ValueError("coordinates must be valid WGS84 latitude and longitude")


@lru_cache(maxsize=1)
def get_travel_providers() -> TravelProviderRegistry:
    return TravelProviderRegistry(limiter=_DatabaseRateLimiter())


def close_travel_providers() -> None:
    registry = get_travel_providers()
    get_travel_providers.cache_clear()
    registry.close()
