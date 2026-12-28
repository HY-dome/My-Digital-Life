"""Starlette TestClient must use the maintained httpx2 backend, not its deprecated httpx fallback."""
from __future__ import annotations

import subprocess
import sys


def test_starlette_testclient_import_uses_httpx2_without_deprecation_warning() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-W",
            "error::starlette.exceptions.StarletteDeprecationWarning",
            "-c",
            "import starlette.testclient as module; assert module.httpx.__name__ == 'httpx2'",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
