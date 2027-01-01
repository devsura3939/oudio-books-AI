from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
import asyncio
import binascii
import concurrent.futures
import hashlib
import httpx
import json
import math
import os
import secrets
import shutil
import threading
import time
import traceback
import urllib.error
from typing import Any, Dict, List, Optional, Tuple
from pathlib import Path
import re

from fastapi import FastAPI, File, UploadFile, HTTPException, BackgroundTasks, Request, Response
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.config import (
    UPLOAD_DIR, AUDIO_DIR, STATIC_DIR, DEFAULT_VOICE, DEFAULT_RATE, DEFAULT_PITCH
)
from app.models import (
    BookData, Chapter, TTSVoice, TTSGenerateRequest,
    ChapterUpdateRequest, PreviewVoiceRequest
)
from app.pdf_processor import extract_pdf_data
from app.tts_engine import (
    get_available_voices, synthesize_text_to_file,
    generate_voice_preview, synthesize_single_speech, PREVIEW_DIR
)
from app.storage import (
    save_book_session, get_book_session, tag_mp3_metadata,
    create_book_zip_package, sanitize_filename,
    book_lock, recover_stale_chapters,
    is_safe_storage_segment, safe_book_audio_dir
)
from app.image_processor import (
    score_image_sharpness, select_best_burst_frame,
    enhance_page_image, image_to_jpeg_bytes
)
from app.translation_engine import translate_text
from app.transcription_engine import is_cacheable_ocr, transcribe_audio_bytes, transcribe_audio_file, transcribe_image_bytes
from app.editions import build_router as build_editions_router
from app.supabase_bridge import (
    check_supabase_health, get_admin_session, fetch_supabase_books,
    generate_recovery_link, verify_supabase_jwt, ADMIN_EMAIL, ADMIN_USER_ID
)
from app.training_engine import (
    load_active_pack,
    verify_key, open_training_session, get_training_context,
    propose_training_rules, finish_training_session, load_active_pack,
    load_benchmark_cases, evaluate_pack, DEFAULT_DEV_KEY,
    ENGINE_ARCHITECTURE_AND_TRAINING_GUIDE_MD,
    get_training_guide_json, get_training_guide_markdown,
    generate_new_training_key
)
from app.server_stats import get_full_server_stats
from app import web_assets
from app import runtime_guard as _runtime_guard
from app.runtime_guard import (
    get_async_http_client,
    close_http_clients,
    get_genai_client,
    LOCAL_LLM_BULKHEAD,
    OCR_CPU_BULKHEAD,
    FFMPEG_BULKHEAD,
    CLOUD_API_BULKHEAD,
    TRANSLATE_BULKHEAD,
    GEMINI_CIRCUIT_BREAKER,
    GOOGLE_TRANSLATE_COOLDOWN,
    RATE_LIMITER,
    RUNTIME_METRICS,
    BoundedTTLCache,
    extract_client_ip,
    get_google_translate_pacer_status,
    get_runtime_health,
    is_testing_env,
    redis_singleflight_or_run,
    async_redis_singleflight_or_run,
    register_cache_stats_provider,
    start_event_loop_monitor,
    stop_event_loop_monitor,
)
import base64
from io import BytesIO

from contextlib import asynccontextmanager

_OCR_BULKHEAD_WAIT_SEC = float(os.environ.get("ENGBOT_OCR_BULKHEAD_WAIT_SEC", "8.0"))
_FFMPEG_BULKHEAD_WAIT_SEC = float(os.environ.get("ENGBOT_FFMPEG_BULKHEAD_WAIT_SEC", "6.0"))
_TRANSLATE_BULKHEAD_WAIT_SEC = float(os.environ.get("ENGBOT_TRANSLATE_BULKHEAD_WAIT_SEC", "6.0"))
_TRANSLATE_TIMEOUT_SEC = float(os.environ.get("ENGBOT_TRANSLATE_TIMEOUT_SEC", "95.0"))
_GLOSSARY_TIMEOUT_SEC = float(os.environ.get("ENGBOT_GLOSSARY_TIMEOUT_SEC", "35.0"))
_MAX_UPLOAD_BYTES = max(1, int(os.environ.get("ENGBOT_MAX_UPLOAD_MB", "100"))) * 1024 * 1024

_TRANSLATE_EXECUTOR_LOCK = threading.Lock()
_TRANSLATE_EXECUTOR: Optional[concurrent.futures.ThreadPoolExecutor] = None


class _TranslateBulkheadBusyError(Exception):
    """Raised when TRANSLATE_BULKHEAD remains saturated beyond wait_timeout."""


def _get_translate_executor() -> concurrent.futures.ThreadPoolExecutor:
    """Dedicated bounded executor so heavy big-book translations never starve default asyncio.to_thread reads."""
    global _TRANSLATE_EXECUTOR
    if _TRANSLATE_EXECUTOR is None:
        with _TRANSLATE_EXECUTOR_LOCK:
            if _TRANSLATE_EXECUTOR is None:
                _TRANSLATE_EXECUTOR = concurrent.futures.ThreadPoolExecutor(
                    max_workers=max(2, TRANSLATE_BULKHEAD.limit),
                    thread_name_prefix="engbot-translate",
                )
    return _TRANSLATE_EXECUTOR


def _close_translate_executor() -> None:
    global _TRANSLATE_EXECUTOR
    with _TRANSLATE_EXECUTOR_LOCK:
        ex = _TRANSLATE_EXECUTOR
        _TRANSLATE_EXECUTOR = None
    if ex is not None:
        try:
            ex.shutdown(wait=False)
        except Exception:
            pass


async def _run_in_translate_bulkhead(
    fn,
    *args,
    wait_timeout: float,
    exec_timeout: float,
):
    """Acquire TRANSLATE_BULKHEAD without blocking the event loop and execute with a hard timeout."""
    deadline = time.monotonic() + max(0.05, float(wait_timeout))
    acquired = TRANSLATE_BULKHEAD.try_acquire()
    while not acquired and time.monotonic() < deadline:
        await asyncio.sleep(0.05)
        acquired = TRANSLATE_BULKHEAD.try_acquire()
    if not acquired:
        TRANSLATE_BULKHEAD.record_rejected()
        raise _TranslateBulkheadBusyError("Translation workers saturated")

    def _wrapped():
        try:
            return fn(*args)
        finally:
            TRANSLATE_BULKHEAD.release()

    loop = asyncio.get_running_loop()
    try:
        fut = loop.run_in_executor(_get_translate_executor(), _wrapped)
    except Exception:
        TRANSLATE_BULKHEAD.release()
        raise
    return await asyncio.wait_for(fut, timeout=max(0.1, float(exec_timeout)))
_MAX_IMAGE_B64_BYTES = max(1, int(os.environ.get("ENGBOT_MAX_IMAGE_MB", "25"))) * 1024 * 1024
_MAX_AUDIO_B64_BYTES = max(1, int(os.environ.get("ENGBOT_MAX_AUDIO_MB", "50"))) * 1024 * 1024
_MAX_TTS_CHARS = int(os.environ.get("ENGBOT_MAX_TTS_CHARS", "20000"))

_OCR_CACHE = BoundedTTLCache(
    max_entries=int(os.environ.get("ENGBOT_OCR_CACHE_MAX", "128")),
    ttl_seconds=float(os.environ.get("ENGBOT_OCR_CACHE_TTL", "3600")),
)
_GLOSSARY_CACHE = BoundedTTLCache(
    max_entries=int(os.environ.get("ENGBOT_GLOSSARY_CACHE_MAX", "128")),
    ttl_seconds=float(os.environ.get("ENGBOT_GLOSSARY_CACHE_TTL", "3600")),
)
register_cache_stats_provider("ocr", _OCR_CACHE.stats)
register_cache_stats_provider("glossary", _GLOSSARY_CACHE.stats)


def _etag_matches(if_none_match: Optional[str], etag: str) -> bool:
    """RFC 9110 weak/strong ETag matcher supporting `W/"..."`, multi-tag lists, and `*`."""
    if not if_none_match or not etag:
        return False
    target = etag.strip()
    if target.startswith(("W/", "w/")):
        target = target[2:].strip()
    for raw_tag in if_none_match.split(","):
        tag = raw_tag.strip()
        if not tag:
            continue
        if tag == "*":
            return True
        if tag.startswith(("W/", "w/")):
            tag = tag[2:].strip()
        if tag == target:
            return True
    return False


async def _read_json_dict(req: Request, *, allow_empty: bool = False) -> Dict[str, Any]:
    """Parse JSON request body into a dict, returning HTTP 400 on malformed or non-object payloads."""
    raw = await req.body()
    if not raw or not raw.strip():
        if allow_empty:
            return {}
        raise HTTPException(status_code=400, detail="Request body must be valid JSON.")
    try:
        parsed = json.loads(raw)
    except Exception:
        raise HTTPException(status_code=400, detail="Malformed JSON request body.")
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="JSON request body must be an object.")
    return parsed


def _parse_int(
    value: Any,
    default: int,
    *,
    minimum: Optional[int] = None,
    maximum: Optional[int] = None,
    field: str = "value",
) -> int:
    if value is None or value == "":
        result = default
    elif isinstance(value, bool):
        raise HTTPException(status_code=400, detail=f"Invalid integer for '{field}'.")
    else:
        try:
            result = int(value)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"Invalid integer for '{field}'.")
    if minimum is not None and result < minimum:
        result = minimum
    if maximum is not None and result > maximum:
        result = maximum
    return result


def _parse_float(
    value: Any,
    default: float,
    *,
    minimum: Optional[float] = None,
    maximum: Optional[float] = None,
    field: str = "value",
) -> float:
    if value is None or value == "":
        result = default
    elif isinstance(value, bool):
        raise HTTPException(status_code=400, detail=f"Invalid number for '{field}'.")
    else:
        try:
            result = float(value)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"Invalid number for '{field}'.")
    if not math.isfinite(result):
        raise HTTPException(status_code=400, detail=f"Invalid number for '{field}'.")
    if minimum is not None and result < minimum:
        result = minimum
    if maximum is not None and result > maximum:
        result = maximum
    return result


def _decode_base64_payload(
    raw_value: Any,
    *,
    default_mime: str,
    max_bytes: int,
    field: str = "data",
) -> Tuple[bytes, str]:
    """Safely decode raw base64 or `data:<mime>;base64,<data>` with strict 400/413 error handling."""
    if not isinstance(raw_value, str) or not raw_value.strip():
        raise HTTPException(status_code=400, detail=f"Missing or invalid {field}.")
    payload = raw_value.strip()
    mime_type = default_mime
    if payload.startswith("data:"):
        if "," not in payload:
            raise HTTPException(status_code=400, detail=f"Malformed data URL in {field}.")
        header, b64_data = payload.split(",", 1)
        if ":" in header:
            extracted_mime = header.split(":", 1)[1].split(";", 1)[0].strip()
            if extracted_mime:
                mime_type = extracted_mime
    elif "," in payload:
        header, b64_data = payload.split(",", 1)
        if "audio/" in header or "image/" in header:
            if ":" in header:
                extracted_mime = header.split(":", 1)[1].split(";", 1)[0].strip()
                if extracted_mime:
                    mime_type = extracted_mime
    else:
        b64_data = payload

    b64_clean = b64_data.strip()
    if not b64_clean:
        raise HTTPException(status_code=400, detail=f"Empty base64 payload in {field}.")
    # Pre-check encoded size before allocating decoded buffer (~4/3 expansion + whitespace tolerance)
    if len(b64_clean) > int(max_bytes * 1.45) + 64:
        raise HTTPException(
            status_code=413,
            detail=f"{field} exceeds maximum allowed size ({max_bytes // (1024 * 1024)} MB).",
        )
    try:
        decoded = base64.b64decode(b64_clean, validate=False)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail=f"Invalid base64 encoding in {field}.")
    if not decoded:
        raise HTTPException(status_code=400, detail=f"Empty decoded payload in {field}.")
    if len(decoded) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"{field} exceeds maximum allowed size ({max_bytes // (1024 * 1024)} MB).",
        )
    return decoded, mime_type


def _enforce_rate_limit(req: Request, scope: str, capacity: float, refill_per_sec: float) -> None:
    allowed, retry_after = RATE_LIMITER.allow(scope, extract_client_ip(req), capacity, refill_per_sec)
    if not allowed:
        retry_sec = int(max(1, math.ceil(retry_after)))
        raise HTTPException(
            status_code=429,
            detail=f"Too many concurrent {scope} requests. Retry after {retry_sec}s.",
            headers={"Retry-After": str(retry_sec)},
        )


@asynccontextmanager
async def _lifespan(app_instance: FastAPI):
    testing = bool(os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("TESTING"))
    audio_workers = []
    if not testing:
        from app import audio_jobs, audio_notifications
        await asyncio.to_thread(audio_jobs.initialize)
        audio_workers = [asyncio.create_task(audio_jobs.work()) for _ in range(2)]
        audio_workers.append(asyncio.create_task(audio_notifications.work()))
        # Warm Redis connection off the event loop and start lightweight lag telemetry
        asyncio.create_task(asyncio.to_thread(_runtime_guard.get_redis_client))
        await start_event_loop_monitor(1.0)
    if not (testing or os.environ.get("ENGBOT_SKIP_NLLB_WARMUP")):
        def _warm_native_translation():
            from app.nllb_translator import get_nllb_status, translate_with_nllb
            # Only the locally installed quantized engine. No download or remote request.
            if get_nllb_status()["backend"] == "ctranslate2":
                translate_with_nllb("Good morning.", "en", "ka")
        asyncio.create_task(asyncio.to_thread(_warm_native_translation))
    if not (testing or os.environ.get("ENGBOT_SKIP_OLLAMA_WARMUP")):
        async def _warm():
            try:
                await asyncio.sleep(1.5)
                ollama_url = os.environ.get("KONA_OLLAMA_URL", "http://127.0.0.1:11434/v1/chat/completions")
                model = os.environ.get("KONA_MODEL", "kona2-small-3.8B:latest")
                client = get_async_http_client()
                await client.post(ollama_url, json={
                    "model": model,
                    "messages": [{"role": "user", "content": "ok"}],
                    "max_tokens": 1,
                    "keep_alive": "24h",
                    "stream": False
                }, timeout=60.0)
            except Exception:
                pass
        asyncio.create_task(_warm())
    try:
        yield
    finally:
        for worker in audio_workers:
            worker.cancel()
        await asyncio.gather(*audio_workers, return_exceptions=True)
        await stop_event_loop_monitor()
        await close_http_clients()
        _close_translate_executor()

app = FastAPI(
    title="PDF to High-Quality Audiobook Studio",
    description="Convert any PDF eBook to a studio-grade audiobook with natural neural voices.",
    version="1.48.0",
    lifespan=_lifespan
)

