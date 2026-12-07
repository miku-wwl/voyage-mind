from __future__ import annotations

from datetime import datetime, timedelta, timezone
from time import perf_counter
from typing import Literal

from app.domain.schemas import LivePlanningObservation, TripRequest
from app.tools.providers import TravelProviderRegistry, get_travel_providers
from app.tools.simulated_environment import normalize_city

MAX_FORECAST_DAYS = 16


def _skipped(
    purpose: Literal["route", "weather"],
    subject: dict[str, str],
    note: str,
) -> LivePlanningObservation:
    return LivePlanningObservation(
        purpose=purpose,
        subject=subject,
        status="skipped",
        note=note,
    )


def collect_live_planning_observations(
    request: TripRequest,
    *,
    registry: TravelProviderRegistry | None = None,
    now: datetime | None = None,
) -> list[LivePlanningObservation]:
    """Fetch at most one city-to-city route and one in-window city forecast.

    Calls happen only when the request carries an explicit opt-in. Coordinates come
    from the bounded city-reference catalog; arbitrary addresses are never geocoded.
    These results stay advisory and never replace the optimizer's simulated inputs.
    """
    if not request.include_live_observations:
        return []

    providers = registry or get_travel_providers()
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    today = current.date()
    observations: list[LivePlanningObservation] = []
    try:
        _, destination = normalize_city(request.destination or "")
    except ValueError:
        destination = None

    if request.transportation not in {"driving", "mixed"}:
        observations.append(
            _skipped(
                "route",
                {"origin": request.origin or "", "destination": request.destination or ""},
                "The public route adapter supports driving only; this transport mode is unchanged.",
            )
        )
    elif not request.origin or destination is None:
        observations.append(
            _skipped(
                "route",
                {"origin": request.origin or "", "destination": request.destination or ""},
                "A route observation requires exact origin and destination cities from the New Zealand reference catalog.",
            )
        )
    else:
        try:
            _, origin = normalize_city(request.origin)
        except ValueError:
            origin = None
        if origin is None:
            observations.append(
                _skipped(
                    "route",
                    {"origin": request.origin, "destination": destination["name"]},
                    "The origin is not an exact city in the New Zealand reference catalog; no geocoding request was sent.",
                )
            )
        else:
            started = perf_counter()
            route = providers.route(
                (origin["lat"], origin["lon"]),
                (destination["lat"], destination["lon"]),
            )
            route_payload = route.model_dump(mode="json")
            route_payload["request_duration_ms"] = max(
                0, int((perf_counter() - started) * 1000)
            )
            observations.append(
                LivePlanningObservation(
                    purpose="route",
                    subject={
                        "origin": origin["name"],
                        "destination": destination["name"],
                        "scope": "primary_origin_to_destination_transfer",
                    },
                    status="succeeded" if route.availability == "AVAILABLE" else "unavailable",
                    observation=route_payload,
                    note=(
                        "Read-only route evidence for the primary transfer; the itinerary solver still uses simulated distances and times."
                    ),
                    solver_effect="ADVISORY_ONLY",
                )
            )

    date_subject = {
        "destination": destination["name"] if destination else (request.destination or ""),
        "start_date": request.start_date.isoformat() if request.start_date else "",
        "end_date": request.end_date.isoformat() if request.end_date else "",
    }
    if destination is None:
        observations.append(
            _skipped(
                "weather",
                date_subject,
                "Weather lookup requires an exact destination city from the New Zealand reference catalog; no geocoding request was sent.",
            )
        )
    elif request.start_date is None or request.end_date is None:
        observations.append(
            _skipped("weather", date_subject, "Trip dates are required to match a forecast to the trip.")
        )
    elif request.end_date < today:
        observations.append(
            _skipped("weather", date_subject, "The trip dates are in the past; no forecast request was sent.")
        )
    else:
        horizon_end = today + timedelta(days=MAX_FORECAST_DAYS - 1)
        if request.start_date > horizon_end:
            observations.append(
                _skipped(
                    "weather",
                    date_subject,
                    f"The trip starts outside the provider's current {MAX_FORECAST_DAYS}-day forecast horizon; no request was sent.",
                )
            )
        else:
            forecast_days = min(
                MAX_FORECAST_DAYS,
                max(1, (min(request.end_date, horizon_end) - today).days + 1),
            )
            started = perf_counter()
            weather = providers.weather(
                destination["lat"], destination["lon"], forecast_days=forecast_days
            )
            payload = weather.model_dump(mode="json")
            if isinstance(payload.get("data"), dict):
                daily = payload["data"].get("daily", [])
                payload["data"]["requested_trip_date_range"] = {
                    "start": request.start_date.isoformat(),
                    "end": request.end_date.isoformat(),
                }
                payload["data"]["trip_dates_covered"] = [
                    row["date"]
                    for row in daily
                    if isinstance(row, dict)
                    and isinstance(row.get("date"), str)
                    and request.start_date.isoformat() <= row["date"] <= request.end_date.isoformat()
                ]
            payload["request_duration_ms"] = max(0, int((perf_counter() - started) * 1000))
            observations.append(
                LivePlanningObservation(
                    purpose="weather",
                    subject=date_subject,
                    status="succeeded" if weather.availability == "AVAILABLE" else "unavailable",
                    observation=payload,
                    note=(
                        "Forecast values are short-lived model estimates. The app keeps them separate from the solver and marks dates outside the forecast window as uncovered."
                    ),
                    solver_effect="ADVISORY_ONLY",
                )
            )

    return observations


def as_agent_observations(
    observations: list[LivePlanningObservation],
) -> list[dict]:
    """Adapt provider evidence to the existing graph observation envelope."""
    result: list[dict] = []
    for item in observations:
        provider = item.observation or {}
        result.append(
            {
                "name": f"live_{item.purpose}_observation",
                "arguments": item.subject,
                "result": provider or {"note": item.note, "availability": "SKIPPED"},
                "status": "succeeded" if item.status == "succeeded" else "failed",
                "duration_ms": int(provider.get("request_duration_ms", 0)),
                "data_mode": provider.get("data_mode", "LIVE_READ_ONLY_DATA"),
                "source": {
                    "uri": provider.get("source_uri", ""),
                    "title": provider.get("source_title", "VoyageMind live travel observation"),
                    "license": provider.get("license", "Not applicable; no provider request was made."),
                    "retrieved_at": provider.get("retrieved_at") or provider.get("requested_at"),
                },
                "solver_effect": "ADVISORY_ONLY",
                "note": item.note,
            }
        )
    return result
