from __future__ import annotations

from scripts.prepare_agent_lightning_live_study import _bind_artifact_digest
from scripts.run_agent_lightning_live_probe import _clean_events


def test_preflight_digest_is_bound_without_changing_hashed_payload() -> None:
    payload = {"status": "PREFLIGHT_PASSED_NO_COMPLETION_REQUEST"}

    bound = _bind_artifact_digest(payload, "verified-sha256")

    assert bound["artifact_sha256"] == "verified-sha256"
    assert "artifact_sha256" not in payload


def test_live_model_usage_event_is_preserved_and_secrets_are_removed() -> None:
    events = _clean_events(
        [
            {
                "event_type": "voyagemind_live_model_usage",
                "data": {
                    "attempt_id": "attempt-1",
                    "input_tokens": 120,
                    "output_tokens": 32,
                    "estimated_cost_usd": "0.000123",
                    "api_key": "must-not-be-preserved",
                },
            }
        ]
    )

    assert len(events) == 1
    assert events[0]["event_type"] == "voyagemind_live_model_usage"
    assert events[0]["data"]["input_tokens"] == 120
    assert events[0]["data"]["estimated_cost_usd"] == "0.000123"
    assert events[0]["data"]["api_key"] == "[REDACTED]"


def test_unregistered_agent_event_types_are_not_written_to_trace() -> None:
    events = _clean_events(
        [
            {
                "event_type": "tool_call",
                "data": {"tool_name": "voyagemind.optimize_itinerary"},
            },
            {
                "event_type": "unregistered_debug_dump",
                "data": {"prompt": "private content", "token": "secret"},
            },
        ]
    )

    assert events == [
        {
            "event_type": "tool_call",
            "data": {"tool_name": "voyagemind.optimize_itinerary"},
        }
    ]
