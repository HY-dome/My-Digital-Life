"""隔离执行器服务；不连接数据库、不持有 API/Worker 凭据。"""
from __future__ import annotations
import ast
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
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_INPUT_FILE_BYTES = 100 * 1024 * 1024
MAX_INPUT_TOTAL_BYTES = 512 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 4097
MAX_OUTPUT_ARCHIVE = 100 * 1024 * 1024
FILE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")

def _module_valid(module_root: Path = Path("/opt/worker")):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)*", MODULE) or "__" in MODULE:
        return False
    module_path = module_root.joinpath(*MODULE.split("."))
    source_path = module_path.with_suffix(".py") if module_path.with_suffix(".py").is_file() else module_path / "__init__.py"
    if not source_path.is_file():
        return False
    try:
        tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
    except (OSError, UnicodeError, SyntaxError):
        return False
    return any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "execute"
        for node in tree.body
    )

def _reject_duplicate_json_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("manifest contains duplicate JSON keys")
        result[key] = value
    return result


def _parse_manifest(raw: bytes) -> dict:
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_MANIFEST_BYTES:
        raise ValueError("manifest size invalid or exceeds 4 MiB")
    try:
        manifest = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_reject_duplicate_json_keys,
            parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)),
        )
    except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("manifest is not strict UTF-8 JSON") from exc
    if not isinstance(manifest, dict) or manifest.get("schema_version") != "muscle-analysis-input-manifest-v1":
        raise ValueError("manifest schema invalid")
    files = manifest.get("files")
    if not isinstance(files, list) or not files or len(files) > MAX_ARCHIVE_MEMBERS - 1:
        raise ValueError("manifest file list invalid")
    seen, total = set(), 0
    for item in files:
        if not isinstance(item, dict):
            raise ValueError("manifest file entry must be an object")
        file_id, size, digest = item.get("file_id"), item.get("byte_length"), item.get("sha256")
        if (not isinstance(file_id, str) or not FILE_ID.fullmatch(file_id) or file_id in seen
                or isinstance(size, bool) or not isinstance(size, int) or size < 1 or size > MAX_INPUT_FILE_BYTES
                or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ValueError("manifest contains duplicate or invalid file metadata")
        seen.add(file_id)
        total += size
        if total > MAX_INPUT_TOTAL_BYTES:
            raise ValueError("manifest input files exceed 512 MiB")
    return manifest


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while True:
            chunk = source.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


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
                extracted_total = 0
                with tarfile.open(archive_path, "r:") as archive:
                    member_count = 0
                    for member in archive:
                        member_count += 1
                        if member_count > MAX_ARCHIVE_MEMBERS:
                            raise ValueError("archive member count invalid")
                        if not member.isfile() or member.issym() or member.islnk():
                            raise ValueError("archive contains unsupported entry type")
                        if member.name == "manifest.json":
                            if member.size < 1 or member.size > MAX_MANIFEST_BYTES:
                                raise ValueError("manifest archive member size invalid")
                            target = manifest_path
                        elif member.name.startswith("inputs/") and FILE_ID.fullmatch(member.name[7:]):
                            if member.size < 1 or member.size > MAX_INPUT_FILE_BYTES:
                                raise ValueError("input archive member size invalid")
                            extracted_total += member.size
                            if extracted_total > MAX_INPUT_TOTAL_BYTES:
                                raise ValueError("archive input files exceed 512 MiB")
                            target = input_dir / member.name[7:]
                        else:
                            raise ValueError("archive contains an unapproved path")
                        if member.name in seen:
                            raise ValueError("archive contains duplicate paths")
                        seen.add(member.name)
                        source = archive.extractfile(member)
                        if source is None:
                            raise ValueError("archive member cannot be read")
                        with target.open("xb") as output:
                            remaining = member.size
                            while remaining:
                                chunk = source.read(min(1024 * 1024, remaining))
                                if not chunk:
                                    raise ValueError("archive member is truncated")
                                output.write(chunk)
                                remaining -= len(chunk)
                            if source.read(1):
                                raise ValueError("archive member size mismatch")
                if "manifest.json" not in seen:
                    raise ValueError("manifest missing")
                manifest = _parse_manifest(manifest_path.read_bytes())
                expected = {item["file_id"] for item in manifest["files"]}
                if {path.name for path in input_dir.iterdir()} != expected:
                    raise ValueError("archive input files do not match manifest")
                for item in manifest["files"]:
                    file_path = input_dir / item["file_id"]
                    if not file_path.is_file():
                        raise ValueError("manifest input file missing")
                    content_hash = _sha256_file(file_path)
                    if content_hash != item["sha256"] or file_path.stat().st_size != item["byte_length"]:
                        raise ValueError("manifest input file digest mismatch")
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
