from __future__ import annotations

from datetime import date
from typing import Literal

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
