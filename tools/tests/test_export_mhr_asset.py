"""Tests for the reproducible MHR export wrapper."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.export_mhr_asset import run_export, sha256_file


class MhrExportWrapperTests(unittest.TestCase):
    def make_checkout(self, root: Path) -> Path:
        checkout = root / "MHR"
        exporter = checkout / "tools" / "mhr_export" / "export_gltf.py"
        exporter.parent.mkdir(parents=True)
        exporter.write_text("# pinned exporter fixture\n", encoding="utf-8")
        return checkout

    def test_rejects_mismatched_upstream_commit_before_export(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            checkout = self.make_checkout(root)
            with patch("tools.export_mhr_asset.subprocess.run") as run:
                run.side_effect = [
                    subprocess.CompletedProcess([], 0, stdout="https://github.com/facebookresearch/MHR.git", stderr=""),
                    subprocess.CompletedProcess([], 0, stdout="a" * 40, stderr=""),
                ]
                with self.assertRaisesRegex(ValueError, "commit mismatch"):
                    run_export(checkout, "b" * 40, root / "out.glb", "rest")
                self.assertEqual(run.call_count, 2)

    def test_rest_export_uses_pinned_checkout_and_writes_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            checkout = self.make_checkout(root)
            output = root / "artifacts" / "rest.glb"

            def fake_run(command, **kwargs):
                if command[:4] == ["git", "remote", "get-url", "origin"]:
                    return subprocess.CompletedProcess(command, 0, stdout="https://github.com/facebookresearch/MHR.git", stderr="")
                if command[:3] == ["git", "rev-parse", "HEAD"]:
                    return subprocess.CompletedProcess(command, 0, stdout="a" * 40, stderr="")
                Path(command[command.index("--output") + 1]).write_bytes(b"glb-fixture")
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

            with patch("tools.export_mhr_asset.subprocess.run", side_effect=fake_run) as run:
                command = run_export(checkout, "a" * 40, output, "rest")
            self.assertEqual(command[-2:], ["--output", str(output.resolve())])
            self.assertTrue(output.is_file())
            self.assertEqual(run.call_count, 3)

    def test_motion_mode_requires_input(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            checkout = self.make_checkout(root)
            with self.assertRaisesRegex(ValueError, "requires --input"):
                run_export(checkout, "a" * 40, root / "motion.glb", "motion")

    def test_sha256_is_stable_and_content_sensitive(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "asset.glb"
            path.write_bytes(b"first")
            first = sha256_file(path)
            self.assertEqual(first, sha256_file(path))
            path.write_bytes(b"second")
            self.assertNotEqual(first, sha256_file(path))



    def test_motion_export_passes_npz_fps_and_lod(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            checkout = self.make_checkout(root)
            motion_input = root / "motion.npz"
            motion_input.write_bytes(b"npz-fixture")
            output = root / "artifacts" / "motion.glb"

            def fake_run(command, **kwargs):
                if command[:4] == ["git", "remote", "get-url", "origin"]:
                    return subprocess.CompletedProcess(command, 0, stdout="https://github.com/facebookresearch/MHR.git", stderr="")
                if command[:3] == ["git", "rev-parse", "HEAD"]:
                    return subprocess.CompletedProcess(command, 0, stdout="c" * 40, stderr="")
                Path(command[command.index("--output") + 1]).write_bytes(b"glb-fixture")
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

            with patch("tools.export_mhr_asset.subprocess.run", side_effect=fake_run):
                command = run_export(checkout, "c" * 40, output, "motion",
                                     motion_input, fps=24, lod=2)
            self.assertEqual(command[command.index("--input") + 1], str(motion_input.resolve()))
            self.assertEqual(command[command.index("--fps") + 1], "24")
            self.assertEqual(command[command.index("--lod") + 1], "2")
            self.assertTrue(output.is_file())

    def test_motion_export_rejects_missing_npz(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            checkout = self.make_checkout(root)
            with self.assertRaisesRegex(FileNotFoundError, "Motion NPZ input not found"):
                run_export(checkout, "c" * 40, root / "motion.glb", "motion",
                           root / "missing.npz")



    def test_rejects_noncanonical_upstream_remote(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            checkout = self.make_checkout(root)
            with patch("tools.export_mhr_asset.subprocess.run") as run:
                run.return_value = subprocess.CompletedProcess(
                    [], 0, stdout="https://example.com/fork/MHR.git", stderr=""
                )
                with self.assertRaisesRegex(ValueError, "Unexpected MHR origin remote"):
                    run_export(checkout, "a" * 40, root / "out.glb", "rest")
                self.assertEqual(run.call_count, 1)


if __name__ == "__main__":
    unittest.main()
