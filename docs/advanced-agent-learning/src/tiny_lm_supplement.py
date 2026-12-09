from __future__ import annotations

import itertools
import json
import random
from pathlib import Path

import numpy as np

import tiny_lm

ROOT = Path(__file__).resolve().parent.parent
STUDY = ROOT / "supplement"
VERSION = "tinylm-heldout-grammar-v1"
SPLITS = {
    "train": [
        "trip={0};route={1};budget={2};days={3}.",
        "from {0} take the {1} trail and stay {3} nights on a {2} budget.",
    ],
    "development": [
        "{2} allowance for {3} nights near {0}, via the {1} path.",
        "via {1}, traveller stays {3} nights around {0}; spend {2}.",
    ],
    "sealed_evaluation": [
        "reserve {3} nights by {0}; travel {1} on {2} fares.",
        "the plan allows {2} fares, follows {1}, then visits {0} for {3} nights.",
    ],
}
CITIES = ("cedar", "harbor", "maple", "willow", "birch", "delta")
ROUTES = ("coast", "forest", "inland")
BUDGETS = ("low", "mid", "high")
DAYS = ("one", "two", "three", "four")
COUNTS = (120, 42, 42)
DATASET_SEED = 20261210
TRAINING_SEEDS = (1729, 2718, 3141)
CONTEXT = 24
STEPS = 240


def dataset():
    plans = list(itertools.product(CITIES, ROUTES, BUDGETS, DAYS))
    random.Random(DATASET_SEED).shuffle(plans)
    start = 0
    result = {}
    for (name, templates), count in zip(SPLITS.items(), COUNTS, strict=True):
        result[name] = [
            {"fields": list(fields), "template_index": index % len(templates),
             "text": templates[index % len(templates)].format(*fields)}
            for index, fields in enumerate(plans[start:start + count])
        ]
        start += count
    return result


def _substrings(rows, width):
    tokens = [tiny_lm.encode(row["text"]) for row in rows]
    return {tuple(line[position:position + width]) for line in tokens for position in range(len(line) - width + 1)}


def split_checks(records):
    checks = {}
    for first, second in itertools.combinations(records, 2):
        left, right = records[first], records[second]
        left_grams, right_grams = _substrings(left, 8), _substrings(right, 8)
        checks[f"{first}:{second}"] = {
            "semantic_tuples": len({tuple(row["fields"]) for row in left} & {tuple(row["fields"]) for row in right}),
            "template_overlap": len(set(SPLITS[first]) & set(SPLITS[second])),
            "sentences": len({row["text"] for row in left} & {row["text"] for row in right}),
            "context_or_target_windows": len(_substrings(left, CONTEXT) & _substrings(right, CONTEXT)),
            "full_context_target_windows": len(_substrings(left, CONTEXT + 1) & _substrings(right, CONTEXT + 1)),
            "shared_eight_token_grams": len(left_grams & right_grams),
            "eight_gram_jaccard": round(len(left_grams & right_grams) / len(left_grams | right_grams), 6),
        }
    return checks


def run_supplement(output: Path) -> None:
    protocol = json.loads((STUDY / "PROTOCOL.json").read_bytes())
    raw = (STUDY / "DATASET.json").read_bytes()
    if tiny_lm.digest(raw) != protocol["dataset_file_sha256"]:
        raise ValueError("TinyLM supplement dataset differs from its frozen protocol.")
    records = json.loads(raw)
    if records != dataset():
        raise ValueError("TinyLM supplement split cannot be regenerated exactly.")
    checks = split_checks(records)
    allowed_overlap = {"shared_eight_token_grams", "eight_gram_jaccard"}
    for pair, measures in checks.items():
        for measure, value in measures.items():
            if measure not in allowed_overlap and value != 0:
                raise ValueError(f"Unexpected TinyLM supplement overlap in {pair}: {measure}={value}")
    splits = {name: [row["text"] for row in rows] for name, rows in records.items()}
    targets = {name: tiny_lm.windows(lines, CONTEXT)[1] for name, lines in splits.items()}
    counts = np.bincount(targets["train"].ravel(), minlength=len(tiny_lm.VOCAB)) + 1
    log_probs = np.log(counts / counts.sum())
    unigram = {name: round(float(-log_probs[values].mean()), 6) for name, values in targets.items()}
    runs = []
    for seed in TRAINING_SEEDS:
        trained = tiny_lm.train(
            output / str(seed), dataset=splits, seed=seed, context=CONTEXT, steps=STEPS,
            require_disjoint_windows=True,
        )
        runs.append({
            key: trained[key] for key in (
                "parameter_count", "optimizer_steps", "window_counts", "initial_weight_hash", "final_weight_hash",
                "weights_changed", "checkpoint_sha256", "before_training_evaluation", "after_training_evaluation",
            )
        } | {"seed": seed, "wall_time_seconds": trained["wall_time_seconds"]})
    result = {
        "dataset_version": VERSION, "dataset_file_sha256": protocol["dataset_file_sha256"],
        "split_integrity": checks, "records": dict(zip(SPLITS, COUNTS, strict=True)), "benchmark": "add-one unigram",
        "unigram_cross_entropy": unigram, "runs": runs, "paid_requests": 0, "numpy": np.__version__,
        "scope": "Generated character sequences with held-out sentence grammars and semantic tuples. Short lexical patterns overlap.",
    }
    (output / "SUPPLEMENT_RESULTS.json").write_bytes(tiny_lm.canonical_json(result) + b"\n")
    print(json.dumps(result, indent=2))
