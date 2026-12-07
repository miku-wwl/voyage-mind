from __future__ import annotations

import hashlib
import json
import math
import re
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Callable, Mapping

from app.config.settings import settings
from app.memory.embeddings import MODEL_DIMENSIONS, MODEL_ID, MODEL_REVISION, embed_texts
from app.memory.schemas import ContextPreviewRequest, ContextStrategy, MemoryStrategy

MEMORY_STRATEGIES: tuple[MemoryStrategy, ...] = (
    "NO_MEMORY",
    "STRUCTURED_MEMORY",
    "LEXICAL_MEMORY",
    "EMBEDDING_MEMORY",
    "HYBRID_MEMORY",
)
LEGACY_MEMORY_STRATEGIES: tuple[MemoryStrategy, ...] = (
    "NO_MEMORY",
    "STRUCTURED_MEMORY",
    "SEMANTIC_MEMORY",
    "HYBRID_MEMORY",
)
EMBEDDING_TOP_K = 2
EMBEDDING_MIN_SIMILARITY = 0.15
CONTEXT_STRATEGIES: tuple[ContextStrategy, ...] = (
    "FULL_HISTORY",
    "SLIDING_WINDOW",
    "RELEVANT_MEMORY_RETRIEVAL",
    "STRUCTURED_COMPRESSION",
)

_KEY_ALIASES = {
    "transportation": "preferred_transportation",
    "transport": "preferred_transportation",
    "preferred_transport": "preferred_transportation",
    "currency": "preferred_currency",
    "default_currency": "preferred_currency",
    "accommodation": "accommodation_preference",
    "walking_preference": "max_walking_distance_km",
    "driving_preference": "max_daily_driving_minutes",
}
_STOP_WORDS = {
    "a", "an", "and", "for", "from", "i", "in", "is", "it", "me", "my", "of", "or", "plan",
    "please", "prefer", "preferred", "preference", "the", "to", "trip", "travel", "with", "would",
}
_SYNONYMS = {
    "car": "driving",
    "drive": "driving",
    "drives": "driving",
    "road": "driving",
    "roadtrip": "driving",
    "road_trip": "driving",
    "bus": "public_transit",
    "train": "public_transit",
    "transit": "public_transit",
    "walk": "walking",
    "hike": "walking",
    "hiking": "walking",
    "museum": "museums",
    "foodie": "food",
}


class ContextBudgetExceeded(ValueError):
    def __init__(self, estimated_tokens: int, token_budget: int) -> None:
        self.estimated_tokens = estimated_tokens
        self.token_budget = token_budget
        super().__init__(
            f"Required context is approximately {estimated_tokens} tokens, above the {token_budget} token budget."
        )


def canonical_key(key: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", key.casefold()).strip("_")
    return _KEY_ALIASES.get(normalized, normalized)


def _json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _tokens(value: Any) -> set[str]:
    raw = _json_text(value).casefold()
    tokens = {token for token in re.findall(r"[^\W_]+", raw, flags=re.UNICODE) if token not in _STOP_WORDS}
    expanded = set(tokens)
    for token in tokens:
        synonym = _SYNONYMS.get(token)
        if synonym:
            expanded.add(synonym)
        expanded.update(part for part in token.split("_") if len(part) > 2)
    return expanded


def _as_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _is_current(record: dict[str, Any], as_of: datetime) -> bool:
    if not record.get("enabled", True):
        return False
    expires_at = _as_datetime(record.get("expires_at"))
    return expires_at is None or expires_at > as_of


def _explicit_request_keys(request: dict[str, Any]) -> set[str]:
    return {
        canonical_key(key)
        for key, value in request.items()
        if value is not None and value != "" and value != []
    }


def _matches_query(record: dict[str, Any], query_text: str) -> bool:
    query_tokens = _tokens(query_text)
    record_tokens = _tokens(
        {
            "key": record.get("key", ""),
            "tags": record.get("tags", record.get("tags_json", [])),
            "value": record.get("value", record.get("value_json")),
        }
    )
    return bool(query_tokens.intersection(record_tokens))


def _memory_text(record: Mapping[str, Any]) -> str:
    return _json_text(
        {
            "key": record.get("key", ""),
            "value": record.get("value", record.get("value_json")),
            "tags": record.get("tags", record.get("tags_json", [])),
        }
    )


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=True)) / (left_norm * right_norm)


