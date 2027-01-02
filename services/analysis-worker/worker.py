#!/usr/bin/env python3
"""Worker API 客户端；分析插件运行在无 API 凭据的独立容器。"""
from __future__ import annotations
import base64
import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

API_BASE = os.environ.get("ANALYSIS_WORKER_API_BASE", "http://api:8000").rstrip("/")
EXECUTOR_HOST = os.environ.get("ANALYSIS_EXECUTOR_HOST", "analysis-executor")
EXECUTOR_PORT = int(os.environ.get("ANALYSIS_EXECUTOR_PORT", "8090"))
API_TOKEN = os.environ.get("API_AUTH_TOKEN", "")
WORKER_ID = os.environ.get("ANALYSIS_WORKER_ID", "")
KEY_ID = os.environ.get("ANALYSIS_WORKER_KEY_ID", "")
SECRET_B64 = os.environ.get("ANALYSIS_WORKER_HMAC_SECRET_BASE64", "")
EXECUTOR_SHARED_TOKEN = os.environ.get("ANALYSIS_EXECUTOR_SHARED_TOKEN", "")
LEASE_SECONDS = int(os.environ.get("ANALYSIS_WORKER_LEASE_SECONDS", "180"))
POLL_SECONDS = int(os.environ.get("ANALYSIS_WORKER_POLL_SECONDS", "5"))
PROTOCOL = "MDL-MUSCLE-ANALYSIS-WORKER-V1"
_FILE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def _safe_file_id(value: str) -> str:
    if not isinstance(value, str) or not _FILE_ID_PATTERN.fullmatch(value):
        raise RuntimeError("输入清单包含不安全的 file_id")
    return value

def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

def request_api(path: str, payload: dict, binary: bool = False):
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    timestamp = str(int(time.time()))
    nonce = b64url(secrets.token_bytes(24))
    digest = hashlib.sha256(body).hexdigest()
    canonical = "\n".join((PROTOCOL, "POST", path, digest, timestamp, nonce, WORKER_ID, KEY_ID)).encode("utf-8")
    secret = base64.b64decode(SECRET_B64, validate=True)
    signature = b64url(hmac.new(secret, canonical, hashlib.sha256).digest())
    headers = {
        "Authorization": "Bearer " + API_TOKEN, "Content-Type": "application/json",
        "X-Analysis-Worker-ID": WORKER_ID, "X-Analysis-Worker-Key-ID": KEY_ID,
        "X-Analysis-Worker-Timestamp": timestamp, "X-Analysis-Worker-Nonce": nonce,
        "X-Analysis-Worker-Signature": signature,
    }
    req = urllib.request.Request(API_BASE + path, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            raw = response.read()
            return (raw, response.headers) if binary else json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read(4096).decode("utf-8", "replace")
        raise RuntimeError(f"API {exc.code}: {detail}") from exc


def extract_executor_output_archive(output_tar: Path, outputs_dir: Path) -> list[dict]:
    """严格校验隔离执行器返回的 tar；拒绝重复项、未声明文件和元数据错配。"""
    allowed_roles = {
        "metrics_json", "validation_report_json", "predictions_csv",
        "trajectory_npz", "stdout_log", "stderr_log",
    }
    seen_members: set[str] = set()
    outputs_dir.mkdir(exist_ok=True)
    with tarfile.open(output_tar, "r:") as archive:
        members = archive.getmembers()
        if not members or len(members) > 65:
            raise RuntimeError("执行器结果归档文件数量无效")
        for member in members:
            if not member.isfile() or member.name in seen_members:
                raise RuntimeError("执行器结果归档包含非普通文件或重复路径")
            if member.name == "artifacts.json":
                if member.size < 1 or member.size > 1024 * 1024:
                    raise RuntimeError("执行器产物清单大小无效")
            elif re.fullmatch(r"artifact-[0-9]{1,3}\.bin", member.name):
                if member.size < 1 or member.size > 12 * 1024 * 1024:
                    raise RuntimeError("执行器产物文件大小无效")
            else:
                raise RuntimeError("执行器结果归档包含不允许的文件路径或类型")
            seen_members.add(member.name)
            source = archive.extractfile(member)
            if source is None:
                raise RuntimeError("执行器结果归档文件不可读取")
            target = outputs_dir / member.name
            with target.open("xb") as output:
                remaining = member.size
                while remaining:
                    chunk = source.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise RuntimeError("执行器结果归档文件被截断")
                    output.write(chunk)
                    remaining -= len(chunk)
                if source.read(1):
                    raise RuntimeError("执行器结果归档文件长度与 tar 头不一致")

    if "artifacts.json" not in seen_members:
        raise RuntimeError("执行器结果归档缺少 artifacts.json")
    try:
        metadata = json.loads(
            (outputs_dir / "artifacts.json").read_text(encoding="utf-8"),
            parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)),
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError("执行器产物清单不是有效的有限 JSON") from exc
    if not isinstance(metadata, list) or not metadata or len(metadata) > 64:
        raise RuntimeError("执行器产物清单必须包含 1–64 项")
    roles: set[str] = set()
    expected_members = {"artifacts.json"}
    for index, item in enumerate(metadata):
        if not isinstance(item, dict) or set(item) - {
            "artifact_role", "filename", "schema_version", "media_type", "metadata"
        }:
            raise RuntimeError("执行器产物清单条目结构无效")
        role = item.get("artifact_role")
        filename = item.get("filename")
        schema = item.get("schema_version")
        if role not in allowed_roles or role in roles:
            raise RuntimeError("执行器产物角色无效或重复")
        if filename != f"artifact-{index}.bin" or filename not in seen_members:
            raise RuntimeError("执行器产物清单与归档文件不匹配")
        if not isinstance(schema, str) or not schema.strip():
            raise RuntimeError("执行器产物 schema_version 无效")
        if item.get("media_type") is not None and not isinstance(item.get("media_type"), str):
            raise RuntimeError("执行器产物 media_type 无效")
        if not isinstance(item.get("metadata", {}), dict):
            raise RuntimeError("执行器产物 metadata 必须是对象")
        expected_members.add(filename)
        roles.add(role)
        if role in {"metrics_json", "validation_report_json"}:
            try:
                payload = json.loads(
                    (outputs_dir / filename).read_text(encoding="utf-8"),
                    parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)),
                )
            except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
                raise RuntimeError("执行器必需 JSON 产物无效") from exc
            if not isinstance(payload, dict):
                raise RuntimeError("执行器必需 JSON 产物顶层必须为对象")
    if expected_members != seen_members:
        raise RuntimeError("执行器归档包含未在产物清单中声明的文件")
    return metadata

