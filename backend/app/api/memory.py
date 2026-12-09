from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.memory.context import ContextBudgetExceeded, build_context_preview
from app.memory.embeddings import EmbeddingModelUnavailable
from app.memory.evaluation import evaluate_memory_context_dataset
from app.memory.schemas import ContextPreviewRequest, MemoryCreate, MemoryType, MemoryUpdate
from app.persistence.db import get_db
from app.persistence.models import (
    MemoryRecord,
)

router = APIRouter()


def _memory_response(memory: MemoryRecord) -> dict[str, Any]:
    return {
        "id": str(memory.id),
        "memory_type": memory.memory_type,
        "key": memory.key,
        "value": memory.value_json,
        "confidence": float(memory.confidence),
        "provenance": memory.provenance,
        "user_confirmed": memory.user_confirmed,
        "enabled": memory.enabled,
        "source_ref": memory.source_ref,
        "tags": memory.tags_json,
        "expires_at": memory.expires_at.isoformat() if memory.expires_at else None,
        "created_at": memory.created_at.isoformat(),
        "updated_at": memory.updated_at.isoformat(),
    }


@router.get("/memory/entries")
def list_memory_entries(
    memory_type: MemoryType | None = None,
    include_disabled: bool = True,
    session: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    statement = select(MemoryRecord)
    if memory_type:
        statement = statement.where(MemoryRecord.memory_type == memory_type)
    if not include_disabled:
        statement = statement.where(MemoryRecord.enabled.is_(True))
    rows = session.scalars(statement.order_by(MemoryRecord.updated_at.desc())).all()
    return [_memory_response(row) for row in rows]


@router.get("/memory/entries/{memory_id}")
def get_memory_entry(memory_id: UUID, session: Session = Depends(get_db)) -> dict[str, Any]:
    memory = session.get(MemoryRecord, memory_id)
    if not memory:
        raise HTTPException(404, detail="Memory entry not found")
    return _memory_response(memory)


@router.post("/memory/entries", status_code=201)
def create_memory_entry(body: MemoryCreate, session: Session = Depends(get_db)) -> dict[str, Any]:
    memory = MemoryRecord(
        memory_type=body.memory_type,
        key=body.key.strip(),
        value_json=body.value,
        confidence=Decimal(str(body.confidence)),
        provenance=body.provenance,
        user_confirmed=body.user_confirmed,
        enabled=body.enabled,
        source_ref=body.source_ref,
        tags_json=body.tags,
        expires_at=body.expires_at,
    )
    session.add(memory)
    session.commit()
    session.refresh(memory)
    return _memory_response(memory)


@router.patch("/memory/entries/{memory_id}")
def update_memory_entry(
    memory_id: UUID,
    body: MemoryUpdate,
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    memory = session.get(MemoryRecord, memory_id)
    if not memory:
        raise HTTPException(404, detail="Memory entry not found")
    update = body.model_dump(exclude_unset=True)
    attribute_names = {
        "memory_type": "memory_type",
        "key": "key",
        "value": "value_json",
        "confidence": "confidence",
        "provenance": "provenance",
        "user_confirmed": "user_confirmed",
        "enabled": "enabled",
        "source_ref": "source_ref",
        "tags": "tags_json",
        "expires_at": "expires_at",
    }
    for field, value in update.items():
        if value is None and field not in {"value", "source_ref", "expires_at", "tags"}:
            continue
        if field == "tags" and value is None:
            value = []
        if field == "confidence" and value is not None:
            value = Decimal(str(value))
        setattr(memory, attribute_names[field], value)
    session.commit()
    session.refresh(memory)
    return _memory_response(memory)


@router.delete("/memory/entries/{memory_id}", status_code=204)
def delete_memory_entry(memory_id: UUID, session: Session = Depends(get_db)) -> None:
    memory = session.get(MemoryRecord, memory_id)
    if not memory:
        raise HTTPException(404, detail="Memory entry not found")
    session.delete(memory)
    session.commit()


@router.post("/memory/context-preview")
def preview_memory_context(
    body: ContextPreviewRequest,
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = session.scalars(select(MemoryRecord)).all()
    records = [_memory_response(row) for row in rows]
    try:
        return build_context_preview(body, records)
    except ContextBudgetExceeded as exc:
        raise HTTPException(
            422,
            detail={"message": str(exc), "estimated_tokens": exc.estimated_tokens, "token_budget": exc.token_budget},
        ) from exc
    except EmbeddingModelUnavailable as exc:
        raise HTTPException(503, detail=str(exc)) from exc


@router.post("/memory/evaluate")
def evaluate_memory_context() -> dict[str, Any]:
    return evaluate_memory_context_dataset()
