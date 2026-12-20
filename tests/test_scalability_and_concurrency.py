# -*- coding: utf-8 -*-
"""
Comprehensive Scalability, Concurrency, Distributed Redis & Event-Loop Tests.

Verifies:
1. GZip compression on large JSON API responses & zero compression/buffering on audio + SSE.
2. Cache-Control / ETag / 304 round-trips & X-Process-Time-Ms timing headers (+ admin no-store).
3. Distributed Redis (Lua + hash fallback) & bounded in-memory LRU rate-limiter parity.
4. Cross-worker Redis singleflight + OCR / recap / glossary Redis caches + Book Memory sync.
5. Bounded TTL + LRU eviction on _RECAP_CACHE, BoundedTTLCache, and TokenBucketLimiter.
6. Non-blocking FastAPI event loop: concurrent /api/health stays <100ms under heavy work.
7. Ollama 5s probe caching (thundering-herd lock) & clean stream cancellation.
8. Graceful bulkhead backpressure (503 Retry-After & smart fallback) for OCR & FFmpeg pools.
"""

from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import io
import json
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("TESTING", "1")

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import app.main as main_mod
import app.ollama_client as oc
import app.runtime_guard as rg
from app.main import app


# ── In-Memory Thread-Safe FakeRedis (Supports GET/SETEX/SET NX/HSET/HMGET/EXPIRE/EVAL) ──
class FakeRedis:
    """Thread-safe fake Redis supporting both Lua token-bucket eval and hash/lock primitives."""

    def __init__(self, *, support_lua: bool = True, fail_all: bool = False):
        self._lock = threading.Lock()
        self._kv: Dict[str, Tuple[Any, Optional[float]]] = {}
        self._hashes: Dict[str, Tuple[Dict[str, str], Optional[float]]] = {}
        self.setex_ttls: Dict[str, int] = {}
        self.eval_calls = 0
        self.support_lua = support_lua
        self.fail_all = fail_all

    def _check_fail(self) -> None:
        if self.fail_all:
            raise ConnectionError("Simulated Redis outage")

    def _purge_if_expired(self, key: str) -> None:
        now = time.time()
        entry = self._kv.get(key)
        if entry is not None and entry[1] is not None and entry[1] <= now:
            self._kv.pop(key, None)
        h_entry = self._hashes.get(key)
        if h_entry is not None and h_entry[1] is not None and h_entry[1] <= now:
            self._hashes.pop(key, None)

    def ping(self) -> bool:
        self._check_fail()
        return True

    def get(self, key: str) -> Optional[str]:
        self._check_fail()
        with self._lock:
            self._purge_if_expired(key)
            entry = self._kv.get(key)
            return entry[0] if entry is not None else None

    def set(self, key: str, value: str, nx: bool = False, ex: Optional[int] = None) -> bool:
        self._check_fail()
        with self._lock:
            self._purge_if_expired(key)
            if nx and key in self._kv:
                return False
            exp = (time.time() + ex) if ex else None
            self._kv[key] = (value, exp)
            return True

    def setex(self, key: str, ttl: int, value: str) -> bool:
        self._check_fail()
        with self._lock:
            self._kv[key] = (value, time.time() + ttl)
            self.setex_ttls[key] = int(ttl)
            return True

    def delete(self, key: str) -> int:
        self._check_fail()
        with self._lock:
            existed = key in self._kv or key in self._hashes
            self._kv.pop(key, None)
            self._hashes.pop(key, None)
            return 1 if existed else 0

    def hmget(self, key: str, *fields: str) -> List[Optional[str]]:
        self._check_fail()
        with self._lock:
            self._purge_if_expired(key)
            h_entry = self._hashes.get(key)
            if h_entry is None:
                return [None for _ in fields]
            return [h_entry[0].get(f) for f in fields]

    def hset(self, key: str, mapping: Dict[str, str]) -> int:
        self._check_fail()
        with self._lock:
            self._purge_if_expired(key)
            h_entry = self._hashes.get(key)
            data = dict(h_entry[0]) if h_entry is not None else {}
            exp = h_entry[1] if h_entry is not None else None
            data.update({k: str(v) for k, v in mapping.items()})
            self._hashes[key] = (data, exp)
            return len(mapping)

    def expire(self, key: str, ttl: int) -> bool:
        self._check_fail()
        with self._lock:
            exp = time.time() + ttl
            if key in self._kv:
                self._kv[key] = (self._kv[key][0], exp)
                return True
            if key in self._hashes:
                self._hashes[key] = (self._hashes[key][0], exp)
                return True
            return False

    def eval(self, script: str, numkeys: int, *args: Any) -> Any:
        self._check_fail()
        if not self.support_lua:
            raise NotImplementedError("Lua eval disabled on this mock")
        with self._lock:
            self.eval_calls += 1
            if "HMGET" in script:
                key = str(args[0])
                capacity = float(args[1])
                refill = float(args[2])
                now = float(args[3])
                ttl = int(args[4])
                self._purge_if_expired(key)
                h_entry = self._hashes.get(key)
                if h_entry is None or "tokens" not in h_entry[0] or "ts" not in h_entry[0]:
                    tokens = capacity
                    last = now
                else:
                    tokens = float(h_entry[0]["tokens"])
                    last = float(h_entry[0]["ts"])
                    elapsed = max(0.0, now - last)
                    tokens = min(capacity, tokens + elapsed * refill)
                if tokens >= 1.0:
                    tokens -= 1.0
                    allowed = 1
                    retry_after = 0.0
                else:
                    allowed = 0
                    retry_after = max(1.0, (1.0 - tokens) / max(0.01, refill))
                self._hashes[key] = ({"tokens": str(tokens), "ts": str(now)}, time.time() + ttl)
                return [allowed, str(retry_after)]
            if "DEL" in script:
                key = str(args[0])
                token = str(args[1])
                self._purge_if_expired(key)
                entry = self._kv.get(key)
                if entry is not None and entry[0] == token:
                    self._kv.pop(key, None)
                    return 1
                return 0
            raise NotImplementedError(f"Unsupported Lua script in FakeRedis: {script[:40]}")


