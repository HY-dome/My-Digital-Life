"""Unit tests for the MHR runtime asset preflight helper."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "verify_mhr_runtime_assets.py"
SPEC = importlib.util.spec_from_file_location("verify_mhr_runtime_assets", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("Cannot load MHR asset preflight helper")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class MHRAssetPreflightTests(unittest.TestCase):
    def test_sha256_file_returns_stable_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.bin"
            path.write_bytes(b"mhr-preflight")
            self.assertEqual(
                MODULE.sha256_file(path),
                "a1b903b54cd18d35ce5f8c5d37761c3700b5b59333822c3b48edbe1fed3b2ca9",
            )

    def test_rejects_non_positive_vertex_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "positive"):
                MODULE.verify_assets(Path(directory), max_vertex_count=0)

    def test_reports_missing_required_asset_files(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(FileNotFoundError, "rig.npz"):
                MODULE.verify_assets(Path(directory))


if __name__ == "__main__":
    unittest.main()
