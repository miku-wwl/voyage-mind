from __future__ import annotations

from datetime import date as Date
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

DataMode = Literal["SIMULATED_DATA", "STATIC_REFERENCE_DATA", "LIVE_READ_ONLY_DATA"]
PlanningStrategy = Literal[
    "SINGLE_AGENT_LANGGRAPH",
    "MULTI_AGENT_SEQUENTIAL_SPECIALISTS",
    "MULTI_AGENT_SUPERVISOR_WORKERS",
    "MULTI_AGENT_PARALLEL_RESEARCH",
]
AgentStatus = Literal[
    "queued", "running", "awaiting_clarification", "completed", "failed", "cancelled"
]


class SourceReference(BaseModel):
    uri: str
    title: str
    license: str
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TripRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: str = Field(min_length=3, max_length=2000)
    origin: str | None = Field(default=None, max_length=100)
    destination: str | None = Field(default=None, max_length=100)
    start_date: Date | None = None
    end_date: Date | None = None
    travellers: int = Field(default=1, ge=1, le=12)
    currency: str = Field(default="NZD", pattern=r"^[A-Z]{3}$")
    budget_total_minor: int | None = Field(default=None, gt=0, le=100_000_000)
    transportation: Literal["driving", "public_transit", "flight", "mixed"] = "driving"
    planning_strategy: PlanningStrategy = "SINGLE_AGENT_LANGGRAPH"
    include_live_observations: bool = False
    reflection_rounds: int = Field(default=0, ge=0, le=2)
    travel_style: str = Field(default="balanced", max_length=80)
    accommodation_preference: str = Field(default="flexible", max_length=80)
    max_daily_driving_minutes: int | None = Field(default=240, ge=0, le=600)
    max_walking_distance_km: Decimal | None = Field(default=None, ge=0, le=100)
    must_visit: list[str] = Field(default_factory=list, max_length=20)
    excluded_places: list[str] = Field(default_factory=list, max_length=20)
    additional_requirements: str = Field(default="", max_length=2000)
    confirmed_preferences: list[str] = Field(default_factory=list, max_length=30)
    inferred_assumptions: list[str] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def validate_dates(self) -> "TripRequest":
        if self.planning_strategy.startswith("MULTI_AGENT_") and self.reflection_rounds:
            raise ValueError("Reflection rounds can only be used with the single-agent LangGraph strategy")
        if self.start_date and self.end_date:
            if self.end_date < self.start_date:
                raise ValueError("end_date must be on or after start_date")
            if (self.end_date - self.start_date).days > 30:
                raise ValueError("Trips are limited to 30 nights in this research baseline")
        return self

    @property
    def days(self) -> int | None:
        if self.start_date is None or self.end_date is None:
            return None
        return (self.end_date - self.start_date).days + 1


class TripCreate(TripRequest):
    pass


class Place(BaseModel):
    id: str
    name: str
    city: str
    category: str
    latitude: float
    longitude: float
    data_mode: DataMode
    source: SourceReference
    tags: list[str] = Field(default_factory=list)


class RouteOption(BaseModel):
    origin: str
    destination: str
    distance_m: int = Field(ge=0)
    duration_minutes: int = Field(ge=0)
    estimated_cost_minor: int = Field(ge=0)
    route_type: Literal[
        "REAL_ROUTED_GEOMETRY", "REFERENCE_ROUTE", "SIMULATED_ROUTE", "STRAIGHT_LINE_ILLUSTRATION"
    ]
    geometry: dict
    data_mode: DataMode
    availability_status: Literal["CONFIRMED", "UNVERIFIED", "UNAVAILABLE", "NOT_APPLICABLE"] = "UNVERIFIED"
    source: SourceReference


class ItineraryActivity(BaseModel):
    title: str
    description: str
    place_id: str
    start_time: str
    duration_minutes: int = Field(gt=0)
    estimated_cost_minor: int = Field(ge=0)
    data_mode: DataMode


class AccommodationEstimate(BaseModel):
    name: str
    city: str
    nightly_cost_minor: int = Field(ge=0)
    nights: int = Field(ge=0, le=1)
    estimated_total_minor: int = Field(ge=0)
    data_mode: DataMode
    source: SourceReference


