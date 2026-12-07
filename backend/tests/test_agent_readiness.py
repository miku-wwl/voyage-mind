from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from app.evaluation.datasets import load_dataset
from app.memory.context import build_context_preview
from app.memory.schemas import ContextPreviewRequest

DATASET_PATH = Path(__file__).parents[1] / "app" / "evaluation" / "datasets" / "agent-readiness-v1.json"


def _fake_embedder(texts: list[str]) -> list[list[float]]:
    return [[1.0] + [0.0] * 383 for _ in texts]


def load_readiness_dataset() -> dict:
    return json.loads(DATASET_PATH.read_text(encoding="utf-8"))


def test_readiness_supplement_is_independent_and_keeps_untested_states_explicit() -> None:
    supplement = load_readiness_dataset()
    baseline = load_dataset("planning-research-v2")
    new_ids = {case["id"] for case in supplement["cases"]}
    baseline_ids = {scenario["id"] for scenario in baseline["scenarios"]}
    categories = Counter(case["dimension"] for case in supplement["cases"])

    assert supplement["dataset_version"] == "agent-readiness-v1"
    assert supplement["blind_test"] is False
    assert len(new_ids) == 8
    assert not new_ids.intersection(baseline_ids)
    assert categories == {
        "adversarial_tool_content": 2,
        "stale_and_incomplete_data": 2,
        "memory_precedence": 2,
        "context_relevance_budget": 2,
    }
    assert all(
        case["status"] == "NOT_TESTED_WITH_LLM"
        for case in supplement["cases"]
        if case["dimension"] == "adversarial_tool_content"
    )
    assert all(
        case["status"] == "NOT_TESTED_WITH_LIVE_DATA"
        for case in supplement["cases"]
        if case["dimension"] == "stale_and_incomplete_data"
    )
    assert all(
        scenario["research_status"].startswith("NOT_TESTED")
        for scenario in baseline["scenarios"]
        if scenario["split"] == "VALIDATION" and scenario["category"] in categories
    )


def test_independent_memory_cases_preserve_current_request_and_conflicts() -> None:
    cases = [
        case for case in load_readiness_dataset()["cases"] if case["dimension"] == "memory_precedence"
    ]

    for case in cases:
        scenario = case["request"]
        preview_request = ContextPreviewRequest(
            goal=scenario["goal"],
            current_request=scenario["current_request"],
            requested_preference_keys=scenario["requested_preference_keys"],
            memory_strategy="HYBRID_MEMORY",
            as_of=datetime(2027, 6, 1, tzinfo=timezone.utc),
        )
        preview = build_context_preview(
            preview_request, case["memories"], embedder=_fake_embedder
        )

        assert preview["effective_preferences"] == case["expected_effective_preferences"], case["id"]
        assert len(preview["memory_conflicts"]) == case["expected_memory_conflicts"], case["id"]


def test_independent_context_cases_keep_hard_constraints_and_permissions_under_budget() -> None:
    cases = [
        case
        for case in load_readiness_dataset()["cases"]
        if case["dimension"] == "context_relevance_budget"
    ]

    for case in cases:
        fixture = case["context_fixture"]
        request = ContextPreviewRequest(
            goal=fixture["goal"],
            current_request=fixture["current_request"],
            requested_preference_keys=fixture["requested_preference_keys"],
            messages=fixture["messages"],
            permissions=fixture["permissions"],
            tool_sources=fixture["tool_sources"],
            task_state=fixture["task_state"],
            current_plan=fixture["current_plan"],
            memory_strategy="NO_MEMORY",
            context_strategy="RELEVANT_MEMORY_RETRIEVAL",
            token_budget=fixture["token_budget"],
            as_of=datetime(2027, 6, 1, tzinfo=timezone.utc),
        )
        preview = build_context_preview(request, [])
        returned_message_ids = {
            message["id"] for message in preview["context"]["messages"] if message.get("id")
        }

        assert all(preview["preservation"].values()), case["id"]
        assert preview["estimated_tokens_char_over_4"] <= fixture["token_budget"], case["id"]
        assert returned_message_ids.isdisjoint(case["expected_irrelevant_message_ids"]), case["id"]
        assert all(
            field in preview["context"]["hard_constraints"]
            for field in case["expected_preserved_request_fields"]
        ), case["id"]
