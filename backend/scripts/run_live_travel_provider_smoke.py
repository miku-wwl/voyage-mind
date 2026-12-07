from __future__ import annotations

import argparse
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.config.settings import Settings
from app.domain.schemas import TripRequest
from app.planning.live_observations import collect_live_planning_observations
from app.tools.providers import TravelProviderRegistry


def _source_sha() -> str:
    dirty = subprocess.run(
        ["git", "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if dirty:
        raise RuntimeError("Commit the source tree before recording a live travel smoke.")
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()


def run_smoke(output_path: Path) -> dict[str, Any]:
    source_sha = _source_sha()
    now = datetime.now(timezone.utc)
    start_date = now.date() + timedelta(days=2)
    request = TripRequest(
        goal="One low-volume public route and forecast integration check; no booking or payment.",
        origin="Auckland",
        destination="Rotorua",
        start_date=start_date,
        end_date=start_date + timedelta(days=1),
        transportation="driving",
        include_live_observations=True,
    )
    provider_settings = Settings(
        _env_file=None,
        model_mode="FIXTURE_MODEL",
        data_mode="LIVE_READ_ONLY_DATA",
        live_data_enabled=True,
        live_provider_timeout_seconds=20,
    )
    registry = TravelProviderRegistry(config=provider_settings)
    try:
        observations = collect_live_planning_observations(
            request,
            registry=registry,
            now=now,
        )
    finally:
        registry.close()

    artifact: dict[str, Any] = {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_git_sha": source_sha,
        "purpose": "single low-volume, read-only route/weather integration smoke",
        "trip": {
            "origin": request.origin,
            "destination": request.destination,
            "start_date": request.start_date.isoformat(),
            "end_date": request.end_date.isoformat(),
        },
        "model_calls": 0,
        "paid_calls": 0,
        "bookings_or_payments": 0,
        "solver_effect": "ADVISORY_ONLY",
        "observations": [item.model_dump(mode="json") for item in observations],
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(artifact, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return artifact


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Record one opt-in OSRM and Open-Meteo advisory integration smoke."
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Make one read-only request to each configured public travel provider.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(
            "../research/results/v1.1.0/closure-2026-12-08/LIVE_TRAVEL_PROVIDER_SMOKE.json"
        ),
    )
    args = parser.parse_args()
    if not args.execute:
        print(
            json.dumps(
                {
                    "status": "NOT_EXECUTED",
                    "providers": ["OSRM public demo server", "Open-Meteo free API"],
                    "requests_if_executed": 2,
                    "model_calls": 0,
                    "paid_calls": 0,
                    "runner": "--execute is required; no network request was made.",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    result = run_smoke(args.output)
    summary = [
        {
            "purpose": item["purpose"],
            "status": item["status"],
            "provider": (item.get("observation") or {}).get("provider"),
            "freshness": (item.get("observation") or {}).get("freshness"),
            "retrieved_at": (item.get("observation") or {}).get("retrieved_at"),
            "solver_effect": item["solver_effect"],
        }
        for item in result["observations"]
    ]
    print(
        json.dumps(
            {"source_git_sha": result["source_git_sha"], "observations": summary, "evidence": str(args.output)},
            ensure_ascii=False,
            indent=2,
        )
    )
    if len(summary) != 2 or any(item["status"] != "succeeded" for item in summary):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