def retrieve_memories(
    records: list[dict[str, Any]],
    *,
    strategy: str,
    goal: str,
    current_request: dict[str, Any],
    requested_preference_keys: list[str],
    as_of: datetime,
    embedding_scores: Mapping[str, float] | None = None,
) -> list[dict[str, Any]]:
    if strategy == "NO_MEMORY":
        return []

    current_keys = _explicit_request_keys(current_request)
    requested_keys = {canonical_key(key) for key in requested_preference_keys}
    top_embedding_ids = _top_embedding_ids(embedding_scores or {})
    request_values = [value for value in current_request.values() if value is not None and value != "" and value != []]
    query_text = " ".join([goal, *(_json_text(value) for value in request_values)])
    selected: list[dict[str, Any]] = []
    for record in records:
        if not _is_current(record, as_of):
            continue
        key = canonical_key(str(record.get("key", "")))
        if key in current_keys:
            continue
        structured_match = key in requested_keys
        lexical_match = _matches_query(record, query_text)
        record_id = str(record.get("id", ""))
        embedding_score = (embedding_scores or {}).get(record_id)
        embedding_match = record_id in top_embedding_ids
        if strategy == "STRUCTURED_MEMORY":
            matched = structured_match
        elif strategy in {"LEXICAL_MEMORY", "SEMANTIC_MEMORY"}:
            matched = lexical_match
        elif strategy == "EMBEDDING_MEMORY":
            matched = embedding_match
        elif strategy == "HYBRID_MEMORY":
            matched = structured_match or lexical_match or embedding_match
        else:
            matched = False
        if matched:
            selected.append(
                {
                    **record,
                    "_canonical_key": key,
                    "_structured_match": structured_match,
                    "_lexical_match": lexical_match,
                    "_embedding_similarity": embedding_score,
                }
            )

    def rank(record: dict[str, Any]) -> tuple[int, int, float, int, float, str, str]:
        updated = str(record.get("updated_at") or record.get("created_at") or "")
        confidence = float(record.get("confidence", 0.0))
        return (
            int(bool(record.get("_structured_match"))) if strategy == "HYBRID_MEMORY" else 0,
            int(bool(record.get("_lexical_match"))) if strategy == "HYBRID_MEMORY" else 0,
            float(record.get("_embedding_similarity") or 0.0),
            int(bool(record.get("user_confirmed"))),
            confidence,
            updated,
            str(record.get("id", "")),
        )

    selected.sort(key=rank, reverse=True)
    return selected


def _top_embedding_ids(embedding_scores: Mapping[str, float]) -> set[str]:
    ranked = sorted(
        (
            (record_id, score)
            for record_id, score in embedding_scores.items()
            if score >= EMBEDDING_MIN_SIMILARITY
        ),
        key=lambda item: (item[1], item[0]),
        reverse=True,
    )
    return {record_id for record_id, _score in ranked[:EMBEDDING_TOP_K]}


def _compression_message(message: dict[str, Any]) -> dict[str, Any]:
    role = str(message.get("role", "unknown"))
    if role in {"user", "system", "developer"}:
        return message
    content = message.get("content", message.get("text", ""))
    serialized = _json_text(content)
    if len(serialized) <= 320:
        return message
    return {
        "role": role,
        "summary": serialized[:320],
        "omitted_characters": len(serialized) - 320,
        "content_sha256": hashlib.sha256(serialized.encode("utf-8")).hexdigest(),
    }


