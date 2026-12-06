from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any

from app.config.settings import Settings
from app.tools.providers import TravelProviderRegistry

# Public reference coordinates already carried by the project under Wikidata CC0 provenance.
AUCKLAND = (-36.849166666, 174.765277777)
ROTORUA = (-38.137777777, 176.251388888)


def _compact_observation(capability: str, observation: dict[str, Any]) -> dict[str, Any]:
    data = observation.get("data")
    if capability == "driving_route" and isinstance(data, dict):
        geometry = data.get("geometry")
        point_count = (
            len(geometry.get("coordinates", []))
            if isinstance(geometry, dict) and isinstance(geometry.get("coordinates"), list)
            else 0
        )
        data = {
            key: data.get(key)
            for key in (
                "distance_m",
                "duration_seconds",
                "route_type",
                "geometry_status",
                "geometry_truncated",
                "geometry_notice",
            )
        }
        data["geometry_point_count_returned"] = point_count
    return {**observation, "data": data}


def run() -> dict[str, Any]:
    registry = TravelProviderRegistry(
        Settings(data_mode="LIVE_READ_ONLY_DATA", live_data_enabled=True)
    )
    try:
        observations = []
        for capability, operation in (
            ("geocoding", lambda: registry.geocode("Auckland, New Zealand", max_results=1)),
            ("driving_route", lambda: registry.route(AUCKLAND, ROTORUA)),
            ("weather_forecast", lambda: registry.weather(AUCKLAND[0], AUCKLAND[1], forecast_days=2)),
        ):
            started = perf_counter()
            result = operation()
            observations.append(
                {
                    "capability": capability,
                    "latency_ms": round((perf_counter() - started) * 1000, 2),
                    "observation": _compact_observation(
                        capability, result.model_dump(mode="json")
                    ),
                }
            )
        return {
            "schema_version": "voyagemind.live-provider-smoke.v1",
            "executed_at": datetime.now(timezone.utc).isoformat(),
            "model_mode": "FIXTURE_MODEL",
            "data_mode": "LIVE_READ_ONLY_DATA",
            "cost": "NZD 0 / USD 0; public no-auth read-only endpoints, no paid provider",
            "persisted_to_application_database": False,
            "notes": [
                "One public request per provider; no personal or confidential location was sent.",
                "Route endpoints use the existing Wikidata CC0 city reference coordinates.",
                "The smoke does not validate uptime, legal advice, commercial deployment rights, or forecast accuracy.",
            ],
            "observations": observations,
            "all_available": all(
                entry["observation"]["availability"] == "AVAILABLE" for entry in observations
            ),
        }
    finally:
        registry.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Make three bounded public read-only travel-provider requests.")
    parser.add_argument(
        "--acknowledge-public-requests",
        action="store_true",
        help="Required to send one fixed public-place request to each documented provider.",
    )
    parser.add_argument("--output", type=Path, help="Optional UTF-8 JSON evidence path.")
    args = parser.parse_args()
    if not args.acknowledge_public_requests:
        parser.error("add --acknowledge-public-requests to make the outbound requests")
    result = run()
    serialized = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(f"{serialized}\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
