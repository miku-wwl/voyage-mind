from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

HERE = Path(__file__).parent
spec = importlib.util.spec_from_file_location("manifest_tools", HERE / "verify_product_manifest.py")
manifest_tools = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(manifest_tools)
learning_spec = importlib.util.spec_from_file_location("learning_manifest_tools", HERE / "build_learning_asset_manifest.py")
learning_manifest_tools = importlib.util.module_from_spec(learning_spec)
assert learning_spec and learning_spec.loader
learning_spec.loader.exec_module(learning_manifest_tools)


class ProductManifestRegressionTests(unittest.TestCase):
    def test_extra_learning_diagram_is_a_scope_regression(self) -> None:
        expected = {"research/protocols/p.json", "manual/diagrams/01.png"}
        actual = expected | {"manual/diagrams/22-end-to-end-product.svg"}
        diff = manifest_tools.compare_paths(expected, actual)
        self.assertEqual(diff["missing"], [])
        self.assertEqual(diff["unexpected"], ["manual/diagrams/22-end-to-end-product.svg"])

    def test_removed_product_asset_is_detected(self) -> None:
        expected = {"research/results/report.json", "manual/diagrams/01.png"}
        actual = {"research/results/report.json"}
        self.assertEqual(manifest_tools.compare_paths(expected, actual)["missing"], ["manual/diagrams/01.png"])

    def test_modified_asset_is_detected(self) -> None:
        import hashlib
        expected = {"size_bytes": 3, "sha256": hashlib.sha256(b"old").hexdigest()}
        self.assertEqual(manifest_tools.verify_asset_bytes(b"new", expected), ["sha256"])

    def test_cache_names_are_outside_product_scope(self) -> None:
        self.assertFalse(manifest_tools.is_allowed_product_path("manual/.pytest_cache/fake.json"))
        self.assertFalse(manifest_tools.is_allowed_product_path("research/results/tmp/fake.json"))
        self.assertTrue(manifest_tools.is_allowed_product_path("research/results/final.json"))

    def test_untracked_cache_does_not_change_learning_manifest(self) -> None:
        repo = HERE.parents[1]
        before = learning_manifest_tools.build_manifest(repo, None)
        cache_file = repo / "docs" / "advanced-agent-learning" / "__pycache__" / "manifest-probe.pyc"
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            cache_file.write_bytes(b"generated cache probe")
            after = learning_manifest_tools.build_manifest(repo, None)
            self.assertEqual(before, after)
        finally:
            cache_file.unlink(missing_ok=True)
            if not any(cache_file.parent.iterdir()):
                cache_file.parent.rmdir()


if __name__ == "__main__":
    unittest.main()
