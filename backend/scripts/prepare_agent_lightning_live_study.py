from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4

SCRIPT_PATH = Path(__file__).resolve()
BACKEND_ROOT = SCRIPT_PATH.parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from app.config.settings import Settings  # noqa: E402
from app.domain.schemas import TripRequest  # noqa: E402
from app.persistence.db import SessionLocal  # noqa: E402
from app.persistence.models import (  # noqa: E402
    AgentEvent,
    AgentRun,
    ModelBudgetBatch,
    ModelBudgetCampaign,
    ModelCallAttempt,
    ModelUsageLedgerEvent,
    Trip,
    TripRevision,
)
from scripts.run_live_memory_multiagent import (  # noqa: E402
    _database_usage,
    _verify_history_json,
    verify_usage_ledger_chain,
)
from scripts.run_live_planning_comparison import _balance_check, _model_catalog_check  # noqa: E402

REPO_ROOT = SCRIPT_PATH.parents[2]
PROTOCOL_PATH = (
    REPO_ROOT
    / "research"
    / "results"
    / "v1.1.0"
    / "closure-2026-12-08"
    / "AGENT_LIGHTNING_LIVE_ROLLOUT_V1_PROTOCOL.json"
)
DEFAULT_OUTPUT_DIR = Path(r"D:\workshop\dec\_voyagemind-final-critical-path")
MINIMUM_BALANCE_CUSHION_USD = Decimal("0.200000")
EXPECTED_DATABASE = "voyagemind_research_live_20261208"
EXPECTED_BRANCH = "research/final-critical-path"
PRICE_SOURCE = "https://api-docs.deepseek.com/quick_start/pricing/"


