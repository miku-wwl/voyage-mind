from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from app.memory.evaluation import evaluate_memory_context_dataset, evaluation_csv


def _source_sha(repository_root: Path) -> str:
    status = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=repository_root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if status:
        raise RuntimeError("Commit all source and dataset changes before creating memory research results.")
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repository_root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run offline memory and context comparisons.")
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()

    repository_root = Path(__file__).resolve().parents[2]
    source_sha = _source_sha(repository_root)
    result = evaluate_memory_context_dataset()
    result["source_git_sha"] = source_sha

    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "memory-context-v1-comparison.json"
    csv_path = args.output_dir / "memory-context-v1-comparison.csv"
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    csv_path.write_text(evaluation_csv(result), encoding="utf-8", newline="")

    print(
        json.dumps(
            {
                "dataset_version": result["dataset_version"],
                "dataset_sha256": result["dataset_sha256"],
                "source_git_sha": source_sha,
                "scenario_count": result["dataset_scenario_count"],
                "result_rows": len(result["results"]),
                "summaries": result["summaries"],
                "json": str(json_path),
                "csv": str(csv_path),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
