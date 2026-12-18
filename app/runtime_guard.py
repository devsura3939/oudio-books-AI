# -*- coding: utf-8 -*-
"""
Multi-User Concurrency, Connection Pooling, Resource Bulkheads & Caching Guard.

Designed for bounded-resource production deployments (e.g. OCI Ampere A1 4 OCPUs / 24 GB RAM
with multiple Uvicorn workers, local Ollama LLM, and Supabase Postgres) so simultaneous users
cannot stall the async event loop, thrash CPU/RAM, or cascade into timeouts.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from collections import OrderedDict
from contextlib import contextmanager
from typing import Any, Callable, Dict, Optional, Tuple

import httpx

try:
    import redis as _redis_mod
except ImportError:
    _redis_mod = None


def _env_int(name: str, default: int, minimum: int = 1, maximum: int = 256) -> int:
    try:
        val = int(os.environ.get(name, str(default)))
        return max(minimum, min(maximum, val))
    except Exception:
        return default


def is_testing_env() -> bool:
    return bool(os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("TESTING"))


# ── Shared Persistent HTTP Connection Pools ──────────────────────────────────
_HTTP_LOCK = threading.Lock()
_SYNC_CLIENT: Optional[httpx.Client] = None
_ASYNC_CLIENT: Optional[httpx.AsyncClient] = None


def get_sync_http_client() -> httpx.Client:
    """Return a shared, thread-safe persistent httpx.Client with keep-alive pooling."""
    global _SYNC_CLIENT
    if _SYNC_CLIENT is not None and not _SYNC_CLIENT.is_closed:
        return _SYNC_CLIENT
    with _HTTP_LOCK:
        if _SYNC_CLIENT is None or _SYNC_CLIENT.is_closed:
            limits = httpx.Limits(
                max_connections=_env_int("ENGBOT_HTTP_MAX_CONN", 64, 8, 512),
                max_keepalive_connections=_env_int("ENGBOT_HTTP_KEEPALIVE", 24, 4, 128),
                keepalive_expiry=30.0,
            )
            _SYNC_CLIENT = httpx.Client(limits=limits, follow_redirects=True)
        return _SYNC_CLIENT


def get_async_http_client() -> httpx.AsyncClient:
    """Return a shared persistent httpx.AsyncClient for non-blocking FastAPI routes."""
    global _ASYNC_CLIENT
    if _ASYNC_CLIENT is not None and not _ASYNC_CLIENT.is_closed:
        return _ASYNC_CLIENT
    with _HTTP_LOCK:
        if _ASYNC_CLIENT is None or _ASYNC_CLIENT.is_closed:
            limits = httpx.Limits(
                max_connections=_env_int("ENGBOT_HTTP_MAX_CONN", 80, 8, 512),
                max_keepalive_connections=_env_int("ENGBOT_HTTP_KEEPALIVE", 24, 4, 128),
                keepalive_expiry=30.0,
            )
            _ASYNC_CLIENT = httpx.AsyncClient(limits=limits, follow_redirects=True)
        return _ASYNC_CLIENT


async def close_http_clients() -> None:
    """Gracefully close shared HTTP connection pools on worker shutdown."""
    global _SYNC_CLIENT, _ASYNC_CLIENT
    with _HTTP_LOCK:
        sync_c = _SYNC_CLIENT
        async_c = _ASYNC_CLIENT
        _SYNC_CLIENT = None
        _ASYNC_CLIENT = None
    if sync_c is not None:
        try:
            sync_c.close()
        except Exception:
            pass
    if async_c is not None:
        try:
            await async_c.aclose()
        except Exception:
            pass


# ── Pooled Google GenAI SDK Clients (avoid per-request transport creation) ───
_GENAI_LOCK = threading.Lock()
_GENAI_CLIENTS: "OrderedDict[Tuple[str, int], Any]" = OrderedDict()
_GENAI_MAX_CLIENTS = 16


def get_genai_client(genai_mod: Any, api_key: str, timeout_ms: int = 15000) -> Any:
    """Reuse google.genai.Client instances by hashed key + timeout to eliminate transport overhead."""
    if genai_mod is None or not api_key:
        return None
    # If tests patched genai with a mock/SimpleNamespace, construct directly so mocks are respected.
    client_cls = getattr(genai_mod, "Client", None)
    if client_cls is None:
        return None
    if not isinstance(client_cls, type):
        return client_cls(api_key=api_key, http_options={"timeout": timeout_ms})

    key_hash = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:20]
    cache_key = (key_hash, int(timeout_ms))
    with _GENAI_LOCK:
        existing = _GENAI_CLIENTS.get(cache_key)
        if existing is not None:
            _GENAI_CLIENTS.move_to_end(cache_key)
            return existing
    created = client_cls(api_key=api_key, http_options={"timeout": timeout_ms})
    with _GENAI_LOCK:
        _GENAI_CLIENTS[cache_key] = created
        _GENAI_CLIENTS.move_to_end(cache_key)
        while len(_GENAI_CLIENTS) > _GENAI_MAX_CLIENTS:
            _GENAI_CLIENTS.popitem(last=False)
    return created


# ── Resource Bulkheads (Prevent CPU/RAM Thrashing Under Multi-User Load) ─────
class _Bulkhead:
    """Bounded concurrency semaphore with telemetry counters and fast-fail timeout."""

    def __init__(self, name: str, limit: int):
        self.name = name
        self.limit = max(1, int(limit))
        self._sem = threading.BoundedSemaphore(self.limit)
        self._lock = threading.Lock()
        self.active = 0
        self.peak = 0
        self.acquired_total = 0
        self.rejected_total = 0

    @contextmanager
    def acquire(self, timeout: Optional[float] = None):
        if timeout is None:
            ok = self._sem.acquire(blocking=True)
        else:
            ok = self._sem.acquire(blocking=True, timeout=max(0.0, float(timeout)))
        if not ok:
            with self._lock:
                self.rejected_total += 1
            yield False
            return
        with self._lock:
            self.active += 1
            self.acquired_total += 1
            if self.active > self.peak:
                self.peak = self.active
        try:
            yield True
        finally:
            with self._lock:
                self.active = max(0, self.active - 1)
            self._sem.release()

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "limit": self.limit,
                "active": self.active,
                "available": max(0, self.limit - self.active),
                "peak": self.peak,
                "acquired_total": self.acquired_total,
                "rejected_total": self.rejected_total,
            }


_CPU_COUNT = os.cpu_count() or 4
LOCAL_LLM_BULKHEAD = _Bulkhead("local_llm", _env_int("ENGBOT_MAX_LOCAL_LLM", 1, 1, 16))
OCR_CPU_BULKHEAD = _Bulkhead("ocr_cpu", _env_int("ENGBOT_MAX_OCR_CONCURRENCY", min(3, max(2, _CPU_COUNT // 2)), 1, 16))
FFMPEG_BULKHEAD = _Bulkhead("ffmpeg", _env_int("ENGBOT_MAX_FFMPEG_CONCURRENCY", min(4, max(2, _CPU_COUNT)), 1, 16))
CLOUD_API_BULKHEAD = _Bulkhead("cloud_api", _env_int("ENGBOT_MAX_CLOUD_CONCURRENCY", 10, 2, 64))

# ── Optional Shared Redis Backing (Cross-Worker Priority Queue & Shared Cache) ──
_REDIS_LOCK = threading.Lock()
_REDIS_CLIENT: Any = None
_REDIS_LAST_FAIL: float = 0.0
_EXPRESS_WAITERS_LOCK = threading.Lock()
_LOCAL_EXPRESS_WAITERS = 0


def get_redis_client() -> Any:
    """
    Lazily connect to local Redis (`REDIS_URL` or `redis://127.0.0.1:6379/0`) for
    cross-worker bulkhead coordination and shared translation/recap caching.
    Returns None cleanly (with 60s retry backoff) when Redis is absent (dev/tests).
    """
    global _REDIS_CLIENT, _REDIS_LAST_FAIL
    if is_testing_env() or _redis_mod is None or os.environ.get("ENGBOT_DISABLE_REDIS") == "1":
        return None
    if _REDIS_CLIENT is not None:
        return _REDIS_CLIENT
    now = time.monotonic()
    if now - _REDIS_LAST_FAIL < 60.0:
        return None
    with _REDIS_LOCK:
        if _REDIS_CLIENT is not None:
            return _REDIS_CLIENT
        if time.monotonic() - _REDIS_LAST_FAIL < 60.0:
            return None
        url = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0").strip()
        try:
            client = _redis_mod.Redis.from_url(
                url,
                socket_connect_timeout=0.35,
                socket_timeout=0.35,
                decode_responses=True,
            )
            client.ping()
            _REDIS_CLIENT = client
            return _REDIS_CLIENT
        except Exception:
            _REDIS_LAST_FAIL = time.monotonic()
            return None


def redis_cache_get(namespace: str, key: str) -> Optional[Any]:
    r = get_redis_client()
    if r is None:
        return None
    try:
        raw = r.get(f"engbot:cache:{namespace}:{key}")
        return json.loads(raw) if raw else None
    except Exception:
        return None


def redis_cache_set(namespace: str, key: str, value: Any, ttl_sec: int = 3600) -> bool:
    r = get_redis_client()
    if r is None:
        return False
    try:
        r.setex(f"engbot:cache:{namespace}:{key}", max(30, int(ttl_sec)), json.dumps(value, ensure_ascii=False))
        return True
    except Exception:
        return False


def is_local_llm_busy() -> bool:
    """Fast check used by CPU-heavy audio mastering (FFmpeg) to yield CPU during active LLM inference."""
    if LOCAL_LLM_BULKHEAD.active > 0:
        return True
    r = get_redis_client()
    if r is not None:
        try:
            now = time.time()
            r.zremrangebyscore("engbot:llm:leases", 0, now)
            return int(r.zcard("engbot:llm:leases") or 0) > 0
        except Exception:
            pass
    return False


@contextmanager
def acquire_llm_slot(priority: str = "express", timeout: float = 6.0):
    """
    Two-lane Priority Bulkhead for local Ollama across all Uvicorn workers:
    - `priority="express"` (AI Recaps, Vision OCR rescue, interactive Q&A): waits up to `timeout`
      and signals background bulk workers to yield immediately.
    - `priority="bulk"` (whole-book batch translation): yields immediately whenever an express
      caller is waiting so interactive users never stall behind a 20-chapter batch job!
    Uses Redis distributed lease when available so 4 Uvicorn workers obey 1 global concurrency cap.
    """
    global _LOCAL_EXPRESS_WAITERS
    is_express = str(priority or "express").lower() in ("express", "high", "interactive")
    global_cap = _env_int("ENGBOT_GLOBAL_LOCAL_LLM_CAP", LOCAL_LLM_BULKHEAD.limit, 1, 8)
    r = get_redis_client()

    if not is_express:
        if _LOCAL_EXPRESS_WAITERS > 0:
            yield False
            return
        if r is not None:
            try:
                if int(r.get("engbot:llm:express_waiters") or 0) > 0:
                    yield False
                    return
            except Exception:
                pass

    if is_express:
        with _EXPRESS_WAITERS_LOCK:
            _LOCAL_EXPRESS_WAITERS += 1
        if r is not None:
            try:
                r.incr("engbot:llm:express_waiters")
                r.expire("engbot:llm:express_waiters", 30)
            except Exception:
                pass

    lease_token = None
    deadline = time.monotonic() + max(0.05, float(timeout))
    acquired_redis = False
    try:
        if r is not None:
            lease_token = f"{os.getpid()}:{uuid.uuid4().hex[:10]}"
            while time.monotonic() < deadline:
                if not is_express:
                    try:
                        if int(r.get("engbot:llm:express_waiters") or 0) > 0:
                            break
                    except Exception:
                        pass
                try:
                    now = time.time()
                    pipe = r.pipeline()
                    pipe.zremrangebyscore("engbot:llm:leases", 0, now)
                    pipe.zcard("engbot:llm:leases")
                    _, active_count = pipe.execute()
                    if int(active_count or 0) < global_cap:
                        r.zadd("engbot:llm:leases", {lease_token: now + 90.0})
                        acquired_redis = True
                        break
                except Exception:
                    break
                time.sleep(0.08 if is_express else 0.15)
            if not acquired_redis:
                yield False
                return

        rem = max(0.05, deadline - time.monotonic())
        with LOCAL_LLM_BULKHEAD.acquire(timeout=rem) as local_ok:
            if not local_ok:
                yield False
                return
            yield True
    finally:
        if is_express:
            with _EXPRESS_WAITERS_LOCK:
                _LOCAL_EXPRESS_WAITERS = max(0, _LOCAL_EXPRESS_WAITERS - 1)
            if r is not None:
                try:
                    val = r.decr("engbot:llm:express_waiters")
                    if val < 0:
                        r.set("engbot:llm:express_waiters", 0, ex=30)
                except Exception:
                    pass
        if acquired_redis and r is not None and lease_token:
            try:
                r.zrem("engbot:llm:leases", lease_token)
            except Exception:
                pass


# ── Bounded LRU Translation Cache + In-Flight Request Coalescing ─────────────
class TranslationCache:
    """
    Thread-safe bounded LRU cache with TTL and in-flight single-flight coalescing.
    Identical concurrent translation requests share a single upstream LLM/API execution.
    """

    def __init__(self, max_entries: int = 2048, max_bytes: int = 8 * 1024 * 1024, ttl_seconds: float = 3600.0):
        self.max_entries = max(32, max_entries)
        self.max_bytes = max(64 * 1024, max_bytes)
        self.ttl_seconds = max(30.0, ttl_seconds)
        self._lock = threading.Lock()
        self._store: "OrderedDict[str, Tuple[float, int, Tuple[str, str]]]" = OrderedDict()
        self._in_flight: Dict[str, Dict[str, Any]] = {}
        self._total_bytes = 0
        self.hits = 0
        self.misses = 0
        self.coalesced = 0

    @staticmethod
    def make_key(src: str, tgt: str, tier: str, text: str) -> str:
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return f"{src}:{tgt}:{tier}:{digest}"

    def get(self, key: str) -> Optional[Tuple[str, str]]:
        now = time.monotonic()
        with self._lock:
            item = self._store.get(key)
            if item is None:
                return None
            expires_at, size, val = item
            if expires_at <= now:
                self._store.pop(key, None)
                self._total_bytes = max(0, self._total_bytes - size)
                return None
            self._store.move_to_end(key)
            self.hits += 1
            return val

    def put(self, key: str, translated: str, engine: str) -> None:
        if not translated:
            return
        size = len(key) + len(translated.encode("utf-8", errors="ignore")) + len(engine)
        if size > self.max_bytes // 4:
            return
        expires_at = time.monotonic() + self.ttl_seconds
        with self._lock:
            prev = self._store.pop(key, None)
            if prev is not None:
                self._total_bytes = max(0, self._total_bytes - prev[1])
            self._store[key] = (expires_at, size, (translated, engine))
            self._total_bytes += size
            while len(self._store) > self.max_entries or self._total_bytes > self.max_bytes:
                _, evicted = self._store.popitem(last=False)
                self._total_bytes = max(0, self._total_bytes - evicted[1])

    def get_or_compute(
        self,
        key: str,
        compute_fn: Callable[[], Tuple[Optional[str], str]],
        wait_timeout: float = 35.0,
    ) -> Tuple[Optional[str], str]:
        cached = self.get(key)
        if cached is not None:
            return cached[0], f"{cached[1]}+cache"

        shared = redis_cache_get("translation", key)
        if isinstance(shared, dict) and shared.get("text"):
            self.put(key, shared["text"], shared.get("engine", "redis"))
            return shared["text"], f"{shared.get('engine', 'server')}+redis"

        with self._lock:
            # Re-check under lock
            item = self._store.get(key)
            now = time.monotonic()
            if item is not None and item[0] > now:
                self._store.move_to_end(key)
                self.hits += 1
                return item[2][0], f"{item[2][1]}+cache"

            flight = self._in_flight.get(key)
            if flight is None:
                flight = {"event": threading.Event(), "result": (None, "unavailable")}
                self._in_flight[key] = flight
                is_owner = True
                self.misses += 1
            else:
                is_owner = False
                self.coalesced += 1

        if not is_owner:
            finished = flight["event"].wait(timeout=wait_timeout)
            if finished and flight["result"][0]:
                return flight["result"][0], f"{flight['result'][1]}+coalesced"
            # Owner failed or timed out — fall through to compute independently
            fallback = compute_fn()
            return fallback[0], fallback[1]

        try:
            computed = compute_fn()
            translated, engine = computed[0], computed[1]
            flight["result"] = (translated, engine)
            if translated:
                self.put(key, translated, engine)
                redis_cache_set("translation", key, {"text": translated, "engine": engine}, ttl_sec=int(self.ttl_seconds))
            return translated, engine
        finally:
            flight["event"].set()
            with self._lock:
                if self._in_flight.get(key) is flight:
                    self._in_flight.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
            self._total_bytes = 0
            self.hits = 0
            self.misses = 0
            self.coalesced = 0

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            total = self.hits + self.misses
            return {
                "entries": len(self._store),
                "max_entries": self.max_entries,
                "bytes": self._total_bytes,
                "max_bytes": self.max_bytes,
                "hits": self.hits,
                "misses": self.misses,
                "coalesced": self.coalesced,
                "hit_rate_pct": round((self.hits / total) * 100.0, 1) if total else 0.0,
                "in_flight": len(self._in_flight),
            }


TRANSLATION_CACHE = TranslationCache(
    max_entries=_env_int("ENGBOT_TRANSLATION_CACHE_ENTRIES", 2048, 64, 16384),
    max_bytes=_env_int("ENGBOT_TRANSLATION_CACHE_MB", 8, 1, 64) * 1024 * 1024,
    ttl_seconds=float(_env_int("ENGBOT_TRANSLATION_CACHE_TTL", 3600, 60, 86400)),
)


# ── Lightweight Per-IP Token Bucket Rate Limiter ─────────────────────────────
class TokenBucketLimiter:
    """In-memory per-client token bucket limiter with bounded table size."""

    def __init__(self, max_clients: int = 2048):
        self._lock = threading.Lock()
        self._buckets: "OrderedDict[Tuple[str, str], Tuple[float, float]]" = OrderedDict()
        self._max_clients = max_clients
        self.dropped_total = 0

    def allow(self, scope: str, client_id: str, capacity: float, refill_per_sec: float) -> Tuple[bool, float]:
        """Returns (allowed, retry_after_seconds)."""
        if is_testing_env() or os.environ.get("ENGBOT_DISABLE_RATE_LIMIT") == "1":
            return True, 0.0
        now = time.monotonic()
        bkey = (scope, client_id or "unknown")
        with self._lock:
            entry = self._buckets.get(bkey)
            if entry is None:
                tokens = capacity
                last = now
            else:
                tokens, last = entry
                tokens = min(capacity, tokens + (now - last) * refill_per_sec)
                self._buckets.move_to_end(bkey)
            if tokens >= 1.0:
                self._buckets[bkey] = (tokens - 1.0, now)
                while len(self._buckets) > self._max_clients:
                    self._buckets.popitem(last=False)
                return True, 0.0
            self._buckets[bkey] = (tokens, now)
            self.dropped_total += 1
            retry_after = max(1.0, (1.0 - tokens) / max(0.01, refill_per_sec))
            return False, round(retry_after, 1)

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "tracked_buckets": len(self._buckets),
                "dropped_total": self.dropped_total,
            }


RATE_LIMITER = TokenBucketLimiter()


def extract_client_ip(request: Any) -> str:
    """Extract client IP safely from X-Forwarded-For / X-Real-IP / client.host."""
    try:
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[0].strip()
        xri = request.headers.get("x-real-ip")
        if xri:
            return xri.strip()
        if request.client and request.client.host:
            return str(request.client.host)
    except Exception:
        pass
    return "unknown"


def get_runtime_health() -> Dict[str, Any]:
    """Return live concurrency, bulkhead, cache, and rate-limiter telemetry for this worker."""
    return {
        "status": "ok",
        "pid": os.getpid(),
        "cpu_count": _CPU_COUNT,
        "redis_connected": get_redis_client() is not None,
        "bulkheads": {
            "local_llm": LOCAL_LLM_BULKHEAD.stats(),
            "ocr_cpu": OCR_CPU_BULKHEAD.stats(),
            "ffmpeg": FFMPEG_BULKHEAD.stats(),
            "cloud_api": CLOUD_API_BULKHEAD.stats(),
        },
        "translation_cache": TRANSLATION_CACHE.stats(),
        "rate_limiter": RATE_LIMITER.stats(),
    }
