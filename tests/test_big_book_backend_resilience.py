# -*- coding: utf-8 -*-
"""
Big-Book Backend Translation Resilience & Quota-Guard Test Suite.

Covers all production failure modes confirmed on Oracle VM during 100+ chapter big-book runs:
1. Per-(hashed_api_key, model) Gemini Quota & 503 Circuit Breaker:
   - 429 RESOURCE_EXHAUSTED daily quota (`PerDay` / `retryDelay >= 300s`) -> min(retry_delay, 3600s)
   - 429 RPM burst (`retryDelay < 300s`) -> clamp(retry_delay, 15s, 90s)
   - 503 UNAVAILABLE -> 20s cooldown
   - Immediately skips BOTH `translate_with_gemini()` and `audit_with_final_checker()` (and avoids
     redundant thinking_config / REST retries) while allowing different API keys or models through.
   - Cross-worker Redis propagation + `/api/settings/ai-status` additive status + `/api/ai` failover.
2. Distributed Google Translate Pacer (<= 3.5 req/sec globally) & 429 Cooldown:
   - Atomic Redis Lua & local-lock slot spacing prevents bursting > 5 req/sec across 4 workers.
   - Skipped in TESTING=1 unless explicitly enforced (`force=True`).
   - `translate_with_google()` opens 4-8s jittered `GOOGLE_TRANSLATE_COOLDOWN`, retries ONCE cleanly
     after brief backoff, suppresses Tier 2 cascade on 429, skips during cooldown, and recovers cleanly.
3. Big-Book Safe Concurrency, Isolated Rate-Limit Buckets & Hard Timeouts:
   - Exhausting `/api/server-translate` (`translate` scope) returns 429 + Retry-After + CORS and
     NEVER blocks `/api/health`, `/api/voices`, `/api/settings/ai-status`, `/api/book/{id}`, or `/api/tts`.
   - Saturating `TRANSLATE_BULKHEAD` or hitting hard timeouts returns 503 + Retry-After + CORS +
     structured `engine_status` without starving default `asyncio.to_thread` book-load endpoints.
   - `/api/book/glossary` hard timeout degrades cleanly to fast deterministic fallback.
   - `/api/server-translate` emits additive `engine_status` (`degraded_fallback`, `gemini_cooldown_sec`,
     `google_cooldown_sec`, `quota_exhausted_engines`, `retry_after_sec`) when upstream hits 429.
4. Degraded fallback cache-poison guard (`v16ctx:`) stays 100% intact under Gemini + Google 429s.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import os
import threading
import time
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import AsyncMock, patch

os.environ.setdefault("TESTING", "1")

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main_mod
import app.runtime_guard as rg
import app.translation_engine as te
from app.main import app


TRUSTED_ORIGIN = "https://devsura3939.github.io"
ORIGIN_HEADERS = {"Origin": TRUSTED_ORIGIN}


class _FakeRedisResilience:
    """Thread-safe FakeRedis supporting GET/SET/SETEX/DELETE/HSET/HMGET/EXPIRE and Lua EVAL."""

    def __init__(self, *, support_lua: bool = True):
        self._lock = threading.Lock()
        self._kv: Dict[str, Tuple[str, Optional[float]]] = {}
        self._hashes: Dict[str, Tuple[Dict[str, str], Optional[float]]] = {}
        self.support_lua = support_lua
        self.eval_calls = 0

    def _purge(self, key: str) -> None:
        now = time.time()
        e = self._kv.get(key)
        if e is not None and e[1] is not None and e[1] <= now:
            self._kv.pop(key, None)
        he = self._hashes.get(key)
        if he is not None and he[1] is not None and he[1] <= now:
            self._hashes.pop(key, None)

    def get(self, key: str) -> Optional[str]:
        with self._lock:
            self._purge(key)
            e = self._kv.get(key)
            return e[0] if e is not None else None

    def set(self, key: str, value: str, nx: bool = False, ex: Optional[int] = None) -> bool:
        with self._lock:
            self._purge(key)
            if nx and key in self._kv:
                return False
            exp = (time.time() + ex) if ex else None
            self._kv[key] = (str(value), exp)
            return True

    def setex(self, key: str, ttl: int, value: str) -> bool:
        with self._lock:
            self._kv[key] = (str(value), time.time() + int(ttl))
            return True

    def delete(self, key: str) -> int:
        with self._lock:
            existed = key in self._kv or key in self._hashes
            self._kv.pop(key, None)
            self._hashes.pop(key, None)
            return 1 if existed else 0

    def keys(self) -> List[str]:
        with self._lock:
            return list(self._kv.keys())

    def values(self) -> List[str]:
        with self._lock:
            return [v for v, _ in self._kv.values()]

    def eval(self, script: str, numkeys: int, *args: Any) -> Any:
        if not self.support_lua:
            raise NotImplementedError("Lua eval disabled")
        with self._lock:
            self.eval_calls += 1
            if "floor_ts" in script:
                key = str(args[0])
                now = float(args[1])
                floor_ts = float(args[2])
                interval = float(args[3])
                max_wait = float(args[4])
                ttl = int(args[5])
                self._purge(key)
                e = self._kv.get(key)
                next_ts = float(e[0]) if e is not None else 0.0
                if next_ts < floor_ts:
                    next_ts = floor_ts
                wait_s = max(0.0, next_ts - now)
                if wait_s > max_wait:
                    return [0, str(wait_s)]
                self._kv[key] = (str(next_ts + interval), time.time() + ttl)
                return [1, str(wait_s)]
            raise NotImplementedError("Unsupported script")


@pytest.fixture(autouse=True)
def _clean_breakers_and_caches():
    rg.GEMINI_CIRCUIT_BREAKER.reset()
    rg.reset_google_translate_pacer()
    rg.TRANSLATION_CACHE.clear()
    yield
    rg.GEMINI_CIRCUIT_BREAKER.reset()
    rg.reset_google_translate_pacer()
    rg.TRANSLATION_CACHE.clear()


# ── 1. Gemini Per-(Key, Model) Quota & 503 Circuit Breaker ───────────────────


def test_gemini_error_classification_daily_rpm_503_and_non_quota():
    # Exact Oracle VM production daily-quota error format
    daily_err = Exception(
        "429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota', "
        "'status': 'RESOURCE_EXHAUSTED', 'details': [{'violations': "
        "[{'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'}]}, {'retryDelay': '28535s'}]}}"
    )
    info_daily = rg.classify_gemini_failure(daily_err)
    assert info_daily is not None
    assert info_daily["status_code"] == 429
    assert info_daily["reason"] == "daily_quota_429"
    assert info_daily["is_daily"] is True
    assert info_daily["cooldown_sec"] == 3600.0  # min(28535, 3600)

    # Daily quota with moderate retryDelay (600s) stays at min(600, 3600) = 600s
    info_daily_600 = rg.classify_gemini_failure(Exception("429 RESOURCE_EXHAUSTED PerDay retryDelay: 600s"))
    assert info_daily_600 is not None
    assert info_daily_600["cooldown_sec"] == 600.0

    # Daily quota without retryDelay defaults to 1800s (30 min)
    info_daily_nodelay = rg.classify_gemini_failure(Exception("429 RESOURCE_EXHAUSTED GenerateRequestsPerDay"))
    assert info_daily_nodelay is not None
    assert info_daily_nodelay["cooldown_sec"] == 1800.0

    # RPM burst clamping: 8s -> 15s, 45s -> 45s, 180s -> 90s, none -> 30s
    assert rg.classify_gemini_failure(Exception("429 RESOURCE_EXHAUSTED retryDelay: 8s"))["cooldown_sec"] == 15.0
    assert rg.classify_gemini_failure(Exception("429 RESOURCE_EXHAUSTED retryDelay: 45s"))["cooldown_sec"] == 45.0
    assert rg.classify_gemini_failure(Exception("429 RESOURCE_EXHAUSTED retryDelay: 180s"))["cooldown_sec"] == 90.0
    rpm_default = rg.classify_gemini_failure(Exception("429 RESOURCE_EXHAUSTED GenerateRequestsPerMinute"))
    assert rpm_default["reason"] == "rpm_quota_429"
    assert rpm_default["cooldown_sec"] == 30.0

    # 503 UNAVAILABLE (high demand) -> brief 20s circuit
    info_503 = rg.classify_gemini_failure(Exception("503 UNAVAILABLE: This model is currently experiencing high demand."))
    assert info_503 is not None
    assert info_503["status_code"] == 503
    assert info_503["reason"] == "service_unavailable_503"
    assert info_503["cooldown_sec"] == 20.0

    # Non-quota errors (e.g. 400 bad argument) MUST NOT trip the circuit breaker
    assert rg.classify_gemini_failure(Exception("400 INVALID_ARGUMENT: thinking_config not supported")) is None
    assert rg.classify_gemini_failure(TimeoutError("socket read timeout")) is None


def test_gemini_circuit_breaker_skips_direct_and_checker_and_isolates_key_and_model():
    sdk_calls: List[Tuple[str, str]] = []
    rest_calls: List[str] = []

    def _fake_client(api_key: str, http_options=None):
        def _gen(model: str, contents: str, config=None):
            sdk_calls.append((api_key, model))
            if api_key == "key-exhausted" and model == "gemini-2.5-flash":
                raise RuntimeError(
                    "429 RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel-FreeTier retryDelay: 28535s"
                )
            return SimpleNamespace(
                text="მოგზაურმა ჩრდილოეთისკენ გააგრძელა გზა.",
                candidates=[SimpleNamespace(finish_reason="STOP")],
            )
        return SimpleNamespace(models=SimpleNamespace(generate_content=_gen))

    def _fake_post(url: str, **kwargs):
        rest_calls.append(url)
        return SimpleNamespace(status_code=500, text="should not be called", headers={})

    fake_genai = SimpleNamespace(Client=_fake_client)
    google_resp = SimpleNamespace(
        status_code=200,
        json=lambda: [[["მოგზაურმა ჩრდილოეთისკენ გააგრძელა გზა."]]],
    )

    with patch.object(te, "genai", fake_genai), \
         patch.object(te, "_http_post", side_effect=_fake_post), \
         patch.object(te, "_http_get", return_value=google_resp), \
         patch.object(te, "GoogleTranslator", None), \
         patch.object(te, "translate_with_kona", return_value=None), \
         patch.object(te, "load_active_pack", None), \
         patch("app.nllb_translator.is_nllb_available", return_value=False):
        # Chunk 1 with exhausted key + flash: hits 429 ONCE on SDK, ZERO retries, ZERO REST calls,
        # ZERO checker Gemini calls, falls back cleanly to Google Translate!
        res1 = te.translate_text(
            "The traveler continued his journey toward the north.",
            source_lang="en",
            target_lang="ka",
            api_key="key-exhausted",
            request_context={"gemini_model": "gemini-2.5-flash"},
        )
        assert res1["success"] is True
        assert res1["engine"] == "server_neural_google"
        assert len(sdk_calls) == 1
        assert len(rest_calls) == 0
        assert rg.GEMINI_CIRCUIT_BREAKER.is_open("key-exhausted", "gemini-2.5-flash") is True
        assert rg.GEMINI_CIRCUIT_BREAKER.remaining_seconds("key-exhausted", "gemini-2.5-flash") > 3500.0
        assert res1["engine_status"]["gemini_cooldown_sec"] > 3500.0
        assert "gemini" in res1["quota_exhausted_engines"]
        assert res1["degraded_fallback"] is True

        # Subsequent 5 chunks with SAME key + model make ZERO Gemini calls (direct OR checker)!
        for i in range(5):
            res_n = te.translate_text(
                f"Chapter {i + 2}: The traveler continued his journey toward the north.",
                source_lang="en",
                target_lang="ka",
                api_key="key-exhausted",
                request_context={"gemini_model": "gemini-2.5-flash"},
            )
            assert res_n["success"] is True
            assert res_n["engine"] == "server_neural_google"
        assert len(sdk_calls) == 1, f"Expected 1 total Gemini call, got {sdk_calls}"
        assert len(rest_calls) == 0

        # Direct call to audit_with_final_checker with exhausted key+model skips Gemini in <1ms!
        t0 = time.perf_counter()
        audit_res = te.audit_with_final_checker(
            source_text="The traveler continued his journey toward the north.",
            draft_text="მოგზაურმა ჩრდილოეთისკენ გააგრძელა გზა.",
            src="en",
            tgt="ka",
            api_key="key-exhausted",
            gemini_model="gemini-2.5-flash",
        )
        assert audit_res is None
        assert (time.perf_counter() - t0) < 0.1
        assert len(sdk_calls) == 1
        assert len(rest_calls) == 0

        # Different model on SAME key IS allowed through and succeeds!
        res_pro = te.translate_text(
            "The traveler continued his journey toward the north.",
            source_lang="en",
            target_lang="ka",
            api_key="key-exhausted",
            request_context={"gemini_model": "gemini-2.5-pro"},
        )
        assert res_pro["success"] is True
        assert res_pro["engine"].startswith("gemini-2.5-pro")
        assert sdk_calls[-1] == ("key-exhausted", "gemini-2.5-pro")

        # Different API key on SAME model IS allowed through and succeeds!
        res_other_key = te.translate_text(
            "The traveler continued his journey toward the north.",
            source_lang="en",
            target_lang="ka",
            api_key="key-healthy-backup",
            request_context={"gemini_model": "gemini-2.5-flash"},
        )
        assert res_other_key["success"] is True
        assert res_other_key["engine"].startswith("gemini-2.5-flash")
        assert sdk_calls[-1] == ("key-healthy-backup", "gemini-2.5-flash")


def test_gemini_circuit_breaker_503_and_cross_worker_redis_sync_hides_raw_key():
    fake_redis = _FakeRedisResilience(support_lua=True)
    worker1 = rg.GeminiCircuitBreaker(redis_client=fake_redis)
    worker2 = rg.GeminiCircuitBreaker(redis_client=fake_redis)

    secret_key = "AIzaSy-SUPER-SECRET-PRODUCTION-KEY-999"
    tripped = worker1.record_failure(
        secret_key,
        "gemini-2.5-flash",
        status_code=503,
        response_text="UNAVAILABLE: model overloaded due to high demand",
    )
    assert tripped is not None
    assert tripped["reason"] == "service_unavailable_503"
    assert tripped["cooldown_sec"] == 20.0

    # Worker 2 immediately sees the open circuit via Redis!
    assert worker2.is_open(secret_key, "gemini-2.5-flash") is True
    assert 15.0 <= worker2.remaining_seconds(secret_key, "gemini-2.5-flash") <= 20.0
    assert worker2.is_open(secret_key, "gemini-2.5-pro") is False
    assert worker2.is_open("other-key", "gemini-2.5-flash") is False

    # Raw API key MUST NEVER appear in Redis keys or serialized values!
    for k in fake_redis.keys():
        assert secret_key not in k
    for v in fake_redis.values():
        assert secret_key not in v

    # Reset clears both local RAM and Redis
    worker1.reset(api_key=secret_key, model="gemini-2.5-flash")
    assert worker1.is_open(secret_key, "gemini-2.5-flash") is False
    # Fresh worker3 sees reset cleanly from Redis
    worker3 = rg.GeminiCircuitBreaker(redis_client=fake_redis)
    assert worker3.is_open(secret_key, "gemini-2.5-flash") is False


def test_ai_status_exposes_gemini_circuit_and_google_pacer_and_server_llm_respects_breaker(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-status-key-123")
    rg.GEMINI_CIRCUIT_BREAKER.record_failure(
        "test-status-key-123",
        "gemini-2.5-flash",
        error=RuntimeError("429 RESOURCE_EXHAUSTED PerDay retryDelay: 7200s"),
    )

    client = TestClient(app)
    r = client.get("/api/settings/ai-status")
    assert r.status_code == 200
    data = r.json()
    # All existing required keys preserved
    assert data["gemini_configured"] is True
    assert data["gemini_model"] == "gemini-2.5-flash"
    assert "kona_circuit" in data
    assert "engines" in data
    # Additive circuit & pacer status present
    assert data["gemini_circuit"]["open"] is True
    assert data["gemini_circuit"]["reason"] == "daily_quota_429"
    assert data["gemini_circuit"]["remaining_seconds"] > 3500.0
    assert data["google_translate_pacer"]["max_rps"] <= 3.5
    gem_engine = next(e for e in data["engines"] if e["id"] == "gemini-2.5-flash")
    assert gem_engine["circuit_open"] is True
    assert gem_engine["cooldown_remaining_sec"] > 3500.0

    # Verify _run_server_llm_completion skips Gemini immediately when circuit is open and fails over to Ollama!
    with patch("app.ollama_client.ollama_chat", return_value=("Clean Ollama fallback summary.", "kona2")) as mock_ol, \
         patch.object(main_mod, "get_genai_client") as mock_genai_client:
        out_text, out_eng = asyncio.run(
            main_mod._run_server_llm_completion(
                "Summarize chapter 1.",
                language="en",
                task_type="recap",
                api_key="test-status-key-123",
            )
        )
    assert out_text == "Clean Ollama fallback summary."
    assert out_eng == "kona2"
    mock_genai_client.assert_not_called()
    assert mock_ol.call_count == 1


# ── 2. Distributed Google Translate Pacer & 429 Cooldown ─────────────────────


def test_google_translate_pacer_enforces_under_3_5_rps_across_redis_and_memory():
    # In TESTING=1 without force=True, pacer is a fast no-op
    ok_test, waited_test = rg.acquire_google_translate_pace_slot()
    assert ok_test is True
    assert waited_test == 0.0

    # Memory mode with force=True across 4 concurrent threads (8 total requests)
    rg.reset_google_translate_pacer()
    recorded_waits_mem: List[float] = []
    waits_lock = threading.Lock()

    def _fake_sleep(sec: float) -> None:
        with waits_lock:
            recorded_waits_mem.append(sec)

    def _worker_mem(_idx: int) -> Tuple[bool, float]:
        return rg.acquire_google_translate_pace_slot(
            max_rps=3.5, max_wait=8.0, force=True, sleep_fn=_fake_sleep
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results_mem = list(pool.map(_worker_mem, range(8)))

    assert all(ok for ok, _ in results_mem)
    waits_sorted = sorted(w for _, w in results_mem)
    # 8 requests at 3.5 req/sec -> total span >= 7 * (1/3.5) ~= 2.0s (<= 3.5 req/sec, strictly < 5 req/sec!)
    assert waits_sorted[-1] >= 1.9, f"Expected pacing spread >= 1.9s, got {waits_sorted}"
    # Consecutive slots must be spaced by ~0.285s (within small execution jitter)
    gaps = [waits_sorted[i + 1] - waits_sorted[i] for i in range(len(waits_sorted) - 1)]
    assert min(gaps) >= 0.24, f"Slots collided too closely: gaps={gaps}"

    # Redis Lua atomic mode across 4 concurrent workers
    fake_redis = _FakeRedisResilience(support_lua=True)
    rg.reset_google_translate_pacer(redis_client=fake_redis)

    def _worker_redis(_idx: int) -> Tuple[bool, float]:
        return rg.acquire_google_translate_pace_slot(
            max_rps=3.5, max_wait=8.0, force=True, sleep_fn=lambda _: None, redis_client=fake_redis
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results_redis = list(pool.map(_worker_redis, range(8)))

    assert all(ok for ok, _ in results_redis)
    assert fake_redis.eval_calls == 8
    waits_redis = sorted(w for _, w in results_redis)
    assert waits_redis[-1] >= 1.9

    # Max-wait overflow fast-fail (never wedges threads!)
    ok_over, wait_over = rg.acquire_google_translate_pace_slot(
        max_rps=3.5, max_wait=0.5, force=True, sleep_fn=lambda _: None, redis_client=fake_redis
    )
    assert ok_over is False
    assert wait_over > 0.5


def test_translate_with_google_429_cooldown_single_retry_and_recovery():
    # Case A: Transient 429 on Tier 1 -> opens 4-8s cooldown, retries ONCE, recovers cleanly!
    sleep_log: List[float] = []
    tier1_calls = {"n": 0}

    def _tier1_transient_429(url: str, **kwargs):
        tier1_calls["n"] += 1
        if tier1_calls["n"] == 1:
            return SimpleNamespace(status_code=429, json=lambda: None)
        return SimpleNamespace(status_code=200, json=lambda: [[["მზე ამოვიდა მთებზე."]]])

    with patch.object(te, "_http_get", side_effect=_tier1_transient_429), \
         patch.object(te, "GoogleTranslator", None):
        out, eng = te.translate_with_google(
            "The sun rose over the mountains.", "en", "ka",
            enforce_pacer=True, sleep_fn=lambda s: sleep_log.append(s),
        )
    assert out == "მზე ამოვიდა მთებზე."
    assert eng == "server_neural_google"
    assert tier1_calls["n"] == 2
    assert len(sleep_log) >= 1
    assert rg.GOOGLE_TRANSLATE_COOLDOWN.is_open() is False  # cleared on recovery!

    # Case B: Persistent 429 on Tier 1 -> opens 4-8s cooldown, retries ONCE, skips Tier 2 cascade,
    # and skips subsequent chunks while cooldown is active; recovers cleanly after expiry!
    tier1_persistent_calls = {"n": 0}
    tier2_calls = {"n": 0}

    class _FakeGoogleTr:
        def __init__(self, source, target):
            pass

        def translate(self, txt):
            tier2_calls["n"] += 1
            return "არ უნდა გამოიძახოს."

    def _tier1_always_429(url: str, **kwargs):
        tier1_persistent_calls["n"] += 1
        return SimpleNamespace(status_code=429, json=lambda: None)

    with patch.object(te, "_http_get", side_effect=_tier1_always_429), \
         patch.object(te, "GoogleTranslator", _FakeGoogleTr):
        out_fail, eng_fail = te.translate_with_google(
            "The sun rose over the mountains.", "en", "ka",
            enforce_pacer=True, sleep_fn=lambda _: None,
        )
        assert out_fail is None and eng_fail == ""
        assert tier1_persistent_calls["n"] == 2  # 1 initial + 1 retry
        assert tier2_calls["n"] == 0, "Must NOT hammer Tier 2 after Tier 1 429!"
        assert rg.GOOGLE_TRANSLATE_COOLDOWN.is_open() is True
        rem = rg.GOOGLE_TRANSLATE_COOLDOWN.remaining_seconds()
        assert 3.8 <= rem <= 8.1

        # Next chunk while cooldown is open makes ZERO Google calls!
        out_skip, eng_skip = te.translate_with_google(
            "Another paragraph while in cooldown.", "en", "ka",
            enforce_pacer=True, sleep_fn=lambda _: None,
        )
        assert out_skip is None and eng_skip == ""
        assert tier1_persistent_calls["n"] == 2
        assert tier2_calls["n"] == 0

    # Expire cooldown -> recovers cleanly!
    rg.GOOGLE_TRANSLATE_COOLDOWN.reset()
    with patch.object(te, "_http_get", return_value=SimpleNamespace(status_code=200, json=lambda: [[["მდინარე წყნარად მიედინებოდა."]]])), \
         patch.object(te, "GoogleTranslator", None):
        out_rec, eng_rec = te.translate_with_google(
            "The river flowed quietly.", "en", "ka",
            enforce_pacer=True, sleep_fn=lambda _: None,
        )
    assert out_rec == "მდინარე წყნარად მიედინებოდა."
    assert eng_rec == "server_neural_google"

    # Case C: Tier 2 GoogleTranslator '5 requests per second' error -> trips cooldown, retries ONCE, recovers!
    t2_attempts = {"n": 0}

    class _FlakyTier2:
        def __init__(self, source, target):
            pass

        def translate(self, txt):
            t2_attempts["n"] += 1
            if t2_attempts["n"] == 1:
                raise RuntimeError(
                    "You made too many requests to the server. According to google, you are allowed to make 5 requests per second"
                )
            return "საღამოს წვიმა დაიწყო."

    with patch.object(te, "_http_get", return_value=SimpleNamespace(status_code=503, json=lambda: None)), \
         patch.object(te, "GoogleTranslator", _FlakyTier2):
        out_t2, eng_t2 = te.translate_with_google(
            "In the evening the rain began.", "en", "ka",
            enforce_pacer=True, sleep_fn=lambda _: None,
        )
    assert out_t2 == "საღამოს წვიმა დაიწყო."
    assert eng_t2 == "deep_translator_google"
    assert t2_attempts["n"] == 2
    assert rg.GOOGLE_TRANSLATE_COOLDOWN.is_open() is False

    # Case D: Cross-worker Redis cooldown visibility
    fake_redis = _FakeRedisResilience()
    cd_w1 = rg.GoogleTranslateCooldown(redis_client=fake_redis)
    cd_w2 = rg.GoogleTranslateCooldown(redis_client=fake_redis)
    cd_w1.trip(reason="worker1_429")
    assert cd_w2.is_open() is True
    assert 3.8 <= cd_w2.remaining_seconds() <= 8.1


# ── 3. Isolated Rate Limits, 429/503 Retry-After + CORS & Non-Blocking Reads ─


def test_translate_429_returns_retry_after_and_cors_without_blocking_health_voices_or_tts():
    # Use a real TokenBucketLimiter with tiny translate capacity to prove strict scope isolation!
    real_limiter = rg.TokenBucketLimiter()
    client = TestClient(app)

    def _enforced_allow(scope: str, client_id: str, capacity: float, refill_per_sec: float):
        # Shrink only 'translate' capacity to 2 so we exhaust it deterministically in 2 requests
        if scope == "translate":
            return real_limiter.allow(scope, client_id, 2.0, 0.2, force=True)
        return real_limiter.allow(scope, client_id, capacity, refill_per_sec, force=True)

    fake_mp3 = b"ID3\x03\x00" + (b"\xff\xfb\x90\x00" * 50)
    with patch.object(main_mod.RATE_LIMITER, "allow", side_effect=_enforced_allow), \
         patch.object(main_mod, "translate_text", return_value={"success": True, "translated": "გამარჯობა.", "engine": "mock"}), \
         patch.object(main_mod, "synthesize_single_speech", new=AsyncMock(return_value=fake_mp3)):
        # First 2 translate calls succeed
        assert client.post("/api/server-translate", json={"text": "Hello 1"}, headers=ORIGIN_HEADERS).status_code == 200
        assert client.post("/api/translate", json={"text": "Hello 2"}, headers=ORIGIN_HEADERS).status_code == 200

        # 3rd translate call hits 429 with accurate Retry-After + CORS + structured retry metadata
        r429 = client.post("/api/server-translate", json={"text": "Hello 3"}, headers=ORIGIN_HEADERS)
        assert r429.status_code == 429
        assert r429.headers.get("access-control-allow-origin") == TRUSTED_ORIGIN
        assert int(r429.headers.get("retry-after", "0")) >= 1
        assert "x-process-time-ms" in r429.headers
        body_429 = r429.json()
        assert body_429["retry_after_sec"] >= 1
        assert "engine_status" in body_429

        # CRITICAL: Health, Voices, AI Status & TTS MUST NOT be blocked by translate 429!
        r_health = client.get("/api/health", headers=ORIGIN_HEADERS)
        assert r_health.status_code == 200
        assert "translate" in r_health.json()["bulkheads"]
        assert "circuit_breakers" in r_health.json()

        r_voices = client.get("/api/voices", headers=ORIGIN_HEADERS)
        assert r_voices.status_code == 200
        assert len(r_voices.json()) >= 5

        r_status = client.get("/api/settings/ai-status", headers=ORIGIN_HEADERS)
        assert r_status.status_code == 200

        r_tts = client.post("/api/tts", json={"text": "Hello world", "lang": "en"}, headers=ORIGIN_HEADERS)
        assert r_tts.status_code == 200


def test_translate_503_bulkhead_saturation_and_timeout_never_starve_reads(monkeypatch):
    monkeypatch.setattr(main_mod, "_TRANSLATE_BULKHEAD_WAIT_SEC", 0.12)
    monkeypatch.setattr(main_mod, "_TRANSLATE_TIMEOUT_SEC", 0.35)

    async def _probe_saturation():
        started_ev = threading.Event()
        release_ev = threading.Event()
        in_flight = {"count": 0}
        lock = threading.Lock()

        def _slow_translate(*args, **kwargs):
            with lock:
                in_flight["count"] += 1
                if in_flight["count"] >= rg.TRANSLATE_BULKHEAD.limit:
                    started_ev.set()
            release_ev.wait(timeout=2.0)
            return {"success": True, "translated": "დასრულდა.", "engine": "mock"}

        transport = httpx.ASGITransport(app=app)
        with patch.object(main_mod, "translate_text", side_effect=_slow_translate), \
             patch.object(main_mod, "get_book_session", return_value={"id": "book_118", "title": "Origin", "chapters": []}):
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
                limit = rg.TRANSLATE_BULKHEAD.limit
                busy_tasks = [
                    asyncio.create_task(
                        ac.post(
                            "/api/server-translate",
                            json={"text": f"Slow chunk {i}."},
                            headers=ORIGIN_HEADERS,
                        )
                    )
                    for i in range(limit)
                ]
                # Wait until all TRANSLATE_BULKHEAD slots are actively occupied
                for _ in range(40):
                    if started_ev.is_set():
                        break
                    await asyncio.sleep(0.01)

                # While ALL translate workers are 100% saturated:
                # 1. Excess /api/server-translate fails fast with 503 + Retry-After + CORS!
                r_503 = await ac.post(
                    "/api/server-translate",
                    json={"text": "Overflow chunk."},
                    headers=ORIGIN_HEADERS,
                )
                assert r_503.status_code == 503
                assert r_503.headers.get("access-control-allow-origin") == TRUSTED_ORIGIN
                assert int(r_503.headers.get("retry-after", "0")) >= 1
                j_503 = r_503.json()
                assert j_503["retry_after_sec"] >= 1
                assert "engine_status" in j_503

                # 2. /api/health, /api/voices, and /api/book/{id} STILL respond instantaneously!
                t0 = time.perf_counter()
                r_h, r_v, r_b = await asyncio.gather(
                    ac.get("/api/health", headers=ORIGIN_HEADERS),
                    ac.get("/api/voices", headers=ORIGIN_HEADERS),
                    ac.get("/api/book/book_118", headers=ORIGIN_HEADERS),
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                assert r_h.status_code == 200
                assert r_v.status_code == 200
                assert r_b.status_code == 200
                assert elapsed_ms < 250.0, f"Read routes stalled during translation saturation: {elapsed_ms:.1f}ms"

                release_ev.set()
                await asyncio.gather(*busy_tasks)

    asyncio.run(_probe_saturation())

    # Also verify hard timeout on a stalled /api/server-translate returns 503 + Retry-After + CORS
    monkeypatch.setattr(main_mod, "_TRANSLATE_TIMEOUT_SEC", 0.15)
    monkeypatch.setattr(main_mod, "_TRANSLATE_BULKHEAD_WAIT_SEC", 1.0)
    unblock = threading.Event()

    def _wedged_translate(*args, **kwargs):
        unblock.wait(timeout=1.5)
        return {"success": True, "translated": "late", "engine": "mock"}

    client = TestClient(app)
    with patch.object(main_mod, "translate_text", side_effect=_wedged_translate):
        r_to = client.post("/api/server-translate", json={"text": "Wedged call."}, headers=ORIGIN_HEADERS)
    unblock.set()
    assert r_to.status_code == 503
    assert r_to.headers.get("access-control-allow-origin") == TRUSTED_ORIGIN
    assert int(r_to.headers.get("retry-after", "0")) >= 1
    assert r_to.json()["retry_after_sec"] >= 1

    # Also verify hard timeout on /api/book/glossary returns fast deterministic fallback (never wedges!)
    monkeypatch.setattr(main_mod, "_GLOSSARY_TIMEOUT_SEC", 0.12)
    unblock_g = threading.Event()

    def _wedged_glossary(*args, **kwargs):
        unblock_g.wait(timeout=1.5)
        return {"title": "Late", "terms": [], "mappings": {}, "engine": "late"}

    main_mod._GLOSSARY_CACHE.clear()
    with patch("app.translation_engine.build_book_glossary", side_effect=_wedged_glossary):
        r_gloss = client.post(
            "/api/book/glossary",
            json={
                "title": "Origin",
                "sample_text": "Robert Langdon walked across the Guggenheim Museum in Bilbao with Edmond Kirsch.",
                "target_lang": "ka",
                "force_refresh": True,
            },
            headers=ORIGIN_HEADERS,
        )
    unblock_g.set()
    assert r_gloss.status_code == 200
    g_json = r_gloss.json()
    assert g_json["engine"] == "deterministic_timeout_fallback"
    assert g_json["timed_out"] is True
    assert "terms" in g_json


def test_server_translate_emits_structured_retry_metadata_and_preserves_v14ctx_cache_poison_guard():
    """
    When Gemini hits daily 429 AND Google hits 429 falling back to NLLB-200:
    1. /api/server-translate emits structured engine_status (`degraded_fallback`,
       `gemini_cooldown_sec`, `google_cooldown_sec`, `quota_exhausted_engines`, `retry_after_sec`).
    2. Degraded NLLB fallback is NEVER written into TRANSLATION_CACHE or Redis (`v16ctx:` guard intact!).
    3. Once Google recovers, clean Google output IS cached under `v16ctx:`.
    """
    src = "Robert Langdon examined the ancient inscription inside the cathedral."
    nllb_out = "რობერტ ლენგდონმა ტაძარში უძველესი წარწერა შეისწავლა."
    google_out = "რობერტ ლენგდონმა საკათედრო ტაძარში უძველესი წარწერა გულდასმით შეისწავლა."

    redis_writes: List[Tuple[str, str, Any, int]] = []

    def _fake_redis_set(ns, key, val, ttl_sec=3600):
        redis_writes.append((ns, key, val, ttl_sec))
        return True

    def _fake_client(api_key: str, http_options=None):
        def _gen(**kwargs):
            raise RuntimeError("429 RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel-FreeTier retryDelay: 28535s")
        return SimpleNamespace(models=SimpleNamespace(generate_content=_gen))

    resp_429 = SimpleNamespace(status_code=429, json=lambda: None)
    resp_200 = SimpleNamespace(status_code=200, json=lambda: [[[google_out, src]]])

    client = TestClient(app)

    # Phase 1: Gemini 429 daily + Google 429 -> NLLB degraded fallback (MUST NOT poison cache!)
    with patch.object(te, "is_testing_env", return_value=False), \
         patch.object(te, "genai", SimpleNamespace(Client=_fake_client)), \
         patch.object(te, "_http_get", return_value=resp_429), \
         patch.object(te, "GoogleTranslator", None), \
         patch.object(te, "translate_with_kona", return_value=None), \
         patch.object(te, "load_active_pack", None), \
         patch("app.nllb_translator.is_nllb_available", return_value=True), \
         patch("app.nllb_translator.translate_with_nllb", return_value=nllb_out), \
         patch("app.runtime_guard.redis_cache_get", return_value=None), \
         patch("app.runtime_guard.redis_cache_set", side_effect=_fake_redis_set):
        r_deg = client.post(
            "/api/server-translate",
            json={
                "text": src,
                "source_lang": "en",
                "target_lang": "ka",
                "api_key": "bigbook-exhausted-key",
                "prefer_engine": "google",
            },
            headers=ORIGIN_HEADERS,
        )
        # Note: explicit prefer_engine='google' clears api_key on server_translate, so also test auto mode with api_key!
        assert r_deg.status_code == 200
        d_deg = r_deg.json()
        assert d_deg["success"] is True
        assert "nllb" in d_deg["engine"]
        assert d_deg["degraded_fallback"] is True
        assert d_deg["engine_status"]["degraded_fallback"] is True
        assert d_deg["engine_status"]["google_cooldown_sec"] >= 3.8
        assert "google" in d_deg["quota_exhausted_engines"]
        assert d_deg["retry_after_sec"] >= 3.8
        assert len(redis_writes) == 0, f"Degraded fallback poisoned Redis: {redis_writes}"
        assert rg.TRANSLATION_CACHE.stats()["entries"] == 0

        # Auto mode with Gemini key: BOTH Gemini & Google hit 429 -> falls back to NLLB with both engines reported!
        rg.GOOGLE_TRANSLATE_COOLDOWN.reset()
        r_both = client.post(
            "/api/server-translate",
            json={
                "text": src,
                "source_lang": "en",
                "target_lang": "ka",
                "api_key": "bigbook-exhausted-key",
            },
            headers=ORIGIN_HEADERS,
        )
        assert r_both.status_code == 200
        d_both = r_both.json()
        assert d_both["success"] is True
        assert "nllb" in d_both["engine"]
        assert d_both["degraded_fallback"] is True
        assert d_both["engine_status"]["gemini_cooldown_sec"] > 3500.0
        assert "gemini" in d_both["quota_exhausted_engines"]
        assert len(redis_writes) == 0
        assert rg.TRANSLATION_CACHE.stats()["entries"] == 0

    # Phase 2: Google recovers -> clean Google translation IS cached under v16ctx:!
    rg.GOOGLE_TRANSLATE_COOLDOWN.reset()
    with patch.object(te, "is_testing_env", return_value=False), \
         patch.object(te, "_http_get", return_value=resp_200), \
         patch.object(te, "GoogleTranslator", None), \
         patch.object(te, "load_active_pack", None), \
         patch("app.runtime_guard.redis_cache_get", return_value=None), \
         patch("app.runtime_guard.redis_cache_set", side_effect=_fake_redis_set):
        r_ok = client.post(
            "/api/server-translate",
            json={
                "text": src,
                "source_lang": "en",
                "target_lang": "ka",
                "prefer_engine": "google",
            },
            headers=ORIGIN_HEADERS,
        )
        assert r_ok.status_code == 200
        d_ok = r_ok.json()
        assert d_ok["success"] is True
        assert "server_neural_google" in d_ok["engine"]
        assert d_ok["degraded_fallback"] is False
        assert d_ok["engine_status"]["google_cooldown_sec"] == 0.0
        assert d_ok["quota_exhausted_engines"] == []
        assert d_ok["retry_after_sec"] == 0.0
        assert len(redis_writes) == 1
        assert ":v16ctx:" in redis_writes[0][1]
        assert rg.TRANSLATION_CACHE.stats()["entries"] == 1
