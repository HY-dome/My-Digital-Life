#!/usr/bin/env python3
"""Inspect a glTF 2.0 binary (GLB) human asset without third-party packages.

This is a structural intake check, not a visual, anatomical, or license approval.
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path
from typing import Any

GLB_MAGIC = b"glTF"
GLB_VERSION = 2
JSON_CHUNK = 0x4E4F534A


class GlbAuditError(ValueError):
    pass


def load_glb(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    if len(data) < 20:
        raise GlbAuditError("File is too small to be a valid GLB 2.0 container.")

    magic, version, declared_length = struct.unpack_from("<4sII", data, 0)
    if magic != GLB_MAGIC:
        raise GlbAuditError("Invalid GLB magic; expected 'glTF'.")
    if version != GLB_VERSION:
        raise GlbAuditError(f"Unsupported GLB version {version}; expected 2.")
    if declared_length != len(data):
        raise GlbAuditError(
            f"Container length mismatch: header={declared_length}, actual={len(data)}."
        )

    offset = 12
    document = None
    while offset < len(data):
        if offset + 8 > len(data):
            raise GlbAuditError("Truncated GLB chunk header.")
        chunk_length, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        end = offset + chunk_length
        if end > len(data):
            raise GlbAuditError("GLB chunk extends beyond the declared container.")
        if chunk_type == JSON_CHUNK:
            if document is not None:
                raise GlbAuditError("Multiple JSON chunks found.")
            try:
                document = json.loads(data[offset:end].decode("utf-8").rstrip(" \t\r\n\0"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise GlbAuditError(f"Invalid glTF JSON chunk: {exc}") from exc
        offset = end

    if not isinstance(document, dict):
        raise GlbAuditError("No valid JSON chunk found.")
    asset = document.get("asset")
    if not isinstance(asset, dict) or asset.get("version") != "2.0":
        raise GlbAuditError("JSON chunk is not a glTF 2.0 asset.")
    return document


def inspect_document(document: dict[str, Any]) -> dict[str, Any]:
    nodes = document.get("nodes") or []
    meshes = document.get("meshes") or []
    skins = document.get("skins") or []
    animations = document.get("animations") or []

    joint_counts = [len(skin.get("joints") or []) for skin in skins]
    morph_count = 0
    morph_names: list[str] = []
    for mesh in meshes:
        names = (mesh.get("extras") or {}).get("targetNames") or []
        if names and not morph_names:
            morph_names = [str(name) for name in names]
        for primitive in mesh.get("primitives") or []:
            morph_count = max(morph_count, len(primitive.get("targets") or []))

    animation_names = [
        str(animation.get("name") or f"animation_{index}")
        for index, animation in enumerate(animations)
    ]
    named_nodes = [str(node.get("name")) for node in nodes if node.get("name")]
    return {
        "asset_version": document["asset"]["version"],
        "generator": document["asset"].get("generator"),
        "node_count": len(nodes),
        "named_node_count": len(named_nodes),
        "skin_count": len(skins),
        "joint_counts": joint_counts,
        "max_joint_count": max(joint_counts, default=0),
        "mesh_count": len(meshes),
        "animation_count": len(animations),
        "animation_names": animation_names,
        "morph_target_count": morph_count,
        "morph_target_names": morph_names,
        "scene_count": len(document.get("scenes") or []),
        "extensions_used": document.get("extensionsUsed") or [],
        "extensions_required": document.get("extensionsRequired") or [],
    }


def audit(path: Path, min_joints: int, require_animation: bool,
          require_morph_targets: bool) -> dict[str, Any]:
    report: dict[str, Any] = {
        "file": path.name,
        "checks": [],
        "limitations": [
            "Structural inspection only; it does not render or visually validate the model.",
            "Joint count does not prove correct anatomy, hierarchy, rest pose, or retargeting.",
            "glTF does not provide a universal proof of physical scale or coordinate intent.",
            "Asset licensing and redistribution rights require a separate human review.",
        ],
    }
    try:
        summary = inspect_document(load_glb(path))
    except (OSError, GlbAuditError) as exc:
        report.update({"valid_glb": False, "error": str(exc), "passed": False})
        return report

    checks = [
        ("valid_glb", True, "Valid GLB 2.0 container and glTF JSON."),
        ("has_skin", summary["skin_count"] > 0, "At least one skinned rig is present."),
        ("minimum_joint_count", summary["max_joint_count"] >= min_joints,
         f"Maximum skin joint count is at least {min_joints}."),
    ]
    if require_animation:
        checks.append(("has_animation", summary["animation_count"] > 0,
                       "At least one animation clip is present."))
    if require_morph_targets:
        checks.append(("has_morph_targets", summary["morph_target_count"] > 0,
                       "At least one morph target is present."))

    report["valid_glb"] = True
    report["summary"] = summary
    report["checks"] = [
        {"name": name, "passed": passed, "description": description}
        for name, passed, description in checks
    ]
    report["passed"] = all(item["passed"] for item in report["checks"])
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("glb", type=Path, help="Path to the candidate .glb file")
    parser.add_argument("--min-joints", type=int, default=1,
                        help="Minimum joints required in the largest skin (default: 1)")
    parser.add_argument("--require-animation", action="store_true")
    parser.add_argument("--require-morph-targets", action="store_true")
    parser.add_argument("--json-out", type=Path, help="Optional path for a JSON report")
    args = parser.parse_args()

    if args.min_joints < 1:
        parser.error("--min-joints must be at least 1")

    report = audit(args.glb, args.min_joints, args.require_animation,
                   args.require_morph_targets)
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    print(rendered)
    if args.json_out:
        args.json_out.write_text(rendered + "\n", encoding="utf-8")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
