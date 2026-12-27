#!/usr/bin/env python3
"""递归审计 MuJoCo MJCF XML include 图并输出结构清单；不执行物理仿真。"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
from typing import Any


class MjcfManifestError(ValueError):
    """MJCF 文件或 include 图不满足安全解析要求。"""


def _resolve_include(root_dir: Path, current_file: Path, include_ref: str) -> Path:
    if not isinstance(include_ref, str) or not include_ref.strip():
        raise MjcfManifestError("MJCF include 路径不能为空")
    reference = Path(include_ref)
    if reference.is_absolute() or ".." in reference.parts:
        raise MjcfManifestError(f"拒绝绝对路径或目录穿越 include：{include_ref}")
    root = root_dir.resolve()
    candidate = (current_file.parent / reference).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise MjcfManifestError(f"include 路径逃逸模型目录：{include_ref}") from exc
    if not candidate.is_file():
        raise MjcfManifestError(f"include 文件不存在：{include_ref}")
    return candidate


def _element_counts(root: ET.Element) -> dict[str, int]:
    elements = list(root.iter())
    count = Counter(element.tag for element in elements)
    muscle_actuators = sum(
        1 for element in elements
        if element.tag == "muscle"
        or (element.tag == "general" and element.attrib.get("class") == "muscle")
    )
    return {
        "bodies": count["body"],
        "joints": count["joint"] + count["freejoint"],
        "hinge_slide_ball_free_joint_tags": count["joint"],
        "freejoint_tags": count["freejoint"],
        "muscle_actuators": muscle_actuators,
        "tendon_elements": count["spatial"] + count["fixed"],
        "geometries": count["geom"],
        "sites": count["site"],
        "meshes": count["mesh"],
        "contact_rules": count["exclude"] + count["pair"],
        "equality_constraints": sum(count[tag] for tag in (
            "weld", "connect", "joint", "tendon", "distance", "flex"
        )),
        "keyframes": count["key"],
        "include_directives": count["include"],
    }


def build_mjcf_manifest(model_path: str | Path) -> dict[str, Any]:
    path = Path(model_path).resolve()
    if not path.is_file():
        raise MjcfManifestError(f"主 MJCF 文件不存在：{path}")
    root_dir = path.parent
    visited: dict[Path, dict[str, Any]] = {}
    active: list[Path] = []

    def visit(current: Path) -> None:
        current = current.resolve()
        if current in active:
            chain = " -> ".join(item.name for item in [*active, current])
            raise MjcfManifestError(f"检测到 MJCF include 循环：{chain}")
        if current in visited:
            return
        active.append(current)
        try:
            try:
                document = ET.parse(current)
            except ET.ParseError as exc:
                raise MjcfManifestError(f"XML 解析失败：{current.name}: {exc}") from exc
            root = document.getroot()
            if root.tag != "mujoco":
                raise MjcfManifestError(f"XML 根元素必须为 mujoco：{current.name}")
            relative = current.relative_to(root_dir)
            visited[current] = {
                "path": relative.as_posix(),
                "counts": _element_counts(root),
                "named_elements": {},
            }
            names: dict[str, list[str]] = defaultdict(list)
            for element in root.iter():
                name = element.attrib.get("name")
                if name:
                    names[element.tag].append(name)
            visited[current]["named_elements"] = {
                tag: {"count": len(values), "duplicates": sorted(
                    name for name, number in Counter(values).items() if number > 1
                )}
                for tag, values in names.items()
                if tag in {"body", "joint", "freejoint", "general", "muscle", "spatial", "mesh"}
            }
            includes = [element.attrib.get("file", "") for element in root.iter("include")]
            for include_ref in includes:
                included = _resolve_include(root_dir, current, include_ref)
                visit(included)
        finally:
            active.pop()

    visit(path)
    totals = Counter()
    for entry in visited.values():
        totals.update(entry["counts"])
    duplicate_definitions: dict[str, list[str]] = defaultdict(list)
    all_names: dict[str, list[str]] = defaultdict(list)
    for entry in visited.values():
        for tag, detail in entry["named_elements"].items():
            all_names[tag].extend(
                # Names are gathered again below from the source file to retain
                # a cross-file duplicate audit without trusting local counters.
                []
            )
        source_file = root_dir / entry["path"]
        parsed = ET.parse(source_file).getroot()
        for element in parsed.iter():
            name = element.attrib.get("name")
            if name and element.tag in {"body", "joint", "freejoint", "general", "muscle", "spatial", "mesh"}:
                all_names[element.tag].append(name)
    for tag, values in all_names.items():
        duplicate_definitions[tag] = sorted(
            name for name, number in Counter(values).items() if number > 1
        )

    main_root = ET.parse(path).getroot()
    return {
        "schema_version": 1,
        "model_name": main_root.attrib.get("model", path.stem),
        "main_file": path.name,
        "root_directory": str(root_dir),
        "include_file_count": len(visited) - 1,
        "files": sorted(visited.values(), key=lambda item: item["path"]),
        "totals": dict(totals),
        "duplicate_named_definitions": {
            tag: names for tag, names in duplicate_definitions.items() if names
        },
        "runtime_validation": "not_executed",
        "execution": "not_executed",
        "notes": [
            "本工具只解析 XML 和 include 依赖，不加载 MuJoCo，不验证模型动力学或数值稳定性。",
            "XML 元素数量不等同于 MuJoCo 编译后的独立自由度；约束、freejoint 和 joint 类型必须由官方运行时进一步核验。",
            "本工具不读取网格文件内容，也不证明几何资产的许可证或来源。"
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="递归审计 MuJoCo MJCF XML include 并输出结构清单")
    parser.add_argument("model", help="MJCF 主 XML 文件路径")
    parser.add_argument("--output", help="可选 JSON 输出文件")
    args = parser.parse_args(argv)
    try:
        manifest = build_mjcf_manifest(args.model)
    except (MjcfManifestError, OSError) as exc:
        print(f"MJCF 审计失败：{exc}", file=sys.stderr)
        return 2
    rendered = json.dumps(manifest, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