# Explicit trusted CORS origins (never combine wildcard "*" with credentials=True)
_ALLOWED_CORS_ORIGINS = [
    origin.strip()
    for origin in os.environ.get(
        "ENGBOT_CORS_ORIGINS",
        "https://devsura3939.github.io,https://92.5.71.162.sslip.io,http://localhost:8000,http://127.0.0.1:8000,http://localhost:8001,http://127.0.0.1:8001,http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]

# Mount static files (HTML, CSS, JS)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# Compression, cache headers, content-hashed asset URLs and PWA routes (/sw.js, /manifest.webmanifest)
web_assets.install(app)


class UnhandledErrorJSONMiddleware:
    """
    Pure ASGI safety net running INSIDE CORSMiddleware so unexpected 500 exceptions
    still return clean JSON AND preserve browser CORS headers + X-Process-Time-Ms
    instead of escaping to Starlette's bare ServerErrorMiddleware without CORS.
    """

    def __init__(self, app_asgi) -> None:
        self.app = app_asgi

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def send_wrapper(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as exc:
            if response_started:
                raise
            print(f"[UnhandledErrorJSONMiddleware] {scope.get('method', '')} {scope.get('path', '')}: {exc}")
            traceback.print_exc()
            resp = JSONResponse({"detail": "Internal server error"}, status_code=500)
            await resp(scope, receive, send)


class APIGZipMiddleware:
    """
    Pure ASGI GZip compression wrapper for JSON/text `/api/*` endpoints using FastAPI's
    `GZipMiddleware(minimum_size=800, compresslevel=5)`.
    Explicitly skips SSE streams, Range requests, and already-compressed audio/zip binary
    responses so streaming and MP3 playback stay fast, unbuffered, and byte-exact.
    """

    _SKIP_EXACT = frozenset({"/api/admin/editions/audio/transfer", "/api/tts", "/api/book/recap/stream"})
    _SKIP_PREFIXES = ("/api/audio/", "/api/progress/", "/api/download/zip/", "/api/v1/")

    def __init__(self, app_asgi, minimum_size: int = 800, compresslevel: int = 5) -> None:
        self.app = app_asgi
        self._gzip = GZipMiddleware(app_asgi, minimum_size=minimum_size, compresslevel=compresslevel)

    @classmethod
    def _should_compress_api(cls, scope: dict) -> bool:
        path: str = scope.get("path", "")
        if not path.startswith("/api/"):
            return False
        if scope.get("method") == "OPTIONS":
            return False
        if path in cls._SKIP_EXACT or path.startswith(cls._SKIP_PREFIXES):
            return False
        for name, _value in scope.get("headers", []):
            if name == b"range":
                return False
        return True

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and self._should_compress_api(scope):
            await self._gzip(scope, receive, send)
        else:
            await self.app(scope, receive, send)


class RequestMetricsAndPolicyMiddleware:
    """
    Zero-buffering pure ASGI middleware (100% SSE-safe!) providing:
    - `X-Process-Time-Ms` server timing header on every HTTP response.
    - Live in-flight concurrency & 503 load-shedding counters for `/api/health`.
    - Strict `Cache-Control: no-store` enforcement on `/api/admin/*`, `/api/supabase/*`,
      `/api/v1/*`, and `/api/settings/ai-key`.
    """

    _NO_STORE_PREFIXES = ("/api/admin/", "/api/supabase/", "/api/v1/", "/api/book/",
                          "/api/progress/", "/api/embeddinggemma/", "/api/library/")
    _NO_STORE_EXACT = frozenset({"/api/settings/ai-key"})

    def __init__(self, app_asgi) -> None:
        self.app = app_asgi

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path: str = scope.get("path", "")
        enforce_no_store = path.startswith(self._NO_STORE_PREFIXES) or path in self._NO_STORE_EXACT
        start = time.perf_counter()
        RUNTIME_METRICS.on_request_start()

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                headers = MutableHeaders(scope=message)
                headers["X-Process-Time-Ms"] = f"{elapsed_ms:.2f}"
                if enforce_no_store:
                    headers["Cache-Control"] = "no-store"
                if message.get("status") == 503:
                    RUNTIME_METRICS.record_shed_503()
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            RUNTIME_METRICS.on_request_end()


# Starlette middleware order is LIFO (last added = outermost):
# RequestMetricsAndPolicyMiddleware -> CORSMiddleware -> APIGZipMiddleware -> UnhandledErrorJSONMiddleware -> web_assets -> routes
# Keeping CORSMiddleware outside GZip and UnhandledErrorJSONMiddleware guarantees 400/401/403/413/422/429/500/503
# responses always include browser CORS headers.
app.add_middleware(UnhandledErrorJSONMiddleware)
app.add_middleware(APIGZipMiddleware, minimum_size=800, compresslevel=5)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_ALLOWED_CORS_ORIGINS,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Process-Time-Ms", "ETag", "Retry-After"],
)
app.add_middleware(RequestMetricsAndPolicyMiddleware)

# Progress subscribers: dict of book_id -> list of bounded asyncio.Queue
_PROGRESS_SUBSCRIBERS: Dict[str, List[asyncio.Queue]] = {}
_MAX_PROGRESS_BOOKS = 256
_MAX_PROGRESS_SUBS_PER_BOOK = 64
_MAX_PROGRESS_QUEUE_SIZE = 256

def broadcast_progress(book_id: str, payload: dict):
    """Broadcast progress update to all SSE listeners of book_id."""
    subs = _PROGRESS_SUBSCRIBERS.get(book_id)
    if not subs:
        return
    dead = None
    for q in list(subs):
        try:
            q.put_nowait(payload)
        except Exception:
            # Queue is full, closed, or broken: drop the subscriber so the list
            # cannot grow without bound across long-lived sessions.
            if dead is None:
                dead = []
            dead.append(q)
    if dead:
        for q in dead:
            if q in subs:
                subs.remove(q)
        if not subs:
            _PROGRESS_SUBSCRIBERS.pop(book_id, None)

@app.get("/")
async def serve_index(request: Request):
    return web_assets.render_index(request)


@app.get("/api/health")
async def health_check():
    """Fast non-blocking liveness & multi-user resource health telemetry."""
    return JSONResponse(get_runtime_health())

@app.get("/api/ready")
async def readiness():
    """Check required coordination separately from optional local capabilities."""
    from app.ollama_client import get_ollama_base_url

    def ping_redis():
        client = _runtime_guard.get_redis_client()
        return bool(client and client.ping())

    async def redis_ready():
        try:
            return await asyncio.wait_for(asyncio.to_thread(ping_redis), 1.5)
        except Exception:
            return False

    async def ollama_ready():
        try:
            url = f"{get_ollama_base_url().rstrip('/')}/api/tags"
            response = await get_async_http_client().get(url, timeout=1.5)
            return response.is_success and bool(response.json().get("models"))
        except Exception:
            return False

    redis_ok, ollama_ok = await asyncio.gather(redis_ready(), ollama_ready())
    required_redis = bool(os.environ.get("REDIS_URL"))
    ready = redis_ok or not required_redis
    return JSONResponse({
        "status": "ready" if ready else "degraded",
        "redis": {"required": required_redis, "ready": redis_ok},
        "ollama_models_available": ollama_ok,
        "ffmpeg_available": bool(shutil.which("ffmpeg")),
        "tesseract_available": bool(shutil.which("tesseract")),
    }, status_code=200 if ready else 503, headers={"Cache-Control": "no-store"})


@app.get("/api/engine-pack")
async def get_engine_pack(language: str = "ka"):
    if language not in ("ka", "en"):
        raise HTTPException(status_code=400, detail="Unsupported engine pack language")
    return JSONResponse(await asyncio.to_thread(load_active_pack, language),
                        headers={"Cache-Control": "no-cache"})


@app.get("/api/voices", response_model=List[TTSVoice])
async def list_voices(request: Request):
    """List all available Neural Voices with ETag & long-lived cache headers."""
    voices = await get_available_voices()
    payload = [v.model_dump() if hasattr(v, "model_dump") else v for v in voices]
    raw_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    etag = '"' + hashlib.sha1(raw_bytes).hexdigest()[:16] + '"'
    cache_headers = {
        "ETag": etag,
        "Cache-Control": "public, max-age=3600, stale-while-revalidate=86400",
    }
    if _etag_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=cache_headers)
    return Response(content=raw_bytes, media_type="application/json", headers=cache_headers)

@app.post("/api/voices/preview")
async def preview_voice(req: Request):
    """Generate audio sample preview for a given voice or narrator preset."""
    try:
        body = await _read_json_dict(req, allow_empty=True)
        target_preset = body.get("preset") or None
        target_voice = body.get("voice") or None
        target_text = body.get("text")
        target_rate = body.get("rate")
        target_pitch = body.get("pitch")
        url = await generate_voice_preview(
            voice=target_voice,
            text=target_text,
            rate=target_rate,
            pitch=target_pitch,
            preset=target_preset,
        )
        return {"preview_url": url}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/tts")
@app.get("/api/tts")
async def tts_endpoint(
    req: Request,
    text: Optional[str] = None,
    preset: Optional[str] = None,
    voice: Optional[str] = None,
    rate: Optional[str] = None,
    pitch: Optional[str] = None,
    lang: Optional[str] = None
):
    """
    High-performance, zero-friction single-sentence Neural TTS endpoint.
    Produces high-fidelity audio (MP3) for Georgian, English, and international books.
    Works seamlessly across mobile browsers (Android/iOS) without Web Speech API limits.
    """
    _enforce_rate_limit(req, "tts", capacity=120.0, refill_per_sec=3.0)
    try:
        body: Dict[str, Any] = {}
        if req.method == "POST":
            body = await _read_json_dict(req, allow_empty=True)

        target_text = body.get("text") or text or ""
        target_text = str(target_text).strip()
        if not target_text:
            raise HTTPException(status_code=400, detail="Text is required for TTS synthesis")
        if len(target_text) > _MAX_TTS_CHARS:
            raise HTTPException(status_code=400, detail=f"Text exceeds {_MAX_TTS_CHARS} character limit for TTS")

        target_preset = body.get("preset") or preset or ""
        target_voice = body.get("voice") or voice or ""
        target_rate = body.get("rate") if body.get("rate") is not None else rate
        target_pitch = body.get("pitch") if body.get("pitch") is not None else pitch
        target_lang = body.get("lang") or body.get("language") or lang or ""

        audio_bytes = await synthesize_single_speech(
            text=target_text,
            preset=target_preset,
            voice=target_voice,
            rate=target_rate,
            pitch=target_pitch,
            lang=target_lang
        )
        etag = '"' + hashlib.sha1(audio_bytes).hexdigest()[:16] + '"'
        tts_headers = {
            "Content-Type": "audio/mpeg",
            "ETag": etag,
            "Cache-Control": "public, max-age=604800",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": "*",
        }
        if req.method == "GET" and _etag_matches(req.headers.get("if-none-match"), etag):
            return Response(status_code=304, headers=tts_headers)

        return Response(
            content=audio_bytes,
            media_type="audio/mpeg",
            headers=tts_headers,
        )
    except HTTPException:
        raise
    except Exception as e:
        print(f"[api/tts] Synthesis failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/tts/timed")
async def tts_timed_endpoint(req: Request):
    """
    Synthesizes MP3 audio plus Edge-TTS native WordBoundary / SentenceBoundary timestamps
    (in milliseconds) for karaoke word highlighting and multi-sentence paragraph playback.
    """
    _enforce_rate_limit(req, "tts_timed", capacity=60.0, refill_per_sec=1.5)
    try:
        from app.tts_engine import synthesize_speech_with_timings
        body = await _read_json_dict(req)
        target_text = str(body.get("text") or "").strip()
        if not target_text:
            raise HTTPException(status_code=400, detail="Text is required for timed TTS synthesis")
        if len(target_text) > 4000:
            raise HTTPException(status_code=400, detail="Text exceeds 4000 character limit for timed TTS")

        result = await synthesize_speech_with_timings(
            text=target_text,
            preset=body.get("preset") or "",
            voice=body.get("voice") or "",
            rate=body.get("rate"),
            pitch=body.get("pitch"),
            lang=body.get("lang") or body.get("language") or "",
        )
        return JSONResponse(result)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[api/tts/timed] Synthesis failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/book/glossary")
async def build_book_glossary_endpoint(req: Request):
    """
    Extracts a compact Per-Book Literary Bible / Glossary (recurring character names,
    places, domain terms, and tone) plus Whole-Chapter Discourse Context summary to keep
    translation terminology and polysemes consistent across chapters.
    Protected by bounded in-memory TTL cache + 24h cross-worker Redis singleflight cache.
    """
    _enforce_rate_limit(req, "glossary", capacity=30.0, refill_per_sec=0.5)
    try:
        from app.translation_engine import build_book_glossary
        from app.chapter_context import build_chapter_context_brief
        body = await _read_json_dict(req)
        title = str(body.get("title") or "").strip()
        sample_text = str(body.get("sample_text") or body.get("text") or "").strip()
        chapter_sample = str(body.get("full_chapter_sample") or body.get("chapter_text") or sample_text).strip()
        target_lang = str(body.get("target_lang") or "ka").strip().lower()
        force_refresh = bool(body.get("force_refresh", False))
        api_key = (
            body.get("api_key")
            or req.headers.get("x-goog-api-key")
            or req.headers.get("x-gemini-key")
            or os.environ.get("GEMINI_API_KEY")
        )
        if not sample_text:
            raise HTTPException(status_code=400, detail="sample_text is required")

        clipped_sample = sample_text[:40000]
        clipped_chapter = chapter_sample[:24000]
        glossary_cache_key = hashlib.sha256(
            f"{title}|{target_lang}|{clipped_sample}|{clipped_chapter}".encode("utf-8")
        ).hexdigest()[:32]

        def _compute_or_get_glossary():
            if not force_refresh:
                local_hit = _GLOSSARY_CACHE.get(glossary_cache_key)
                if isinstance(local_hit, dict):
                    out = dict(local_hit)
                    out["cached"] = True
                    return out

            def _compute():
                result = build_book_glossary(
                    title=title,
                    sample_text=clipped_sample,
                    target_lang=target_lang,
                    api_key=api_key,
                )
                if clipped_chapter:
                    brief = build_chapter_context_brief(
                        clipped_chapter,
                        source_lang="en" if target_lang == "ka" else "ka",
                        target_lang=target_lang,
                        book_title=title,
                        book_glossary=result,
                    )
                    result["chapter_context"] = {
                        "pov_tense": brief["pov_tense"],
                        "domain": brief["domain"],
                        "register": brief["register"],
                        "tv_guidance": brief["tv_guidance"],
                        "allcaps_names": brief["allcaps_names"],
                        "character_genders": brief.get("character_genders") or {},
                        "polysemes": [
                            {
                                "lemma": p["lemma"],
                                "ka": p["ka"],
                                "contrast": p["contrast"]["ka"] if p.get("contrast") else None,
                            }
                            for p in brief["polysemes"]
                        ],
                        "brief_text": brief["brief_text"],
                    }
                return result

            payload, from_cache = redis_singleflight_or_run(
                "glossary",
                glossary_cache_key,
                _compute,
                ttl_sec=86400,
                lock_ttl_sec=30,
                wait_timeout=12.0,
                should_cache=lambda d: isinstance(d, dict) and ("terms" in d or "glossary" in d),
                bypass_cache=force_refresh,
            )
            if isinstance(payload, dict):
                _GLOSSARY_CACHE.set(glossary_cache_key, payload)
                out = dict(payload)
                if from_cache:
                    out["cached"] = True
                return out
            return payload

        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(_compute_or_get_glossary),
                timeout=_GLOSSARY_TIMEOUT_SEC,
            )
            return JSONResponse(result)
        except asyncio.TimeoutError:
            from app.translation_engine import extract_book_glossary_hint
            hint = extract_book_glossary_hint(clipped_sample, max_terms=20)
            fallback_payload: Dict[str, Any] = {
                "title": title or "",
                "target_lang": target_lang,
                "tone": hint["tone"],
                "terms": hint["terms"],
                "mappings": {},
                "engine": "deterministic_timeout_fallback",
                "timed_out": True,
            }
            if clipped_chapter:
                brief = build_chapter_context_brief(
                    clipped_chapter,
                    source_lang="en" if target_lang == "ka" else "ka",
                    target_lang=target_lang,
                    book_title=title,
                    book_glossary=fallback_payload,
                )
                fallback_payload["chapter_context"] = {
                    "pov_tense": brief["pov_tense"],
                    "domain": brief["domain"],
                    "register": brief["register"],
                    "tv_guidance": brief["tv_guidance"],
                    "allcaps_names": brief["allcaps_names"],
                    "character_genders": brief.get("character_genders") or {},
                    "polysemes": [
                        {
                            "lemma": p["lemma"],
                            "ka": p["ka"],
                            "contrast": p["contrast"]["ka"] if p.get("contrast") else None,
                        }
                        for p in brief["polysemes"]
                    ],
                    "brief_text": brief["brief_text"],
                }
            return JSONResponse(fallback_payload)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/server-translate")