class DailyItinerary(BaseModel):
    day: int = Field(ge=1)
    date: Date | None = None
    city: str
    activities: list[ItineraryActivity]
    accommodation: AccommodationEstimate | None = None
    travel_minutes: int = Field(ge=0)
    driving_minutes: int = Field(ge=0)
    driving_distance_m: int = Field(ge=0)
    route_availability_status: Literal[
        "CONFIRMED", "UNVERIFIED", "UNAVAILABLE", "NOT_APPLICABLE"
    ] = "UNVERIFIED"
    route_data_mode: DataMode = "SIMULATED_DATA"
    route_source: SourceReference | None = None
    weather_risk_status: Literal["HIGH", "LOW", "UNKNOWN"] = "UNKNOWN"
    precipitation_probability_percent: int | None = Field(default=None, ge=0, le=100)
    weather_timezone: str | None = None
    estimated_budget_minor: int = Field(ge=0)


class ConstraintCheck(BaseModel):
    name: str
    passed: bool
    detail: str


class ConstraintAssessment(BaseModel):
    """A constraint verdict that can distinguish unknown evidence from failure."""

    name: str
    status: Literal["SATISFIED", "VIOLATED", "UNVERIFIED", "NOT_APPLICABLE"]
    hard: bool | None
    detail: str
    evidence: list[str] = Field(default_factory=list)


class LivePlanningObservation(BaseModel):
    """A short-lived public-provider observation kept separate from solver inputs."""

    purpose: Literal["route", "weather"]
    subject: dict[str, str] = Field(default_factory=dict)
    status: Literal["succeeded", "unavailable", "disabled", "skipped"]
    observation: dict[str, Any] | None = None
    note: str | None = None
    solver_effect: Literal["ADVISORY_ONLY", "SOLVER_INPUT"] = "ADVISORY_ONLY"


SolverOutcome = Literal[
    "OPTIMAL",
    "FEASIBLE",
    "INFEASIBLE",
    "UNKNOWN",
    "TIMEOUT",
    "INSUFFICIENT_DATA",
]

SolverStatus = Literal[
    "SOLVER_OPTIMAL",
    "SOLVER_FEASIBLE",
    "INFEASIBLE",
    "UNKNOWN",
    "TIMEOUT",
    "INSUFFICIENT_DATA",
]
ModelFeasibilityStatus = Literal[
    "MODEL_FEASIBLE", "MODEL_INFEASIBLE", "INSUFFICIENT_DATA", "NOT_EVALUATED"
]
RealWorldFeasibilityStatus = Literal[
    "REAL_WORLD_FEASIBILITY_VERIFIED",
    "REAL_WORLD_FEASIBILITY_UNVERIFIED",
    "INSUFFICIENT_DATA",
    "NOT_ASSESSED",
]


class TripItinerary(BaseModel):
    summary: str
    days: list[DailyItinerary]
    total_budget_minor: int = Field(ge=0)
    currency: str
    constraint_checks: list[ConstraintCheck]
    constraint_assessments: list[ConstraintAssessment] = Field(default_factory=list)
    solver_outcome: SolverOutcome | None = None
    solver_status: SolverStatus | None = None
    model_feasibility_status: ModelFeasibilityStatus | None = None
    real_world_feasibility_status: RealWorldFeasibilityStatus | None = None
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    sources: list[SourceReference] = Field(default_factory=list)
    external_observations: list[LivePlanningObservation] = Field(default_factory=list)
    geojson: dict
    data_mode: DataMode


class ToolCallResult(BaseModel):
    name: str
    arguments: dict
    output_summary: str
    status: Literal["succeeded", "failed"]
    duration_ms: int = Field(ge=0)
    data_mode: DataMode
    source: SourceReference


class AgentEventOut(BaseModel):
    id: int
    event_type: str
    node: str
    message: str
    created_at: datetime
    data: dict = Field(default_factory=dict)


class SettingsOut(BaseModel):
    model_mode: Literal["FIXTURE_MODEL", "LIVE_MODEL"]
    agent_mode: Literal["FIXTURE_MODEL", "LIVE_MODEL"]
    model_provider: str
    model_name: str
    live_model_ready: bool
    live_model_blockers: list[str]
    data_mode: DataMode
    max_steps: int
    max_tool_calls: int
    timeout_seconds: int
    max_output_tokens: int
    default_currency: str
    model_run_cost_cap_usd: Decimal
    model_batch_cost_cap_usd: Decimal
    model_batch_id: str
    model_batch_estimated_cost_usd: Decimal
    model_batch_reserved_cost_usd: Decimal
    model_batch_unknown_cost_usd: Decimal
    model_pricing_version: str | None
    model_pricing_configured: bool
    confirmed_billing_usd: Decimal | None = None
