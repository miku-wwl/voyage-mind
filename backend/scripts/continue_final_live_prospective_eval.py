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
PREVIOUS_RESULT_PATH = runner.FREEZE_DIR / "LIVE_PROSPECTIVE_RESULTS_V1_COMPLETE.json"
INITIAL_CONTINUATION_AMENDMENT_PATH = (
    runner.FREEZE_DIR / "LIVE_PROSPECTIVE_CONTINUATION_AMENDMENT_V1.json"
)
CONTINUATION_AMENDMENT_PATH = (
    runner.FREEZE_DIR / "LIVE_PROSPECTIVE_CONTINUATION_AMENDMENT_V2.json"
)
DEFAULT_OUTPUT_PATH = runner.FREEZE_DIR / "LIVE_PROSPECTIVE_RESULTS_V1_FINAL.json"
PRIOR_BATCH_ESTIMATE = Decimal("0.001315")
EXPECTED_CAMPAIGN_ESTIMATE = Decimal("0.316485")
EXPECTED_LEDGER_EVENT_COUNT = 677
EXPECTED_GATE_E_TOTAL = Decimal("0.091377")
EXPECTED_PRIOR_COMPLETED_CASES = 2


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
        and runner._has_zero_unresolved_cost(evidence)
        and evidence.get("provider_identifiers_recorded") is True
        and evidence.get("response_evidence_hashes_recorded") is True
        and evidence.get("hidden_reasoning_saved") is False
    )


def _db_preflight(prior_records: list[Mapping[str, Any]]) -> dict[str, Any]:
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
        expected_costs = {
            UUID(str(record["run_id"])): Decimal(
                str(record["model_evidence"]["estimated_cost_usd"])
            )
            for record in prior_records
        }
        attempts_by_run = {item.run_id: item for item in batch_attempts}
        _require(campaign is not None, "The existing DeepSeek campaign is missing.")
        _require(batch is not None, "The preregistered live-pilot batch is missing.")
        _require(campaign.reconciliation_status == "READY", "Campaign is not READY.")
        _require(verify_usage_ledger_chain(events), "The usage-ledger chain is invalid.")
        _require(
            len(events) == EXPECTED_LEDGER_EVENT_COUNT,
            "Unexpected usage-ledger event count; continuation is stopped.",
        )
        _require(
            len(batch_attempts) == EXPECTED_PRIOR_COMPLETED_CASES
            and set(attempts_by_run) == set(expected_costs),
            "The batch contains an unexpected prior model attempt.",
        )
        for run_id, attempt in attempts_by_run.items():
            _require(attempt.status == "ESTIMATED", "A prior attempt is not fully estimated.")
            _require(
                attempt.provider_request_id is not None
                and attempt.provider_response_id is not None
                and attempt.response_evidence_sha256 is not None,
                "A prior request lacks provider or response evidence identifiers.",
            )
            _require(
                Decimal(attempt.estimated_cost_usd or 0) == expected_costs[run_id],
                "A prior-attempt cost differs from its preserved result.",
            )
        prior_total = sum(expected_costs.values(), start=Decimal("0"))
        _require(prior_total == PRIOR_BATCH_ESTIMATE,
                 "Preserved result costs differ from the registered batch subtotal.")
        _require(
            Decimal(batch.estimated_cost_usd or 0) == PRIOR_BATCH_ESTIMATE,
            "Batch cost is not the exact prior-attempt subtotal.",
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
            "prior_attempt_statuses": sorted({item.status for item in batch_attempts}),
            "batch_cap_usd": str(batch.cap_usd),
            "batch_estimated_cost_usd": str(batch.estimated_cost_usd),
            "batch_reserved_cost_usd": str(batch.reserved_cost_usd),
            "batch_unknown_cost_usd": str(batch.unknown_cost_usd),
            "gate_e_estimated_total_usd": str(gate_e_total),
        }


