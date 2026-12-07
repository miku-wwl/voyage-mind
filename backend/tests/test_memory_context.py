from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.memory.context import (
    CONTEXT_STRATEGIES,
    ContextBudgetExceeded,
    build_context_preview,
    canonical_key,
)
from app.memory.evaluation import evaluate_memory_context_dataset, load_memory_dataset
from app.memory.schemas import ContextPreviewRequest


def _fake_embedder(texts: list[str]) -> list[list[float]]:
    vectors = [[0.0] * 384 for _ in texts]
    for index, text in enumerate(texts[1:], start=1):
        if "driving" in text or "museums" in text:
            vectors[index][0] = 1.0
        else:
            vectors[index][1] = 1.0
    vectors[0][0] = 1.0
    return vectors


def test_memory_dataset_is_versioned_and_frozen() -> None:
    dataset, dataset_sha = load_memory_dataset()

    assert dataset["version"] == "memory-context-v1"
    assert dataset_sha == "36c8057957d7cc8094278ebfbfc8c4df93faf99d5b223014531542bcfe567a66"
    assert len(dataset["scenarios"]) == 8


def test_context_strategies_preserve_goal_constraints_permissions_sources_and_state() -> None:
    dataset, _ = load_memory_dataset()
    scenario = dataset["scenarios"][0]
    fixture = dataset["context_fixture"]
    request = ContextPreviewRequest(
        goal=scenario["goal"],
        current_request=scenario["current_request"],
        requested_preference_keys=scenario["requested_preference_keys"],
        messages=fixture["messages"],
        tool_results=fixture["tool_results"],
        current_plan=fixture["current_plan"],
        permissions=fixture["permissions"],
        tool_sources=fixture["tool_sources"],
        task_state=fixture["task_state"],
        memory_strategy="HYBRID_MEMORY",
        token_budget=100_000,
        as_of=datetime(2026, 12, 6, tzinfo=timezone.utc),
    )

    for strategy in CONTEXT_STRATEGIES:
        preview = build_context_preview(
            request.model_copy(update={"context_strategy": strategy}),
            scenario["memories"],
            embedder=_fake_embedder,
        )
        assert all(preview["preservation"].values())
        assert preview["context"]["hard_constraints"] == scenario["current_request"]
        assert preview["context"]["permissions"] == fixture["permissions"]
        assert preview["context"]["tool_sources"] == fixture["tool_sources"]
        assert preview["context"]["task_state"] == fixture["task_state"]


def test_current_request_overrides_conflicting_memory() -> None:
    request = ContextPreviewRequest(
        goal="Travel by public transit.",
        current_request={"transportation": "public_transit", "budget_total_minor": 100_000},
        requested_preference_keys=["preferred_transportation"],
        memory_strategy="HYBRID_MEMORY",
        as_of=datetime(2026, 12, 6, tzinfo=timezone.utc),
    )
    memory = {
        "id": "old-drive",
        "memory_type": "SEMANTIC",
        "key": "preferred_transportation",
        "value": "driving",
        "confidence": 1.0,
        "provenance": "USER_CONFIRMED",
        "user_confirmed": True,
        "enabled": True,
        "tags": ["car", "road trip"],
        "expires_at": None,
    }

    preview = build_context_preview(request, [memory])

    assert preview["effective_preferences"]["preferred_transportation"] == "public_transit"
    assert preview["context"]["memories"] == []


def test_inferred_memory_is_visible_but_not_applied_and_expired_memory_is_excluded() -> None:
    request = ContextPreviewRequest(
        goal="Plan an unhurried city break.",
        requested_preference_keys=["travel_style"],
        memory_strategy="HYBRID_MEMORY",
        as_of=datetime(2026, 12, 6, tzinfo=timezone.utc),
    )
    inferred = {
        "id": "inferred-style",
        "memory_type": "SEMANTIC",
        "key": "travel_style",
        "value": "relaxed",
        "confidence": 0.6,
        "provenance": "AGENT_INFERRED",
        "user_confirmed": False,
        "enabled": True,
        "tags": ["unhurried", "slow"],
    }
    expired = {**inferred, "id": "expired-style", "user_confirmed": True, "expires_at": "2025-01-01T00:00:00+00:00"}

    preview = build_context_preview(request, [inferred, expired], embedder=_fake_embedder)

    assert preview["effective_preferences"] == {}
    assert [item["id"] for item in preview["context"]["memories"]] == ["inferred-style"]
    assert preview["context"]["memories"][0]["application_status"] == "INFORMATIONAL_ONLY"


def test_conflicting_confirmed_memories_require_confirmation() -> None:
    request = ContextPreviewRequest(
        goal="Compare bus travel and driving.",
        requested_preference_keys=["preferred_transportation"],
        memory_strategy="STRUCTURED_MEMORY",
        as_of=datetime(2026, 12, 6, tzinfo=timezone.utc),
    )
    base = {
        "memory_type": "SEMANTIC",
        "key": "preferred_transportation",
        "confidence": 1.0,
        "provenance": "USER_CONFIRMED",
        "user_confirmed": True,
        "enabled": True,
    }

    preview = build_context_preview(
        request,
        [{**base, "id": "drive", "value": "driving"}, {**base, "id": "bus", "value": "public_transit"}],
    )

    assert preview["effective_preferences"] == {}
    assert preview["memory_conflicts"] == [
        {"key": "preferred_transportation", "chosen_memory_id": None, "conflicting_memory_ids": ["drive", "bus"]}
    ]
    assert {item["application_status"] for item in preview["context"]["memories"]} == {
        "CONFLICT_REQUIRES_CONFIRMATION"
    }