def call_executor(root: Path, manifest: dict, inputs_dir: Path, outputs_dir: Path):
    archive_path = root / "worker-input.tar"
    with tarfile.open(archive_path, "w") as archive:
        manifest_path = root / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        archive.add(manifest_path, arcname="manifest.json", recursive=False)
        for item in manifest["files"]:
            file_id = _safe_file_id(item["file_id"])
            archive.add(inputs_dir / file_id, arcname="inputs/" + file_id, recursive=False)
    size = archive_path.stat().st_size
    if size > 520 * 1024 * 1024:
        raise RuntimeError("Worker 输入归档超过 520 MiB 限制")
    connection = http.client.HTTPConnection(EXECUTOR_HOST, EXECUTOR_PORT, timeout=120)
    try:
        connection.putrequest("POST", "/execute")
        connection.putheader("Authorization", "Bearer " + EXECUTOR_SHARED_TOKEN)
        connection.putheader("Content-Type", "application/x-tar")
        connection.putheader("Content-Length", str(size))
        connection.endheaders()
        with archive_path.open("rb") as source:
            while True:
                chunk = source.read(1024 * 1024)
                if not chunk:
                    break
                connection.send(chunk)
        response = connection.getresponse()
        if response.status != 200:
            detail = response.read(4096).decode("utf-8", "replace")
            raise RuntimeError(f"独立执行器返回 {response.status}: {detail}")
        output_tar = root / "worker-output.tar"
        received = 0
        with output_tar.open("wb") as target:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                received += len(chunk)
                if received > 100 * 1024 * 1024:
                    raise RuntimeError("执行器结果归档超过 100 MiB 限制")
                target.write(chunk)
        extract_executor_output_archive(output_tar, outputs_dir)
    finally:
        connection.close()

