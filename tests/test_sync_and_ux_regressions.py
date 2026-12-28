# -*- coding: utf-8 -*-
"""
Backend Sync, Auth, Storage, CORS, SSE & Edge-Case Regression Test Suite.

Covers real production regressions fixed in app/main.py, app/supabase_bridge.py, and app/storage.py:
1. CORS headers preserved on ALL error statuses (400/401/403/413/422/429/500/503) + X-Process-Time-Ms + no-store.
2. Weak / multi-tag ETag If-None-Match 304 handling on /api/voices and /api/tts.
3. Malformed / non-dict JSON, invalid numeric & base64 inputs return clean 400/413 (never 500).
4. Supabase JWT verification hardening (CRLF injection, NaN/bool exp, empty GoTrue user, pagination, 503).
5. Strict per-book audio/preview/storage path-traversal & NUL-byte protection + atomic ZIP + bounded book_lock.
6. Upload validation (empty, non-PDF magic, 413 size limit, temp cleanup, collision-proof filenames).
7. SSE stream safety (full-queue end sentinel never dropped, lazy /api/progress subscriber cleanup).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import time
import urllib.error
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("TESTING", "1")

import pytest
from fastapi.testclient import TestClient

import app.main as main_mod
import app.runtime_guard as rg
import app.storage as storage_mod
import app.supabase_bridge as sb
from app.main import app
from app.models import BookData, Chapter


TRUSTED_ORIGIN = "https://devsura3939.github.io"
ORIGIN_HEADERS = {"Origin": TRUSTED_ORIGIN}


def _b64u(obj) -> str:
    raw = json.dumps(obj, separators=(",", ":")).encode("utf-8") if isinstance(obj, dict) else obj
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _make_hs256_jwt(payload: dict, secret: str) -> str:
    hdr = _b64u({"alg": "HS256", "typ": "JWT"})
    pld = _b64u(payload)
    sig = _b64u(hmac.new(secret.encode("utf-8"), f"{hdr}.{pld}".encode("ascii"), hashlib.sha256).digest())
    return f"{hdr}.{pld}.{sig}"


# ── 1. CORS & Middleware Policy on Every Error Path (400/403/413/429/500/503) ─
def test_cors_and_timing_headers_preserved_on_all_error_statuses(monkeypatch):
    client = TestClient(app, raise_server_exceptions=False)

    # 1. Preflight OPTIONS succeeds with CORS + X-Process-Time-Ms and is not gzipped
    r_opt = client.options(
        "/api/voices",
        headers={
            "Origin": TRUSTED_ORIGIN,
            "Access-Control-Request-Method": "GET",
            "Accept-Encoding": "gzip",
        },
    )
    assert r_opt.status_code == 200
    assert r_opt.headers.get("access-control-allow-origin") == TRUSTED_ORIGIN
    assert r_opt.headers.get("access-control-allow-credentials") == "true"
    assert r_opt.headers.get("content-encoding") is None
    assert "x-process-time-ms" in r_opt.headers

    # 2. 403 Forbidden on admin endpoint preserves CORS + Cache-Control: no-store
    r_403 = client.get("/api/admin/server-stats", headers=ORIGIN_HEADERS)
    assert r_403.status_code == 403
    assert r_403.headers.get("access-control-allow-origin") == TRUSTED_ORIGIN
    assert r_403.headers.get("cache-control") == "no-store"
    assert "x-process-time-ms" in r_403.headers

    # 3. 429 Too Many Requests preserves CORS + Retry-After
    with patch.object(main_mod.RATE_LIMITER, "allow", return_value=(False, 7.0)):
        r_429 = client.post("/api/tts", json={"text": "Hello"}, headers=ORIGIN_HEADERS)
    assert r_429.status_code == 429
    assert r_429.headers.get("access-control-allow-origin") == TRUSTED_ORIGIN
    assert r_429.headers.get("retry-after") == "7"
    assert "x-process-time-ms" in r_429.headers

    # 4. 503 Service Unavailable preserves CORS
    with patch.object(main_mod, "_run_server_llm_completion", new=AsyncMock(return_value=(None, ""))):
        r_503 = client.post("/api/ai", json={"prompt": "Summarize"}, headers=ORIGIN_HEADERS)
    assert r_503.status_code == 503
    assert r_503.headers.get("access-control-allow-origin") == TRUSTED_ORIGIN
    assert "x-process-time-ms" in r_503.headers

    # 5. Unhandled 500 exception inside a route MUST return JSON 500 WITH CORS headers!
    with patch.object(main_mod, "get_book_session", side_effect=RuntimeError("unexpected disk crash")):
        r_500 = client.get("/api/book/valid_book_id", headers=ORIGIN_HEADERS)
    assert r_500.status_code == 500
    assert r_500.json()["detail"] == "Internal server error"
    assert r_500.headers.get("access-control-allow-origin") == TRUSTED_ORIGIN
    assert r_500.headers.get("access-control-allow-credentials") == "true"
    assert "x-process-time-ms" in r_500.headers

    # 6. 413 Payload Too Large preserves CORS
    monkeypatch.setattr(main_mod, "_MAX_UPLOAD_BYTES", 32)
    r_413 = client.post(
        "/api/upload",
        headers=ORIGIN_HEADERS,
        files={"file": ("big.pdf", b"%PDF-1.4\n" + (b"0" * 128), "application/pdf")},
    )
    assert r_413.status_code == 413
    assert r_413.headers.get("access-control-allow-origin") == TRUSTED_ORIGIN


# ── 2. Weak & Multi-Tag ETag 304 Matching (/api/voices & /api/tts) ───────────
def test_weak_and_multi_etag_304_matching():
    client = TestClient(app)

    v1 = client.get("/api/voices", headers={"Accept-Encoding": "gzip", **ORIGIN_HEADERS})
    assert v1.status_code == 200
    etag = v1.headers["etag"]
    assert v1.headers.get("access-control-allow-origin") == TRUSTED_ORIGIN

    # Weak ETag (Nginx/proxy gzip format) MUST return 304 Not Modified
    v_weak = client.get("/api/voices", headers={"If-None-Match": f"W/{etag}", **ORIGIN_HEADERS})
    assert v_weak.status_code == 304
    assert v_weak.headers.get("access-control-allow-origin") == TRUSTED_ORIGIN

    # Multi-ETag list MUST return 304 Not Modified
    v_multi = client.get("/api/voices", headers={"If-None-Match": f'"other123", W/{etag}'})
    assert v_multi.status_code == 304

    # Non-matching ETag returns 200
    v_miss = client.get("/api/voices", headers={"If-None-Match": '"different_tag"'})
    assert v_miss.status_code == 200

    # GET /api/tts weak ETag returns 304
    fake_mp3 = b"ID3\x03\x00" + (b"\x12\x34" * 80)
    with patch.object(main_mod, "synthesize_single_speech", new=AsyncMock(return_value=fake_mp3)):
        t1 = client.get("/api/tts", params={"text": "Weak ETag test", "lang": "en"})
        assert t1.status_code == 200
        t_etag = t1.headers["etag"]
        t2 = client.get("/api/tts", params={"text": "Weak ETag test", "lang": "en"}, headers={"If-None-Match": f"W/{t_etag}"})
        assert t2.status_code == 304


# ── 3. Malformed JSON, Non-Object Bodies, Bad Base64 & Bad Numeric Validation ─
def test_malformed_inputs_return_400_or_413_never_500(monkeypatch):
    client = TestClient(app, raise_server_exceptions=False)
    bad_json_headers = {**ORIGIN_HEADERS, "Content-Type": "application/json"}

    # Malformed JSON & non-dict bodies across core endpoints
    for path in (
        "/api/book/recap/stream",
        "/api/book/recap",
        "/api/tts/timed",
        "/api/book/glossary",
        "/api/server-translate",
        "/api/ai",
        "/api/ocr",
        "/api/parse-page",
        "/api/transcribe",
        "/api/server-burst-fuse",
        "/api/public/auth/recover",
    ):
        r_bad = client.post(path, content=b"{broken json", headers=bad_json_headers)
        assert r_bad.status_code == 400, f"{path} malformed JSON returned {r_bad.status_code}"
        assert r_bad.headers.get("access-control-allow-origin") == TRUSTED_ORIGIN

        r_arr = client.post(path, content=b"[1, 2, 3]", headers=bad_json_headers)
        assert r_arr.status_code == 400, f"{path} non-object JSON returned {r_arr.status_code}"

    # /api/tts non-dict POST & oversized text
    assert client.post("/api/tts", content=b'["not-an-object"]', headers=bad_json_headers).status_code == 400
    monkeypatch.setattr(main_mod, "_MAX_TTS_CHARS", 20)
    assert client.post("/api/tts", json={"text": "x" * 25}).status_code == 400

    # Bad numeric parameters on /api/book/recap, /api/book/recap/stream, /api/ai
    assert client.post("/api/book/recap", json={"excerpt": "Some text", "progress_pct": "fifty"}).status_code == 400
    assert client.post("/api/book/recap/stream", json={"excerpt": "Some text", "progress_pct": "fifty"}).status_code == 400
    assert client.post("/api/ai", json={"prompt": "Hi", "temperature": "hot"}).status_code == 400
    assert client.post("/api/ai", json={"prompt": "Hi", "max_tokens": "many"}).status_code == 400

    # Bad base64 & malformed data URLs on /api/ocr, /api/parse-page, /api/transcribe, /api/server-burst-fuse
    assert client.post("/api/ocr", json={"image": "data:image/jpeg;base64"}).status_code == 400
    assert client.post("/api/ocr", json={"image": "!!!not-valid-base64!!!"}).status_code == 400
    assert client.post("/api/parse-page", json={"image": "data:image/png;base64"}).status_code == 400
    assert client.post("/api/transcribe", json={"audio_base64": "audio/mpeg,"}).status_code == 400
    assert client.post("/api/server-burst-fuse", json={"frames": "not-a-list"}).status_code == 400
    assert client.post("/api/server-burst-fuse", json={"frames": ["data:image/jpeg;base64"]}).status_code == 400

    # Oversized base64 returns 413 cleanly
    monkeypatch.setattr(main_mod, "_MAX_IMAGE_B64_BYTES", 64)
    big_b64 = base64.b64encode(b"\xff\xd8" * 100).decode("ascii")
    assert client.post("/api/ocr", json={"image": big_b64}).status_code == 413

    # /api/settings/ai-key rejects newline injection in API key
    r_inj = client.post(
        "/api/settings/ai-key",
        json={"gemini_api_key": "valid_prefix\nINJECTED_VAR=evil"},
        headers={"X-Admin-Email": sb.ADMIN_EMAIL},
    )
    assert r_inj.status_code == 400

    # EmbeddingGemma unavailable returns 503 (never TypeError 500)
    with patch.object(main_mod, "get_embeddinggemma_engine", None):
        r_eg = client.post("/api/embeddinggemma/search", json={"query": "philosophy"})
        assert r_eg.status_code == 503


# ── 4. Supabase Bridge Auth, Caching, Pagination & Outage Resilience ─────────
def test_supabase_bridge_jwt_hardening_and_endpoint_edge_cases(monkeypatch):
    monkeypatch.setenv("SUPABASE_JWT_SECRET", "test-secret-key-for-sync-regressions")
    monkeypatch.setattr(sb, "SUPABASE_JWT_SECRET", "test-secret-key-for-sync-regressions")
    sb._TOKEN_VERIFY_CACHE.clear()

    # 1. Rejects CRLF/whitespace header injection, empty segments, oversized JWT, NaN/bool exp, future nbf
    assert sb.verify_supabase_jwt("a.b.c\r\nX-Injected: 1") is None
    assert sb.verify_supabase_jwt("a.b.c extra") is None
    assert sb.verify_supabase_jwt("..sig") is None
    assert sb.verify_supabase_jwt("a." + ("b" * 20000) + ".c") is None

    nan_exp_jwt = _make_hs256_jwt({"sub": "u1", "email": sb.ADMIN_EMAIL, "exp": "NaN"}, "test-secret-key-for-sync-regressions")
    bool_exp_jwt = _make_hs256_jwt({"sub": "u1", "email": sb.ADMIN_EMAIL, "exp": True}, "test-secret-key-for-sync-regressions")
    future_nbf_jwt = _make_hs256_jwt(
        {"sub": "u1", "email": sb.ADMIN_EMAIL, "exp": int(time.time()) + 7200, "nbf": int(time.time()) + 3600},
        "test-secret-key-for-sync-regressions",
    )
    assert sb.verify_supabase_jwt(nan_exp_jwt) is None
    assert sb.verify_supabase_jwt(bool_exp_jwt) is None
    assert sb.verify_supabase_jwt(future_nbf_jwt) is None

    # 2. GoTrue returning 200 {} (missing id) MUST be rejected, never cached as authenticated
    es_tok = f"{_b64u({'alg': 'ES256', 'typ': 'JWT'})}.{_b64u({'sub': 'u1', 'exp': int(time.time()) + 600})}.sig123"

    class EmptyUserResp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"{}"

    monkeypatch.setattr(sb.urllib.request, "urlopen", lambda req, timeout=5: EmptyUserResp())
    assert sb.verify_supabase_jwt(es_tok) is None

    # 3. Case-insensitive `bearer ` header works in production mode
    valid_admin_jwt = _make_hs256_jwt(
        {"sub": sb.ADMIN_USER_ID, "email": sb.ADMIN_EMAIL, "exp": int(time.time()) + 600},
        "test-secret-key-for-sync-regressions",
    )
    monkeypatch.setattr(rg, "is_testing_env", lambda: False)
    client = TestClient(app)

    # Pagination validation & forwarding on /api/supabase/books
    assert client.get(
        "/api/supabase/books?limit=500",
        headers={"Authorization": f"bearer {valid_admin_jwt}"},
    ).status_code == 400
    assert client.get(
        "/api/supabase/books?offset=-1",
        headers={"Authorization": f"bearer {valid_admin_jwt}"},
    ).status_code == 400

    with patch.object(main_mod, "fetch_supabase_books", return_value=[{"id": "b1"}]) as mock_fetch:
        r_page = client.get(
            "/api/supabase/books?limit=10&offset=5",
            headers={"Authorization": f"bearer {valid_admin_jwt}", **ORIGIN_HEADERS},
        )
        assert r_page.status_code == 200
        assert r_page.json() == [{"id": "b1"}]
        assert r_page.headers.get("cache-control") == "no-store"
        assert r_page.headers.get("access-control-allow-origin") == TRUSTED_ORIGIN
        mock_fetch.assert_called_once_with(limit=10, offset=5)

    # Unconfigured SUPABASE_SECRET_KEY returns 503 (not 500) with CORS & no-store
    with patch.object(sb, "SUPABASE_SECRET_KEY", ""):
        r_unconf = client.get(
            "/api/supabase/books",
            headers={"Authorization": f"Bearer {valid_admin_jwt}", **ORIGIN_HEADERS},
        )
        assert r_unconf.status_code == 503
        assert r_unconf.headers.get("access-control-allow-origin") == TRUSTED_ORIGIN
        assert r_unconf.headers.get("cache-control") == "no-store"

        r_sess = client.post(
            "/api/supabase/admin-session",
            headers={"Authorization": f"Bearer {valid_admin_jwt}", **ORIGIN_HEADERS},
        )
        assert r_sess.status_code == 503

    # 4. generate_recovery_link handles network/URLError cleanly without raising 500
    def fail_net(req, timeout=10):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(sb.urllib.request, "urlopen", fail_net)
    r_rec = client.post("/api/public/auth/recover", json={"email": "reader@example.com"}, headers=ORIGIN_HEADERS)
    assert r_rec.status_code == 200
    assert r_rec.json()["success"] is False
    assert "unreachable" in r_rec.json()["error"]["message"].lower()


# ── 5. Storage & Audio Path-Traversal, NUL Bytes, Atomic ZIP & Lock Eviction ─
def test_storage_and_audio_path_safety_atomic_zip_and_lock_eviction(tmp_path, monkeypatch):
    client = TestClient(app, raise_server_exceptions=False)
    audio_root = tmp_path / "audio"
    preview_root = tmp_path / "previews"
    upload_root = tmp_path / "uploads"
    audio_root.mkdir()
    preview_root.mkdir()
    upload_root.mkdir()

    monkeypatch.setattr(main_mod, "AUDIO_DIR", audio_root)
    monkeypatch.setattr(storage_mod, "AUDIO_DIR", audio_root)
    monkeypatch.setattr(main_mod, "PREVIEW_DIR", preview_root)
    monkeypatch.setattr(storage_mod, "UPLOAD_DIR", upload_root)
    monkeypatch.setattr(main_mod, "UPLOAD_DIR", upload_root)

    # Create two isolated book audio directories + a top-level zip in audio_root
    book_a = audio_root / "book_a"
    book_b = audio_root / "book_b"
    book_a.mkdir()
    book_b.mkdir()
    (book_a / "ch1.mp3").write_bytes(b"ID3BOOKA")
    (book_b / "secret.mp3").write_bytes(b"ID3BOOKB")
    (audio_root / "top_level.zip").write_bytes(b"PK\x03\x04ZIP")
    (preview_root / "voice_ok.mp3").write_bytes(b"ID3PREVIEW")

    storage_mod.save_book_session(BookData(id="book_a", filename="a.pdf", title="My Book", owner_id="test-owner"))

    # Legitimate audio & preview work
    assert client.get("/api/audio/book_a/ch1.mp3").status_code == 200
    assert client.get("/api/audio/preview/voice_ok.mp3").status_code == 200

    # Cross-book traversal via backslashes, dots, and NUL bytes MUST be blocked (400)
    assert client.get("/api/audio/book_a/..%5Cbook_b%5Csecret.mp3").status_code == 400
    assert client.get("/api/audio/%2e/top_level.zip").status_code in (400, 404)
    assert client.get("/api/audio/book_a/ch1%00.mp3").status_code == 400
    assert client.get("/api/audio/preview/voice%00.mp3").status_code == 400
    assert client.get("/api/audio/preview/sub%5Cvoice.mp3").status_code == 400

    # NUL byte in /api/book/{book_id} returns clean 404 (never 500) with CORS
    r_nul = client.get("/api/book/abc%00def", headers=ORIGIN_HEADERS)
    assert r_nul.status_code == 404
    assert r_nul.headers.get("access-control-allow-origin") == TRUSTED_ORIGIN

    # Invalid book_id on PUT /api/book/.../chapter/1 does not allocate a lock
    storage_mod._BOOK_LOCKS.clear()
    r_bad_put = client.put("/api/book/bad..id/chapter/1", json={"title": "x"})
    assert r_bad_put.status_code == 404
    assert "bad..id" not in storage_mod._BOOK_LOCKS

    # Atomic ZIP creation works for valid book and rejects traversal book.id
    valid_book = BookData(id="book_a", filename="a.pdf", title="My Book", chapters=[])
    zip_path = storage_mod.create_book_zip_package(valid_book)
    assert zip_path is not None and zip_path.exists()
    with zipfile.ZipFile(zip_path, "r") as zf:
        assert zf.namelist() == ["ch1.mp3"]
    assert not list(audio_root.glob("*.zip.tmp"))

    evil_book = BookData(id="../escape", filename="e.pdf", title="Evil", chapters=[])
    assert storage_mod.create_book_zip_package(evil_book) is None

    # sanitize_filename neutralizes Windows reserved device names and '..'
    assert storage_mod.sanitize_filename("CON").upper() != "CON"
    assert storage_mod.sanitize_filename("NUL.txt").upper().split(".")[0] != "NUL"
    assert ".." not in storage_mod.sanitize_filename("foo..bar")

    # book_lock evicts unlocked entries even when the oldest lock is currently held
    async def _test_lock_eviction():
        monkeypatch.setattr(storage_mod, "_BOOK_LOCKS_MAX", 3)
        storage_mod._BOOK_LOCKS.clear()
        held = storage_mod.book_lock("oldest_held")
        async with held:
            storage_mod.book_lock("b2")
            storage_mod.book_lock("b3")
            storage_mod.book_lock("b4")
            storage_mod.book_lock("b5")
            assert "oldest_held" in storage_mod._BOOK_LOCKS
            assert len(storage_mod._BOOK_LOCKS) <= 3

    asyncio.run(_test_lock_eviction())


# ── 6. /api/upload Hardening (Empty, Non-PDF Magic, 413, Temp Cleanup) ───────
def test_upload_validation_and_temp_file_cleanup(tmp_path, monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(main_mod, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(storage_mod, "UPLOAD_DIR", tmp_path)

    # 1. Empty PDF -> 400 and zero leaked files
    r_empty = client.post(
        "/api/upload",
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert r_empty.status_code == 400
    assert list(tmp_path.iterdir()) == []

    # 2. Fake HTML renamed to .pdf -> 400 and zero leaked files
    r_fake = client.post(
        "/api/upload",
        files={"file": ("fake.pdf", b"<html>not a pdf</html>", "application/pdf")},
    )
    assert r_fake.status_code == 400
    assert list(tmp_path.iterdir()) == []

    # 3. Oversized PDF -> 413 and zero leaked files
    monkeypatch.setattr(main_mod, "_MAX_UPLOAD_BYTES", 64)
    r_big = client.post(
        "/api/upload",
        files={"file": ("huge.pdf", b"%PDF-1.4\n" + (b"x" * 200), "application/pdf")},
    )
    assert r_big.status_code == 413
    assert list(tmp_path.iterdir()) == []

    # 4. Two uploads with same filename receive distinct temp paths
    monkeypatch.setattr(main_mod, "_MAX_UPLOAD_BYTES", 1024 * 1024)
    seen_paths = []

    def fake_extract(p: Path):
        seen_paths.append(p.name)
        return BookData(
            id=f"bk_{len(seen_paths)}",
            filename=p.name,
            title="Test",
            chapters=[Chapter(id=1, title="Ch 1", start_page=1, end_page=1, text="Hello world")],
        )

    with patch.object(main_mod, "extract_pdf_data", side_effect=fake_extract):
        r1 = client.post("/api/upload", files={"file": ("same.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")})
        r2 = client.post("/api/upload", files={"file": ("same.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")})
    assert r1.status_code == 200 and r2.status_code == 200
    assert len(seen_paths) == 2 and seen_paths[0] != seen_paths[1]


# ── 7. SSE Stream Safety (Full Queue Never Drops 'end'; /api/progress Cleanup) ─
def test_sse_recap_stream_full_queue_does_not_hang_and_progress_cleanup():
    client = TestClient(app)

    # 1. Producer emits 400 rapid chunks (> Queue maxsize=256): terminal 'end' sentinel MUST NOT be dropped!
    def burst_stream(*args, **kwargs):
        for i in range(400):
            yield f"tok{i} ", "qwen3.5"

    with patch("app.ollama_client.ollama_chat_stream", side_effect=burst_stream), \
         patch.object(main_mod, "_pick_server_llm_model", return_value="qwen3.5:4b"):
        r_sse = client.post(
            "/api/book/recap/stream",
            json={
                "title": "Burst Stream Test",
                "excerpt": "A passage whose streaming response bursts past queue capacity without hanging.",
                "language": "en",
                "force_refresh": True,
            },
        )
    assert r_sse.status_code == 200
    assert '"type": "done"' in r_sse.text

    # 2. /api/progress/{book_id} rejects unsafe book_id with 400
    assert client.get("/api/progress/bad..book").status_code == 400
    assert client.get("/api/progress/bad%00book").status_code == 400

    # 3. Unconsumed StreamingResponse from progress_stream leaks ZERO entries in _PROGRESS_SUBSCRIBERS
    main_mod._PROGRESS_SUBSCRIBERS.clear()
    fake_req = MagicMock()
    fake_req.is_disconnected = AsyncMock(return_value=True)

    async def _check_lazy_registration_and_cleanup():
        resp = await main_mod.progress_stream("clean_book_1", fake_req)
        # Before iteration starts, nothing is registered yet (aborted client cannot leak!)
        assert "clean_book_1" not in main_mod._PROGRESS_SUBSCRIBERS
        chunks = []
        async for chunk in resp.body_iterator:
            chunks.append(chunk)
        assert chunks and "connected" in chunks[0]
        # After generator exits, subscriber is cleaned up completely
        assert "clean_book_1" not in main_mod._PROGRESS_SUBSCRIBERS

    with patch.object(main_mod, "_get_private_book", new_callable=AsyncMock):
        asyncio.run(_check_lazy_registration_and_cleanup())