@app.post("/api/translate")
async def server_translate(req: Request):
    """
    Lightweight, high-speed server-side translation with per-request isolation,
    whole-chapter discourse context, rolling bilingual anchor, NLLB-200 + Kona2 hybrid
    power-up routing, bounded LRU caching, in-flight coalescing, dedicated bulkhead
    isolation (never starves book/health/TTS reads), and structured quota/retry metadata.
    """
    from app.translation_engine import build_translation_engine_status

    allowed, rl_retry_after = RATE_LIMITER.allow("translate", extract_client_ip(req), 90.0, 2.0)
    if not allowed:
        retry_sec = int(max(1, math.ceil(rl_retry_after)))
        rl_status = build_translation_engine_status("rate_limited", success=False)
        rl_status["retry_after_sec"] = retry_sec
        return JSONResponse(
            {
                "detail": f"Too many concurrent translate requests. Retry after {retry_sec}s.",
                "retry_after_sec": retry_sec,
                "degraded_fallback": False,
                "quota_exhausted_engines": rl_status["quota_exhausted_engines"],
                "engine_status": rl_status,
            },
            status_code=429,
            headers={"Retry-After": str(retry_sec)},
        )
    try:
        body = await _read_json_dict(req)
        text = str(body.get("text") or "")
        source_lang = body.get("source_lang", "auto")
        target_lang = body.get("target_lang", "ka")
        api_key = body.get("api_key") or req.headers.get("x-goog-api-key") or req.headers.get("x-gemini-key") or os.environ.get("GEMINI_API_KEY")
        gemini_model = body.get("gemini_model") or req.headers.get("x-gemini-model")
        checker_url = os.environ.get("PC_LM_STUDIO_URL")
        checker_model = body.get("checker_model")
        context_before = body.get("context_before") or body.get("before") or ""
        context_after = body.get("context_after") or body.get("after") or ""
        prefer_engine = body.get("prefer_engine") or body.get("engine") or req.headers.get("x-prefer-engine")
        task_tier = body.get("task_tier") or body.get("tier") or req.headers.get("x-task-tier") or "auto"
        native_only = body.get("native_only") is True
        force_server = native_only or bool(body.get("force_server", False))
        force_model = str(body.get("force_model") or req.headers.get("x-force-model") or "").strip() or None
        if force_model and force_model.lower() in ("nllb", "nllb-200", "nllb-200-600m", "hybrid_nllb_kona", "nllb_hybrid", "translategemma_hybrid"):
            prefer_engine = force_model.lower()
            force_model = None
        pref_low = str(prefer_engine or "").lower()
        if force_server or force_model or pref_low in (
            "google", "server_google", "neural_google",
            "nllb", "nllb-200", "nllb-200-600m", "nllb_200", "server_nllb",
            "hybrid_nllb_kona", "nllb_hybrid", "nllb+kona", "nllb+kona2",
            "translategemma", "translategemma:4b", "translategemma_hybrid",
        ):
            api_key = None
        book_id = body.get("book_id") or body.get("doc_id")
        memory_id = None
        if book_id and req.headers.get("authorization"):
            claims = await asyncio.to_thread(_extract_verified_claims, req)
            if claims and claims.get("sub"):
                scope = json.dumps([str(claims["sub"]), str(book_id)], ensure_ascii=False)
                memory_id = hashlib.sha256(scope.encode("utf-8")).hexdigest()

        req_ctx = {
            "before": context_before,
            "after": context_after,
            "checker_url": checker_url,
            "checker_model": checker_model,
            "prefer_engine": prefer_engine,
            "gemini_model": gemini_model,
            "task_tier": task_tier,
            "force_server": force_server,
            "native_only": native_only,
            "force_model": force_model,
            "complexity": body.get("complexity"),
            "book_id": memory_id,
            "book_title": body.get("book_title") or "",
            "glossary": body.get("glossary"),
            "chapter_context": body.get("chapter_context"),
            "full_chapter_sample": body.get("full_chapter_sample") or body.get("chapter_text"),
            "prev_en": body.get("prev_en"),
            "prev_ka": body.get("prev_ka"),
            "hybrid_polish": bool(body.get("hybrid_polish", False)),
            "use_nllb_reference": bool(body.get("use_nllb_reference", False)),
        }
        try:
            result = await _run_in_translate_bulkhead(
                lambda: translate_text(
                    text,
                    source_lang=source_lang,
                    target_lang=target_lang,
                    api_key=api_key,
                    request_context=req_ctx,
                ),
                wait_timeout=_TRANSLATE_BULKHEAD_WAIT_SEC,
                exec_timeout=_TRANSLATE_TIMEOUT_SEC,
            )
        except _TranslateBulkheadBusyError:
            busy_status = build_translation_engine_status(
                "busy",
                api_key=api_key,
                gemini_model=gemini_model,
                prefer_engine=str(prefer_engine or ""),
                force_model=force_model,
                success=False,
            )
            retry_sec = int(max(3, min(15, math.ceil(max(4.0, busy_status.get("google_cooldown_sec", 0.0))))))
            busy_status["retry_after_sec"] = retry_sec
            return JSONResponse(
                {
                    "detail": "Translation workers are temporarily busy. Please retry shortly.",
                    "retry_after_sec": retry_sec,
                    "degraded_fallback": False,
                    "quota_exhausted_engines": busy_status["quota_exhausted_engines"],
                    "engine_status": busy_status,
                },
                status_code=503,
                headers={"Retry-After": str(retry_sec)},
            )
        except asyncio.TimeoutError:
            to_status = build_translation_engine_status(
                "timeout",
                api_key=api_key,
                gemini_model=gemini_model,
                prefer_engine=str(prefer_engine or ""),
                force_model=force_model,
                success=False,
            )
            retry_sec = int(max(5, min(20, math.ceil(max(5.0, to_status.get("google_cooldown_sec", 0.0))))))
            to_status["retry_after_sec"] = retry_sec
            return JSONResponse(
                {
                    "detail": "Translation request timed out waiting on upstream engine. Please retry.",
                    "retry_after_sec": retry_sec,
                    "degraded_fallback": True,
                    "quota_exhausted_engines": to_status["quota_exhausted_engines"],
                    "engine_status": to_status,
                },
                status_code=503,
                headers={"Retry-After": str(retry_sec)},
            )

        if isinstance(result, dict):
            payload_out = dict(result)
            if "engine_status" not in payload_out:
                eng_status = build_translation_engine_status(
                    str(payload_out.get("engine") or ""),
                    api_key=api_key,
                    gemini_model=gemini_model,
                    prefer_engine=str(prefer_engine or ""),
                    force_model=force_model,
                    success=bool(payload_out.get("success", True)),
                )
                payload_out["engine_status"] = eng_status
                payload_out.setdefault("degraded_fallback", eng_status["degraded_fallback"])
                payload_out.setdefault("quota_exhausted_engines", eng_status["quota_exhausted_engines"])
                payload_out.setdefault("retry_after_sec", eng_status["retry_after_sec"])
            return JSONResponse(payload_out)
        return JSONResponse(result)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/settings/ai-status")
@app.get("/api/ai/engines")
async def get_ai_status():
    """Returns availability, installed/hot server Ollama models, NLLB-200 status, and structured AI engines list."""
    from app.translation_engine import get_kona_circuit_status, get_gemini_circuit_status
    from app.ollama_client import (
        get_installed_ollama_models,
        get_loaded_ollama_models,
        is_translategemma_model,
        select_local_model,
    )
    from app.nllb_translator import get_nllb_status
    gemini_key = os.environ.get("GEMINI_API_KEY", "")
    en_model = os.environ.get("ENGBOT_EN_LLM_MODEL", "qwen3.5:4b")
    ka_model = os.environ.get("ENGBOT_KA_LLM_MODEL") or os.environ.get("KONA_MODEL", "kona2-small-3.8B:latest")

    def _collect_ai_status():
        kc = get_kona_circuit_status()
        gc = get_gemini_circuit_status(api_key=gemini_key, model="gemini-2.5-flash")
        gp = get_google_translate_pacer_status()
        ns = get_nllb_status()
        inst: List[str] = []
        load: List[str] = []
        vis = ""
        if not _runtime_guard.is_testing_env():
            try:
                inst = sorted(get_installed_ollama_models())
                load = sorted(get_loaded_ollama_models())
                vis = select_local_model(vision=True) or ""
            except Exception:
                pass
        return kc, gc, gp, ns, inst, load, vis

    kona_circuit, gemini_circuit, google_pacer, nllb_status, installed_models, loaded_models, vision_model = await asyncio.to_thread(_collect_ai_status)
    translategemma_model = next((m for m in installed_models if is_translategemma_model(m)), "")
    loaded_set = set(loaded_models)
    engines_list: List[Dict[str, Any]] = [
        {
            "id": "kona2-small-3.8B",
            "label": "Kona2 3.8B (Georgian Literary Specialist)",
            "role": "ka_literary",
            "default": not bool(gemini_key),
            "available": True,
            "loaded": any("kona" in m.lower() for m in loaded_set),
        },
        {
            "id": "nllb-200-600m",
            "label": "Meta NLLB-200 600M (CTranslate2 int8 EN↔KA)",
            "role": "nmt_fast",
            "default": False,
            "available": bool(nllb_status["available"]),
            "loaded": bool(nllb_status["loaded"]),
            "backend": nllb_status["backend"],
        },
        {
            "id": "hybrid_nllb_kona",
            "label": "Hybrid Power-Up (NLLB-200 Grounding + Kona2 Literary Polish)",
            "role": "hybrid_translate",
            "default": False,
            "available": bool(nllb_status["available"]),
            "loaded": bool(nllb_status["loaded"]) and any("kona" in m.lower() for m in loaded_set),
        },
    ]
    if translategemma_model:
        engines_list.append({
            "id": translategemma_model,
            "label": f"TranslateGemma ({translategemma_model} · Opt-In)",
            "role": "translate_opt_in",
            "default": False,
            "available": True,
            "loaded": translategemma_model in loaded_set,
        })
    if gemini_key:
        engines_list.insert(0, {
            "id": "gemini-2.5-flash",
            "label": "Google Gemini 2.5 Flash (Cloud Frontier)",
            "role": "cloud_frontier",
            "default": True,
            "available": True,
            "loaded": True,
            "circuit_open": bool(gemini_circuit.get("open", False)),
            "cooldown_remaining_sec": float(gemini_circuit.get("remaining_seconds", 0.0)),
        })
    return JSONResponse({
        "gemini_configured": bool(gemini_key),
        "gemini_model": "gemini-2.5-flash",
        "server_ollama_url": os.environ.get("KONA_OLLAMA_URL", "http://127.0.0.1:11434/v1/chat/completions"),
        "primary_engine": "gemini-2.5-flash" if gemini_key else "kona2-small-3.8B",
        "installed_ollama_models": installed_models,
        "loaded_ollama_models": loaded_models,
        "vision_model": vision_model,
        "en_model": en_model,
        "ka_model": ka_model,
        "translation_model": ka_model,
        "translategemma_available": bool(translategemma_model),
        "translategemma_model": translategemma_model,
        "nllb_available": bool(nllb_status["available"]),
        "nllb_backend": nllb_status["backend"],
        "nllb_model": nllb_status["model"],
        "nllb_status": nllb_status,
        "engines": engines_list,
        "kona_circuit": kona_circuit,
        "gemini_circuit": gemini_circuit,
        "google_translate_pacer": google_pacer,
    })


@app.post("/api/admin/kona-reset")
@app.post("/api/settings/kona-reset")
async def reset_kona_endpoint(req: Request):
    """Manually resets the Kona translation circuit breaker (admin-only in production)."""
    if not await _is_admin_request_async(req):
        raise HTTPException(status_code=403, detail="Admin authorization required.")
    from app.translation_engine import reset_kona_circuit
    return JSONResponse(await asyncio.to_thread(reset_kona_circuit))


@app.post("/api/settings/ai-key")
async def save_ai_key(req: Request):
    """
    Saves and activates the Gemini API key in memory and persists to .env on the server.
    Restricted to verified administrator accounts so anonymous users cannot overwrite server keys.
    """
    if not await _is_admin_request_async(req):
        raise HTTPException(status_code=403, detail="Admin authorization required to update server AI key.")
    try:
        body = await _read_json_dict(req)
        key = str(body.get("gemini_api_key") or body.get("api_key") or "").strip()
        if not key:
            raise HTTPException(status_code=400, detail="API key is required")
        if any(ord(ch) < 32 for ch in key) or len(key) > 512:
            raise HTTPException(status_code=400, detail="Invalid API key format")

        os.environ["GEMINI_API_KEY"] = key
        GEMINI_CIRCUIT_BREAKER.reset(api_key=key)

        def _persist_env_key() -> bool:
            env_paths = [
                Path("/home/ubuntu/oudio-books-AI/.env"),
                Path.cwd() / ".env"
            ]
            for env_path in env_paths:
                try:
                    content = ""
                    if env_path.exists():
                        content = env_path.read_text(encoding="utf-8")
                    if "GEMINI_API_KEY=" in content:
                        new_content = re.sub(r'GEMINI_API_KEY=.*', lambda _: f'GEMINI_API_KEY={key}', content)
                    else:
                        new_content = content.rstrip() + f"\nGEMINI_API_KEY={key}\n"
                    env_path.write_text(new_content, encoding="utf-8")
                    return True
                except Exception as write_err:
                    print(f"[api/settings/ai-key] Notice writing to {env_path}: {write_err}")
            return False

        persisted = await asyncio.to_thread(_persist_env_key)

        return JSONResponse({
            "success": True,
            "gemini_configured": True,
            "persisted": persisted,
            "message": "Gemini API key successfully saved and activated"
        })
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


_OLLAMA_PS_LOCK = threading.Lock()
_OLLAMA_PS_CACHE: Dict[str, Any] = {"ts": 0.0, "initialized": False, "models": set()}
_RECAP_CACHE_LOCK = threading.Lock()
_RECAP_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_RECAP_CACHE_MAX = 128
_RECAP_CACHE_TTL = 3600.0
_RECAP_CACHE_STATS: Dict[str, int] = {"hits": 0, "misses": 0, "evictions": 0}


def _recap_cache_stats() -> Dict[str, Any]:
    now = time.time()
    with _RECAP_CACHE_LOCK:
        expired = [k for k, (ts, _) in _RECAP_CACHE.items() if now - ts >= _RECAP_CACHE_TTL]
        for k in expired:
            _RECAP_CACHE.pop(k, None)
            _RECAP_CACHE_STATS["evictions"] += 1
        hits = _RECAP_CACHE_STATS["hits"]
        misses = _RECAP_CACHE_STATS["misses"]
        total = hits + misses
        return {
            "entries": len(_RECAP_CACHE),
            "max_entries": _RECAP_CACHE_MAX,
            "ttl_seconds": _RECAP_CACHE_TTL,
            "hits": hits,
            "misses": misses,
            "evictions": _RECAP_CACHE_STATS["evictions"],
            "hit_rate_pct": round((hits / total) * 100.0, 1) if total else 0.0,
        }


register_cache_stats_provider("recap", _recap_cache_stats)


def _get_loaded_ollama_models() -> set:
    """Inspect which Ollama models are currently hot in RAM (cached 5s with lock) to avoid cold-swap stalls."""
    now = time.monotonic()
    with _OLLAMA_PS_LOCK:
        if _OLLAMA_PS_CACHE["initialized"] and now - _OLLAMA_PS_CACHE["ts"] < 5.0:
            return set(_OLLAMA_PS_CACHE["models"])
        ollama_base = os.environ.get("KONA_OLLAMA_URL", "http://127.0.0.1:11434/v1/chat/completions")
        ps_url = ollama_base.split("/v1/")[0].rstrip("/") + "/api/ps"
        models = set()
        try:
            from app.runtime_guard import get_sync_http_client
            resp = get_sync_http_client().get(ps_url, timeout=1.5)
            if resp.status_code == 200:
                data = resp.json()
                for item in data.get("models", []) or []:
                    name = str(item.get("name") or item.get("model") or "").strip()
                    if name:
                        models.add(name)
        except Exception:
            pass
        _OLLAMA_PS_CACHE["ts"] = time.monotonic()
        _OLLAMA_PS_CACHE["initialized"] = True
        _OLLAMA_PS_CACHE["models"] = models
        return set(models)


def _pick_server_llm_model(
    language: str = "en",
    task_type: str = "general",
    requested_model: Optional[str] = None,
) -> str:
    """
    Choose the best local Ollama LLM for the requested language & task without triggering
    unnecessary cold model swaps on a 4-core ARM server:
    - Georgian ('ka') prefers ENGBOT_KA_LLM_MODEL / kona2-small-3.8B (or gemma4 if configured).
    - English ('en') analysis/recap prefers qwen3.5:4b -> qwen2.5:3b when already hot in RAM
      or explicitly configured via ENGBOT_EN_LLM_MODEL, otherwise stays on the hot model.
    """
    if requested_model and str(requested_model).strip():
        return str(requested_model).strip()

    ka_model = (os.environ.get("ENGBOT_KA_LLM_MODEL") or os.environ.get("KONA_MODEL") or "kona2-small-3.8B:latest").strip()
    en_env = os.environ.get("ENGBOT_EN_LLM_MODEL", "").strip()
    lang = str(language or "en").strip().lower()[:2]

    if lang == "ka":
        return ka_model

    if task_type in ("recap", "analysis", "summary"):
        if en_env:
            return en_env
        loaded = _get_loaded_ollama_models()
        for pref in ("qwen3.5:4b", "qwen3.5", "qwen2.5:3b", "qwen2.5", "gemma4:e4b"):
            for m in loaded:
                if m == pref or m.startswith(pref):
                    return m
        # Check installed models if dual-model residency is enabled
        if int(os.environ.get("OLLAMA_MAX_LOADED_MODELS", "1") or "1") >= 2:
            from app.ollama_client import get_installed_ollama_models
            installed = get_installed_ollama_models()
            for pref in ("qwen3.5:4b", "qwen3.5", "qwen2.5:3b", "gemma4:e4b"):
                for m in installed:
                    if m == pref or m.startswith(pref):
                        return m
        if not loaded:
            return ka_model

    return ka_model


