from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.tools.browser_site import fixture_stays
from app.tools.providers import TravelProviderRegistry, get_travel_providers

router = APIRouter(prefix="/providers", tags=["read-only travel providers"])


class GeocodeRequest(BaseModel):
    query: str = Field(min_length=1, max_length=150)
    max_results: int = Field(default=5, ge=1, le=5)


class ReverseGeocodeRequest(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class RouteRequest(BaseModel):
    origin_latitude: float = Field(ge=-90, le=90)
    origin_longitude: float = Field(ge=-180, le=180)
    destination_latitude: float = Field(ge=-90, le=90)
    destination_longitude: float = Field(ge=-180, le=180)


class WeatherRequest(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    forecast_days: int = Field(default=3, ge=1, le=16)


@router.get("")
def list_providers(registry: TravelProviderRegistry = Depends(get_travel_providers)) -> dict[str, Any]:
    return registry.catalog()


@router.get("/simulated-stays")
def simulated_stays(
    destination: str = Query(min_length=1, max_length=100),
    nights: int = Query(ge=1, le=30),
) -> dict[str, Any]:
    return {
        "provider": "voyagemind_synthetic_fixture",
        "availability": "AVAILABLE",
        "data_mode": "SIMULATED_DATA",
        "data": fixture_stays(destination, nights),
        "source": "local://voyagemind/browser-fixture/v1",
    }


@router.post("/geocode")
def geocode(
    body: GeocodeRequest,
    registry: TravelProviderRegistry = Depends(get_travel_providers),
) -> dict[str, Any]:
    return registry.geocode(body.query, body.max_results).model_dump(mode="json")


@router.post("/reverse-geocode")
def reverse_geocode(
    body: ReverseGeocodeRequest,
    registry: TravelProviderRegistry = Depends(get_travel_providers),
) -> dict[str, Any]:
    return registry.reverse_geocode(body.latitude, body.longitude).model_dump(mode="json")


@router.post("/route")
def route(
    body: RouteRequest,
    registry: TravelProviderRegistry = Depends(get_travel_providers),
) -> dict[str, Any]:
    return registry.route(
        (body.origin_latitude, body.origin_longitude),
        (body.destination_latitude, body.destination_longitude),
    ).model_dump(mode="json")


@router.post("/weather")
def weather(
    body: WeatherRequest,
    registry: TravelProviderRegistry = Depends(get_travel_providers),
) -> dict[str, Any]:
    return registry.weather(body.latitude, body.longitude, body.forecast_days).model_dump(mode="json")
