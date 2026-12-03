"""Web delivery layer: compression, cache headers, content-hashed asset URLs and PWA routes.

Why this exists
---------------
* ``index.html`` is ~280 KB, ``static/app.js`` ~870 KB and ``static/georgian-linguistics.js`` ~1 MB.
  Without compression and caching every phone visit re-downloads ~2.2 MB.
* Asset URLs used a hand-bumped ``?v=1.59.0&release=20`` token.  We now rewrite that token to a
  per-file content hash when serving ``/`` so a changed file is *always* re-fetched and an unchanged
  file is cached for a year (``immutable``) - no manual bumping, no stale JS.
* A PWA needs ``/sw.js`` at the site root (scope ``/``) and a correctly typed manifest.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from starlette.datastructures import MutableHeaders
from starlette.middleware.gzip import GZipMiddleware

from app.config import STATIC_DIR

ROOT_DIR = STATIC_DIR.parent
INDEX_PATH = ROOT_DIR / "index.html"

IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "no-cache"
ICON_CACHE = "public, max-age=86400"

_COMPRESSIBLE_SUFFIXES = (".js", ".mjs", ".css", ".html", ".json", ".svg", ".webmanifest", ".txt", ".map")

# <script src="static/app.js?v=1.59.0&release=20">  /  <link href="static/styles.css?v=...">
_ASSET_REF = re.compile(
    r"""(?P<pre>(?:src|href)=["'])(?P<path>static/[^"'?#\s]+\.(?:js|css))\?v=[^"']*(?P<post>["'])"""
)


# --------------------------------------------------------------------------------------
# Content-hashed index.html
# --------------------------------------------------------------------------------------
def _stat_key(path: Path) -> Tuple[int, int]:
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, 0)


def _file_token(path: Path) -> str:
    mtime_ns, size = _stat_key(path)
    return hashlib.sha1(f"{path.name}:{mtime_ns}:{size}".encode()).hexdigest()[:10]


class _IndexCache:
    def __init__(self) -> None:
        self.signature: Optional[tuple] = None
        self.deps: List[Path] = []
        self.body: bytes = b""
        self.etag: str = ""

    def _current_signature(self) -> tuple:
        return (_stat_key(INDEX_PATH),) + tuple(_stat_key(p) for p in self.deps)

    def get(self) -> Tuple[bytes, str]:
        if self.signature is not None and self.signature == self._current_signature():
            return self.body, self.etag
        if not INDEX_PATH.is_file():
            raise HTTPException(status_code=404, detail="index.html not found")
        html = INDEX_PATH.read_bytes().decode("utf-8")
        deps: List[Path] = []

        def _sub(m: "re.Match[str]") -> str:
            asset = ROOT_DIR / m.group("path")
            if not asset.is_file():
                return m.group(0)
            deps.append(asset)
            return f'{m.group("pre")}{m.group("path")}?v={_file_token(asset)}{m.group("post")}'

        html = _ASSET_REF.sub(_sub, html)
        self.body = html.encode("utf-8")
        self.etag = '"' + hashlib.sha1(self.body).hexdigest()[:16] + '"'
        self.deps = deps
        self.signature = self._current_signature()
        return self.body, self.etag


_index_cache = _IndexCache()


def render_index(request: Request) -> Response:
    body, etag = _index_cache.get()
    headers: Dict[str, str] = {"ETag": etag, "Cache-Control": REVALIDATE}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type="text/html; charset=utf-8", headers=headers)


# --------------------------------------------------------------------------------------
# ASGI middlewares
# --------------------------------------------------------------------------------------
class SelectiveGZipMiddleware:
    """Gzip text assets only.

    Starlette's stock GZipMiddleware compresses *every* response, including MP3 audio and
    server-sent-event streams, which wastes CPU and breaks streaming/Range semantics.
    """

    def __init__(self, app, minimum_size: int = 1024, compresslevel: int = 6) -> None:
        self.app = app
        self._gzip = GZipMiddleware(app, minimum_size=minimum_size, compresslevel=compresslevel)

    @staticmethod
    def _should_compress(scope) -> bool:
        path: str = scope.get("path", "")
        if path.startswith("/api/"):
            return False
        for name, _value in scope.get("headers", []):
            if name == b"range":
                return False
        return path == "/" or path.lower().endswith(_COMPRESSIBLE_SUFFIXES)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and self._should_compress(scope):
            await self._gzip(scope, receive, send)
        else:
            await self.app(scope, receive, send)


class CacheHeadersMiddleware:
    """Adds sensible Cache-Control to static assets and PWA files when the route did not set one."""

    def __init__(self, app) -> None:
        self.app = app

    @staticmethod
    def _policy(scope) -> Optional[str]:
        path: str = scope.get("path", "")
        if path.startswith("/static/icons/"):
            return ICON_CACHE
        if path.startswith("/static/"):
            query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
            return IMMUTABLE if "v" in query else REVALIDATE
        if path in ("/sw.js", "/manifest.webmanifest"):
            return REVALIDATE
        return None

    async def __call__(self, scope, receive, send):
        policy = self._policy(scope) if scope["type"] == "http" else None
        if policy is None:
            await self.app(scope, receive, send)
            return

        async def send_with_cache(message):
            if message["type"] == "http.response.start" and message.get("status") in (200, 206, 304):
                headers = MutableHeaders(scope=message)
                if "cache-control" not in headers:
                    headers["Cache-Control"] = policy
            await send(message)

        await self.app(scope, receive, send_with_cache)


# --------------------------------------------------------------------------------------
# PWA routes (must live at the site root so the service worker can control scope "/")
# --------------------------------------------------------------------------------------
def register_pwa_routes(app: FastAPI) -> None:
    def _file(rel: str, media_type: str, extra: Optional[Dict[str, str]] = None, *, root: Path = STATIC_DIR) -> Response:
        path = root / rel
        if not path.is_file():
            raise HTTPException(status_code=404, detail=f"{rel} not found")
        return FileResponse(path, media_type=media_type, headers=extra or {})

    @app.get("/manifest.webmanifest", include_in_schema=False)
    async def pwa_manifest():
        return _file("manifest.webmanifest", "application/manifest+json", root=ROOT_DIR)

    @app.get("/sw.js", include_in_schema=False)
    async def pwa_service_worker():
        return _file(
            "sw.js",
            "text/javascript; charset=utf-8",
            {"Service-Worker-Allowed": "/", "Cache-Control": REVALIDATE},
            root=ROOT_DIR,
        )

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon():
        return _file("icons/favicon-32.png", "image/png", {"Cache-Control": ICON_CACHE})

    @app.get("/apple-touch-icon.png", include_in_schema=False)
    @app.get("/apple-touch-icon-precomposed.png", include_in_schema=False)
    async def apple_touch_icon():
        return _file("icons/apple-touch-icon.png", "image/png", {"Cache-Control": ICON_CACHE})


def install(app: FastAPI) -> None:
    """Wire everything into ``app``. Call once after the /static mount."""
    app.add_middleware(CacheHeadersMiddleware)
    app.add_middleware(SelectiveGZipMiddleware, minimum_size=1024, compresslevel=6)
    register_pwa_routes(app)
