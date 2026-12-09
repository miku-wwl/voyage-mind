from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.schemas import (
    PreferenceWrite,
    SavedPlaceCreate,
    SettingsWrite,
)
from app.config.settings import LIVE_MODEL_PROVIDERS, live_provider_configuration_blockers, settings
from app.domain.schemas import SettingsOut
from app.persistence.db import get_db
from app.persistence.models import (
    ModelBudgetBatch,
    SavedPlace,
    UserPreference,
)
from app.tools.simulated_environment import CITY_POINTS, city_place, normalize_city

router = APIRouter()


@router.get("/places")
def list_places(city: str | None = None, query: str | None = Query(default=None, max_length=100)) -> list[dict[str, Any]]:
    results = []
    for key, record in CITY_POINTS.items():
        item = city_place(key, record).model_dump(mode="json")
        if city and city.casefold() not in record["name"].casefold():
            continue
        if query and query.casefold() not in record["name"].casefold():
            continue
        results.append(item)
    return results


@router.post("/saved-places", status_code=201)
def save_place(body: SavedPlaceCreate, session: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        key, city = normalize_city(body.city)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    place = session.scalar(select(SavedPlace).where(SavedPlace.place_id == key))
    if place:
        place.tags = body.tags
        place.preference_type = body.preference_type
    else:
        place = SavedPlace(
            place_id=key,
            place_json=city_place(key, city).model_dump(mode="json"),
            tags=body.tags,
            preference_type=body.preference_type,
        )
        session.add(place)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, detail="Saved place already exists") from exc
    session.refresh(place)
    return _saved_place_response(place)


@router.get("/saved-places")
def list_saved_places(city: str | None = None, session: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = session.scalars(select(SavedPlace).order_by(SavedPlace.created_at.desc())).all()
    return [
        _saved_place_response(row)
        for row in rows
        if not city or city.casefold() in row.place_json.get("city", "").casefold()
    ]


@router.delete("/saved-places/{place_id}", status_code=204)
def delete_saved_place(place_id: UUID, session: Session = Depends(get_db)) -> None:
    row = session.get(SavedPlace, place_id)
    if not row:
        raise HTTPException(404, detail="Saved place not found")
    session.delete(row)
    session.commit()


@router.get("/preferences")
def list_preferences(session: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = session.scalars(select(UserPreference).order_by(UserPreference.key)).all()
    return [_preference_response(row) for row in rows]


@router.put("/preferences")
def write_preference(body: PreferenceWrite, session: Session = Depends(get_db)) -> dict[str, Any]:
    row = session.scalar(select(UserPreference).where(UserPreference.key == body.key))
    if row:
        row.value_json = body.value
        row.source_type = body.source_type
        row.active = body.active
    else:
        row = UserPreference(
            key=body.key,
            value_json=body.value,
            source_type=body.source_type,
            active=body.active,
        )
        session.add(row)
    session.commit()
    session.refresh(row)
    return _preference_response(row)


@router.delete("/preferences/{preference_id}", status_code=204)
def delete_preference(preference_id: UUID, session: Session = Depends(get_db)) -> None:
    row = session.get(UserPreference, preference_id)
    if not row:
        raise HTTPException(404, detail="Preference not found")
    session.delete(row)
    session.commit()


@router.get("/settings")
def get_settings(session: Session = Depends(get_db)) -> dict[str, Any]:
    currency = session.scalar(select(UserPreference.value_json).where(UserPreference.key == "default_currency"))
    live_model_blockers = live_provider_configuration_blockers(settings)
    live_configured = settings.model_provider in LIVE_MODEL_PROVIDERS and not live_model_blockers
    batch = session.get(ModelBudgetBatch, settings.budget_batch_id)
    effective_batch_cap = min(batch.cap_usd, settings.max_batch_cost_usd) if batch else settings.max_batch_cost_usd
    return SettingsOut(
        model_mode=settings.model_mode,
        agent_mode=settings.model_mode,
        model_provider=settings.model_provider,
        model_name=settings.model_name,
        live_model_ready=live_configured,
        live_model_blockers=live_model_blockers,
        data_mode=settings.data_mode,
        max_steps=settings.max_steps,
        max_tool_calls=settings.max_tool_calls,
        timeout_seconds=settings.timeout_seconds,
        max_output_tokens=settings.max_output_tokens,
        default_currency=currency or settings.default_currency,
        model_run_cost_cap_usd=settings.max_cost_usd,
        model_batch_cost_cap_usd=effective_batch_cap,
        model_batch_id=settings.budget_batch_id,
        model_batch_estimated_cost_usd=batch.estimated_cost_usd if batch else Decimal("0"),
        model_batch_reserved_cost_usd=batch.reserved_cost_usd if batch else Decimal("0"),
        model_batch_unknown_cost_usd=batch.unknown_cost_usd if batch else Decimal("0"),
        model_pricing_version=settings.model_pricing_version,
        model_pricing_configured=bool(
            settings.model_input_usd_per_million_tokens is not None
            and settings.model_output_usd_per_million_tokens is not None
            and settings.model_pricing_version
        ),
        confirmed_billing_usd=None,
    ).model_dump(mode="json")


@router.put("/settings")
def update_settings(body: SettingsWrite, session: Session = Depends(get_db)) -> dict[str, Any]:
    preference = PreferenceWrite(key="default_currency", value=body.default_currency, source_type="EXPLICIT_USER_PREFERENCE")
    return write_preference(preference, session)


def _saved_place_response(row: SavedPlace) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "place_id": row.place_id,
        "place": row.place_json,
        "tags": row.tags,
        "preference_type": row.preference_type,
        "created_at": row.created_at.isoformat(),
    }


def _preference_response(row: UserPreference) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "key": row.key,
        "value": row.value_json,
        "source_type": row.source_type,
        "active": row.active,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }
