from __future__ import annotations

import argparse
import json
import os
import subprocess
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select

from app.agent.budget import CAMPAIGN_ID
from app.agent.usage_ledger import verify_usage_ledger_chain
from app.config.settings import Settings, live_provider_configuration_blockers
from app.evaluation.datasets import dataset_sha256
from app.evaluation.dspy_optimization import (
    DSPY_TARGET_LABEL_PROTOCOL,
    MAX_MODEL_OUTPUT_TOKENS,
    build_budget_guarded_dspy_lm,
    build_dspy_constraint_program,
    build_dspy_examples,
    build_dspy_gepa_optimizer,
    build_dspy_optimization_plan,
    dspy_constraint_extraction_metric,
)
from app.persistence.db import SessionLocal
from app.persistence.models import (
    AgentEvent,
    AgentRun,
    ModelBudgetBatch,
    ModelBudgetCampaign,
    ModelCallAttempt,
    ModelUsageLedgerEvent,
)

DEEPSEEK_BALANCE_ENDPOINT = "https://api.deepseek.com/user/balance"
DEEPSEEK_MODELS_ENDPOINT = "https://api.deepseek.com/models"
DEEPSEEK_PRICE_VERSION = "deepseek-v4.1-flash-1017-peak-2026-12-08"
DSPY_RUN_CAP_USD = Decimal("0.100000")
DSPY_BATCH_CAP_USD = Decimal("0.100000")
DSPY_OPTIMIZER_MODEL_CALLS = 20
DSPY_VALIDATION_MODEL_CALLS = 52
DSPY_MAX_MODEL_CALLS = DSPY_OPTIMIZER_MODEL_CALLS + DSPY_VALIDATION_MODEL_CALLS
DSPY_MAX_OUTPUT_TOKENS = 256


