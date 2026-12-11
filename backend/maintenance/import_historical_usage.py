from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from decimal import Decimal
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
MAINTENANCE_DIR = BACKEND_ROOT / "maintenance"
DEFAULT_MANIFEST = MAINTENANCE_DIR / "CUMULATIVE_USAGE_IMPORT_MANIFEST.json"
CAMPAIGN_ID = "voyagemind-research-2026-12-07"
PINNED_TAG = "v2.2.0"
PINNED_COMMIT = "69c20a9ec6167f2f309b5da6a8e8035888205470"
EXPECTED_MANIFEST_SHA256 = "68230dbcda47dd737fadfce077637511d008c9315ec8bb5cde42adf2d22246d6"
HISTORICAL_IMPORT_PREFIX = "research/results/v1.1.0/"
HISTORICAL_SOURCE_PATHS = (
    f"{HISTORICAL_IMPORT_PREFIX}DEEPSEEK_MODEL_USAGE_LEDGER.json",
    f"{HISTORICAL_IMPORT_PREFIX}AWS_MODEL_USAGE_LEDGER_AFTER_CORRECTION.json",
    f"{HISTORICAL_IMPORT_PREFIX}AWS_COST_EXPLORER_FINAL.json",
    f"{HISTORICAL_IMPORT_PREFIX}SHA256SUMS.txt",
)
RESULT_FILE_KEYS = {
    "result_file": "result_sha256",
    "csv_file": "csv_sha256",
    "raw_snapshot_file": "raw_snapshot_sha256",
    "initial_progress_file": "initial_progress_sha256",
}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _manifest_sha256(manifest_bytes: bytes) -> str:
    """Hash the registered JSON manifest independently of checkout line endings."""
    return _sha256(manifest_bytes.replace(b"\r\n", b"\n"))


