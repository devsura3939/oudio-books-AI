# -*- coding: utf-8 -*-
"""
Multi-User Concurrency, Connection Pooling, Resource Bulkheads & Caching Guard.

Designed for bounded-resource production deployments (e.g. OCI Ampere A1 4 OCPUs / 24 GB RAM
with multiple Uvicorn workers, local Ollama LLM, and Supabase Postgres) so simultaneous users
cannot stall the async event loop, thrash CPU/RAM, or cascade into timeouts.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import threading
import time
import uuid
from collections import OrderedDict
from contextlib import contextmanager
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple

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

    def is_saturated(self) -> bool:
        with self._lock:
            return self.active >= self.limit

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "limit": self.limit,
                "active": self.active,
                "available": max(0, self.limit - self.active),
                "saturated": self.active >= self.limit,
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
_REDIS_STATS_LOCK = threading.Lock()
_REDIS_STATS: Dict[str, int] = {
    "cache_hits": 0,
    "cache_misses": 0,
    "cache_writes": 0,
    "singleflight_waits": 0,
    "singleflight_coalesced": 0,
    "book_memory_hits": 0,
    "book_memory_writes": 0,
    "errors": 0,
}
_EXPRESS_WAITERS_LOCK = threading.Lock()
_LOCAL_EXPRESS_WAITERS = 0

_LOCAL_SF_LOCK = threading.Lock()
_LOCAL_SF_INFLIGHT: Dict[Tuple[str, str], Dict[str, Any]] = {}

_REDIS_UNLOCK_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('DEL', KEYS[1])
end
return 0
"""

_REDIS_TOKEN_BUCKET_LUA = """
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local ttl = tonumber(ARGV[4])
local data = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(data[1])
local last = tonumber(data[2])
if not tokens or not last then
    tokens = capacity
    last = now
else
    local elapsed = now - last
    if elapsed < 0 then
        elapsed = 0
    end
    tokens = math.min(capacity, tokens + elapsed * refill)
end
local allowed = 0
local retry_after = 0
if tokens >= 1.0 then
    tokens = tokens - 1.0
    allowed = 1
else
    local denom = refill
    if denom < 0.01 then
        denom = 0.01
    end
    retry_after = math.max(1.0, (1.0 - tokens) / denom)
end
redis.call('HSET', key, 'tokens', tostring(tokens), 'ts', tostring(now))
redis.call('EXPIRE', key, ttl)
return {allowed, tostring(retry_after)}
"""


def _inc_redis_stat(name: str, delta: int = 1) -> None:
    with _REDIS_STATS_LOCK:
        _REDIS_STATS[name] = _REDIS_STATS.get(name, 0) + delta


def get_redis_stats() -> Dict[str, Any]:
    with _REDIS_STATS_LOCK:
        snap = dict(_REDIS_STATS)
    snap["connected"] = get_redis_client() is not None
    return snap


def reset_redis_client() -> None:
    """Clear cached Redis client/backoff state (useful for tests or reconnect)."""
    global _REDIS_CLIENT, _REDIS_LAST_FAIL
    with _REDIS_LOCK:
        _REDIS_CLIENT = None
        _REDIS_LAST_FAIL = 0.0


