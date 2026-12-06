from __future__ import annotations

import argparse
import json

from app.evaluation.dspy_optimization import build_dspy_optimization_plan


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Prepare a zero-call DSPy GEPA experiment plan without loading prompt candidates."
    )
    parser.add_argument("--dataset-version", default="planning-research-v2")
    args = parser.parse_args()
    print(json.dumps(build_dspy_optimization_plan(args.dataset_version), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
