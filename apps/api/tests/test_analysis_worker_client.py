from __future__ import annotations

import base64
import hashlib
import hmac
import importlib.util
import io
import json
import os
import subprocess
import tarfile
import sys
from pathlib import Path
from urllib.error import HTTPError

import pytest


_WORKER_PATH = Path(__file__).resolve().parents[3] / "services" / "analysis-worker" / "worker.py"
_SPEC = importlib.util.spec_from_file_location("mdl_analysis_worker_client", _WORKER_PATH)
assert _SPEC is not None and _SPEC.loader is not None
worker = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(worker)

_EXECUTOR_SERVICE_PATH = Path(__file__).resolve().parents[3] / "services" / "analysis-worker" / "executor_service.py"
_EXECUTOR_SPEC = importlib.util.spec_from_file_location("mdl_analysis_executor_service", _EXECUTOR_SERVICE_PATH)
assert _EXECUTOR_SPEC is not None and _EXECUTOR_SPEC.loader is not None
executor_service = importlib.util.module_from_spec(_EXECUTOR_SPEC)
_EXECUTOR_SPEC.loader.exec_module(executor_service)


class _FakeResponse:
    def __init__(self, body: bytes, headers=None):
        self._body = body
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self._body


def _configure(monkeypatch):
    secret = bytes(range(32))
    monkeypatch.setattr(worker, "API_BASE", "http://api:8000")
    monkeypatch.setattr(worker, "API_TOKEN", "api-token-" + "x" * 40)
    monkeypatch.setattr(worker, "WORKER_ID", "worker-test")
    monkeypatch.setattr(worker, "KEY_ID", "key-v1")
    monkeypatch.setattr(worker, "SECRET_B64", base64.b64encode(secret).decode("ascii"))
    return secret


def test_worker_api_request_signs_exact_post_path_and_body(monkeypatch):
    secret = _configure(monkeypatch)
    captured = {}

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return _FakeResponse(b'{"accepted":true}')

    monkeypatch.setattr(worker.urllib.request, "urlopen", fake_urlopen)
    payload = {"lease_token": "lease-token-value"}
    result = worker.request_api("/api/v1/muscle-analysis-worker/runs/run-1/manifest", payload)

    request = captured["request"]
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    timestamp = request.get_header("X-analysis-worker-timestamp")
    nonce = request.get_header("X-analysis-worker-nonce")
    signature = request.get_header("X-analysis-worker-signature")
    canonical = "\n".join((
        "MDL-MUSCLE-ANALYSIS-WORKER-V1", "POST",
        "/api/v1/muscle-analysis-worker/runs/run-1/manifest",
        hashlib.sha256(body).hexdigest(), timestamp, nonce, "worker-test", "key-v1",
    )).encode("utf-8")
    expected = base64.urlsafe_b64encode(hmac.new(secret, canonical, hashlib.sha256).digest()).decode("ascii").rstrip("=")

    assert result == {"accepted": True}
    assert request.get_method() == "POST"
    assert request.data == body
    assert signature == expected
    assert captured["timeout"] == 60
    assert request.get_header("Authorization") == "Bearer " + worker.API_TOKEN


def test_worker_api_binary_response_preserves_integrity_headers(monkeypatch):
    _configure(monkeypatch)
    expected_headers = {"X-Input-SHA256": "a" * 64, "Content-Type": "application/octet-stream"}
    monkeypatch.setattr(worker.urllib.request, "urlopen",
        lambda _request, timeout: _FakeResponse(b"\x00input-data", expected_headers))

    body, headers = worker.request_api(
        "/api/v1/muscle-analysis-worker/runs/run-1/inputs/file-1",
        {"lease_token": "lease-token-value"}, binary=True,
    )

    assert body == b"\x00input-data"
    assert headers["X-Input-SHA256"] == "a" * 64


