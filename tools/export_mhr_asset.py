#!/usr/bin/env python3
"""Run a pinned MHR glTF export and produce a hash + structural audit record.

This script never downloads model assets, copies GLBs into the web app, or
changes third-party licensing status. Run it inside a reviewed MHR checkout.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

try:
    from tools.audit_human_glb import audit
except ModuleNotFoundError:  # direct invocation: python tools/export_mhr_asset.py
    from audit_human_glb import audit


def run_export(
    checkout: Path,
    expected_commit: str,
    output: Path,
    mode: str,
    motion_input: Path | None = None,
    fps: int = 30,
    lod: int = 1,
) -> list[str]:
    if len(expected_commit) != 40 or any(c not in "0123456789abcdefABCDEF" for c in expected_commit):
        raise ValueError("--expected-commit must be a full 40-character Git commit SHA")
    if mode not in {"rest", "motion"}:
        raise ValueError("mode must be 'rest' or 'motion'")
    if mode == "motion" and motion_input is None:
        raise ValueError("motion mode requires --input")
    if motion_input is not None and not motion_input.is_file():
        raise FileNotFoundError(f"Motion NPZ input not found: {motion_input}")
    if mode == "rest" and motion_input is not None:
        raise ValueError("--input is only valid in motion mode")
    if fps < 1 or lod < 0:
        raise ValueError("fps must be positive and lod must be non-negative")

    checkout = checkout.resolve()
    exporter = checkout / "tools" / "mhr_export" / "export_gltf.py"
    if not exporter.is_file():
        raise FileNotFoundError(f"MHR exporter not found: {exporter}")

    remote_url = subprocess.run(
        ["git", "remote", "get-url", "origin"], cwd=checkout, check=True,
        capture_output=True, text=True
    ).stdout.strip()
    accepted_remotes = {
        "https://github.com/facebookresearch/MHR",
        "https://github.com/facebookresearch/MHR.git",
        "git@github.com:facebookresearch/MHR.git",
        "ssh://git@github.com/facebookresearch/MHR.git",
    }
    if remote_url not in accepted_remotes:
        raise ValueError(f"Unexpected MHR origin remote: {remote_url}")

    actual_commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=checkout, check=True,
        capture_output=True, text=True
    ).stdout.strip()
    if actual_commit.lower() != expected_commit.lower():
        raise ValueError(
            f"MHR checkout commit mismatch: expected {expected_commit}, got {actual_commit}"
        )

    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, str(exporter), "--output", str(output)]
    if mode == "motion":
        assert motion_input is not None
        command.extend(["--input", str(motion_input.resolve()), "--fps", str(fps), "--lod", str(lod)])
    subprocess.run(command, cwd=checkout, check=True)
    if not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError("MHR exporter completed without producing a non-empty GLB")
    return command


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True, help="Local pinned MHR source checkout")
    parser.add_argument("--expected-commit", required=True, help="Full immutable 40-character MHR commit SHA")
    parser.add_argument("--mode", choices=("rest", "motion"), default="rest")
    parser.add_argument("--input", type=Path, help="Reviewed motion NPZ; required in motion mode")
    parser.add_argument("--output", type=Path, required=True, help="Local output GLB path")
    parser.add_argument("--metadata-out", type=Path, help="JSON provenance report (default: OUTPUT.provenance.json)")
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--lod", type=int, default=1)
    parser.add_argument("--asset-terms-reviewed", action="store_true",
                        help="Record that asset-level terms were separately reviewed; this flag is an attestation by the operator")
    args = parser.parse_args(argv)

    try:
        command = run_export(args.checkout, args.expected_commit, args.output,
                             args.mode, args.input, args.fps, args.lod)
    except (OSError, ValueError, subprocess.CalledProcessError, RuntimeError) as exc:
        parser.exit(2, f"Export failed: {exc}\n")

    glb = args.output.resolve()
    report = audit(
        glb,
        min_joints=127,
        require_animation=args.mode == "motion",
        require_morph_targets=True,
    )
    metadata_path = args.metadata_out or Path(str(args.output) + ".provenance.json")
    metadata = {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "upstream": {
            "repository": "https://github.com/facebookresearch/MHR",
            "version": "1.2.2",
            "commit": args.expected_commit.lower(),
        },
        "export": {
            "mode": args.mode,
            "command": command,
            "input_npz": str(args.input.resolve()) if args.input else None,
            "fps": args.fps if args.mode == "motion" else None,
            "lod": args.lod,
        },
        "artifact": {
            "path": str(glb),
            "size_bytes": glb.stat().st_size,
            "sha256": sha256_file(glb),
        },
        "asset_terms_reviewed_by_operator": bool(args.asset_terms_reviewed),
        "redistribution_approved": False,
        "structural_audit": report,
        "limitations": [
            "The operator review flag is an attestation, not an independent legal verification.",
            "A passing structural audit does not establish anatomy, visual quality, motion quality, or license permission.",
            "Do not copy or redistribute this artifact until asset-level rights and notices are separately approved.",
        ],
    }
    metadata_path = metadata_path.resolve()
    metadata_path.parent.mkdir(parents=True, exist_ok=True)
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"passed": report["passed"], "glb": str(glb),
                      "sha256": metadata["artifact"]["sha256"],
                      "metadata": str(metadata_path)}, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
