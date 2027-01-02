#!/usr/bin/env python3
"""隔离分析 Worker 协议客户端；只调用镜像内受信任的执行器插件。"""
from __future__ import annotations
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

API_BASE = os.environ.get("ANALYSIS_WORKER_API_BASE", "http://api:8000").rstrip("/")
API_TOKEN = os.environ.get("API_AUTH_TOKEN", "")
WORKER_ID = os.environ.get("ANALYSIS_WORKER_ID", "")
KEY_ID = os.environ.get("ANALYSIS_WORKER_KEY_ID", "")
SECRET_B64 = os.environ.get("ANALYSIS_WORKER_HMAC_SECRET_BASE64", "")
EXECUTOR = os.environ.get("ANALYSIS_WORKER_EXECUTOR_MODULE", "")
LEASE_SECONDS = int(os.environ.get("ANALYSIS_WORKER_LEASE_SECONDS", "180"))
POLL_SECONDS = int(os.environ.get("ANALYSIS_WORKER_POLL_SECONDS", "5"))
EXECUTION_TIMEOUT = int(os.environ.get("ANALYSIS_WORKER_EXECUTION_TIMEOUT_SECONDS", "900"))
PROTOCOL = "MDL-MUSCLE-ANALYSIS-WORKER-V1"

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
        "Authorization": "Bearer " + API_TOKEN,
        "Content-Type": "application/json",
        "X-Analysis-Worker-ID": WORKER_ID,
        "X-Analysis-Worker-Key-ID": KEY_ID,
        "X-Analysis-Worker-Timestamp": timestamp,
        "X-Analysis-Worker-Nonce": nonce,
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

def validate_executor_name(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)*", value) or "__" in value:
        raise RuntimeError("执行器模块名称无效；Worker 已停止领取任务")
    return value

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
            outputs_dir.mkdir()
            for item in manifest["files"]:
                file_id = item["file_id"]
                content, headers = request_api(
                    f"/api/v1/muscle-analysis-worker/runs/{run_id}/inputs/{file_id}",
                    {"lease_token": lease_token}, binary=True)
                if len(content) != item["byte_length"] or hashlib.sha256(content).hexdigest() != item["sha256"]:
                    raise RuntimeError("下载输入文件摘要或字节数校验失败")
                if headers.get("X-Input-SHA256") != item["sha256"]:
                    raise RuntimeError("API 输入文件摘要响应头不匹配")
                (inputs_dir / file_id).write_bytes(content)
            for item in inputs_dir.iterdir():
                item.chmod(0o444)
            manifest_path = root / "manifest.json"
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            executor_name = validate_executor_name(EXECUTOR)
            # 执行器在独立子进程运行，不继承 API Bearer 或 HMAC 密钥。
            child_env = {
                "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                "PYTHONPATH": "/opt/worker",
                "LANG": "C.UTF-8",
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            command = [sys.executable, "/opt/worker/executor_runner.py",
                str(manifest_path), str(inputs_dir), str(outputs_dir), executor_name]
            completed = subprocess.run(command, env=child_env, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=EXECUTION_TIMEOUT, check=False)
            if completed.returncode != 0:
                raise RuntimeError("受信任执行器失败：" + completed.stderr[-1200:].decode("utf-8", "replace"))
            artifacts = json.loads((outputs_dir / "artifacts.json").read_text(encoding="utf-8"))
            roles = {item["artifact_role"] for item in artifacts}
            if not {"metrics_json", "validation_report_json"}.issubset(roles):
                raise RuntimeError("执行器未生成必需的 metrics_json 与 validation_report_json")
            for item in artifacts:
                content = (outputs_dir / item["filename"]).read_bytes()
                request_api(f"/api/v1/muscle-analysis-worker/runs/{run_id}/artifacts", {
                    "lease_token": lease_token,
                    "artifact_role": item["artifact_role"],
                    "content_base64": base64.b64encode(content).decode("ascii"),
                    "schema_version": item["schema_version"],
                    "media_type": item.get("media_type"),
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
    validate_executor_name(EXECUTOR)  # 未配置受信任执行器时 fail closed。
    while True:
        try:
            task = request_api("/api/v1/muscle-analysis-worker/tasks/claim",
                {"lease_duration_seconds": LEASE_SECONDS})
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
