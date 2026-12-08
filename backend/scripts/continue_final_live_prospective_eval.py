"""Continue only unattempted tasks in the preregistered live prospective pilot."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping
from uuid import UUID

from sqlalchemy import select

from app.agent.budget import CAMPAIGN_ID
from app.agent.usage_ledger import verify_usage_ledger_chain
from app.config.settings import live_provider_configuration_blockers
from app.persistence.db import SessionLocal
from app.persistence.models import (
    ModelBudgetBatch,
    ModelBudgetCampaign,
    ModelCallAttempt,
    ModelUsageLedgerEvent,
)
from scripts import run_final_live_prospective_eval as runner

PARTIAL_RESULT_PATH = runner.FREEZE_DIR / "LIVE_PROSPECTIVE_RESULTS_V1.json"
CONTINUATION_AMENDMENT_PATH = (
    runner.FREEZE_DIR / "LIVE_PROSPECTIVE_CONTINUATION_AMENDMENT_V1.json"
)
DEFAULT_OUTPUT_PATH = runner.FREEZE_DIR / "LIVE_PROSPECTIVE_RESULTS_V1_COMPLETE.json"
PRIOR_BATCH_ESTIMATE = Decimal("0.000583")
EXPECTED_CAMPAIGN_ESTIMATE = Decimal("0.315753")
EXPECTED_LEDGER_EVENT_COUNT = 675
EXPECTED_GATE_E_TOTAL = Decimal("0.090645")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _run_record_metadata(record: Mapping[str, Any]) -> bool:
    evidence = record.get("model_evidence")
    return bool(
        record.get("run_status") == "completed"
        and record.get("model_attempted") is True
        and isinstance(evidence, Mapping)
        and evidence.get("model_calls") == 1
        and runner._has_confirmed_usage(evidence)
        and evidence.get("provider_identifiers_recorded") is True
        and evidence.get("response_evidence_hashes_recorded") is True
        and Decimal(str(evidence.get("unknown_cost_usd", "Infinity"))) == 0
        and Decimal(str(evidence.get("reserved_cost_usd", "Infinity"))) == 0
        and evidence.get("hidden_reasoning_saved") is False
    )


def _db_preflight(first_run_id: UUID) -> dict[str, Any]:
    with SessionLocal() as session:
        campaign = session.get(
            ModelBudgetCampaign, (CAMPAIGN_ID, "DEEPSEEK_API")
        )
        batch = session.get(ModelBudgetBatch, runner.BATCH_ID)
        events = list(
            session.scalars(
                select(ModelUsageLedgerEvent)
                .where(
                    ModelUsageLedgerEvent.campaign_id == CAMPAIGN_ID,
                    ModelUsageLedgerEvent.provider == "DEEPSEEK_API",
                )
                .order_by(ModelUsageLedgerEvent.event_sequence)
            )
        )
        batch_attempts = list(
            session.scalars(
                select(ModelCallAttempt)
                .where(ModelCallAttempt.batch_id == runner.BATCH_ID)
                .order_by(ModelCallAttempt.created_at)
            )
        )
        first_attempts = [item for item in batch_attempts if item.run_id == first_run_id]
        _require(campaign is not None, "The existing DeepSeek campaign is missing.")
        _require(batch is not None, "The preregistered live-pilot batch is missing.")
        _require(campaign.reconciliation_status == "READY", "Campaign is not READY.")
        _require(verify_usage_ledger_chain(events), "The usage-ledger chain is invalid.")
        _require(
            len(events) == EXPECTED_LEDGER_EVENT_COUNT,
            "Unexpected usage-ledger event count; continuation is stopped.",
        )
        _require(
            len(batch_attempts) == 1 and len(first_attempts) == 1,
            "The batch contains an unexpected prior model attempt.",
        )
        first_attempt = first_attempts[0]
        _require(first_attempt.status == "ESTIMATED", "The first attempt is not fully estimated.")
        _require(
            first_attempt.provider_request_id is not None
            and first_attempt.provider_response_id is not None
            and first_attempt.response_evidence_sha256 is not None,
            "The first request lacks provider or response evidence identifiers.",
        )
        _require(
            Decimal(first_attempt.estimated_cost_usd or 0) == PRIOR_BATCH_ESTIMATE,
            "The recorded first-attempt cost differs from the partial result.",
        )
        _require(
            Decimal(batch.estimated_cost_usd or 0) == PRIOR_BATCH_ESTIMATE,
            "Batch cost is not the exact first-attempt estimate.",
        )
        _require(
            Decimal(batch.reserved_cost_usd or 0) == 0
            and Decimal(batch.unknown_cost_usd or 0) == 0,
            "The batch has reserved or unknown cost; continuation is stopped.",
        )
        _require(
            Decimal(campaign.estimated_cost_usd or 0) == EXPECTED_CAMPAIGN_ESTIMATE,
            "Campaign cumulative estimate changed unexpectedly.",
        )
        _require(
            Decimal(campaign.reserved_cost_usd or 0) == 0
            and Decimal(campaign.unknown_cost_usd or 0) == 0,
            "The campaign has reserved or unknown cost; continuation is stopped.",
        )
        _require(
            batch.cap_usd == runner.BATCH_CAP,
            "The original batch cap changed after preregistration.",
        )
        gate_e_total = runner.EXISTING_GATE_E_COST + Decimal(batch.estimated_cost_usd or 0)
        _require(gate_e_total == EXPECTED_GATE_E_TOTAL, "Gate E subtotal changed unexpectedly.")
        return {
            "campaign_reconciliation_status": campaign.reconciliation_status,
            "campaign_estimated_cost_usd": str(campaign.estimated_cost_usd),
            "campaign_reserved_cost_usd": str(campaign.reserved_cost_usd),
            "campaign_unknown_cost_usd": str(campaign.unknown_cost_usd),
            "ledger_event_count": len(events),
            "usage_chain_valid": True,
            "batch_attempt_count": len(batch_attempts),
            "first_attempt_status": first_attempt.status,
            "batch_cap_usd": str(batch.cap_usd),
            "batch_estimated_cost_usd": str(batch.estimated_cost_usd),
            "batch_reserved_cost_usd": str(batch.reserved_cost_usd),
            "batch_unknown_cost_usd": str(batch.unknown_cost_usd),
            "gate_e_estimated_total_usd": str(gate_e_total),
        }


def _preflight() -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, str]]:
    _require(not runner._git("status", "--porcelain"), "Continuation requires a clean committed worktree.")
    protocol = runner._json(runner.PROTOCOL_PATH)
    dataset = runner._json(runner.DATASET_PATH)
    answer_key = runner._json(runner.ANSWER_KEY_PATH)
    partial = runner._json(PARTIAL_RESULT_PATH)
    amendment = runner._json(CONTINUATION_AMENDMENT_PATH)

    head = runner._git("rev-parse", "HEAD")
    candidate_sha = str(protocol.get("candidate_source_sha", ""))
    prereg_commit = runner._git(
        "log", "-1", "--format=%H", "--",
        runner.PROTOCOL_PATH.relative_to(runner.REPO_ROOT).as_posix(),
    )
    prereg_parents = runner._git("show", "-s", "--format=%P", prereg_commit).split()
    _require(bool(prereg_parents) and prereg_parents[0] == candidate_sha,
             "Preregistration is not directly based on the frozen candidate.")
    runner._git("merge-base", "--is-ancestor", prereg_commit, head)
    _require(protocol.get("status") == "PREREGISTERED", "Protocol is not preregistered.")
    _require(protocol.get("study_id") == runner.STUDY_ID, "Study ID differs from protocol.")
    _require(
        runner._sha256_matches_text(
            runner.PROTOCOL_PATH, str(amendment.get("protocol_sha256", ""))
        ),
        "The original protocol hash changed.",
    )
    _require(
        runner._sha256_matches_text(
            runner.DATASET_PATH, str(protocol.get("task_dataset_sha256", ""))
        ),
        "The registered task dataset changed.",
    )
    _require(
        runner._sha256_matches_text(
            runner.ANSWER_KEY_PATH, str(protocol.get("answer_key_sha256", ""))
        ),
        "The independent answer key changed.",
    )
    _require(
        runner._sha256_matches_text(
            runner.ROUTE_SOURCE_PATH, str(protocol.get("route_source_sha256", ""))
        ),
        "The fixed route evidence changed.",
    )

    allowed_post_freeze_files = {
        runner.PROTOCOL_PATH.relative_to(runner.REPO_ROOT).as_posix(),
        runner.DATASET_PATH.relative_to(runner.REPO_ROOT).as_posix(),
        runner.ANSWER_KEY_PATH.relative_to(runner.REPO_ROOT).as_posix(),
        runner.AMENDMENT_PATH.relative_to(runner.REPO_ROOT).as_posix(),
        PARTIAL_RESULT_PATH.relative_to(runner.REPO_ROOT).as_posix(),
        CONTINUATION_AMENDMENT_PATH.relative_to(runner.REPO_ROOT).as_posix(),
        (runner.REPO_ROOT / "backend" / "tests" / "test_final_live_prospective_runner.py")
        .relative_to(runner.REPO_ROOT)
        .as_posix(),
        Path(runner.__file__).resolve().relative_to(runner.REPO_ROOT).as_posix(),
        Path(__file__).resolve().relative_to(runner.REPO_ROOT).as_posix(),
    }
    changed = set(runner._git("diff", "--name-only", f"{candidate_sha}..{head}").splitlines())
    _require(changed.issubset(allowed_post_freeze_files),
             "A non-preregistered source, task, or evaluation file changed after freeze.")

    _require(amendment.get("status") == "RECORDED_BEFORE_CONTINUATION_CALLS",
             "The continuation amendment was not committed before requests.")
    _require(amendment.get("candidate_source_sha") == candidate_sha,
             "Continuation amendment names a different candidate source.")
    _require(amendment.get("preregistration_commit") == prereg_commit,
             "Continuation amendment names a different preregistration commit.")
    _require(
        runner._sha256_matches_text(
            runner.PROTOCOL_PATH, str(amendment.get("protocol_sha256", ""))
        ),
        "Continuation amendment does not bind the original protocol.",
    )
    _require(
        runner._sha256_matches_text(
            PARTIAL_RESULT_PATH, str(amendment.get("partial_result_sha256", ""))
        ),
        "The preserved partial result differs from the amendment.",
    )
    _require(amendment.get("original_partial_result_preserved") is True,
             "The amendment does not preserve the original partial result.")
    _require(amendment.get("scientific_protocol_changed") is False,
             "The continuation amendment changes the scientific protocol.")
    _require(amendment.get("prompt_or_evaluator_changed") is False,
             "The continuation amendment changes the prompt or evaluator.")
    _require(amendment.get("tasks_or_answer_key_changed") is False,
             "The continuation amendment changes the tasks or answer key.")
    _require(amendment.get("previous_case_retried") is False,
             "The amendment requests a retry of the completed case.")
    correction_commit = str(amendment.get("runner_status_fix_commit", ""))
    _require(bool(correction_commit), "The status-mapping correction commit is not recorded.")
    runner._git("merge-base", "--is-ancestor", correction_commit, head)

    cases = dataset.get("cases")
    answers = answer_key.get("cases")
    _require(isinstance(cases, list) and len(cases) == runner.MAX_CASES,
             "The registered study must contain the original six tasks.")
    _require(isinstance(answers, list) and len(answers) == runner.MAX_CASES,
             "The answer key does not contain six task records.")
    _require(not any("expected_outcome" in case for case in cases),
             "The task prompts expose answer-key outcomes.")
    expected_by_id = {str(item["id"]): item for item in answers}
    _require(set(expected_by_id) == {str(item["id"]) for item in cases},
             "Task IDs and independent answer-key IDs differ.")

    records = partial.get("case_records")
    _require(partial.get("study_id") == runner.STUDY_ID,
             "The partial output belongs to another study.")
    _require(partial.get("study_status") == "PARTIAL_STOPPED",
             "The saved partial output has an unexpected status.")
    _require(isinstance(records, list) and len(records) == 6,
             "The partial output does not retain the six registered task slots.")
    first_id = str(cases[0]["id"])
    _require(str(records[0].get("case_id")) == first_id and _run_record_metadata(records[0]),
             "The original first task does not have one complete, auditable request.")
    _require(records[0].get("direct_evaluation", {}).get("task_success") is True
             and records[0].get("hybrid_evaluation", {}).get("task_success") is True,
             "The first task's paired evaluations are incomplete.")
    _require(all(item.get("run_status") == "blocked" for item in records[1:]),
             "A remaining task appears to have been attempted already.")
    _require(amendment.get("previous_case_id") == first_id,
             "The amendment's first completed task ID does not match.")
    _require(amendment.get("previous_run_id") == records[0].get("run_id"),
             "The amendment's preserved run ID does not match.")
    _require(amendment.get("previous_estimated_cost_usd") == str(PRIOR_BATCH_ESTIMATE),
             "The amendment's first-call cost does not match the result.")

    database = _db_preflight(UUID(str(records[0]["run_id"])))
    runtime_settings = runner._runtime_settings()
    blockers = live_provider_configuration_blockers(runtime_settings)
    _require(not blockers, "The official DeepSeek API configuration is incomplete.")
    _require(runtime_settings.model_provider == "DEEPSEEK_API"
             and runtime_settings.api_base == "https://api.deepseek.com",
             "Continuation is allowed only through the official DeepSeek API.")
    _require(runtime_settings.model_pricing_version == runner.PRICING_VERSION,
             "The active model price card differs from preregistration.")
    _require(protocol.get("model_identifier") == runner.MODEL_NAME,
             "The registered model identifier changed.")
    _require(protocol.get("prompt_version") == runner.PROMPT_VERSION,
             "The registered prompt version changed.")

    balance, _ = runner.shared_runner._balance_check(
        runtime_settings, batch_cap_usd=runner.BATCH_CAP
    )
    catalog = runner.shared_runner._model_catalog_check(runtime_settings)
    _require(balance.get("two_times_batch_cap_satisfied") is True,
             "The official API balance preflight is below the existing minimum.")
    _require(catalog.get("model_identifier") == runner.MODEL_NAME
             and catalog.get("max_output_tokens", 0) >= runner.MAX_OUTPUT_TOKENS,
             "The registered model or output limit is unavailable in the official API catalog.")

    remaining_cases = cases[1:]
    reserved = [runner._direct_reservation_for_case(case, runtime_settings)
                for case in remaining_cases]
    projected = sum(reserved, start=Decimal("0"))
    batch_remaining = runner.BATCH_CAP - PRIOR_BATCH_ESTIMATE
    phase_remaining = runner.PHASE_CAP - EXPECTED_GATE_E_TOTAL
    campaign_remaining = runner.CAMPAIGN_CAP - EXPECTED_CAMPAIGN_ESTIMATE
    _require(len(remaining_cases) == 5, "Continuation must use exactly five untouched tasks.")
    _require(all(value <= runner.RUN_CAP for value in reserved),
             "At least one remaining task exceeds the original per-run cap.")
    _require(projected <= batch_remaining and projected <= phase_remaining
             and projected <= campaign_remaining,
             "Conservative remaining reservation exceeds an original spending cap.")
    _require(len(remaining_cases) + 1 <= int(protocol["budget"]["maximum_model_calls"]),
             "Continuation would exceed the registered model-call maximum.")

    preflight = {
        "head": head,
        "candidate_source_sha": candidate_sha,
        "preregistration_commit": prereg_commit,
        "continuation_amendment_sha256": runner._sha256(CONTINUATION_AMENDMENT_PATH),
        "partial_result_sha256": amendment["partial_result_sha256"],
        "protocol_sha256": amendment["protocol_sha256"],
        "dataset_sha256": protocol["task_dataset_sha256"],
        "answer_key_sha256": protocol["answer_key_sha256"],
        "fixed_route_evidence_sha256": protocol["route_source_sha256"],
        "remaining_task_ids": [str(item["id"]) for item in remaining_cases],
        "remaining_model_call_limit": 5,
        "maximum_output_tokens": runner.MAX_OUTPUT_TOKENS,
        "projected_remaining_reservation_usd": str(projected),
        "batch_remaining_before_continuation_usd": str(batch_remaining),
        "phase_remaining_before_continuation_usd": str(phase_remaining),
        "campaign_remaining_before_continuation_usd": str(campaign_remaining),
        "prior_batch_cost_usd": str(PRIOR_BATCH_ESTIMATE),
        "database": database,
        "provider_balance_check": balance,
        "provider_catalog_check": catalog,
        "secret_or_account_console_accessed": False,
        "workbench_accessed": False,
        "top_up_or_payment_setting_changed": False,
    }
    return preflight, remaining_cases, expected_by_id


def _postflight(bundle: dict[str, Any]) -> dict[str, Any]:
    with SessionLocal() as session:
        campaign = session.get(ModelBudgetCampaign, (CAMPAIGN_ID, "DEEPSEEK_API"))
        batch = session.get(ModelBudgetBatch, runner.BATCH_ID)
        events = list(
            session.scalars(
                select(ModelUsageLedgerEvent)
                .where(
                    ModelUsageLedgerEvent.campaign_id == CAMPAIGN_ID,
                    ModelUsageLedgerEvent.provider == "DEEPSEEK_API",
                )
                .order_by(ModelUsageLedgerEvent.event_sequence)
            )
        )
        _require(campaign is not None and batch is not None,
                 "The campaign or batch disappeared after execution.")
        post = {
            "campaign_reconciliation_status": campaign.reconciliation_status,
            "campaign_estimated_cost_usd": str(campaign.estimated_cost_usd),
            "campaign_reserved_cost_usd": str(campaign.reserved_cost_usd),
            "campaign_unknown_cost_usd": str(campaign.unknown_cost_usd),
            "cumulative_input_tokens": campaign.input_tokens,
            "cumulative_output_tokens": campaign.output_tokens,
            "usage_event_count": len(events),
            "usage_chain_valid": verify_usage_ledger_chain(events),
            "batch_cap_usd": str(batch.cap_usd),
            "batch_estimated_cost_usd": str(batch.estimated_cost_usd),
            "batch_reserved_cost_usd": str(batch.reserved_cost_usd),
            "batch_unknown_cost_usd": str(batch.unknown_cost_usd),
            "batch_input_tokens": batch.input_tokens,
            "batch_output_tokens": batch.output_tokens,
            "gate_e_estimated_total_after_run_usd": str(
                runner.EXISTING_GATE_E_COST + Decimal(batch.estimated_cost_usd or 0)
            ),
        }
    try:
        post["provider_balance_check"], _ = runner.shared_runner._balance_check(
            runner._runtime_settings(), batch_cap_usd=runner.BATCH_CAP
        )
    except Exception as exc:  # report read-only reconciliation failures without retrying calls
        post["provider_balance_check"] = {
            "checked": False,
            "failure_type": exc.__class__.__name__,
            "balance_amount_persisted": False,
            "account_console_accessed": False,
        }
    bundle["postflight_ledger"] = post
    return post


def _study_successful(bundle: Mapping[str, Any]) -> bool:
    records = bundle.get("case_records", [])
    if not isinstance(records, list) or len(records) != runner.MAX_CASES:
        return False
    if not all(
        item.get("run_status") == "completed"
        and _run_record_metadata(item)
        and item.get("direct_evaluation", {}).get("task_success") is True
        and item.get("hybrid_evaluation", {}).get("task_success") is True
        for item in records
    ):
        return False
    post = bundle.get("postflight_ledger", {})
    return bool(
        post.get("campaign_reconciliation_status") == "READY"
        and post.get("usage_chain_valid") is True
        and post.get("batch_reserved_cost_usd") == "0.000000"
        and post.get("batch_unknown_cost_usd") == "0.000000"
        and post.get("campaign_reserved_cost_usd") == "0.000000"
        and post.get("campaign_unknown_cost_usd") == "0.000000"
        and Decimal(str(post.get("batch_estimated_cost_usd", "Infinity"))) <= runner.BATCH_CAP
        and Decimal(str(post.get("gate_e_estimated_total_after_run_usd", "Infinity")))
        <= runner.PHASE_CAP
        and Decimal(str(post.get("campaign_estimated_cost_usd", "Infinity")))
        <= runner.CAMPAIGN_CAP
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        help="Check provenance, budget, ledger, and provider metadata without starting model calls.",
    )
    args = parser.parse_args()
    output_path = args.output.resolve()
    _require(not output_path.exists(), "Refusing to overwrite an existing prospective result.")
    try:
        preflight, remaining_cases, expected_by_id = _preflight()
    except Exception as exc:
        raise SystemExit(
            f"Live prospective continuation blocked before model calls: {exc.__class__.__name__}: {exc}"
        ) from None
    if args.preflight_only:
        print(json.dumps({
            "study_id": runner.STUDY_ID,
            "preflight_status": "PASSED_NO_MODEL_CALLS",
            "remaining_task_ids": preflight["remaining_task_ids"],
            "projected_remaining_reservation_usd": preflight[
                "projected_remaining_reservation_usd"
            ],
            "batch_remaining_before_continuation_usd": preflight[
                "batch_remaining_before_continuation_usd"
            ],
            "phase_remaining_before_continuation_usd": preflight[
                "phase_remaining_before_continuation_usd"
            ],
            "usage_chain_valid": preflight["database"]["usage_chain_valid"],
            "ledger_event_count": preflight["database"]["ledger_event_count"],
            "campaign_reconciliation_status": preflight["database"][
                "campaign_reconciliation_status"
            ],
            "balance_check_passed": preflight["provider_balance_check"].get(
                "two_times_batch_cap_satisfied"
            ),
            "balance_amount_persisted": False,
            "workbench_accessed": False,
            "top_up_or_payment_setting_changed": False,
            "model_calls_started": False,
        }, ensure_ascii=False, indent=2))
        return 0

    partial = runner._json(PARTIAL_RESULT_PATH)
    bundle: dict[str, Any] = {
        "record_type": "preregistered_live_prospective_paired_result_continuation",
        "study_id": runner.STUDY_ID,
        "study_status": "LIVE_CONTINUATION_IN_PROGRESS",
        "original_partial_result_path": PARTIAL_RESULT_PATH.relative_to(
            runner.REPO_ROOT
        ).as_posix(),
        "original_partial_result_sha256": preflight["partial_result_sha256"],
        "continuation_amendment_sha256": preflight["continuation_amendment_sha256"],
        "candidate_source_sha": preflight["candidate_source_sha"],
        "preregistration_commit": preflight["preregistration_commit"],
        "protocol_sha256": preflight["protocol_sha256"],
        "dataset_sha256": preflight["dataset_sha256"],
        "answer_key_sha256": preflight["answer_key_sha256"],
        "model_provider": "DEEPSEEK_API",
        "model_identifier": runner.MODEL_NAME,
        "pricing_version": runner.PRICING_VERSION,
        "prompt_version": runner.PROMPT_VERSION,
        "maximum_model_calls": runner.MAX_CASES,
        "maximum_output_tokens": runner.MAX_OUTPUT_TOKENS,
        "batch_id": runner.BATCH_ID,
        "batch_budget_cap_usd": str(runner.BATCH_CAP),
        "phase_budget_cap_usd": str(runner.PHASE_CAP),
        "per_run_budget_cap_usd": str(runner.RUN_CAP),
        "continuation_preflight": preflight,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "case_records": [partial["case_records"][0]],
        "continuation_stopping_reason": None,
    }
    runner._atomic_json(output_path, bundle)
    stopped = False
    for index, case in enumerate(remaining_cases):
        if stopped:
            bundle["case_records"].append(
                {
                    "case_id": case["id"],
                    "run_status": "blocked",
                    "outcome_status": "BLOCKED",
                    "reason": bundle["continuation_stopping_reason"],
                }
            )
            continue
        record, should_stop = runner._run_case(
            case, expected_by_id[str(case["id"])], runner._runtime_settings()
        )
        bundle["case_records"].append(record)
        if should_stop:
            stopped = True
            bundle["continuation_stopping_reason"] = (
                "Provider/runtime failure or reserved/unknown cost; no automatic retry."
            )
        runner._atomic_json(output_path, bundle)

    _postflight(bundle)
    successful = _study_successful(bundle)
    bundle["study_status"] = (
        "COMPLETED_BOUNDED_LIVE_PILOT" if successful else "PARTIAL_STOPPED"
    )
    bundle["finished_at"] = datetime.now(timezone.utc).isoformat()
    runner._atomic_json(output_path, bundle)
    digest = runner._sha256(output_path)
    outcomes = {
        arm: {
            "successes": sum(bool(item.get(arm, {}).get("task_success"))
                             for item in bundle["case_records"]),
            "evaluated": sum(arm in item for item in bundle["case_records"]),
        }
        for arm in ("direct_evaluation", "hybrid_evaluation")
    }
    print(json.dumps({
        "study_id": runner.STUDY_ID,
        "study_status": bundle["study_status"],
        "recorded_cases": len(bundle["case_records"]),
        "outcomes": outcomes,
        "model_calls": sum(
            item.get("model_evidence", {}).get("model_calls", 0)
            for item in bundle["case_records"]
        ),
        "estimated_cost_usd": bundle["postflight_ledger"].get("batch_estimated_cost_usd"),
        "unknown_cost_usd": bundle["postflight_ledger"].get("batch_unknown_cost_usd"),
        "output": str(output_path),
        "sha256": digest,
        "secret_or_account_console_accessed": False,
        "workbench_accessed": False,
    }, ensure_ascii=False, indent=2))
    return 0 if successful else 1


if __name__ == "__main__":
    raise SystemExit(main())