def _preflight() -> tuple[
    dict[str, Any], list[dict[str, Any]], dict[str, dict[str, Any]], list[Mapping[str, Any]]
]:
    _require(not runner._git("status", "--porcelain"), "Continuation requires a clean committed worktree.")
    protocol = runner._json(runner.PROTOCOL_PATH)
    dataset = runner._json(runner.DATASET_PATH)
    answer_key = runner._json(runner.ANSWER_KEY_PATH)
    original_partial = runner._json(PARTIAL_RESULT_PATH)
    previous_result = runner._json(PREVIOUS_RESULT_PATH)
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
        PREVIOUS_RESULT_PATH.relative_to(runner.REPO_ROOT).as_posix(),
        INITIAL_CONTINUATION_AMENDMENT_PATH.relative_to(runner.REPO_ROOT).as_posix(),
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
    _require(amendment.get("previous_result_path") == PREVIOUS_RESULT_PATH.relative_to(
        runner.REPO_ROOT
    ).as_posix(), "The amendment names a different prior result.")
    _require(
        runner._sha256_matches_text(
            PREVIOUS_RESULT_PATH, str(amendment.get("previous_result_sha256", ""))
        ),
        "The prior continuation result differs from the amendment.",
    )
    _require(amendment.get("original_partial_result_path") == PARTIAL_RESULT_PATH.relative_to(
        runner.REPO_ROOT
    ).as_posix(), "The amendment names a different original partial result.")
    _require(
        runner._sha256_matches_text(
            PARTIAL_RESULT_PATH,
            str(amendment.get("original_partial_result_sha256", "")),
        ),
        "The original partial result differs from the amendment.",
    )
    _require(amendment.get("original_partial_result_preserved") is True,
             "The amendment does not preserve the original partial result.")
    _require(amendment.get("scientific_protocol_changed") is False,
             "The continuation amendment changes the scientific protocol.")
    _require(amendment.get("prompt_or_evaluator_changed") is False,
             "The continuation amendment changes the prompt or evaluator.")
    _require(amendment.get("tasks_or_answer_key_changed") is False,
             "The continuation amendment changes the tasks or answer key.")
    _require(amendment.get("any_completed_case_retried") is False,
             "The amendment requests a retry of a completed case.")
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

    original_records = original_partial.get("case_records")
    records = previous_result.get("case_records")
    _require(original_partial.get("study_id") == runner.STUDY_ID
             and previous_result.get("study_id") == runner.STUDY_ID,
             "A saved result belongs to another study.")
    _require(original_partial.get("study_status") == "PARTIAL_STOPPED"
             and previous_result.get("study_status") == "PARTIAL_STOPPED",
             "A saved partial result has an unexpected status.")
    _require(isinstance(original_records, list) and len(original_records) == runner.MAX_CASES,
             "The original partial result does not retain all six task slots.")
    _require(isinstance(records, list) and len(records) == runner.MAX_CASES,
             "The previous continuation result does not retain all six task slots.")
    _require(previous_result.get("original_partial_result_path")
             == PARTIAL_RESULT_PATH.relative_to(runner.REPO_ROOT).as_posix(),
             "The previous result does not bind the original partial path.")
    _require(previous_result.get("original_partial_result_sha256")
             == amendment.get("original_partial_result_sha256"),
             "The previous result and amendment disagree about the original partial hash.")
    _require(records[0] == original_records[0],
             "The first request was not preserved byte-for-byte in the continuation result.")
    _require(all(item.get("run_status") == "blocked" for item in original_records[1:]),
             "The original partial result contains an unexpected additional attempt.")

    completed_records: list[Mapping[str, Any]] = []
    saw_blocked = False
    for index, record in enumerate(records):
        expected_id = str(cases[index]["id"])
        _require(str(record.get("case_id")) == expected_id,
                 "A saved result task is out of preregistered order.")
        if record.get("run_status") == "blocked":
            saw_blocked = True
            continue
        _require(not saw_blocked and record.get("run_status") == "completed",
                 "A completed task appears after a blocked task or has an invalid status.")
        _require(_run_record_metadata(record),
                 "A prior completed task lacks complete provider and usage evidence.")
        _require(record.get("direct_evaluation", {}).get("task_success") is True
                 and record.get("hybrid_evaluation", {}).get("task_success") is True,
                 "A prior task's paired evaluations are incomplete.")
        completed_records.append(record)
    _require(len(completed_records) == EXPECTED_PRIOR_COMPLETED_CASES,
             "The prior result has an unexpected number of completed tasks.")
    expected_completed_ids = [str(cases[i]["id"])
                              for i in range(EXPECTED_PRIOR_COMPLETED_CASES)]
    _require([str(item["case_id"]) for item in completed_records] == expected_completed_ids,
             "The completed task prefix differs from the preregistered order.")
    _require(amendment.get("completed_case_ids") == expected_completed_ids,
             "The continuation amendment names different completed task IDs.")
    _require(amendment.get("completed_run_ids")
             == [str(item["run_id"]) for item in completed_records],
             "The continuation amendment names different completed run IDs.")
    _require(amendment.get("remaining_task_ids")
             == [str(item["id"]) for item in cases[EXPECTED_PRIOR_COMPLETED_CASES:]],
             "The continuation amendment names different remaining task IDs.")

    database = _db_preflight(completed_records)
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

    remaining_cases = cases[len(completed_records):]
    reserved = [runner._direct_reservation_for_case(case, runtime_settings)
                for case in remaining_cases]
    projected = sum(reserved, start=Decimal("0"))
    batch_remaining = runner.BATCH_CAP - PRIOR_BATCH_ESTIMATE
    phase_remaining = runner.PHASE_CAP - EXPECTED_GATE_E_TOTAL
    campaign_remaining = runner.CAMPAIGN_CAP - EXPECTED_CAMPAIGN_ESTIMATE
    _require(len(remaining_cases) == runner.MAX_CASES - len(completed_records),
             "Continuation must use every and only untouched registered task.")
    _require(all(value <= runner.RUN_CAP for value in reserved),
             "At least one remaining task exceeds the original per-run cap.")
    _require(projected <= batch_remaining and projected <= phase_remaining
             and projected <= campaign_remaining,
             "Conservative remaining reservation exceeds an original spending cap.")
    _require(len(remaining_cases) + len(completed_records)
             <= int(protocol["budget"]["maximum_model_calls"]),
             "Continuation would exceed the registered model-call maximum.")

    preflight = {
        "head": head,
        "candidate_source_sha": candidate_sha,
        "preregistration_commit": prereg_commit,
        "continuation_amendment_sha256": runner._sha256(CONTINUATION_AMENDMENT_PATH),
        "original_partial_result_sha256": amendment["original_partial_result_sha256"],
        "previous_result_sha256": amendment["previous_result_sha256"],
        "protocol_sha256": amendment["protocol_sha256"],
        "dataset_sha256": protocol["task_dataset_sha256"],
        "answer_key_sha256": protocol["answer_key_sha256"],
        "fixed_route_evidence_sha256": protocol["route_source_sha256"],
        "remaining_task_ids": [str(item["id"]) for item in remaining_cases],
        "completed_case_ids": expected_completed_ids,
        "remaining_model_call_limit": len(remaining_cases),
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
    return preflight, remaining_cases, expected_by_id, completed_records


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
        preflight, remaining_cases, expected_by_id, previous_records = _preflight()
    except Exception as exc:
        raise SystemExit(
            f"Live prospective continuation blocked before model calls: {exc.__class__.__name__}: {exc}"
        ) from None
    if args.preflight_only:
        print(json.dumps({
            "study_id": runner.STUDY_ID,
            "preflight_status": "PASSED_NO_MODEL_CALLS",
            "remaining_task_ids": preflight["remaining_task_ids"],
            "completed_case_ids": preflight["completed_case_ids"],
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

    bundle: dict[str, Any] = {
        "record_type": "preregistered_live_prospective_paired_result_continuation",
        "study_id": runner.STUDY_ID,
        "study_status": "LIVE_CONTINUATION_IN_PROGRESS",
        "original_partial_result_path": PARTIAL_RESULT_PATH.relative_to(
            runner.REPO_ROOT
        ).as_posix(),
        "original_partial_result_sha256": preflight["original_partial_result_sha256"],
        "previous_result_path": PREVIOUS_RESULT_PATH.relative_to(
            runner.REPO_ROOT
        ).as_posix(),
        "previous_result_sha256": preflight["previous_result_sha256"],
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
        "case_records": list(previous_records),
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