def _git(*args: str) -> bytes:
    result = subprocess.run(
        ["git", "-C", str(REPO_ROOT), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode:
        message = result.stderr.decode("utf-8", "replace").strip()
        raise ValueError(
            f"Cannot read pinned historical evidence ({PINNED_TAG}): {message}. "
            f"Fetch the {PINNED_TAG} tag and its Git objects (for example, "
            "`git fetch --tags origin`) or use a full Git clone."
        )
    return result.stdout


@lru_cache(maxsize=1)
def _pinned_commit() -> str:
    commit = _git("rev-parse", "--verify", f"{PINNED_TAG}^{{commit}}").decode().strip()
    if commit != PINNED_COMMIT:
        raise ValueError(f"Tag {PINNED_TAG} resolves to {commit}, expected {PINNED_COMMIT}.")
    return commit


def _validate_archive_path(value: str) -> str:
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        raise ValueError("Historical evidence path is outside the fixed import allowlist.")
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or any(part in {"", ".", ".."} for part in value.split("/"))
    ):
        raise ValueError("Historical evidence path is outside the fixed import allowlist.")
    if value not in HISTORICAL_SOURCE_PATHS:
        if path.parent.as_posix() != HISTORICAL_IMPORT_PREFIX.rstrip("/"):
            raise ValueError("Historical evidence path is outside the fixed import allowlist.")
    return value


@lru_cache(maxsize=128)
def _git_blob_bytes(value: str) -> bytes:
    path = _validate_archive_path(value)
    commit = _pinned_commit()
    oid = _git("rev-parse", "--verify", f"{commit}:{path}").decode().strip()
    if not re.fullmatch(r"[0-9a-f]{40,64}", oid):
        raise ValueError(f"Pinned historical path is not a Git blob: {path}")
    return _git("cat-file", "blob", oid)


def _historical_bytes(path: str, expected_sha256: str) -> bytes:
    """Return the historically recorded checkout bytes from a fixed v2.2.0 blob."""
    blob = _git_blob_bytes(path)
    if _sha256(blob) == expected_sha256:
        return blob
    canonical_lf = blob.replace(b"\r\n", b"\n")
    reconstructed_crlf = canonical_lf.replace(b"\n", b"\r\n")
    if _sha256(reconstructed_crlf) == expected_sha256:
        return reconstructed_crlf
    raise ValueError(f"Historical evidence checksum does not match its pinned Git blob: {path}")


def _json(data: bytes) -> dict[str, Any]:
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError("Historical usage source must contain a JSON object.")
    return value


def _referenced_result_artifacts(deepseek: dict[str, Any]) -> list[dict[str, str]]:
    artifacts: dict[str, dict[str, str]] = {}

    def visit(value: object) -> None:
        if isinstance(value, dict):
            for filename_key, hash_key in RESULT_FILE_KEYS.items():
                filename = value.get(filename_key)
                if not isinstance(filename, str):
                    continue
                expected = value.get(hash_key)
                if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
                    raise ValueError(
                        f"DeepSeek usage ledger omits a valid {hash_key} for {filename}."
                    )
                path = _validate_archive_path(HISTORICAL_IMPORT_PREFIX + filename)
                _historical_bytes(path, expected)
                entry = {"path": path, "sha256": expected}
                previous = artifacts.setdefault(path, entry)
                if previous != entry:
                    raise ValueError(f"DeepSeek result artifact has conflicting hashes: {filename}")
            for item in value.values():
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit(deepseek)
    return [artifacts[path] for path in sorted(artifacts)]


def derive_historical_manifest(expected_sources: list[dict[str, str]]) -> dict[str, Any]:
    source_bytes = {
        item["path"]: _historical_bytes(item["path"], item["sha256"]) for item in expected_sources
    }
    deepseek = _json(source_bytes[HISTORICAL_SOURCE_PATHS[0]])
    aws = _json(source_bytes[HISTORICAL_SOURCE_PATHS[1]])
    cost_explorer = _json(source_bytes[HISTORICAL_SOURCE_PATHS[2]])
    deepseek_batches = [deepseek["campaign"], *deepseek["additional_batches"]]
    batches = [
        {
            "batch_id": item["batch_id"],
            "estimated_cost_usd": str(Decimal(str(item.get("estimated_cost_usd", "0")))),
            "unknown_cost_usd": str(Decimal(str(item.get("unknown_cost_usd", "0")))),
            "attempt_count": int(item.get("attempt_count", item.get("model_calls", 0))),
            "input_tokens": int(item.get("input_tokens", 0)),
            "output_tokens": int(item.get("output_tokens", 0)),
        }
        for item in deepseek_batches
    ]
    deepseek_totals = {
        "cap_usd": "1.000000",
        "estimated_cost_usd": str(
            sum((Decimal(row["estimated_cost_usd"]) for row in batches), Decimal("0"))
        ),
        "unknown_cost_usd": str(
            sum((Decimal(row["unknown_cost_usd"]) for row in batches), Decimal("0"))
        ),
        "attempt_count": sum(row["attempt_count"] for row in batches),
        "input_tokens": sum(row["input_tokens"] for row in batches),
        "output_tokens": sum(row["output_tokens"] for row in batches),
        "batches": batches,
    }
    aws_unknown = sum(
        (Decimal(str(item.get("unknown_cost_usd", "0"))) for item in aws["attempts"]),
        Decimal("0"),
    )
    aws_operations = Decimal(str(cost_explorer["query_cost_estimate_usd_total"]))
    sources = [
        {"path": path, "sha256": _sha256(source_bytes[path])} for path in HISTORICAL_SOURCE_PATHS
    ]
    return {
        "schema_version": 2,
        "campaign_id": CAMPAIGN_ID,
        "purpose": "One-time import of historical evidence into the cumulative provider budget ledger.",
        "accounting_basis": "Token-priced estimates and unresolved holds; no transaction-level billing claim.",
        "sources": sources,
        "referenced_result_artifacts": _referenced_result_artifacts(deepseek),
        "providers": {
            "DEEPSEEK_API": {
                **deepseek_totals,
                "source_path": sources[0]["path"],
                "billing_reconciliation_status": deepseek["billing_reconciliation_status"],
            },
            "AWS_BEDROCK": {
                "cap_usd": "4.000000",
                "estimated_cost_usd": str(aws_operations),
                "unknown_cost_usd": str(aws_unknown),
                "attempt_count": len(aws["attempts"]),
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_explorer_query_count": int(cost_explorer["query_count_for_campaign"]),
                "cost_explorer_cost_usd": str(aws_operations),
                "bedrock_unknown_attempts": [
                    {
                        "attempt_id": item["attempt_id"],
                        "unknown_cost_usd": str(Decimal(str(item["unknown_cost_usd"]))),
                        "failure_type": item["failure_type"],
                    }
                    for item in aws["attempts"]
                ],
                "source_paths": [sources[1]["path"], sources[2]["path"]],
                "billing_reconciliation_status": aws["billing_reconciliation_status"],
            },
        },
    }


def _load_and_verify_manifest(manifest_path: Path) -> tuple[dict[str, Any], str]:
    manifest_bytes = manifest_path.read_bytes()
    manifest = _json(manifest_bytes)
    if manifest.get("campaign_id") != CAMPAIGN_ID:
        raise ValueError("Historical manifest campaign id does not match the application campaign.")
    sources = manifest.get("sources")
    if not isinstance(sources, list) or [
        source.get("path") if isinstance(source, dict) else None for source in sources
    ] != list(HISTORICAL_SOURCE_PATHS):
        raise ValueError(
            "Historical manifest contains a source outside the fixed import allowlist."
        )
    for source in sources:
        expected = source.get("sha256")
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError("Historical manifest contains an invalid source checksum.")
        _historical_bytes(source["path"], expected)
    manifest_hash = _manifest_sha256(manifest_bytes)
    if manifest_hash != EXPECTED_MANIFEST_SHA256:
        raise ValueError(
            "Historical import manifest does not match the authorized immutable digest."
        )
    derived = derive_historical_manifest(sources)
    if manifest != derived:
        raise ValueError("Historical manifest totals do not match the preserved source ledgers.")
    ds = manifest["providers"]["DEEPSEEK_API"]
    aws = manifest["providers"]["AWS_BEDROCK"]
    if (ds["estimated_cost_usd"], ds["attempt_count"], ds["input_tokens"], ds["output_tokens"]) != (
        "0.212263",
        218,
        476555,
        57661,
    ):
        raise ValueError("DeepSeek history does not match the audited cumulative totals.")
    if (aws["estimated_cost_usd"], aws["unknown_cost_usd"], aws["attempt_count"]) != (
        "0.04",
        "0.011583",
        2,
    ):
        raise ValueError("AWS history does not match the audited cumulative totals.")
    return manifest, manifest_hash


def plan_import(manifest_path: Path) -> dict:
    manifest, manifest_hash = _load_and_verify_manifest(manifest_path)
    return {
        "campaign_id": CAMPAIGN_ID,
        "manifest_sha256": manifest_hash,
        "referenced_result_artifact_count": len(manifest["referenced_result_artifacts"]),
        "providers": {
            provider: {
                "cap_usd": value["cap_usd"],
                "estimated_cost_usd": value["estimated_cost_usd"],
                "unknown_cost_usd": value["unknown_cost_usd"],
                "attempt_count": value["attempt_count"],
                "input_tokens": value["input_tokens"],
                "output_tokens": value["output_tokens"],
            }
            for provider, value in manifest["providers"].items()
        },
        "apply_required": True,
    }


def apply_import(manifest_path: Path) -> dict:
    from sqlalchemy import select

    from app.agent.usage_ledger import append_usage_event
    from app.persistence.db import SessionLocal
    from app.persistence.models import ModelBudgetBatch, ModelBudgetCampaign, ModelUsageLedgerEvent

    manifest, manifest_hash = _load_and_verify_manifest(manifest_path)
    outcomes = {}
    with SessionLocal() as session, session.begin():
        for provider, values in manifest["providers"].items():
            campaign = session.scalar(
                select(ModelBudgetCampaign)
                .where(
                    ModelBudgetCampaign.campaign_id == CAMPAIGN_ID,
                    ModelBudgetCampaign.provider == provider,
                )
                .with_for_update()
            )
            if campaign is None:
                raise RuntimeError(
                    f"Migration did not create the authorized {provider} budget pool."
                )
            if Decimal(campaign.cap_usd) != Decimal(values["cap_usd"]):
                raise RuntimeError(f"Database cap for {provider} differs from the authorized cap.")
            if campaign.reconciliation_status == "READY":
                if campaign.source_manifest_sha256 != manifest_hash:
                    raise RuntimeError(
                        f"{provider} history is already reconciled from another manifest."
                    )
                outcomes[provider] = "already-imported"
                continue
            if campaign.reconciliation_status != "PENDING":
                raise RuntimeError(f"{provider} campaign is not in the initial import state.")
            existing_events = session.scalar(
                select(ModelUsageLedgerEvent.id)
                .where(
                    ModelUsageLedgerEvent.campaign_id == CAMPAIGN_ID,
                    ModelUsageLedgerEvent.provider == provider,
                )
                .limit(1)
            )
            if existing_events is not None:
                raise RuntimeError(
                    f"{provider} has ledger events but is still pending reconciliation."
                )

            if provider == "DEEPSEEK_API":
                source = values["source_path"]
                source_hash = next(
                    item["sha256"] for item in manifest["sources"] if item["path"] == source
                )
                for row in values["batches"]:
                    append_usage_event(
                        session,
                        campaign,
                        idempotency_key=f"historical:{CAMPAIGN_ID}:{provider}:{row['batch_id']}",
                        event_type="HISTORICAL_IMPORT",
                        estimated_delta_usd=Decimal(row["estimated_cost_usd"]),
                        evidence_ref=f"{source}#batch={row['batch_id']}",
                        evidence_sha256=source_hash,
                        input_tokens=row["input_tokens"],
                        output_tokens=row["output_tokens"],
                        batch_id=row["batch_id"],
                        details={
                            "attempt_count": row["attempt_count"],
                            "source_billing_basis": "TOKEN_USAGE_ESTIMATE",
                            "transaction_level_statement": False,
                        },
                    )
            else:
                aws_sources = [
                    item for item in manifest["sources"] if item["path"] in values["source_paths"]
                ]
                evidence_hash = hashlib.sha256(
                    "|".join(item["sha256"] for item in aws_sources).encode("ascii")
                ).hexdigest()
                append_usage_event(
                    session,
                    campaign,
                    idempotency_key=f"historical:{CAMPAIGN_ID}:{provider}:aws-cumulative-summary",
                    event_type="HISTORICAL_IMPORT",
                    estimated_delta_usd=Decimal(values["estimated_cost_usd"]),
                    unknown_delta_usd=Decimal(values["unknown_cost_usd"]),
                    evidence_ref=";".join(values["source_paths"]),
                    evidence_sha256=evidence_hash,
                    details={
                        "cost_explorer_query_count": values["cost_explorer_query_count"],
                        "cost_explorer_cost_usd": values["cost_explorer_cost_usd"],
                        "bedrock_unknown_attempts": values["bedrock_unknown_attempts"],
                        "billing_reconciliation_status": values["billing_reconciliation_status"],
                        "unknown_cost_blocks_future_provider_calls": True,
                    },
                )

            campaign.estimated_cost_usd = Decimal(values["estimated_cost_usd"])
            campaign.unknown_cost_usd = Decimal(values["unknown_cost_usd"])
            campaign.input_tokens = int(values["input_tokens"])
            campaign.output_tokens = int(values["output_tokens"])
            campaign.source_manifest_sha256 = manifest_hash
            campaign.reconciliation_status = "READY"
            for row in values.get("batches", []):
                batch = session.get(ModelBudgetBatch, row["batch_id"])
                if batch is not None and batch.campaign_id in (None, CAMPAIGN_ID):
                    batch.campaign_id = CAMPAIGN_ID
            outcomes[provider] = "imported"
    return {"campaign_id": CAMPAIGN_ID, "manifest_sha256": manifest_hash, "outcomes": outcomes}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Verify or import VoyageMind historical model usage from the pinned v2.2.0 Git archive."
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument(
        "--apply", action="store_true", help="Write the one-time import to PostgreSQL."
    )
    args = parser.parse_args()
    if args.apply and str(BACKEND_ROOT) not in sys.path:
        sys.path.insert(0, str(BACKEND_ROOT))
    if args.apply:
        print(json.dumps(apply_import(args.manifest), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(plan_import(args.manifest), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
