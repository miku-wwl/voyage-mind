from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal, cast
from uuid import UUID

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
    planning_strategy: Literal[
        "SINGLE_AGENT_LANGGRAPH",
        "MULTI_AGENT_SEQUENTIAL_SPECIALISTS",
        "MULTI_AGENT_SUPERVISOR_WORKERS",
        "MULTI_AGENT_PARALLEL_RESEARCH",
    ] | None = None
    include_live_observations: bool | None = None
    reflection_rounds: int | None = Field(default=None, ge=0, le=2)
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


class SolverConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    time_limit_seconds: float = Field(default=2.0, gt=0, le=10)
    workers: int = Field(default=1, ge=1, le=4)
    random_seed: int = Field(default=0, ge=0, le=2_147_483_647)


class EvaluationConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_mode: Literal["FIXTURE_MODEL", "LIVE_MODEL"] = "FIXTURE_MODEL"
    model_identifier: str = Field(default="fixture-nz-travel-v1", min_length=1, max_length=120)
    prompt_version: str = Field(default="voyagemind-single-agent-v1", min_length=1, max_length=120)
    memory_strategy: Literal["NOT_APPLIED"] = "NOT_APPLIED"
    context_strategy: Literal["NOT_APPLIED"] = "NOT_APPLIED"
    tool_mode: Literal["SIMULATED_DATA", "LIVE_READ_ONLY_DATA"] = "SIMULATED_DATA"
    multi_agent_pattern: Literal[
        "MULTI_AGENT_SEQUENTIAL_SPECIALISTS",
        "MULTI_AGENT_SUPERVISOR_WORKERS",
        "MULTI_AGENT_PARALLEL_RESEARCH",
    ] | None = None
    selected_split: Literal["ALL", "TRAIN", "DEVELOPMENT", "VALIDATION", "HELD_OUT_TEST"] = "ALL"
    solver: SolverConfiguration = Field(default_factory=SolverConfiguration)
    max_steps: int = Field(default=12, ge=1, le=40)
    max_tool_calls: int = Field(default=8, ge=1, le=32)
    token_budget: int = Field(default=0, ge=0, le=1_000_000)
    cost_budget_usd: Decimal = Field(default=Decimal("0"), ge=0, le=Decimal("999999.999999"))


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
    configuration: EvaluationConfiguration = Field(default_factory=EvaluationConfiguration)

    @model_validator(mode="after")
    def validate_multi_agent_dataset(self) -> "EvaluationCreate":
        if self.strategy.startswith("MULTI_AGENT_") and self.dataset_version not in {
            "planning-research-v1",
            "planning-research-v2",
        }:
            raise ValueError("Multi-agent patterns require planning-research-v1 or planning-research-v2.")
        if self.strategy.startswith("MULTI_AGENT_"):
            if self.configuration.multi_agent_pattern not in {None, self.strategy}:
                raise ValueError("multi_agent_pattern must match the selected evaluation strategy.")
            self.configuration.multi_agent_pattern = cast(
                Literal[
                    "MULTI_AGENT_SEQUENTIAL_SPECIALISTS",
                    "MULTI_AGENT_SUPERVISOR_WORKERS",
                    "MULTI_AGENT_PARALLEL_RESEARCH",
                ],
                self.strategy,
            )
        elif self.configuration.multi_agent_pattern is not None:
            raise ValueError("multi_agent_pattern is only valid for a multi-agent strategy.")
        return self


class EvaluationCompare(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_ids: list[UUID] = Field(min_length=2, max_length=8)

    @model_validator(mode="after")
    def validate_unique_runs(self) -> "EvaluationCompare":
        if len(self.run_ids) != len(set(self.run_ids)):
            raise ValueError("run_ids must be unique")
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
