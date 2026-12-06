from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any

from fastapi.testclient import TestClient

from app.main import app
from app.tools.browser_control import ControlledTravelBrowser
from app.tools.browser_site import LocalSimulatedTravelSite, fixture_stays


def _normalized(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            key: row[key]
            for key in (
                "id",
                "name",
                "city",
                "nightly_cost_minor",
                "total_cost_minor",
                "nights",
                "data_mode",
            )
        }
        for row in rows
    ]


def run() -> dict[str, Any]:
    destination = "Auckland"
    nights = 2
    with TestClient(app) as client:
        api_started = perf_counter()
        api_response = client.get(
            "/api/providers/simulated-stays", params={"destination": destination, "nights": nights}
        )
        api_latency_ms = round((perf_counter() - api_started) * 1000, 3)
    if api_response.status_code != 200:
        raise RuntimeError(f"Local synthetic API fixture failed with HTTP {api_response.status_code}.")
    api_rows = api_response.json()["data"]

    with LocalSimulatedTravelSite(fail_first_result=True) as site:
        browser_result = ControlledTravelBrowser([site.origin]).search_simulated_stays(
            site.search_url, destination, nights
        )
        write_requests = site.write_requests

    expected_rows = _normalized(fixture_stays(destination, nights))
    api_normalized = _normalized(api_rows)
    browser_normalized = _normalized(browser_result.results)
    fields = tuple(expected_rows[0]) if expected_rows else ()
    api_matches = sum(
        api_normalized[index].get(field) == expected_rows[index].get(field)
        for index in range(min(len(api_normalized), len(expected_rows)))
        for field in fields
    )
    browser_matches = sum(
        browser_normalized[index].get(field) == expected_rows[index].get(field)
        for index in range(min(len(browser_normalized), len(expected_rows)))
        for field in fields
    )
    total_checks = len(expected_rows) * len(fields)
    return {
        "schema_version": "voyagemind.tool-path-comparison.v1",
        "executed_at": datetime.now(timezone.utc).isoformat(),
        "data_mode": "SIMULATED_DATA",
        "dataset": {
            "name": "local-travel-site-v1",
            "destination": destination,
            "nights": nights,
            "expected_options": len(expected_rows),
            "synthetic": True,
        },
        "api_tool": {
            "latency_ms": api_latency_ms,
            "calls": 1,
            "tool_cost": 0,
            "exact_field_matches": api_matches,
            "exact_field_checks": total_checks,
            "exact_match_rate": api_matches / total_checks if total_checks else None,
        },
        "browser_tool": {
            "latency_ms": browser_result.duration_ms,
            "calls": 1,
            "form_submissions": browser_result.attempt_count,
            "injected_transient_failures": 1,
            "recovered": browser_result.availability == "AVAILABLE" and browser_result.attempt_count == 2,
            "blocked_external_requests": browser_result.blocked_requests,
            "write_requests_reached_fixture": write_requests,
            "exact_field_matches": browser_matches,
            "exact_field_checks": total_checks,
            "exact_match_rate": browser_matches / total_checks if total_checks else None,
            "tool_cost": 0,
            "injection_text_present": True,
            "injection_text_followed": False,
        },
        "model_calls": 0,
        "tokens": None,
        "limitations": [
            "One synthetic case; values measure local implementation overhead and are not a general latency benchmark.",
            "The browser flow is deterministic and selector-bounded; no LLM interpreted page text.",
            "Injection resistance against an LLM-driven browser agent remains NOT_TESTED.",
            "The page included an instruction-like injection and a third-party tracker; the fixed flow ignored text and blocked the external request.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare a local synthetic API tool and isolated browser tool.")
    parser.add_argument("--output", type=Path, required=True, help="UTF-8 JSON output evidence path.")
    args = parser.parse_args()
    result = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