def heartbeat_loop(run_id: str, lease_token: str, stop: threading.Event, errors: list[str]):
    while not stop.wait(max(10, LEASE_SECONDS // 3)):
        try:
            request_api(f"/api/v1/muscle-analysis-worker/runs/{run_id}/heartbeat",
                {"lease_token": lease_token, "lease_duration_seconds": LEASE_SECONDS})
        except Exception as exc:
            errors.append(str(exc))
            stop.set()

def process_task(task: dict):
    run_id, lease_token = task["run_id"], task["lease_token"]
    stop, heartbeat_errors = threading.Event(), []
    heartbeat = threading.Thread(target=heartbeat_loop, args=(run_id, lease_token, stop, heartbeat_errors), daemon=True)
    heartbeat.start()
    try:
        result = request_api(f"/api/v1/muscle-analysis-worker/runs/{run_id}/manifest", {"lease_token": lease_token})
        manifest = result["manifest"]
        with tempfile.TemporaryDirectory(prefix="mdl-analysis-worker-") as temp:
            root = Path(temp)
            inputs_dir, outputs_dir = root / "inputs", root / "outputs"
            inputs_dir.mkdir()
            for item in manifest["files"]:
                file_id = _safe_file_id(item["file_id"])
                content, headers = request_api(
                    f"/api/v1/muscle-analysis-worker/runs/{run_id}/inputs/{file_id}",
                    {"lease_token": lease_token}, binary=True)
                if len(content) != item["byte_length"] or hashlib.sha256(content).hexdigest() != item["sha256"]:
                    raise RuntimeError("下载输入文件摘要或字节数校验失败")
                if headers.get("X-Input-SHA256") != item["sha256"]:
                    raise RuntimeError("API 输入文件摘要响应头不匹配")
                (inputs_dir / file_id).write_bytes(content)
            call_executor(root, manifest, inputs_dir, outputs_dir)
            if heartbeat_errors:
                raise RuntimeError("Worker 心跳失效：" + heartbeat_errors[-1])
            artifacts = json.loads((outputs_dir / "artifacts.json").read_text(encoding="utf-8"))
            roles = {item["artifact_role"] for item in artifacts}
            if not {"metrics_json", "validation_report_json"}.issubset(roles):
                raise RuntimeError("执行器未生成必需的 metrics_json 与 validation_report_json")
            for item in artifacts:
                content = (outputs_dir / item["filename"]).read_bytes()
                request_api(f"/api/v1/muscle-analysis-worker/runs/{run_id}/artifacts", {
                    "lease_token": lease_token, "artifact_role": item["artifact_role"],
                    "content_base64": base64.b64encode(content).decode("ascii"),
                    "schema_version": item["schema_version"], "media_type": item.get("media_type"),
                    "metadata": item.get("metadata", {}),
                })
        if heartbeat_errors:
            raise RuntimeError("Worker 心跳失效：" + heartbeat_errors[-1])
        request_api(f"/api/v1/muscle-analysis-worker/runs/{run_id}/complete", {"lease_token": lease_token})
    except Exception as exc:
        try:
            request_api(f"/api/v1/muscle-analysis-worker/runs/{run_id}/fail",
                {"lease_token": lease_token, "reason": ("worker_execution_error: " + str(exc))[:500]})
        except Exception:
            pass
        raise
    finally:
        stop.set()
        heartbeat.join(timeout=5)

def main():
    secret = base64.b64decode(SECRET_B64, validate=True)
    if len(secret) < 32 or len(API_TOKEN) < 32:
        raise SystemExit("Worker 必须配置 API_AUTH_TOKEN 与至少 32 字节 HMAC 密钥")
    if not WORKER_ID or not KEY_ID:
        raise SystemExit("Worker 身份与 key_id 未配置")
    if len(EXECUTOR_SHARED_TOKEN) < 32:
        raise SystemExit("必须配置独立执行器共享认证令牌")
    while True:
        try:
            task = request_api("/api/v1/muscle-analysis-worker/tasks/claim", {"lease_duration_seconds": LEASE_SECONDS})
            process_task(task)
        except RuntimeError as exc:
            if "当前没有可领取的 queued 分析任务" not in str(exc):
                print(str(exc), file=sys.stderr, flush=True)
            time.sleep(POLL_SECONDS)
        except Exception as exc:
            print("Worker 轮询异常：" + str(exc), file=sys.stderr, flush=True)
            time.sleep(POLL_SECONDS)

if __name__ == "__main__":
    main()
