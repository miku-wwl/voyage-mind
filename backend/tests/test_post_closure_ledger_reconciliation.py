from __future__ import annotations

import pytest

from scripts.run_live_memory_multiagent import _post_closure_increment_rows


def test_post_closure_rows_require_explicit_marker_and_unique_batch_ids() -> None:
    registered = {"batch_id": "study-batch", "post_closure_increment": True}
    historic = {"batch_id": "old-batch", "post_closure_increment": False}

    assert _post_closure_increment_rows({"additional_batches": [historic, registered]}) == [
        registered
    ]


def test_duplicate_post_closure_batch_ids_are_rejected() -> None:
    duplicate_rows = [
        {"batch_id": "study-batch", "post_closure_increment": True},
        {"batch_id": "study-batch", "post_closure_increment": True},
    ]

    with pytest.raises(RuntimeError, match="missing or duplicated"):
        _post_closure_increment_rows({"additional_batches": duplicate_rows})
