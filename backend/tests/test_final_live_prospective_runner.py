import hashlib
import json
from datetime import date

from app.agent.plan_schemas import DirectPlanProposal, PlanDayProposal
from app.domain.schemas import TripRequest
from app.planning.optimizer import NoFeasiblePlan, optimize_itinerary
from scripts.register_final_live_prospective import ROUTE_SOURCE_PATH, build_cases
from scripts.run_final_live_prospective_eval import (
    _has_confirmed_usage,
    _has_zero_unresolved_cost,
    _hybrid_candidate_ids,
    _route_matrix,
    _sha256_matches_text,
)


def test_hybrid_arm_uses_model_cities_and_always_adds_registered_required_stops() -> None:
    request = TripRequest(
        goal="Visit Milford Sound and end at Te Anau.",
        origin="Queenstown",
        destination="Te Anau",
        must_visit=["Milford Sound"],
        start_date=date(2027, 3, 1),
        end_date=date(2027, 3, 2),
        max_daily_driving_minutes=360,
    )
    case = {
        "candidate_city_ids": ["milford-sound", "te-anau", "queenstown"],
    }
    proposal = DirectPlanProposal(
        status="FEASIBLE",
        days=[
            PlanDayProposal(
                day=1,
                date=date(2027, 3, 1),
                city_id="milford-sound",
            )
        ],
        unknown_constraints_preserved=[
            "REAL_ROUTE_GEOMETRY",
            "LIVE_PRICE",
            "LIVE_AVAILABILITY",
        ],
        summary="A two-day route proposal.",
    )

    city_ids, source = _hybrid_candidate_ids(case, request, proposal)

    assert city_ids == ["milford-sound", "te-anau"]
    assert source == "MODEL_PROPOSED_CITIES_PLUS_REGISTERED_REQUIRED_STOPS"


def test_hybrid_arm_uses_registered_fallback_when_direct_proposes_no_stops() -> None:
    request = TripRequest(
        goal="Need more information.",
        origin="Queenstown",
        start_date=date(2027, 3, 1),
        end_date=date(2027, 3, 1),
    )
    case = {"candidate_city_ids": ["milford-sound", "te-anau"]}
    proposal = DirectPlanProposal(
        status="INSUFFICIENT_DATA",
        days=[],
        unknown_constraints_preserved=[
            "REAL_ROUTE_GEOMETRY",
            "LIVE_PRICE",
            "LIVE_AVAILABILITY",
        ],
        summary="Please provide a destination.",
    )

    city_ids, source = _hybrid_candidate_ids(case, request, proposal)

    assert city_ids == ["milford-sound", "te-anau"]
    assert source == "REGISTERED_CASE_FALLBACK_MODEL_RETURNED_NO_VALID_CITY"


def test_route_matrix_uses_fixed_saved_provider_evidence() -> None:
    case = {
        "route_facts": [
            {
                "origin_id": "queenstown",
                "destination_id": "milford-sound",
                "duration_seconds": 13_860,
                "distance_m": 286_852,
                "source_title": "OSRM driving route matrix over OpenStreetMap data",
                "license": "OpenStreetMap data under ODbL; OSRM software under BSD-2-Clause",
                "retrieved_at": "2026-12-07T22:19:39.476934Z",
            }
        ]
    }

    matrix = _route_matrix(case)

    assert matrix[("queenstown", "milford-sound")]["duration_seconds"] == 13_860
    assert matrix[("queenstown", "milford-sound")]["distance_m"] == 286_852
    assert (
        matrix[("queenstown", "milford-sound")]["source"]["retrieved_at"]
        == "2026-12-07T22:19:39.476934Z"
    )


def test_known_token_usage_attempt_uses_estimated_status_after_ledger_settlement() -> None:
    assert _has_confirmed_usage({"attempt_statuses": ["ESTIMATED"]})


def test_usage_state_stops_when_reserved_unknown_or_multiple_attempts_exist() -> None:
    assert not _has_confirmed_usage({"attempt_statuses": ["RESERVED"]})
    assert not _has_confirmed_usage({"attempt_statuses": ["USAGE_UNKNOWN"]})
    assert not _has_confirmed_usage({"attempt_statuses": ["ESTIMATED", "ESTIMATED"]})
    assert not _has_confirmed_usage({"attempt_statuses": ["SETTLED"]})


def test_zero_unresolved_cost_accepts_numeric_zero_serializations_only() -> None:
    assert _has_zero_unresolved_cost(
        {"reserved_cost_usd": "0", "unknown_cost_usd": "0.000000"}
    )
    assert _has_zero_unresolved_cost(
        {"reserved_cost_usd": "0.000000", "unknown_cost_usd": "0"}
    )
    assert not _has_zero_unresolved_cost(
        {"reserved_cost_usd": "0", "unknown_cost_usd": "0.000001"}
    )
    assert not _has_zero_unresolved_cost(
        {"reserved_cost_usd": "invalid", "unknown_cost_usd": "0"}
    )


def test_registered_json_sha256_matches_windows_line_endings(tmp_path) -> None:
    lf = tmp_path / "evidence.json"
    crlf = tmp_path / "evidence-crlf.json"
    lf.write_bytes(b'{\n  "status": "ok"\n}\n')
    crlf.write_bytes(b'{\r\n  "status": "ok"\r\n}\r\n')

    lf_digest = hashlib.sha256(lf.read_bytes()).hexdigest()
    crlf_digest = hashlib.sha256(crlf.read_bytes()).hexdigest()
    assert _sha256_matches_text(lf, lf_digest)
    assert _sha256_matches_text(lf, crlf_digest)
    assert _sha256_matches_text(crlf, lf_digest)
    assert _sha256_matches_text(crlf, crlf_digest)


def test_preregistered_answer_key_matches_independent_solver_outcomes() -> None:
    route_result = json.loads(ROUTE_SOURCE_PATH.read_text(encoding="utf-8"))
    cases, answer_key = build_cases(route_result)
    expected_by_id = {item["id"]: item["expected_outcome"] for item in answer_key}

    assert len(cases) == 6
    for case in cases:
        request = TripRequest.model_validate(case["request"])
        try:
            optimize_itinerary(
                request,
                candidate_cities=case["candidate_city_ids"],
                live_route_matrix=_route_matrix(case),
            )
        except NoFeasiblePlan as exc:
            actual = exc.outcome
        else:
            actual = "FEASIBLE"

        assert actual == expected_by_id[case["id"]], case["id"]