def _source_sha() -> str:
    dirty = subprocess.run(
        ["git", "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if dirty:
        raise RuntimeError("Commit all source and dataset changes before running DSPy optimization.")
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()


def _score(program: Any, examples: list[Any], lm: Any) -> dict[str, Any]:
    import dspy  # type: ignore[import-not-found, import-untyped]

    scores = []
    with dspy.context(lm=lm):
        for example in examples:
            prediction = program(task_goal=example.task_goal)
            scores.append(dspy_constraint_extraction_metric(example, prediction))
    return {
        "example_count": len(scores),
        "mean_constraint_field_accuracy": round(sum(scores) / max(1, len(scores)), 4),
        "scorable_field_count": 13,
    }


def _build_ready_manifest(output_path: Path) -> dict[str, Any]:
    """Validate the frozen source, queued ledger run, and bounded GEPA setup without calling a model."""
    source_sha = _source_sha()
    run_id_text = os.environ.get("VOYAGEMIND_DSPY_RUN_ID", "").strip()
    if not run_id_text:
        raise RuntimeError("A persisted DSPY_GEPA_RESEARCH AgentRun ID is required.")
    try:
        run_id = UUID(run_id_text)
    except ValueError:
        raise RuntimeError("VOYAGEMIND_DSPY_RUN_ID must be a UUID.") from None

    project_settings = Settings()
    blockers = live_provider_configuration_blockers(project_settings)
    if blockers:
        raise RuntimeError("DSPy provider is not ready: " + " ".join(blockers))
    if project_settings.model_provider not in {"DEEPSEEK_API", "OPENAI_COMPATIBLE", "LOCAL_MODEL"}:
        raise RuntimeError("DSPy adapter supports DeepSeek, OpenAI-compatible, or local providers only.")
    if project_settings.model_provider == "DEEPSEEK_API":
        if (project_settings.api_base or "https://api.deepseek.com").rstrip("/") != "https://api.deepseek.com":
            raise RuntimeError("DeepSeek DSPy runs are restricted to the official API endpoint.")
        if not project_settings.deepseek_api_key:
            raise RuntimeError("The official DeepSeek API key is not configured.")
        if (
            project_settings.model_name != "deepseek-flash"
            or project_settings.model_input_usd_per_million_tokens != Decimal("0.30")
            or project_settings.model_output_usd_per_million_tokens != Decimal("1.20")
            or project_settings.model_pricing_version != DEEPSEEK_PRICE_VERSION
        ):
            raise RuntimeError("DeepSeek DSPy requires the versioned peak-price card for deepseek-flash.")

    with SessionLocal() as session:
        ledger_run = session.get(AgentRun, run_id)
        if ledger_run is None:
            raise RuntimeError("The DSPy campaign ledger run does not exist.")
        if ledger_run.strategy != "DSPY_GEPA_RESEARCH" or ledger_run.status != "queued":
            raise RuntimeError("The run must be a queued DSPY_GEPA_RESEARCH ledger record.")
        if ledger_run.model_provider != project_settings.model_provider or ledger_run.model_name != project_settings.model_name:
            raise RuntimeError("The configured provider/model does not match the registered research run.")
        if ledger_run.budget_batch_id != project_settings.budget_batch_id:
            raise RuntimeError("The configured batch does not match the registered research run.")
        registered_run_cap = str(ledger_run.model_budget_cap_usd)
        registered_batch_id = ledger_run.budget_batch_id
        campaign = session.scalar(
            select(ModelBudgetCampaign).where(
                ModelBudgetCampaign.campaign_id == CAMPAIGN_ID,
                ModelBudgetCampaign.provider == project_settings.model_provider,
            )
        )
        batch = session.get(ModelBudgetBatch, registered_batch_id)
        if campaign is None or campaign.reconciliation_status != "READY":
            raise RuntimeError("The cumulative provider campaign is not reconciled and ready.")
        usage_events = session.scalars(
            select(ModelUsageLedgerEvent)
            .where(
                ModelUsageLedgerEvent.campaign_id == campaign.campaign_id,
                ModelUsageLedgerEvent.provider == campaign.provider,
            )
            .order_by(ModelUsageLedgerEvent.event_sequence)
        ).all()
        if not verify_usage_ledger_chain(usage_events):
            raise RuntimeError("The cumulative provider usage ledger failed integrity verification.")
        if Decimal(campaign.unknown_cost_usd or 0) > 0 or Decimal(campaign.reserved_cost_usd or 0) > 0:
            raise RuntimeError("Unknown or reserved campaign usage blocks DSPy readiness.")
        campaign_used = (
            Decimal(campaign.estimated_cost_usd or 0)
            + Decimal(campaign.reserved_cost_usd or 0)
            + Decimal(campaign.unknown_cost_usd or 0)
        )
        if Decimal(campaign.cap_usd) > Decimal("1.000000"):
            raise RuntimeError("The campaign ledger cap exceeds the user's USD 1.00 authorization.")
        if Decimal(ledger_run.model_budget_cap_usd) != DSPY_RUN_CAP_USD:
            raise RuntimeError("This registered DSPy pilot has an exact USD 0.10 run cap.")
        if campaign_used + DSPY_RUN_CAP_USD > min(Decimal(campaign.cap_usd), Decimal("1.000000")):
            raise RuntimeError("The registered DSPy run cap exceeds remaining campaign authorization.")
        if batch is None or batch.campaign_id != CAMPAIGN_ID:
            raise RuntimeError("The registered DSPy batch is missing or belongs to another campaign.")
        if Decimal(batch.cap_usd) != project_settings.max_batch_cost_usd:
            raise RuntimeError("The configured batch cap does not match the registered database batch cap.")
        if Decimal(batch.cap_usd) != DSPY_BATCH_CAP_USD:
            raise RuntimeError("This registered DSPy pilot has an exact USD 0.10 batch cap.")
        if project_settings.max_batch_cost_usd <= 0 or Decimal(registered_run_cap) <= 0:
            raise RuntimeError("DSPy run and batch caps must be positive before readiness.")
        if campaign_used + DSPY_BATCH_CAP_USD > min(Decimal(campaign.cap_usd), Decimal("1.000000")):
            raise RuntimeError("The registered DSPy batch cap exceeds remaining campaign authorization.")
        if any(
            Decimal(value or 0) > 0
            for value in (batch.estimated_cost_usd, batch.reserved_cost_usd, batch.unknown_cost_usd)
        ):
            raise RuntimeError("The DSPy batch must have no prior, pending, or unknown usage.")
        if Decimal(ledger_run.model_budget_cap_usd) != project_settings.max_cost_usd:
            raise RuntimeError("The configured run cap does not match the persisted run cap.")
        if any(
            Decimal(value or 0) > 0
            for value in (
                ledger_run.estimated_cost_usd,
                ledger_run.reserved_cost_usd,
                ledger_run.unknown_cost_usd,
            )
        ):
            raise RuntimeError("The queued DSPy run must have no prior, pending, or unknown usage.")
        if session.scalar(
            select(ModelCallAttempt.id).where(ModelCallAttempt.run_id == run_id).limit(1)
        ) is not None:
            raise RuntimeError("The DSPy run already has an attempt; automatic replay is blocked.")

    max_model_calls = int(os.environ.get("VOYAGEMIND_DSPY_MAX_MODEL_CALLS", "0"))
    if project_settings.max_output_tokens > MAX_MODEL_OUTPUT_TOKENS:
        raise RuntimeError("Configured output tokens exceed DSPy's hard output limit.")
    if project_settings.max_output_tokens != DSPY_MAX_OUTPUT_TOKENS:
        raise RuntimeError("The bounded DSPy pilot caps model output at 256 tokens per request.")
    if max_model_calls != DSPY_MAX_MODEL_CALLS:
        raise RuntimeError(
            "The bounded pilot requires 72 calls: 20 optimizer/GEPA requests and two 26-case validation passes."
        )

    import dspy  # type: ignore[import-not-found, import-untyped]

    if dspy.__version__ != "3.5.0":
        raise RuntimeError(f"DSPy version must be pinned to 3.5.0; found {dspy.__version__}.")

    trainset = build_dspy_examples("planning-research-v2", "TRAIN")
    development_set = build_dspy_examples("planning-research-v2", "DEVELOPMENT")
    validation_set = build_dspy_examples(
        "planning-research-v2", "VALIDATION", candidate_frozen=True
    )
    if len(validation_set) != 26 or len(trainset) != 26 or len(development_set) != 26:
        raise RuntimeError("The registered DSPy pilot expects 26 examples in each declared split.")
    development_pilot = sorted(
        development_set, key=lambda example: str(example.scenario_id)
    )[:3]
    optimizer_metric_call_limit = 8
    optimizer_model_call_limit = max_model_calls - 2 * len(validation_set)
    if optimizer_model_call_limit != DSPY_OPTIMIZER_MODEL_CALLS:
        raise RuntimeError("The bounded optimizer model-call allowance does not match the registered pilot.")
    optimizer_lm = build_budget_guarded_dspy_lm(
        run_id=str(run_id),
        settings=project_settings,
        max_model_calls=optimizer_model_call_limit,
        call_kind="dspy_optimization",
    )
    validation_lm = build_budget_guarded_dspy_lm(
        run_id=str(run_id),
        settings=project_settings,
        max_model_calls=2 * len(validation_set),
        call_kind="dspy_validation",
    )
    build_dspy_constraint_program()
    build_dspy_gepa_optimizer(
        max_metric_calls=optimizer_metric_call_limit,
        reflection_lm=optimizer_lm,
    )
    candidate_path = output_path.with_suffix(".candidate.json")
    return {
        "status": "READY_TO_RUN",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "dataset_version": "planning-research-v2",
        "dataset_sha256": dataset_sha256("planning-research-v2"),
        "target_label_protocol": DSPY_TARGET_LABEL_PROTOCOL,
        "source_git_sha": source_sha,
        "optimizer": "DSPy GEPA 3.5.0",
        "provider": project_settings.model_provider,
        "model_identifier": f"{project_settings.model_provider}/{project_settings.model_name}",
        "pricing_version": project_settings.model_pricing_version,
        "input_price_usd_per_million_tokens": str(project_settings.model_input_usd_per_million_tokens),
        "output_price_usd_per_million_tokens": str(project_settings.model_output_usd_per_million_tokens),
        "max_output_tokens": project_settings.max_output_tokens,
        "prompt_version": "manual-baseline-vs-gepa-candidate",
        "train_examples": len(trainset),
        "development_examples": len(development_set),
        "development_pilot_examples": len(development_pilot),
        "development_pilot_scenario_ids": [str(example.scenario_id) for example in development_pilot],
        "validation_examples": len(validation_set),
        "held_out_test_accessed": False,
        "campaign_ledger_run_id": str(run_id),
        "model_call_limit": max_model_calls,
        "optimizer_model_call_limit": optimizer_model_call_limit,
        "optimizer_metric_call_limit": optimizer_metric_call_limit,
        "validation_model_call_reserve": 2 * len(validation_set),
        "registered_run_budget_cap_usd": registered_run_cap,
        "registered_batch_cap_usd": str(batch.cap_usd),
        "campaign_authorized_cap_usd": str(campaign.cap_usd),
        "campaign_used_before_run_usd": str(campaign_used),
        "budget_batch_id": registered_batch_id,
        "budget_guard": {
            "optimizer": optimizer_lm.budget_snapshot(),
            "validation": validation_lm.budget_snapshot(),
        },
        "candidate_artifact": str(candidate_path),
        "confirmed_provider_billing_usd": "NOT_AVAILABLE_FROM_LOCAL_LEDGER",
        "model_calls_made": 0,
    }


def _verify_prepared_artifact(prepared: dict[str, Any], expected: dict[str, Any]) -> None:
    if prepared.get("status") != "READY_TO_RUN" or prepared.get("model_calls_made") != 0:
        raise RuntimeError("The saved DSPy artifact is not a zero-call READY_TO_RUN manifest.")
    keys = (
        "dataset_sha256",
        "target_label_protocol",
        "source_git_sha",
        "provider",
        "model_identifier",
        "pricing_version",
        "input_price_usd_per_million_tokens",
        "output_price_usd_per_million_tokens",
        "max_output_tokens",
        "development_pilot_scenario_ids",
        "campaign_ledger_run_id",
        "model_call_limit",
        "optimizer_model_call_limit",
        "optimizer_metric_call_limit",
        "validation_model_call_reserve",
        "registered_run_budget_cap_usd",
        "registered_batch_cap_usd",
        "campaign_authorized_cap_usd",
        "campaign_used_before_run_usd",
        "budget_batch_id",
    )
    if any(prepared.get(key) != expected.get(key) for key in keys):
        raise RuntimeError("The saved DSPy readiness artifact does not match current source, data, or ledger settings.")


def _read_deepseek_balance(settings: Settings, required_cushion_usd: Decimal) -> dict[str, Any]:
    """Read the official balance API without persisting or printing any balance amounts."""
    if not settings.deepseek_api_key:
        raise RuntimeError("BALANCE_CREDENTIAL_MISSING")
    try:
        response = httpx.get(
            DEEPSEEK_BALANCE_ENDPOINT,
            headers={"Authorization": f"Bearer {settings.deepseek_api_key.get_secret_value()}"},
            timeout=10.0,
        )
    except httpx.HTTPError as error:
        raise RuntimeError(f"BALANCE_HTTP_ERROR_{error.__class__.__name__}") from None
    if response.status_code != 200:
        raise RuntimeError(f"BALANCE_HTTP_STATUS_{response.status_code}")
    try:
        body = response.json()
    except ValueError:
        raise RuntimeError("BALANCE_SCHEMA_ERROR") from None
    if not isinstance(body, dict) or body.get("is_available") is not True:
        raise RuntimeError("ACCOUNT_BALANCE_INSUFFICIENT_OR_UNAVAILABLE")
    rows = body.get("balance_infos")
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("BALANCE_SCHEMA_ERROR")

    conservative_usd = Decimal("0")
    parsed_rows = 0
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("currency"), str):
            continue
        try:
            total = Decimal(str(row.get("total_balance")))
        except Exception:
            continue
        if not total.is_finite() or total < 0:
            continue
        currency = row["currency"].upper()
        if currency == "USD":
            conservative_usd += total
            parsed_rows += 1
        elif currency == "CNY":
            conservative_usd += total / Decimal("10")
            parsed_rows += 1
    if parsed_rows == 0:
        raise RuntimeError("BALANCE_CURRENCY_OR_SCHEMA_ERROR")
    if conservative_usd < required_cushion_usd:
        raise RuntimeError("ACCOUNT_BALANCE_INSUFFICIENT")
    return {
        "checked": True,
        "endpoint": DEEPSEEK_BALANCE_ENDPOINT,
        "http_status": 200,
        "available": True,
        "required_cushion_usd": str(required_cushion_usd),
        "cushion_satisfied": True,
        "currency_conversion": "USD direct; CNY divided by 10 as a conservative gate",
        "balance_amount_persisted": False,
        "workbench_or_console_accessed": False,
        "account_settings_changed": False,
    }


def _read_deepseek_model_catalog(settings: Settings) -> dict[str, Any]:
    """Confirm the configured model and output bound using the official API catalog."""
    if not settings.deepseek_api_key:
        raise RuntimeError("MODEL_CATALOG_CREDENTIAL_MISSING")
    try:
        response = httpx.get(
            DEEPSEEK_MODELS_ENDPOINT,
            headers={"Authorization": f"Bearer {settings.deepseek_api_key.get_secret_value()}"},
            timeout=10.0,
        )
    except httpx.HTTPError as error:
        raise RuntimeError(f"MODEL_CATALOG_HTTP_ERROR_{error.__class__.__name__}") from None
    if response.status_code != 200:
        raise RuntimeError(f"MODEL_CATALOG_HTTP_STATUS_{response.status_code}")
    try:
        body = response.json()
    except ValueError:
        raise RuntimeError("MODEL_CATALOG_SCHEMA_ERROR") from None
    rows = body.get("data") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        raise RuntimeError("MODEL_CATALOG_SCHEMA_ERROR")
    model = next(
        (row for row in rows if isinstance(row, dict) and row.get("id") == settings.model_name),
        None,
    )
    if model is None:
        raise RuntimeError("MODEL_CATALOG_MODEL_NOT_FOUND")
    context_window = model.get("context_window")
    max_output_tokens = model.get("max_output_tokens")
    if (
        isinstance(context_window, bool)
        or not isinstance(context_window, int)
        or context_window <= 0
        or isinstance(max_output_tokens, bool)
        or not isinstance(max_output_tokens, int)
        or max_output_tokens < settings.max_output_tokens
    ):
        raise RuntimeError("MODEL_CATALOG_LIMITS_INCOMPATIBLE")
    return {
        "checked": True,
        "endpoint": DEEPSEEK_MODELS_ENDPOINT,
        "http_status": 200,
        "model_available": True,
        "model_identifier": settings.model_name,
        "context_window": context_window,
        "server_max_output_tokens": max_output_tokens,
        "configured_max_output_tokens": settings.max_output_tokens,
    }


def _persist_preflight_block(
    run_id: UUID,
    output_path: Path,
    result: dict[str, Any],
    stage: str,
    code: str,
) -> None:
    result.update(
        status="BLOCKED_PROVIDER_PREFLIGHT",
        preflight_stage=stage,
        preflight_failure_code=code,
        model_calls_made=0,
        error_message="No model request was started because a read-only provider preflight did not pass.",
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with SessionLocal() as session:
        with session.begin():
            run = session.scalar(select(AgentRun).where(AgentRun.id == run_id).with_for_update())
            if run is not None and run.status == "queued":
                run.status = "failed"
                run.failure_reason = f"DSPY_PROVIDER_PREFLIGHT_BLOCKED:{stage}"[:1000]
                run.final_result_json = {"dspy_optimization": result}
                run.finished_at = datetime.now(timezone.utc)
                session.add(
                    AgentEvent(
                        run_id=run_id,
                        event_type="research.preflight.blocked",
                        node="dspy_preflight",
                        message="A read-only provider gate blocked DSPy execution before any model call.",
                        data_json={"stage": stage, "failure_code": code, "model_calls_made": 0},
                    )
                )


def prepare_optimization(output_path: Path, ready_path: Path) -> dict[str, Any]:
    ready = _build_ready_manifest(output_path)
    ready_path.parent.mkdir(parents=True, exist_ok=True)
    ready_path.write_text(json.dumps(ready, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return ready


def run_optimization(output_path: Path, ready_path: Path) -> dict[str, Any]:
    # The run must be a separately registered research ledger anchor, never a normal trip plan.
    expected_ready = _build_ready_manifest(output_path)
    try:
        prepared = json.loads(ready_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise RuntimeError("A valid zero-call DSPy readiness artifact is required before execution.") from None
    if not isinstance(prepared, dict):
        raise RuntimeError("The DSPy readiness artifact must be a JSON object.")
    _verify_prepared_artifact(prepared, expected_ready)
    source_sha = _source_sha()
    run_id_text = os.environ.get("VOYAGEMIND_DSPY_RUN_ID", "").strip()
    if not run_id_text:
        raise RuntimeError("A persisted DSPY_GEPA_RESEARCH AgentRun ID is required.")
    try:
        run_id = UUID(run_id_text)
    except ValueError:
        raise RuntimeError("VOYAGEMIND_DSPY_RUN_ID must be a UUID.") from None

    project_settings = Settings()
    blockers = live_provider_configuration_blockers(project_settings)
    if blockers:
        raise RuntimeError("DSPy provider is not ready: " + " ".join(blockers))
    if project_settings.model_provider not in {"DEEPSEEK_API", "OPENAI_COMPATIBLE", "LOCAL_MODEL"}:
        raise RuntimeError("DSPy adapter supports DeepSeek, OpenAI-compatible, or local endpoints only.")
    if project_settings.model_provider == "DEEPSEEK_API":
        if (project_settings.api_base or "https://api.deepseek.com").rstrip("/") != "https://api.deepseek.com":
            raise RuntimeError("DeepSeek DSPy runs are restricted to the official API endpoint.")
        if not project_settings.deepseek_api_key:
            raise RuntimeError("The official DeepSeek API key is not configured.")

    with SessionLocal() as session:
        ledger_run = session.get(AgentRun, run_id)
        if ledger_run is None:
            raise RuntimeError("The DSPy campaign ledger run does not exist.")
        if ledger_run.strategy != "DSPY_GEPA_RESEARCH" or ledger_run.status != "queued":
            raise RuntimeError("The run must be a queued DSPY_GEPA_RESEARCH ledger record.")
        if ledger_run.model_provider != project_settings.model_provider or ledger_run.model_name != project_settings.model_name:
            raise RuntimeError("The configured provider/model does not match the registered research run.")
        registered_run_cap = str(ledger_run.model_budget_cap_usd)
        registered_batch_id = ledger_run.budget_batch_id

    max_model_calls = int(os.environ.get("VOYAGEMIND_DSPY_MAX_MODEL_CALLS", "0"))
    if max_model_calls < 1:
        raise RuntimeError("An explicit positive DSPy model-call limit is required.")
    if project_settings.max_output_tokens > MAX_MODEL_OUTPUT_TOKENS:
        raise RuntimeError("Configured output tokens exceed DSPy's hard output limit.")

    import dspy  # type: ignore[import-not-found, import-untyped]

    if dspy.__version__ != "3.5.0":
        raise RuntimeError(f"DSPy version must be pinned to 3.5.0; found {dspy.__version__}.")

    trainset = build_dspy_examples("planning-research-v2", "TRAIN")
    development_set = build_dspy_examples("planning-research-v2", "DEVELOPMENT")
    validation_set = build_dspy_examples(
        "planning-research-v2", "VALIDATION", candidate_frozen=True
    )
    validation_call_reserve = 2 * len(validation_set)
    optimizer_call_limit = max_model_calls - validation_call_reserve
    if optimizer_call_limit < 1:
        raise RuntimeError(
            f"At least {validation_call_reserve + 1} model calls are required to reserve "
            "one optimization call and a complete baseline/candidate validation pass."
        )
    optimizer_lm = build_budget_guarded_dspy_lm(
        run_id=str(run_id),
        settings=project_settings,
        max_model_calls=optimizer_call_limit,
        call_kind="dspy_optimization",
    )
    validation_lm = build_budget_guarded_dspy_lm(
        run_id=str(run_id),
        settings=project_settings,
        max_model_calls=validation_call_reserve,
        call_kind="dspy_validation",
    )
    baseline = build_dspy_constraint_program()
    development_pilot = sorted(
        development_set, key=lambda example: str(example.scenario_id)
    )[:3]
    optimizer_metric_call_limit = 8
    optimizer = build_dspy_gepa_optimizer(
        max_metric_calls=optimizer_metric_call_limit,
        reflection_lm=optimizer_lm,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    candidate_path = output_path.with_suffix(".candidate.json")
    model_identifier = f"{project_settings.model_provider}/{project_settings.model_name}"
    result: dict[str, Any] = {
        "status": "READY_TO_RUN",
        "dataset_version": "planning-research-v2",
        "dataset_sha256": dataset_sha256("planning-research-v2"),
        "target_label_protocol": DSPY_TARGET_LABEL_PROTOCOL,
        "source_git_sha": source_sha,
        "optimizer": "DSPy GEPA 3.5.0",
        "provider": project_settings.model_provider,
        "model_identifier": model_identifier,
        "pricing_version": expected_ready["pricing_version"],
        "input_price_usd_per_million_tokens": expected_ready["input_price_usd_per_million_tokens"],
        "output_price_usd_per_million_tokens": expected_ready["output_price_usd_per_million_tokens"],
        "max_output_tokens": expected_ready["max_output_tokens"],
        "prompt_version": "manual-baseline-vs-gepa-candidate",
        "train_examples": len(trainset),
        "development_examples": len(development_set),
        "development_pilot_examples": len(development_pilot),
        "development_pilot_scenario_ids": [str(example.scenario_id) for example in development_pilot],
        "validation_examples": len(validation_set),
        "held_out_test_accessed": False,
        "campaign_ledger_run_id": str(run_id),
        "model_call_limit": max_model_calls,
        "optimizer_model_call_limit": optimizer_call_limit,
        "optimizer_metric_call_limit": optimizer_metric_call_limit,
        "validation_model_call_reserve": validation_call_reserve,
        "registered_run_budget_cap_usd": registered_run_cap,
        "registered_batch_cap_usd": expected_ready["registered_batch_cap_usd"],
        "campaign_authorized_cap_usd": expected_ready["campaign_authorized_cap_usd"],
        "campaign_used_before_run_usd": expected_ready["campaign_used_before_run_usd"],
        "budget_batch_id": registered_batch_id,
        "budget_guard": {
            "optimizer": optimizer_lm.budget_snapshot(),
            "validation": validation_lm.budget_snapshot(),
        },
        "candidate_artifact": str(candidate_path),
        "confirmed_provider_billing_usd": "NOT_AVAILABLE_FROM_LOCAL_LEDGER",
        "known_limitations": [
            "Every provider request reserves and settles through VoyageMind's project campaign ledger.",
            "Provider/model selection is derived from VoyageMind settings; credentials are never emitted.",
            "No held-out test result is produced by this optimization run.",
            "GEPA metric calls and provider model calls are different counts; the project ledger is the spend stop.",
        ],
    }
    if project_settings.model_provider == "DEEPSEEK_API":
        try:
            result["models_preflight"] = _read_deepseek_model_catalog(project_settings)
        except RuntimeError as error:
            _persist_preflight_block(run_id, output_path, result, "model_catalog", str(error))
            return result
        try:
            result["balance_preflight"] = _read_deepseek_balance(project_settings, Decimal(registered_run_cap) * Decimal("2"))
        except RuntimeError as error:
            _persist_preflight_block(run_id, output_path, result, "balance", str(error))
            return result
    else:
        result["models_preflight"] = "NOT_APPLICABLE"
        result["balance_preflight"] = "NOT_APPLICABLE"
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with SessionLocal() as session:
        with session.begin():
            ledger_run = session.scalar(
                select(AgentRun).where(AgentRun.id == run_id).with_for_update()
            )
            if ledger_run is None or ledger_run.status != "queued":
                raise RuntimeError("The DSPy research ledger run is no longer queued.")
            ledger_run.status = "running"
            ledger_run.started_at = datetime.now(timezone.utc)

    try:
        result["status"] = "RUNNING"
        output_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        with dspy.context(lm=optimizer_lm):
            candidate = optimizer.compile(
                student=build_dspy_constraint_program(),
                trainset=trainset,
                valset=development_pilot,
            )

        # Validation is opened only after GEPA returns a frozen candidate; held-out data are never loaded.
        baseline_metrics = _score(baseline, validation_set, validation_lm)
        candidate_metrics = _score(candidate, validation_set, validation_lm)
        candidate.save(str(candidate_path))
        result["status"] = "COMPLETED_VALIDATION_ONLY"
        result["baseline_validation_metrics"] = baseline_metrics
        result["optimized_validation_metrics"] = candidate_metrics
    except Exception as error:
        result["status"] = "FAILED_OR_BUDGET_LIMIT_REACHED"
        result["error_type"] = type(error).__name__
        result["error_message"] = "Provider error details omitted; inspect the sanitized ledger evidence."

    optimizer_snapshot = optimizer_lm.budget_snapshot()
    result["optimizer_budget_exhausted"] = optimizer_snapshot["budget_exhaustion_count"] > 0
    if result["status"] == "COMPLETED_VALIDATION_ONLY" and result["optimizer_budget_exhausted"]:
        result["status"] = "PARTIAL_OPTIMIZER_BUDGET_EXHAUSTED"
        result["error_message"] = (
            "GEPA attempted optimizer requests beyond its registered model-call allowance; "
            "the guard blocked them before provider requests. Validation completed, but this is a partial optimization."
        )
    result["budget_guard"] = {
        "optimizer": optimizer_snapshot,
        "validation": validation_lm.budget_snapshot(),
    }
    try:
        output_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except OSError as error:
        result["status"] = "FAILED_OR_BUDGET_LIMIT_REACHED"
        result["error_type"] = type(error).__name__
        result["error_message"] = "The final DSPy result artifact could not be written."
    with SessionLocal() as session:
        ledger_run = session.get(AgentRun, run_id)
        if ledger_run is not None:
            ledger_run.status = "completed" if result["status"] == "COMPLETED_VALIDATION_ONLY" else "failed"
            ledger_run.final_result_json = {"dspy_optimization": result}
            ledger_run.failure_reason = (
                result.get("error_message") if ledger_run.status == "failed" else None
            )
            ledger_run.finished_at = datetime.now(timezone.utc)
            session.commit()
    return result


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Prepare or explicitly run a budget-guarded DSPy GEPA prompt experiment."
    )
    parser.add_argument("--prepare", action="store_true", help="Write a zero-call readiness artifact for a queued campaign run.")
    parser.add_argument("--execute", action="store_true", help="Execute only after matching the saved zero-call readiness artifact.")
    parser.add_argument("--output", type=Path, default=Path("work/dspy_optimization_result.json"))
    parser.add_argument("--ready-artifact", type=Path, help="Path to the readiness JSON; defaults to <output>.ready.json for --prepare.")
    args = parser.parse_args()
    if args.prepare and args.execute:
        parser.error("--prepare and --execute are mutually exclusive")
    if args.prepare:
        ready_path = args.ready_artifact or args.output.with_suffix(".ready.json")
        print(json.dumps(prepare_optimization(args.output, ready_path), ensure_ascii=False, indent=2))
        return
    if args.execute:
        if args.ready_artifact is None:
            parser.error("--execute requires --ready-artifact")
        print(json.dumps(run_optimization(args.output, args.ready_artifact), ensure_ascii=False, indent=2))
        return

    if not args.execute:
        plan = build_dspy_optimization_plan()
        plan["execution_status"] = "NOT_EXECUTED"
        plan["runner"] = "--prepare or --execute is required; no model client was constructed."
        print(json.dumps(plan, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
