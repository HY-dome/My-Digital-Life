"""Tests for the lightweight MHR asset admission guard."""
import tempfile
import unittest
from pathlib import Path

from asset_validation import REQUIRED_MHR_ASSETS, require_mhr_runtime_assets


class MHRAssetValidationTests(unittest.TestCase):
    def test_requires_rig_lod_and_upstream_license_file(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            model_dir = Path(temporary_directory)
            (model_dir / "rig.npz").write_bytes(b"rig")
            (model_dir / "lod1.npz").write_bytes(b"lod")
            with self.assertRaisesRegex(FileNotFoundError, "LICENSE.txt"):
                require_mhr_runtime_assets(model_dir)

    def test_rejects_empty_license_file(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            model_dir = Path(temporary_directory)
            (model_dir / "rig.npz").write_bytes(b"rig")
            (model_dir / "lod1.npz").write_bytes(b"lod")
            (model_dir / "LICENSE.txt").write_bytes(b"")
            with self.assertRaisesRegex(FileNotFoundError, "empty|required MHR runtime assets"):
                require_mhr_runtime_assets(model_dir)

    def test_reports_every_missing_required_asset(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            with self.assertRaisesRegex(
                FileNotFoundError, "rig.npz, lod1.npz, LICENSE.txt"
            ):
                require_mhr_runtime_assets(Path(temporary_directory))

    def test_accepts_complete_bundle_and_returns_exact_paths(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            model_dir = Path(temporary_directory)
            for name in REQUIRED_MHR_ASSETS:
                (model_dir / name).write_bytes(b"required asset content")
            self.assertEqual(
                require_mhr_runtime_assets(model_dir),
                tuple(model_dir / name for name in REQUIRED_MHR_ASSETS),
            )


if __name__ == "__main__":
    unittest.main()
