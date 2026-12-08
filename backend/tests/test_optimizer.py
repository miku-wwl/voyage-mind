from __future__ import annotations

from app.domain.schemas import DailyItinerary, TripRequest
from app.evaluation.datasets import load_dataset
from app.planning.optimizer import NoFeasiblePlan, optimize_itinerary, validate_itinerary


def test_reference_dataset_expected_feasibility_matches_solver() -> None:
    dataset = load_dataset("nz-reference-v1")
    assert dataset["dataset_version"] == "nz-reference-v1"
    assert len(dataset["scenarios"]) == 30
    assert len({scenario["id"] for scenario in dataset["scenarios"]}) == 30
    assert {scenario["category"] for scenario in dataset["scenarios"]} == {
        "basic_planning",
        "budget_constraints",
        "time_route_constraints",
        "preference_aware",
        "multi_city",
        "infeasible_requests",
        "dynamic_replanning",
        "tool_failure_recovery",
    }

    for scenario in dataset["scenarios"]:
        request = TripRequest.model_validate(scenario["request"])
        try:
            itinerary = optimize_itinerary(request)
            feasible = all(check.passed for check in itinerary.constraint_checks)
        except NoFeasiblePlan:
            feasible = False
        assert feasible is scenario["expected_feasible"], scenario["id"]


def test_optimizer_returns_accommodation_budget_and_provenance() -> None:
    request = TripRequest(
        goal="Plan three days from Auckland to Rotorua.",
        origin="Auckland",
        destination="Rotorua",
        start_date="2027-01-10",
        end_date="2027-01-12",
        travellers=3,
        currency="NZD",
        budget_total_minor=300_000,
        max_daily_driving_minutes=240,
    )

    itinerary = optimize_itinerary(request)

    assert len(itinerary.days) == 3
    assert itinerary.days[0].accommodation is not None
    assert itinerary.days[0].accommodation.nights == 1
    assert itinerary.days[0].accommodation.source.license == "Project-authored synthetic data"
    assert itinerary.days[-1].accommodation is None
    assert itinerary.total_budget_minor == sum(day.estimated_budget_minor for day in itinerary.days)
    assert all(check.passed for check in itinerary.constraint_checks)


def test_fresh_live_route_matrix_changes_hard_driving_feasibility() -> None:
    request = TripRequest(
        goal="Plan a one-day drive from Queenstown to Milford Sound under one hour.",
        origin="Queenstown",
        destination="Milford Sound",
        start_date="2027-03-01",
        end_date="2027-03-01",
        max_daily_driving_minutes=60,
        budget_total_minor=500_000,
    )

    try:
        optimize_itinerary(request)
    except NoFeasiblePlan as error:
        assert error.outcome == "INFEASIBLE"
    else:
        raise AssertionError("The simulated Queenstown-to-Milford route should exceed one hour.")

    itinerary = optimize_itinerary(
        request,
        live_route_matrix={
            ("queenstown", "milford-sound"): {
                "availability_status": "CONFIRMED",
                "duration_seconds": 1_800,
                "distance_m": 25_000,
                "source": {
                    "uri": "https://router.project-osrm.org/table/v1/driving",
                    "title": "OSRM driving route matrix",
                    "license": "OpenStreetMap data under ODbL; OSRM software under BSD-2-Clause",
                    "retrieved_at": "2026-12-07T21:00:00+00:00",
                },
            }
        },
    )

    assert itinerary.days[0].driving_minutes == 30
    assert itinerary.days[0].driving_distance_m == 25_000
    assert itinerary.days[0].route_data_mode == "LIVE_READ_ONLY_DATA"
    assert itinerary.days[0].route_source is not None
    assert itinerary.days[0].route_source.title == "OSRM driving route matrix"
    assert all(check.passed for check in itinerary.constraint_checks)
    assert itinerary.real_world_feasibility_status == "REAL_WORLD_FEASIBILITY_UNVERIFIED"


def test_live_route_infeasibility_detail_identifies_live_measurement() -> None:
    request = TripRequest(
        goal="Plan a one-day road trip from Queenstown to Milford Sound with a strict 120-minute limit.",
        origin="Queenstown",
        destination="Milford Sound",
        start_date="2026-12-10",
        end_date="2026-12-10",
        max_daily_driving_minutes=120,
        budget_total_minor=1_000_000,
    )
    live_route_matrix = {
        ("queenstown", "milford-sound"): {
            "availability_status": "CONFIRMED",
            "duration_seconds": 13_810,
            "distance_m": 286_852,
            "source": {
                "uri": "https://router.project-osrm.org/table/v1/driving",
                "title": "OSRM driving route matrix",
                "license": "OpenStreetMap data under ODbL; OSRM software under BSD-2-Clause",
                "retrieved_at": "2026-12-07T22:19:39.476934Z",
            },
        }
    }

    try:
        optimize_itinerary(request, live_route_matrix=live_route_matrix)
    except NoFeasiblePlan as error:
        detail = next(check.detail for check in error.checks if check.name == "route_feasibility")
        assert detail == "First transfer requires 231 live road-network driving minutes; limit is 120."
        assert "simulated" not in detail
    else:
        raise AssertionError("The live 231-minute transfer should exceed the 120-minute limit.")