def test_worker_api_error_preserves_server_detail(monkeypatch):
    _configure(monkeypatch)

    def fail(_request, timeout):
        raise HTTPError("http://api:8000/claim", 409, "Conflict", {}, io.BytesIO(
            '{"detail":"当前没有可领取的 queued 分析任务"}'.encode("utf-8")
        ))

    monkeypatch.setattr(worker.urllib.request, "urlopen", fail)
    with pytest.raises(RuntimeError, match="当前没有可领取的 queued 分析任务"):
        worker.request_api("/api/v1/muscle-analysis-worker/tasks/claim", {"lease_duration_seconds": 180})


def test_worker_module_has_stderr_for_polling_errors():
    assert worker.sys.stderr is not None


def test_worker_rejects_path_traversal_file_identifier():
    with pytest.raises(RuntimeError, match="不安全的 file_id"):
        worker._safe_file_id("../outside")
    with pytest.raises(RuntimeError, match="不安全的 file_id"):
        worker._safe_file_id("folder/file")
    assert worker._safe_file_id("file-01_ab.cd") == "file-01_ab.cd"


_RUNNER_PATH = Path(__file__).resolve().parents[3] / "services" / "analysis-worker" / "executor_runner.py"


def test_executor_runner_executes_only_configured_trusted_module(tmp_path):
    plugin_root = tmp_path / "plugins"
    plugin_root.mkdir()
    (plugin_root / "fixture_engine.py").write_text(
        "import json\n"
        "def execute(manifest, inputs):\n"
        "    assert manifest['schema_version'] == 'muscle-analysis-input-manifest-v1'\n"
        "    assert inputs['input-1'] == b'fixture-input'\n"
        "    return [\n"
        "        {'artifact_role': 'metrics_json', 'content': json.dumps({'result': 'fixture-only'}).encode(), 'schema_version': '1'},\n"
        "        {'artifact_role': 'validation_report_json', 'content': json.dumps({'validation_status': 'not_validated'}).encode(), 'schema_version': '1'},\n"
        "    ]\n",
        encoding="utf-8",
    )
    manifest = {
        "schema_version": "muscle-analysis-input-manifest-v1",
        "files": [{"file_id": "input-1", "byte_length": 13, "sha256": hashlib.sha256(b"fixture-input").hexdigest()}],
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    input_dir = tmp_path / "inputs"
    input_dir.mkdir()
    (input_dir / "input-1").write_bytes(b"fixture-input")
    output_dir = tmp_path / "outputs"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(plugin_root)
    result = subprocess.run(
        [sys.executable, str(_RUNNER_PATH), str(manifest_path), str(input_dir), str(output_dir), "fixture_engine"],
        env=env, capture_output=True, text=True, timeout=15,
    )

    assert result.returncode == 0, result.stderr
    artifacts = json.loads((output_dir / "artifacts.json").read_text(encoding="utf-8"))
    assert {item["artifact_role"] for item in artifacts} == {"metrics_json", "validation_report_json"}
    assert (output_dir / artifacts[0]["filename"]).is_file()


def test_executor_runner_rejects_nonfinite_artifact_metadata(tmp_path):
    plugin_root = tmp_path / "plugins"
    plugin_root.mkdir()
    (plugin_root / "bad_engine.py").write_text(
        "def execute(manifest, inputs):\n"
        "    return [{'artifact_role': 'metrics_json', 'content': b'{}', 'schema_version': '1', 'metadata': {'value': float('nan')}}]\n",
        encoding="utf-8",
    )
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"schema_version": "muscle-analysis-input-manifest-v1", "files": []}), encoding="utf-8")
    input_dir = tmp_path / "inputs"
    input_dir.mkdir()
    output_dir = tmp_path / "outputs"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(plugin_root)
    result = subprocess.run(
        [sys.executable, str(_RUNNER_PATH), str(manifest_path), str(input_dir), str(output_dir), "bad_engine"],
        env=env, capture_output=True, text=True, timeout=15,
    )
    assert result.returncode != 0


