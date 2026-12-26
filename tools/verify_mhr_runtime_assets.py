#!/usr/bin/env python3
"""Load pinned MHR assets and run a neutral-pose inference smoke test.

This tool is intentionally opt-in: it never downloads assets, writes them into
the repository, or approves redistribution. Run it after the operator has
downloaded and reviewed the v1.2.2 converted LOD 1 assets.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

EXPECTED_MHR_VERSION = "1.2.2"
UPSTREAM_COMMIT = "137525d1f27011afe65e475b9b3071518d43f954"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_runtime(runtime_dir: Path) -> tuple[Any, Any]:
    if str(runtime_dir) not in sys.path:
        sys.path.insert(0, str(runtime_dir))
    entrypoint = runtime_dir / "app.py"
    spec = importlib.util.spec_from_file_location("mhr_runtime_preflight_app", entrypoint)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load MHR runtime entrypoint: {entrypoint}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    from schemas import DeformRequest

    return module.MHRInference, DeformRequest


def verify_assets(assets_dir: Path, max_vertex_count: int = 1_000_000) -> dict[str, Any]:
    assets_dir = assets_dir.resolve()
    if max_vertex_count < 1:
        raise ValueError("max_vertex_count must be positive")
    # The pinned upstream downloader places this license notice beside the converted NPZ files.
    required = (assets_dir / "rig.npz", assets_dir / "lod1.npz", assets_dir / "LICENSE.txt")
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError("Missing MHR LOD 1 asset files: " + ", ".join(missing))
    empty = [str(path) for path in required if path.stat().st_size == 0]
    if empty:
        raise FileNotFoundError("Empty MHR LOD 1 asset files: " + ", ".join(empty))

    package_version = importlib.metadata.version("mhr")
    if package_version != EXPECTED_MHR_VERSION:
        raise RuntimeError(
            f"Expected mhr=={EXPECTED_MHR_VERSION}, found mhr=={package_version}"
        )

    repository_root = Path(__file__).resolve().parents[1]
    runtime_dir = repository_root / "services" / "mhr-runtime"
    inference_class, request_class = _load_runtime(runtime_dir)
    engine = inference_class.from_assets(assets_dir, max_vertex_count)
    request = request_class(
        identity_coeffs=[0.0] * 45,
        model_parameters=[0.0] * 204,
        face_expr_coeffs=[0.0] * 72,
    )
    result = engine.deform(request)
    skeleton = result.get("skeleton", {})
    if skeleton.get("joint_count") != 127 or len(skeleton.get("joints", [])) != 127:
        raise RuntimeError("Neutral-pose inference did not return the expected 127-joint skeleton")
    if result.get("vertex_count") != engine.vertex_count:
        raise RuntimeError("Neutral-pose inference returned an inconsistent vertex count")

    return {
        "passed": True,
        "mhr_package_version": package_version,
        "upstream_repository": "https://github.com/facebookresearch/MHR",
        "upstream_commit": UPSTREAM_COMMIT,
        "asset_lod": 1,
        "asset_directory": str(assets_dir),
        "asset_license_notice": {
            "file": "LICENSE.txt",
            "sha256": sha256_file(assets_dir / "LICENSE.txt"),
            "note": "Retain and review this upstream notice; its presence and hash do not independently establish redistribution rights.",
        },
        "assets": {
            path.name: {
                "size_bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
            for path in required
        },
        "inference": {
            "status": "passed",
            "pose": "neutral_zero_coefficients",
            "joint_count": skeleton["joint_count"],
            "vertex_count": result["vertex_count"],
            "coordinate_units": result["coordinate_units"],
            "encoding": result["encoding"],
        },
        "redistribution_approved": False,
        "limitations": [
            "A successful neutral-pose inference does not establish visual or anatomical quality.",
            "Asset hashes establish local file identity, not legal redistribution permission.",
            "The upstream LICENSE.txt notice is recorded for review; this preflight does not interpret or approve its terms.",
            "No model weights or generated assets are copied into the repository by this tool.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--assets",
        type=Path,
        default=Path("runtime-assets/mhr/assets"),
        help="Directory containing non-empty rig.npz, lod1.npz, and LICENSE.txt",
    )
    parser.add_argument("--max-vertices", type=int, default=1_000_000)
    parser.add_argument("--json-out", type=Path, help="Optional JSON report output path")
    args = parser.parse_args(argv)
    try:
        report = verify_assets(args.assets, args.max_vertices)
    except (OSError, ValueError, RuntimeError, importlib.metadata.PackageNotFoundError) as exc:
        parser.exit(2, f"MHR asset verification failed: {exc}\n")
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
