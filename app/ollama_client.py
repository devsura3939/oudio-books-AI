# -*- coding: utf-8 -*-
"""
Native Ollama Client for EngBot Smart Brain (OCI Ampere A1 4-core / 24 GB RAM).

Key capabilities:
- Uses Ollama's native `/api/chat` endpoint so `"think": false` is reliably honored
  on thinking-capable models (`qwen3.5:4b`, `gemma4`, etc.) — eliminating 20-40s of
  wasted hidden reasoning tokens on CPU.
- Defensively strips any stray `<think>...</think>` tags if a model or proxy emits them.
- Smart RAM-aware dual-model selection (`select_local_model`) inspecting `/api/ps` and
  `/api/tags` so hot models are reused with zero cold-swap stalls:
    * Georgian (`ka`): `ENGBOT_KA_LLM_MODEL` / `KONA_MODEL` (`kona2-small-3.8B:latest`)
      or `gemma4:e4b-it-qat` when configured.
    * English (`en`): `ENGBOT_EN_LLM_MODEL` / `qwen3.5:4b` (when installed & hot or
      dual-model mode enabled) -> `qwen2.5:3b` -> currently resident model.
    * Vision OCR (`vision=True`): `ENGBOT_VISION_LLM_MODEL` / `qwen3.5:4b` -> `gemma4`.
- Supports streaming token generation (`ollama_chat_stream`) and selective Vision OCR
  (`ollama_vision_ocr`) with automatic 1280px downscaling for fast CPU ViT encoding.
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import threading
import time
from typing import Any, Dict, Generator, List, Optional, Set, Tuple

import httpx

from app.runtime_guard import acquire_llm_slot, get_sync_http_client

_THINK_BLOCK_RE = re.compile(r"<think>[\s\S]*?</think>\s*", re.IGNORECASE)
_UNCLOSED_THINK_RE = re.compile(r"<think>[\s\S]*$", re.IGNORECASE)

_META_LOCK = threading.Lock()
_PS_REFRESH_LOCK = threading.Lock()
_TAGS_REFRESH_LOCK = threading.Lock()
_HEALTH_REFRESH_LOCK = threading.Lock()

_PS_CACHE: Dict[str, Any] = {"ts": 0.0, "initialized": False, "ok": False, "models": set()}
_TAGS_CACHE: Dict[str, Any] = {"ts": 0.0, "initialized": False, "ok": False, "models": set()}
_HEALTH_CACHE: Dict[str, Any] = {"ts": 0.0, "initialized": False, "payload": None}
_PROBE_STATS: Dict[str, int] = {
    "ps_hits": 0,
    "ps_misses": 0,
    "tags_hits": 0,
    "tags_misses": 0,
    "health_hits": 0,
    "health_misses": 0,
}

# Default probe cache TTL (5s with double-checked refresh lock to eliminate thundering herds)
DEFAULT_PROBE_CACHE_TTL_SEC = 5.0


def _build_ollama_timeout(read_timeout: float, connect_timeout: float = 3.0) -> httpx.Timeout:
    """Return split connect/write/pool/read timeouts so dead sockets fail fast in <= 3s."""
    r_to = max(0.5, float(read_timeout))
    return httpx.Timeout(
        connect=min(float(connect_timeout), r_to),
        read=r_to,
        write=min(10.0, r_to),
        pool=min(5.0, r_to),
    )


def invalidate_ollama_probe_caches() -> None:
    """Reset cached `/api/ps`, `/api/tags`, and health probe entries (useful for tests/reconnect)."""
    with _META_LOCK:
        _PS_CACHE.update({"ts": 0.0, "initialized": False, "ok": False, "models": set()})
        _TAGS_CACHE.update({"ts": 0.0, "initialized": False, "ok": False, "models": set()})
        _HEALTH_CACHE.update({"ts": 0.0, "initialized": False, "payload": None})


def get_ollama_probe_cache_stats() -> Dict[str, Any]:
    """Return live hit/miss counters for Ollama probe caching."""
    with _META_LOCK:
        return {
            **dict(_PROBE_STATS),
            "ps_initialized": bool(_PS_CACHE["initialized"]),
            "tags_initialized": bool(_TAGS_CACHE["initialized"]),
            "ps_ok": bool(_PS_CACHE["ok"]),
            "tags_ok": bool(_TAGS_CACHE["ok"]),
        }

# Uniform KV-cache context window across ALL Ollama requests so Ollama never reloads
# the model (~5.4s penalty) or flushes its prompt KV-cache between translate/recap/glossary calls.
DEFAULT_OLLAMA_NUM_CTX = max(2048, min(8192, int(os.environ.get("ENGBOT_OLLAMA_NUM_CTX", "4096") or "4096")))


def get_uniform_num_ctx(requested: Optional[int] = None) -> int:
    """Return a uniform num_ctx so Ollama keeps the KV-cache hot with 0s model reload."""
    if requested is None or int(requested) <= DEFAULT_OLLAMA_NUM_CTX:
        return DEFAULT_OLLAMA_NUM_CTX
    return min(8192, int(requested))


def strip_thinking_tags(text: str) -> str:
    """Remove any `<think>...</think>` reasoning blocks defensively."""
    if not text:
        return ""
    cleaned = _THINK_BLOCK_RE.sub("", text)
    if "<think>" in cleaned.lower():
        cleaned = _UNCLOSED_THINK_RE.sub("", cleaned)
    return cleaned.strip()


def get_ollama_base_url() -> str:
    """Derive Ollama base URL (e.g. http://127.0.0.1:11434) from KONA_OLLAMA_URL or OLLAMA_BASE_URL."""
    explicit = os.environ.get("OLLAMA_BASE_URL", "").strip()
    if explicit:
        return explicit.rstrip("/")
    raw = os.environ.get("KONA_OLLAMA_URL", "http://127.0.0.1:11434/v1/chat/completions").strip()
    if "/v1/" in raw:
        return raw.split("/v1/")[0].rstrip("/")
    if "/api/" in raw:
        return raw.split("/api/")[0].rstrip("/")
    return raw.rstrip("/") or "http://127.0.0.1:11434"


def get_loaded_ollama_models(ttl_sec: float = DEFAULT_PROBE_CACHE_TTL_SEC) -> Set[str]:
    """
    Query Ollama `/api/ps` (cached 5s by default with double-checked refresh lock)
    to see which models are already hot in RAM without stampeding Ollama under load.
    """
    ttl = max(0.0, float(ttl_sec))
    now = time.monotonic()
    with _META_LOCK:
        if _PS_CACHE["initialized"] and (now - _PS_CACHE["ts"]) < ttl:
            _PROBE_STATS["ps_hits"] += 1
            return set(_PS_CACHE["models"])

    with _PS_REFRESH_LOCK:
        now = time.monotonic()
        with _META_LOCK:
            if _PS_CACHE["initialized"] and (now - _PS_CACHE["ts"]) < ttl:
                _PROBE_STATS["ps_hits"] += 1
                return set(_PS_CACHE["models"])

        models: Set[str] = set()
        ok = False
        try:
            resp = get_sync_http_client().get(
                f"{get_ollama_base_url()}/api/ps",
                timeout=_build_ollama_timeout(1.5, connect_timeout=1.0),
            )
            if resp.status_code == 200:
                ok = True
                data = resp.json()
                for item in data.get("models", []) or []:
                    name = str(item.get("name") or item.get("model") or "").strip()
                    if name:
                        models.add(name)
        except Exception:
            pass

        with _META_LOCK:
            _PROBE_STATS["ps_misses"] += 1
            _PS_CACHE["ts"] = time.monotonic()
            _PS_CACHE["initialized"] = True
            _PS_CACHE["ok"] = ok
            _PS_CACHE["models"] = models
        return set(models)


def get_installed_ollama_models(ttl_sec: float = DEFAULT_PROBE_CACHE_TTL_SEC) -> Set[str]:
    """
    Query Ollama `/api/tags` (cached 5s by default with double-checked refresh lock)
    to discover installed local models without repeated blocking probes under load.
    """
    ttl = max(0.0, float(ttl_sec))
    now = time.monotonic()
    with _META_LOCK:
        if _TAGS_CACHE["initialized"] and (now - _TAGS_CACHE["ts"]) < ttl:
            _PROBE_STATS["tags_hits"] += 1
            return set(_TAGS_CACHE["models"])

    with _TAGS_REFRESH_LOCK:
        now = time.monotonic()
        with _META_LOCK:
            if _TAGS_CACHE["initialized"] and (now - _TAGS_CACHE["ts"]) < ttl:
                _PROBE_STATS["tags_hits"] += 1
                return set(_TAGS_CACHE["models"])

        models: Set[str] = set()
        ok = False
        try:
            resp = get_sync_http_client().get(
                f"{get_ollama_base_url()}/api/tags",
                timeout=_build_ollama_timeout(1.5, connect_timeout=1.0),
            )
            if resp.status_code == 200:
                ok = True
                data = resp.json()
                for item in data.get("models", []) or []:
                    name = str(item.get("name") or item.get("model") or "").strip()
                    if name:
                        models.add(name)
        except Exception:
            pass

        with _META_LOCK:
            _PROBE_STATS["tags_misses"] += 1
            _TAGS_CACHE["ts"] = time.monotonic()
            _TAGS_CACHE["initialized"] = True
            _TAGS_CACHE["ok"] = ok
            _TAGS_CACHE["models"] = models
        return set(models)


def check_ollama_health(ttl_sec: float = DEFAULT_PROBE_CACHE_TTL_SEC) -> Dict[str, Any]:
    """
    Fast cached Ollama liveness & model residency probe (5s TTL with singleflight lock).
    Uses shared persistent keep-alive HTTP pooling and never blocks concurrent callers.
    """
    ttl = max(0.0, float(ttl_sec))
    now = time.monotonic()
    with _META_LOCK:
        if _HEALTH_CACHE["initialized"] and _HEALTH_CACHE["payload"] is not None and (now - _HEALTH_CACHE["ts"]) < ttl:
            _PROBE_STATS["health_hits"] += 1
            cached = dict(_HEALTH_CACHE["payload"])
            cached["cached"] = True
            return cached

    with _HEALTH_REFRESH_LOCK:
        now = time.monotonic()
        with _META_LOCK:
            if _HEALTH_CACHE["initialized"] and _HEALTH_CACHE["payload"] is not None and (now - _HEALTH_CACHE["ts"]) < ttl:
                _PROBE_STATS["health_hits"] += 1
                cached = dict(_HEALTH_CACHE["payload"])
                cached["cached"] = True
                return cached

        t0 = time.perf_counter()
        loaded = get_loaded_ollama_models(ttl_sec=ttl)
        installed = get_installed_ollama_models(ttl_sec=ttl)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        with _META_LOCK:
            reachable = bool(_PS_CACHE["ok"] or _TAGS_CACHE["ok"])
            payload = {
                "reachable": reachable,
                "base_url": get_ollama_base_url(),
                "loaded_models": sorted(loaded),
                "installed_count": len(installed),
                "latency_ms": latency_ms,
                "cached": False,
            }
            _PROBE_STATS["health_misses"] += 1
            _HEALTH_CACHE["ts"] = time.monotonic()
            _HEALTH_CACHE["initialized"] = True
            _HEALTH_CACHE["payload"] = dict(payload)
        return payload


def _match_model_prefix(candidates: Set[str], prefixes: List[str]) -> Optional[str]:
    for pref in prefixes:
        if not pref:
            continue
        for m in candidates:
            if m == pref or m.startswith(pref):
                return m
    return None


def is_translategemma_model(model_name: Optional[str]) -> bool:
    """Return True if the Ollama model tag refers to a Google TranslateGemma model."""
    if not model_name:
        return False
    low = str(model_name).strip().lower()
    return "translategemma" in low or low.startswith("translate-gemma")


def get_installed_translategemma_model() -> Optional[str]:
    """Return an installed/loaded TranslateGemma model tag if present in Ollama, else None."""
    prefs = ["translategemma:4b", "translategemma:12b", "translategemma"]
    return (
        _match_model_prefix(get_loaded_ollama_models(), prefs)
        or _match_model_prefix(get_installed_ollama_models(), prefs)
    )


_TG_LANG_NAMES: Dict[str, Tuple[str, str]] = {
    "en": ("English", "en"),
    "ka": ("Georgian", "ka"),
    "de": ("German", "de"),
    "fr": ("French", "fr"),
    "es": ("Spanish", "es"),
    "ru": ("Russian", "ru"),
}


def format_translategemma_prompt(
    text: str,
    src_lang: str = "en",
    tgt_lang: str = "ka",
    chapter_brief: str = "",
    glossary_hint: str = "",
    prev_anchor: str = "",
) -> str:
    """
    Build Google TranslateGemma's official Ollama prompt template, preserving the
    mandatory TWO blank lines (`\\n\\n\\n`) immediately before `{TEXT}`.
    Optional chapter/glossary/anchor hints stay compactly inside the instruction block
    before the closing directive so TranslateGemma never echoes reference text.
    """
    s_code = str(src_lang or "en").strip().lower()[:2]
    t_code = str(tgt_lang or "ka").strip().lower()[:2]
    src_name, src_iso = _TG_LANG_NAMES.get(s_code, ("English", s_code or "en"))
    tgt_name, tgt_iso = _TG_LANG_NAMES.get(t_code, ("Georgian", t_code or "ka"))

    header = (
        f"You are a professional {src_name} ({src_iso}) to {tgt_name} ({tgt_iso}) translator. "
        f"Your goal is to accurately convey the meaning and nuances of the original {src_name} text "
        f"while adhering to {tgt_name} grammar, vocabulary, and cultural sensitivities."
    )
    ref_lines: List[str] = []
    if chapter_brief and chapter_brief.strip():
        compact_brief = re.sub(r"\s+", " ", chapter_brief.strip())[:420]
        ref_lines.append(f"Context reference (do not translate or output): {compact_brief}")
    if glossary_hint and glossary_hint.strip():
        compact_gloss = re.sub(r"\s+", " ", glossary_hint.strip())[:320]
        ref_lines.append(f"Terminology reference (do not translate or output): {compact_gloss}")
    if prev_anchor and prev_anchor.strip():
        compact_anchor = re.sub(r"\s+", " ", prev_anchor.strip())[:280]
        ref_lines.append(f"Preceding continuity (do not translate or repeat): {compact_anchor}")

    directive = (
        f"Produce only the {tgt_name} translation, without any additional explanations or commentary. "
        f"Please translate the following {src_name} text into {tgt_name}:"
    )
    middle = ("\n" + "\n".join(ref_lines) + "\n") if ref_lines else "\n"
    # Official TranslateGemma template requires EXACTLY TWO blank lines before {TEXT}
    return f"{header}{middle}{directive}\n\n\n{text}"


def select_local_model(
    language: str = "en",
    task_type: str = "general",
    *,
    vision: bool = False,
    requested_model: Optional[str] = None,
) -> Optional[str]:
    """
    Pick the optimal local Ollama model for language + task while avoiding unintended
    cold-swaps when single-model residency is active:
    - Vision OCR: requires a vision-capable model (`qwen3.5:4b`, `gemma4`, `llava`, etc.).
    - Georgian (`ka`): prefers `ENGBOT_KA_LLM_MODEL` -> `KONA_MODEL` (`kona2-small-3.8B:latest`)
      -> `gemma4:e4b-it-qat`.
    - English (`en`): prefers `ENGBOT_EN_LLM_MODEL` -> `qwen3.5:4b` (when hot in RAM or
      dual-model mode enabled) -> `qwen2.5:3b` (when hot) -> currently resident model.
    """
    if requested_model and str(requested_model).strip():
        return str(requested_model).strip()

    ka_default = (
        os.environ.get("ENGBOT_KA_LLM_MODEL")
        or os.environ.get("KONA_MODEL")
        or "kona2-small-3.8B:latest"
    ).strip()
    en_env = os.environ.get("ENGBOT_EN_LLM_MODEL", "").strip()
    vision_env = os.environ.get("ENGBOT_VISION_LLM_MODEL", "").strip()

    # Fast paths with 0 probe HTTP calls when explicit env overrides are configured
    if vision:
        if vision_env:
            return vision_env
        vision_prefs = ["qwen3.5:4b", "qwen3.5", "gemma4:e4b", "gemma4", "qwen2.5vl", "llama3.2-vision"]
        loaded = get_loaded_ollama_models()
        found = _match_model_prefix(loaded, vision_prefs)
        if found:
            return found
        installed = get_installed_ollama_models()
        return _match_model_prefix(installed, vision_prefs)  # None if no vision model is installed locally

    lang = str(language or "en").strip().lower()[:2]
    if lang == "ka":
        if os.environ.get("ENGBOT_KA_LLM_MODEL"):
            return ka_default
        ka_prefs = [ka_default, "kona2-small-3.8B", "gemma4:e4b", "gemma4"]
        loaded = get_loaded_ollama_models()
        found = _match_model_prefix(loaded, ka_prefs)
        if found:
            return found
        installed = get_installed_ollama_models()
        return _match_model_prefix(installed, ka_prefs) or ka_default

    # English tasks (recaps, analysis, KA->EN translation, glossary)
    if en_env:
        return en_env

    en_prefs = ["qwen3.5:4b", "qwen3.5", "qwen2.5:3b", "gemma4:e4b", "gemma4"]
    loaded = get_loaded_ollama_models()
    # 1. Prefer an English-strong model if ALREADY hot in RAM (zero swap latency!)
    hot_en = _match_model_prefix(loaded, en_prefs)
    if hot_en:
        return hot_en

    # 2. If dual-model residency is enabled or nothing is loaded yet, prefer qwen3.5:4b if installed
    allow_multi = int(os.environ.get("OLLAMA_MAX_LOADED_MODELS", "1") or "1") >= 2
    if allow_multi or not loaded:
        installed = get_installed_ollama_models()
        installed_en = _match_model_prefix(installed, ["qwen3.5:4b", "qwen3.5", "gemma4:e4b"])
        if installed_en:
            return installed_en

    # 3. Otherwise stay on whichever non-TranslateGemma model is already hot (usually kona2-small-3.8B)
    #    TranslateGemma is strictly opt-in via explicit requested_model and never auto-selected for chat/KA.
    non_tg_loaded = [m for m in loaded if not is_translategemma_model(m)]
    if non_tg_loaded:
        return non_tg_loaded[0]
    return ka_default


def _parse_keep_alive(raw: Optional[str] = None) -> Any:
    """
    Normalize OLLAMA_KEEP_ALIVE for Ollama's native `/api/chat` JSON parser:
    Go's Duration parser rejects string "-1" with HTTP 400 (expects integer -1 or "24h").
    """
    val = str(raw if raw is not None else os.environ.get("OLLAMA_KEEP_ALIVE", "24h")).strip()
    if not val:
        return "24h"
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    return val


def ollama_chat(
    messages: List[Dict[str, Any]],
    *,
    model: Optional[str] = None,
    language: str = "en",
    task_type: str = "general",
    priority: str = "express",
    temperature: float = 0.2,
    max_tokens: int = 380,
    num_ctx: Optional[int] = None,
    think: bool = False,
    timeout: float = 75.0,
    wait_timeout: Optional[float] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[Optional[str], str]:
    """
    Execute a non-streaming chat completion via Ollama's native `/api/chat` with
    `"think": false`, priority-aware cross-worker bulkhead, pooled HTTP keep-alive,
    cancellation check, and clean OpenAI fallback.
    Returns `(content_text, short_model_name)` or `(None, "")`.
    """
    if cancel_event is not None and cancel_event.is_set():
        return None, ""
    chosen_model = model or select_local_model(language=language, task_type=task_type)
    if not chosen_model:
        return None, ""

    slot_wait = wait_timeout if wait_timeout is not None else (8.0 if priority == "express" else 0.5)
    base_url = get_ollama_base_url()
    keep_alive = _parse_keep_alive()
    num_thread = int(os.environ.get("OLLAMA_NUM_THREAD", str(os.cpu_count() or 4)))
    req_timeout = _build_ollama_timeout(timeout)

    with acquire_llm_slot(priority=priority, timeout=slot_wait) as acquired:
        if not acquired or (cancel_event is not None and cancel_event.is_set()):
            return None, ""

        client = get_sync_http_client()
        # 1. Native Ollama `/api/chat` (reliably honors `"think": false`, `keep_alive`, and uniform `num_ctx` KV-cache)
        effective_ctx = get_uniform_num_ctx(num_ctx)
        # Never apply repeat_penalty > 1.0 on translation/proofreading/OCR tasks:
        # empirical A/B proved repeat_penalty=1.08 corrupts Georgian subword tokens shared
        # with chapter_brief / reference_draft into gibberish.
        effective_repeat_penalty = 1.0 if task_type in ("translate", "proofread", "ocr_repair") else 1.08
        native_payload: Dict[str, Any] = {
            "model": chosen_model,
            "messages": messages,
            "stream": False,
            "think": bool(think),
            "keep_alive": keep_alive,
            "options": {
                "temperature": float(temperature),
                "num_predict": int(min(max_tokens, 2048)),
                "num_ctx": int(effective_ctx),
                "repeat_penalty": effective_repeat_penalty,
                "num_thread": max(1, min(num_thread, 8)),
            },
        }
        allow_v1_fallback = False
        try:
            resp = client.post(f"{base_url}/api/chat", json=native_payload, timeout=req_timeout)
            if resp.status_code == 200:
                data = resp.json()
                raw_text = (data.get("message", {}).get("content", "") or "").strip()
                cleaned = strip_thinking_tags(raw_text)
                done_reason = str(data.get("done_reason") or "").strip().lower()
                if cleaned and done_reason == "length" and task_type in ("translate", "proofread"):
                    # Guard against mid-sentence token truncation on long passages
                    if not re.search(r'[.!?…„“"»\])}\']\s*$', cleaned):
                        print(f"[ollama_client] Truncated {task_type} output (done_reason=length) from {chosen_model}; discarding partial chunk")
                        return None, ""
                if cleaned:
                    return cleaned, chosen_model.split(":")[0]
                return None, ""
            elif resp.status_code == 400 and not think:
                # Older Ollama builds reject unknown `think` field -> retry once without it
                native_payload.pop("think", None)
                resp2 = client.post(f"{base_url}/api/chat", json=native_payload, timeout=req_timeout)
                if resp2.status_code == 200:
                    data = resp2.json()
                    cleaned = strip_thinking_tags((data.get("message", {}).get("content", "") or "").strip())
                    if cleaned:
                        return cleaned, chosen_model.split(":")[0]
                return None, ""
            elif resp.status_code in (404, 405, 501):
                allow_v1_fallback = True
            else:
                return None, ""
        except Exception as e:
            print(f"[ollama_client] native /api/chat ({chosen_model}) note: {e}")
            # CRITICAL P0-1 FIX: NEVER fire a duplicate `/v1/chat/completions` request when
            # native `/api/chat` timed out — Ollama `-np 1` is still busy and a duplicate call
            # doubles latency into a 200-340s timeout storm!
            err_name = type(e).__name__.lower()
            err_msg = str(e).lower()
            if "timeout" in err_name or "timed out" in err_msg or "readtimeout" in err_name:
                return None, ""
            allow_v1_fallback = True

        if not allow_v1_fallback or (cancel_event is not None and cancel_event.is_set()):
            return None, ""

        # 2. Fallback to OpenAI-compatible `/v1/chat/completions` ONLY if custom proxy doesn't expose `/api/chat`
        try:
            v1_url = os.environ.get("KONA_OLLAMA_URL", f"{base_url}/v1/chat/completions")
            resp_v1 = client.post(
                v1_url,
                json={
                    "model": chosen_model,
                    "messages": messages,
                    "temperature": float(temperature),
                    "max_tokens": int(min(max_tokens, 2048)),
                    "keep_alive": keep_alive,
                    "stream": False,
                },
                timeout=req_timeout,
            )
            if resp_v1.status_code == 200:
                data = resp_v1.json()
                raw_text = (data.get("choices", [{}])[0].get("message", {}).get("content", "") or "").strip()
                cleaned = strip_thinking_tags(raw_text)
                if cleaned:
                    return cleaned, chosen_model.split(":")[0]
        except Exception as e2:
            print(f"[ollama_client] /v1/chat/completions fallback ({chosen_model}) note: {e2}")

    return None, ""


def ollama_chat_stream(
    messages: List[Dict[str, Any]],
    *,
    model: Optional[str] = None,
    language: str = "en",
    task_type: str = "recap",
    priority: str = "express",
    temperature: float = 0.2,
    max_tokens: int = 340,
    num_ctx: Optional[int] = None,
    think: bool = False,
    timeout: float = 60.0,
    cancel_event: Optional[threading.Event] = None,
) -> Generator[Tuple[str, str], None, None]:
    """
    Stream text chunks live from Ollama native `/api/chat` (`stream: true`, `think: false`).
    Yields `(delta_text, short_model_name)` while stripping any `<think>...</think>` blocks.
    Respects `cancel_event` so disconnected SSE clients immediately close the upstream
    stream and release the cross-worker Ollama bulkhead slot.
    """
    if cancel_event is not None and cancel_event.is_set():
        return
    chosen_model = model or select_local_model(language=language, task_type=task_type)
    if not chosen_model:
        return
    short_name = chosen_model.split(":")[0]
    base_url = get_ollama_base_url()
    keep_alive = _parse_keep_alive()
    num_thread = int(os.environ.get("OLLAMA_NUM_THREAD", str(os.cpu_count() or 4)))
    req_timeout = _build_ollama_timeout(timeout)

    slot_wait = 8.0 if priority == "express" else 0.5
    with acquire_llm_slot(priority=priority, timeout=slot_wait) as acquired:
        if not acquired or (cancel_event is not None and cancel_event.is_set()):
            return

        effective_ctx = get_uniform_num_ctx(num_ctx)
        effective_repeat_penalty = 1.0 if task_type in ("translate", "proofread", "ocr_repair") else 1.08
        payload: Dict[str, Any] = {
            "model": chosen_model,
            "messages": messages,
            "stream": True,
            "think": bool(think),
            "keep_alive": keep_alive,
            "options": {
                "temperature": float(temperature),
                "num_predict": int(min(max_tokens, 2048)),
                "num_ctx": int(effective_ctx),
                "repeat_penalty": effective_repeat_penalty,
                "num_thread": max(1, min(num_thread, 8)),
            },
        }
        client = get_sync_http_client()
        in_think = False
        pending = ""

        def _filter_chunk(chunk: str) -> str:
            nonlocal in_think, pending
            buf = pending + chunk
            pending = ""
            out = []
            while buf:
                if in_think:
                    end_idx = buf.lower().find("</think>")
                    if end_idx == -1:
                        pending = buf[-10:] if len(buf) > 10 else buf
                        break
                    buf = buf[end_idx + len("</think>"):]
                    in_think = False
                else:
                    start_idx = buf.lower().find("<think>")
                    if start_idx == -1:
                        # Hold trailing partial `<thin` so we don't leak half a tag
                        lt = buf.rfind("<")
                        if lt != -1 and len(buf) - lt < 8:
                            out.append(buf[:lt])
                            pending = buf[lt:]
                        else:
                            out.append(buf)
                        break
                    out.append(buf[:start_idx])
                    buf = buf[start_idx + len("<think>"):]
                    in_think = True
            return "".join(out)

        def _stream_once(req_payload: Dict[str, Any]):
            with client.stream("POST", f"{base_url}/api/chat", json=req_payload, timeout=req_timeout) as resp:
                if resp.status_code == 400 and "think" in req_payload:
                    return False
                if resp.status_code != 200:
                    return True
                for line in resp.iter_lines():
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    delta = (obj.get("message", {}).get("content") or "")
                    if delta:
                        clean_delta = _filter_chunk(delta)
                        if clean_delta:
                            yield clean_delta, short_name
                    if obj.get("done"):
                        break
                if pending and not in_think and not (cancel_event is not None and cancel_event.is_set()):
                    yield pending, short_name
                return True

        try:
            gen = _stream_once(payload)
            need_retry = False
            try:
                while True:
                    yield next(gen)
            except StopIteration as stop:
                if stop.value is False:
                    need_retry = True
            if need_retry and not (cancel_event is not None and cancel_event.is_set()):
                payload.pop("think", None)
                gen2 = _stream_once(payload)
                try:
                    while True:
                        yield next(gen2)
                except StopIteration:
                    pass
        except Exception as e:
            print(f"[ollama_client] stream ({chosen_model}) note: {e}")


def ollama_vision_ocr(
    image_bytes: bytes,
    prompt: str,
    *,
    model: Optional[str] = None,
    max_edge: int = 1280,
    timeout: float = 55.0,
) -> Tuple[Optional[str], str]:
    """
    Selective Zero-Key Vision OCR using a local vision-capable Ollama model (`qwen3.5:4b`
    or `gemma4:e4b-it-qat`) with `"think": false` and automatic 1280px downscaling so
    4-core CPU ViT encoding stays bounded and never starves other users.
    """
    chosen_model = model or select_local_model(vision=True)
    if not chosen_model or not image_bytes:
        return None, ""

    # Downscale image to <= 1280px JPEG so Vision Transformer tokenization is fast on CPU
    prepared_bytes = image_bytes
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        w, h = img.size
        if max(w, h) > max_edge:
            scale = max_edge / float(max(w, h))
            img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=88, optimize=True)
        prepared_bytes = buf.getvalue()
    except Exception:
        pass

    b64_img = base64.b64encode(prepared_bytes).decode("ascii")
    messages = [
        {
            "role": "user",
            "content": prompt,
            "images": [b64_img],
        }
    ]
    return ollama_chat(
        messages,
        model=chosen_model,
        task_type="vision_ocr",
        priority="express",
        temperature=0.0,
        max_tokens=1400,
        num_ctx=4096,
        think=False,
        timeout=timeout,
        wait_timeout=4.0,
    )
