"""Static-asset and SPA fallback serving (only runs when a build exists)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

DIST = Path(__file__).resolve().parent.parent / "dashboard" / "dist"

pytestmark = pytest.mark.skipif(
    not (DIST / "index.html").is_file(), reason="dashboard build not present"
)


def test_root_level_assets_are_served(client: Any) -> None:
    for name in ("favico.svg", "logo_horizontal_dark.png"):
        if not (DIST / name).is_file():
            continue
        response = client.get(f"/{name}")
        assert response.status_code == 200, (name, response.status_code)


def test_unknown_path_falls_back_to_spa(client: Any) -> None:
    response = client.get("/some/deep/route")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


def test_api_routes_win_over_spa_fallback(client: Any) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["ok"] is True
