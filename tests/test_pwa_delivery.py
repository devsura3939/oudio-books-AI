"""PWA + web-delivery regression tests (no network, no TTS)."""
import json
import os
import re
from pathlib import Path

os.environ.setdefault("TESTING", "1")

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import web_assets
from app.main import app

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_index_links_manifest_icons_and_apple_meta(client):
    r = client.get("/")
    assert r.status_code == 200
    html = r.text
    assert 'rel="manifest" href="manifest.webmanifest"' in html
    assert 'rel="apple-touch-icon"' in html
    assert 'name="apple-mobile-web-app-capable"' in html
    assert 'name="theme-color"' in html
    assert "static/pwa-install.js" in html


def test_index_assets_are_content_hashed_not_hand_versioned(client):
    html = client.get("/").text
    refs = re.findall(r'(?:src|href)="(static/[^"?]+\.(?:js|css))\?v=([^"]+)"', html)
    assert refs, "expected versioned static references"
    for path, token in refs:
        assert "release=" not in token, f"{path} still uses the hand-bumped token"
        assert re.fullmatch(r"[0-9a-f]{10}", token), f"{path} token {token!r} is not a content hash"


def test_index_etag_roundtrip_and_no_cache(client):
    first = client.get("/")
    etag = first.headers["etag"]
    assert first.headers["cache-control"] == "no-cache"
    second = client.get("/", headers={"If-None-Match": etag})
    assert second.status_code == 304


def test_index_changes_token_when_asset_changes(tmp_path, monkeypatch):
    # Touching an asset must change its hash so browsers refetch it.
    asset = STATIC / "pwa-install.js"
    before = web_assets._file_token(asset)
    st = asset.stat()
    os.utime(asset, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    try:
        assert web_assets._file_token(asset) != before
    finally:
        os.utime(asset, ns=(st.st_atime_ns, st.st_mtime_ns))


def test_text_assets_are_gzipped(client):
    r = client.get("/", headers={"Accept-Encoding": "gzip"})
    assert r.headers.get("content-encoding") == "gzip"
    js = client.get("/static/app.js", headers={"Accept-Encoding": "gzip"})
    assert js.headers.get("content-encoding") == "gzip"


def test_gzip_policy_skips_api_audio_and_range():
    pol = web_assets.SelectiveGZipMiddleware._should_compress
    assert pol({"path": "/", "headers": []})
    assert pol({"path": "/static/app.js", "headers": []})
    assert not pol({"path": "/api/progress/abc", "headers": []})
    assert not pol({"path": "/api/audio/x.mp3", "headers": []})
    assert not pol({"path": "/data/audio/x.mp3", "headers": []})
    assert not pol({"path": "/static/app.js", "headers": [(b"range", b"bytes=0-9")]})


def test_static_cache_policy(client):
    versioned = client.get("/static/styles.css?v=abc1234567")
    assert "immutable" in versioned.headers["cache-control"]
    plain = client.get("/static/styles.css")
    assert plain.headers["cache-control"] == "no-cache"
    icon = client.get("/static/icons/icon-192.png")
    assert "max-age=86400" in icon.headers["cache-control"]


def test_manifest_is_valid_and_installable(client):
    r = client.get("/manifest.webmanifest")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/manifest+json")
    m = r.json()
    assert m["display"] == "standalone"
    assert m["start_url"].startswith("./") and m["scope"] == "./"  # relative: works at / and under sub-paths
    assert m["name"] and m["short_name"]
    purposes = {(i["sizes"], i["purpose"]) for i in m["icons"]}
    assert ("192x192", "any") in purposes and ("512x512", "any") in purposes
    assert ("512x512", "maskable") in purposes
    for icon in m["icons"]:
        f = ROOT / icon["src"]
        assert f.is_file(), f"missing {icon['src']}"
        w, h = Image.open(f).size
        assert f"{w}x{h}" == icon["sizes"]


def test_service_worker_served_from_root_scope(client):
    r = client.get("/sw.js")
    assert r.status_code == 200
    assert "javascript" in r.headers["content-type"]
    assert r.headers["service-worker-allowed"] == "/"
    assert r.headers["cache-control"] == "no-cache"
    body = r.text
    # never cache API / range / non-GET traffic
    assert "api/" in body and "range" in body and "request.method !== 'GET'" in body
    assert "'/sw.js'" not in body and "'/static/" not in body, "service worker must stay base-path agnostic"


def test_touch_icon_and_favicon_routes(client):
    assert client.get("/apple-touch-icon.png").headers["content-type"] == "image/png"
    assert client.get("/favicon.ico").status_code == 200


def test_manifest_is_valid_json_file():
    json.loads((ROOT / "manifest.webmanifest").read_text(encoding="utf-8"))


def test_html_and_pwa_urls_are_relative_for_subpath_hosting():
    """GitHub Pages / the Lovable /studio mirror serve this app below a sub-path."""
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    assert 'href="manifest.webmanifest"' in html
    assert 'href="/manifest.webmanifest"' not in html
    assert 'href="/static/icons' not in html
    js = (STATIC / "pwa-install.js").read_text(encoding="utf-8")
    assert "register('sw.js'" in js and "register('/sw.js'" not in js


MIRROR = ROOT / "lovable-app" / "public" / "studio"


@pytest.mark.parametrize(
    "rel",
    ["index.html", "sw.js", "manifest.webmanifest", "static/pwa-install.js"]
    + [f"static/icons/{p.name}" for p in sorted((STATIC / "icons").glob("*.png"))],
)
def test_pwa_files_mirrored_byte_for_byte(rel):
    assert (MIRROR / rel).is_file(), f"{rel} missing from lovable-app/public/studio"
    assert (ROOT / rel).read_bytes() == (MIRROR / rel).read_bytes(), f"{rel} drifted from the studio mirror"