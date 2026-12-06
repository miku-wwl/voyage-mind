from __future__ import annotations

import hashlib
import json
from pathlib import Path

DATASET_DIR = Path(__file__).with_name("datasets")
ALLOWED_DATASETS = {
    "nz-reference-v1": DATASET_DIR / "nz-reference-v1.json",
    "planning-research-v1": DATASET_DIR / "planning-research-v1.json",
    "planning-research-v2": DATASET_DIR / "planning-research-v2.json",
}


def load_dataset(version: str) -> dict:
    path = ALLOWED_DATASETS.get(version)
    if path is None:
        raise ValueError(f"Unknown evaluation dataset version: {version}")
    return json.loads(path.read_text(encoding="utf-8"))


def dataset_sha256(version: str) -> str:
    path = ALLOWED_DATASETS.get(version)
    if path is None:
        raise ValueError(f"Unknown evaluation dataset version: {version}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def select_evaluation_scenarios(dataset: dict, selected_split: str) -> list[dict]:
    """Select public research splits while keeping the v2 test set sealed until freeze."""
    requested = selected_split.upper()
    version = str(dataset.get("dataset_version", ""))
    if version == "planning-research-v2":
        if requested == "HELD_OUT_TEST":
            raise ValueError(
                "HELD_OUT_TEST is sealed until a candidate prompt is frozen and registered."
            )
        if requested == "ALL":
            selected = [
                scenario
                for scenario in dataset["scenarios"]
                if str(scenario.get("split", "")).upper() != "HELD_OUT_TEST"
            ]
        else:
            selected = [
                scenario
                for scenario in dataset["scenarios"]
                if str(scenario.get("split", "")).upper() == requested
            ]
    else:
        selected = [
            scenario
            for scenario in dataset["scenarios"]
            if requested == "ALL" or str(scenario.get("split", "")).upper() == requested
        ]
    if not selected:
        raise ValueError(f"No scenarios are available for selected split {selected_split}.")
    return selected