def _make_sample_jpeg_b64(seed_color: Tuple[int, int, int] = (240, 240, 240)) -> str:
    img = Image.new("RGB", (80, 40), color=seed_color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


# ── 1. Middleware: GZip Compression, Cache-Control, ETag & X-Process-Time-Ms ──
def test_api_gzip_compresses_large_json_and_skips_audio_and_sse():
    client = TestClient(app)

    # Large JSON endpoint (/api/voices) compresses via GZipMiddleware(minimum_size=800, compresslevel=5)
    r_voices = client.get("/api/voices", headers={"Accept-Encoding": "gzip"})
    assert r_voices.status_code == 200
    assert r_voices.headers.get("content-encoding") == "gzip"
    assert len(r_voices.json()) >= 10
    assert "x-process-time-ms" in r_voices.headers
    assert float(r_voices.headers["x-process-time-ms"]) >= 0.0

    # Large admin telemetry JSON compresses AND carries Cache-Control: no-store
    r_stats = client.get(
        "/api/admin/server-stats",
        headers={"X-Admin-Email": "ananiadevsurashvili@gmail.com", "Accept-Encoding": "gzip"},
    )
    assert r_stats.status_code == 200
    assert r_stats.headers.get("content-encoding") == "gzip"
    assert r_stats.headers.get("cache-control") == "no-store"
    assert "x-process-time-ms" in r_stats.headers

    # Audio MP3 endpoint (/api/tts) MUST NOT be gzipped and returns valid audio bytes
    fake_mp3 = b"ID3\x03\x00" + (b"\xff\xfb\x90\x00" * 400)  # > 1600 bytes to prove GZip deliberately skipped
    with patch("app.main.synthesize_single_speech", new=AsyncMock(return_value=fake_mp3)):
        r_tts = client.post(
            "/api/tts",
            json={"text": "Hello world", "lang": "en"},
            headers={"Accept-Encoding": "gzip"},
        )
    assert r_tts.status_code == 200
    assert r_tts.headers.get("content-encoding") is None
    assert r_tts.headers.get("content-type", "").startswith("audio/mpeg")
    assert r_tts.content == fake_mp3
    assert "max-age=604800" in r_tts.headers.get("cache-control", "")
    assert "etag" in r_tts.headers
    assert "x-process-time-ms" in r_tts.headers

    # Policy check: SSE & audio & zip & Range are always skipped by APIGZipMiddleware
    pol = main_mod.APIGZipMiddleware._should_compress_api
    assert pol({"path": "/api/voices", "headers": []}) is True
    assert pol({"path": "/api/admin/server-stats", "headers": []}) is True
    assert pol({"path": "/api/book/glossary", "headers": []}) is True
    assert pol({"path": "/api/tts", "headers": []}) is False
    assert pol({"path": "/api/audio/book1/ch1.mp3", "headers": []}) is False
    assert pol({"path": "/api/audio/preview/sample.mp3", "headers": []}) is False
    assert pol({"path": "/api/progress/book1", "headers": []}) is False
    assert pol({"path": "/api/book/recap/stream", "headers": []}) is False
    assert pol({"path": "/api/download/zip/book1", "headers": []}) is False
    assert pol({"path": "/api/voices", "headers": [(b"range", b"bytes=0-100")]}) is False


def test_cache_control_etag_304_and_preview_audio_headers(tmp_path, monkeypatch):
    client = TestClient(app)

    # 1. /api/voices ETag + Cache-Control + 304 Not Modified
    v1 = client.get("/api/voices")
    assert v1.status_code == 200
    assert "public" in v1.headers.get("cache-control", "")
    assert "max-age=3600" in v1.headers.get("cache-control", "")
    etag = v1.headers.get("etag")
    assert etag
    v2 = client.get("/api/voices", headers={"If-None-Match": etag})
    assert v2.status_code == 304

    # 2. GET /api/tts ETag + Cache-Control: public, max-age=604800 + 304
    fake_mp3 = b"ID3\x03\x00" + (b"\xaa\xbb" * 100)
    with patch("app.main.synthesize_single_speech", new=AsyncMock(return_value=fake_mp3)):
        t1 = client.get("/api/tts", params={"text": "Testing ETag", "lang": "en"})
        assert t1.status_code == 200
        assert t1.headers.get("cache-control") == "public, max-age=604800"
        t_etag = t1.headers["etag"]
        t2 = client.get("/api/tts", params={"text": "Testing ETag", "lang": "en"}, headers={"If-None-Match": t_etag})
        assert t2.status_code == 304

    # 3. /api/audio/preview/* serves FileResponse with Cache-Control: public, max-age=604800 & no gzip
    preview_file = tmp_path / "voice_demo_test.mp3"
    preview_file.write_bytes(b"ID3" + (b"\x11\x22" * 600))
    monkeypatch.setattr(main_mod, "PREVIEW_DIR", tmp_path)
    p_resp = client.get("/api/audio/preview/voice_demo_test.mp3", headers={"Accept-Encoding": "gzip"})
    assert p_resp.status_code == 200
    assert p_resp.headers.get("content-encoding") is None
    assert p_resp.headers.get("cache-control") == "public, max-age=604800"
    assert "etag" in p_resp.headers
    assert "x-process-time-ms" in p_resp.headers

    # 4. SSE /api/book/recap/stream still streams cleanly with X-Process-Time-Ms & no gzip
    def fake_stream(*args, **kwargs):
        yield "First chunk. ", "qwen3.5"
        yield "Second chunk.", "qwen3.5"

    with patch("app.ollama_client.ollama_chat_stream", side_effect=fake_stream), \
         patch.object(main_mod, "_pick_server_llm_model", return_value="qwen3.5:4b"):
        r_sse = client.post(
            "/api/book/recap/stream",
            headers={"Accept-Encoding": "gzip"},
            json={
                "title": "SSE Test",
                "excerpt": "A concise book passage for verifying streaming headers without gzip buffering.",
                "language": "en",
                "force_refresh": True,
            },
        )
    assert r_sse.status_code == 200
    assert r_sse.headers.get("content-encoding") is None
    assert "text/event-stream" in r_sse.headers.get("content-type", "")
    assert "x-process-time-ms" in r_sse.headers
    assert "First chunk." in r_sse.text and "Second chunk." in r_sse.text


# ── 2. Distributed Redis Rate Limiter & In-Memory LRU Parity ─────────────────
def test_rate_limiter_redis_lua_hash_and_memory_parity_plus_fail_open(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("TESTING", raising=False)

    # Alias compatibility
    assert rg._RateLimiter is rg.TokenBucketLimiter

    # A. Two separate Uvicorn worker limiters sharing ONE Lua-capable Redis enforce 1 shared quota
    fake_redis_lua = FakeRedis(support_lua=True)
    worker1 = rg.TokenBucketLimiter(max_clients=32, redis_client=fake_redis_lua)
    worker2 = rg.TokenBucketLimiter(max_clients=32, redis_client=fake_redis_lua)

    assert worker1.allow("ocr", "10.0.0.1", capacity=3.0, refill_per_sec=0.5)[0] is True
    assert worker2.allow("ocr", "10.0.0.1", capacity=3.0, refill_per_sec=0.5)[0] is True
    assert worker1.allow("ocr", "10.0.0.1", capacity=3.0, refill_per_sec=0.5)[0] is True
    # 4th call on worker2 MUST be rejected because shared Redis bucket is now empty!
    allowed, retry = worker2.allow("ocr", "10.0.0.1", capacity=3.0, refill_per_sec=0.5)
    assert allowed is False
    assert retry >= 1.0
    assert fake_redis_lua.eval_calls == 4
    # Independent IP still allowed
    assert worker2.allow("ocr", "10.0.0.2", capacity=3.0, refill_per_sec=0.5)[0] is True
    assert worker1.stats()["backend"] == "redis"

    # B. Pure hash-fallback Redis (no Lua eval) exhibits exact same quota parity
    fake_redis_hash = FakeRedis(support_lua=False)
    w_hash_1 = rg.TokenBucketLimiter(max_clients=32, redis_client=fake_redis_hash)
    w_hash_2 = rg.TokenBucketLimiter(max_clients=32, redis_client=fake_redis_hash)
    assert w_hash_1.allow("recap", "192.168.1.9", capacity=2.0, refill_per_sec=0.25)[0] is True
    assert w_hash_2.allow("recap", "192.168.1.9", capacity=2.0, refill_per_sec=0.25)[0] is True
    ok3, retry3 = w_hash_1.allow("recap", "192.168.1.9", capacity=2.0, refill_per_sec=0.25)
    assert ok3 is False and retry3 >= 1.0

    # C. Redis outage seamlessly falls back to bounded in-memory LRU without raising
    broken_redis = FakeRedis(fail_all=True)
    resilient = rg.TokenBucketLimiter(max_clients=16, redis_client=broken_redis)
    assert resilient.allow("translate", "9.9.9.9", capacity=2.0, refill_per_sec=0.2)[0] is True
    assert resilient.allow("translate", "9.9.9.9", capacity=2.0, refill_per_sec=0.2)[0] is True
    ok_mem, retry_mem = resilient.allow("translate", "9.9.9.9", capacity=2.0, refill_per_sec=0.2)
    assert ok_mem is False and retry_mem >= 1.0
    assert resilient.stats()["redis_fallback_total"] == 3

    # D. Bounded LRU table never grows past max_clients
    bounded = rg.TokenBucketLimiter(max_clients=16)
    with patch.object(rg, "get_redis_client", return_value=None):
        for i in range(40):
            bounded.allow("ocr", f"10.1.0.{i}", capacity=5.0, refill_per_sec=1.0)
        assert bounded.stats()["tracked_buckets"] <= 16
        assert bounded.stats()["backend"] == "memory"


# ── 3. Cross-Worker Singleflight + Shared OCR / Recap / Glossary / BookMemory ──
def test_redis_singleflight_coalesces_cross_worker_calls_and_book_memory():
    fake_redis = FakeRedis()
    compute_calls = 0
    call_lock = threading.Lock()

    def slow_work():
        nonlocal compute_calls
        with call_lock:
            compute_calls += 1
        time.sleep(0.12)
        return {"value": "computed-once", "ok": True}

    with patch.object(rg, "get_redis_client", return_value=fake_redis):
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            futs = [
                pool.submit(
                    rg.redis_singleflight_or_run,
                    "ocr",
                    "same-page-hash",
                    slow_work,
                    ttl_sec=86400,
                    poll_interval=0.02,
                )
                for _ in range(5)
            ]
            results = [f.result() for f in futs]

        assert compute_calls == 1, f"Expected 1 cross-worker computation, got {compute_calls}"
        assert all(val["value"] == "computed-once" for val, _ in results)
        assert sum(1 for _, cached in results if cached) == 4
        assert fake_redis.setex_ttls.get("engbot:cache:ocr:same-page-hash") == 86400

        # Book memory cross-worker sync (24h TTL + first-write-wins entity locks)
        saved = rg.set_redis_book_memory(
            "book-42",
            {"entity_locks": {"en:ka": {"Kaelen Thorne": "კელენ თორნი"}}},
            ttl_sec=86400,
        )
        assert saved is True
        assert fake_redis.setex_ttls.get("engbot:btm:book-42") == 86400
        loaded = rg.get_redis_book_memory("book-42")
        assert loaded["entity_locks"]["en:ka"]["Kaelen Thorne"] == "კელენ თორნი"

        merged = rg.merge_redis_book_entity_locks(
            "book-42",
            "en",
            "ka",
            {"Kaelen Thorne": "SHOULD_NOT_OVERWRITE", "Glassweaver": "შუშის მქსოველი"},
        )
        assert merged["Kaelen Thorne"] == "კელენ თორნი"
        assert merged["Glassweaver"] == "შუშის მქსოველი"


def test_cross_worker_redis_cache_hits_for_ocr_recap_and_glossary():
    fake_redis = FakeRedis()
    client = TestClient(app)

    # Clear local caches before simulating Worker #1 -> Worker #2 handoff
    main_mod._OCR_CACHE.clear()
    main_mod._RECAP_CACHE.clear()
    main_mod._GLOSSARY_CACHE.clear()

    with patch.object(rg, "get_redis_client", return_value=fake_redis):
        # 1. /api/ocr: Worker #1 executes OCR -> cached in Redis (24h TTL) -> Worker #2 gets instant hit
        sample_img = _make_sample_jpeg_b64((230, 235, 240))
        ocr_mock = MagicMock(return_value={
            "success": True,
            "text": "The founder built an enduring literary studio.",
            "language": "en",
            "engine": "ollama-vision:qwen3.5",
        })
        with patch.object(main_mod, "transcribe_image_bytes", ocr_mock), \
             patch.object(main_mod, "get_embeddinggemma_engine", None):
            r1 = client.post("/api/ocr", json={"image": sample_img, "lang": "en"})
            assert r1.status_code == 200
            assert r1.json()["text"] == "The founder built an enduring literary studio."
            assert ocr_mock.call_count == 1

            # Simulate Worker #2 (empty local RAM cache, same shared Redis) + even with saturated bulkhead!
            main_mod._OCR_CACHE.clear()
            with patch.object(main_mod.OCR_CPU_BULKHEAD, "acquire", side_effect=AssertionError("Cache hit must bypass OCR bulkhead!")):
                r2 = client.post("/api/ocr", json={"image": sample_img, "lang": "en"})
            assert r2.status_code == 200
            assert r2.json()["text"] == "The founder built an enduring literary studio."
            assert r2.json().get("cached") is True
            assert ocr_mock.call_count == 1

        assert any(k.startswith("engbot:cache:ocr:") and ttl == 86400 for k, ttl in fake_redis.setex_ttls.items())

        # 2. /api/book/recap: Worker #1 computes -> Redis (1h TTL) -> Worker #2 hits Redis with 0 LLM calls
        recap_mock = AsyncMock(return_value=("**Core Recap** — Clear cross-worker cached summary.", "qwen3.5"))
        with patch.object(main_mod, "_run_server_llm_completion", recap_mock):
            recap_req = {
                "title": "Cross-Worker Book",
                "chapter_title": "Chapter One",
                "excerpt": "A single shared Redis cache keeps all four workers fast and consistent under load.",
                "language": "en",
            }
            rc1 = client.post("/api/book/recap", json=recap_req)
            assert rc1.status_code == 200
            assert rc1.json()["cached"] is False
            assert recap_mock.call_count == 1

            # Simulate Worker #2 (empty local _RECAP_CACHE)
            main_mod._RECAP_CACHE.clear()
            rc2 = client.post("/api/book/recap", json=recap_req)
            assert rc2.status_code == 200
            assert rc2.json()["cached"] is True
            assert "cross-worker cached summary" in rc2.json()["recap"]
            assert recap_mock.call_count == 1

        assert any(k.startswith("engbot:cache:recap:") and ttl == 3600 for k, ttl in fake_redis.setex_ttls.items())

        # 3. /api/book/glossary: Worker #1 computes -> Redis (24h TTL) -> Worker #2 hits Redis with 0 compute calls
        glossary_payload = {
            "title": "Foundation",
            "sample_text": "Salvor Hardin met Hari Seldon on Terminus to discuss the Encyclopedists and Terminus reactors.",
            "target_lang": "ka",
        }
        with patch("app.translation_engine.build_book_glossary", return_value={"terms": ["Salvor Hardin", "Terminus"], "glossary": {}}) as mock_gl:
            g1 = client.post("/api/book/glossary", json=glossary_payload)
            assert g1.status_code == 200
            assert "Salvor Hardin" in g1.json()["terms"]
            assert "chapter_context" in g1.json()
            assert mock_gl.call_count == 1

            # Simulate Worker #2 (empty local _GLOSSARY_CACHE)
            main_mod._GLOSSARY_CACHE.clear()
            g2 = client.post("/api/book/glossary", json=glossary_payload)
            assert g2.status_code == 200
            assert g2.json().get("cached") is True
            assert "chapter_context" in g2.json()
            assert mock_gl.call_count == 1

        assert any(k.startswith("engbot:cache:glossary:") and ttl == 86400 for k, ttl in fake_redis.setex_ttls.items())


# ── 4. Bounded Memory Eviction (RAM Leak Prevention on 2.5 GB Avail VM) ──────
def test_bounded_ttl_cache_and_recap_cache_eviction(monkeypatch):
    # A. BoundedTTLCache enforces max_entries LRU and TTL expiry
    cache = rg.BoundedTTLCache(max_entries=3, ttl_seconds=60.0)
    cache.set("a", 1)
    cache.set("b", 2)
    cache.set("c", 3)
    assert cache.get("a") == 1  # promotes 'a' to MRU; 'b' is now LRU
    cache.set("d", 4)
    assert cache.get("b") is None
    assert cache.get("a") == 1
    assert len(cache) == 3

    cache.set("short", "ephemeral", ttl_seconds=0.05)
    time.sleep(0.08)
    assert cache.get("short") is None
    stats = cache.stats()
    assert stats["evictions"] >= 2
    assert stats["max_entries"] == 3

    # B. _RECAP_CACHE proactively sweeps expired TTL entries AND caps at _RECAP_CACHE_MAX
    monkeypatch.setattr(main_mod, "_RECAP_CACHE_MAX", 3)
    monkeypatch.setattr(main_mod, "_RECAP_CACHE_TTL", 10.0)
    main_mod._RECAP_CACHE.clear()
    main_mod._put_recap_cache("stale_1", 100.0, {"recap": "old"})
    main_mod._put_recap_cache("fresh_1", 200.0, {"recap": "f1"})
    main_mod._put_recap_cache("fresh_2", 201.0, {"recap": "f2"})
    main_mod._put_recap_cache("fresh_3", 202.0, {"recap": "f3"})
    # stale_1 expired (200 - 100 >= 10), so all 3 fresh keys remain within max=3
    assert "stale_1" not in main_mod._RECAP_CACHE
    assert len(main_mod._RECAP_CACHE) == 3
    main_mod._put_recap_cache("fresh_4", 203.0, {"recap": "f4"})
    assert len(main_mod._RECAP_CACHE) == 3
    assert "fresh_1" not in main_mod._RECAP_CACHE


# ── 5. Non-Blocking Concurrent /api/health Under Heavy Simulated Work ────────
def test_non_blocking_concurrent_health_under_heavy_work():
    async def _run_concurrency_probe():
        def slow_blocking_translate(*args, **kwargs):
            time.sleep(0.35)
            return {"success": True, "translated": "ტესტი.", "engine": "mock-slow"}

        transport = httpx.ASGITransport(app=app)
        with patch.object(main_mod, "translate_text", side_effect=slow_blocking_translate):
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
                heavy_tasks = [
                    asyncio.create_task(
                        ac.post(
                            "/api/server-translate",
                            json={"text": f"Heavy blocking sentence {i}.", "source_lang": "en", "target_lang": "ka"},
                        )
                    )
                    for i in range(4)
                ]
                await asyncio.sleep(0.03)  # let heavy tasks enter worker threads

                t0 = time.perf_counter()
                health_responses = await asyncio.gather(*[ac.get("/api/health") for _ in range(8)])
                health_elapsed_ms = (time.perf_counter() - t0) * 1000.0

                heavy_responses = await asyncio.gather(*heavy_tasks)

        assert all(r.status_code == 200 for r in heavy_responses)
        assert all(r.status_code == 200 for r in health_responses)
        # All 8 /api/health probes must finish WELL below the 350ms blocking sleep!
        assert health_elapsed_ms < 220.0, f"Event loop blocked! 8 concurrent /api/health took {health_elapsed_ms:.1f}ms"

        h = health_responses[0].json()
        # Backward-compatible keys
        assert h["status"] == "ok"
        assert "pid" in h and "cpu_count" in h and "redis_connected" in h
        for bh_name in ("local_llm", "ocr_cpu", "ffmpeg", "cloud_api"):
            assert bh_name in h["bulkheads"]
            assert "saturated" in h["bulkheads"][bh_name]
        assert "hit_rate_pct" in h["translation_cache"]
        assert "backend" in h["rate_limiter"]
        # New observability sections
        assert "redis" in h and "connected" in h["redis"]
        assert "caches" in h and {"translation", "recap", "ocr", "glossary"} <= set(h["caches"].keys())
        assert "event_loop" in h and "lag_ms" in h["event_loop"] and "total_requests" in h["event_loop"]

    asyncio.run(_run_concurrency_probe())


# ── 6. Ollama Probe Caching (5s TTL + Lock) & Clean Stream Cancellation ──────
def test_ollama_probe_caching_prevents_stampede_and_stream_cancellation(monkeypatch):
    oc.invalidate_ollama_probe_caches()
    http_calls = {"ps": 0, "tags": 0}
    call_lock = threading.Lock()

    def fake_get(url, timeout=None):
        time.sleep(0.05)
        with call_lock:
            if url.endswith("/api/ps"):
                http_calls["ps"] += 1
                resp = MagicMock(status_code=200)
                resp.json.return_value = {"models": [{"name": "qwen3.5:4b"}]}
                return resp
            if url.endswith("/api/tags"):
                http_calls["tags"] += 1
                resp = MagicMock(status_code=200)
                resp.json.return_value = {"models": [{"name": "qwen3.5:4b"}, {"name": "kona2-small-3.8B:latest"}]}
                return resp
        raise AssertionError(f"Unexpected URL: {url}")

    fake_client = MagicMock()
    fake_client.get.side_effect = fake_get

    with patch.object(oc, "get_sync_http_client", return_value=fake_client):
        # 12 concurrent callers hit cold cache -> thundering-herd lock ensures ONLY 1 HTTP call each!
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            ps_futs = [pool.submit(oc.get_loaded_ollama_models, 5.0) for _ in range(12)]
            tags_futs = [pool.submit(oc.get_installed_ollama_models, 5.0) for _ in range(12)]
            ps_results = [f.result() for f in ps_futs]
            tags_results = [f.result() for f in tags_futs]

        assert http_calls["ps"] == 1, f"Expected 1 /api/ps probe under 12-thread stampede, got {http_calls['ps']}"
        assert http_calls["tags"] == 1, f"Expected 1 /api/tags probe under 12-thread stampede, got {http_calls['tags']}"
        assert all("qwen3.5:4b" in s for s in ps_results)
        assert all("kona2-small-3.8B:latest" in s for s in tags_results)

        # check_ollama_health reuses cached probes (0 extra HTTP calls)
        health1 = oc.check_ollama_health(ttl_sec=5.0)
        health2 = oc.check_ollama_health(ttl_sec=5.0)
        assert health1["reachable"] is True
        assert health2["cached"] is True
        assert http_calls["ps"] == 1 and http_calls["tags"] == 1

        # select_local_model with explicit env skips probes completely
        monkeypatch.setenv("ENGBOT_EN_LLM_MODEL", "custom-fast-en:4b")
        oc.invalidate_ollama_probe_caches()
        assert oc.select_local_model(language="en") == "custom-fast-en:4b"
        assert http_calls["ps"] == 1 and http_calls["tags"] == 1
        monkeypatch.delenv("ENGBOT_EN_LLM_MODEL", raising=False)

    # Stream cancellation aborts cleanly and releases LOCAL_LLM_BULKHEAD immediately
    cancel_ev = threading.Event()

    class FakeStreamResp:
        status_code = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def iter_lines(self):
            yield json.dumps({"message": {"content": "chunk-1"}})
            cancel_ev.set()
            yield json.dumps({"message": {"content": "chunk-2-must-not-emit"}})
            yield json.dumps({"message": {"content": "chunk-3-must-not-emit"}, "done": True})

    stream_client = MagicMock()
    stream_client.stream.return_value = FakeStreamResp()
    with patch.object(oc, "get_sync_http_client", return_value=stream_client):
        emitted = list(
            oc.ollama_chat_stream(
                [{"role": "user", "content": "Summarize"}],
                model="qwen3.5:4b",
                cancel_event=cancel_ev,
            )
        )
    assert emitted == [("chunk-1", "qwen3.5")]
    assert rg.LOCAL_LLM_BULKHEAD.stats()["active"] == 0


# ── 7. Graceful Bulkhead Backpressure (503 Retry-After & Smart Fallback) ─────
def test_graceful_bulkhead_backpressure_503_retry_after_and_cloud_fast_path(monkeypatch):
    client = TestClient(app)
    main_mod._OCR_CACHE.clear()
    monkeypatch.setattr(main_mod, "_OCR_BULKHEAD_WAIT_SEC", 0.05)
    monkeypatch.setattr(main_mod, "_FFMPEG_BULKHEAD_WAIT_SEC", 0.05)

    # Create a tiny saturated OCR bulkhead (limit=1, held by background thread)
    busy_ocr = rg._Bulkhead("test_ocr_busy", limit=1)
    entered = threading.Event()
    release = threading.Event()

    def hold(bh):
        with bh.acquire(timeout=1.0) as ok:
            assert ok
            entered.set()
            release.wait(timeout=3.0)

    t_ocr = threading.Thread(target=hold, args=(busy_ocr,))
    t_ocr.start()
    assert entered.wait(timeout=1.0)

    shed_before = rg.RUNTIME_METRICS.stats()["shed_503_total"]
    try:
        monkeypatch.setattr(main_mod, "OCR_CPU_BULKHEAD", busy_ocr)
        sample_img = _make_sample_jpeg_b64((200, 210, 220))

        # 1. /api/ocr fast-fails with 503 + Retry-After when OCR bulkhead saturated
        r_ocr = client.post("/api/ocr", json={"image": sample_img, "lang": "en"})
        assert r_ocr.status_code == 503
        assert r_ocr.headers.get("retry-after") == "3"
        assert r_ocr.json()["engine"] == "busy"

        # 2. /api/server-burst-fuse fast-fails with 503 + Retry-After
        r_fuse = client.post("/api/server-burst-fuse", json={"frames": [sample_img]})
        assert r_fuse.status_code == 503
        assert r_fuse.headers.get("retry-after") == "3"

        # 3. /api/parse-page WITH raw_text degrades gracefully to busy-fallback retaining raw_text
        r_pp_fb = client.post(
            "/api/parse-page",
            json={"image": sample_img, "raw_text": "Existing PDF text", "force_engine": "server_vision"},
        )
        assert r_pp_fb.status_code == 200
        assert r_pp_fb.json()["engine"] == "busy-fallback"
        assert r_pp_fb.json()["text"] == "Existing PDF text"

        # 4. /api/parse-page WITHOUT raw_text fast-fails cleanly with 503 + Retry-After
        r_pp_503 = client.post("/api/parse-page", json={"image": sample_img, "force_engine": "server_vision"})
        assert r_pp_503.status_code == 503
        assert r_pp_503.headers.get("retry-after") == "3"

        assert rg.RUNTIME_METRICS.stats()["shed_503_total"] >= shed_before + 3
    finally:
        release.set()
        t_ocr.join(timeout=2.0)

    # 5. FFMPEG_BULKHEAD saturation: local /api/transcribe returns 503 Retry-After,
    #    while cloud /api/transcribe (with api_key) succeeds on the cloud fast-path!
    busy_ff = rg._Bulkhead("test_ffmpeg_busy", limit=1)
    entered_ff = threading.Event()
    release_ff = threading.Event()

    def hold_ff():
        with busy_ff.acquire(timeout=1.0) as ok:
            assert ok
            entered_ff.set()
            release_ff.wait(timeout=3.0)

    t_ff = threading.Thread(target=hold_ff)
    t_ff.start()
    assert entered_ff.wait(timeout=1.0)
    try:
        monkeypatch.setattr(main_mod, "FFMPEG_BULKHEAD", busy_ff)
        b64_audio = base64.b64encode(b"RIFF\x00\x00\x00\x00WAVEfmt ").decode("ascii")

        # Local (no api_key) -> 503 + Retry-After
        r_tr_local = client.post("/api/transcribe", json={"audio_base64": b64_audio, "language": "en"})
        assert r_tr_local.status_code == 503
        assert r_tr_local.headers.get("retry-after") == "3"

        # Cloud fast-path (api_key provided) -> bypasses saturated FFMPEG_BULKHEAD cleanly!
        with patch.object(
            main_mod,
            "transcribe_audio_bytes",
            return_value={"success": True, "text": "Cloud transcribed line.", "language": "en", "engine": "gemini-2.5-flash"},
        ):
            r_tr_cloud = client.post(
                "/api/transcribe",
                json={"audio_base64": b64_audio, "language": "en", "api_key": "fake-cloud-key"},
            )
        assert r_tr_cloud.status_code == 200
        assert r_tr_cloud.json()["text"] == "Cloud transcribed line."
    finally:
        release_ff.set()
        t_ff.join(timeout=2.0)


def test_async_singleflight_upload_503_failed_ocr_not_cached_and_loop_monitor(monkeypatch):
    # 1. TESTING=1 guarantees get_redis_client() stays disabled cleanly
    assert rg.is_testing_env() is True
    assert rg.get_redis_client() is None

    # 2. async_redis_singleflight_or_run coalesces concurrent coroutines over FakeRedis
    async def _run_async_sf():
        fake_redis = FakeRedis()
        calls = 0

        async def slow_coro():
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.08)
            return {"recap": "Shared async recap", "ok": True}

        with patch.object(rg, "get_redis_client", return_value=fake_redis):
            results = await asyncio.gather(
                *[
                    rg.async_redis_singleflight_or_run(
                        "recap",
                        "async-key-1",
                        slow_coro,
                        ttl_sec=3600,
                        poll_interval=0.015,
                    )
                    for _ in range(5)
                ]
            )
        assert calls == 1, f"Expected 1 async singleflight execution, got {calls}"
        assert all(val["recap"] == "Shared async recap" for val, _ in results)
        assert sum(1 for _, cached in results if cached) == 4

        # 3. Event-loop monitor records samples and cancels cleanly with zero leaked tasks
        before_samples = rg.RUNTIME_METRICS.stats()["samples"]
        task = await rg.start_event_loop_monitor(interval_sec=0.1)
        assert task is not None and not task.done()
        await asyncio.sleep(0.16)
        await rg.stop_event_loop_monitor()
        assert task.done()
        assert rg.RUNTIME_METRICS.stats()["samples"] > before_samples

    asyncio.run(_run_async_sf())

    # 4. Failed OCR MUST NEVER be cached in Redis or local _OCR_CACHE
    client = TestClient(app)
    fake_redis = FakeRedis()
    main_mod._OCR_CACHE.clear()
    sample_img = _make_sample_jpeg_b64((180, 185, 190))
    fail_mock = MagicMock(return_value={"success": False, "text": "", "language": "en", "engine": "failed"})
    with patch.object(rg, "get_redis_client", return_value=fake_redis), \
         patch.object(main_mod, "transcribe_image_bytes", fail_mock):
        rf1 = client.post("/api/ocr", json={"image": sample_img, "lang": "en"})
        rf2 = client.post("/api/ocr", json={"image": sample_img, "lang": "en"})
    assert rf1.status_code == 400 and rf2.status_code == 400
    assert fail_mock.call_count == 2, "Failed OCR responses must never be cached"
    assert len(main_mod._OCR_CACHE) == 0

    # 5. /api/upload fast-fails with 503 + Retry-After: 5 when OCR_CPU_BULKHEAD is saturated
    busy_pdf = rg._Bulkhead("test_pdf_busy", limit=1)
    entered = threading.Event()
    release = threading.Event()

    def hold_pdf():
        with busy_pdf.acquire(timeout=1.0) as ok:
            assert ok
            entered.set()
            release.wait(timeout=3.0)

    t = threading.Thread(target=hold_pdf)
    t.start()
    assert entered.wait(timeout=1.0)
    try:
        monkeypatch.setattr(main_mod, "OCR_CPU_BULKHEAD", busy_pdf)
        monkeypatch.setattr(main_mod, "_OCR_BULKHEAD_WAIT_SEC", 0.05)
        # Patch acquire timeout wait so upload test finishes fast
        orig_acquire = busy_pdf.acquire
        monkeypatch.setattr(busy_pdf, "acquire", lambda timeout=None: orig_acquire(timeout=0.05))
        r_up = client.post(
            "/api/upload",
            files={"file": ("sample_busy.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")},
        )
        assert r_up.status_code == 503
        assert r_up.headers.get("retry-after") == "5"
    finally:
        release.set()
        t.join(timeout=2.0)

    # 6. Verify real GZip compression ratio on /api/voices & /api/public/train/guide
    raw_guide = client.get("/api/public/train/guide", headers={"Accept-Encoding": "identity"})
    gz_guide = client.get("/api/public/train/guide", headers={"Accept-Encoding": "gzip"})
    assert raw_guide.status_code == 200 and gz_guide.status_code == 200
    assert gz_guide.headers.get("content-encoding") == "gzip"
    assert "max-age=3600" in gz_guide.headers.get("cache-control", "")
    assert int(gz_guide.headers["content-length"]) < len(raw_guide.content) * 0.5