def get_redis_client() -> Any:
    """
    Lazily connect to local Redis (`REDIS_URL` or `redis://127.0.0.1:6379/0`) for
    cross-worker bulkhead coordination, rate limiting, singleflight, and shared caching.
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
                health_check_interval=30,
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
        if raw:
            _inc_redis_stat("cache_hits")
            return json.loads(raw)
        _inc_redis_stat("cache_misses")
        return None
    except Exception:
        _inc_redis_stat("errors")
        return None


def redis_cache_set(namespace: str, key: str, value: Any, ttl_sec: int = 3600) -> bool:
    r = get_redis_client()
    if r is None:
        return False
    try:
        r.setex(f"engbot:cache:{namespace}:{key}", max(30, int(ttl_sec)), json.dumps(value, ensure_ascii=False))
        _inc_redis_stat("cache_writes")
        return True
    except Exception:
        _inc_redis_stat("errors")
        return False


def get_redis_book_memory(book_id: str) -> Optional[Dict[str, Any]]:
    """
    Read shared per-book translation memory (entity locks & anchors) from Redis
    (`engbot:btm:{book_id}`) so all 4 Uvicorn workers stay terminologically synchronized.
    Fails open (returns None) when Redis is disabled, absent, or transiently unreachable.
    """
    bid = str(book_id or "").strip()
    if not bid:
        return None
    r = get_redis_client()
    if r is None:
        return None
    try:
        raw = r.get(f"engbot:btm:{bid}")
        if not raw:
            return None
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            _inc_redis_stat("book_memory_hits")
            return parsed
        return None
    except Exception:
        _inc_redis_stat("errors")
        return None


def set_redis_book_memory(book_id: str, memory_payload: Dict[str, Any], ttl_sec: int = 86400) -> bool:
    """
    Persist shared per-book translation memory (`engbot:btm:{book_id}`) in Redis with 24h default TTL
    so later chapters handled by a different Uvicorn worker reuse Chapter 1 entity locks cleanly.
    """
    bid = str(book_id or "").strip()
    if not bid or not isinstance(memory_payload, dict):
        return False
    r = get_redis_client()
    if r is None:
        return False
    try:
        r.setex(f"engbot:btm:{bid}", max(60, int(ttl_sec)), json.dumps(memory_payload, ensure_ascii=False))
        _inc_redis_stat("book_memory_writes")
        return True
    except Exception:
        _inc_redis_stat("errors")
        return False


def merge_redis_book_entity_locks(
    book_id: str,
    source_lang: str,
    target_lang: str,
    new_locks: Dict[str, str],
    ttl_sec: int = 86400,
    max_locks: int = 64,
) -> Dict[str, str]:
    """
    Merge new first-write-wins entity locks into `engbot:btm:{book_id}` in Redis (24h TTL)
    and return the combined entity-lock map for `(source_lang, target_lang)`.
    """
    bid = str(book_id or "").strip()
    if not bid:
        return dict(new_locks or {})
    pair_key = f"{str(source_lang or 'en').lower()[:2]}:{str(target_lang or 'ka').lower()[:2]}"
    existing = get_redis_book_memory(bid) or {}
    entity_locks = existing.get("entity_locks")
    if not isinstance(entity_locks, dict):
        entity_locks = {}
    pair_map = entity_locks.get(pair_key)
    if not isinstance(pair_map, dict):
        pair_map = {}
    changed = False
    for src_term, tgt_term in (new_locks or {}).items():
        if src_term and tgt_term and src_term not in pair_map and len(pair_map) < max_locks:
            pair_map[src_term] = tgt_term
            changed = True
    if changed:
        entity_locks[pair_key] = pair_map
        existing["entity_locks"] = entity_locks
        existing["updated_at"] = time.time()
        set_redis_book_memory(bid, existing, ttl_sec=ttl_sec)
    return dict(pair_map)


def _release_redis_lock(r: Any, lock_key: str, token: str) -> None:
    try:
        if hasattr(r, "eval"):
            try:
                r.eval(_REDIS_UNLOCK_LUA, 1, lock_key, token)
                return
            except (AttributeError, NotImplementedError):
                pass
        if r.get(lock_key) == token:
            r.delete(lock_key)
    except Exception:
        _inc_redis_stat("errors")


def redis_singleflight_or_run(
    namespace: str,
    key: str,
    compute_fn: Callable[[], Any],
    *,
    ttl_sec: int = 3600,
    lock_ttl_sec: int = 45,
    wait_timeout: float = 15.0,
    poll_interval: float = 0.05,
    should_cache: Optional[Callable[[Any], bool]] = None,
    bypass_cache: bool = False,
) -> Tuple[Any, bool]:
    """
    Cross-worker distributed singleflight + cache helper (sync/threadpool version).
    Returns `(result, from_cache)`.

    - Checks Redis shared cache first (unless `bypass_cache=True`).
    - When Redis is connected, coordinates across all 4 Uvicorn workers via an atomic
      `SET NX EX` lock + short-poll wait so identical concurrent OCR/glossary/recap
      requests execute only ONCE across the whole cluster.
    - When Redis is absent (dev/tests), falls back cleanly to process-local singleflight
      event coalescing so concurrent threads in the same worker still deduplicate.
    """
    cache_ok = should_cache or (lambda val: val is not None)
    if not bypass_cache:
        hit = redis_cache_get(namespace, key)
        if hit is not None:
            return hit, True

    r = get_redis_client()
    if r is not None:
        lock_key = f"engbot:sf:lock:{namespace}:{key}"
        token = f"{os.getpid()}:{uuid.uuid4().hex[:12]}"
        acquired = False
        try:
            acquired = bool(r.set(lock_key, token, nx=True, ex=max(5, int(lock_ttl_sec))))
        except Exception:
            _inc_redis_stat("errors")
            acquired = False
            r = None

        if r is not None and not acquired:
            _inc_redis_stat("singleflight_waits")
            deadline = time.monotonic() + max(0.05, float(wait_timeout))
            sleep_s = max(0.01, min(0.25, float(poll_interval)))
            while time.monotonic() < deadline:
                if not bypass_cache:
                    hit = redis_cache_get(namespace, key)
                    if hit is not None:
                        _inc_redis_stat("singleflight_coalesced")
                        return hit, True
                try:
                    # If peer released/crashed without caching, try claiming the lock ourselves
                    if r.set(lock_key, token, nx=True, ex=max(5, int(lock_ttl_sec))):
                        acquired = True
                        break
                except Exception:
                    _inc_redis_stat("errors")
                    break
                time.sleep(sleep_s)

            if not acquired and not bypass_cache:
                hit = redis_cache_get(namespace, key)
                if hit is not None:
                    _inc_redis_stat("singleflight_coalesced")
                    return hit, True

        if r is not None and acquired:
            try:
                if not bypass_cache:
                    hit = redis_cache_get(namespace, key)
                    if hit is not None:
                        _inc_redis_stat("singleflight_coalesced")
                        return hit, True
                result = compute_fn()
                if cache_ok(result):
                    redis_cache_set(namespace, key, result, ttl_sec=ttl_sec)
                return result, False
            finally:
                _release_redis_lock(r, lock_key, token)

        # Wait timed out without peer populating cache -> fail-open and compute independently
        result = compute_fn()
        if cache_ok(result):
            redis_cache_set(namespace, key, result, ttl_sec=ttl_sec)
        return result, False

    # Process-local singleflight fallback when Redis is absent
    if bypass_cache:
        return compute_fn(), False

    sf_key = (namespace, key)
    with _LOCAL_SF_LOCK:
        flight = _LOCAL_SF_INFLIGHT.get(sf_key)
        if flight is None:
            flight = {"event": threading.Event(), "result": None, "ok": False}
            _LOCAL_SF_INFLIGHT[sf_key] = flight
            is_owner = True
        else:
            is_owner = False

    if not is_owner:
        finished = flight["event"].wait(timeout=max(0.05, float(wait_timeout)))
        if finished and flight["ok"]:
            return flight["result"], True
        return compute_fn(), False

    try:
        result = compute_fn()
        if cache_ok(result):
            flight["result"] = result
            flight["ok"] = True
        return result, False
    finally:
        flight["event"].set()
        with _LOCAL_SF_LOCK:
            if _LOCAL_SF_INFLIGHT.get(sf_key) is flight:
                _LOCAL_SF_INFLIGHT.pop(sf_key, None)


_ASYNC_SF_INFLIGHT: Dict[Tuple[int, str, str], Dict[str, Any]] = {}


async def async_redis_singleflight_or_run(
    namespace: str,
    key: str,
    compute_coro_fn: Callable[[], Awaitable[Any]],
    *,
    ttl_sec: int = 3600,
    lock_ttl_sec: int = 45,
    wait_timeout: float = 15.0,
    poll_interval: float = 0.05,
    should_cache: Optional[Callable[[Any], bool]] = None,
    bypass_cache: bool = False,
) -> Tuple[Any, bool]:
    """
    Non-blocking async cross-worker singleflight + Redis cache helper for FastAPI routes.
    Runs Redis I/O via `asyncio.to_thread` and polls with `await asyncio.sleep` so the
    event loop NEVER blocks under concurrent multi-user load.
    Returns `(result, from_cache)`.
    """
    cache_ok = should_cache or (lambda val: val is not None)
    if not bypass_cache:
        hit = await asyncio.to_thread(redis_cache_get, namespace, key)
        if hit is not None:
            return hit, True

    r = await asyncio.to_thread(get_redis_client)
    if r is not None:
        lock_key = f"engbot:sf:lock:{namespace}:{key}"
        token = f"{os.getpid()}:{uuid.uuid4().hex[:12]}"
        acquired = False
        try:
            acquired = bool(await asyncio.to_thread(lambda: r.set(lock_key, token, nx=True, ex=max(5, int(lock_ttl_sec)))))
        except Exception:
            _inc_redis_stat("errors")
            acquired = False
            r = None

        if r is not None and not acquired:
            _inc_redis_stat("singleflight_waits")
            deadline = time.monotonic() + max(0.05, float(wait_timeout))
            sleep_s = max(0.01, min(0.25, float(poll_interval)))
            while time.monotonic() < deadline:
                if not bypass_cache:
                    hit = await asyncio.to_thread(redis_cache_get, namespace, key)
                    if hit is not None:
                        _inc_redis_stat("singleflight_coalesced")
                        return hit, True
                try:
                    if await asyncio.to_thread(lambda: r.set(lock_key, token, nx=True, ex=max(5, int(lock_ttl_sec)))):
                        acquired = True
                        break
                except Exception:
                    _inc_redis_stat("errors")
                    break
                await asyncio.sleep(sleep_s)

            if not acquired and not bypass_cache:
                hit = await asyncio.to_thread(redis_cache_get, namespace, key)
                if hit is not None:
                    _inc_redis_stat("singleflight_coalesced")
                    return hit, True

        if r is not None and acquired:
            try:
                if not bypass_cache:
                    hit = await asyncio.to_thread(redis_cache_get, namespace, key)
                    if hit is not None:
                        _inc_redis_stat("singleflight_coalesced")
                        return hit, True
                result = await compute_coro_fn()
                if cache_ok(result):
                    await asyncio.to_thread(redis_cache_set, namespace, key, result, ttl_sec)
                return result, False
            finally:
                await asyncio.to_thread(_release_redis_lock, r, lock_key, token)

        result = await compute_coro_fn()
        if cache_ok(result):
            await asyncio.to_thread(redis_cache_set, namespace, key, result, ttl_sec)
        return result, False

    # Process-local async singleflight fallback when Redis is absent
    if bypass_cache:
        return await compute_coro_fn(), False

    loop_id = id(asyncio.get_running_loop())
    sf_key = (loop_id, namespace, key)
    flight = _ASYNC_SF_INFLIGHT.get(sf_key)
    if flight is None:
        flight = {"event": asyncio.Event(), "result": None, "ok": False}
        _ASYNC_SF_INFLIGHT[sf_key] = flight
        is_owner = True
    else:
        is_owner = False

    if not is_owner:
        try:
            await asyncio.wait_for(flight["event"].wait(), timeout=max(0.05, float(wait_timeout)))
            if flight["ok"]:
                return flight["result"], True
        except asyncio.TimeoutError:
            pass
        return await compute_coro_fn(), False

    try:
        result = await compute_coro_fn()
        if cache_ok(result):
            flight["result"] = result
            flight["ok"] = True
        return result, False
    finally:
        flight["event"].set()
        if _ASYNC_SF_INFLIGHT.get(sf_key) is flight:
            _ASYNC_SF_INFLIGHT.pop(sf_key, None)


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


# ── Reusable Thread-Safe Bounded TTL + LRU In-Memory Cache ───────────────────
class BoundedTTLCache:
    """Thread-safe bounded LRU cache with proactive TTL eviction so workers never leak RAM."""

    def __init__(self, max_entries: int = 128, ttl_seconds: float = 3600.0):
        self.max_entries = max(1, int(max_entries))
        self.ttl_seconds = max(1.0, float(ttl_seconds))
        self._lock = threading.Lock()
        self._store: "OrderedDict[str, Tuple[float, Any]]" = OrderedDict()
        self.hits = 0
        self.misses = 0
        self.evictions = 0

    def _purge_expired_locked(self, now: float) -> None:
        expired_keys = [k for k, (exp, _) in self._store.items() if exp <= now]
        for k in expired_keys:
            self._store.pop(k, None)
            self.evictions += 1

    def get(self, key: str) -> Optional[Any]:
        now = time.monotonic()
        with self._lock:
            item = self._store.get(key)
            if item is None:
                self.misses += 1
                return None
            expires_at, val = item
            if expires_at <= now:
                self._store.pop(key, None)
                self.evictions += 1
                self.misses += 1
                return None
            self._store.move_to_end(key)
            self.hits += 1
            return val

    def set(self, key: str, value: Any, ttl_seconds: Optional[float] = None) -> None:
        now = time.monotonic()
        ttl = self.ttl_seconds if ttl_seconds is None else max(0.01, float(ttl_seconds))
        with self._lock:
            self._purge_expired_locked(now)
            self._store[key] = (now + ttl, value)
            self._store.move_to_end(key)
            while len(self._store) > self.max_entries:
                self._store.popitem(last=False)
                self.evictions += 1

    def delete(self, key: str) -> None:
        with self._lock:
            self._store.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
            self.hits = 0
            self.misses = 0
            self.evictions = 0

    def __len__(self) -> int:
        with self._lock:
            return len(self._store)

    def stats(self) -> Dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            self._purge_expired_locked(now)
            total = self.hits + self.misses
            return {
                "entries": len(self._store),
                "max_entries": self.max_entries,
                "ttl_seconds": self.ttl_seconds,
                "hits": self.hits,
                "misses": self.misses,
                "evictions": self.evictions,
                "hit_rate_pct": round((self.hits / total) * 100.0, 1) if total else 0.0,
            }


_CACHE_PROVIDERS_LOCK = threading.Lock()
_CACHE_STATS_PROVIDERS: Dict[str, Callable[[], Dict[str, Any]]] = {}


def register_cache_stats_provider(name: str, provider: Callable[[], Dict[str, Any]]) -> None:
    """Register a lightweight telemetry callback included in `/api/health` under `caches`."""
    with _CACHE_PROVIDERS_LOCK:
        _CACHE_STATS_PROVIDERS[str(name)] = provider


# ── Distributed Redis + Bounded LRU Token Bucket Rate Limiter ────────────────
class TokenBucketLimiter:
    """
    Cross-worker per-client token bucket rate limiter:
    - Uses an atomic Redis Lua token bucket when Redis is connected so all 4 Uvicorn
      workers enforce a single shared quota per IP/user instead of 4x loose limits.
    - Seamlessly falls back to a bounded in-memory LRU table with idle TTL eviction
      when Redis is absent, disabled, or transiently unreachable.
    """

    def __init__(self, max_clients: int = 2048, idle_ttl_seconds: float = 3600.0, redis_client: Any = None):
        self._lock = threading.Lock()
        self._buckets: "OrderedDict[Tuple[str, str], Tuple[float, float]]" = OrderedDict()
        self._max_clients = max(16, int(max_clients))
        self._idle_ttl_seconds = max(60.0, float(idle_ttl_seconds))
        self._explicit_redis = redis_client
        self.dropped_total = 0
        self.redis_checks_total = 0
        self.redis_dropped_total = 0
        self.redis_fallback_total = 0

    def _get_redis(self) -> Any:
        if self._explicit_redis is not None:
            return self._explicit_redis
        return get_redis_client()

    def _allow_redis(
        self,
        r: Any,
        scope: str,
        client_id: str,
        capacity: float,
        refill_per_sec: float,
    ) -> Optional[Tuple[bool, float]]:
        now = time.time()
        rkey = f"engbot:rl:{scope}:{client_id or 'unknown'}"
        ttl = max(60, int(capacity / max(0.01, refill_per_sec)) + 60)

        # Path A: Atomic Lua script on real Redis (single RTT, zero cross-worker races)
        if hasattr(r, "eval"):
            try:
                res = r.eval(_REDIS_TOKEN_BUCKET_LUA, 1, rkey, capacity, refill_per_sec, now, ttl)
                if isinstance(res, (list, tuple)) and len(res) >= 2:
                    allowed = bool(int(res[0]))
                    retry_after = round(float(res[1]), 1) if not allowed else 0.0
                    with self._lock:
                        self.redis_checks_total += 1
                        if not allowed:
                            self.dropped_total += 1
                            self.redis_dropped_total += 1
                    return allowed, retry_after
            except (AttributeError, NotImplementedError):
                pass
            except Exception:
                _inc_redis_stat("errors")
                return None

        # Path B: Pure-Python Redis hash fallback for lightweight mock clients without Lua eval
        if hasattr(r, "hmget") and hasattr(r, "hset"):
            try:
                with self._lock:
                    raw_tokens, raw_ts = r.hmget(rkey, "tokens", "ts")
                    if raw_tokens is None or raw_ts is None:
                        tokens = float(capacity)
                        last = now
                    else:
                        tokens = float(raw_tokens)
                        last = float(raw_ts)
                        tokens = min(float(capacity), tokens + max(0.0, now - last) * float(refill_per_sec))
                    if tokens >= 1.0:
                        tokens -= 1.0
                        allowed = True
                        retry_after = 0.0
                    else:
                        allowed = False
                        retry_after = round(max(1.0, (1.0 - tokens) / max(0.01, float(refill_per_sec))), 1)
                    r.hset(rkey, mapping={"tokens": str(tokens), "ts": str(now)})
                    if hasattr(r, "expire"):
                        r.expire(rkey, ttl)
                    self.redis_checks_total += 1
                    if not allowed:
                        self.dropped_total += 1
                        self.redis_dropped_total += 1
                    return allowed, retry_after
            except Exception:
                _inc_redis_stat("errors")
                return None

        return None

    def _allow_memory(self, scope: str, client_id: str, capacity: float, refill_per_sec: float) -> Tuple[bool, float]:
        now = time.monotonic()
        bkey = (scope, client_id or "unknown")
        with self._lock:
            entry = self._buckets.get(bkey)
            if entry is None:
                tokens = capacity
                last = now
            else:
                tokens, last = entry
                if now - last > self._idle_ttl_seconds:
                    tokens = capacity
                else:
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

    def allow(
        self,
        scope: str,
        client_id: str,
        capacity: float,
        refill_per_sec: float,
        *,
        force: bool = False,
    ) -> Tuple[bool, float]:
        """Returns (allowed, retry_after_seconds)."""
        if not force and (is_testing_env() or os.environ.get("ENGBOT_DISABLE_RATE_LIMIT") == "1"):
            return True, 0.0
        r = self._get_redis()
        if r is not None:
            redis_res = self._allow_redis(r, scope, client_id, capacity, refill_per_sec)
            if redis_res is not None:
                return redis_res
            with self._lock:
                self.redis_fallback_total += 1
        return self._allow_memory(scope, client_id, capacity, refill_per_sec)

    def stats(self) -> Dict[str, Any]:
        backend = "redis" if self._get_redis() is not None else "memory"
        with self._lock:
            return {
                "backend": backend,
                "tracked_buckets": len(self._buckets),
                "max_clients": self._max_clients,
                "dropped_total": self.dropped_total,
                "redis_checks_total": self.redis_checks_total,
                "redis_dropped_total": self.redis_dropped_total,
                "redis_fallback_total": self.redis_fallback_total,
            }


_RateLimiter = TokenBucketLimiter
RATE_LIMITER = TokenBucketLimiter()


# ── Event-Loop Lag & Live Concurrency Telemetry ──────────────────────────────
class RuntimeMetrics:
    """Lightweight worker-local HTTP concurrency & asyncio event-loop lag tracker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.in_flight_requests = 0
        self.peak_in_flight_requests = 0
        self.total_requests = 0
        self.shed_503_total = 0
        self.event_loop_lag_ms = 0.0
        self.event_loop_max_lag_ms = 0.0
        self.event_loop_samples = 0

    def on_request_start(self) -> None:
        with self._lock:
            self.in_flight_requests += 1
            self.total_requests += 1
            if self.in_flight_requests > self.peak_in_flight_requests:
                self.peak_in_flight_requests = self.in_flight_requests

    def on_request_end(self) -> None:
        with self._lock:
            self.in_flight_requests = max(0, self.in_flight_requests - 1)

    def record_shed_503(self) -> None:
        with self._lock:
            self.shed_503_total += 1

    def record_loop_lag(self, lag_ms: float) -> None:
        val = max(0.0, float(lag_ms))
        with self._lock:
            self.event_loop_samples += 1
            if self.event_loop_samples == 1:
                self.event_loop_lag_ms = val
            else:
                self.event_loop_lag_ms = round(self.event_loop_lag_ms * 0.7 + val * 0.3, 2)
            if val > self.event_loop_max_lag_ms:
                self.event_loop_max_lag_ms = round(val, 2)

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "lag_ms": round(self.event_loop_lag_ms, 2),
                "max_lag_ms": round(self.event_loop_max_lag_ms, 2),
                "samples": self.event_loop_samples,
                "in_flight_requests": self.in_flight_requests,
                "peak_in_flight_requests": self.peak_in_flight_requests,
                "total_requests": self.total_requests,
                "shed_503_total": self.shed_503_total,
            }