def test_local_date_weather_penalty_changes_route_and_unknown_is_not_safe() -> None:
    request = TripRequest(
        goal="Plan a two-day Rotorua break.",
        destination="Rotorua",
        start_date="2027-03-01",
        end_date="2027-03-02",
        budget_total_minor=500_000,
    )

    simulated = optimize_itinerary(request, ["rotorua", "taupo"])
    forecast_aware = optimize_itinerary(
        request,
        ["rotorua", "taupo"],
        weather_forecasts={
            ("rotorua", "2027-03-01"): {
                "precipitation_probability_percent": 10,
                "timezone": "Pacific/Auckland",
            },
            ("rotorua", "2027-03-02"): {
                "precipitation_probability_percent": 10,
                "timezone": "Pacific/Auckland",
            },
            ("taupo", "2027-03-01"): {
                "precipitation_probability_percent": 10,
                "timezone": "Pacific/Auckland",
            },
            ("taupo", "2027-03-02"): {
                "precipitation_probability_percent": 80,
                "timezone": "Pacific/Auckland",
            },
        },
    )
    partial_forecast = optimize_itinerary(
        request,
        ["rotorua", "taupo"],
        weather_forecasts={
            ("rotorua", "2027-03-01"): {
                "precipitation_probability_percent": 10,
                "timezone": "Pacific/Auckland",
            },
            ("rotorua", "2027-03-02"): {
                "precipitation_probability_percent": 10,
                "timezone": "Pacific/Auckland",
            },
            ("taupo", "2027-03-01"): {
                "precipitation_probability_percent": 10,
                "timezone": "Pacific/Auckland",
            },
        },
    )
    unknown_forecast = optimize_itinerary(request, ["rotorua", "taupo"])

    assert simulated.days[1].city == "Taupō"
    assert forecast_aware.days[1].city == "Rotorua"
    assert forecast_aware.days[1].weather_risk_status == "LOW"
    assert forecast_aware.days[1].precipitation_probability_percent == 10
    assert forecast_aware.days[1].weather_timezone == "Pacific/Auckland"
    assert partial_forecast.days[1].city == "Rotorua"
    assert partial_forecast.days[1].weather_risk_status == "LOW"
    assert unknown_forecast.days[0].weather_risk_status == "UNKNOWN"
    assert unknown_forecast.constraint_assessments[-1].name == "weather_forecast_coverage"
    assert unknown_forecast.constraint_assessments[-1].status == "UNVERIFIED"


def test_optimizer_rejects_a_destination_excluded_by_the_request() -> None:
    request = TripRequest(
        goal="Plan a weekend in Queenstown.",
        origin="Christchurch",
        destination="Queenstown",
        start_date="2027-03-01",
        end_date="2027-03-02",
        excluded_places=["Queenstown"],
    )

    try:
        optimize_itinerary(request)
    except NoFeasiblePlan as error:
        assert "excluded" in str(error).lower()
    else:
        raise AssertionError("An excluded required destination must be infeasible.")


def test_mixed_mode_enforces_the_simulated_driving_component() -> None:
    request = TripRequest(
        goal="Travel from Auckland to Queenstown with a low driving limit.",
        origin="Auckland",
        destination="Queenstown",
        start_date="2027-01-01",
        end_date="2027-01-02",
        transportation="mixed",
        max_daily_driving_minutes=30,
        budget_total_minor=5_000_000,
    )

    try:
        itinerary = optimize_itinerary(request)
    except NoFeasiblePlan:
        return
    assert all(day.driving_minutes <= 30 for day in itinerary.days)


def test_independent_validator_detects_budget_mismatch_and_missing_required_city() -> None:
    request = TripRequest(
        goal="Plan one day in Rotorua and visit Taupo.",
        destination="Rotorua",
        start_date="2027-01-01",
        end_date="2027-01-01",
        must_visit=["Taupo"],
    )
    day = DailyItinerary(
        day=1,
        date="2027-01-01",
        city="Rotorua",
        activities=[],
        travel_minutes=0,
        driving_minutes=0,
        driving_distance_m=0,
        estimated_budget_minor=10_000,
    )

    results = {check.name: check.passed for check in validate_itinerary(request, [day], 9_999)}

    assert results["budget_accounting"] is False
    assert results["must_visit_places"] is False


def test_independent_validator_rejects_an_explicitly_unavailable_route_candidate() -> None:
    request = TripRequest(
        goal="Use transport confirmed to be operating on the travel date.",
        origin="Christchurch",
        destination="Lake Tekapo",
        start_date="2027-01-01",
        end_date="2027-01-01",
    )
    day = DailyItinerary(
        day=1,
        date="2027-01-01",
        city="Lake Tekapo",
        activities=[],
        travel_minutes=120,
        driving_minutes=120,
        driving_distance_m=150_000,
        route_availability_status="UNAVAILABLE",
        estimated_budget_minor=10_000,
    )

    results = {check.name: check.passed for check in validate_itinerary(request, [day], 10_000)}

    assert results["transport_candidate_availability"] is False
