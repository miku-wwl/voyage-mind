from __future__ import annotations

import pytest

from scripts.run_prospective_challenge_v1 import (
    _answer_case,
    _public_case,
    _score,
    _validate_sample_size,
)


def test_frozen_sample_size_is_checked_before_generation() -> None:
    _validate_sample_size({"generation": {"sample_size": 24}, "evaluation": {"sample_size": 24}})

    with pytest.raises(ValueError):
        _validate_sample_size({"generation": {"sample_size": 24}, "evaluation": {"sample_size": 20}})


def test_public_challenge_case_does_not_expose_answer_key_fields() -> None:
    case = _public_case(
        "challenge-01",
        {"goal": "Plan a trip."},
    )

    assert "expected_outcome" not in case
    assert "construction_category" not in case
    assert "independent_feasible_witness_city_ids" not in case
    assert "independent_infeasibility_proof" not in case


def test_evaluator_scores_only_after_predictions_are_recorded() -> None:
    predictions = {
        "predictions": [
            {
                "case_id": "challenge-01",
                "reported_outcome": "FEASIBLE",
                "hard_constraint_violations": [],
            }
        ]
    }
    answer_key = {
        "answers": [
            _answer_case("challenge-01", "FEASIBLE", feasible_witness=["queenstown"])
        ]
    }

    result = _score(predictions, answer_key)

    assert predictions["predictions"][0]["case_id"] == "challenge-01"
    assert result["task_successes"] == 1
    assert result["case_results"][0]["constructive_evidence_present"] is True


def test_correct_infeasibility_with_separate_proof_counts_as_success() -> None:
    predictions = {
        "predictions": [
            {
                "case_id": "challenge-02",
                "reported_outcome": "INFEASIBLE",
                "hard_constraint_violations": ["excluded_places"],
                "selected_city_ids": [],
            }
        ]
    }
    answer_key = {
        "answers": [
            _answer_case(
                "challenge-02",
                "INFEASIBLE",
                infeasibility_proof={"reason": "REQUESTED_DESTINATION_IS_EXCLUDED"},
            )
        ]
    }

    result = _score(predictions, answer_key)

    assert result["task_successes"] == 1
    assert result["independent_validation_pass_rate"] == 1.0