def _compression_tool_result(result: dict[str, Any]) -> dict[str, Any]:
    retained_keys = {
        "name", "tool_name", "status", "source", "source_metadata", "data_mode", "timestamp", "retrieved_at",
        "freshness", "expires_at", "error", "summary", "result_count", "observation_id",
    }
    compact = {key: value for key, value in result.items() if key in retained_keys}
    compact["refresh_required_before_reliance"] = bool(
        result.get("freshness") in {"LIVE", "STALE", "TIME_SENSITIVE"}
        or result.get("expires_at") is not None
    )
    payload_keys = [key for key in result if key not in retained_keys]
    payload = {key: result[key] for key in payload_keys}
    serialized_payload = _json_text(payload)
    if len(serialized_payload) <= 320:
        compact.update(payload)
        return compact
    compact["payload_sha256"] = hashlib.sha256(serialized_payload.encode("utf-8")).hexdigest()
    compact["omitted_payload_characters"] = len(serialized_payload)
    return compact


def _core_context(request: ContextPreviewRequest) -> dict[str, Any]:
    return {
        "goal": request.goal,
        "current_request": request.current_request,
        "hard_constraints": request.current_request,
        "permissions": request.permissions,
        "tool_sources": request.tool_sources,
        "task_state": request.task_state,
        "current_plan": request.current_plan,
    }


def _assemble(
    request: ContextPreviewRequest,
    selected_memories: list[dict[str, Any]],
) -> dict[str, Any]:
    if request.context_strategy == "FULL_HISTORY":
        messages = request.messages
        tool_results = request.tool_results
    elif request.context_strategy == "SLIDING_WINDOW":
        messages = request.messages[-request.window_size :]
        tool_results = request.tool_results[-request.window_size :]
    elif request.context_strategy == "RELEVANT_MEMORY_RETRIEVAL":
        messages = request.messages[-1:]
        tool_results = request.tool_results[-1:]
    else:
        messages = [_compression_message(message) for message in request.messages]
        tool_results = [_compression_tool_result(result) for result in request.tool_results]

    core = _core_context(request)
    return {
        **core,
        "messages": messages,
        "tool_results": tool_results,
        "memories": selected_memories,
    }


