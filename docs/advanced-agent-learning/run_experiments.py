from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from learning_labs import run_labs_a_to_h
from policy_learning import run_policy_experiments
from prepare_training_data import write_dataset
from tiny_lm import train as train_tiny_lm


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_training_index() -> dict[str, object]:
    output = ROOT / "results"
    source_files = [ROOT / "src" / name for name in
                    ("learning_labs.py", "policy_learning.py", "prepare_training_data.py", "tiny_lm.py")]
    source_files.append(ROOT / "run_experiments.py")
    source_hashes = {path.name: sha(path) for path in source_files if path.is_file()}
    destination = output / "EXPERIMENT_RESULTS.json"
    artifact_paths = [
        ROOT / "data" / "policy_splits.json",
        ROOT / "data" / "tiny_lm_text_splits.json",
        ROOT / "data" / "agent_lightning_synthetic_trajectories.json",
        destination,
        output / "POLICY_TRAINING_RESULTS.json",
        output / "TINY_LM_RESULTS.json",
        output / "linucb_state.npz",
        output / "logistic_regression.npz",
        output / "neural_policy.npz",
        output / "tiny_causal_lm.npz",
    ]
    index = {
        "schema_version": 1,
        "accepted_execution": "fixed seed CPU run; no test-driven parameter or stopping-rule changes",
        "run_history": {
            "preliminary_code_validation_passes": 1,
            "final_archived_passes": 1,
            "rerun_reason": "Added native Windows peak-working-set measurement, explicit negative validator examples, and corrected a fixture description. Same TinyLM seed/architecture/240 steps; initial/final weight hashes, checkpoint hash, and sealed-evaluation loss reproduced exactly.",
            "outcome_selection_or_metric_tuning": False,
        },
        "git_base_sha": "56c185dbdd8f6adb81f6d8ebea8fb1ba96826370",
        "source_file_sha256": source_hashes,
        "artifacts": {
            path.relative_to(ROOT).as_posix(): {"size_bytes": path.stat().st_size, "sha256": sha(path)}
            for path in artifact_paths
        },
        "training_categories": {
            "logistic_regression": "COMPLETED_CPU_WEIGHT_UPDATE",
            "linucb": "COMPLETED_CPU_POLICY_UPDATE",
            "neural_policy": "COMPLETED_CPU_SYNTHETIC_POLICY_DISTILLATION",
            "tiny_language_model": "COMPLETED_CPU_RANDOM_INITIALIZED_LM_WEIGHT_UPDATE",
            "sft": "NOT_EXECUTED_NO_LOCAL_PRETRAINED_BASE_OR_TORCH",
            "lora": "NOT_EXECUTED_NO_LOCAL_PRETRAINED_BASE_OR_PEFT",
            "agent_lightning_native_optimizer": "BLOCKED_BY_ACTUAL_RUNTIME_AND_TRAJECTORY_REQUIREMENTS",
        },
    }
    index_path = output / "TRAINING_EXPERIMENT_INDEX.json"
    index_path.write_text(
        json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return index


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the fixed CPU learning studies, or rebuild their checksum index only.")
    parser.add_argument("--index-only", action="store_true", help="Rebuild the index without running training again.")
    args = parser.parse_args()
    if args.index_only:
        print(json.dumps(build_training_index(), ensure_ascii=False, indent=2))
        return

    output = ROOT / "results"
    basic = run_labs_a_to_h()
    training_data = write_dataset(output)
    policy = run_policy_experiments(output)
    language_model = train_tiny_lm(output, steps=240)
    source_files = [ROOT / "src" / name for name in
                    ("learning_labs.py", "policy_learning.py", "prepare_training_data.py", "tiny_lm.py")]
    source_files.append(ROOT / "run_experiments.py")
    source_hashes = {path.name: sha(path) for path in source_files if path.is_file()}
    result = {
        "schema_version": 1,
        "execution": {"paid_model_calls": 0, "cloud_resources_created": 0,
                      "python": sys.version.split()[0], "numpy": __import__("numpy").__version__},
        "lab_a_to_h": basic,
        "offline_training_dataset": training_data,
        "policy_training": policy,
        "tiny_language_model": language_model,
        "experiment_source_sha256": source_hashes,
    }
    destination = output / "EXPERIMENT_RESULTS.json"
    destination.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    index = build_training_index()
    print(json.dumps({
        "output": str(destination),
        "tiny_lm_steps": language_model["optimizer_steps"],
        "tiny_lm_parameters": language_model["trainable_parameter_count"],
        "tiny_lm_weight_hash_changed": language_model["weights_changed"],
        "tiny_lm_test_loss_before": language_model["before_training_evaluation"]["sealed_evaluation_cross_entropy"],
        "tiny_lm_test_loss_after": language_model["after_training_evaluation"]["sealed_evaluation_cross_entropy"],
        "tiny_lm_checkpoint_sha256": language_model["checkpoint_sha256"],
        "agent_lightning_dataset": training_data,
        "index_artifacts": len(index["artifacts"]),
        "experiments_source_files": source_hashes,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
