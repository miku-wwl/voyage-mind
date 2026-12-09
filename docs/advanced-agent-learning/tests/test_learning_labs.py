from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import learning_labs as labs
import policy_learning as policy
import prepare_training_data as trajectories
import tiny_lm
import tiny_lm_supplement


class LabAcceptanceTests(unittest.TestCase):
    def test_held_out_grammar_evidence_has_disjoint_windows_and_verified_checkpoints(self) -> None:
        study = ROOT / "supplement"
        raw = (study / "DATASET.json").read_bytes()
        protocol = json.loads((study / "PROTOCOL.json").read_bytes())
        results = json.loads((study / "SUPPLEMENT_RESULTS.json").read_bytes())
        self.assertEqual(tiny_lm.digest(raw), protocol["dataset_file_sha256"])
        self.assertEqual(tiny_lm.digest((study / "PROTOCOL.json").read_bytes()), results["protocol_sha256"])
        checks = tiny_lm_supplement.split_checks(json.loads(raw))
        self.assertEqual(checks, results["split_integrity"])
        for metrics in checks.values():
            for key in ("semantic_tuples", "sentences", "template_overlap", "context_or_target_windows", "full_context_target_windows"):
                self.assertEqual(metrics[key], 0)
        for run in results["runs"]:
            weights = study / run["checkpoint"]
            self.assertEqual(tiny_lm.digest(weights.read_bytes()), run["checkpoint_sha256"])
            with np.load(weights, allow_pickle=False) as arrays:
                self.assertEqual(tiny_lm.weights_hash(dict(arrays)), run["final_weight_hash"])
            self.assertNotEqual(run["initial_weight_hash"], run["final_weight_hash"])

    def test_disjoint_window_mode_rejects_the_archived_split_before_writing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "results"
            with self.assertRaisesRegex(ValueError, "evaluation windows overlap training"):
                tiny_lm.train(output, steps=1, require_disjoint_windows=True)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_a_runtime_success_and_bounds(self) -> None:
        result = labs.lab_a()
        self.assertEqual(result["success"], "Weather is sunny.")
        self.assertEqual(result["unknown_tool_error"], "unknown_tool")
        self.assertEqual(result["timeout_error"], "timeout")
        self.assertEqual(result["tool_limit_error"], "tool_limit")
        self.assertEqual(result["step_limit_error"], "step_limit")

    def test_b_structured_calls_fail_closed(self) -> None:
        result = labs.lab_b()
        self.assertTrue(result["valid"]["ok"])
        self.assertEqual(result["missing"]["error"], "missing:city")
        self.assertEqual(result["wrong_type"]["error"], "invalid_type:city")
        self.assertEqual(result["unknown_tool"]["error"], "unknown_tool")
        self.assertEqual(result["large_result"]["error"], "output_too_large")

    def test_c_control_flows_react_to_observation_differently(self) -> None:
        result = labs.lab_c()
        self.assertEqual(result["react_weather_changed"]["calls"][-1], "route_short")
        self.assertEqual(result["plan_execute"]["calls"][-1], "route_rain_safe")
        self.assertEqual(result["plan_failure"]["state"]["route"], "failed")

    def test_d_solver_returns_independently_validated_plan(self) -> None:
        result = labs.lab_d()
        self.assertIn("excluded_place_selected", result["direct_violations"])
        self.assertEqual(result["solver"]["validator_errors"], [])
        self.assertTrue(result["infeasible_fixture"]["correctly_infeasible"])

    def test_e_seeded_error_repair_modes_are_distinct(self) -> None:
        result = labs.lab_e()
        self.assertTrue(result["none"]["final_errors"])
        self.assertEqual(result["deterministic"]["final_errors"], [])
        self.assertEqual(result["fixture_agent"]["final_errors"], [])
        self.assertNotEqual(result["deterministic"]["revision_steps"], result["fixture_agent"]["revision_steps"])

    def test_f_expired_memory_and_current_request_precedence(self) -> None:
        result = labs.lab_f()
        self.assertNotIn("m3", result["retrieval"]["expired"])
        self.assertEqual(result["constraint_preservation"]["current_budget"], 100)
        self.assertEqual(labs.cosine([1, 0], [1, 0]), 1.0)

    def test_g_shared_budget_caps_workers(self) -> None:
        result = labs.lab_g()
        self.assertLessEqual(result["sequential_spent"], 0.05)
        self.assertAlmostEqual(result["parallel_spent"], 0.06)
        self.assertEqual(result["worker_failure"]["ok"], False)

    def test_h_hard_constraint_dominates_cost(self) -> None:
        result = labs.lab_h()
        self.assertLess(result["hard_violation_reward"], result["valid_reward"])
        self.assertGreater(result["naive_cost_only_violation"], result["naive_cost_only_valid"])

    def test_i_linucb_updates_parameters(self) -> None:
        train = policy.make_split(24, 12, "train")
        test = policy.make_split(12, 13, "test")
        _model, result = policy.run_linucb(train, test)
        self.assertEqual(result["optimizer_updates"], 24)
        self.assertTrue(result["parameters_changed"])

    def test_j_gradient_descent_changes_weights(self) -> None:
        result, _weights = policy.sigmoid_train()
        self.assertTrue(result["weight_changed"])
        self.assertGreater(result["train_loss_before"], result["train_loss_after"])

    def test_k_neural_policy_runs_on_disjoint_test(self) -> None:
        train = policy.make_split(24, 22, "train")
        dev = policy.make_split(12, 23, "dev")
        test = policy.make_split(12, 24, "test")
        result, params = policy.train_neural_policy(train, dev, test)
        self.assertTrue(result["weights_changed"])
        self.assertGreater(result["optimizer_steps"], 0)
        self.assertEqual(result["task_count"], 12)
        self.assertEqual(len(params["W1"]), 6)

    def test_tiny_lm_evaluation_weights_partial_batches(self) -> None:
        model = tiny_lm.initialize(np.random.default_rng(9), context=2, width=4)
        inputs = np.array([[1, 2], [1, 3], [4, 5]])
        targets = np.array([[2, 7], [3, 9], [5, 10]])
        single_batch = tiny_lm.evaluate(model, inputs, targets, batch_size=3)
        partial_last_batch = tiny_lm.evaluate(model, inputs, targets, batch_size=2)
        self.assertAlmostEqual(single_batch, partial_last_batch, places=7)
        self.assertEqual(tiny_lm.count_shared_windows(inputs, targets, inputs[:2], targets[:2]), 2)

    def test_training_data_is_synthetic_and_split_disjoint(self) -> None:
        dataset = trajectories.build_dataset()
        self.assertEqual(dataset["scenario_hash_overlap_count"], 0)
        self.assertFalse(dataset["training_status"].startswith("COMPLETED"))
        rows = [row for split in dataset["splits"].values() for row in split]
        self.assertFalse(any("token_ids" in row or "log_probabilities" in row for row in rows))
        self.assertTrue(any(row["validation_result"]["hard_violations"] for row in rows))

    def test_tiny_lm_causal_mask_and_real_weight_update(self) -> None:
        np = __import__("numpy")
        rng = np.random.default_rng(7)
        weights = tiny_lm.initialize(rng, context=8, width=4)
        x = np.asarray([[0, 2, 4, 6, 1, 3, 5, 7], [2, 3, 4, 5, 6, 7, 8, 9]], dtype=int)
        y = np.asarray([[2, 4, 6, 1, 3, 5, 7, 9], [3, 4, 5, 6, 7, 8, 9, 10]], dtype=int)
        logits, cache = tiny_lm.forward(weights, x)
        self.assertEqual(float(np.triu(cache["attention"], 1).sum()), 0.0)
        _loss, grad_logits = tiny_lm.softmax_loss(logits, y)
        grads = tiny_lm.backward(weights, cache, x, grad_logits)

        def scalar_loss(candidate: dict[str, np.ndarray]) -> float:
            candidate_logits, _ = tiny_lm.forward(candidate, x)
            return tiny_lm.softmax_loss(candidate_logits, y)[0]

        epsilon = 0.01
        original = float(weights["Wq"][0, 0])
        weights["Wq"][0, 0] = original + epsilon
        plus = scalar_loss(weights)
        weights["Wq"][0, 0] = original - epsilon
        minus = scalar_loss(weights)
        weights["Wq"][0, 0] = original
        numeric_gradient = (plus - minus) / (2 * epsilon)
        self.assertAlmostEqual(float(grads["Wq"][0, 0]), numeric_gradient, delta=0.025)
        with tempfile.TemporaryDirectory() as temp:
            result_dir = Path(temp) / "results"
            result = tiny_lm.train(result_dir, steps=2, context=12, width=4, batch_size=2)
            self.assertTrue(result["weights_changed"])
            self.assertEqual(result["optimizer_steps"], 2)
            self.assertTrue((result_dir / "tiny_causal_lm.npz").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
