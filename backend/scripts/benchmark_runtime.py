"""Measure the published fixture API from a disposable loopback deployment."""

from __future__ import annotations

import argparse
import json
import math
import statistics
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

FIXTURE = {
    "goal": "Benchmark the fixture plan from Auckland to Rotorua",
    "origin": "Auckland", "destination": "Rotorua", "start_date": "2027-01-10",
    "end_date": "2027-01-12", "currency": "NZD", "budget_total_minor": 350000,
    "transportation": "driving", "max_daily_driving_minutes": 240, "must_visit": ["Rotorua"],
}
OPENER = build_opener(ProxyHandler({}))


def request(base, path, body=None, *, expected=200):
    data = None if body is None else json.dumps(body).encode()
    req = Request(base + "/api" + path, data=data, headers={"Content-Type": "application/json"})
    response = OPENER.open(req, timeout=30)
    if response.status != expected:
        response.close()
        raise RuntimeError(f"Unexpected HTTP {response.status} for {path}")
    return response


def read_json(base, path, body=None, *, expected=200):
    with request(base, path, body, expected=expected) as response:
        return json.load(response)


def elapsed_ms(start):
    return round((time.perf_counter() - start) * 1000, 4)


def span(first, last):
    if not first or not last:
        return None
    return round((datetime.fromisoformat(last) - datetime.fromisoformat(first)).total_seconds() * 1000, 4)


def sample(base, trip_id):
    start = time.perf_counter()
    run = read_json(base, f"/trips/{trip_id}/plan", {}, expected=202)
    accepted = time.perf_counter()
    events = {}
    phases = {}
    with request(base, f"/runs/{run['id']}/events") as stream:
        for line in stream:
            if not line.startswith(b"data: "):
                continue
            item = json.loads(line[6:])
            kind = item["type"]
            events.setdefault(kind, item["created_at"])
            if kind == "tool.call":
                phases["tool_ms"] = phases.get("tool_ms", 0) + (item["data"].get("duration_ms") or 0)
            if kind in {"run.finished", "run.failed", "run.cancelled", "run.completed"}:
                end_to_end = elapsed_ms(start)
                from_accepted = elapsed_ms(accepted)
                delivered_at = datetime.now().astimezone().isoformat()
                break
        else:
            raise RuntimeError("SSE closed before the terminal event")
    detail = read_json(base, f"/runs/{run['id']}")
    if detail["status"] != "completed" or not detail["validation"]:
        raise RuntimeError(f"Fixture terminal result was {detail['status']}")
    return {
        "end_to_end_ms": end_to_end, "http_submit_ms": round((accepted - start) * 1000, 4),
        "post_response_to_sse_ms": from_accepted,
        "queue_to_worker_start_ms": span(detail["created_at"], detail["started_at"]),
        "queue_to_claim_ms": span(detail["created_at"], detail.get("execution_claimed_at")),
        "worker_to_terminal_ms": span(detail["started_at"], detail["finished_at"]),
        "recorded_terminal_to_sse_ms": span(detail["finished_at"], delivered_at),
        "tool_ms": phases.get("tool_ms"),
        "first_event_phase_timestamps": events,
    }


def describe(values):
    if not values:
        return None
    ranked = sorted(values)
    return {
        "count": len(ranked), "p50": statistics.median(ranked), "p95": ranked[math.ceil(len(values) * 0.95) - 1],
        "p99": ranked[math.ceil(len(values) * 0.99) - 1], "mean": statistics.mean(ranked), "max": ranked[-1],
    }


def measure(base, output, *, samples=100, warmup=10):
    address = urlsplit(base)
    if address.scheme != "http" or address.hostname not in {"127.0.0.1", "::1"} or address.path:
        raise ValueError("Use a dedicated loopback fixture deployment.")
    current = read_json(base, "/settings")
    if current["model_provider"] != "FIXTURE_MODEL" or current["model_run_cost_cap_usd"] != "0":
        raise ValueError("Benchmarking requires fixture mode and zero model budget.")
    trip = read_json(base, "/trips", FIXTURE, expected=201)["id"]
    rows = []
    for index in range(1 + warmup + samples):
        phase = "cold" if index == 0 else "warmup" if index <= warmup else "warm"
        try:
            row = sample(base, trip)
        except (RuntimeError, OSError, ValueError) as exc:
            row = {"error_type": type(exc).__name__, "detail": str(exc)[:200]}
        rows.append({"index": index, "phase": phase, **row})
        # Keep attempted samples even when an API or SSE request fails.
        output.write_text(json.dumps({"samples": rows}, indent=2) + "\n", encoding="utf-8")
        if "error_type" in row:
            if phase != "warm":
                raise RuntimeError(f"{phase} setup failed, see the raw measurement")
    measured = [item for item in rows if item["phase"] == "warm"]
    numeric = {key for row in measured for key, value in row.items() if key != "index" and isinstance(value, (int, float))}
    result = {
        "protocol": {"cold": 1, "warmup": warmup, "count": samples, "concurrency": 1,
                     "request_timeout_seconds": 30, "lossless_reporting": True, "fixture": FIXTURE,
                     "clock": "local perf_counter and same-host UTC for recorded events"},
        "samples": rows, "failure_count": sum("error_type" in item for item in measured),
        "distribution_ms": {key: describe([row[key] for row in measured if row.get(key) is not None]) for key in sorted(numeric)},
    }
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("endpoint", help="An isolated http://127.0.0.1:PORT fixture stack")
    parser.add_argument("output", type=Path)
    parser.add_argument("--count", type=int, default=100)
    options = parser.parse_args()
    if options.count < 1:
        parser.error("--count must be positive")
    print(json.dumps(measure(options.endpoint, options.output, samples=options.count)["distribution_ms"]))
