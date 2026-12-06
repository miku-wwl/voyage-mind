from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from app.domain.schemas import TripRequest
from app.tools.simulated_environment import (
    get_place_details,
    route_options,
    search_destinations,
    simulated_accommodation,
)


def test_trip_request_uses_integer_minor_units_and_inclusive_days() -> None:
    request = TripRequest(
        goal="Plan a short trip to Rotorua.",
        origin="Auckland",
        destination="Rotorua",
        start_date=date(2027, 1, 10),
        end_date=date(2027, 1, 12),
        budget_total_minor=90_000,
    )

    assert request.days == 3
    assert request.budget_total_minor == 90_000


def test_trip_request_rejects_invalid_date_window() -> None:
    with pytest.raises(ValidationError):
        TripRequest(
            goal="This trip has invalid dates.",
            start_date=date(2027, 1, 13),
            end_date=date(2027, 1, 12),
        )


def test_maori_aliases_resolve_to_static_cc0_place_provenance() -> None:
    place = get_place_details("Taupō")

    assert place["id"] == "taupo"
    assert place["name"] == "Taupō"
    assert place["source"]["license"] == "CC0 1.0"
    assert place["source"]["uri"].endswith("Q2397257")


def test_south_island_destination_query_returns_only_south_island_rows() -> None:
    places = search_destinations("South Island")

    assert places
    assert all(place["name"] not in {"Auckland", "Rotorua", "Wellington", "Taupō"} for place in places)


def test_route_geometry_is_explicitly_a_straight_line_illustration() -> None:
    route = route_options("Christchurch", "Lake Tekapo", "driving")

    assert route["availability_status"] == "UNVERIFIED"
    assert route["route_type"] == "STRAIGHT_LINE_ILLUSTRATION"
    assert route["geometry"]["properties"]["route_type"] == "STRAIGHT_LINE_ILLUSTRATION"
    assert "not a routed road geometry" in route["geometry"]["properties"]["notice"]


def test_synthetic_stay_accounts_for_party_room_count() -> None:
    one_room = simulated_accommodation("Queenstown", nights=2, travellers=2)[0]
    two_rooms = simulated_accommodation("Queenstown", nights=2, travellers=3)[0]

    assert one_room["rooms"] == 1
    assert two_rooms["rooms"] == 2
    assert two_rooms["total_cost_minor"] == two_rooms["nightly_cost_minor"] * 2
    assert two_rooms["data_mode"] == "SIMULATED_DATA"
