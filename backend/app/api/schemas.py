from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.schemas import TripRequest


class TripPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: str | None = Field(default=None, min_length=3, max_length=2000)
    origin: str | None = Field(default=None, max_length=100)
    destination: str | None = Field(default=None, max_length=100)
    start_date: date | None = None
    end_date: date | None = None
    travellers: int | None = Field(default=None, ge=1, le=12)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    budget_total_minor: int | None = Field(default=None, gt=0, le=100_000_000)
    transportation: Literal["driving", "public_transit", "flight", "mixed"] | None = None
    travel_style: str | None = Field(default=None, max_length=80)
    accommodation_preference: str | None = Field(default=None, max_length=80)
    max_daily_driving_minutes: int | None = Field(default=None, ge=0, le=600)
    max_walking_distance_km: Decimal | None = Field(default=None, ge=0, le=100)
    must_visit: list[str] | None = Field(default=None, max_length=20)
    excluded_places: list[str] | None = Field(default=None, max_length=20)
    additional_requirements: str | None = Field(default=None, max_length=2000)
    confirmed_preferences: list[str] | None = Field(default=None, max_length=30)
    inferred_assumptions: list[str] | None = Field(default=None, max_length=30)


class SavedPlaceCreate(BaseModel):
    city: str = Field(min_length=1, max_length=100)
    tags: list[str] = Field(default_factory=list, max_length=20)
    preference_type: Literal["SAVED_ONLY", "PREFERRED", "EXCLUDED"] = "SAVED_ONLY"


class PreferenceWrite(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    value: Any
    source_type: Literal[
        "EXPLICIT_USER_PREFERENCE",
        "SINGLE_TRIP_CONSTRAINT",
        "INFERRED_PREFERENCE",
        "CONFIRMED_LONG_TERM_MEMORY",
    ] = "EXPLICIT_USER_PREFERENCE"
    active: bool = True


class SettingsWrite(BaseModel):
    default_currency: str = Field(pattern=r"^[A-Z]{3}$")


class EvaluationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_version: str = "nz-reference-v1"
    strategy: Literal[
        "DETERMINISTIC_OR_TOOLS_BASELINE",
        "LANGGRAPH_FIXTURE_AGENT",
        "MULTI_AGENT_SEQUENTIAL_SPECIALISTS",
        "MULTI_AGENT_SUPERVISOR_WORKERS",
        "MULTI_AGENT_PARALLEL_RESEARCH",
    ] = "DETERMINISTIC_OR_TOOLS_BASELINE"

    @model_validator(mode="after")
    def validate_multi_agent_dataset(self) -> "EvaluationCreate":
        if self.strategy.startswith("MULTI_AGENT_") and self.dataset_version != "planning-research-v1":
            raise ValueError("Multi-agent patterns require the shared planning-research-v1 dataset.")
        return self


class EvaluationSummary(BaseModel):
    task_success_rate: float
    hard_constraint_satisfaction_rate: float
    budget_compliance_rate: float
    time_feasibility_rate: float
    route_feasibility_rate: float
    preference_satisfaction_rate: float
    scenario_count: int


class TripResponse(BaseModel):
    id: str
    title: str
    status: str
    archived: bool
    current_revision: int
    request: TripRequest
    itinerary: dict | None
    created_at: str
    updated_at: str
