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

    def test_reports_all_missing_required_asset_files(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(FileNotFoundError) as raised:
                MODULE.verify_assets(Path(directory))
        message = str(raised.exception)
        self.assertIn("rig.npz", message)
        self.assertIn("lod1.npz", message)
        self.assertIn("LICENSE.txt", message)

    def test_rejects_missing_upstream_license_notice(self):
        with tempfile.TemporaryDirectory() as directory:
            assets = Path(directory)
            (assets / "rig.npz").write_bytes(b"rig fixture")
            (assets / "lod1.npz").write_bytes(b"lod fixture")
            with self.assertRaisesRegex(FileNotFoundError, "LICENSE.txt"):
                MODULE.verify_assets(assets)

    def test_rejects_each_empty_required_asset_before_loading_mhr(self):
        for empty_name in ("rig.npz", "lod1.npz", "LICENSE.txt"):
            with self.subTest(empty_name=empty_name), tempfile.TemporaryDirectory() as directory:
                assets = Path(directory)
                for name in ("rig.npz", "lod1.npz", "LICENSE.txt"):
                    (assets / name).write_bytes(b"" if name == empty_name else b"non-empty fixture")
                with self.assertRaisesRegex(FileNotFoundError, empty_name):
                    MODULE.verify_assets(assets)


if __name__ == "__main__":
    unittest.main()
