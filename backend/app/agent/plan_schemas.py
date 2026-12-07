from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class PlanDayProposal(BaseModel):
    """One model-selected day; costs are independently estimated by the evaluator."""

    model_config = ConfigDict(extra="forbid")

    day: int = Field(ge=1, le=31)
    date: date
    city_id: str = Field(min_length=1, max_length=100)
    evidence_ids: list[str] = Field(default_factory=list, max_length=20)


class DirectPlanProposal(BaseModel):
    """A direct itinerary decision without solver repair or hidden reasoning."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["FEASIBLE", "INFEASIBLE", "INSUFFICIENT_DATA"]
    days: list[PlanDayProposal] = Field(default_factory=list, max_length=31)
    unknown_constraints_preserved: list[
        Literal["REAL_ROUTE_GEOMETRY", "LIVE_PRICE", "LIVE_AVAILABILITY"]
    ] = Field(default_factory=list, max_length=3)
    summary: str = Field(min_length=1, max_length=1200, description="Concise user-facing summary, not chain-of-thought.")


class ExecutionPlanStep(BaseModel):
    """One executable, auditable local-tool step in a Plan-and-Execute plan."""

    model_config = ConfigDict(extra="forbid")

    step_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")
    dependencies: list[str] = Field(default_factory=list, max_length=4)
    required_tool: Literal[
        "search_destinations",
        "search_places",
        "get_place_details",
        "get_route_options",
        "search_accommodation",
        "search_flights",
    ]
    arguments: dict[str, Any]
    expected_output: str = Field(min_length=1, max_length=300)
    completion_condition: Literal[
        "TOOL_SUCCEEDED",
        "NON_EMPTY_RESULT",
        "RESULT_HAS_CITY_RECORD",
    ]
    failure_policy: Literal["REVISE_REMAINING_PLAN", "CONTINUE", "STOP"]
    status: Literal["PENDING", "COMPLETED", "FAILED", "BLOCKED", "SUPERSEDED"] = "PENDING"


class ExecutionPlanProposal(BaseModel):
    """Structured plan returned before any plan step executes."""

    model_config = ConfigDict(extra="forbid")

    revision_number: int = Field(ge=0, le=1)
    revision_reason: str = Field(min_length=1, max_length=1000)
    steps: list[ExecutionPlanStep] = Field(min_length=1, max_length=4)
    completion_condition: Literal["ALL_REQUIRED_STEPS_COMPLETED"]
    summary: str = Field(min_length=1, max_length=1200, description="Brief user-facing plan summary, not chain-of-thought.")