def _write_json(path: Path, payload: Mapping[str, Any]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _bind_artifact_digest(payload: Mapping[str, Any], digest: str) -> dict[str, Any]:
    """Return payload metadata with a digest of the persisted artifact itself.

    The digest must stay outside the serialized artifact to avoid a recursive hash.
    """
    bound = dict(payload)
    bound["artifact_sha256"] = digest
    return bound


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise RuntimeError(f"Expected a JSON object in {path.name}.")
    return value


def _git_identity() -> dict[str, str]:
    branch = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "branch", "--show-current"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    status = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    sha = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if branch != EXPECTED_BRANCH or status:
        raise RuntimeError("Live-study registration requires the expected branch and a clean tree.")
    return {"branch": branch, "source_sha": sha}


def _load_protocol() -> tuple[dict[str, Any], str]:
    protocol = _read_json(PROTOCOL_PATH)
    digest = hashlib.sha256(PROTOCOL_PATH.read_bytes()).hexdigest()
    if protocol.get("execution_status") != "REGISTERED_NOT_RUN":
        raise RuntimeError("The one-shot Agent Lightning protocol is not in its registered state.")
    if protocol.get("training_eligible") is not False:
        raise RuntimeError("This integration rollout must remain ineligible for training.")
    if protocol.get("agent_lightning_version") != "1.0.3":
        raise RuntimeError("The registered Agent Lightning version is not pinned to 1.0.3.")
    if Decimal(str(protocol.get("maximum_cumulative_authorized_estimate_usd"))) != Decimal(
        "1.000000"
    ):
        raise RuntimeError(
            "The cumulative estimate cap must remain within the existing authorization."
        )
    if protocol.get("external_calls") != (
        "Read-only official DeepSeek catalog/balance preflight plus exactly one DeepSeek completion "
        "if every preflight passes; no AWS, Workbench, bookings, payments, or travel-provider calls."
    ):
        raise RuntimeError("The registered external-call boundary changed.")
    return protocol, digest


def _validate_settings(protocol: Mapping[str, Any]) -> Settings:
    settings = Settings()
    database = make_url(settings.database_url)
    if database.host not in {"127.0.0.1", "localhost"} or database.database != EXPECTED_DATABASE:
        raise RuntimeError("The live study must use the isolated VoyageMind research database.")
    if (
        settings.model_mode != "LIVE_MODEL"
        or settings.model_provider != "DEEPSEEK_API"
        or settings.model_name != protocol["model"]
        or settings.api_base != protocol["api_base"]
        or settings.budget_batch_id != protocol["batch_id"]
        or settings.max_output_tokens != int(protocol["max_output_tokens"])
        or settings.model_pricing_version != protocol["pricing_version"]
        or settings.model_input_usd_per_million_tokens
        != Decimal(str(protocol["input_usd_per_million_tokens"]))
        or settings.model_output_usd_per_million_tokens
        != Decimal(str(protocol["output_usd_per_million_tokens"]))
        or settings.max_cost_usd != Decimal(str(protocol["per_run_cap_usd"]))
        or settings.max_batch_cost_usd != Decimal(str(protocol["batch_cap_usd"]))
    ):
        raise RuntimeError("Active model and budget settings do not match the registered protocol.")
    if not settings.deepseek_api_key:
        raise RuntimeError("The configured DeepSeek API credential is missing.")
    return settings


def _database_snapshot(protocol: Mapping[str, Any]) -> dict[str, Any]:
    database = _database_usage()
    history = _verify_history_json(database)
    if database["has_reserved_or_unknown_attempts"]:
        raise RuntimeError("The campaign contains a reserved or unknown model attempt.")
    if (
        Decimal(database["cumulative_reserved_usd"]) != 0
        or Decimal(database["cumulative_unknown_usd"]) != 0
    ):
        raise RuntimeError("The campaign has reserved or unknown usage.")
    cumulative_cap = Decimal(str(protocol["maximum_cumulative_authorized_estimate_usd"]))
    if (
        Decimal(database["cumulative_estimate_usd"]) + Decimal(str(protocol["batch_cap_usd"]))
        > cumulative_cap
    ):
        raise RuntimeError("The new batch would exceed the existing cumulative authorization.")
    phase_prefix = "voyagemind-v2.0-agentlightning-"
    if any(batch_id.startswith(phase_prefix) for batch_id in database["existing_batch_ids"]):
        raise RuntimeError(
            "The Agent Lightning phase already has a registered batch; refusing replay."
        )
    if (
        database["ledger_chain_valid"] is not True
        or history.get("cumulative_json_matches_current_campaign") is not True
    ):
        raise RuntimeError("The cumulative DeepSeek ledger failed reconciliation.")
    if database["cumulative_estimate_usd"] > cumulative_cap:
        raise RuntimeError("The current DeepSeek cumulative estimate exceeds its existing cap.")
    with SessionLocal() as session:
        phase_events = session.scalars(
            select(ModelUsageLedgerEvent).where(
                ModelUsageLedgerEvent.campaign_id == database["campaign_id"],
                ModelUsageLedgerEvent.provider == "DEEPSEEK_API",
                ModelUsageLedgerEvent.batch_id.like("voyagemind-v2.0-agentlightning-%"),
            )
        ).all()
    phase_totals: dict[str, dict[str, Decimal]] = {}
    for event in phase_events:
        event_batch = str(event.batch_id or "")
        totals = phase_totals.setdefault(
            event_batch,
            {"estimated": Decimal("0"), "reserved": Decimal("0"), "unknown": Decimal("0")},
        )
        totals["estimated"] += Decimal(event.estimated_delta_usd or 0)
        totals["reserved"] += Decimal(event.reserved_delta_usd or 0)
        totals["unknown"] += Decimal(event.unknown_delta_usd or 0)
    phase_held = sum(
        (
            values["estimated"] + max(Decimal("0"), values["reserved"]) + values["unknown"]
            for values in phase_totals.values()
        ),
        Decimal("0"),
    )
    batch_cap = Decimal(str(protocol["batch_cap_usd"]))
    phase_cap = Decimal(str(protocol["phase_cap_usd"]))
    if phase_held + batch_cap > phase_cap:
        raise RuntimeError("The registered Agent Lightning phase cap does not permit this batch.")
    return {
        "campaign_id": database["campaign_id"],
        "campaign_provider": database["campaign_provider"],
        "campaign_cap_usd": str(database["campaign_cap_usd"]),
        "cumulative_estimate_usd": str(database["cumulative_estimate_usd"]),
        "cumulative_reserved_usd": str(database["cumulative_reserved_usd"]),
        "cumulative_unknown_usd": str(database["cumulative_unknown_usd"]),
        "cumulative_input_tokens": database["cumulative_input_tokens"],
        "cumulative_output_tokens": database["cumulative_output_tokens"],
        "ledger_event_count": database["ledger_event_count"],
        "attempt_row_count": database["event_attempt_count"],
        "ledger_chain_valid": database["ledger_chain_valid"],
        "cumulative_json_matches_current_campaign": history[
            "cumulative_json_matches_current_campaign"
        ],
        "historical_estimate_usd": history["historical_closure_estimate_usd"],
        "phase_held_usd": str(phase_held),
        "phase_remaining_before_batch_usd": str(phase_cap - phase_held),
        "existing_batch_ids": sorted(database["existing_batch_ids"]),
    }


def _provider_preflight(settings: Settings, protocol: Mapping[str, Any]) -> dict[str, Any]:
    batch_cap = Decimal(str(protocol["batch_cap_usd"]))
    balance_evidence, available_equivalent = _balance_check(settings, batch_cap_usd=batch_cap)
    minimum_cushion = max(MINIMUM_BALANCE_CUSHION_USD, batch_cap * 2)
    if available_equivalent < minimum_cushion:
        raise RuntimeError("Read-only provider balance is below the existing safety cushion.")
    catalog_evidence = _model_catalog_check(settings)
    return {
        "balance_check": {
            "passed": True,
            "minimum_cushion_usd": str(minimum_cushion),
            "exact_balance_not_persisted": True,
            "account_console_accessed": False,
            "top_up_or_payment_setting_changed": False,
            "read_only_api_evidence": balance_evidence,
        },
        "model_catalog_check": catalog_evidence,
        "pricing_evidence": {
            "source": PRICE_SOURCE,
            "model": protocol["model"],
            "peak_input_usd_per_million_tokens": str(protocol["input_usd_per_million_tokens"]),
            "peak_output_usd_per_million_tokens": str(protocol["output_usd_per_million_tokens"]),
            "pricing_verified_at_client_date": "2026-12-08",
            "off_peak_discount_used_for_reservation": False,
        },
        "workbench_accessed": False,
        "aws_accessed": False,
        "model_completion_requests": 0,
    }


def _preflight(output_dir: Path, *, persist: bool = True) -> tuple[dict[str, Any], str]:
    protocol, protocol_sha256 = _load_protocol()
    settings = _validate_settings(protocol)
    identity = _git_identity()
    database = _database_snapshot(protocol)
    provider = _provider_preflight(settings, protocol)
    payload = {
        "study_id": protocol["study_id"],
        "status": "PREFLIGHT_PASSED_NO_COMPLETION_REQUEST",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_sha": identity["source_sha"],
        "branch": identity["branch"],
        "protocol_path": str(PROTOCOL_PATH.relative_to(REPO_ROOT)).replace("\\", "/"),
        "protocol_sha256": protocol_sha256,
        "batch_id": protocol["batch_id"],
        "task_id": protocol["task_id"],
        "information_condition": protocol["information_condition"],
        "database_snapshot": database,
        "provider_preflight": provider,
        "registered_caps": {
            "cumulative_estimate_ceiling_usd": str(
                protocol["maximum_cumulative_authorized_estimate_usd"]
            ),
            "phase_cap_usd": str(protocol["phase_cap_usd"]),
            "batch_cap_usd": str(protocol["batch_cap_usd"]),
            "per_run_cap_usd": str(protocol["per_run_cap_usd"]),
            "model_call_limit": protocol["model_call_limit"],
            "model_retry_limit": protocol["model_retry_limit"],
            "max_output_tokens": protocol["max_output_tokens"],
        },
    }
    serialized = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    if persist:
        digest = _write_json(output_dir / "AGL_LIVE_PREFLIGHT.json", payload)
        (output_dir / "AGL_LIVE_PREFLIGHT.json.sha256").write_text(
            f"{digest}  AGL_LIVE_PREFLIGHT.json\n", encoding="ascii"
        )
    return _bind_artifact_digest(payload, digest), digest


def _claim_and_create(protocol: Mapping[str, Any], preflight: Mapping[str, Any]) -> dict[str, Any]:
    request = TripRequest.model_validate(protocol["task"])
    request_json = request.model_dump(mode="json")
    batch_id = str(protocol["batch_id"])
    run_id = uuid4()
    now = datetime.now(timezone.utc)
    expected = preflight["database_snapshot"]

    with SessionLocal() as session, session.begin():
        campaign = session.scalar(
            select(ModelBudgetCampaign)
            .where(
                ModelBudgetCampaign.campaign_id == str(expected["campaign_id"]),
                ModelBudgetCampaign.provider == "DEEPSEEK_API",
            )
            .with_for_update()
        )
        if campaign is None or campaign.reconciliation_status != "READY":
            raise RuntimeError("Atomic batch preparation requires a reconciled READY campaign.")
        events = session.scalars(
            select(ModelUsageLedgerEvent)
            .where(
                ModelUsageLedgerEvent.campaign_id == campaign.campaign_id,
                ModelUsageLedgerEvent.provider == "DEEPSEEK_API",
            )
            .order_by(ModelUsageLedgerEvent.event_sequence)
        ).all()
        if not verify_usage_ledger_chain(events):
            raise RuntimeError("Atomic batch preparation found an invalid usage hash chain.")
        event_totals = (
            sum((Decimal(event.estimated_delta_usd or 0) for event in events), Decimal("0")),
            sum((Decimal(event.reserved_delta_usd or 0) for event in events), Decimal("0")),
            sum((Decimal(event.unknown_delta_usd or 0) for event in events), Decimal("0")),
        )
        campaign_totals = (
            Decimal(campaign.estimated_cost_usd or 0),
            Decimal(campaign.reserved_cost_usd or 0),
            Decimal(campaign.unknown_cost_usd or 0),
        )
        if event_totals != campaign_totals:
            raise RuntimeError("Atomic batch preparation found database/ledger totals that differ.")
        if (
            str(campaign_totals[0]) != str(expected["cumulative_estimate_usd"])
            or str(campaign_totals[1]) != str(expected["cumulative_reserved_usd"])
            or str(campaign_totals[2]) != str(expected["cumulative_unknown_usd"])
            or len(events) != int(expected["ledger_event_count"])
        ):
            raise RuntimeError("Campaign usage changed after the recorded preflight.")
        if campaign_totals[1] != 0 or campaign_totals[2] != 0:
            raise RuntimeError("Campaign reserved or unknown usage blocks preparation.")
        if session.get(ModelBudgetBatch, batch_id) is not None:
            raise RuntimeError(
                "The registered Agent Lightning batch already exists; refusing replay."
            )
        prefix = "voyagemind-v2.0-agentlightning-"
        if session.scalar(
            select(ModelBudgetBatch.batch_id)
            .where(ModelBudgetBatch.batch_id.like(f"{prefix}%"))
            .limit(1)
        ):
            raise RuntimeError(
                "An Agent Lightning phase batch already exists; refusing a second claim."
            )
        if session.scalar(
            select(ModelCallAttempt.id).where(ModelCallAttempt.batch_id == batch_id).limit(1)
        ):
            raise RuntimeError("A model attempt already exists for this registered batch.")

        batch_cap = Decimal(str(protocol["batch_cap_usd"]))
        phase_cap = Decimal(str(protocol["phase_cap_usd"]))
        if any(str(event.batch_id or "").startswith(prefix) for event in events):
            raise RuntimeError(
                "An Agent Lightning phase ledger event already exists; refusing replay."
            )
        phase_by_batch: dict[str, dict[str, Decimal]] = {}
        for event in events:
            event_batch = str(event.batch_id or "")
            if event_batch.startswith(prefix):
                totals = phase_by_batch.setdefault(
                    event_batch,
                    {
                        "estimated": Decimal("0"),
                        "reserved": Decimal("0"),
                        "unknown": Decimal("0"),
                    },
                )
                totals["estimated"] += Decimal(event.estimated_delta_usd or 0)
                totals["reserved"] += Decimal(event.reserved_delta_usd or 0)
                totals["unknown"] += Decimal(event.unknown_delta_usd or 0)
        phase_held = sum(
            (
                totals["estimated"] + max(Decimal("0"), totals["reserved"]) + totals["unknown"]
                for totals in phase_by_batch.values()
            ),
            Decimal("0"),
        )
        if phase_held + batch_cap > phase_cap:
            raise RuntimeError("The Agent Lightning phase cap changed after preflight.")
        cumulative_cap = Decimal(str(protocol["maximum_cumulative_authorized_estimate_usd"]))
        if campaign_totals[0] + batch_cap > cumulative_cap:
            raise RuntimeError(
                "The existing cumulative authorization no longer permits this batch."
            )
        if campaign_totals[0] + batch_cap > Decimal(campaign.cap_usd):
            raise RuntimeError("The existing cumulative campaign cap no longer permits this batch.")

        session.add(
            ModelBudgetBatch(
                batch_id=batch_id,
                cap_usd=batch_cap,
                reserved_cost_usd=Decimal("0"),
                estimated_cost_usd=Decimal("0"),
                unknown_cost_usd=Decimal("0"),
                input_tokens=0,
                output_tokens=0,
                campaign_id=campaign.campaign_id,
            )
        )
        trip = Trip(
            title=request.goal[:200],
            status="draft",
            archived=False,
            current_revision=1,
            request_json=request_json,
            itinerary_json=None,
        )
        session.add(trip)
        session.flush()
        session.add(
            TripRevision(
                trip_id=trip.id,
                revision_number=1,
                request_json=request_json,
                itinerary_json=None,
                reason=f"{protocol['study_id']}:{protocol['task_id']}",
            )
        )
        session.add(
            AgentRun(
                id=run_id,
                trip_id=trip.id,
                trip_revision=1,
                strategy="AGENT_LIGHTNING_NATIVE_LIVE_ROLLOUT",
                model_provider="DEEPSEEK_API",
                model_name=str(protocol["model"]),
                status="running",
                tool_call_count=0,
                model_budget_cap_usd=Decimal(str(protocol["per_run_cap_usd"])),
                reserved_cost_usd=Decimal("0"),
                unknown_cost_usd=Decimal("0"),
                budget_batch_id=batch_id,
                cancel_requested=False,
                started_at=now,
            )
        )
        session.flush()
        session.add(
            AgentEvent(
                run_id=run_id,
                event_type="run.started",
                node=str(protocol["study_id"]),
                message="Prepared one registered Agent Lightning live-model rollout.",
                data_json={
                    "study_id": protocol["study_id"],
                    "task_id": protocol["task_id"],
                    "source_sha": preflight["source_sha"],
                    "batch_id": batch_id,
                    "live_model": True,
                    "training_eligible": False,
                    "model_retry_limit": 0,
                },
            )
        )
        session.flush()
        trip_id = trip.id

    return {
        "study_id": protocol["study_id"],
        "status": "PREPARED_NOT_RUN",
        "created_at_utc": now.isoformat(),
        "source_sha": preflight["source_sha"],
        "protocol_sha256": preflight["protocol_sha256"],
        "preflight_sha256": preflight["artifact_sha256"],
        "batch_id": batch_id,
        "trip_id": str(trip_id),
        "run_id": str(run_id),
        "model_call_limit": 1,
        "model_retry_limit": 0,
        "batch_cap_usd": str(batch_cap),
        "per_run_cap_usd": str(protocol["per_run_cap_usd"]),
        "reserved_usd": "0",
        "unknown_usd": "0",
        "model_completion_requests": 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Read-only preflight and one-shot registration for the Agent Lightning live study."
    )
    parser.add_argument("--mode", choices=("preflight", "prepare"), required=True)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--preflight-file", type=Path)
    args = parser.parse_args()

    if args.mode == "preflight":
        payload, _digest = _preflight(args.output_dir)
        print(
            json.dumps(
                {
                    "status": payload["status"],
                    "source_sha": payload["source_sha"],
                    "cumulative_estimate_usd": payload["database_snapshot"][
                        "cumulative_estimate_usd"
                    ],
                    "reserved_usd": payload["database_snapshot"]["cumulative_reserved_usd"],
                    "unknown_usd": payload["database_snapshot"]["cumulative_unknown_usd"],
                    "balance_cushion_passed": payload["provider_preflight"]["balance_check"][
                        "passed"
                    ],
                    "model_catalog_passed": payload["provider_preflight"]["model_catalog_check"][
                        "model_available"
                    ],
                    "model_completion_requests": 0,
                },
                sort_keys=True,
            )
        )
        return

    if args.preflight_file is None:
        raise SystemExit("--preflight-file is required for --mode prepare.")
    prior = _read_json(args.preflight_file)
    prior_digest = hashlib.sha256(args.preflight_file.read_bytes()).hexdigest()
    prior_sidecar = Path(str(args.preflight_file) + ".sha256")
    expected_digest = prior_sidecar.read_text(encoding="ascii").split(maxsplit=1)[0]
    if expected_digest != prior_digest:
        raise SystemExit("The supplied preflight artifact does not match its SHA-256 sidecar.")
    if prior.get("status") != "PREFLIGHT_PASSED_NO_COMPLETION_REQUEST":
        raise SystemExit("The supplied preflight artifact is not a passing preflight.")
    current, _current_digest = _preflight(args.output_dir, persist=False)
    if (
        current["source_sha"] != prior["source_sha"]
        or current["protocol_sha256"] != prior["protocol_sha256"]
        or current["database_snapshot"] != prior["database_snapshot"]
    ):
        raise SystemExit(
            "Source, protocol, or campaign ledger changed since preflight; no batch was prepared."
        )
    prepared = _claim_and_create(_load_protocol()[0], current)
    prepared["preflight_artifact_sha256"] = prior_digest
    _write_json(args.output_dir / "AGL_LIVE_PREPARED.json", prepared)
    print(
        json.dumps(
            {
                "status": prepared["status"],
                "run_id": prepared["run_id"],
                "trip_id": prepared["trip_id"],
                "batch_id": prepared["batch_id"],
                "model_completion_requests": 0,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
