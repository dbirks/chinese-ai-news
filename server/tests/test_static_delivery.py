"""NFR-03 delivery: hashed SPA assets are gzip-compressed and cached as immutable; index.html is not."""
from __future__ import annotations

from fastapi.testclient import TestClient

from cain.api.app import create_app


def test_assets_gzip_and_immutable(tmp_path, monkeypatch):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-abc123.css").write_text("@font-face{font-family:x}\n" * 400)
    (tmp_path / "index.html").write_text("<!doctype html><title>t</title>" + " " * 2000)
    monkeypatch.setenv("CAIN_WEB_DIST", str(tmp_path))
    client = TestClient(create_app())

    r = client.get("/assets/index-abc123.css", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers["content-encoding"] == "gzip"
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert r.text.startswith("@font-face")

    page = client.get("/latest", headers={"Accept-Encoding": "gzip"})
    assert page.status_code == 200
    assert "immutable" not in page.headers.get("cache-control", "")
