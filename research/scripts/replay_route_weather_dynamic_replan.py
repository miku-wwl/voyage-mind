from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))

from app.domain.schemas import TripRequest  # noqa: E402
from app.planning.optimizer import optimize_itinerary  # noqa: E402

ARTIFACT = REPO / "research/results/v1.3.0/REAL_ROUTE_WEATHER_DYNAMIC_REPLAN_2026-12-08.json"


def _summary(plan: Any) -> dict[str, Any]:
    return {
        "solver_outcome": plan.solver_outcome,
        "selected_cities": [day.city for day in plan.days],
        "days": [
            {
                "date": day.date.isoformat(),
                "city": day.city,
                "driving_minutes": day.driving_minutes,
                "driving_distance_m": day.driving_distance_m,
                "weather_risk_status": day.weather_risk_status,
                "precipitation_probability_percent": day.precipitation_probability_percent,
            }
            for day in plan.days
        ],
        "all_constraints_passed": all(check.passed for check in plan.constraint_checks),
    }


def replay() -> dict[str, Any]:
    artifact = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    capture = artifact["raw_product_capture"]
    baseline = capture["baseline"]
    replan = capture["replan"]
    baseline_trip = baseline["trip"]
    replan_trip = replan["trip"]
    replan_run = replan["run"]
    observations = replan_trip["itinerary"]["external_observations"]
    route_observation = next(
        item
        for item in observations
        if (item.get("observation") or {}).get("capability") == "driving_route_matrix"
    )["observation"]
    weather_observation = next(
        item
        for item in observations
        if (item.get("observation") or {}).get("capability") == "weather_forecast_matrix"
    )["observation"]
    route_data = route_observation["data"]
    weather_data = weather_observation["data"]

    route_matrix: dict[tuple[str, str], dict[str, Any]] = {}
    for origin_index, origin in enumerate(route_data["city_ids"]):
        for destination_index, destination in enumerate(route_data["city_ids"]):
            duration = route_data["durations_seconds"][origin_index][destination_index]
            distance = route_data["distances_m"][origin_index][destination_index]
            if duration is None or distance is None:
                route_matrix[(origin, destination)] = {"availability_status": "UNAVAILABLE"}
            else:
                route_matrix[(origin, destination)] = {
                    "availability_status": "CONFIRMED",
                    "duration_seconds": duration,
                    "distance_m": distance,
                    "source": {
                        "uri": route_observation.get("source_uri"),
                        "title": route_observation.get("source_title"),
                        "license": route_observation.get("license"),
                        "retrieved_at": route_observation.get("retrieved_at"),
                    },
                }

    trip_dates = {
        weather_data["requested_trip_date_range"]["start"],
        weather_data["requested_trip_date_range"]["end"],
    }
    forecasts: dict[tuple[str, str], dict[str, Any]] = {}
    for city in weather_data["city_forecasts"]:
        forecast = city["forecast"]
        for day in forecast["daily"]:
            if day["date"] in trip_dates:
                forecasts[(city["city_id"], day["date"])] = {
                    "precipitation_probability_percent": day.get(
                        "precipitation_probability_max"
                    ),
                    "timezone": forecast.get("timezone"),
                }

    request = TripRequest.model_validate(replan_trip["request"])
    candidates = replan_run["final_result"]["candidate_cities"]
    without_weather = optimize_itinerary(
        request, candidate_cities=candidates, live_route_matrix=route_matrix
    )
    with_weather = optimize_itinerary(
        request,
        candidate_cities=candidates,
        live_route_matrix=route_matrix,
        weather_forecasts=forecasts,
    )
    without_summary = _summary(without_weather)
    with_summary = _summary(with_weather)

    prior_revision = next(
        revision
        for revision in replan["revisions"]
        if revision["revision_number"] == 1
    )
    observations_by_capability = {
        (item.get("observation") or {}).get("capability"): item
        for item in observations
        if item.get("observation")
    }
    counts = {
        "osrm_table": int(
            observations_by_capability.get("driving_route_matrix", {}).get("status")
            == "succeeded"
        ),
        "open_meteo_forecast": int(
            observations_by_capability.get("weather_forecast_matrix", {}).get("status")
            == "succeeded"
        ),
        "osrm_selected_geometry": int(
            observations_by_capability.get("selected_route_geometry", {}).get("status")
            == "succeeded"
        ),
        "retries": 0,
    }

    actual_cities = [day["city"] for day in replan_trip["itinerary"]["days"]]
    assert baseline_trip["current_revision"] == 1
    assert baseline_trip["request"]["include_live_observations"] is False
    assert not baseline_trip["itinerary"].get("external_observations")
    assert replan_trip["current_revision"] == 2
    assert replan_trip["request"]["include_live_observations"] is True
    assert prior_revision["itinerary"]
    assert actual_cities == with_summary["selected_cities"] == ["Rotorua", "Auckland"]
    assert without_summary["selected_cities"] == ["Rotorua", "Taupō"]
    assert without_summary["selected_cities"] != with_summary["selected_cities"]
    assert with_summary["all_constraints_passed"]
    assert counts == {
        "osrm_table": 1,
        "open_meteo_forecast": 1,
        "osrm_selected_geometry": 0,
        "retries": 0,
    }

    return {
        "status": "PASS",
        "execution_mode": "OFFLINE_SAVED_OBSERVATIONS_ONLY",
        "additional_provider_requests": 0,
        "provider_request_counts_in_original_run": counts,
        "baseline_revision_1": {
            "selected_cities": [day["city"] for day in baseline_trip["itinerary"]["days"]],
            "external_observations": 0,
        },
        "persisted_revision_2": {
            "selected_cities": actual_cities,
            "revision_1_preserved": bool(prior_revision["itinerary"]),
            "weather_days": [
                {
                    "date": day["date"],
                    "city": day["city"],
                    "risk": day["weather_risk_status"],
                    "precipitation_probability_percent": day[
                        "precipitation_probability_percent"
                    ],
                }
                for day in replan_trip["itinerary"]["days"]
            ],
        },
        "same_route_matrix_counterfactual": {
            "without_weather": without_summary,
            "with_weather": with_summary,
            "selection_changed": True,
        },
        "geometry": "SKIPPED_BY_REGISTERED_ELIGIBILITY_RULE",
    }


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(replay(), ensure_ascii=False, indent=2))
