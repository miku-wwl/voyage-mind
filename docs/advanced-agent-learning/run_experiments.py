from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXECUTION_COMMIT = "42e17c18941866210bd87791c4ec962420d36ae3"
HISTORICAL_BASE = "56c185dbdd8f6adb81f6d8ebea8fb1ba96826370"
INDEX_FILE = Path("results/TRAINING_EXPERIMENT_INDEX.json")
SOURCE_FILES = (
    ROOT / "src" / "learning_labs.py",
    ROOT / "src" / "policy_learning.py",
    ROOT / "src" / "prepare_training_data.py",
    ROOT / "src" / "tiny_lm.py",
    Path(__file__),
)
EVIDENCE_FILES = (
    "data/policy_splits.json",
    "data/tiny_lm_text_splits.json",
    "data/agent_lightning_synthetic_trajectories.json",
    "results/EXPERIMENT_RESULTS.json",
    "results/POLICY_TRAINING_RESULTS.json",
    "results/TINY_LM_RESULTS.json",
    "results/linucb_state.npz",
    "results/logistic_regression.npz",
    "results/neural_policy.npz",
    "results/tiny_causal_lm.npz",
)


def file_bytes(path: Path) -> bytes:
    data = path.read_bytes()
    return data.replace(b"\r\n", b"\n") if path.suffix in {".py", ".json"} else data


def describe_file(path: Path) -> dict[str, str | int]:
    data = file_bytes(path)
    return {"size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def source_hashes() -> dict[str, str | int]:
    return {path.name: describe_file(path)["sha256"] for path in SOURCE_FILES}


def build_training_index(evidence_root: Path) -> dict[str, object]:
    result = json.loads((evidence_root / "results/EXPERIMENT_RESULTS.json").read_bytes())
    published = evidence_root == ROOT
    return {
        "schema_version": 2,
        "hash_basis": "LF canonical Python/JSON bytes; binary artifacts use exact file bytes",
        "accepted_execution": "archived fixed-seed CPU run" if published else "local CPU replay",
        "recorded_execution_source_commit": EXECUTION_COMMIT if published else None,
        "recorded_execution_git_base_sha": HISTORICAL_BASE if published else None,
        "recorded_execution_source_file_sha256": result["experiment_source_sha256"],
        "current_source_file_sha256": source_hashes(),
        "artifacts": {name: describe_file(evidence_root / name) for name in EVIDENCE_FILES},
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


def write_training_index(evidence_root: Path, index: dict[str, object]) -> None:
    (evidence_root / INDEX_FILE).write_text(
        json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8", newline="\n",
    )


def run_experiments(evidence_root: Path, *, require_disjoint_windows: bool = False) -> None:
    sys.path.insert(0, str(ROOT / "src"))
    from learning_labs import run_labs_a_to_h
    from policy_learning import run_policy_experiments
    from prepare_training_data import write_dataset
    from tiny_lm import train as train_tiny_lm

    output = evidence_root / "results"
    language_model = train_tiny_lm(output, steps=240, require_disjoint_windows=require_disjoint_windows)
    basic = run_labs_a_to_h()
    training_data = write_dataset(output)
    policy = run_policy_experiments(output)
    result = {
        "schema_version": 1,
        "execution": {"paid_model_calls": 0, "cloud_resources_created": 0,
                      "python": sys.version.split()[0], "numpy": __import__("numpy").__version__},
        "lab_a_to_h": basic,
        "offline_training_dataset": training_data,
        "policy_training": policy,
        "tiny_language_model": language_model,
        "experiment_source_sha256": source_hashes(),
    }
    destination = output / "EXPERIMENT_RESULTS.json"
    destination.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8", newline="\n",
    )
    write_training_index(evidence_root, build_training_index(evidence_root))
    print(json.dumps({
        "output": str(destination),
        "tiny_lm_steps": language_model["optimizer_steps"],
        "tiny_lm_parameters": language_model["trainable_parameter_count"],
        "tiny_lm_weight_hash_changed": language_model["weights_changed"],
        "tiny_lm_evaluation_loss_reduction": language_model["evaluation_loss_reduction"],
        "tiny_lm_evaluation_window_overlap_with_train": language_model["evaluation_window_overlap_with_train"],
        "tiny_lm_checkpoint_sha256": language_model["checkpoint_sha256"],
        "agent_lightning_dataset": training_data,
    }, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the CPU labs or verify their evidence index.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--index-only", action="store_true", help="Rebuild the checksum index without training.")
    mode.add_argument("--check-index", action="store_true", help="Verify the index without writing any files.")
    mode.add_argument("--tiny-lm-supplement", action="store_true", help="Execute the frozen three-seed held-out grammar study.")
    parser.add_argument("--output-dir", type=Path, help="Destination or evidence root for a local replay.")
    parser.add_argument("--require-disjoint-windows", action="store_true",
                        help="Reject TinyLM training when evaluation windows also occur in training.")
    args = parser.parse_args()
    if args.check_index or args.index_only:
        evidence_root = args.output_dir.resolve() if args.output_dir else ROOT
        try:
            index = build_training_index(evidence_root)
            if args.check_index:
                recorded = json.loads((evidence_root / INDEX_FILE).read_bytes())
                if recorded != index:
                    parser.exit(1, "Training index differs from current source or evidence files.\n")
                print(json.dumps({"status": "PASS", "index": INDEX_FILE.as_posix()}))
            else:
                write_training_index(evidence_root, index)
                print(json.dumps({"status": "REBUILT", "index": INDEX_FILE.as_posix()}))
        except (FileNotFoundError, KeyError, json.JSONDecodeError) as exc:
            parser.exit(1, f"Could not verify or rebuild the training index: {exc}\n")
        return

    repo = ROOT.parent.parent
    default_dir = repo / "work/advanced-learning-replay" if (repo / ".git").exists() else ROOT / "replay"
    evidence_root = args.output_dir.resolve() if args.output_dir else default_dir
    if evidence_root == ROOT:
        parser.error("--output-dir must differ from the archived evidence root")
    if args.tiny_lm_supplement:
        sys.path.insert(0, str(ROOT / "src"))
        from tiny_lm_supplement import run_supplement

        run_supplement(evidence_root / "tiny-lm-supplement")
        return
    try:
        run_experiments(evidence_root, require_disjoint_windows=args.require_disjoint_windows)
    except ValueError as exc:
        parser.exit(1, f"Lab replay rejected: {exc}\n")


if __name__ == "__main__":
    main()