def test_real_evidence_integrity_plugin_audits_csv_without_claiming_scientific_validation(tmp_path):
    plugin_root = Path(__file__).resolve().parents[3] / "services" / "analysis-worker"
    raw = b"time_s,force_N,comment\n0.0,10.0,baseline\n0.1,12.0,loaded\n0.2,,missing\n"
    file_id = "raw-measurement-01"
    manifest = {
        "schema_version": "muscle-analysis-input-manifest-v1",
        "files": [{
            "file_id": file_id, "evidence_role": "raw_input", "file_role": "raw_measurement",
            "byte_length": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
        }],
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    input_dir = tmp_path / "inputs"
    input_dir.mkdir()
    (input_dir / file_id).write_bytes(raw)
    output_dir = tmp_path / "outputs"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(plugin_root)
    result = subprocess.run(
        [sys.executable, str(_RUNNER_PATH), str(manifest_path), str(input_dir), str(output_dir), "executors.evidence_integrity"],
        env=env, capture_output=True, text=True, timeout=15,
    )

    assert result.returncode == 0, result.stderr
    metadata = json.loads((output_dir / "artifacts.json").read_text(encoding="utf-8"))
    outputs = {
        item["artifact_role"]: json.loads((output_dir / item["filename"]).read_text(encoding="utf-8"))
        for item in metadata
    }
    metrics = outputs["metrics_json"]
    report = outputs["validation_report_json"]
    assert metrics["analysis_kind"] == "experimental_input_evidence_integrity"
    assert metrics["files_audited"] == 1
    assert metrics["csv_data_rows"] == 3
    assert report["validation_status"] == "evidence_integrity_only"
    assert report["scientific_validation_status"] == "not_performed"
    assert report["acceptance_thresholds_evaluated"] is False
    assert report["parameter_estimates_produced"] is False
    force_column = report["files"][0]["format_audit"]["numeric_column_summaries"][1]
    assert force_column["finite_numeric_cells"] == 2
    assert force_column["missing_cells"] == 1
    assert force_column["unit_status"] == "unknown_not_inferred"


def test_real_evidence_integrity_plugin_rejects_manifest_digest_mismatch():
    import importlib.util

    plugin_path = Path(__file__).resolve().parents[3] / "services" / "analysis-worker" / "executors" / "evidence_integrity.py"
    spec = importlib.util.spec_from_file_location("mdl_evidence_integrity_test", plugin_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    raw = b"sample,measurement\n1,2\n"
    manifest = {
        "schema_version": "muscle-analysis-input-manifest-v1",
        "files": [{
            "file_id": "raw-1", "evidence_role": "raw_input",
            "sha256": "0" * 64, "byte_length": len(raw),
        }],
    }
    with pytest.raises(module.EvidenceIntegrityError, match="摘要或字节长度"):
        module.execute(manifest, {"raw-1": raw})


def _write_executor_test_tar(path, entries):
    with tarfile.open(path, "w:") as archive:
        for name, content in entries:
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))


def test_worker_executor_output_archive_accepts_exact_declared_artifacts(tmp_path):
    metadata = [
        {"artifact_role": "metrics_json", "filename": "artifact-0.bin", "schema_version": "1", "media_type": "application/json", "metadata": {}},
        {"artifact_role": "validation_report_json", "filename": "artifact-1.bin", "schema_version": "1", "media_type": "application/json", "metadata": {}},
    ]
    entries = [
        ("artifacts.json", json.dumps(metadata).encode()),
        ("artifact-0.bin", b'{"ok":true}'),
        ("artifact-1.bin", b'{"validation_status":"evidence_integrity_only"}'),
    ]
    archive_path = tmp_path / "valid.tar"
    _write_executor_test_tar(archive_path, entries)
    outputs = tmp_path / "outputs"
    result = worker.extract_executor_output_archive(archive_path, outputs)
    assert len(result) == 2
    assert json.loads((outputs / "artifact-0.bin").read_text()) == {"ok": True}


def test_worker_executor_output_archive_rejects_duplicate_members(tmp_path):
    metadata = b"[]"
    archive_path = tmp_path / "duplicate.tar"
    _write_executor_test_tar(archive_path, [("artifacts.json", metadata), ("artifacts.json", metadata)])
    with pytest.raises(RuntimeError, match="重复路径"):
        worker.extract_executor_output_archive(archive_path, tmp_path / "outputs")


