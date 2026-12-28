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


def test_compose_allows_explicit_environment_selection() -> None:
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "APP_ENV: ${APP_ENV:-development}" in compose
    assert "${POSTGRES_PASSWORD:?" in compose
    assert "${DATABASE_URL:?" in compose
    assert "${API_AUTH_TOKEN:?" in compose
