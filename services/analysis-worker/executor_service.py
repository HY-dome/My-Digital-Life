"""隔离执行器服务；不连接数据库、不持有 API/Worker 凭据。"""
from __future__ import annotations
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOKEN = os.environ.get("ANALYSIS_EXECUTOR_SHARED_TOKEN", "")
MODULE = os.environ.get("ANALYSIS_WORKER_EXECUTOR_MODULE", "")
TIMEOUT = int(os.environ.get("ANALYSIS_WORKER_EXECUTION_TIMEOUT_SECONDS", "900"))
MAX_INPUT_ARCHIVE = 520 * 1024 * 1024
MAX_OUTPUT_ARCHIVE = 100 * 1024 * 1024
FILE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")

def _module_valid():
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)*", MODULE) or "__" in MODULE:
        return False
    module_path = Path("/opt/worker").joinpath(*MODULE.split("."))
    return module_path.with_suffix(".py").is_file() or (module_path / "__init__.py").is_file()

def _json(handler, status, payload):
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(raw)

class Handler(BaseHTTPRequestHandler):
    server_version = "MDL-Analysis-Executor/1"
    def log_message(self, fmt, *args):
        print("executor:", fmt % args, flush=True)
    def do_GET(self):
        if self.path != "/health":
            return _json(self, 404, {"detail": "not found"})
        _json(self, 200, {"status": "ready", "executor_configured": _module_valid()})
    def do_POST(self):
        if self.path != "/execute":
            return _json(self, 404, {"detail": "not found"})
        supplied = self.headers.get("Authorization", "")
        if not TOKEN or not hmac.compare_digest(supplied, "Bearer " + TOKEN):
            return _json(self, 401, {"detail": "executor authorization failed"})
        if not _module_valid():
            return _json(self, 503, {"detail": "trusted executor module is not configured"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length < 1 or length > MAX_INPUT_ARCHIVE:
            return _json(self, 413, {"detail": "input archive size invalid or exceeds 520 MiB"})
        try:
            with tempfile.TemporaryDirectory(prefix="mdl-executor-") as temp:
                root = Path(temp)
                archive_path = root / "input.tar"
                remaining = length
                with archive_path.open("wb") as target:
                    while remaining:
                        chunk = self.rfile.read(min(1024 * 1024, remaining))
                        if not chunk:
                            raise ValueError("truncated request archive")
                        target.write(chunk)
                        remaining -= len(chunk)
                input_dir = root / "inputs"
                input_dir.mkdir()
                manifest_path = root / "manifest.json"
                seen = set()
                with tarfile.open(archive_path, "r:") as archive:
                    for member in archive.getmembers():
                        if not member.isfile() or member.issym() or member.islnk():
                            raise ValueError("archive contains unsupported entry type")
                        if member.name == "manifest.json":
                            target = manifest_path
                        elif member.name.startswith("inputs/") and FILE_ID.fullmatch(member.name[7:]):
                            target = input_dir / member.name[7:]
                        else:
                            raise ValueError("archive contains an unapproved path")
                        if member.name in seen:
                            raise ValueError("archive contains duplicate paths")
                        seen.add(member.name)
                        source = archive.extractfile(member)
                        if source is None:
                            raise ValueError("archive member cannot be read")
                        with target.open("wb") as output:
                            shutil.copyfileobj(source, output, length=1024 * 1024)
                if "manifest.json" not in seen:
                    raise ValueError("manifest missing")
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                if manifest.get("schema_version") != "muscle-analysis-input-manifest-v1" or not isinstance(manifest.get("files"), list):
                    raise ValueError("manifest schema invalid")
                expected = set()
                for item in manifest["files"]:
                    if not isinstance(item, dict):
                        raise ValueError("manifest file entry must be an object")
                    file_id = item.get("file_id")
                    if not isinstance(file_id, str) or not FILE_ID.fullmatch(file_id):
                        raise ValueError("manifest file identifier invalid")
                    if file_id in expected:
                        raise ValueError("manifest contains duplicate file identifiers")
                    expected.add(file_id)
                    file_path = input_dir / file_id
                    if not file_path.is_file():
                        raise ValueError("manifest input file missing")
                    content_hash = hashlib.sha256(file_path.read_bytes()).hexdigest()
                    if content_hash != item.get("sha256") or file_path.stat().st_size != item.get("byte_length"):
                        raise ValueError("manifest input file digest mismatch")
                if {path.name for path in input_dir.iterdir()} != expected:
                    raise ValueError("archive input files do not match manifest")
                output_dir = root / "outputs"
                output_dir.mkdir()
                env = {"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                       "PYTHONPATH": "/opt/worker", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}
                command = [sys.executable, "/opt/worker/executor_runner.py",
                    str(manifest_path), str(input_dir), str(output_dir), MODULE]
                result = subprocess.run(command, env=env, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=TIMEOUT, check=False)
                if result.returncode != 0:
                    raise RuntimeError("trusted executor failed: " + result.stderr[-1200:].decode("utf-8", "replace"))
                output_tar = root / "output.tar"
                with tarfile.open(output_tar, "w") as archive:
                    archive.add(output_dir / "artifacts.json", arcname="artifacts.json", recursive=False)
                    metadata = json.loads((output_dir / "artifacts.json").read_text(encoding="utf-8"))
                    for item in metadata:
                        archive.add(output_dir / item["filename"], arcname=item["filename"], recursive=False)
                output_size = output_tar.stat().st_size
                if output_size > MAX_OUTPUT_ARCHIVE:
                    raise ValueError("output archive exceeds 100 MiB")
                self.send_response(200)
                self.send_header("Content-Type", "application/x-tar")
                self.send_header("Content-Length", str(output_size))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                with output_tar.open("rb") as source:
                    shutil.copyfileobj(source, self.wfile, length=1024 * 1024)
        except subprocess.TimeoutExpired:
            _json(self, 504, {"detail": "trusted executor timed out"})
        except Exception as exc:
            _json(self, 422, {"detail": str(exc)[:1200]})

def main():
    if len(TOKEN) < 32:
        raise SystemExit("executor shared token must contain at least 32 characters")
    server = ThreadingHTTPServer(("0.0.0.0", 8090), Handler)
    server.daemon_threads = True
    server.serve_forever()

if __name__ == "__main__":
    main()
