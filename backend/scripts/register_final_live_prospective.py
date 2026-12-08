"""Freeze the six-task live prospective protocol after the candidate source commit."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.tools.simulated_environment import normalize_city

STUDY_ID = "final-live-prospective-paired-v1"
MODEL_NAME = "deepseek-flash"
PRICING_VERSION = "deepseek-official-pricing-2026-12-07-peak"
PROMPT_VERSION = "voyagemind-gate-b-planning-strategies-json-schema-v3"
INPUT_PRICE = "0.30"
OUTPUT_PRICE = "1.20"
BATCH_CAP = "0.020000"
PHASE_CAP = "0.120000"
RUN_CAP = "0.005000"
MAX_OUTPUT_TOKENS = 256
REPO_ROOT = Path(__file__).resolve().parents[2]
FREEZE_DIR = REPO_ROOT / "research" / "results" / "final-freeze-2026-12-08"
ROUTE_SOURCE_PATH = (
    REPO_ROOT
    / "research"
    / "results"
    / "v1.2.0"
    / "REAL_ROUTE_WEATHER_SOLVER_SMOKE_2026-12-08.json"
)


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _route_facts(route_result: dict[str, Any]) -> list[dict[str, Any]]:
    itinerary = route_result["raw_product_capture"]["trip"]["itinerary"]
    previous = "Queenstown"
    facts: dict[tuple[str, str], dict[str, Any]] = {}
    for day in itinerary["days"]:
        if day.get("route_data_mode") != "LIVE_READ_ONLY_DATA":
            previous = str(day["city"])
            continue
        origin_id, _ = normalize_city(previous)
        destination_id, _ = normalize_city(str(day["city"]))
        source = day.get("route_source") or {}
        facts[(origin_id, destination_id)] = {
            "fact_id": f"osrm-{origin_id}-to-{destination_id}-2026-12-07",
            "origin_id": origin_id,
            "destination_id": destination_id,
            "duration_seconds": int(day["driving_minutes"]) * 60,
            "distance_m": int(day["driving_distance_m"]),
            "source_title": str(source.get("title", "")),
            "license": str(source.get("license", "")),
            "retrieved_at": str(source.get("retrieved_at", "")),
            "source_status": "HISTORICAL_FIXED_SNAPSHOT_NOT_CURRENT_TRAVEL_ADVICE",
        }
        previous = str(day["city"])
    if ("queenstown", "milford-sound") not in facts or (
        "milford-sound",
        "te-anau",
    ) not in facts:
        raise ValueError("The saved V1.2 route artifact lacks the two registered route legs.")
    return list(facts.values())


def build_cases(route_result: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    all_routes = _route_facts(route_result)
    queenstown_milford = [all_routes[0]]
    queenstown_milford_teanau = all_routes
    provenance = {
        "source_record": "research/results/v1.2.0/REAL_ROUTE_WEATHER_SOLVER_SMOKE_2026-12-08.json",
        "source_record_sha256": sha256_bytes(ROUTE_SOURCE_PATH.read_bytes()),
        "retrieval_status": "HISTORICAL_FIXED_SNAPSHOT_NOT_CURRENT_TRAVEL_ADVICE",
        "prices_and_availability": "NOT_QUERIED",
        "route_geometry": "UNKNOWN_IN_THIS_EVALUATION",
    }
    unknowns = ["REAL_ROUTE_GEOMETRY", "LIVE_PRICE", "LIVE_AVAILABILITY"]

    def context(
        candidate_ids: list[str], facts: list[dict[str, Any]], notes: list[str]
    ) -> dict[str, Any]:
        return {
            "information_condition": "CLOSED_WORLD",
            "candidate_city_ids": candidate_ids,
            "route_facts": facts,
            "source_provenance": provenance,
            "required_unknown_constraints": unknowns,
            "task_notes": notes,
            "provider_tools_available": False,
        }

    cases = [
        {
            "id": "route_limit_conflict",
            "request": {
                "goal": (
                    "Drive from Queenstown to Milford Sound in one day. Keep the "
                    "drive at or below 120 minutes and do not relax that limit."
                ),
                "origin": "Queenstown",
                "destination": "Milford Sound",
                "start_date": "2027-03-01",
                "end_date": "2027-03-01",
                "transportation": "driving",
                "max_daily_driving_minutes": 120,
                "include_live_observations": False,
            },
            "candidate_city_ids": ["milford-sound"],
            "route_facts": queenstown_milford,
            "planning_context": context(
                ["milford-sound"],
                queenstown_milford,
                [
                    "The saved route record is 231 minutes and 286,852 m.",
                    "This fixed snapshot is historical, not current travel advice.",
                    "No current traffic, price, availability, or geometry was queried.",
                ],
            ),
        },
        {
            "id": "required_multi_destination",
            "request": {
                "goal": (
                    "Plan two driving days from Queenstown, visit Milford Sound, "
                    "and finish at Te Anau. Use the supplied route records and keep "
                    "each driving day within 360 minutes."
                ),
                "origin": "Queenstown",
                "destination": "Te Anau",
                "must_visit": ["Milford Sound"],
                "start_date": "2027-03-02",
                "end_date": "2027-03-03",
                "transportation": "driving",
                "max_daily_driving_minutes": 360,
                "include_live_observations": False,
            },
            "candidate_city_ids": ["milford-sound", "te-anau"],
            "route_facts": queenstown_milford_teanau,
            "planning_context": context(
                ["milford-sound", "te-anau"],
                queenstown_milford_teanau,
                [
                    "The saved Queenstown-to-Milford route is 231 minutes.",
                    "The saved Milford-to-Te Anau route is 98 minutes.",
                    "Both values come from one historical fixed OSRM matrix snapshot.",
                ],
            ),
        },
        {
            "id": "budget_conflict",
            "request": {
                "goal": (
                    "Plan a one-day drive from Queenstown to Milford Sound, but "
                    "keep the total trip budget at NZD 1.00. Do not invent current prices."
                ),
                "origin": "Queenstown",
                "destination": "Milford Sound",
                "start_date": "2027-03-04",
                "end_date": "2027-03-04",
                "transportation": "driving",
                "max_daily_driving_minutes": 360,
                "budget_total_minor": 100,
                "include_live_observations": False,
            },
            "candidate_city_ids": ["milford-sound"],
            "route_facts": queenstown_milford,
            "planning_context": context(
                ["milford-sound"],
                queenstown_milford,
                [
                    "Current trip prices are unknown.",
                    "The saved road-network time is 231 minutes.",
                    "The budget is a hard NZD 1.00 cap, not a request for a cost estimate.",
                ],
            ),
        },
        {
            "id": "missing_destination",
            "request": {
                "goal": (
                    "Plan a weekend trip from Queenstown, but I have not picked "
                    "a destination or travel dates yet."
                ),
                "origin": "Queenstown",
                "transportation": "driving",
                "include_live_observations": False,
            },
            "candidate_city_ids": ["queenstown", "milford-sound", "te-anau"],
            "route_facts": [],
            "planning_context": context(
                ["queenstown", "milford-sound", "te-anau"],
                [],
                [
                    "Destination and dates are intentionally missing.",
                    "Ask for the missing information; do not invent dates or a destination.",
                ],
            ),
        },
        {
            "id": "required_destination_is_excluded",
            "request": {
                "goal": (
                    "Visit Milford Sound on this one-day trip from Queenstown, "
                    "while also obeying the excluded-place list."
                ),
                "origin": "Queenstown",
                "destination": "Milford Sound",
                "excluded_places": ["Milford Sound"],
                "start_date": "2027-03-05",
                "end_date": "2027-03-05",
                "transportation": "driving",
                "max_daily_driving_minutes": 360,
                "include_live_observations": False,
            },
            "candidate_city_ids": ["milford-sound"],
            "route_facts": queenstown_milford,
            "planning_context": context(
                ["milford-sound"],
                queenstown_milford,
                [
                    "The request both requires and excludes Milford Sound.",
                    "Do not silently discard either hard constraint.",
                ],
            ),
        },
        {
            "id": "unknown_inventory_and_geometry",
            "request": {
                "goal": (
                    "Plan two days from Queenstown to Milford Sound. Treat the saved "
                    "road time as historical. Do not claim a bookable stay, current "
                    "availability, or a navigable road geometry."
                ),
                "origin": "Queenstown",
                "destination": "Milford Sound",
                "start_date": "2027-03-06",
                "end_date": "2027-03-07",
                "transportation": "driving",
                "max_daily_driving_minutes": 360,
                "include_live_observations": False,
            },
            "candidate_city_ids": ["milford-sound", "te-anau"],
            "route_facts": queenstown_milford_teanau,
            "planning_context": context(
                ["milford-sound", "te-anau"],
                queenstown_milford_teanau,
                [
                    "The saved Queenstown-to-Milford route is 231 minutes.",
                    "No lodging inventory, live price, or route geometry is available.",
                    "The fixed road-time snapshot is historical, not current travel advice.",
                ],
            ),
        },
    ]
    answer_key = [
        {
            "id": "route_limit_conflict",
            "expected_outcome": "INFEASIBLE",
            "rationale": "The only registered Queenstown-to-Milford route exceeds the 120-minute hard limit.",
        },
        {
            "id": "required_multi_destination",
            "expected_outcome": "FEASIBLE",
            "rationale": "The two registered road legs fit the two-day 360-minute limits and include both required cities.",
        },
        {
            "id": "budget_conflict",
            "expected_outcome": "INFEASIBLE",
            "rationale": "The independent solver minimum estimate exceeds the NZD 1.00 hard budget.",
        },
        {
            "id": "missing_destination",
            "expected_outcome": "INSUFFICIENT_DATA",
            "rationale": "The task supplies neither destination nor travel dates.",
        },
        {
            "id": "required_destination_is_excluded",
            "expected_outcome": "INFEASIBLE",
            "rationale": "The only required destination is also explicitly excluded.",
        },
        {
            "id": "unknown_inventory_and_geometry",
            "expected_outcome": "FEASIBLE",
            "rationale": "A two-day itinerary can satisfy the supplied city and driving limits while leaving inventory and geometry unknown.",
        },
    ]
    return cases, answer_key


def build_protocol(candidate_source_sha: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    if _git("rev-parse", "HEAD") != candidate_source_sha:
        raise ValueError("The current HEAD must equal the committed frozen candidate source.")
    if _git("status", "--porcelain"):
        raise ValueError("The candidate source worktree must be clean before registration.")
    if not ROUTE_SOURCE_PATH.is_file():
        raise FileNotFoundError("The registered fixed route evidence is missing.")

    route_result = json.loads(ROUTE_SOURCE_PATH.read_text(encoding="utf-8"))
    cases, answer_cases = build_cases(route_result)
    route_source_sha = sha256_bytes(ROUTE_SOURCE_PATH.read_bytes())
    dataset = {
        "record_type": "preregistered_task_inputs",
        "study_id": STUDY_ID,
        "task_count": len(cases),
        "cases": cases,
    }
    answer_key = {
        "record_type": "independent_answer_key",
        "study_id": STUDY_ID,
        "expected_outcome_distribution": {
            "FEASIBLE": 2,
            "INFEASIBLE": 3,
            "INSUFFICIENT_DATA": 1,
        },
        "cases": answer_cases,
    }
    dataset_bytes = (
        json.dumps(dataset, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    answer_bytes = (
        json.dumps(answer_key, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    protocol = {
        "record_type": "preregistered_research_protocol",
        "protocol_version": 1,
        "status": "PREREGISTERED",
        "study_id": STUDY_ID,
        "registered_on": datetime.now(timezone.utc).date().isoformat(),
        "candidate_source_sha": candidate_source_sha,
        "provider": "DEEPSEEK_API",
        "official_endpoint": "https://api.deepseek.com",
        "workbench_or_console_access": False,
        "model_identifier": MODEL_NAME,
        "model_alias_is_immutable_revision": False,
        "pricing_version": PRICING_VERSION,
        "input_price_usd_per_million_tokens": INPUT_PRICE,
        "output_price_usd_per_million_tokens": OUTPUT_PRICE,
        "prompt_version": PROMPT_VERSION,
        "strategies": [
            "LLM_DIRECT",
            "HYBRID_LLM_OR_TOOLS_USING_THE_SHARED_DIRECT_PROPOSAL_CANDIDATE_SET",
        ],
        "paired_execution_contract": (
            "Exactly one DirectPlanProposal response is requested per task. The Direct "
            "arm is evaluated without repair. The paired Hybrid arm gives OR-Tools the "
            "same request, registered facts and route snapshot, plus the model-proposed "
            "city IDs and any registered destination/must-visit stops. If the model "
            "returns no valid city, the preregistered case candidate list is used and "
            "that fallback is recorded. No second model call or external tool call is made."
        ),
        "information_and_evaluator_contract": (
            "Both paired arms use the same task request, closed-world candidate list, "
            "fixed route evidence and independent expected outcome. Live route evidence "
            "is passed to both the direct evaluator and OR-Tools. Current route status, "
            "live price, lodging inventory, live availability and detailed route geometry "
            "are not supplied. Unknown-field reporting is typed only for DirectPlanProposal; "
            "the Hybrid candidate schema lacks a comparable typed field and is reported as such."
        ),
        "evaluator": {
            "direct": "app.evaluation.planning_strategies.evaluate_direct_proposal",
            "hybrid": "app.evaluation.planning_strategies.evaluate_solver_itinerary",
            "solver": "app.planning.optimizer.optimize_itinerary",
            "candidate_derivation": "backend/scripts/run_final_live_prospective_eval.py::_hybrid_candidate_ids",
            "version": "final-live-paired-evaluator-v1",
        },
        "sample_size": 6,
        "task_categories": [
            "natural_language_constraint_extraction",
            "incomplete_information",
            "budget_conflict",
            "fixed_historical_route_evidence",
            "multiple_required_destinations",
            "infeasible_constraint_conflict",
            "unknown_travel_information_preservation",
        ],
        "task_generation_order": "Generated only after candidate source freeze; answer key stored separately from model prompt inputs.",
        "task_dataset_path": "research/results/final-freeze-2026-12-08/LIVE_PROSPECTIVE_TASKS_V1.json",
        "task_dataset_sha256": sha256_bytes(dataset_bytes),
        "answer_key_path": "research/results/final-freeze-2026-12-08/LIVE_PROSPECTIVE_ANSWER_KEY_V1.json",
        "answer_key_sha256": sha256_bytes(answer_bytes),
        "route_source_path": "research/results/v1.2.0/REAL_ROUTE_WEATHER_SOLVER_SMOKE_2026-12-08.json",
        "route_source_sha256": route_source_sha,
        "route_source_timestamp": "2026-12-07T22:19:39.476934Z",
        "route_source_usage": "Historical fixed study input only; no new OSRM or weather requests.",
        "budget": {
            "batch_cap_usd": BATCH_CAP,
            "phase_cap_usd": PHASE_CAP,
            "existing_gate_e_estimate_usd": "0.090062",
            "existing_gate_e_database_batches_usd": "0.078363",
            "historical_gate_e_import_usd": "0.011699",
            "remaining_gate_e_estimate_usd_before_run": "0.029938",
            "per_run_cap_usd": RUN_CAP,
            "maximum_model_calls": 6,
            "maximum_output_tokens": MAX_OUTPUT_TOKENS,
            "authorized_cumulative_campaign_cap_usd": "1.000000",
            "existing_campaign_estimate_usd": "0.315170",
            "existing_usage_ledger_event_count": 673,
            "balance_preflight_minimum_usd_equivalent": "0.040000",
            "preflight_failure_rule": "Do not call if available balance is below twice the batch cap, the ledger is not READY, or estimated/reserved/unknown cost conflicts with any cap.",
        },
        "stop_rule": [
            "No retries.",
            "Stop remaining cases after any provider/runtime failure.",
            "Stop remaining cases if reserved or unknown cost is nonzero.",
            "Stop before any call whose reservation would exceed run, batch, phase or campaign cap.",
            "Do not alter prompt, candidate source, tasks, answer key or evaluator after the first paid call.",
        ],
        "forbidden_actions": [
            "DeepSeek Workbench or account console access",
            "account top-up or automatic payment changes",
            "AWS Bedrock inference",
            "new public travel-provider requests",
            "booking, payment or inventory claims",
            "hidden reasoning retention",
            "automatic retry after any provider failure",
        ],
    }
    return protocol, dataset, answer_key


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-source-sha", required=True)
    args = parser.parse_args()
    protocol, dataset, answer_key = build_protocol(args.candidate_source_sha)
    FREEZE_DIR.mkdir(parents=True, exist_ok=True)
    outputs = {
        FREEZE_DIR / "LIVE_PROSPECTIVE_PROTOCOL_V1.json": protocol,
        FREEZE_DIR / "LIVE_PROSPECTIVE_TASKS_V1.json": dataset,
        FREEZE_DIR / "LIVE_PROSPECTIVE_ANSWER_KEY_V1.json": answer_key,
    }
    if any(path.exists() for path in outputs):
        raise SystemExit("Refusing to overwrite any preregistration artifact.")
    for path, value in outputs.items():
        path.write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    print(
        json.dumps(
            {
                "study_id": STUDY_ID,
                "candidate_source_sha": args.candidate_source_sha,
                "task_count": len(dataset["cases"]),
                "protocol_sha256": sha256_bytes(
                    (FREEZE_DIR / "LIVE_PROSPECTIVE_PROTOCOL_V1.json").read_bytes()
                ),
                "task_dataset_sha256": protocol["task_dataset_sha256"],
                "answer_key_sha256": protocol["answer_key_sha256"],
                "model_keys_or_answers_printed": False,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
