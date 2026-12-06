from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

ExperienceMode = Literal["NO_EXPERIENCE", "EXPERIENCE_RETRIEVAL", "EXPERIENCE_GUIDED_POLICY"]


class ExperienceReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_status: Literal["APPROVED", "REJECTED"]


class ExperienceRetrieval(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_version: str = Field(min_length=1, max_length=80)
    task_category: str = Field(min_length=1, max_length=80)
    mode: ExperienceMode = "EXPERIENCE_RETRIEVAL"
    limit: int = Field(default=5, ge=1, le=20)


class PolicyTraining(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_ids: list[UUID] = Field(min_length=5, max_length=5)


class PolicyEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_ids: list[UUID] = Field(min_length=5, max_length=5)


class ExperienceComparison(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_ids: list[UUID] = Field(min_length=5, max_length=5)

