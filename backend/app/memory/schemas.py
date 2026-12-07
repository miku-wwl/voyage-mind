from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MemoryType = Literal["EPISODIC", "SEMANTIC", "PROCEDURAL"]
MemoryProvenance = Literal[
    "USER_EXPLICIT",
    "USER_CONFIRMED",
    "AGENT_INFERRED",
    "SYSTEM_OBSERVED",
    "USER_FEEDBACK",
    "IMPORT",
]
MemoryStrategy = Literal[
    "NO_MEMORY",
    "STRUCTURED_MEMORY",
    "LEXICAL_MEMORY",
    "EMBEDDING_MEMORY",
    "HYBRID_MEMORY",
    "SEMANTIC_MEMORY",
]
ContextStrategy = Literal[
    "FULL_HISTORY",
    "SLIDING_WINDOW",
    "RELEVANT_MEMORY_RETRIEVAL",
    "STRUCTURED_COMPRESSION",
]


class MemoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    memory_type: MemoryType
    key: str = Field(min_length=1, max_length=120)
    value: Any
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    provenance: MemoryProvenance = "USER_EXPLICIT"
    user_confirmed: bool = False
    enabled: bool = True
    source_ref: str | None = Field(default=None, max_length=200)
    tags: list[str] = Field(default_factory=list, max_length=20)
    expires_at: datetime | None = None

    @field_validator("key")
    @classmethod
    def normalize_key(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Memory key cannot be blank")
        return value


class MemoryUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    memory_type: MemoryType | None = None
    key: str | None = Field(default=None, min_length=1, max_length=120)
    value: Any = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    provenance: MemoryProvenance | None = None
    user_confirmed: bool | None = None
    enabled: bool | None = None
    source_ref: str | None = Field(default=None, max_length=200)
    tags: list[str] | None = Field(default=None, max_length=20)
    expires_at: datetime | None = None

    @field_validator("key")
    @classmethod
    def normalize_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Memory key cannot be blank")
        return value


class ContextPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: str = Field(min_length=1, max_length=2000)
    current_request: dict[str, Any] = Field(default_factory=dict)
    requested_preference_keys: list[str] = Field(default_factory=list, max_length=30)
    messages: list[dict[str, Any]] = Field(default_factory=list, max_length=500)
    tool_results: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    current_plan: dict[str, Any] | None = None
    permissions: dict[str, Any] = Field(default_factory=dict)
    tool_sources: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    task_state: dict[str, Any] = Field(default_factory=dict)
    memory_strategy: MemoryStrategy = "HYBRID_MEMORY"
    context_strategy: ContextStrategy = "STRUCTURED_COMPRESSION"
    window_size: int = Field(default=5, ge=1, le=100)
    token_budget: int = Field(default=4000, ge=128, le=100_000)
    as_of: datetime | None = None
