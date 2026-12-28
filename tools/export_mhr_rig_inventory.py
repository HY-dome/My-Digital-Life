#!/usr/bin/env python3
"""从真实 MHR Runtime 元数据导出 127 关节结构清单。"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape


class RigInventoryError(RuntimeError):
    """当 MHR Rig 元数据不完整或结构不一致时抛出。"""


def _integer(value: Any, label: str, *, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise RigInventoryError(f"{label} 必须是整数")
    if minimum is not None and value < minimum:
        raise RigInventoryError(f"{label} 不能小于 {minimum}")
    return value


def validate_rig_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    """验证 Runtime 提供的原生 Rig 拓扑；不推断解剖语义或跨骨架映射。"""
    if not isinstance(metadata, dict):
        raise RigInventoryError("Runtime 元数据必须是 JSON 对象")
    if metadata.get("rig_skeleton_available") is not True:
        raise RigInventoryError("MHR Runtime 尚未加载可用的真实 Rig；请先确认 /health 为 ready")
    joint_count = _integer(metadata.get("rig_joint_count"), "rig_joint_count", minimum=1)
    if joint_count != 127:
        raise RigInventoryError(f"预期 MHR 原生 Rig 为 127 个关节，实际为 {joint_count}")
    raw_joints = metadata.get("rig_joints")
    if not isinstance(raw_joints, list) or len(raw_joints) != joint_count:
        raise RigInventoryError("rig_joints 数组长度与 rig_joint_count 不一致")

    names: list[str] = []
    parents: list[int] = []
    for index, joint in enumerate(raw_joints):
        if not isinstance(joint, dict):
            raise RigInventoryError(f"关节 {index} 元数据必须是对象")
        if _integer(joint.get("index"), f"rig_joints[{index}].index", minimum=0) != index:
            raise RigInventoryError(f"关节索引在 {index} 处不连续")
        name = joint.get("name")
        if not isinstance(name, str) or not name.strip():
            raise RigInventoryError(f"关节 {index} 名称为空")
        names.append(name)
        parent = _integer(joint.get("parent_index"), f"{name}.parent_index")
        if parent < -1 or parent >= joint_count or parent == index:
            raise RigInventoryError(f"关节 {name} 的父索引无效")
        parents.append(parent)

    if len(set(names)) != joint_count:
        raise RigInventoryError("MHR Rig 包含重复关节名称")
    roots = [index for index, parent in enumerate(parents) if parent == -1]
    if len(roots) != 1:
        raise RigInventoryError(f"MHR Rig 必须且只能有一个根节点，实际为 {len(roots)} 个")

    children: list[list[int]] = [[] for _ in range(joint_count)]
    for child_index, parent_index in enumerate(parents):
        if parent_index >= 0:
            children[parent_index].append(child_index)

    depths = [-1] * joint_count
    root = roots[0]
    depths[root] = 0
    queue = [root]
    cursor = 0
    while cursor < len(queue):
        parent_index = queue[cursor]
        cursor += 1
        for child_index in children[parent_index]:
            if depths[child_index] != -1:
                raise RigInventoryError("MHR Rig 层级存在重复访问或循环")
            depths[child_index] = depths[parent_index] + 1
            queue.append(child_index)
    if len(queue) != joint_count or any(depth < 0 for depth in depths):
        raise RigInventoryError("MHR Rig 存在无法连接到根节点的关节或循环")

    subtree_counts = [1] * joint_count
    for joint_index in reversed(queue):
        parent_index = parents[joint_index]
        if parent_index >= 0:
            subtree_counts[parent_index] += subtree_counts[joint_index]

    rows: list[dict[str, Any]] = []
    parent_child_rows: list[dict[str, Any]] = []
    for index, joint in enumerate(raw_joints):
        parent_index = parents[index]
        parent_name = names[parent_index] if parent_index >= 0 else None
        reported_parent_name = joint.get("parent_name")
        if reported_parent_name != parent_name:
            raise RigInventoryError(f"关节 {names[index]} 的 parent_name 与 parent_index 不一致")
        reported_children = joint.get("child_indices")
        if not isinstance(reported_children, list):
            raise RigInventoryError(f"关节 {names[index]} 缺少 child_indices 数组")
        normalized_children = [
            _integer(item, f"{names[index]}.child_indices", minimum=0)
            for item in reported_children
        ]
        if normalized_children != children[index]:
            raise RigInventoryError(f"关节 {names[index]} 的 child_indices 与父索引推导结果不一致")
        if _integer(joint.get("child_count"), f"{names[index]}.child_count", minimum=0) != len(children[index]):
            raise RigInventoryError(f"关节 {names[index]} 的 child_count 不一致")
        if joint.get("is_leaf") is not (len(children[index]) == 0):
            raise RigInventoryError(f"关节 {names[index]} 的 is_leaf 标记不一致")
        if _integer(joint.get("depth"), f"{names[index]}.depth", minimum=0) != depths[index]:
            raise RigInventoryError(f"关节 {names[index]} 的 depth 与拓扑推导结果不一致")
        if _integer(joint.get("subtree_joint_count"), f"{names[index]}.subtree_joint_count", minimum=1) != subtree_counts[index]:
            raise RigInventoryError(f"关节 {names[index]} 的 subtree_joint_count 不一致")

        child_names = [names[child] for child in children[index]]
        rows.append({
            "index": index,
            "name": names[index],
            "parent_index": parent_index,
            "parent_name": parent_name,
            "child_indices": children[index],
            "child_names": child_names,
            "child_count": len(children[index]),
            "is_leaf": len(children[index]) == 0,
            "depth": depths[index],
            "subtree_joint_count": subtree_counts[index],
            "mapping_status": "未映射（待人工确认）",
        })
        for child_index in children[index]:
            parent_child_rows.append({
                "parent_index": index,
                "parent_name": names[index],
                "child_index": child_index,
                "child_name": names[child_index],
            })

    model_family = metadata.get("model_family")
    if not isinstance(model_family, str) or not model_family.strip():
        raise RigInventoryError("Runtime 未提供有效的 model_family")
    return {
        "model_family": model_family,
        "joint_count": joint_count,
        "root_index": root,
        "rows": rows,
        "parent_child_rows": parent_child_rows,
    }


def _column_name(number: int) -> str:
    result = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _xlsx_cell(reference: str, value: Any) -> str:
    if value is None:
        return f'<c r="{reference}"/>'
    if isinstance(value, bool):
        return f'<c r="{reference}" t="b"><v>{1 if value else 0}</v></c>'
    if isinstance(value, int):
        return f'<c r="{reference}"><v>{value}</v></c>'
    if isinstance(value, float):
        return f'<c r="{reference}"><v>{value}</v></c>'
    text = escape(str(value))
    return f'<c r="{reference}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'


def _worksheet_xml(rows: list[list[Any]]) -> str:
    xml_rows = []
    for row_index, row in enumerate(rows, start=1):
        cells = "".join(
            _xlsx_cell(f"{_column_name(column_index)}{row_index}", value)
            for column_index, value in enumerate(row, start=1)
        )
        xml_rows.append(f'<row r="{row_index}">{cells}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(xml_rows)}</sheetData></worksheet>'
    )


def write_xlsx(path: Path, sheets: list[tuple[str, list[list[Any]]]]) -> None:
    """使用 Python 标准库生成无外部依赖的最小 XLSX 工作簿。"""
    content_overrides = "".join(
        f'<Override PartName="/xl/worksheets/sheet{index}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for index in range(1, len(sheets) + 1)
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        f'{content_overrides}</Types>'
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    sheet_nodes = "".join(
        f'<sheet name="{escape(name)}" sheetId="{index}" r:id="rId{index}"/>'
        for index, (name, _) in enumerate(sheets, start=1)
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets>{sheet_nodes}</sheets></workbook>'
    )
    sheet_rels = "".join(
        f'<Relationship Id="rId{index}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{index}.xml"/>'
        for index in range(1, len(sheets) + 1)
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'{sheet_rels}</Relationships>'
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        for index, (_, rows) in enumerate(sheets, start=1):
            archive.writestr(f"xl/worksheets/sheet{index}.xml", _worksheet_xml(rows))


def export_inventory(
    metadata: dict[str, Any],
    raw_response: bytes,
    *,
    source_url: str,
    output_dir: Path,
) -> dict[str, Path]:
    inventory = validate_rig_metadata(metadata)
    output_dir.mkdir(parents=True, exist_ok=True)
    retrieved_at = datetime.now(timezone.utc).isoformat()
    raw_sha256 = hashlib.sha256(raw_response).hexdigest()

    columns = [
        ("关节索引", "index"),
        ("MHR 原生关节名", "name"),
        ("父关节索引", "parent_index"),
        ("父关节名", "parent_name"),
        ("子关节索引列表", "child_indices"),
        ("子关节名称列表", "child_names"),
        ("子关节数量", "child_count"),
        ("是否叶节点", "is_leaf"),
        ("层级深度", "depth"),
        ("子树关节总数", "subtree_joint_count"),
        ("解剖映射状态", "mapping_status"),
    ]
    csv_path = output_dir / "127关节映射.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=[label for label, _ in columns])
        writer.writeheader()
        for row in inventory["rows"]:
            writer.writerow({
                label: (
                    "、".join(str(value) for value in row[key])
                    if key in {"child_indices", "child_names"}
                    else row[key]
                )
                for label, key in columns
            })

    parent_child_path = output_dir / "127关节父子关系.csv"
    with parent_child_path.open("w", encoding="utf-8-sig", newline="") as stream:
        headers = ["父关节索引", "父关节名", "子关节索引", "子关节名"]
        writer = csv.DictWriter(stream, fieldnames=headers)
        writer.writeheader()
        for row in inventory["parent_child_rows"]:
            writer.writerow({
                "父关节索引": row["parent_index"],
                "父关节名": row["parent_name"],
                "子关节索引": row["child_index"],
                "子关节名": row["child_name"],
            })

    xlsx_path = output_dir / "127关节映射.xlsx"
    rig_sheet = [[label for label, _ in columns]]
    for row in inventory["rows"]:
        rig_sheet.append([
            "、".join(str(value) for value in row[key])
            if key in {"child_indices", "child_names"} else row[key]
            for _, key in columns
        ])
    relation_sheet = [["父关节索引", "父关节名", "子关节索引", "子关节名"]]
    relation_sheet.extend([
        [row["parent_index"], row["parent_name"], row["child_index"], row["child_name"]]
        for row in inventory["parent_child_rows"]
    ])
    summary_sheet = [
        ["项目", "结果"],
        ["模型族", inventory["model_family"]],
        ["Rig 关节数", inventory["joint_count"]],
        ["根关节索引", inventory["root_index"]],
        ["索引/名称唯一性", "通过"],
        ["父子层级与连通性", "通过"],
        ["子节点/深度/子树计数一致性", "通过"],
        ["解剖学映射", "未验证；本文件仅记录 MHR 原生 Rig 结构"],
        ["映射审核状态", "127 项均待人工确认"],
        ["来源接口", source_url],
        ["获取时间 UTC", retrieved_at],
        ["原始响应 SHA-256", raw_sha256],
    ]
    write_xlsx(xlsx_path, [
        ("127关节清单", rig_sheet),
        ("父子关系", relation_sheet),
        ("核验摘要", summary_sheet),
    ])

    raw_json_path = output_dir / "MHR-127关节原始元数据.json"
    raw_json_path.write_bytes(raw_response)
    report_path = output_dir / "MHR-127关节结构导出报告.md"
    report_path.write_text(
        "\n".join([
            "# MHR 127 关节原生 Rig 结构导出报告",
            "",
            f"- 模型族：{inventory['model_family']}",
            f"- 关节数量：{inventory['joint_count']}",
            f"- 根关节索引：{inventory['root_index']}",
            "- 索引连续性、名称唯一性、单根、父子关系、层级连通性及派生计数：通过",
            "- 解剖学语义和跨骨架映射：未验证",
            "- 127 项映射状态：全部待人工确认",
            f"- 来源接口：{source_url}",
            f"- 获取时间（UTC）：{retrieved_at}",
            f"- 原始响应 SHA-256：{raw_sha256}",
            "",
            "本报告只证明 MHR Runtime 返回的原生 Rig 结构数据通过一致性检查，不证明关节名称对应真实人体解剖结构，也不证明其与其他骨架的映射正确。不得根据索引顺序猜测解剖含义。",
            "",
        ]),
        encoding="utf-8",
    )
    return {
        "csv": csv_path,
        "parent_child_csv": parent_child_path,
        "xlsx": xlsx_path,
        "raw_json": raw_json_path,
        "report": report_path,
    }


def fetch_metadata(base_url: str, timeout: float = 30.0) -> tuple[dict[str, Any], bytes, str]:
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise RigInventoryError("Runtime base URL 必须是绝对 HTTP(S) 地址")
    is_loopback = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme != "https" and not is_loopback:
        raise RigInventoryError("远程 MHR Runtime 必须使用 HTTPS；本机回环地址可使用 HTTP")
    if timeout <= 0 or timeout > 120:
        raise RigInventoryError("timeout 必须在 0 到 120 秒之间")
    url = base_url.rstrip("/") + "/api/v1/metadata"
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                raise RigInventoryError(f"读取 MHR Runtime 元数据失败：HTTP {response.status}")
            raw = response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RigInventoryError(f"读取 MHR Runtime 元数据失败：HTTP {exc.code}: {body[:1000]}") from exc
    except urllib.error.URLError as exc:
        raise RigInventoryError(f"无法连接 MHR Runtime：{exc}") from exc
    try:
        metadata = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RigInventoryError("MHR Runtime 返回的元数据不是有效 UTF-8 JSON") from exc
    if not isinstance(metadata, dict):
        raise RigInventoryError("MHR Runtime 元数据根节点必须是 JSON 对象")
    return metadata, raw, url


def main() -> int:
    parser = argparse.ArgumentParser(
        description="从已加载真实模型的 MHR Runtime 导出 127 关节 CSV/XLSX；不推断解剖映射。"
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8892", help="MHR Runtime 地址")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("..") / "My-Digital-Life-本地全面验收交付",
        help="验收文件输出目录",
    )
    parser.add_argument("--timeout", type=float, default=30.0, help="HTTP 超时秒数")
    args = parser.parse_args()
    try:
        metadata, raw, source_url = fetch_metadata(args.base_url, args.timeout)
        outputs = export_inventory(metadata, raw, source_url=source_url, output_dir=args.output_dir)
    except (RigInventoryError, OSError, zipfile.BadZipFile) as exc:
        print(f"导出失败：{exc}", file=sys.stderr)
        return 2
    print("MHR 127 关节原生 Rig 结构导出成功。解剖映射仍未验证。")
    for path in outputs.values():
        print(path.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
