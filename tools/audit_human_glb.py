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
    chunk_index = 0
    bin_chunk_length = None
    while offset < len(data):
        if offset + 8 > len(data):
            raise GlbAuditError("Truncated GLB chunk header.")
        chunk_length, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        if chunk_length % 4:
            raise GlbAuditError("GLB chunk length must be aligned to four bytes.")
        end = offset + chunk_length
        if end > len(data):
            raise GlbAuditError("GLB chunk extends beyond the declared container.")
        if chunk_index == 0 and chunk_type != JSON_CHUNK:
            raise GlbAuditError("The first GLB chunk must be the JSON chunk.")
        if chunk_type == JSON_CHUNK:
            if document is not None:
                raise GlbAuditError("Multiple JSON chunks found.")
            try:
                document = json.loads(data[offset:end].decode("utf-8").rstrip(" \t\r\n\0"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise GlbAuditError(f"Invalid glTF JSON chunk: {exc}") from exc
        elif chunk_type == 0x004E4942:
            if bin_chunk_length is not None:
                raise GlbAuditError("Multiple GLB BIN chunks found.")
            if chunk_index != 1:
                raise GlbAuditError("The GLB BIN chunk, when present, must follow JSON.")
            bin_chunk_length = chunk_length
        offset = end
        chunk_index += 1

    if not isinstance(document, dict):
        raise GlbAuditError("No valid JSON chunk found.")
    asset = document.get("asset")
    if not isinstance(asset, dict) or asset.get("version") != "2.0":
        raise GlbAuditError("JSON chunk is not a glTF 2.0 asset.")
    document["_audit_bin_chunk_length"] = bin_chunk_length
    return document


def _object_array(document: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = document.get(key, [])
    if value is None:
        return []
    if not isinstance(value, list):
        raise GlbAuditError(f"glTF '{key}' must be an array.")
    if any(not isinstance(item, dict) for item in value):
        raise GlbAuditError(f"Every item in glTF '{key}' must be an object.")
    return value


def _list_value(value: Any, label: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise GlbAuditError(f"{label} must be an array.")
    return value


def _index(value: Any, size: int, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value >= size:
        raise GlbAuditError(f"{label} references invalid index {value!r} (array size {size}).")
    return value


def _validate_graph(nodes: list[dict[str, Any]]) -> tuple[list[int | None], list[list[int]]]:
    parents: list[int | None] = [None] * len(nodes)
    children_by_node: list[list[int]] = []
    for parent_index, node in enumerate(nodes):
        children = _list_value(node.get("children"), f"nodes[{parent_index}].children")
        checked: list[int] = []
        if len(set(children)) != len(children):
            raise GlbAuditError(f"nodes[{parent_index}].children contains duplicate indices.")
        for child in children:
            child_index = _index(child, len(nodes), f"nodes[{parent_index}].children")
            if parents[child_index] is not None:
                raise GlbAuditError(
                    f"Node {child_index} has multiple parents ({parents[child_index]} and {parent_index})."
                )
            parents[child_index] = parent_index
            checked.append(child_index)
        children_by_node.append(checked)

    state = [0] * len(nodes)

    def visit(node_index: int) -> None:
        if state[node_index] == 1:
            raise GlbAuditError(f"Node hierarchy contains a cycle at node {node_index}.")
        if state[node_index] == 2:
            return
        state[node_index] = 1
        for child in children_by_node[node_index]:
            visit(child)
        state[node_index] = 2

    for node_index in range(len(nodes)):
        visit(node_index)
    return parents, children_by_node


def _is_ancestor(ancestor: int, node: int, parents: list[int | None]) -> bool:
    current = parents[node]
    while current is not None:
        if current == ancestor:
            return True
        current = parents[current]
    return False


def _validate_references(document: dict[str, Any]) -> dict[str, Any]:
    """Validate glTF cross-references and hierarchy before reporting an asset as valid."""
    nodes = _object_array(document, "nodes")
    meshes = _object_array(document, "meshes")
    skins = _object_array(document, "skins")
    scenes = _object_array(document, "scenes")
    animations = _object_array(document, "animations")
    accessors = _object_array(document, "accessors")
    buffer_views = _object_array(document, "bufferViews")
    buffers = _object_array(document, "buffers")
    parents, _ = _validate_graph(nodes)

    for node_index, node in enumerate(nodes):
        if "mesh" in node:
            _index(node["mesh"], len(meshes), f"nodes[{node_index}].mesh")
        if "skin" in node:
            _index(node["skin"], len(skins), f"nodes[{node_index}].skin")
            if "mesh" not in node:
                raise GlbAuditError(f"nodes[{node_index}] declares a skin but has no mesh.")
        if "skin" in node and "mesh" in node:
            skin = skins[node["skin"]]
            if not skin.get("joints"):
                raise GlbAuditError(f"nodes[{node_index}] references a skin with no joints.")

    for skin_index, skin in enumerate(skins):
        joints = _list_value(skin.get("joints"), f"skins[{skin_index}].joints")
        if not joints:
            raise GlbAuditError(f"skins[{skin_index}].joints must not be empty.")
        checked_joints = [
            _index(joint, len(nodes), f"skins[{skin_index}].joints") for joint in joints
        ]
        if len(set(checked_joints)) != len(checked_joints):
            raise GlbAuditError(f"skins[{skin_index}].joints contains duplicate node indices.")
        if "skeleton" in skin:
            skeleton_root = _index(skin["skeleton"], len(nodes), f"skins[{skin_index}].skeleton")
            for joint in checked_joints:
                if joint != skeleton_root and not _is_ancestor(skeleton_root, joint, parents):
                    raise GlbAuditError(
                        f"skins[{skin_index}].skeleton node {skeleton_root} is not an ancestor of joint {joint}."
                    )
        if "inverseBindMatrices" in skin:
            accessor_index = _index(
                skin["inverseBindMatrices"], len(accessors),
                f"skins[{skin_index}].inverseBindMatrices"
            )
            accessor = accessors[accessor_index]
            if accessor.get("type") != "MAT4":
                raise GlbAuditError(
                    f"skins[{skin_index}].inverseBindMatrices accessor must have type MAT4."
                )
            if accessor.get("count", 0) < len(checked_joints):
                raise GlbAuditError(
                    f"skins[{skin_index}].inverseBindMatrices accessor has fewer matrices than joints."
                )

    for scene_index, scene in enumerate(scenes):
        roots = _list_value(scene.get("nodes"), f"scenes[{scene_index}].nodes")
        if len(set(roots)) != len(roots):
            raise GlbAuditError(f"scenes[{scene_index}].nodes contains duplicate roots.")
        for root in roots:
            root_index = _index(root, len(nodes), f"scenes[{scene_index}].nodes")
            if parents[root_index] is not None:
                raise GlbAuditError(
                    f"scenes[{scene_index}] root node {root_index} already has a parent."
                )
    if "scene" in document:
        _index(document["scene"], len(scenes), "scene")

    for mesh_index, mesh in enumerate(meshes):
        primitives = _object_array(mesh, "primitives")
        if not primitives:
            raise GlbAuditError(f"meshes[{mesh_index}].primitives must not be empty.")
        for primitive_index, primitive in enumerate(primitives):
            attributes = primitive.get("attributes", {})
            if not isinstance(attributes, dict) or not attributes:
                raise GlbAuditError(
                    f"meshes[{mesh_index}].primitives[{primitive_index}].attributes must be a non-empty object."
                )
            for semantic, accessor_ref in attributes.items():
                _index(accessor_ref, len(accessors),
                       f"meshes[{mesh_index}].primitives[{primitive_index}].attributes.{semantic}")
            if "indices" in primitive:
                _index(primitive["indices"], len(accessors),
                       f"meshes[{mesh_index}].primitives[{primitive_index}].indices")
            if "material" in primitive:
                materials = _object_array(document, "materials")
                _index(primitive["material"], len(materials),
                       f"meshes[{mesh_index}].primitives[{primitive_index}].material")
            targets = _list_value(
                primitive.get("targets"),
                f"meshes[{mesh_index}].primitives[{primitive_index}].targets"
            )
            for target_index, target in enumerate(targets):
                if not isinstance(target, dict):
                    raise GlbAuditError(
                        f"meshes[{mesh_index}].primitives[{primitive_index}].targets[{target_index}] must be an object."
                    )
                for semantic, accessor_ref in target.items():
                    _index(accessor_ref, len(accessors),
                           f"meshes[{mesh_index}].primitives[{primitive_index}].targets[{target_index}].{semantic}")

    for buffer_index, buffer in enumerate(buffers):
        byte_length = buffer.get("byteLength")
        if isinstance(byte_length, bool) or not isinstance(byte_length, int) or byte_length < 0:
            raise GlbAuditError(f"buffers[{buffer_index}].byteLength must be a non-negative integer.")
    for view_index, view in enumerate(buffer_views):
        buffer_index = _index(view.get("buffer"), len(buffers), f"bufferViews[{view_index}].buffer")
        byte_offset = view.get("byteOffset", 0)
        byte_length = view.get("byteLength")
        if isinstance(byte_offset, bool) or not isinstance(byte_offset, int) or byte_offset < 0:
            raise GlbAuditError(f"bufferViews[{view_index}].byteOffset must be a non-negative integer.")
        if isinstance(byte_length, bool) or not isinstance(byte_length, int) or byte_length < 1:
            raise GlbAuditError(f"bufferViews[{view_index}].byteLength must be a positive integer.")
        if byte_offset + byte_length > buffers[buffer_index]["byteLength"]:
            raise GlbAuditError(f"bufferViews[{view_index}] extends beyond its buffer byteLength.")
    for accessor_index, accessor in enumerate(accessors):
        if "bufferView" in accessor:
            _index(accessor["bufferView"], len(buffer_views),
                   f"accessors[{accessor_index}].bufferView")
        if "count" in accessor and (
            isinstance(accessor["count"], bool) or not isinstance(accessor["count"], int)
            or accessor["count"] < 1
        ):
            raise GlbAuditError(f"accessors[{accessor_index}].count must be a positive integer.")

    bin_length = document.get("_audit_bin_chunk_length")
    embedded = [buffer for buffer in buffers if "uri" not in buffer]
    if bin_length is not None:
        if not buffers:
            raise GlbAuditError("A GLB BIN chunk exists but the glTF document declares no buffers.")
        if len(embedded) != 1:
            raise GlbAuditError("A GLB BIN chunk must correspond to exactly one buffer without a URI.")
        byte_length = embedded[0].get("byteLength")
        if not isinstance(byte_length, int) or isinstance(byte_length, bool) or byte_length < 0 or byte_length > bin_length:
            raise GlbAuditError("The embedded buffer byteLength exceeds the GLB BIN chunk.")
    elif embedded:
        raise GlbAuditError("A buffer without a URI requires a GLB BIN chunk.")

    for animation_index, animation in enumerate(animations):
        samplers = _object_array(animation, "samplers")
        channels = _object_array(animation, "channels")
        if not samplers or not channels:
            raise GlbAuditError(
                f"animations[{animation_index}] must contain samplers and channels."
            )
        for sampler_index, sampler in enumerate(samplers):
            _index(sampler.get("input"), len(accessors),
                   f"animations[{animation_index}].samplers[{sampler_index}].input")
            _index(sampler.get("output"), len(accessors),
                   f"animations[{animation_index}].samplers[{sampler_index}].output")
            interpolation = sampler.get("interpolation", "LINEAR")
            if interpolation not in {"LINEAR", "STEP", "CUBICSPLINE"}:
                raise GlbAuditError(
                    f"animations[{animation_index}].samplers[{sampler_index}] has invalid interpolation {interpolation!r}."
                )
        for channel_index, channel in enumerate(channels):
            _index(channel.get("sampler"), len(samplers),
                   f"animations[{animation_index}].channels[{channel_index}].sampler")
            target = channel.get("target")
            if not isinstance(target, dict):
                raise GlbAuditError(
                    f"animations[{animation_index}].channels[{channel_index}].target must be an object."
                )
            if "node" in target:
                _index(target["node"], len(nodes),
                       f"animations[{animation_index}].channels[{channel_index}].target.node")
            if target.get("path") not in {"translation", "rotation", "scale", "weights"}:
                raise GlbAuditError(
                    f"animations[{animation_index}].channels[{channel_index}] has an invalid target path."
                )

    return {
        "node_parent_count": sum(parent is not None for parent in parents),
        "validated_skin_count": len(skins),
        "validated_animation_count": len(animations),
        "validated_accessor_count": len(accessors),
    }


def inspect_document(document: dict[str, Any]) -> dict[str, Any]:
    nodes = _object_array(document, "nodes")
    meshes = _object_array(document, "meshes")
    skins = _object_array(document, "skins")
    animations = _object_array(document, "animations")
    scenes = _object_array(document, "scenes")
    validation = _validate_references(document)

    joint_counts = []
    for index, skin in enumerate(skins):
        joints = _list_value(skin.get("joints"), f"skins[{index}].joints")
        joint_counts.append(len(joints))

    morph_count = 0
    morph_names: list[str] = []
    for mesh_index, mesh in enumerate(meshes):
        extras = mesh.get("extras") or {}
        if not isinstance(extras, dict):
            raise GlbAuditError(f"meshes[{mesh_index}].extras must be an object.")
        names = _list_value(extras.get("targetNames"),
                            f"meshes[{mesh_index}].extras.targetNames")
        if names and not morph_names:
            morph_names = [str(name) for name in names]
        primitives = _object_array(mesh, "primitives")
        for primitive_index, primitive in enumerate(primitives):
            targets = _list_value(primitive.get("targets"),
                                  f"meshes[{mesh_index}].primitives[{primitive_index}].targets")
            morph_count = max(morph_count, len(targets))

    animation_names = [
        str(animation.get("name") or f"animation_{index}")
        for index, animation in enumerate(animations)
    ]
    named_nodes = [str(node.get("name")) for node in nodes if node.get("name")]
    extensions_used = _list_value(document.get("extensionsUsed"), "extensionsUsed")
    extensions_required = _list_value(document.get("extensionsRequired"), "extensionsRequired")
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
        "scene_count": len(scenes),
        "extensions_used": extensions_used,
        "extensions_required": extensions_required,
        "reference_validation": validation,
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
        ("valid_glb", True, "Valid GLB 2.0 container, JSON and validated structural references."),
        ("has_skin", summary["skin_count"] > 0, "At least one skinned rig is present."),
        ("minimum_joint_count", summary["max_joint_count"] >= min_joints,
         f"Maximum skin joint count is at least {min_joints}."),
    ]
    if require_animation:
        checks.append(("has_animation", summary["animation_count"] > 0,
                       "At least one structurally valid animation clip is present."))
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
