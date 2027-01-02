"""可复现的实验输入完整性预检；不执行用户代码，也不进行生物力学推断。"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from collections import Counter
from typing import Any

SCHEMA_VERSION = "mdl-evidence-integrity-v1"
MAX_CSV_ROWS = 5_000_000
MAX_CSV_COLUMNS = 4096
MAX_CSV_FIELD_BYTES = 1024 * 1024


class EvidenceIntegrityError(ValueError):
    """输入清单或原始证据无法安全审计。"""


def _audit_csv(text: str) -> dict[str, Any]:
    sample = text[:65536]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","
    csv.field_size_limit(MAX_CSV_FIELD_BYTES)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        header = next(reader)
    except StopIteration:
        return {
            "format": "csv", "delimiter": delimiter, "header_column_count": 0,
            "header_assumption": "empty_file", "data_rows": 0,
            "numeric_column_summaries": [], "issues": ["empty_csv"],
        }
    issues: list[str] = []
    if not header or len(header) > MAX_CSV_COLUMNS:
        raise EvidenceIntegrityError("CSV 列数为空或超过安全上限")
    normalized = [value.strip().casefold() for value in header]
    if any(not value for value in normalized):
        issues.append("blank_header_cells")
    if len(set(normalized)) != len(normalized):
        issues.append("duplicate_header_cells")

    # 每列状态：[有限数值数, 缺失数, 非数值数, 非有限数值数, 最小值, 最大值, 均值, M2]
    states = [[0, 0, 0, 0, None, None, 0.0, 0.0] for _ in header]
    data_rows = 0
    malformed_rows = 0
    try:
        for row in reader:
            if not row or all(not cell.strip() for cell in row):
                continue
            data_rows += 1
            if data_rows > MAX_CSV_ROWS:
                raise EvidenceIntegrityError("CSV 数据行数超过 500 万行安全上限")
            if len(row) != len(header):
                malformed_rows += 1
                continue
            for index, cell in enumerate(row):
                state = states[index]
                token = cell.strip()
                if not token:
                    state[1] += 1
                    continue
                try:
                    value = float(token)
                except ValueError:
                    state[2] += 1
                    continue
                if not math.isfinite(value):
                    state[3] += 1
                    continue
                state[0] += 1
                state[4] = value if state[4] is None else min(state[4], value)
                state[5] = value if state[5] is None else max(state[5], value)
                delta = value - state[6]
                state[6] += delta / state[0]
                state[7] += delta * (value - state[6])
    except csv.Error as exc:
        issues.append("csv_parse_error:" + str(exc)[:160])
    if malformed_rows:
        issues.append("rows_with_inconsistent_column_count")

    summaries = []
    for index, state in enumerate(states):
        finite, missing, nonnumeric, nonfinite, minimum, maximum, mean, m2 = state
        if finite or missing or nonnumeric or nonfinite:
            summaries.append({
                "column_index": index,
                "finite_numeric_cells": finite,
                "missing_cells": missing,
                "non_numeric_cells": nonnumeric,
                "non_finite_cells": nonfinite,
                "minimum": minimum,
                "maximum": maximum,
                "mean": mean if finite else None,
                "population_standard_deviation": math.sqrt(m2 / finite) if finite else None,
                "unit_status": "unknown_not_inferred",
            })
    return {
        "format": "csv",
        "delimiter": delimiter,
        "header_column_count": len(header),
        "header_assumption": "first_row_treated_as_header_unverified",
        "data_rows": data_rows,
        "malformed_rows": malformed_rows,
        "numeric_column_summaries": summaries,
        "issues": issues,
    }


def _audit_content(content: bytes) -> dict[str, Any]:
    try:
        text = content.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError:
        return {"format": "binary_or_non_utf8", "byte_length": len(content), "issues": []}
    stripped = text.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            value = json.loads(text, parse_constant=lambda token: (_ for _ in ()).throw(ValueError(token)))
        except (json.JSONDecodeError, ValueError):
            return {"format": "utf8_text_invalid_json_candidate", "byte_length": len(content), "issues": ["invalid_json_candidate"]}
        return {
            "format": "json",
            "top_level_type": "object" if isinstance(value, dict) else "array" if isinstance(value, list) else type(value).__name__,
            "top_level_items": len(value) if isinstance(value, (dict, list)) else None,
            "issues": [],
        }
    if "\x00" in text:
        return {"format": "utf8_text_with_nul", "byte_length": len(content), "issues": ["nul_character_present"]}
    if not text.strip():
        return {"format": "empty_text", "byte_length": len(content), "issues": ["empty_text"]}
    try:
        return _audit_csv(text)
    except EvidenceIntegrityError as exc:
        return {"format": "csv_or_text_unclassified", "byte_length": len(content), "issues": [str(exc)]}


def execute(manifest: dict[str, Any], inputs: dict[str, bytes]) -> list[dict[str, Any]]:
    if not isinstance(manifest, dict) or manifest.get("schema_version") != "muscle-analysis-input-manifest-v1":
        raise EvidenceIntegrityError("分析输入清单版本无效")
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise EvidenceIntegrityError("分析输入清单没有文件条目")

    seen: set[str] = set()
    audited: list[dict[str, Any]] = []
    format_counts: Counter[str] = Counter()
    total_bytes = 0
    total_csv_rows = 0
    total_csv_malformed_rows = 0
    all_issues: list[dict[str, str]] = []

    for item in entries:
        if not isinstance(item, dict):
            raise EvidenceIntegrityError("文件清单条目必须为对象")
        file_id = item.get("file_id")
        if not isinstance(file_id, str) or not file_id or file_id in seen:
            raise EvidenceIntegrityError("文件清单包含无效或重复 file_id")
        seen.add(file_id)
        content = inputs.get(file_id)
        if not isinstance(content, bytes):
            raise EvidenceIntegrityError("清单引用的输入文件缺失或不是字节内容")
        digest = hashlib.sha256(content).hexdigest()
        if digest != item.get("sha256") or len(content) != item.get("byte_length"):
            raise EvidenceIntegrityError("输入文件摘要或字节长度与清单不一致")
        if item.get("evidence_role") != "raw_input":
            continue

        audit = _audit_content(content)
        fmt = audit["format"]
        format_counts[fmt] += 1
        total_bytes += len(content)
        if fmt == "csv":
            total_csv_rows += int(audit.get("data_rows", 0))
            total_csv_malformed_rows += int(audit.get("malformed_rows", 0))
        for issue in audit.get("issues", []):
            all_issues.append({"file_id": file_id, "issue": str(issue)})
        audited.append({
            "file_id": file_id, "sha256": digest, "byte_length": len(content),
            "file_role": item.get("file_role"), "format_audit": audit,
        })

    if not audited:
        raise EvidenceIntegrityError("清单中没有 raw_input 原始输入文件")

    metrics = {
        "schema_version": SCHEMA_VERSION,
        "analysis_kind": "experimental_input_evidence_integrity",
        "analysis_status": "completed",
        "files_audited": len(audited),
        "total_input_bytes": total_bytes,
        "format_counts": dict(sorted(format_counts.items())),
        "csv_data_rows": total_csv_rows,
        "csv_malformed_rows": total_csv_malformed_rows,
        "integrity_issues": len(all_issues),
        "numeric_summaries_are_descriptive_only": True,
        "units_and_anatomical_meaning": "not_inferred",
    }
    report = {
        "schema_version": SCHEMA_VERSION,
        "validation_status": "evidence_integrity_only",
        "scientific_validation_status": "not_performed",
        "biomechanical_parameter_validation": "not_performed",
        "acceptance_thresholds_evaluated": False,
        "parameter_estimates_produced": False,
        "analysis_code_from_input_manifest_executed": False,
        "files": audited,
        "issues": all_issues,
        "limitations": [
            "本插件只检查原始输入证据的摘要、字节长度、可识别格式及通用 CSV 数值描述统计。",
            "CSV 首行仅按约定暂作表头，未验证其语义；列单位、解剖含义、采样频率和实验条件均未推断。",
            "数值列摘要不是肌肉参数估计，不代表生物力学模型拟合、临床验证或人体群体代表性。",
            "实验验收阈值未执行；必须由后续具备来源、单位、协议与验证依据的专用算法完成。",
        ],
    }
    return [
        {
            "artifact_role": "metrics_json",
            "content": json.dumps(metrics, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8"),
            "schema_version": SCHEMA_VERSION, "media_type": "application/json",
            "metadata": {"analysis_kind": "experimental_input_evidence_integrity"},
        },
        {
            "artifact_role": "validation_report_json",
            "content": json.dumps(report, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8"),
            "schema_version": SCHEMA_VERSION, "media_type": "application/json",
            "metadata": {"validation_status": "evidence_integrity_only", "scientific_validation": False},
        },
    ]
