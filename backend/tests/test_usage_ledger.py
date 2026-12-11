from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from app.agent.budget import _sanitize_response_value
from app.agent.provider import _operation_key
from maintenance import import_historical_usage
from maintenance.import_historical_usage import (
    _load_and_verify_manifest,
    _manifest_sha256,
    plan_import,
)


def test_historical_usage_manifest_matches_preserved_evidence() -> None:
    manifest_path = (
        Path(__file__).resolve().parents[2]
        / "backend/maintenance/CUMULATIVE_USAGE_IMPORT_MANIFEST.json"
    )
    plan = plan_import(manifest_path)
    assert plan["providers"]["DEEPSEEK_API"]["attempt_count"] == 218
    assert plan["providers"]["DEEPSEEK_API"]["estimated_cost_usd"] == "0.212263"
    assert plan["providers"]["AWS_BEDROCK"]["unknown_cost_usd"] == "0.011583"
    assert plan["referenced_result_artifact_count"] == 31
    assert plan["apply_required"] is True
    assert (
        plan["manifest_sha256"]
        == "68230dbcda47dd737fadfce077637511d008c9315ec8bb5cde42adf2d22246d6"
    )


def test_manifest_digest_is_stable_across_checkout_line_endings() -> None:
    assert _manifest_sha256(b'{"campaign_id":"sample"}\n') == _manifest_sha256(
        b'{"campaign_id":"sample"}\r\n'
    )


def test_historical_manifest_rejects_unallowlisted_source_path(tmp_path: Path) -> None:
    repository_manifest = (
        Path(__file__).resolve().parents[2]
        / "backend/maintenance/CUMULATIVE_USAGE_IMPORT_MANIFEST.json"
    )
    manifest = json.loads(repository_manifest.read_text(encoding="utf-8"))
    manifest["sources"][0]["path"] = "research/results/v1.1.0/../../README.md"
    untrusted_manifest = tmp_path / "manifest.json"
    untrusted_manifest.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="fixed import allowlist"):
        _load_and_verify_manifest(untrusted_manifest)


def test_historical_import_recovers_all_registered_blobs_without_reading_working_copies(
    monkeypatch,
) -> None:
    manifest_path = (
        Path(__file__).resolve().parents[2]
        / "backend/maintenance/CUMULATIVE_USAGE_IMPORT_MANIFEST.json"
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = manifest["sources"] + manifest["referenced_result_artifacts"]
    assert len(assets) == 35

    original_read_bytes = Path.read_bytes

    def reject_working_copy_reads(path: Path) -> bytes:
        if "historical-usage" in path.parts:
            raise AssertionError("Historical source bytes must come from the pinned Git archive.")
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", reject_working_copy_reads)
    working_copy_dir = manifest_path.parents[1] / "data/historical-usage"
    before = (
        {path.name for path in working_copy_dir.iterdir()} if working_copy_dir.exists() else set()
    )
    for asset in assets:
        recovered = import_historical_usage._historical_bytes(asset["path"], asset["sha256"])
        assert import_historical_usage._sha256(recovered) == asset["sha256"]
    assert before == (
        {path.name for path in working_copy_dir.iterdir()} if working_copy_dir.exists() else set()
    )


def test_historical_import_rejects_missing_or_mismatched_archive_tag(monkeypatch) -> None:
    monkeypatch.setattr(import_historical_usage, "PINNED_TAG", "missing-v2.2.0-test-tag")
    import_historical_usage._pinned_commit.cache_clear()
    with pytest.raises(ValueError, match="Cannot read pinned historical evidence"):
        import_historical_usage._pinned_commit()

    monkeypatch.setattr(import_historical_usage, "PINNED_TAG", "v2.2.0")
    monkeypatch.setattr(import_historical_usage, "PINNED_COMMIT", "0" * 40)
    import_historical_usage._pinned_commit.cache_clear()
    with pytest.raises(ValueError, match="expected"):
        import_historical_usage._pinned_commit()
    import_historical_usage._pinned_commit.cache_clear()


def test_historical_import_rejects_archive_path_traversal() -> None:
    with pytest.raises(ValueError, match="fixed import allowlist"):
        import_historical_usage._git_blob_bytes("research/results/v1.1.0/../../README.md")


def test_response_evidence_redacts_credentials() -> None:
    github_token = "ghp" + "_" + "1" * 36
    aws_access_token = "AKIA" + "1" * 16
    bearer_test_marker = "synthetic-test-bearer-placeholder"
    api_key_test_marker = "synthetic-test-api-key-placeholder"
    basic_test_marker = base64.b64encode(bearer_test_marker.encode()).decode("ascii")
    sanitized = _sanitize_response_value(
        {
            "visible_content": (
                "Use sk-" + api_key_test_marker + " and " + "Bearer " + bearer_test_marker + " "
                "Also Basic " + basic_test_marker + ", "
                f"{github_token}, {aws_access_token}, "
                "and https://alice:secret-pass@example.test/path."
            ),
            "api_key": "must-not-persist",
            "session_token": "must-not-persist-either",
            "aws_secret_access_key": "must-not-persist-either",
            "private_key": "must-not-persist-either",
            "input_tokens": 123,
        }
    )
    assert ("sk-" + api_key_test_marker) not in sanitized["visible_content"]
    assert "abcdef0123456789" not in sanitized["visible_content"]
    assert bearer_test_marker not in sanitized["visible_content"]
    assert basic_test_marker not in sanitized["visible_content"]
    assert github_token not in sanitized["visible_content"]
    assert aws_access_token not in sanitized["visible_content"]
    assert "secret-pass" not in sanitized["visible_content"]
    assert sanitized["api_key"] == "[REDACTED]"
    assert sanitized["session_token"] == "[REDACTED]"
    assert sanitized["aws_secret_access_key"] == "[REDACTED]"
    assert sanitized["private_key"] == "[REDACTED]"
    assert sanitized["input_tokens"] == 123


def test_response_string_redaction_preserves_json_syntax_and_private_key_blocks() -> None:
    sanitized = _sanitize_response_value(
        '{"session_token":"sensitive-value","count":2} '
        "-----BEGIN PRIVATE KEY-----\nprivate-body\n-----END PRIVATE KEY-----"
    )
    json_text = sanitized.split(" [REDACTED]")[0]
    assert json.loads(json_text) == {"session_token": "[REDACTED]", "count": 2}
    assert "private-body" not in sanitized


def test_operation_key_is_stable_for_identical_requests() -> None:
    request = {"messages": [{"role": "user", "content": "Plan Auckland to Rotorua."}]}
    first = _operation_key("draft_candidate", request)
    second = _operation_key("draft_candidate", request)
    changed = _operation_key(
        "draft_candidate",
        {"messages": [{"role": "user", "content": "Plan Auckland to Wellington."}]},
    )
    assert first == second
    assert first != changed
    assert len(first) == 64