def _condense_excerpt_for_llm(excerpt: str, max_chars: int = 1200) -> str:
    """
    Condense a book passage strictly on COMPLETE sentence boundaries (never slicing mid-word!)
    keeping the opening hook + recent anchor sentences within a fast 3B-4B CPU token budget.
    """
    text = re.sub(r'\s+', ' ', (excerpt or "")).strip()
    if not text:
        return ""
    if len(text) <= max_chars:
        return text

    sentences = [s.strip() for s in re.split(r'(?<=[.!?…])\s+', text) if len(s.strip()) >= 12]
    if len(sentences) <= 2:
        # Fallback: word-boundary slice (never mid-word)
        cut = text[-max_chars:]
        first_space = cut.find(" ")
        return cut[first_space + 1:].strip() if 0 < first_space < 40 else cut.strip()

    # Keep first 1-2 sentences for context + as many recent sentences as fit cleanly in budget
    head_parts = [sentences[0]]
    head_len = len(sentences[0])
    tail_budget = max(300, max_chars - head_len - 10)
    tail_parts: List[str] = []
    used = 0
    for s in reversed(sentences[1:]):
        if used + len(s) + 1 <= tail_budget:
            tail_parts.append(s)
            used += len(s) + 1
        elif not tail_parts:
            tail_parts.append(s[:tail_budget].rsplit(" ", 1)[0])
            break
        else:
            break
    tail_parts.reverse()
    if len(tail_parts) == len(sentences) - 1:
        return " ".join(head_parts + tail_parts)
    return " ".join(head_parts) + " [...] " + " ".join(tail_parts)


def _count_scripts(text: str) -> Tuple[int, int]:
    ka = len(re.findall(r'[\u10A0-\u10FF\u1C90-\u1CBF]', text or ""))
    en = len(re.findall(r'[A-Za-z]', text or ""))
    return ka, en


async def _run_server_llm_completion(
    prompt: str,
    system_prompt: str = "",
    *,
    language: str = "en",
    task_type: str = "general",
    task_tier: str = "auto",
    api_key: str = "",
    temperature: float = 0.25,
    max_tokens: int = 600,
    requested_model: Optional[str] = None,
    json_mode: bool = False,
) -> Tuple[Optional[str], str]:
    """
    Unified non-blocking LLM execution layer for AI actions (recaps, analysis, smart Q&A, translation):
    1. Cloud Gemini Flash when an API key is configured/provided (fastest ~1.5-3s).
    2. Local server-side Ollama small LLMs (kona2-small-3.8B for Georgian, qwen3.5:4b /
       kona2-small-3.8B for English) protected by LOCAL_LLM_BULKHEAD so every user gets
       genuine LLM comprehension without requiring personal API keys.
    """
    async def _try_ollama(model_override: Optional[str] = None) -> Tuple[Optional[str], str]:
        model_name = model_override or await asyncio.to_thread(_pick_server_llm_model, language, task_type, requested_model)
        from app.ollama_client import ollama_chat
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        is_long_task = task_type in ("translate", "proofread", "review", "qa") or len(prompt) > 1000
        ollama_max_tokens = min(max_tokens, 1800) if is_long_task else min(max_tokens, 640)
        try:
            content, short_eng = await asyncio.to_thread(
                lambda: ollama_chat(
                    messages,
                    model=model_name,
                    language=language,
                    task_type=task_type,
                    priority="express",
                    temperature=temperature,
                    max_tokens=ollama_max_tokens,
                    think=False,
                    timeout=75.0,
                )
            )
            if content:
                return content, short_eng
        except Exception as e:
            print(f"[server_llm] Ollama ({model_name}) attempt note: {e}")
        return None, ""

    # Tier 1: Gemini Frontier / Flash when API key is available & circuit breaker is closed
    if api_key:
        gemini_model = (
            os.environ.get("GEMINI_FAST_MODEL", "gemini-2.5-flash")
            if task_tier in ("small", "fast")
            else os.environ.get("GEMINI_QUALITY_MODEL", "gemini-2.5-flash")
        )
        if not GEMINI_CIRCUIT_BREAKER.is_open(api_key, gemini_model):
            def _run_genai_sdk():
                with CLOUD_API_BULKHEAD.acquire(timeout=15.0) as acquired:
                    if not acquired:
                        return None
                    from google import genai
                    client = get_genai_client(genai, api_key, timeout_ms=22000)
                    if client is None:
                        return None
                    config = {"temperature": temperature, "max_output_tokens": max_tokens}
                    if system_prompt:
                        config["system_instruction"] = system_prompt
                    if json_mode:
                        config["response_mime_type"] = "application/json"
                    if "2.5" in gemini_model and task_type in ("translate", "proofread", "recap", "glossary"):
                        config["thinking_config"] = {"thinking_budget": 0}
                    try:
                        resp = client.models.generate_content(
                            model=gemini_model,
                            contents=prompt,
                            config=config,
                        )
                    except Exception as sdk_inner_err:
                        if GEMINI_CIRCUIT_BREAKER.record_failure(api_key, gemini_model, error=sdk_inner_err) is not None:
                            return None
                        if "thinking_config" in config:
                            config.pop("thinking_config", None)
                            resp = client.models.generate_content(
                                model=gemini_model,
                                contents=prompt,
                                config=config,
                            )
                        else:
                            raise
                    return resp.text.strip() if resp and getattr(resp, "text", None) else None

            try:
                text_out = await asyncio.to_thread(_run_genai_sdk)
                if text_out:
                    return text_out, gemini_model
            except Exception as sdk_err:
                GEMINI_CIRCUIT_BREAKER.record_failure(api_key, gemini_model, error=sdk_err)
                print(f"[server_llm] Genai SDK attempt: {sdk_err}, trying REST fallback...")

            if not GEMINI_CIRCUIT_BREAKER.is_open(api_key, gemini_model):
                try:
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{gemini_model}:generateContent?key={api_key}"
                    gen_cfg = {
                        "temperature": temperature,
                        "maxOutputTokens": max_tokens,
                    }
                    if json_mode:
                        gen_cfg["responseMimeType"] = "application/json"
                    if "2.5" in gemini_model and task_type in ("translate", "proofread", "recap", "glossary"):
                        gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
                    payload = {
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": gen_cfg,
                    }
                    if system_prompt:
                        payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
                    resp = await get_async_http_client().post(url, json=payload, timeout=22.0)
                    if resp.status_code == 400 and "thinkingConfig" in gen_cfg:
                        gen_cfg.pop("thinkingConfig", None)
                        resp = await get_async_http_client().post(url, json=payload, timeout=22.0)
                    if resp.status_code in (429, 503):
                        GEMINI_CIRCUIT_BREAKER.record_failure(
                            api_key,
                            gemini_model,
                            status_code=resp.status_code,
                            response_text=resp.text,
                            retry_after=resp.headers.get("retry-after"),
                        )
                    elif resp.status_code == 200:
                        data = resp.json()
                        cands = data.get("candidates", [])
                        if cands and cands[0].get("content", {}).get("parts", []):
                            cand_text = cands[0]["content"]["parts"][0].get("text", "").strip()
                            if cand_text:
                                return cand_text, gemini_model
                except Exception as rest_err:
                    GEMINI_CIRCUIT_BREAKER.record_failure(api_key, gemini_model, error=rest_err)
                    print(f"[server_llm] Gemini REST attempt failed: {rest_err}")

    # Tier 2: Local server-side Ollama LLM (zero-swap language-aware selection)
    primary_model = await asyncio.to_thread(_pick_server_llm_model, language, task_type, requested_model)
    text_out, eng = await _try_ollama(primary_model)
    if text_out:
        return text_out, eng

    # Fallback to secondary local model if primary wasn't available
    ka_model = os.environ.get("KONA_MODEL", "kona2-small-3.8B:latest").strip()
    if primary_model != ka_model:
        text_out, eng = await _try_ollama(ka_model)
        if text_out:
            return text_out, eng

    return None, ""


@app.post("/api/translate/grok")
async def grok_translation(req: Request):
    """Authenticated translation relay. Never forward client URLs, headers or tool definitions."""
    _enforce_rate_limit(req, "grok_translation", capacity=20.0, refill_per_sec=0.5)
    if not await _is_authenticated_request_async(req):
        raise HTTPException(status_code=401, detail="Sign in to use Grok.")
    key = req.headers.get("x-grok-key", "").strip()
    if not re.fullmatch(r"[!-~]{12,512}", key):
        raise HTTPException(status_code=400, detail="Check the Grok API key.")
    body = await _read_json_dict(req)
    prompt = body.get("prompt")
    system = body.get("system") or "Return only the requested JSON."
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 48000 or not isinstance(system, str) or len(system) > 8000:
        raise HTTPException(status_code=400, detail="Invalid translation prompt.")
    limit = _parse_int(body.get("max_tokens"), 4096, minimum=1, maximum=8192, field="max_tokens")
    try:
        response = await get_async_http_client().post(
            "https://api.grok.com/v1/responses",
            headers={"Authorization": "Bearer " + key},
            json={"model": "grok-4.7", "store": False, "reasoning": {"effort": "low"},
                  "max_output_tokens": limit,
                  "input": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]},
            follow_redirects=False,
            timeout=16.0,
        )
        if response.status_code != 200:
            status = response.status_code if response.status_code in (400, 401, 402, 403, 404, 413, 422, 429, 503) else 502
            raise HTTPException(status_code=status, detail="Grok translation request failed.")
        data = response.json()
        complete = data.get("status") == "completed" and not data.get("incomplete_details")
        answer = "".join(
            part["text"] for item in data.get("output", [])
            if item.get("type") == "message" and item.get("role") == "assistant"
            for part in item.get("content", []) if part.get("type") == "output_text"
        ) if complete else ""
        tokens = (data.get("usage") or {}).get("total_tokens")
        return JSONResponse({"text": answer, "usage": {"total_tokens": tokens if isinstance(tokens, int) else 0}},
                            headers={"Cache-Control": "no-store"})
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=502, detail="Grok returned no usable response.") from None


@app.post("/api/ai")
async def server_ai_gateway(req: Request):
    """
    Non-blocking server AI gateway with smart language-aware local/cloud LLM routing,
    shared HTTP connection pooling, and concurrency bulkheads.
    Supports optional `task_tier`, `language` ('en'/'ka'), `task_type`, and `model`.
    """
    _enforce_rate_limit(req, "ai", capacity=45.0, refill_per_sec=1.0)
    try:
        body = await _read_json_dict(req)
        prompt = str(body.get("prompt") or "")
        system_prompt = str(body.get("systemPrompt") or body.get("system_prompt") or "")
        temperature = _parse_float(body.get("temperature"), 0.2, minimum=0.0, maximum=2.0, field="temperature")
        raw_max_tokens = body.get("maxTokens") if body.get("maxTokens") is not None else body.get("max_tokens")
        max_tokens = _parse_int(raw_max_tokens, 8192, minimum=1, maximum=32768, field="max_tokens")
        task_tier = str(body.get("task_tier") or body.get("tier") or "auto").strip().lower()
        language = str(body.get("language") or body.get("lang") or "").strip().lower()[:2]
        task_type = str(body.get("task_type") or "general").strip().lower()
        json_mode = bool(body.get("json_mode") or str(body.get("response_format") or "").lower() == "json")
        combined_head = f"{system_prompt[:400]}\n{prompt[:700]}"
        if task_type == "general" and re.search(
            r"\b(?:translate|proofread|copy\s+editor|translation\s+reviewer|audit\s+the\s+(?:georgian|english)\s+draft)\b",
            combined_head,
            re.IGNORECASE,
        ):
            task_type = "translate"
        if language not in ("en", "ka"):
            if re.search(
                r"(?:into\s+(?:natural\s+)?(?:literary\s+)?georgian|georgian\s+(?:proofreader|draft|translation|copy\s+editor)|\"target\"\s*:\s*\"ka\"|ქართული\s+თარგმან)",
                combined_head,
                re.IGNORECASE,
            ):
                language = "ka"
            else:
                ka_c, en_c = _count_scripts(prompt[:600])
                language = "ka" if ka_c > en_c and ka_c >= 8 else "en"
        force_server = bool(body.get("force_server", False))
        requested_model = str(body.get("force_model") or body.get("model") or "").strip() or None
        api_key = (
            req.headers.get("x-gemini-key")
            or req.headers.get("x-goog-api-key")
            or body.get("api_key")
            or os.environ.get("GEMINI_API_KEY", "")
        ).strip()
        if force_server or (requested_model and not requested_model.lower().startswith("gemini")):
            api_key = ""

        text_out, engine_name = await _run_server_llm_completion(
            prompt=prompt,
            system_prompt=system_prompt,
            language=language,
            task_type=task_type,
            task_tier=task_tier,
            api_key=api_key,
            temperature=temperature,
            max_tokens=max_tokens,
            requested_model=requested_model,
            json_mode=json_mode,
        )
        if text_out:
            return JSONResponse({
                "text": text_out,
                "status": "ok",
                "finish_reason": "stop",
                "choices": [{"finish_reason": "stop", "message": {"content": text_out}}],
                "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": text_out}]}}],
                "engine": engine_name,
                "language": language,
            })

        raise HTTPException(status_code=503, detail="No AI engine currently available on server. Set GEMINI_API_KEY in settings.")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _build_recap_prompts(
    title: str,
    author: str,
    chapter_title: str,
    progress_pct: int,
    condensed: str,
    req_lang: str,
    mode: str,
) -> Tuple[str, str]:
    """Build crisp, high-signal prompts calibrated for both Frontier and 3B-4B CPU LLMs."""
    if req_lang == "ka":
        system_prompt = (
            "შენ ხარ წიგნების გამოცდილი ანალიტიკოსი. უპასუხე მხოლოდ გამართული, ბუნებრივი ქართულით. "
            "გააანალიზე და შეაჯამე აზრი — არ გადმოწერო წინადადებები სიტყვასიტყვით. სპოილერების გარეშე."
        )
        if mode == "key_ideas":
            prompt = (
                f"წიგნი: {title}" + (f" — {author}" if author else "") + f" ({chapter_title or 'თავი'})\n\n"
                "გამოყავი მთავარი აზრები ქართულად, ზუსტად ამ 2 მოკლე ბლოკით:\n"
                "**მთავარი თეზისი** — 1-2 ზუსტი წინადადება ავტორის მთავარ იდეაზე.\n"
                "**საკვანძო დასკვნები** — 3 მოკლე პუნქტი (•) მთავარ არგუმენტებზე ან პრინციპებზე.\n\n"
                f"ტექსტი:\n{condensed}"
            )
        else:
            scope = "წიგნის დასაწყისი" if mode == "overview" else f"{chapter_title or 'მიმდინარე თავი'} ({progress_pct}%)"
            prompt = (
                f"წიგნი: {title}" + (f" — {author}" if author else "") + f" | {scope}\n\n"
                "დაწერე მოკლე, ღრმა AI შეჯამება ქართულად (სპოილერების გარეშე), ზუსტად ამ 3 ბლოკით:\n"
                "**მოკლე შეჯამება** — 2 ლაკონიური წინადადება, რა მოხდა ან რას ხსნის ავტორი.\n"
                "**მთავარი გმირები და იდეები** — 2-3 მოკლე პუნქტი (•).\n"
                "**სად გაჩერდი** — 1 მკაფიო წინადადება, რა მომენტზე შეჩერდა მკითხველი.\n\n"
                f"ტექსტი:\n{condensed}"
            )
        return system_prompt, prompt

    system_prompt = (
        "You are a sharp book analyst. Reply strictly in clear, natural English. "
        "Synthesize meaning in your own words — never copy-paste raw sentences. Zero spoilers."
    )
    if mode == "key_ideas":
        prompt = (
            f"Book: {title}" + (f" by {author}" if author else "") + f" ({chapter_title or 'Section'})\n\n"
            "Extract the core intellectual takeaways in English using these 2 concise sections:\n"
            "**Central Thesis** — 1–2 crisp sentences capturing the author's main argument.\n"
            "**Key Takeaways** — 3 concise bullet points (•) of the sharpest insights or principles.\n\n"
            f"Passage:\n{condensed}"
        )
    else:
        scope = "Opening overview" if mode == "overview" else f"{chapter_title or 'Current Chapter'} ({progress_pct}%)"
        prompt = (
            f"Book: {title}" + (f" by {author}" if author else "") + f" | {scope}\n\n"
            "Write a crisp, insightful, spoiler-free recap in English using these 3 short sections:\n"
            "**Core Recap** — 2 concise sentences synthesizing what happened or what the author argues.\n"
            "**Key Figures & Ideas** — 2–3 short bullet points (•).\n"
            "**Where You Left Off** — 1 clear sentence anchoring where the reader paused.\n\n"
            f"Passage:\n{condensed}"
        )
    return system_prompt, prompt