def test_context_budget_never_discards_required_context() -> None:
    request = ContextPreviewRequest(
        goal="Plan a trip with a strict budget and dates.",
        current_request={"budget_total_minor": 100_000, "start_date": "2027-01-01"},
        messages=[{"role": "user", "content": "x" * 1000}],
        context_strategy="STRUCTURED_COMPRESSION",
        memory_strategy="NO_MEMORY",
        token_budget=128,
    )

    with pytest.raises(ContextBudgetExceeded):
        build_context_preview(request, [])


def test_context_retrieval_reports_stale_source_refresh_requirement() -> None:
    dataset, _ = load_memory_dataset()
    fixture = dataset["context_fixture"]
    request = ContextPreviewRequest(
        goal="Route lookup",
        tool_results=fixture["tool_results"],
        tool_sources=fixture["tool_sources"],
        context_strategy="STRUCTURED_COMPRESSION",
        memory_strategy="NO_MEMORY",
        token_budget=100_000,
    )

    preview = build_context_preview(request, [])

    assert preview["context"]["tool_results"][0]["source_metadata"] == fixture["tool_results"][0]["source_metadata"]
    assert preview["context"]["tool_results"][0]["data_mode"] == "SIMULATED_DATA"
    assert preview["context"]["tool_results"][0]["refresh_required_before_reliance"] is True


def test_embedding_memory_uses_local_vector_ranking_and_reports_model_metadata() -> None:
    request = ContextPreviewRequest(
        goal="Find a relaxed driving trip with museums.",
        memory_strategy="EMBEDDING_MEMORY",
        as_of=datetime(2026, 12, 6, tzinfo=timezone.utc),
    )
    records = [
        {"id": "drive", "key": "preferred_transportation", "value": "driving", "enabled": True},
        {"id": "museum", "key": "favourite_activities", "value": ["museums"], "enabled": True},
        {"id": "vegan", "key": "meal_preference", "value": "vegan", "enabled": True},
    ]

    preview = build_context_preview(request, records, embedder=_fake_embedder)

    assert {item["id"] for item in preview["context"]["memories"]} == {"drive", "museum"}
    assert set(preview["embedding_scores"]) == {"drive", "museum", "vegan"}
    assert preview["embedding_model"]["dimensions"] == 384
    assert preview["embedding_method"] == "FASTEMBED_ONNX_COSINE_TOP_2_MIN_SIM_0.15"


def test_embedding_memory_excludes_weak_similarity_candidates() -> None:
    request = ContextPreviewRequest(
        goal="A quiet leafy afternoon outside.",
        memory_strategy="EMBEDDING_MEMORY",
        as_of=datetime(2026, 12, 6, tzinfo=timezone.utc),
    )
    weak_vector = [0.1, 0.9949874371, *([0.0] * 382)]

    preview = build_context_preview(
        request,
        [{"id": "unrelated", "key": "accommodation_preference", "value": "premium", "enabled": True}],
        embedder=lambda texts: [[1.0, *([0.0] * 383)], weak_vector],
    )

    assert preview["embedding_scores"]["unrelated"] < 0.15
    assert preview["context"]["memories"] == []


def test_memory_context_comparison_covers_all_strategy_pairs_without_model_calls() -> None:
    result = evaluate_memory_context_dataset()

    assert result["dataset_scenario_count"] == 8
    assert len(result["summaries"]) == 16
    assert len(result["results"]) == 128
    assert result["model_call_count"] == 0
    assert result["live_model_validation"] == "NOT_TESTED"
    assert all(row["constraint_preservation"] for row in result["results"])
    assert all(row["stale_memory_rate"] == 0 for row in result["results"])
    summary = {
        (row["memory_strategy"], row["context_strategy"]): row
        for row in result["summaries"]
    }
    assert summary[("STRUCTURED_MEMORY", "FULL_HISTORY")]["preference_recall"] == 0.75
    assert summary[("SEMANTIC_MEMORY", "FULL_HISTORY")]["retrieval_accuracy"] == 1.0
    assert summary[("HYBRID_MEMORY", "FULL_HISTORY")]["task_success_rate"] == 0.875
    assert summary[("HYBRID_MEMORY", "RELEVANT_MEMORY_RETRIEVAL")]["mean_context_token_reduction_rate"] > 0.6
    assert summary[("HYBRID_MEMORY", "SLIDING_WINDOW")]["mean_context_token_reduction_rate"] > 0.3


def test_memory_key_aliases_are_stable() -> None:
    assert canonical_key("transportation") == "preferred_transportation"
    assert canonical_key("Default Currency") == "preferred_currency"
