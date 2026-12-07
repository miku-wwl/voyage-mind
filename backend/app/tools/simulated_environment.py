from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Literal, TypedDict

from app.domain.schemas import Place, RouteOption, SourceReference

RETRIEVED_AT = datetime(2026, 12, 6, tzinfo=timezone.utc)
WIKIDATA_BASE = "https://www.wikidata.org/entity/"
WIKIDATA_QUERY = "https://query.wikidata.org/sparql"
LICENSE = "CC0 1.0 (Wikidata); simulation values are synthetic"

# City reference coordinates were returned by one focused Wikidata Query Service
# request. The coordinates identify city or landmark reference points, not road routes.
class CityPoint(TypedDict):
    name: str
    aliases: list[str]
    lat: float
    lon: float
    qid: str
    island: Literal["north", "south"]


CITY_POINTS: dict[str, CityPoint] = {
    "auckland": {"name": "Auckland", "aliases": ["auckland"], "lat": -36.849166666, "lon": 174.765277777, "qid": "Q37100", "island": "north"},
    "rotorua": {"name": "Rotorua", "aliases": ["rotorua"], "lat": -38.137777777, "lon": 176.251388888, "qid": "Q208948", "island": "north"},
    "taupo": {"name": "Taupō", "aliases": ["taupo", "taupō"], "lat": -38.69, "lon": 176.08, "qid": "Q2397257", "island": "north"},
    "wellington": {"name": "Wellington", "aliases": ["wellington"], "lat": -41.288888888, "lon": 174.777222222, "qid": "Q23661", "island": "north"},
    "christchurch": {"name": "Christchurch", "aliases": ["christchurch"], "lat": -43.531111111, "lon": 172.636111111, "qid": "Q79990", "island": "south"},
    "queenstown": {"name": "Queenstown", "aliases": ["queenstown"], "lat": -45.031111111, "lon": 168.6625, "qid": "Q613602", "island": "south"},
    "wanaka": {"name": "Wānaka", "aliases": ["wanaka", "wānaka"], "lat": -44.708056, "lon": 169.123889, "qid": "Q930344", "island": "south"},
    "lake-tekapo": {"name": "Lake Tekapo", "aliases": ["lake tekapo", "tekapo"], "lat": -43.9, "lon": 170.525, "qid": "Q1194022", "island": "south"},
    "te-anau": {"name": "Te Anau", "aliases": ["te anau"], "lat": -45.414116111, "lon": 167.717178055, "qid": "Q1154973", "island": "south"},
    "milford-sound": {"name": "Milford Sound", "aliases": ["milford sound", "milford"], "lat": -44.673, "lon": 167.925, "qid": "Q32277796", "island": "south"},
    "dunedin": {"name": "Dunedin", "aliases": ["dunedin"], "lat": -45.874166666, "lon": 170.503611111, "qid": "Q133073", "island": "south"},
}


def normalize_city(value: str) -> tuple[str, CityPoint]:
    cleaned = value.casefold().replace("ō", "o").replace("ā", "a").strip()
    cleaned = cleaned.split("(", maxsplit=1)[0].strip()
    for key, city in CITY_POINTS.items():
        if cleaned in {key, key.replace("-", " ")} or any(
            cleaned == alias.replace("ō", "o").replace("ā", "a")
            for alias in city["aliases"]
        ):
            return key, city
    raise ValueError(f"Unknown reference destination: {value}")


def city_place(key: str, city: CityPoint | None = None) -> Place:
    city = city or CITY_POINTS[key]
    qid = city["qid"]
    return Place(
        id=key,
        name=city["name"],
        city=city["name"],
        category="city_reference_point",
        latitude=city["lat"],
        longitude=city["lon"],
        data_mode="STATIC_REFERENCE_DATA",
        source=SourceReference(
            uri=f"{WIKIDATA_BASE}{qid}",
            title=f"Wikidata place entity {qid}",
            license="CC0 1.0",
            retrieved_at=RETRIEVED_AT,
        ),
        tags=["New Zealand", "reference coordinate"],
    )


def search_destinations(query: str, max_results: int = 11) -> list[dict]:
    q = query.casefold().replace("ō", "o").replace("ā", "a").strip()
    selected = []
    island_filter = "south" if "south island" in q else "north" if "north island" in q else None
    for key, city in CITY_POINTS.items():
        if island_filter and city["island"] != island_filter:
            continue
        if not q or q in {"new zealand", "nz", "south island", "north island"} or any(
            q in alias.replace("ō", "o").replace("ā", "a") for alias in city["aliases"]
        ):
            selected.append(city_place(key, city).model_dump(mode="json"))
    return selected[: max(1, min(max_results, 11))]