def _localize_ka_recap_headings(text: str, mode: str = "catch_up") -> str:
    """Ensure Georgian recap headings stay crisp literary Georgian after English->KA bridge."""
    if not text:
        return text
    replacements = [
        (r"\*\*\s*(?:Core Recap|ძირითადი შეჯამება|ძირითადი რეზიუმე)\s*\*\*", "**მოკლე შეჯამება**"),
        (r"\*\*\s*(?:Key Figures\s*&\s*Ideas|Key Figures and Ideas|ძირითადი ფიგურები და იდეები|მთავარი ფიგურები და იდეები)\s*\*\*", "**მთავარი გმირები და იდეები**"),
        (r"\*\*\s*(?:Where You Left Off|სად შეჩერდით|სად გაჩერდით)\s*\*\*", "**სად გაჩერდი**"),
        (r"\*\*\s*(?:Central Thesis|ცენტრალური თეზისი)\s*\*\*", "**მთავარი თეზისი**"),
        (r"\*\*\s*(?:Key Takeaways|ძირითადი დასკვნები)\s*\*\*", "**საკვანძო დასკვნები**"),
        (r"\*\*\s*(?:Bottom Line|საბოლოო დასკვნა|ქვედა ხაზი)\s*\*\*", "**მთავარი აზრი**"),
    ]
    out = text
    for pattern, target in replacements:
        out = re.sub(pattern, target, out, flags=re.IGNORECASE)
    return out


