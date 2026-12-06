from __future__ import annotations

import json
from typing import Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from app.tools import simulated_environment as env


class DestinationArgs(BaseModel):
    query: str = Field(min_length=1, max_length=100)
    max_results: int = Field(default=11, ge=1, le=11)


class PlaceArgs(BaseModel):
    city: str = Field(min_length=1, max_length=100)


class PlaceDetailsArgs(BaseModel):
    place_id: str = Field(min_length=1, max_length=100)


class RouteArgs(BaseModel):
    origin: str = Field(min_length=1, max_length=100)
    destination: str = Field(min_length=1, max_length=100)
    transportation: Literal["driving", "public_transit", "flight", "mixed"] = "driving"


class AccommodationArgs(BaseModel):
    destination: str = Field(min_length=1, max_length=100)
    nights: int = Field(ge=0, le=30)
    travellers: int = Field(ge=1, le=12)


class FlightArgs(BaseModel):
    origin: str = Field(min_length=1, max_length=100)
    destination: str = Field(min_length=1, max_length=100)


@tool("search_destinations", args_schema=DestinationArgs)
def search_destinations(query: str, max_results: int = 11) -> str:
    """Search the bounded New Zealand reference destination catalog."""
    return json.dumps(env.search_destinations(query, max_results), ensure_ascii=False)


@tool("search_places", args_schema=PlaceArgs)
def search_places(city: str) -> str:
    """Return the verified city reference point; it is not a venue listing."""
    return json.dumps([env.get_place_details(city)], ensure_ascii=False)


@tool("get_place_details", args_schema=PlaceDetailsArgs)
def get_place_details(place_id: str) -> str:
    """Get coordinates and CC0 Wikidata provenance for one reference place."""
    return json.dumps(env.get_place_details(place_id), ensure_ascii=False)


@tool("get_route_options", args_schema=RouteArgs)
def get_route_options(
    origin: str,
    destination: str,
    transportation: Literal["driving", "public_transit", "flight", "mixed"] = "driving",
) -> str:
    """Calculate a deterministic route illustration and simulated cost estimate."""
    mode = "flight" if transportation == "flight" else "driving"
    return json.dumps(env.route_options(origin, destination, mode), ensure_ascii=False)


@tool("search_accommodation", args_schema=AccommodationArgs)
def search_accommodation(destination: str, nights: int, travellers: int) -> str:
    """Return synthetic accommodation fixtures; no real inventory is queried."""
    return json.dumps(env.simulated_accommodation(destination, nights, travellers), ensure_ascii=False)


@tool("search_flights", args_schema=FlightArgs)
def search_flights(origin: str, destination: str) -> str:
    """Return a synthetic flight estimate; it is not bookable inventory."""
    return json.dumps([env.simulated_flight(origin, destination)], ensure_ascii=False)


AVAILABLE_TOOLS = [
    search_destinations,
    search_places,
    get_place_details,
    get_route_options,
    search_accommodation,
    search_flights,
]
TOOL_REGISTRY = {tool.name: tool for tool in AVAILABLE_TOOLS}
TOOL_DATA_MODES = {
    "search_destinations": "STATIC_REFERENCE_DATA",
    "search_places": "STATIC_REFERENCE_DATA",
    "get_place_details": "STATIC_REFERENCE_DATA",
    "get_route_options": "SIMULATED_DATA",
    "search_accommodation": "SIMULATED_DATA",
    "search_flights": "SIMULATED_DATA",
}
