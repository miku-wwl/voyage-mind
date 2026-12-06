from __future__ import annotations

import pytest
from mcp import Client

from app.mcp_server import mcp


@pytest.mark.asyncio
async def test_mcp_discovery_exposes_bounded_read_only_travel_tools() -> None:
    async with Client(mcp, raise_exceptions=True) as client:
        listing = await client.list_tools()
        names = {tool.name for tool in listing.tools}
        assert names == {
            "search_reference_places",
            "get_simulated_route",
            "search_live_places",
            "get_live_route",
            "get_weather_information",
            "browse_simulated_travel_site",
        }
        by_name = {tool.name: tool for tool in listing.tools}
        assert by_name["get_weather_information"].input_schema["properties"]["forecast_days"]["maximum"] == 7
        assert by_name["search_live_places"].annotations.read_only_hint is True
        assert by_name["search_live_places"].annotations.open_world_hint is True
        assert all("book" not in name and "pay" not in name for name in names)


@pytest.mark.asyncio
async def test_mcp_tool_returns_structured_provenance_and_synthetic_label() -> None:
    async with Client(mcp, raise_exceptions=True) as client:
        place = await client.call_tool("search_reference_places", {"city": "Taupō"})
        route = await client.call_tool(
            "get_simulated_route", {"origin": "Auckland", "destination": "Rotorua"}
        )

    assert place.structured_content["data_mode"] == "STATIC_REFERENCE_DATA"
    assert place.structured_content["source"]["license"] == "CC0 1.0"
    assert route.structured_content["data_mode"] == "SIMULATED_DATA"
    assert route.structured_content["route_type"] == "STRAIGHT_LINE_ILLUSTRATION"
