from __future__ import annotations

import hashlib
import json
from pathlib import Path

DATASET_DIR = Path(__file__).with_name("datasets")
ALLOWED_DATASETS = {
    "nz-reference-v1": DATASET_DIR / "nz-reference-v1.json",
    "planning-research-v1": DATASET_DIR / "planning-research-v1.json",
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
