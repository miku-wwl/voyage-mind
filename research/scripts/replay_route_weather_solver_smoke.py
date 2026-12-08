from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))

from app.domain.schemas import TripRequest
from app.planning.optimizer import NoFeasiblePlan, optimize_itinerary

ARTIFACT = REPO / "research/results/v1.2.0/REAL_ROUTE_WEATHER_SOLVER_SMOKE_2026-12-08.json"
DATASET = REPO / "research/results/v1.2.0/REAL_ROUTE_WEATHER_SOLVER_SMOKE_DATASET_V2.json"


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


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
                "route_data_mode": day.route_data_mode,
                "weather_risk_status": day.weather_risk_status,
                "precipitation_probability_percent": day.precipitation_probability_percent,
            }
            for day in plan.days
        ],
        "constraint_checks": [check.model_dump(mode="json") for check in plan.constraint_checks],
    }


def replay() -> dict[str, Any]:
    artifact = _read_json(ARTIFACT)
    dataset = _read_json(DATASET)
    trip = artifact["raw_product_capture"]["trip"]
    run = artifact["raw_product_capture"]["run"]
    observations = trip["itinerary"]["external_observations"]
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

    routes: dict[tuple[str, str], dict[str, Any]] = {}
    for origin_index, origin in enumerate(route_data["city_ids"]):
        for destination_index, destination in enumerate(route_data["city_ids"]):
            duration = route_data["durations_seconds"][origin_index][destination_index]
            distance = route_data["distances_m"][origin_index][destination_index]
            if duration is None or distance is None:
                routes[(origin, destination)] = {"availability_status": "UNAVAILABLE"}
            else:
                routes[(origin, destination)] = {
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

    forecasts: dict[tuple[str, str], dict[str, Any]] = {}
    trip_dates = {
        weather_data["requested_trip_date_range"]["start"],
        weather_data["requested_trip_date_range"]["end"],
    }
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

    request = TripRequest.model_validate(trip["request"])
    candidates = run["final_result"]["candidate_cities"]
    without_weather = optimize_itinerary(
        request, candidate_cities=candidates, live_route_matrix=routes
    )
    with_weather = optimize_itinerary(
        request,
        candidate_cities=candidates,
        live_route_matrix=routes,
        weather_forecasts=forecasts,
    )
    without_summary = _summary(without_weather)
    with_summary = _summary(with_weather)
    assert without_summary["selected_cities"] == ["Milford Sound", "Te Anau"]
    assert with_summary["selected_cities"] == without_summary["selected_cities"]
    assert [day["driving_minutes"] for day in with_summary["days"]] == [231, 98]
    assert [day["precipitation_probability_percent"] for day in with_summary["days"]] == [
        100,
        100,
    ]
    assert all(check["passed"] for check in with_summary["constraint_checks"])

    case = dataset["cases"][1]
    case_request = TripRequest.model_validate(case["request"])
    simulated = optimize_itinerary(case_request, candidate_cities=case["candidate_city_ids"])
    try:
        optimize_itinerary(
            case_request,
            candidate_cities=case["candidate_city_ids"],
            live_route_matrix=routes,
        )
    except NoFeasiblePlan as error:
        live_outcome = error.outcome
        live_check = next(check for check in error.checks if check.name == "route_feasibility")
    else:
        raise AssertionError("The saved live 231-minute route must exceed the 120-minute cap.")

    simulated_summary = _summary(simulated)
    assert simulated_summary["days"][0]["driving_minutes"] == 81
    assert all(check["passed"] for check in simulated_summary["constraint_checks"])
    assert live_outcome == "INFEASIBLE"
    assert "231 live road-network driving minutes" in live_check.detail

    return {
        "status": "PASS",
        "execution_mode": "OFFLINE_SAVED_OBSERVATIONS_ONLY",
        "additional_provider_requests": 0,
        "case_1": {
            "candidate_cities": candidates,
            "without_weather": without_summary,
            "with_weather": with_summary,
            "weather_changed_selection": False,
        },
        "case_2": {
            "simulated_baseline": simulated_summary,
            "live_matrix_outcome": live_outcome,
            "live_matrix_constraint_detail": live_check.detail,
            "registered_live_duration_minutes": 231,
            "registered_live_distance_m": 286852,
        },
        "note": (
            "V1.2 preserved the original pre-fix exception wording. This replay uses the "
            "corrected current wording and confirms the same feasibility outcome."
        ),
    }


if __name__ == "__main__":
    print(json.dumps(replay(), ensure_ascii=False, indent=2))