def build_context_preview(
    request: ContextPreviewRequest,
    records: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    embedder: Callable[[list[str]], list[list[float]]] | None = None,
    include_embeddings: bool = True,
) -> dict[str, Any]:
    as_of = now or request.as_of or datetime.now(timezone.utc)
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    embedding_scores: dict[str, float] = {}
    embedding_model_requested = include_embeddings and request.memory_strategy in {
        "EMBEDDING_MEMORY",
        "HYBRID_MEMORY",
    }
    if embedding_model_requested:
        current_keys_for_embedding = _explicit_request_keys(request.current_request)
        embeddable_records = [
            record
            for record in records
            if _is_current(record, as_of)
            and canonical_key(str(record.get("key", ""))) not in current_keys_for_embedding
            and record.get("id") is not None
        ]
        if embeddable_records:
            query_values = [
                value for value in request.current_request.values() if value is not None and value != "" and value != []
            ]
            query_text = " ".join([request.goal, *(_json_text(value) for value in query_values)])
            texts = [query_text, *(_memory_text(record) for record in embeddable_records)]
            vectors = (
                embedder(texts)
                if embedder is not None
                else embed_texts(texts, model_path=settings.embedding_model_path)
            )
            if len(vectors) != len(texts) or any(len(vector) != MODEL_DIMENSIONS for vector in vectors):
                raise ValueError("The configured embedding function returned invalid vectors.")
            embedding_scores = {
                str(record["id"]): _cosine_similarity(vectors[0], vectors[index])
                for index, record in enumerate(embeddable_records, start=1)
            }
    embedding_model_used = bool(embedding_scores)

    selected = retrieve_memories(
        records,
        strategy=request.memory_strategy,
        goal=request.goal,
        current_request=request.current_request,
        requested_preference_keys=request.requested_preference_keys,
        as_of=as_of,
        embedding_scores=embedding_scores,
    )

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in selected:
        grouped[str(record["_canonical_key"])].append(record)

    current_keys = _explicit_request_keys(request.current_request)
    preference_keys = {
        "preferred_transportation",
        "preferred_currency",
        "travel_style",
        "accommodation_preference",
        "max_daily_driving_minutes",
        "max_walking_distance_km",
        "preferred_destinations",
        "favourite_activities",
        "budget_preference",
    }
    effective_preferences: dict[str, Any] = {
        canonical_key(key): value
        for key, value in request.current_request.items()
        if canonical_key(key) in preference_keys and value is not None and value != ""
    }
    memory_conflicts: list[dict[str, Any]] = []
    selected_for_context: list[dict[str, Any]] = []
    for key, candidates in grouped.items():
        has_conflict = len({_json_text(item.get("value", item.get("value_json"))) for item in candidates}) > 1
        if has_conflict:
            memory_conflicts.append(
                {
                    "key": key,
                    "chosen_memory_id": None,
                    "conflicting_memory_ids": [item.get("id") for item in candidates],
                }
            )
        for index, record in enumerate(candidates):
            memory_type = record.get("memory_type")
            user_confirmed = bool(record.get("user_confirmed", False))
            is_winner = index == 0
            overridden = key in current_keys
            applied = (
                is_winner
                and not overridden
                and not has_conflict
                and memory_type == "SEMANTIC"
                and user_confirmed
            )
            value = record.get("value", record.get("value_json"))
            if applied:
                effective_preferences[key] = value
            selected_for_context.append(
                {
                    **{field: value for field, value in record.items() if not field.startswith("_")},
                    "application_status": (
                        "OVERRIDDEN_BY_CURRENT_REQUEST"
                        if overridden
                        else "CONFLICT_REQUIRES_CONFIRMATION"
                        if has_conflict
                        else "APPLIED"
                        if applied
                        else "INFORMATIONAL_ONLY"
                        if not user_confirmed
                        else "CONFLICT_SUPERSEDED"
                        if not is_winner
                        else "RETRIEVED"
                    ),
                }
            )

    context = _assemble(request, selected_for_context)
    token_count = max(1, (len(_json_text(context)) + 3) // 4)
    if token_count > request.token_budget:
        raise ContextBudgetExceeded(token_count, request.token_budget)

    preservation = {
        "goal_preserved": context["goal"] == request.goal,
        "hard_constraints_preserved": context["hard_constraints"] == request.current_request,
        "budget_preserved": context["current_request"] == request.current_request,
        "permissions_preserved": context["permissions"] == request.permissions,
        "tool_source_metadata_preserved": context["tool_sources"] == request.tool_sources,
        "task_state_preserved": context["task_state"] == request.task_state,
        "current_plan_preserved": context["current_plan"] == request.current_plan,
    }
    assert all(preservation.values())
    return {
        "context_strategy": request.context_strategy,
        "memory_strategy": request.memory_strategy,
        "context": context,
        "effective_preferences": effective_preferences,
        "memory_conflicts": memory_conflicts,
        "preservation": preservation,
        "estimated_tokens_char_over_4": token_count,
        "token_budget": request.token_budget,
        "cost_status": "NOT_APPLICABLE_NO_MODEL_CALL",
        "embedding_method": (
            f"FASTEMBED_ONNX_COSINE_TOP_{EMBEDDING_TOP_K}_MIN_SIM_{EMBEDDING_MIN_SIMILARITY:.2f}"
            if request.memory_strategy == "EMBEDDING_MEMORY"
            else "STRUCTURED_PLUS_LEXICAL_PLUS_EMBEDDING"
            if embedding_model_used and request.memory_strategy == "HYBRID_MEMORY"
            else "STRUCTURED_PLUS_LEXICAL_LEGACY_NO_EMBEDDING"
            if request.memory_strategy == "HYBRID_MEMORY"
            else "DETERMINISTIC_KEYWORD_OVERLAP_LEGACY_ALIAS"
            if request.memory_strategy == "SEMANTIC_MEMORY"
            else "DETERMINISTIC_KEYWORD_OVERLAP"
            if request.memory_strategy == "LEXICAL_MEMORY"
            else "NO_EMBEDDING"
        ),
        "embedding_model": (
            {
                "id": MODEL_ID,
                "source": "Qdrant/all-MiniLM-L6-v2-onnx",
                "revision": MODEL_REVISION,
                "dimensions": MODEL_DIMENSIONS,
            }
            if embedding_model_used
            else None
        ),
        "embedding_scores": {key: round(value, 6) for key, value in embedding_scores.items()},
    }