def get_place_details(place_id: str) -> dict:
    key, city = normalize_city(place_id)
    return city_place(key, city).model_dump(mode="json")


def route_options(origin: str, destination: str, transportation: str = "driving") -> dict:
    origin_key, origin_city = normalize_city(origin)
    destination_key, destination_city = normalize_city(destination)
    radius_m = 6_371_000
    lat1, lat2 = math.radians(origin_city["lat"]), math.radians(destination_city["lat"])
    dlat = lat2 - lat1
    dlon = math.radians(destination_city["lon"] - origin_city["lon"])
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    straight_line_m = int(2 * radius_m * math.asin(math.sqrt(a)))
    if transportation == "flight":
        distance_m = straight_line_m
        duration_minutes = 90 + int(straight_line_m / 20_000)
        cost_minor = 18_000 + int(straight_line_m * 0.055)
    else:
        distance_m = int(straight_line_m * 1.38)
        duration_minutes = max(10, int(distance_m / 1000 / 72 * 60))
        cost_minor = int(distance_m / 1000 * 34)
    geometry = {
        "type": "Feature",
        "properties": {
            "route_type": "STRAIGHT_LINE_ILLUSTRATION",
            "data_mode": "SIMULATED_DATA",
            "origin": origin_city["name"],
            "destination": destination_city["name"],
            "notice": "Illustrative line only; not a routed road geometry.",
        },
        "geometry": {
            "type": "LineString",
            "coordinates": [
                [origin_city["lon"], origin_city["lat"]],
                [destination_city["lon"], destination_city["lat"]],
            ],
        },
    }
    return RouteOption(
        origin=origin_city["name"],
        destination=destination_city["name"],
        distance_m=distance_m,
        duration_minutes=duration_minutes,
        estimated_cost_minor=cost_minor,
        route_type="STRAIGHT_LINE_ILLUSTRATION",
        geometry=geometry,
        data_mode="SIMULATED_DATA",
        availability_status="UNVERIFIED",
        source=SourceReference(
            uri=f"{WIKIDATA_BASE}{origin_city['qid']} and {WIKIDATA_BASE}{destination_city['qid']}",
            title="Simulated travel estimate derived from reference coordinates",
            license=LICENSE,
            retrieved_at=RETRIEVED_AT,
        ),
    ).model_dump(mode="json")


def simulated_accommodation(destination: str, nights: int, travellers: int) -> list[dict]:
    _, city = normalize_city(destination)
    # Clearly synthetic test fixtures, with no real inventory claim.
    cost_per_room_minor = 15_000 + (len(city["name"]) % 5) * 2_000
    rooms = max(1, math.ceil(travellers / 2))
    nightly_cost_minor = cost_per_room_minor * rooms
    return [
        {
            "id": f"simulated-stay-{destination.casefold().replace(' ', '-')}-1",
            "name": "Synthetic central stay option A",
            "city": city["name"],
            "nightly_cost_minor": nightly_cost_minor,
            "cost_per_room_minor": cost_per_room_minor,
            "rooms": rooms,
            "total_cost_minor": nightly_cost_minor * nights,
            "nights": nights,
            "travellers": travellers,
            "availability": "SIMULATED_ONLY",
            "data_mode": "SIMULATED_DATA",
            "source": {
                "uri": "local://voyagemind/simulated-environment/v1",
                "title": "VoyageMind synthetic accommodation fixture",
                "license": "Project-authored synthetic data",
                "retrieved_at": RETRIEVED_AT.isoformat(),
            },
        }
    ]


def simulated_flight(origin: str, destination: str) -> dict:
    route = route_options(origin, destination, transportation="flight")
    return {
        "id": f"sim-flight-{origin.casefold()}-{destination.casefold()}",
        "origin": route["origin"],
        "destination": route["destination"],
        "estimated_duration_minutes": route["duration_minutes"],
        "estimated_cost_minor": route["estimated_cost_minor"],
        "availability": "SIMULATED_ONLY",
        "data_mode": "SIMULATED_DATA",
        "source": {
            "uri": "local://voyagemind/simulated-environment/v1",
            "title": "VoyageMind synthetic flight fixture",
            "license": "Project-authored synthetic data",
            "retrieved_at": RETRIEVED_AT.isoformat(),
        },
    }
