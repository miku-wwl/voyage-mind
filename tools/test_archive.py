from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from archive import ArchiveError, is_archived_path, validate_output_path, write_exclusive

INDEX = {
    "exact_paths": ["docs/RESEARCH_ROADMAP.md"],
    "scopes": [
        {"path_prefix": "research/", "excluded_paths": []},
        {
            "path_prefix": "backend/scripts/",
            "excluded_paths": [
                "backend/scripts/benchmark_runtime.py",
                "backend/scripts/import_historical_usage.py",
            ],
        },
    ],
}


class ArchiveSafetyTests(unittest.TestCase):
    def test_allows_historical_prefix_and_exact_allowlist(self):
        self.assertTrue(is_archived_path(INDEX, "research/results/run.json"))
        self.assertTrue(is_archived_path(INDEX, "docs/RESEARCH_ROADMAP.md"))
        self.assertTrue(is_archived_path(INDEX, "backend/scripts/run_live.py"))

    def test_rejects_traversal_absolute_and_drive_paths(self):
        for value in (
            "../backend/app/main.py",
            "research/../../.env",
            "research//results/x.json",
            "research/./results/x.json",
            "C:\\secret.txt",
            "/etc/passwd",
        ):
            with self.subTest(value=value):
                self.assertFalse(is_archived_path(INDEX, value))

    def test_rejects_current_runtime_and_maintenance_files(self):
        for value in (
            "backend/app/main.py",
            "frontend/src/main.tsx",
            "backend/scripts/benchmark_runtime.py",
            "backend/scripts/import_historical_usage.py",
            "backend/maintenance/import_historical_usage.py",
            "docs/UNKNOWN.md",
        ):
            with self.subTest(value=value):
                self.assertFalse(is_archived_path(INDEX, value))

    def test_output_must_be_outside_repository(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "repo"
            root.mkdir()
            with self.assertRaises(ArchiveError):
                validate_output_path(root, root / "recovered.txt")
            self.assertEqual(
                validate_output_path(root, Path(temp) / "restore" / "item.txt"),
                Path(temp) / "restore" / "item.txt",
            )

    def test_write_is_exclusive(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "restored.bin"
            write_exclusive(target, b"original")
            with self.assertRaises(FileExistsError):
                write_exclusive(target, b"overwrite")
            self.assertEqual(target.read_bytes(), b"original")


if __name__ == "__main__":
    unittest.main()
