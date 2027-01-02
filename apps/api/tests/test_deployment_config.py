"""部署模板不得包含可直接使用的公开数据库或 API 凭据。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _read_env_template() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def test_public_env_template_leaves_credentials_unset() -> None:
    values = _read_env_template()
    assert values.get("API_AUTH_TOKEN") == ""
    assert values.get("POSTGRES_PASSWORD") == ""
    assert values.get("DATABASE_URL") == ""
    assert values.get("ANALYSIS_WORKER_HMAC_KEYRING_JSON", "") == ""
    assert values.get("ANALYSIS_WORKER_ADMIN_KEYRING_JSON", "") == ""


def test_compose_allows_explicit_environment_selection() -> None:
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "APP_ENV: ${APP_ENV:-development}" in compose
    assert "${POSTGRES_PASSWORD:?" in compose
    assert "${DATABASE_URL:?" in compose
    assert "${API_AUTH_TOKEN:?" in compose
    assert "ANALYSIS_WORKER_HMAC_KEYRING_JSON: ${ANALYSIS_WORKER_HMAC_KEYRING_JSON:-}" in compose
    assert "ANALYSIS_WORKER_ADMIN_KEYRING_JSON: ${ANALYSIS_WORKER_ADMIN_KEYRING_JSON:-}" in compose


def test_api_runtime_image_excludes_test_only_dependencies() -> None:
    runtime = (ROOT / "apps/api/requirements-runtime.txt").read_text(encoding="utf-8")
    development = (ROOT / "apps/api/requirements.txt").read_text(encoding="utf-8")
    dockerfile = (ROOT / "apps/api/Dockerfile").read_text(encoding="utf-8")
    runtime_lock = (ROOT / "apps/api/requirements-runtime-linux-py311.lock").read_text(encoding="utf-8")
    development_lock = (ROOT / "apps/api/requirements-development-linux-py311.lock").read_text(encoding="utf-8")
    runtime_lines = {line.strip().lower() for line in runtime.splitlines() if line.strip() and not line.lstrip().startswith("#")}
    assert not any(line.startswith("pytest") for line in runtime_lines)
    assert "-r requirements-runtime.txt" in development
    assert "pytest==9.0.3" in development
    assert "httpx==0.28.1" in runtime
    assert "pip install --no-cache-dir -r requirements-runtime-linux-py311.lock" in dockerfile
    assert "httpx==0.28.1" in runtime_lock
    assert "starlette==1.11.2" in runtime_lock
    assert "pytest==" not in runtime_lock
    assert "pytest==9.0.3" in development_lock