def _get_recap_cache(cache_key: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Thread-safe lookup in bounded _RECAP_CACHE with proactive TTL expiration."""
    cur = time.time() if now is None else now
    with _RECAP_CACHE_LOCK:
        entry = _RECAP_CACHE.get(cache_key)
        if entry is None:
            _RECAP_CACHE_STATS["misses"] += 1
            return None
        ts, payload = entry
        if cur - ts >= _RECAP_CACHE_TTL:
            _RECAP_CACHE.pop(cache_key, None)
            _RECAP_CACHE_STATS["evictions"] += 1
            _RECAP_CACHE_STATS["misses"] += 1
            return None
        _RECAP_CACHE_STATS["hits"] += 1
        return payload


def _put_recap_cache(cache_key: str, ts: float, payload: dict) -> None:
    """Insert into in-memory _RECAP_CACHE while proactively sweeping expired TTL entries and enforcing _RECAP_CACHE_MAX."""
    with _RECAP_CACHE_LOCK:
        expired_keys = [k for k, (entry_ts, _) in _RECAP_CACHE.items() if ts - entry_ts >= _RECAP_CACHE_TTL]
        for k in expired_keys:
            _RECAP_CACHE.pop(k, None)
            _RECAP_CACHE_STATS["evictions"] += 1
        max_cap = max(1, int(_RECAP_CACHE_MAX))
        while len(_RECAP_CACHE) >= max_cap and cache_key not in _RECAP_CACHE:
            oldest_key = min(_RECAP_CACHE, key=lambda k: _RECAP_CACHE[k][0])
            _RECAP_CACHE.pop(oldest_key, None)
            _RECAP_CACHE_STATS["evictions"] += 1
        _RECAP_CACHE[cache_key] = (ts, payload)


@app.post("/api/book/recap")
async def book_recap_endpoint(req: Request):
    """
    Server-side LLM Book Analysis & Spoiler-Free Recap endpoint.
    Supports modes: 'catch_up', 'overview', and 'key_ideas'.
    Uses Gemini Flash (when configured) or local Ollama LLMs (`qwen3.5:4b` / `kona2-small-3.8B`
    / `gemma4`) via native `/api/chat` with `think=False`, cross-worker Redis singleflight cache
    (1h TTL), bounded in-memory LRU+TTL cache, and strict language guard.
    Supports optional `force_server` and `force_model` for admin A/B testing.
    """
    _enforce_rate_limit(req, "book_recap", capacity=40.0, refill_per_sec=0.8)
    try:
        body = await _read_json_dict(req)
        title = str(body.get("title") or "Untitled Book").strip()[:160]
        author = str(body.get("author") or "").strip()[:120]
        chapter_title = str(body.get("chapter_title") or "").strip()[:160]
        progress_pct = _parse_int(body.get("progress_pct"), 0, minimum=0, maximum=100, field="progress_pct")
        mode = str(body.get("mode") or "catch_up").strip().lower()
        if mode not in ("catch_up", "overview", "key_ideas"):
            mode = "catch_up"
        force_refresh = bool(body.get("force_refresh", False))
        force_server = bool(body.get("force_server", False))
        force_model = str(body.get("force_model") or "").strip() or None
        raw_excerpt = str(body.get("excerpt") or body.get("text") or "").strip()
        if not raw_excerpt:
            raise HTTPException(status_code=400, detail="Book excerpt is required for AI recap.")

        req_lang = str(body.get("language") or body.get("lang") or "").strip().lower()[:2]
        if req_lang not in ("en", "ka"):
            ka_c, en_c = _count_scripts(raw_excerpt[:1000])
            req_lang = "ka" if (ka_c > en_c and ka_c >= 12) else "en"

        api_key = (
            req.headers.get("x-gemini-key")
            or req.headers.get("x-goog-api-key")
            or body.get("api_key")
            or os.environ.get("GEMINI_API_KEY", "")
        ).strip()
        if force_server or force_model:
            api_key = ""

        # Compact sentence-aligned excerpt for 3B-4B CPU speed (~1150 chars), wider for Cloud Gemini (~2800 chars)
        condensed = _condense_excerpt_for_llm(raw_excerpt, max_chars=2800 if api_key else 1150)
        route_tag = f"{'srv' if force_server else 'auto'}|{force_model or ''}"
        cache_key = hashlib.sha256(
            json.dumps(["recap-v2", title, author, chapter_title, progress_pct, req_lang, mode, route_tag, condensed], ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:24]

        now = time.time()
        if not force_refresh:
            local_hit = _get_recap_cache(cache_key, now)
            if isinstance(local_hit, dict) and local_hit.get("recap"):
                out = dict(local_hit)
                out["cached"] = True
                return JSONResponse(out)

        async def _compute_recap() -> Dict[str, Any]:
            # Smart High-Quality Local Georgian Pipeline:
            # When no explicit Georgian-native model (e.g. kona2/gemma4) is forced, qwen3.5:4b
            # synthesizes in English and translates/polishes into crisp literary Georgian (~0.2s).
            # When admin explicitly forces kona2-small-3.8B, run it directly for honest comparison!
            force_direct_ka = bool(force_model and any(tag in force_model.lower() for tag in ("kona", "gemma")))
            use_smart_ka_bridge = (
                req_lang == "ka"
                and not api_key
                and not force_direct_ka
                and not _runtime_guard.is_testing_env()
            )
            if use_smart_ka_bridge:
                bridge_excerpt = condensed
                ka_in, en_in = _count_scripts(bridge_excerpt)
                if ka_in > en_in and ka_in >= 12:
                    try:
                        tr_in = await asyncio.to_thread(
                            translate_text, bridge_excerpt, source_lang="ka", target_lang="en"
                        )
                        if tr_in and tr_in.get("success") and tr_in.get("translated"):
                            bridge_excerpt = tr_in["translated"].strip()
                    except Exception:
                        pass
                en_sys, en_prompt = _build_recap_prompts(
                    title, author, chapter_title, progress_pct, bridge_excerpt, "en", mode
                )
                en_recap, engine_name = await _run_server_llm_completion(
                    prompt=en_prompt,
                    system_prompt=en_sys,
                    language="en",
                    task_type="recap",
                    task_tier="fast",
                    api_key="",
                    temperature=0.2,
                    max_tokens=200,
                    requested_model=force_model,
                )
                if not en_recap:
                    raise HTTPException(
                        status_code=503,
                        detail="Server LLM is temporarily busy or unavailable.",
                        headers={"Retry-After": "4"},
                    )
                tr_out = await asyncio.to_thread(
                    translate_text, en_recap, source_lang="en", target_lang="ka"
                )
                recap_text = (tr_out.get("translated", "") if tr_out and tr_out.get("success") else "").strip()
                if recap_text:
                    recap_text = _localize_ka_recap_headings(recap_text, mode)
                    engine_name = f"{engine_name}+ka-literary"
                else:
                    recap_text = en_recap
            else:
                system_prompt, prompt = _build_recap_prompts(
                    title, author, chapter_title, progress_pct, condensed, req_lang, mode
                )
                recap_text, engine_name = await _run_server_llm_completion(
                    prompt=prompt,
                    system_prompt=system_prompt,
                    language=req_lang,
                    task_type="recap",
                    task_tier="fast",
                    api_key=api_key,
                    temperature=0.22,
                    max_tokens=200 if not api_key else 460,
                    requested_model=force_model,
                )
                if not recap_text:
                    raise HTTPException(
                        status_code=503,
                        detail="Server LLM is temporarily busy or unavailable.",
                        headers={"Retry-After": "4"},
                    )

            # Strict script & language verification so English books never return Georgian and vice versa
            ka_out, en_out = _count_scripts(recap_text)
            if req_lang == "ka" and (ka_out < 15 or en_out > ka_out * 1.4):
                try:
                    tr = await asyncio.to_thread(
                        translate_text, recap_text, source_lang="en", target_lang="ka", api_key=api_key or None
                    )
                    if tr and tr.get("success") and tr.get("translated"):
                        recap_text = tr["translated"].strip()
                        engine_name = f"{engine_name}+ka-guard"
                except Exception:
                    pass
            elif req_lang == "en" and ka_out > en_out:
                retry_text, retry_eng = await _run_server_llm_completion(
                    prompt=f"Translate and rewrite the following book recap strictly into clear English:\n\n{recap_text}",
                    system_prompt="Output strictly in English. Zero Georgian characters.",
                    language="en",
                    task_type="recap",
                    task_tier="fast",
                    api_key=api_key,
                    temperature=0.1,
                    max_tokens=320,
                )
                if retry_text and _count_scripts(retry_text)[1] > _count_scripts(retry_text)[0]:
                    recap_text = retry_text
                    engine_name = retry_eng or engine_name

            return {
                "recap": recap_text,
                "text": recap_text,
                "language": req_lang,
                "engine": engine_name,
                "source": "llm",
                "mode": mode,
                "cached": False,
            }

        payload, from_cache = await async_redis_singleflight_or_run(
            "recap",
            cache_key,
            _compute_recap,
            ttl_sec=int(_RECAP_CACHE_TTL),
            lock_ttl_sec=60,
            wait_timeout=18.0,
            should_cache=lambda p: isinstance(p, dict) and bool(p.get("recap")),
            bypass_cache=force_refresh,
        )
        _put_recap_cache(cache_key, now, payload)
        out = dict(payload)
        if from_cache:
            out["cached"] = True
        return JSONResponse(out)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[api/book/recap] Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/book/recap/stream")
async def book_recap_stream_endpoint(req: Request):
    """
    Streaming Server-Sent Events (SSE) Book Analysis & Recap endpoint.
    Streams tokens live from local Ollama `/api/chat` (`think=False`) or returns instant
    cached / Gemini results so users see the first words in ~1.5-2.5s instead of waiting.
    """
    _enforce_rate_limit(req, "book_recap", capacity=40.0, refill_per_sec=0.8)
    from app.ollama_client import ollama_chat_stream

    body = await _read_json_dict(req)
    title = str(body.get("title") or "Untitled Book").strip()[:160]
    author = str(body.get("author") or "").strip()[:120]
    chapter_title = str(body.get("chapter_title") or "").strip()[:160]
    progress_pct = _parse_int(body.get("progress_pct"), 0, minimum=0, maximum=100, field="progress_pct")
    mode = str(body.get("mode") or "catch_up").strip().lower()
    if mode not in ("catch_up", "overview", "key_ideas"):
        mode = "catch_up"
    force_refresh = bool(body.get("force_refresh", False))
    force_server = bool(body.get("force_server", False))
    force_model = str(body.get("force_model") or "").strip() or None
    raw_excerpt = str(body.get("excerpt") or body.get("text") or "").strip()
    if not raw_excerpt:
        raise HTTPException(status_code=400, detail="Book excerpt is required for AI recap.")

    req_lang = str(body.get("language") or body.get("lang") or "").strip().lower()[:2]
    if req_lang not in ("en", "ka"):
        ka_c, en_c = _count_scripts(raw_excerpt[:1000])
        req_lang = "ka" if (ka_c > en_c and ka_c >= 12) else "en"

    api_key = (
        req.headers.get("x-gemini-key")
        or req.headers.get("x-goog-api-key")
        or body.get("api_key")
        or os.environ.get("GEMINI_API_KEY", "")
    ).strip()
    if force_server or force_model:
        api_key = ""

    condensed = _condense_excerpt_for_llm(raw_excerpt, max_chars=2800 if api_key else 1150)
    route_tag = f"{'srv' if force_server else 'auto'}|{force_model or ''}"
    cache_key = hashlib.sha256(
        json.dumps(["recap-v2", title, author, chapter_title, progress_pct, req_lang, mode, route_tag, condensed], ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:24]

    async def _sse_gen():
        now = time.time()
        # 1. Instant cache hit (in-memory or Redis — non-blocking!)
        if not force_refresh:
            hit = _get_recap_cache(cache_key, now)
            if not (isinstance(hit, dict) and hit.get("recap")):
                shared = await asyncio.to_thread(_runtime_guard.redis_cache_get, "recap", cache_key)
                if isinstance(shared, dict) and shared.get("recap"):
                    hit = shared
                    _put_recap_cache(cache_key, now, hit)
            if hit:
                yield f"data: {json.dumps({'type': 'meta', 'engine': hit.get('engine', 'cache'), 'cached': True, 'language': req_lang}, ensure_ascii=False)}\n\n"
                yield f"data: {json.dumps({'type': 'delta', 'text': hit['recap']}, ensure_ascii=False)}\n\n"
                yield f"data: {json.dumps({'type': 'done', 'engine': hit.get('engine', 'cache'), 'cached': True}, ensure_ascii=False)}\n\n"
                return

        system_prompt, prompt = _build_recap_prompts(
            title, author, chapter_title, progress_pct, condensed, req_lang, mode
        )

        # 2. Fast Cloud Gemini if server/request key is present
        if api_key:
            text_out, eng = await _run_server_llm_completion(
                prompt=prompt,
                system_prompt=system_prompt,
                language=req_lang,
                task_type="recap",
                task_tier="fast",
                api_key=api_key,
                temperature=0.22,
                max_tokens=460,
            )
            if text_out:
                payload = {"recap": text_out, "text": text_out, "language": req_lang, "engine": eng, "source": "llm", "mode": mode, "cached": False}
                _put_recap_cache(cache_key, now, payload)
                await asyncio.to_thread(_runtime_guard.redis_cache_set, "recap", cache_key, payload, int(_RECAP_CACHE_TTL))
                yield f"data: {json.dumps({'type': 'meta', 'engine': eng, 'cached': False, 'language': req_lang}, ensure_ascii=False)}\n\n"
                yield f"data: {json.dumps({'type': 'delta', 'text': text_out}, ensure_ascii=False)}\n\n"
                yield f"data: {json.dumps({'type': 'done', 'engine': eng, 'cached': False}, ensure_ascii=False)}\n\n"
                return

        # 2b. Zero-key local Georgian recap -> smart qwen3.5:4b analysis + 0.2s literary KA translation
        #     (bypassed if admin explicitly forced a KA-native model like kona2-small-3.8B)
        force_direct_ka = bool(force_model and any(tag in force_model.lower() for tag in ("kona", "gemma")))
        if req_lang == "ka" and not api_key and not force_direct_ka and not _runtime_guard.is_testing_env():
            chosen_en = await asyncio.to_thread(_pick_server_llm_model, "en", "recap", force_model)
            short_en = chosen_en.split(":")[0]
            yield f"data: {json.dumps({'type': 'meta', 'engine': f'{short_en}+ka-literary', 'cached': False, 'language': 'ka'}, ensure_ascii=False)}\n\n"
            bridge_excerpt = condensed
            ka_in, en_in = _count_scripts(bridge_excerpt)
            if ka_in > en_in and ka_in >= 12:
                try:
                    tr_in = await asyncio.to_thread(translate_text, bridge_excerpt, source_lang="ka", target_lang="en")
                    if tr_in and tr_in.get("success") and tr_in.get("translated"):
                        bridge_excerpt = tr_in["translated"].strip()
                except Exception:
                    pass
            en_sys, en_prompt = _build_recap_prompts(
                title, author, chapter_title, progress_pct, bridge_excerpt, "en", mode
            )
            en_recap, used_en = await _run_server_llm_completion(
                prompt=en_prompt,
                system_prompt=en_sys,
                language="en",
                task_type="recap",
                task_tier="fast",
                api_key="",
                temperature=0.2,
                max_tokens=200,
                requested_model=force_model,
            )
            if en_recap:
                tr_out = await asyncio.to_thread(translate_text, en_recap, source_lang="en", target_lang="ka")
                ka_final = (tr_out.get("translated", "") if tr_out and tr_out.get("success") else "").strip() or en_recap
                ka_final = _localize_ka_recap_headings(ka_final, mode)
                eng_label = f"{used_en or short_en}+ka-literary"
                payload = {"recap": ka_final, "text": ka_final, "language": "ka", "engine": eng_label, "source": "llm", "mode": mode, "cached": False}
                _put_recap_cache(cache_key, now, payload)
                await asyncio.to_thread(_runtime_guard.redis_cache_set, "recap", cache_key, payload, int(_RECAP_CACHE_TTL))
                yield f"data: {json.dumps({'type': 'delta', 'text': ka_final}, ensure_ascii=False)}\n\n"
                yield f"data: {json.dumps({'type': 'done', 'engine': eng_label, 'cached': False}, ensure_ascii=False)}\n\n"
                return
            yield f"data: {json.dumps({'type': 'error', 'detail': 'Local LLM busy or unavailable'}, ensure_ascii=False)}\n\n"
            return

        # 3. Native Ollama streaming (word-by-word via thread queue + clean cancellation on disconnect)
        chosen_model = await asyncio.to_thread(_pick_server_llm_model, req_lang, "recap", force_model)
        short_eng = chosen_model.split(":")[0]
        yield f"data: {json.dumps({'type': 'meta', 'engine': short_eng, 'cached': False, 'language': req_lang}, ensure_ascii=False)}\n\n"

        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue(maxsize=256)
        cancel_event = threading.Event()
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ]

        def _safe_push(item: tuple) -> None:
            if cancel_event.is_set():
                return
            pending = asyncio.run_coroutine_threadsafe(q.put(item), loop)
            while not cancel_event.is_set():
                try:
                    pending.result(timeout=0.25)
                    return
                except concurrent.futures.TimeoutError:
                    continue
            pending.cancel()

        def _producer():
            try:
                for delta, eng_name in ollama_chat_stream(
                    messages,
                    model=chosen_model,
                    language=req_lang,
                    task_type="recap",
                    priority="express",
                    temperature=0.22,
                    max_tokens=200,
                    num_ctx=2048,
                    think=False,
                    timeout=75.0,
                    cancel_event=cancel_event,
                ):
                    if cancel_event.is_set():
                        break
                    _safe_push(("delta", delta, eng_name))
            except Exception as err:
                _safe_push(("error", str(err), short_eng))
            finally:
                _safe_push(("end", "", short_eng))

        producer_fut = loop.run_in_executor(None, _producer)
        collected: List[str] = []
        used_eng = short_eng
        disconnected = False
        stream_complete = False
        stream_error = False
        try:
            while True:
                try:
                    kind, val, eng_name = await asyncio.wait_for(q.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    if await req.is_disconnected():
                        disconnected = True
                        break
                    if producer_fut.done() and q.empty():
                        break
                    yield ": keepalive\n\n"
                    continue
                if kind == "delta":
                    used_eng = eng_name or used_eng
                    collected.append(val)
                    yield f"data: {json.dumps({'type': 'delta', 'text': val}, ensure_ascii=False)}\n\n"
                elif kind == "error":
                    stream_error = True
                    yield f"data: {json.dumps({'type': 'error', 'detail': val}, ensure_ascii=False)}\n\n"
                    break
                elif kind == "end":
                    stream_complete = True
                    break
        finally:
            cancel_event.set()

        if disconnected or stream_error:
            return

        full_text = "".join(collected).strip()
        if stream_complete and full_text:
            payload = {"recap": full_text, "text": full_text, "language": req_lang, "engine": used_eng, "source": "llm", "mode": mode, "cached": False}
            _put_recap_cache(cache_key, now, payload)
            await asyncio.to_thread(_runtime_guard.redis_cache_set, "recap", cache_key, payload, int(_RECAP_CACHE_TTL))
            yield f"data: {json.dumps({'type': 'done', 'engine': used_eng, 'cached': False}, ensure_ascii=False)}\n\n"
        else:
            yield f"data: {json.dumps({'type': 'error', 'detail': 'Local LLM busy or unavailable'}, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        _sse_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )



@app.api_route("/api/v1/{path:path}", methods=["GET", "POST", "OPTIONS"])
async def ollama_proxy(path: str, req: Request):
    """
    OpenAI-compatible server proxy for Ollama models on OCI.
    Requires verified authenticated user/admin session in production to prevent open LLM proxy abuse.
    """
    if req.method == "OPTIONS":
        return Response(status_code=204)
    if not await _is_authenticated_request_async(req):
        raise HTTPException(status_code=401, detail="Authentication required for server LLM proxy.")
    _enforce_rate_limit(req, "ollama_proxy", capacity=45.0, refill_per_sec=1.0)
    # Guard against path traversal (`..`, `%2e%2e`, backslashes) into Ollama admin APIs
    from urllib.parse import unquote
    decoded_path = unquote(path or "").strip()
    clean_path = decoded_path.lstrip("/")
    if (
        not clean_path
        or "\\" in decoded_path
        or ".." in clean_path.split("/")
        or ".." in decoded_path
        or (
            clean_path not in ("models", "chat/completions", "completions", "embeddings")
            and not (clean_path.startswith("models/") and len(clean_path.split("/")) == 2)
        )
    ):
        raise HTTPException(status_code=400, detail="Unsupported or unsafe Ollama OpenAI proxy path.")
    target_url = f"http://127.0.0.1:11434/v1/{clean_path}"
    try:
        client = get_async_http_client()
        headers = {
            k: v for k, v in req.headers.items()
            if k.lower() not in ("host", "content-length", "authorization", "cookie")
        }
        content = await req.body()
        response = await client.request(
            method=req.method,
            url=target_url,
            headers=headers,
            content=content,
            params=req.query_params,
            timeout=60.0,
        )
        return Response(
            content=response.content,
            status_code=response.status_code,
            headers={k: v for k, v in response.headers.items() if k.lower() not in ("content-encoding", "transfer-encoding", "content-length")}
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Ollama server proxy error: {str(e)}")


@app.post("/api/transcribe")
async def transcribe_endpoint(
    req: Request,
    file: Optional[UploadFile] = File(None)
):
    """
    High-fidelity human-like transcription for Georgian and English audio.
    Supports multipart file upload or JSON payload with base64 audio.
    Offloads decoding & transcription off the event loop and sheds local CPU/FFmpeg load
    gracefully (`503 Retry-After`) while keeping cloud API requests on the fast path.
    """
    _enforce_rate_limit(req, "transcribe", capacity=40.0, refill_per_sec=0.8)
    try:
        audio_bytes = None
        raw_b64 = None
        mime_type = "audio/mp3"
        language = "auto"
        prompt = None
        api_key = req.headers.get("x-goog-api-key") or req.headers.get("x-gemini-key")
        force_engine = req.headers.get("x-force-engine") or "auto"
        force_model = req.headers.get("x-force-model") or None

        if file is not None:
            audio_bytes = await file.read(_MAX_AUDIO_B64_BYTES + 1)
            if len(audio_bytes) > _MAX_AUDIO_B64_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"Audio upload exceeds maximum allowed size ({_MAX_AUDIO_B64_BYTES // (1024 * 1024)} MB).",
                )
            mime_type = file.content_type or "audio/mp3"
            language = req.query_params.get("language", "auto")
            prompt = req.query_params.get("prompt")
            force_engine = req.query_params.get("force_engine") or force_engine
            force_model = req.query_params.get("force_model") or force_model
            if not api_key:
                api_key = req.query_params.get("api_key")
        else:
            body = await _read_json_dict(req)
            if "audio_base64" in body and body["audio_base64"] is not None:
                raw_b64 = body["audio_base64"]
            language = body.get("language", "auto")
            prompt = body.get("prompt")
            force_engine = body.get("force_engine") or force_engine
            force_model = body.get("force_model") or force_model
            if not api_key:
                api_key = body.get("api_key")

        if not audio_bytes and not raw_b64:
            raise HTTPException(status_code=400, detail="No audio data provided")

        def _decode_and_transcribe():
            local_audio = audio_bytes
            local_mime = mime_type
            if local_audio is None and raw_b64 is not None:
                local_audio, local_mime = _decode_base64_payload(
                    raw_b64,
                    default_mime=mime_type,
                    max_bytes=_MAX_AUDIO_B64_BYTES,
                    field="audio_base64",
                )

            if not local_audio:
                return {"_http_status": 400, "detail": "No audio data provided"}

            eff_engine = str(force_engine or "auto")
            eff_model = str(force_model).strip() or None if force_model else None
            use_local_ffmpeg_guard = not api_key or eff_engine.lower() in ("whisper", "local", "server", "speech_recognition")
            if use_local_ffmpeg_guard:
                with FFMPEG_BULKHEAD.acquire(timeout=_FFMPEG_BULKHEAD_WAIT_SEC) as acquired:
                    if not acquired:
                        return {
                            "text": "",
                            "language": language,
                            "engine": "busy",
                            "success": False,
                            "error": "Audio transcription pool is busy. Please retry shortly.",
                            "retry_after": 3,
                            "_http_status": 503,
                        }
                    return transcribe_audio_bytes(
                        audio_bytes=local_audio,
                        mime_type=local_mime,
                        language=language,
                        prompt=prompt,
                        api_key=api_key,
                        force_engine=eff_engine,
                        force_model=eff_model,
                        decode_slot_held=True,
                    )

            # Cloud fast-path: caller supplied Gemini API key (bypasses local FFmpeg bulkhead)
            return transcribe_audio_bytes(
                audio_bytes=local_audio,
                mime_type=local_mime,
                language=language,
                prompt=prompt,
                api_key=api_key,
                force_engine=eff_engine,
                force_model=eff_model,
            )

        result = await asyncio.to_thread(_decode_and_transcribe)
        if result.get("_http_status") == 400:
            raise HTTPException(status_code=400, detail=result.get("detail", "No audio data provided"))
        if result.get("_http_status") == 503:
            result.pop("_http_status", None)
            return JSONResponse(result, status_code=503, headers={"Retry-After": "3"})
        return JSONResponse(result)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/ocr")
async def ocr_endpoint(req: Request):
    """
    Direct neural OCR endpoint for printed book photos and camera frames.
    Protected by SHA-256 cross-worker Redis singleflight cache (24h TTL), bounded
    in-memory LRU cache, OCR CPU bulkhead with graceful `503 Retry-After`, and per-IP rate limiting.
    """
    _enforce_rate_limit(req, "ocr", capacity=60.0, refill_per_sec=1.5)
    try:
        body = await _read_json_dict(req)
        image_str = body.get("image") or body.get("image_base64")
        if not image_str:
            raise HTTPException(status_code=400, detail="Missing image data")

        def _decode_and_ocr():
            image_bytes, mime_type = _decode_base64_payload(
                image_str,
                default_mime="image/jpeg",
                max_bytes=_MAX_IMAGE_B64_BYTES,
                field="image",
            )

            lang = body.get("lang") or body.get("language") or "kat"
            hint = body.get("hint")
            force_refresh = bool(body.get("force_refresh", False))
            force_engine = str(body.get("force_engine") or req.headers.get("x-force-engine") or "auto").strip()
            force_model = str(body.get("force_model") or req.headers.get("x-force-model") or "").strip() or None
            api_key = (
                req.headers.get("x-gemini-key")
                or req.headers.get("x-goog-api-key")
                or body.get("api_key")
            )
            if force_engine.lower() in ("server_vision", "ollama_vision", "tesseract", "server_tesseract", "server", "server_auto"):
                api_key = None

            ocr_cache_key = hashlib.sha256(
                image_bytes + json.dumps(["ocr-v2", lang, hint or "", force_engine, force_model, bool(api_key or os.environ.get("GEMINI_API_KEY"))], ensure_ascii=False).encode("utf-8")
            ).hexdigest()[:32]

            # 1. Fast path: local LRU or cross-worker Redis cache hit (<5ms, zero bulkhead slot!)
            if not force_refresh:
                local_hit = _OCR_CACHE.get(ocr_cache_key)
                if isinstance(local_hit, dict) and local_hit.get("success") and local_hit.get("text"):
                    out = dict(local_hit)
                    out["cached"] = True
                    return out

            def _run_ocr_under_bulkhead():
                with OCR_CPU_BULKHEAD.acquire(timeout=_OCR_BULKHEAD_WAIT_SEC) as acquired:
                    if not acquired:
                        return {
                            "text": "",
                            "language": lang,
                            "engine": "busy",
                            "success": False,
                            "error": "Server OCR queue is busy. Please retry shortly.",
                            "retry_after": 3,
                            "_http_status": 503,
                        }
                    return transcribe_image_bytes(
                        image_bytes=image_bytes,
                        mime_type=mime_type,
                        language=lang,
                        hint=hint,
                        api_key=api_key,
                        force_engine=force_engine,
                        force_model=force_model,
                        force_refresh=force_refresh,
                    )

            res, from_cache = redis_singleflight_or_run(
                "ocr",
                ocr_cache_key,
                _run_ocr_under_bulkhead,
                ttl_sec=86400,
                lock_ttl_sec=45,
                wait_timeout=15.0,
                should_cache=is_cacheable_ocr,
                bypass_cache=force_refresh,
            )

            if is_cacheable_ocr(res):
                _OCR_CACHE.set(ocr_cache_key, res)
                out = dict(res)
                if from_cache:
                    out["cached"] = True
                return out
            return res

        result = await asyncio.to_thread(_decode_and_ocr)
        if result.get("_http_status") == 503:
            result.pop("_http_status", None)
            return JSONResponse(result, status_code=503, headers={"Retry-After": "3"})
        if not result.get("success", False) and not result.get("text"):
            return JSONResponse(result, status_code=400)

        return JSONResponse(result)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/parse-page")
async def parse_page_endpoint(req: Request):
    """
    Intelligent server-side book page parsing & reconstruction endpoint.
    Offloads all CPU/vision/LLM work off the event loop under OCR_CPU_BULKHEAD
    and reuses cross-worker SHA-256 OCR caching for identical scanned pages.
    """
    _enforce_rate_limit(req, "parse_page", capacity=80.0, refill_per_sec=2.0)
    raw_text = ""
    try:
        body = await _read_json_dict(req)
        raw_text = str(body.get("raw_text") or body.get("text") or "").strip()
        image_str = body.get("image") or body.get("image_base64")
        lang = str(body.get("lang") or body.get("language") or "auto")
        page_num = body.get("page_number") or body.get("page") or 1
        hint = body.get("hint")
        force_refresh = bool(body.get("force_refresh", False))
        force_engine = str(body.get("force_engine") or req.headers.get("x-force-engine") or "auto").strip()
        force_model = str(body.get("force_model") or req.headers.get("x-force-model") or "").strip() or None
        api_key = (
            req.headers.get("x-gemini-key")
            or req.headers.get("x-goog-api-key")
            or body.get("api_key")
        )
        if force_engine.lower() in ("server_vision", "ollama_vision", "tesseract", "server_tesseract", "server", "server_auto"):
            api_key = None

        def _parse_worker():
            from app.english_linguistics import clean_english_ocr
            from app.text_integrity import normalize_language

            # Text-layer evidence needs no image recognition or model rewrite.
            text_layer_letters = sum(char.isalpha() for char in raw_text)
            use_text_layer = not image_str or (text_layer_letters >= 20 and not body.get("needs_ocr") and "\ufffd" not in raw_text)
            if raw_text and use_text_layer and len(raw_text.split()) >= 4 and force_engine.lower() == "auto":
                language_hint = normalize_language(lang)
                result_text = clean_english_ocr(raw_text) if (
                    language_hint == "en" or (language_hint == "auto" and not re.search(r"[\u10A0-\u10FF]", raw_text))
                ) else raw_text
                return {
                    "success": True, "text": result_text, "raw_text": raw_text,
                    "engine": "pdf-text-layer", "status": "ok",
                    "needs_review": False, "page_number": page_num,
                }

            # 2. If image is supplied, check OCR cache then run vision OCR under bulkhead
            if image_str:
                image_bytes, mime_type = _decode_base64_payload(
                    image_str,
                    default_mime="image/jpeg",
                    max_bytes=_MAX_IMAGE_B64_BYTES,
                    field="image",
                )

                ocr_cache_key = hashlib.sha256(
                    image_bytes + json.dumps(["ocr-v2", lang, hint or "", force_engine, force_model, bool(api_key or os.environ.get("GEMINI_API_KEY"))], ensure_ascii=False).encode("utf-8")
                ).hexdigest()[:32]

                cached_ocr = None if force_refresh else _OCR_CACHE.get(ocr_cache_key)
                if isinstance(cached_ocr, dict) and cached_ocr.get("success") and cached_ocr.get("text"):
                    result = cached_ocr
                    from_cache = True
                else:
                    def _run_page_ocr():
                        with OCR_CPU_BULKHEAD.acquire(timeout=_OCR_BULKHEAD_WAIT_SEC) as acquired:
                            if not acquired:
                                return {"_busy": True}
                            return transcribe_image_bytes(
                                image_bytes=image_bytes,
                                mime_type=mime_type,
                                language=lang,
                                hint=hint,
                                api_key=api_key,
                                force_engine=force_engine,
                                force_model=force_model,
                                force_refresh=force_refresh,
                            )

                    result, from_cache = redis_singleflight_or_run(
                        "ocr",
                        ocr_cache_key,
                        _run_page_ocr,
                        ttl_sec=86400,
                        lock_ttl_sec=45,
                        wait_timeout=15.0,
                        should_cache=is_cacheable_ocr,
                        bypass_cache=force_refresh,
                    )

                if isinstance(result, dict) and result.get("_busy"):
                    if raw_text:
                        return {
                            "success": True,
                            "text": raw_text,
                            "engine": "busy-fallback",
                            "status": "fallback",
                            "page_number": page_num,
                            "warning": "OCR worker pool busy; retained raw text.",
                        }
                    return {
                        "success": False,
                        "text": "",
                        "engine": "busy",
                        "status": "busy",
                        "page_number": page_num,
                        "error": "OCR worker pool is busy. Please retry shortly.",
                        "retry_after": 3,
                        "_http_status": 503,
                    }

                if is_cacheable_ocr(result):
                    _OCR_CACHE.set(ocr_cache_key, result)

                parsed_text = (result.get("text") or "").strip()
                blank = result.get("engine") == "blank-page"
                final_text = "" if blank else parsed_text or raw_text
                needs_review = not blank and (bool(result.get("needs_review")) or not parsed_text)
                return {
                    "success": bool(result.get("success")) or bool(raw_text),
                    "text": final_text,
                    "engine": result.get("engine", "server-vision"),
                    "status": "blank" if blank else "review" if needs_review else "ok",
                    "page_number": page_num,
                    "cached": bool(from_cache),
                    "needs_review": needs_review,
                    "quality_score": result.get("quality_score"),
                    "repair_proposal": result.get("repair_proposal"),
                    "warning": result.get("warning") or result.get("error"),
                }

            # 3. Fallback: clean whatever raw text is available
            cleaned_text = clean_english_ocr(raw_text) if raw_text else ""
            return {
                "success": True,
                "text": cleaned_text,
                "engine": "server-linguistic-fallback",
                "status": "ok" if cleaned_text else "empty",
                "page_number": page_num,
            }

        out = await asyncio.to_thread(_parse_worker)
        if out.get("_http_status") == 503:
            out.pop("_http_status", None)
            return JSONResponse(out, status_code=503, headers={"Retry-After": "3"})
        return JSONResponse(out)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[api/parse-page] Error parsing page: {e}")
        return JSONResponse({
            "success": bool(raw_text),
            "needs_review": True,
            "text": raw_text,
            "engine": "resilient-fallback",
            "status": "fallback",
            "warning": "Page recognition failed. Review the image or retry."
        })


@app.post("/api/server-burst-fuse")
async def server_burst_fuse(req: Request):
    """
    Receives multi-frame burst shots (bounded to 8 frames), runs sharpness selection,
    auto-deskew, homomorphic illumination flattening, adaptive upscaling, and unsharp
    masking off the async event loop under OCR_CPU_BULKHEAD.
    """
    _enforce_rate_limit(req, "burst_fuse", capacity=30.0, refill_per_sec=0.75)
    try:
        body = await _read_json_dict(req)
        frames_b64 = body.get("frames", [])
        if not isinstance(frames_b64, list) or not frames_b64:
            raise HTTPException(status_code=400, detail="No frames provided")
        frames_b64 = frames_b64[:8]

        def _fuse_worker():
            frame_bytes_list = []
            for f in frames_b64:
                frame_bytes, _ = _decode_base64_payload(
                    f,
                    default_mime="image/jpeg",
                    max_bytes=_MAX_IMAGE_B64_BYTES,
                    field="frame",
                )
                frame_bytes_list.append(frame_bytes)

            with OCR_CPU_BULKHEAD.acquire(timeout=_OCR_BULKHEAD_WAIT_SEC) as acquired:
                if not acquired:
                    raise HTTPException(
                        status_code=503,
                        detail="Image processing pool busy. Retry shortly.",
                        headers={"Retry-After": "3"},
                    )
                winner_idx, winner_img, winner_score = select_best_burst_frame(frame_bytes_list)
                enhanced_img = enhance_page_image(winner_img)
                jpeg_bytes = image_to_jpeg_bytes(enhanced_img)
                out_b64 = "data:image/jpeg;base64," + base64.b64encode(jpeg_bytes).decode("ascii")
                return {
                    "winner_index": winner_idx,
                    "sharpness": round(winner_score, 1),
                    "width": enhanced_img.width,
                    "height": enhanced_img.height,
                    "dataUrl": out_b64,
                }

        return await asyncio.to_thread(_fuse_worker)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/supabase/status")
async def supabase_status():
    """Returns health status of the external Supabase project."""
    return await asyncio.to_thread(check_supabase_health)

@app.post("/api/supabase/admin-session")
async def supabase_admin_session(req: Request):
    """Generates an authentic Supabase Auth session for the admin (admin-only)."""
    if not await _is_admin_request_async(req):
        raise HTTPException(status_code=403, detail="Admin authorization required.")
    try:
        session = await asyncio.to_thread(get_admin_session)
        return session
    except (RuntimeError, urllib.error.URLError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/supabase/books")
async def supabase_books(req: Request, limit: Optional[int] = None, offset: int = 0):
    """Fetches admin books directly from Supabase Postgres (admin-only, optional pagination)."""
    if not await _is_admin_request_async(req):
        raise HTTPException(status_code=403, detail="Admin authorization required.")
    if limit is not None and (limit < 1 or limit > 100):
        raise HTTPException(status_code=400, detail="limit must be between 1 and 100.")
    if offset < 0:
        raise HTTPException(status_code=400, detail="offset must be >= 0.")
    try:
        if limit is None and offset == 0:
            return await asyncio.to_thread(fetch_supabase_books)
        return await asyncio.to_thread(fetch_supabase_books, limit=limit, offset=offset)
    except (RuntimeError, urllib.error.URLError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _extract_verified_claims(req: Request) -> Optional[dict]:
    auth_header = req.headers.get("Authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            return verify_supabase_jwt(token)
    return None


def _is_authenticated_request(req: Request) -> bool:
    """Verify caller carries a valid signed Supabase Bearer JWT (or runs under local test harness)."""
    from app.runtime_guard import is_testing_env
    if is_testing_env():
        return True
    return _extract_verified_claims(req) is not None


async def _is_authenticated_request_async(req: Request) -> bool:
    """Non-blocking wrapper for `_is_authenticated_request` so GoTrue JWT verification never blocks the loop."""
    return await asyncio.to_thread(_is_authenticated_request, req)


def _is_admin_request(req: Request) -> bool:
    """
    Verify caller is the authorized administrator via cryptographically verified Supabase JWT.
    Never trusts unsigned JWTs or spoofable X-Admin-Email headers in production!
    """
    from app.runtime_guard import is_testing_env
    claims = _extract_verified_claims(req)
    if claims:
        token_email = (claims.get("email") or "").strip().lower()
        token_sub = str(claims.get("sub") or claims.get("user_id") or "").strip()
        if (ADMIN_EMAIL and token_email == ADMIN_EMAIL) or (ADMIN_USER_ID and token_sub == ADMIN_USER_ID):
            return True
        return False

    # Test-harness compatibility ONLY when TESTING/PYTEST_CURRENT_TEST is explicitly active
    if is_testing_env():
        candidate_email = (
            req.headers.get("X-Admin-Email")
            or req.headers.get("X-User-Email")
            or req.query_params.get("admin_email")
            or req.query_params.get("email")
            or ""
        ).strip().lower()
        return candidate_email == ADMIN_EMAIL

    return False


async def _is_admin_request_async(req: Request) -> bool:
    """Non-blocking wrapper for `_is_admin_request` so live ES256 GoTrue verification runs off-loop."""
    return await asyncio.to_thread(_is_admin_request, req)


app.include_router(build_editions_router(_extract_verified_claims))


@app.get("/api/admin/server-stats")
async def get_admin_server_stats(request: Request):
    """
    Returns live Oracle VM infrastructure metrics, memory, compute, storage,
    bandwidth, and service health strictly for admin ananiadevsurashvili@gmail.com.
    """
    if not await _is_admin_request_async(request):
        raise HTTPException(
            status_code=403,
            detail="Access forbidden: Server statistics are restricted to administrator ananiadevsurashvili@gmail.com."
        )
    try:
        stats = await asyncio.to_thread(get_full_server_stats)
        if isinstance(stats, dict):
            stats["runtime_guard"] = get_runtime_health()
        return JSONResponse(stats, headers={"Cache-Control": "no-store"})
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to collect server stats: {e}")


@app.post("/api/public/auth/recover")
async def public_auth_recover(request: Request):
    """Generates an authentic password recovery link for the specified user."""
    _enforce_rate_limit(request, "auth_recover", capacity=10.0, refill_per_sec=0.1)
    try:
        body = await _read_json_dict(request)
        email = str(body.get("email") or "").strip().lower()
        if not email or "@" not in email or any(ord(c) < 32 for c in email):
            raise HTTPException(status_code=400, detail="A valid email address is required.")
        return await asyncio.to_thread(generate_recovery_link, email)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

async def _private_book_owner(request: Request) -> str:
    if _runtime_guard.is_testing_env():
        return "test-owner"
    claims = await asyncio.to_thread(_extract_verified_claims, request)
    owner = str((claims or {}).get("sub") or "")
    if not owner:
        raise HTTPException(status_code=401, detail="Sign in to access private books")
    return owner


async def _get_private_book(book_id: str, request: Request):
    owner = await _private_book_owner(request)
    book = await asyncio.to_thread(get_book_session, book_id)
    if not book or (not _runtime_guard.is_testing_env() and book.owner_id != owner):
        raise HTTPException(status_code=404, detail="Book not found")
    return book


@app.post("/api/upload")
async def upload_pdf(request: Request, file: UploadFile = File(...)):
    """Upload and process a PDF file into chapters off the async event loop."""
    async def _close_upload() -> None:
        close_fn = getattr(file, "close", None)
        if callable(close_fn):
            res = close_fn()
            if asyncio.iscoroutine(res):
                await res

    try:
        owner_id = await _private_book_owner(request)
    except HTTPException:
        await _close_upload()
        raise
    _enforce_rate_limit(request, "upload", capacity=20.0, refill_per_sec=0.35)
    raw_filename = (file.filename or "").strip()
    if not raw_filename.lower().endswith(".pdf"):
        await _close_upload()
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    base_name = raw_filename.replace("\\", "/").rsplit("/", 1)[-1]
    file_id = sanitize_filename(Path(base_name).stem)[:20]
    safe_name = sanitize_filename(base_name)
    if not safe_name.lower().endswith(".pdf"):
        safe_name = f"{safe_name}.pdf"
    upload_root = UPLOAD_DIR.resolve()
    temp_path = (upload_root / f"{file_id}_{secrets.token_hex(6)}_{safe_name}").resolve()
    if temp_path.parent != upload_root or not temp_path.is_relative_to(upload_root):
        await _close_upload()
        raise HTTPException(status_code=400, detail="Invalid upload filename.")

    def _save_and_extract():
        written = 0
        header_probe = bytearray()
        try:
            with open(temp_path, "wb") as buffer:
                while True:
                    chunk = file.file.read(1024 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > _MAX_UPLOAD_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail=f"PDF file exceeds maximum allowed size ({_MAX_UPLOAD_BYTES // (1024 * 1024)} MB).",
                        )
                    if len(header_probe) < 1024:
                        header_probe.extend(chunk[: 1024 - len(header_probe)])
                    buffer.write(chunk)
            if written == 0:
                raise HTTPException(status_code=400, detail="Uploaded PDF file is empty.")
            if b"%PDF-" not in bytes(header_probe):
                raise HTTPException(status_code=400, detail="File is not a valid PDF document.")

            with OCR_CPU_BULKHEAD.acquire(timeout=max(10.0, _OCR_BULKHEAD_WAIT_SEC)) as acquired:
                if not acquired:
                    raise HTTPException(
                        status_code=503,
                        detail="PDF parsing pool is busy. Please retry shortly.",
                        headers={"Retry-After": "5"},
                    )
                book_data = extract_pdf_data(temp_path)
                book_data.owner_id = owner_id
                save_book_session(book_data)
                return book_data
        except Exception:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    try:
        return await asyncio.to_thread(_save_and_extract)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to parse PDF: {str(e)}")
    finally:
        await _close_upload()

@app.get("/api/book/{book_id}")
async def get_book(book_id: str, request: Request):
    """Get book metadata and chapter list."""
    book = await _get_private_book(book_id, request)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
    return book

@app.put("/api/book/{book_id}/chapter/{chapter_id}")
async def update_chapter(book_id: str, chapter_id: int, req: ChapterUpdateRequest, request: Request):
    """Edit chapter title or text before synthesis."""
    if not is_safe_storage_segment(book_id):
        raise HTTPException(status_code=404, detail="Book not found")
    # Serialize read-modify-write with concurrent TTS workers on this book.
    async with book_lock(book_id):
        book = await _get_private_book(book_id, request)
        if not book:
            raise HTTPException(status_code=404, detail="Book not found")

        for c in book.chapters:
            if c.id == chapter_id:
                if req.title is not None:
                    c.title = req.title
                if req.text is not None:
                    c.text = req.text
                    c.word_count = len(c.text.split())
                    c.estimated_duration_sec = round((c.word_count / 150.0) * 60.0, 1)
                await asyncio.to_thread(save_book_session, book)
                return c

        raise HTTPException(status_code=404, detail="Chapter not found")

async def _process_chapter_tts(
    book_id: str,
    chapter: Chapter,
    total_chapters: int,
    voice: str,
    rate: str,
    pitch: str,
    volume: str
):
    """Worker task to synthesize a single chapter."""
    book = await asyncio.to_thread(get_book_session, book_id)
    if not book:
        return

    book_dir = safe_book_audio_dir(book_id)
    if book_dir is None:
        return
    await asyncio.to_thread(book_dir.mkdir, parents=True, exist_ok=True)
    
    clean_title = sanitize_filename(chapter.title)[:40]
    out_filename = f"Chapter_{chapter.id:02d}_{clean_title}.mp3"
    out_path = book_dir / out_filename
    
    chapter.status = "processing"
    chapter.progress = 0.0
    chapter.error = None
    await asyncio.to_thread(save_book_session, book)
    
    broadcast_progress(book_id, {
        "event": "chapter_start",
        "chapter_id": chapter.id,
        "status": "processing",
        "progress": 0.0,
        "message": f"Starting synthesis for {chapter.title}..."
    })
    
    def on_progress(p: float, msg: str):
        chapter.progress = p
        broadcast_progress(book_id, {
            "event": "chapter_progress",
            "chapter_id": chapter.id,
            "status": "processing",
            "progress": p,
            "message": msg
        })
        
    try:
        success = await synthesize_text_to_file(
            text=chapter.text,
            output_path=out_path,
            voice=voice,
            rate=rate,
            pitch=pitch,
            volume=volume,
            progress_callback=on_progress
        )
        
        if success and out_path.exists():
            # Tag metadata off the event loop
            await asyncio.to_thread(
                tag_mp3_metadata,
                mp3_path=out_path,
                title=chapter.title,
                author=book.author or "AI Audiobook",
                album=book.title,
                track_no=chapter.id,
                total_tracks=total_chapters
            )
            
            chapter.status = "completed"
            chapter.progress = 100.0
            chapter.audio_filename = out_filename
            chapter.audio_url = f"/api/audio/{book_id}/{out_filename}"
            chapter.audio_size_bytes = out_path.stat().st_size
            await asyncio.to_thread(save_book_session, book)
            
            broadcast_progress(book_id, {
                "event": "chapter_completed",
                "chapter_id": chapter.id,
                "status": "completed",
                "progress": 100.0,
                "audio_url": chapter.audio_url,
                "audio_filename": out_filename,
                "message": f"Completed: {chapter.title}"
            })
        else:
            raise RuntimeError("No speakable audio could be synthesized for this chapter.")
    except Exception as e:
        chapter.status = "error"
        chapter.error = str(e)
        await asyncio.to_thread(save_book_session, book)
        broadcast_progress(book_id, {
            "event": "chapter_error",
            "chapter_id": chapter.id,
            "status": "error",
            "error": str(e),
            "message": f"Failed: {str(e)}"
        })

async def _batch_tts_runner(req: TTSGenerateRequest):
    """Run batch conversion across selected chapters sequentially/managed."""
    try:
        # One lock for the whole batch: TTS workers on the same book must not
        # interleave with each other or with chapter edits.
        async with book_lock(req.book_id):
            book = await asyncio.to_thread(get_book_session, req.book_id)
            if not book:
                return

            target_chapters = [
                c for c in book.chapters
                if req.chapter_ids is None or c.id in req.chapter_ids
            ]

            total = len(book.chapters)
            if not target_chapters:
                raise ValueError("No chapters selected")
            failed_ids = []

            for chap in target_chapters:
                await _process_chapter_tts(
                    book_id=req.book_id,
                    chapter=chap,
                    total_chapters=total,
                    voice=req.voice,
                    rate=req.rate,
                    pitch=req.pitch,
                    volume=req.volume
                )
                if chap.status != "completed":
                    failed_ids.append(chap.id)
    except Exception as e:
        # A background task must never die silently: record the failure on the
        # book so the UI can surface a retry instead of a stuck batch.
        print(f"batch TTS runner failed for {req.book_id}: {e}")
        broadcast_progress(req.book_id, {
            "event": "batch_error",
            "error": str(e),
            "message": f"Batch generation failed: {str(e)}"
        })
        raise

    broadcast_progress(req.book_id, {
        "event": "batch_error" if failed_ids else "batch_completed",
        "failed_chapter_ids": failed_ids,
        "completed_count": len(target_chapters) - len(failed_ids),
        "requested_count": len(target_chapters),
        "message": "Audio is missing for some requested chapters." if failed_ids else "All requested chapters synthesized successfully!"
    })

@app.post("/api/generate")
async def start_generation(req: TTSGenerateRequest, background_tasks: BackgroundTasks, request: Request):
    """Start TTS generation for selected or all chapters."""
    book = await _get_private_book(req.book_id, request)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
        
    background_tasks.add_task(_batch_tts_runner, req)
    return {"message": "Audio generation queued successfully", "book_id": req.book_id}

@app.get("/api/progress/{book_id}")
async def progress_stream(book_id: str, request: Request):
    """Server-Sent Events endpoint for real-time progress stream."""
    if not is_safe_storage_segment(book_id):
        raise HTTPException(status_code=400, detail="Invalid book ID")

    await _get_private_book(book_id, request)

    async def event_generator():
        queue: asyncio.Queue = asyncio.Queue(maxsize=_MAX_PROGRESS_QUEUE_SIZE)
        # Register INSIDE generator try/finally so aborted connections before body start never leak
        if book_id not in _PROGRESS_SUBSCRIBERS and len(_PROGRESS_SUBSCRIBERS) >= _MAX_PROGRESS_BOOKS:
            empty_keys = [k for k, v in _PROGRESS_SUBSCRIBERS.items() if not v]
            for k in empty_keys:
                _PROGRESS_SUBSCRIBERS.pop(k, None)
            if len(_PROGRESS_SUBSCRIBERS) >= _MAX_PROGRESS_BOOKS:
                oldest_book = next(iter(_PROGRESS_SUBSCRIBERS))
                _PROGRESS_SUBSCRIBERS.pop(oldest_book, None)
        subs = _PROGRESS_SUBSCRIBERS.setdefault(book_id, [])
        while len(subs) >= _MAX_PROGRESS_SUBS_PER_BOOK:
            subs.pop(0)
        subs.append(queue)
        try:
            # Send initial ping
            yield f"data: {json.dumps({'event': 'connected', 'book_id': book_id})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield f"data: {json.dumps(payload)}\n\n"
                except asyncio.TimeoutError:
                    # Keep-alive heartbeat
                    yield ": ping\n\n"
        finally:
            cur_subs = _PROGRESS_SUBSCRIBERS.get(book_id)
            if cur_subs is not None:
                if queue in cur_subs:
                    cur_subs.remove(queue)
                if not cur_subs:
                    _PROGRESS_SUBSCRIBERS.pop(book_id, None)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )

@app.get("/api/audio/preview/{filename}")
async def stream_preview_audio(filename: str):
    """Stream voice sample preview MP3 with strict path-traversal guard and long-lived cache headers."""
    if not is_safe_storage_segment(filename, max_len=180):
        raise HTTPException(status_code=400, detail="Invalid preview path")
    try:
        preview_root = PREVIEW_DIR.resolve()
        preview_path = (preview_root / filename).resolve()
    except (OSError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid preview path")
    if preview_path.parent != preview_root or not preview_path.is_relative_to(preview_root):
        raise HTTPException(status_code=400, detail="Invalid preview path")
    if not preview_path.exists() or not preview_path.is_file():
        raise HTTPException(status_code=404, detail="Preview file not found")
    return FileResponse(
        path=preview_path,
        media_type="audio/mpeg",
        headers={"Cache-Control": "public, max-age=604800"},
    )

@app.get("/api/audio/{book_id}/{filename}")
async def stream_audio(book_id: str, filename: str, request: Request):
    """Stream generated MP3 audio file with range headers and strict per-book path-traversal guard."""
    book_dir = safe_book_audio_dir(book_id)
    if book_dir is None or not is_safe_storage_segment(filename, max_len=180):
        raise HTTPException(status_code=400, detail="Invalid audio path")
    await _get_private_book(book_id, request)
    try:
        audio_path = (book_dir / filename).resolve()
    except (OSError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid audio path")
    if audio_path.parent != book_dir or not audio_path.is_relative_to(book_dir):
        raise HTTPException(status_code=400, detail="Invalid audio path")
    if not audio_path.exists() or not audio_path.is_file():
        raise HTTPException(status_code=404, detail="Audio file not found")
    return FileResponse(
        path=audio_path,
        media_type="audio/mpeg",
        filename=audio_path.name,
        headers={"Cache-Control": "private, no-store"},
    )

@app.get("/api/download/zip/{book_id}")
async def download_zip(book_id: str, request: Request):
    """Download full book ZIP bundle with all chapter MP3s."""
    book = await _get_private_book(book_id, request)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
        
    zip_path = await asyncio.to_thread(create_book_zip_package, book)
    if not zip_path or not zip_path.exists():
        raise HTTPException(status_code=404, detail="No generated audio chapters found to zip.")
        
    return FileResponse(
        path=zip_path,
        media_type="application/zip",
        filename=f"{sanitize_filename(book.title)}_Audiobook.zip",
        headers={"Cache-Control": "private, no-store"},
    )

# ── Autonomous Training API for External LLMs ─────────────────────────────────
def _extract_training_key(req: Request, body: dict) -> str:
    return (
        req.headers.get("X-Training-Key") or
        req.headers.get("Authorization", "").replace("Bearer ", "").strip() or
        body.get("key") or
        ""
    )

@app.get("/api/public/train/guide")
@app.get("/api/train/guide")
async def training_guide(format: str = "markdown"):
    """
    Returns full architectural documentation and instructions for external LLMs
    to train the EngBot Georgian & English engine effectively.
    Supports ?format=markdown (default) or ?format=json.
    """
    if format.lower() == "json":
        data = await asyncio.to_thread(get_training_guide_json)
        return JSONResponse(data, headers={"Cache-Control": "public, max-age=3600"})
    return Response(
        content=ENGINE_ARCHITECTURE_AND_TRAINING_GUIDE_MD,
        media_type="text/markdown; charset=utf-8",
        headers={"Cache-Control": "public, max-age=3600"},
    )

@app.get("/api/public/train/health")
@app.get("/api/train/health")
async def training_health():
    """Health check for the autonomous Training API."""
    def _load_pack_and_cases():
        return load_active_pack("ka"), load_benchmark_cases("ka")

    pack, cases = await asyncio.to_thread(_load_pack_and_cases)
    cached_score = pack.get("benchmark_score")
    if cached_score is None:
        cached_score = pack.get("score")

    if cached_score is not None:
        score_val = float(cached_score)
        passed_val = pack.get("benchmark_cases_count") or len(cases)
    else:
        eval_res = await asyncio.to_thread(evaluate_pack, pack.get("items", []), cases)
        score_val = eval_res["score"]
        passed_val = eval_res["passed"]

    from app.runtime_guard import is_testing_env
    payload = {
        "status": "healthy",
        "service": "EngBot Autonomous Training Engine",
        "active_pack": {
            "version": pack.get("version", 1),
            "items_count": len(pack.get("items", [])),
            "score": score_val
        },
        "benchmark": {
            "total_cases": len(cases),
            "exact_matches": passed_val
        },
        "supported_item_types": ["glossary", "autofix", "qa_rule", "prompt_block", "ocr_fix"],
        "guide_url": "/api/public/train/guide",
        "guide_summary": (
            "Access GET /api/public/train/guide for full architectural documentation, "
            "corpora information (Sun Tzu, Marcus Aurelius, Homer, Plato, Shakespeare, Georgian Pro), "
            "and instructions for external LLMs to train the engine safely and effectively."
        )
    }
    # Never expose default dev training keys in production responses
    if is_testing_env():
        payload["default_dev_key"] = DEFAULT_DEV_KEY
    return payload

@app.post("/api/public/train/session")
@app.post("/api/train/session")
async def training_session(req: Request):
    """Open an authenticated training session for an external LLM."""
    try:
        body = await req.json()
    except Exception:
        body = {}
    raw_key = _extract_training_key(req, body)
    key_info = await asyncio.to_thread(verify_key, raw_key)
    if not key_info:
        raise HTTPException(status_code=401, detail="Invalid, missing, or revoked training key.")
    
    model = body.get("model")
    return await asyncio.to_thread(open_training_session, key_info, model=model)

@app.post("/api/public/train/context")
@app.post("/api/train/context")
async def training_context(req: Request):
    """Inspect active rule pack and failing benchmark cases."""
    try:
        body = await req.json()
    except Exception:
        body = {}
    raw_key = _extract_training_key(req, body)
    key_info = await asyncio.to_thread(verify_key, raw_key)
    if not key_info:
        raise HTTPException(status_code=401, detail="Invalid, missing, or revoked training key.")
    
    session_id = body.get("session_id")
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    
    return await asyncio.to_thread(get_training_context, session_id, key_info)

@app.post("/api/public/train/propose")
@app.post("/api/train/propose")
async def training_propose(req: Request):
    """Propose candidate rule items. Server runs benchmark immediately off the event loop."""
    body = await _read_json_dict(req, allow_empty=True)
    raw_key = _extract_training_key(req, body)
    key_info = await asyncio.to_thread(verify_key, raw_key)
    if not key_info:
        raise HTTPException(status_code=401, detail="Invalid, missing, or revoked training key.")
    
    session_id = body.get("session_id")
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    
    items = body.get("items", [])
    if not isinstance(items, list):
        raise HTTPException(status_code=400, detail="items must be a list")
    model = body.get("model")
    note = body.get("note")
    
    return await asyncio.to_thread(propose_training_rules, session_id, key_info, items, model=model, note=note)

@app.post("/api/public/train/finish")
@app.post("/api/train/finish")
async def training_finish(req: Request):
    """Close the training session and record final aggregate metrics."""
    try:
        body = await req.json()
    except Exception:
        body = {}
    raw_key = _extract_training_key(req, body)
    key_info = await asyncio.to_thread(verify_key, raw_key)
    if not key_info:
        raise HTTPException(status_code=401, detail="Invalid, missing, or revoked training key.")
    
    session_id = body.get("session_id")
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    
    summary = body.get("summary")
    return await asyncio.to_thread(finish_training_session, session_id, key_info, summary=summary)


@app.post("/api/public/train/key/generate")
@app.post("/api/train/key/generate")
async def training_key_generate(req: Request):
    """Generate a new autonomous training key for LLMs (admin-only in production)."""
    from app.runtime_guard import is_testing_env
    if not is_testing_env() and not await _is_admin_request_async(req):
        raise HTTPException(status_code=403, detail="Admin authorization required to generate training keys.")
    try:
        body = await req.json()
    except Exception:
        body = {}
    label = body.get("label") or "Generated Autonomous Training Key"
    lang = body.get("language") or "ka"
    scope = body.get("scope") or "both"
    key_data = await asyncio.to_thread(generate_new_training_key, label=label, language=lang, scope=scope)
    return {
        "status": "success",
        "key": key_data["key"],
        "key_prefix": key_data["key_prefix"],
        "label": key_data["label"],
        "language": key_data["language"],
        "created_at": key_data["created_at"],
        "instructions_url": "/api/public/train/guide"
    }


# ==============================================================================
# EmbeddingGemma 2 Multimodal Endpoints (Scanned Docs, Books, and Cross-Modal Search)
# ==============================================================================

try:
    from app.embeddinggemma_engine import get_embeddinggemma_engine
except ImportError:
    get_embeddinggemma_engine = None

@app.get("/api/embeddinggemma/health")
async def embeddinggemma_health():
    """Health check for EmbeddingGemma 2 multimodal sub-engine."""
    if not get_embeddinggemma_engine:
        return {"status": "unavailable", "detail": "Module not loaded"}
    engine = await asyncio.to_thread(get_embeddinggemma_engine)
    return {
        "status": "online",
        "model": "google/embeddinggemma-2",
        "is_production_model": engine.is_production_model,
        "target_mrl_dim": engine.target_dim,
        "indexed_records_count": len(engine.index_records)
    }

@app.post("/api/embeddinggemma/search")
async def embeddinggemma_search(req: Request):
    """Cross-modal semantic search across scanned book pages and audio chunks."""
    if not _runtime_guard.is_testing_env() and not await _is_admin_request_async(req):
        raise HTTPException(status_code=403, detail="Shared document index requires admin access")
    if not get_embeddinggemma_engine:
        raise HTTPException(status_code=503, detail="EmbeddingGemma engine is not available")
    body = await _read_json_dict(req)
    query = str(body.get("query") or "").strip()
    top_k = _parse_int(body.get("top_k"), 5, minimum=1, maximum=100, field="top_k")
    dim = _parse_int(body.get("dim"), 256, minimum=32, maximum=2048, field="dim")
    if not query:
        raise HTTPException(status_code=400, detail="Query parameter is required")
    
    engine = await asyncio.to_thread(get_embeddinggemma_engine)
    matches = await asyncio.to_thread(engine.search, query=query, top_k=top_k, dim=dim)
    return {
        "query": query,
        "dimension": dim,
        "matches": matches
    }

@app.post("/api/embeddinggemma/index-page")
async def embeddinggemma_index_page(req: Request):
    """Indexes a scanned book page or text chunk in the EmbeddingGemma 2 vector space."""
    if not _runtime_guard.is_testing_env() and not await _is_admin_request_async(req):
        raise HTTPException(status_code=403, detail="Shared document index requires admin access")
    if not get_embeddinggemma_engine:
        raise HTTPException(status_code=503, detail="EmbeddingGemma engine is not available")
    body = await _read_json_dict(req)
    doc_id = str(body.get("doc_id") or "doc_default")
    page_number = _parse_int(body.get("page_number"), 1, minimum=1, maximum=100000, field="page_number")
    title = str(body.get("title") or f"Page {page_number}")
    text_content = body.get("text_content")

    engine = await asyncio.to_thread(get_embeddinggemma_engine)
    record = await asyncio.to_thread(engine.index_page, doc_id=doc_id, page_number=page_number, title=title, text_content=text_content)
    return {
        "status": "indexed",
        "record": record
    }

@app.post("/api/embeddinggemma/transcribe-and-translate")
async def embeddinggemma_transcribe_and_translate(req: Request):
    """
    Decodes a visual document crop or book page into verbatim transcription and neural translation.
    """
    if not _runtime_guard.is_testing_env() and not await _is_admin_request_async(req):
        raise HTTPException(status_code=403, detail="Shared document index requires admin access")
    if not get_embeddinggemma_engine:
        raise HTTPException(status_code=503, detail="EmbeddingGemma engine is not available")
    body = await _read_json_dict(req)
    query_or_doc_id = str(body.get("query_or_doc_id") or body.get("doc_id") or "")
    target_language = str(body.get("target_language") or "ka")
    text_content = body.get("text_content") or body.get("text")

    engine = await asyncio.to_thread(get_embeddinggemma_engine)
    result = await asyncio.to_thread(
        engine.transcribe_and_translate,
        query_or_doc_id=query_or_doc_id,
        target_language=target_language,
        text_content=text_content
    )
    return JSONResponse(result)



