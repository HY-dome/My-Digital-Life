"""只运行镜像内受信任的分析插件；不执行输入清单中的 analysis_code 文件。"""
from __future__ import annotations
import importlib
import json
import re
import sys
from pathlib import Path

ALLOWED_ROLES = {"metrics_json", "validation_report_json", "predictions_csv", "trajectory_npz", "stdout_log", "stderr_log"}

def main():
    manifest_path, input_dir, output_dir, module_name = sys.argv[1:5]
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)*", module_name) or "__" in module_name:
        raise SystemExit("执行器模块名称无效")
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    inputs = {path.name: path.read_bytes() for path in Path(input_dir).iterdir() if path.is_file()}
    module = importlib.import_module(module_name)
    execute = getattr(module, "execute", None)
    if not callable(execute):
        raise SystemExit("受信任执行器必须导出 execute(manifest, inputs)")
    artifacts = execute(manifest, inputs)
    if not isinstance(artifacts, list) or not artifacts:
        raise SystemExit("执行器必须返回非空产物列表")
    output = Path(output_dir)
    metadata, seen = [], set()
    for index, item in enumerate(artifacts):
        if not isinstance(item, dict) or set(item) - {"artifact_role", "content", "schema_version", "media_type", "metadata"}:
            raise SystemExit("执行器产物结构无效")
        role, content = item.get("artifact_role"), item.get("content")
        if role not in ALLOWED_ROLES or role in seen or not isinstance(content, bytes) or not content or len(content) > 12 * 1024 * 1024:
            raise SystemExit("执行器产物角色重复、内容无效或超过 12 MiB")
        schema = item.get("schema_version")
        if not isinstance(schema, str) or not schema.strip():
            raise SystemExit("执行器产物 schema_version 无效")
        if role in {"metrics_json", "validation_report_json"}:
            decoded = json.loads(content.decode("utf-8"), parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
            if not isinstance(decoded, dict):
                raise SystemExit("必需 JSON 产物顶层必须为对象")
        metadata_value = item.get("metadata", {})
        if not isinstance(metadata_value, dict):
            raise SystemExit("执行器产物 metadata 必须是对象")
        filename = f"artifact-{index}.bin"
        (output / filename).write_bytes(content)
        metadata.append({"artifact_role": role, "filename": filename, "schema_version": schema,
            "media_type": item.get("media_type"), "metadata": metadata_value})
        seen.add(role)
    (output / "artifacts.json").write_text(json.dumps(metadata, ensure_ascii=False, allow_nan=False), encoding="utf-8")

if __name__ == "__main__":
    main()