def test_worker_executor_output_archive_rejects_unlisted_members(tmp_path):
    metadata = [{"artifact_role": "metrics_json", "filename": "artifact-0.bin", "schema_version": "1", "metadata": {}}]
    archive_path = tmp_path / "extra.tar"
    _write_executor_test_tar(archive_path, [
        ("artifacts.json", json.dumps(metadata).encode()),
        ("artifact-0.bin", b"{}"),
        ("unexpected.txt", b"not-declared"),
    ])
    with pytest.raises(RuntimeError, match="不允许的文件路径"):
        worker.extract_executor_output_archive(archive_path, tmp_path / "outputs")


def test_worker_executor_output_archive_rejects_metadata_member_mismatch(tmp_path):
    metadata = [{"artifact_role": "metrics_json", "filename": "artifact-1.bin", "schema_version": "1", "metadata": {}}]
    archive_path = tmp_path / "mismatch.tar"
    _write_executor_test_tar(archive_path, [
        ("artifacts.json", json.dumps(metadata).encode()),
        ("artifact-1.bin", b"{}"),
    ])
    with pytest.raises(RuntimeError, match="产物清单与归档文件不匹配"):
        worker.extract_executor_output_archive(archive_path, tmp_path / "outputs")


def test_executor_manifest_parser_accepts_valid_bounded_manifest():
    raw_file = b"measured evidence"
    manifest = {
        "schema_version": "muscle-analysis-input-manifest-v1",
        "files": [{
            "file_id": "raw-01",
            "evidence_role": "raw_input",
            "sha256": hashlib.sha256(raw_file).hexdigest(),
            "byte_length": len(raw_file),
        }],
    }
    parsed = executor_service._parse_manifest(json.dumps(manifest).encode("utf-8"))
    assert parsed == manifest


def test_executor_manifest_parser_rejects_duplicate_json_keys():
    raw = b'{"schema_version":"muscle-analysis-input-manifest-v1","schema_version":"evil","files":[]}'
    with pytest.raises(ValueError, match="duplicate JSON keys"):
        executor_service._parse_manifest(raw)


def test_executor_manifest_parser_rejects_oversized_file_before_reading_archive():
    manifest = {
        "schema_version": "muscle-analysis-input-manifest-v1",
        "files": [{
            "file_id": "raw-01",
            "sha256": "a" * 64,
            "byte_length": executor_service.MAX_INPUT_FILE_BYTES + 1,
        }],
    }
    with pytest.raises(ValueError, match="invalid file metadata"):
        executor_service._parse_manifest(json.dumps(manifest).encode("utf-8"))


def test_executor_manifest_parser_rejects_total_input_limit():
    manifest = {
        "schema_version": "muscle-analysis-input-manifest-v1",
        "files": [
            {"file_id": f"raw-{index}", "sha256": "a" * 64, "byte_length": 100 * 1024 * 1024}
            for index in range(6)
        ],
    }
    with pytest.raises(ValueError, match="exceed 512 MiB"):
        executor_service._parse_manifest(json.dumps(manifest).encode("utf-8"))


def test_executor_healthcheck_requires_module_with_execute_entrypoint(tmp_path, monkeypatch):
    package = tmp_path / "executors"
    package.mkdir()
    (package / "__init__.py").write_text("def execute(manifest, inputs):\n    return []\n", encoding="utf-8")
    monkeypatch.setattr(executor_service, "MODULE", "executors")
    assert executor_service._module_valid(tmp_path)


def test_executor_healthcheck_rejects_existing_module_without_execute(tmp_path, monkeypatch):
    package = tmp_path / "executors"
    package.mkdir()
    (package / "__init__.py").write_text("def helper():\n    return None\n", encoding="utf-8")
    monkeypatch.setattr(executor_service, "MODULE", "executors")
    assert executor_service._module_valid(tmp_path) is False


def test_executor_healthcheck_rejects_syntax_invalid_trusted_plugin(tmp_path, monkeypatch):
    package = tmp_path / "executors"
    package.mkdir()
    (package / "broken.py").write_text("def execute(:\n", encoding="utf-8")
    monkeypatch.setattr(executor_service, "MODULE", "executors.broken")
    assert executor_service._module_valid(tmp_path) is False