RUNTIME_METRICS = RuntimeMetrics()
_LOOP_MONITOR_TASK: Optional[asyncio.Task] = None


async def start_event_loop_monitor(interval_sec: float = 1.0) -> Optional[asyncio.Task]:
    """Start periodic event-loop lag sampler for this worker."""
    global _LOOP_MONITOR_TASK
    if _LOOP_MONITOR_TASK is not None and not _LOOP_MONITOR_TASK.done():
        return _LOOP_MONITOR_TASK
    step = max(0.1, float(interval_sec))

    async def _sampler() -> None:
        try:
            while True:
                t0 = time.perf_counter()
                await asyncio.sleep(step)
                lag_ms = max(0.0, (time.perf_counter() - t0 - step) * 1000.0)
                RUNTIME_METRICS.record_loop_lag(lag_ms)
        except asyncio.CancelledError:
            return

    _LOOP_MONITOR_TASK = asyncio.create_task(_sampler())
    return _LOOP_MONITOR_TASK


async def stop_event_loop_monitor() -> None:
    """Stop periodic event-loop lag sampler cleanly on worker shutdown."""
    global _LOOP_MONITOR_TASK
    task = _LOOP_MONITOR_TASK
    _LOOP_MONITOR_TASK = None
    if task is not None and not task.done():
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:
            pass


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
    """Return live concurrency, bulkhead, Redis, cache, rate-limiter, and event-loop telemetry."""
    redis_stats = get_redis_stats()
    caches_map: Dict[str, Any] = {
        "translation": TRANSLATION_CACHE.stats(),
    }
    with _CACHE_PROVIDERS_LOCK:
        providers = list(_CACHE_STATS_PROVIDERS.items())
    for name, fn in providers:
        try:
            caches_map[name] = fn()
        except Exception:
            pass
    return {
        "status": "ok",
        "pid": os.getpid(),
        "cpu_count": _CPU_COUNT,
        "redis_connected": bool(redis_stats["connected"]),
        "redis": redis_stats,
        "bulkheads": {
            "local_llm": LOCAL_LLM_BULKHEAD.stats(),
            "ocr_cpu": OCR_CPU_BULKHEAD.stats(),
            "ffmpeg": FFMPEG_BULKHEAD.stats(),
            "cloud_api": CLOUD_API_BULKHEAD.stats(),
        },
        "translation_cache": caches_map["translation"],
        "caches": caches_map,
        "rate_limiter": RATE_LIMITER.stats(),
        "event_loop": RUNTIME_METRICS.stats(),
    }
