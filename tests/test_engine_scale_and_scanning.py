# -*- coding: utf-8 -*-
"""
Regression & Architecture Tests for Multi-User Concurrency, Resource Bulkheads,
Smart Small-vs-Big Model Orchestration, and Upgraded PDF/Image Scanning Pipeline.
"""

import concurrent.futures
import threading
import time
from types import SimpleNamespace as NS
from unittest.mock import patch

from PIL import Image, ImageDraw
from starlette.testclient import TestClient

from app.main import app
from app.runtime_guard import TranslationCache, TokenBucketLimiter, _Bulkhead, get_runtime_health
from app.translation_engine import classify_translation_complexity, translate_text
from app.image_processor import (
    deskew_image,
    enhance_page_image,
    estimate_skew_angle,
    is_blank_page_image,
)
from app.pdf_processor import strip_running_headers_footers, _split_text_cleanly


def test_health_endpoint_reports_bulkheads_and_cache():
    client = TestClient(app)
    res = client.get("/api/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert "local_llm" in data["bulkheads"]
    assert "ocr_cpu" in data["bulkheads"]
    assert "ffmpeg" in data["bulkheads"]
    assert "cloud_api" in data["bulkheads"]
    assert "hit_rate_pct" in data["translation_cache"]


def test_translation_cache_coalesces_concurrent_identical_requests():
    cache = TranslationCache(max_entries=32, max_bytes=1024 * 1024, ttl_seconds=60.0)
    compute_calls = 0
    lock = threading.Lock()

    def slow_compute():
        nonlocal compute_calls
        with lock:
            compute_calls += 1
        time.sleep(0.08)
        return "გამარჯობა სამყარო.", "gemini-2.5-flash"

    key = cache.make_key("en", "ka", "auto", "Hello world.")
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(cache.get_or_compute, key, slow_compute) for _ in range(6)]
        results = [f.result() for f in futs]

    assert compute_calls == 1, "All 6 simultaneous callers must coalesce into 1 upstream call"
    assert all(r[0] == "გამარჯობა სამყარო." for r in results)
    assert cache.stats()["coalesced"] == 5

    # Subsequent call hits LRU cache directly with 0 compute calls
    cached_text, cached_eng = cache.get_or_compute(key, slow_compute)
    assert compute_calls == 1
    assert cached_text == "გამარჯობა სამყარო."
    assert "+cache" in cached_eng


def test_bulkhead_enforces_concurrency_cap_and_fast_fail():
    bh = _Bulkhead("test_ollama", limit=2)
    entered = threading.Event()
    release = threading.Event()
    holder_count = 0
    count_lock = threading.Lock()

    def hold_slot():
        nonlocal holder_count
        with bh.acquire(timeout=1.0) as ok:
            assert ok
            with count_lock:
                holder_count += 1
                if holder_count == 2:
                    entered.set()
            release.wait(timeout=2.0)

    t1 = threading.Thread(target=hold_slot)
    t2 = threading.Thread(target=hold_slot)
    t1.start()
    t2.start()
    assert entered.wait(timeout=1.0)

    # 3rd caller must fast-fail cleanly so it can spill over to cloud instead of queuing 45s
    with bh.acquire(timeout=0.05) as third_ok:
        assert third_ok is False
    assert bh.stats()["rejected_total"] == 1

    release.set()
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)
    assert bh.stats()["active"] == 0
    assert bh.stats()["peak"] == 2


def test_token_bucket_rate_limiter_bounds_bursts(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("TESTING", raising=False)
    limiter = TokenBucketLimiter(max_clients=32)
    assert limiter.allow("ocr", "1.2.3.4", capacity=2.0, refill_per_sec=0.5)[0] is True
    assert limiter.allow("ocr", "1.2.3.4", capacity=2.0, refill_per_sec=0.5)[0] is True
    allowed, retry = limiter.allow("ocr", "1.2.3.4", capacity=2.0, refill_per_sec=0.5)
    assert allowed is False
    assert retry >= 1.0
    # Different IP is unaffected
    assert limiter.allow("ocr", "5.6.7.8", capacity=2.0, refill_per_sec=0.5)[0] is True


def test_complexity_classifier_separates_small_routine_vs_big_literary():
    simple = classify_translation_complexity("Chapter 4. The morning was quiet.")
    assert simple["tier"] == "small"
    assert simple["score"] < 28

    complex_lit = classify_translation_complexity(
        '"Never surrender," Malachi Constant whispered as he caught his breath; '
        'although 12 ships had vanished out of the blue across the void, Rumfoord refused to yield '
        'and insisted they would not turn back unless the storm subsided.'
    )
    assert complex_lit["tier"] == "big"
    assert complex_lit["score"] >= 28
    assert "dialogue" in complex_lit["reasons"]


def test_concurrent_translate_requests_keep_per_request_context_isolated():
    seen_contexts = []
    lock = threading.Lock()

    def fake_kona(text, src, tgt, context_before="", context_after="", force=False, **kw):
        time.sleep(0.03)
        with lock:
            seen_contexts.append((text, context_before, force))
        return "მან კარი გააღო."

    with patch("app.translation_engine.translate_with_kona", side_effect=fake_kona), \
         patch("app.translation_engine.genai", None), \
         patch("app.translation_engine.load_active_pack", None):
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(
                translate_text,
                "He opened the door.",
                "en",
                "ka",
                None,
                {"before": "USER_A_CTX", "prefer_engine": "kona"},
            )
            f2 = pool.submit(
                translate_text,
                "She closed the gate.",
                "en",
                "ka",
                None,
                {"before": "USER_B_CTX", "prefer_engine": "kona"},
            )
            r1 = f1.result()
            r2 = f2.result()

    assert r1["success"] and r2["success"]
    ctx_map = {t: b for t, b, _ in seen_contexts}
    assert ctx_map["He opened the door."] == "USER_A_CTX"
    assert ctx_map["She closed the gate."] == "USER_B_CTX"
    assert "COMMERCIAL TAX INVOICE" not in ctx_map["He opened the door."]


def test_image_blank_detection_deskew_and_max_edge_cap():
    # Blank page vs printed text lines
    blank = Image.new("L", (400, 600), color=250)
    assert is_blank_page_image(blank) is True

    page = Image.new("L", (500, 700), color=248)
    draw = ImageDraw.Draw(page)
    for y in range(80, 620, 28):
        draw.rectangle([60, y, 440, y + 6], fill=25)
    assert is_blank_page_image(page) is False

    # Tilt the page by +3.5 degrees and verify deskew estimator detects the tilt direction
    tilted = page.rotate(3.5, resample=Image.Resampling.BICUBIC, fillcolor=248)
    angle = estimate_skew_angle(tilted)
    assert 2.0 <= angle <= 5.0, f"Expected ~3.5° skew detection, got {angle}"

    straightened = deskew_image(tilted)
    assert straightened.size == tilted.size

    # Bounded max_edge prevents OOM upscaling spikes (e.g. 1399px * 3 = 4197px -> capped <= 2600px)
    mid = Image.new("RGB", (1390, 1000), color=(240, 240, 240))
    enhanced = enhance_page_image(mid, target_dpi_dim=2400, max_edge=2400)
    assert max(enhanced.size) <= 2400


def test_pdf_running_header_stripping_and_clean_sentence_splitting():
    pages = [
        f"ZERO TO ONE\nActual paragraph content on page {i}. It continues cleanly.\nPETER THIEL"
        for i in range(1, 7)
    ]
    cleaned = strip_running_headers_footers(pages)
    for i, p in enumerate(cleaned, start=1):
        assert "ZERO TO ONE" not in p
        assert "PETER THIEL" not in p
        assert f"Actual paragraph content on page {i}." in p

    # Oversized chapter split must never cut mid-sentence
    long_text = "\n\n".join(
        [f"Paragraph {i} contains a complete sentence about startups and technology." for i in range(1, 260)]
    )
    parts = _split_text_cleanly(long_text, target_words=400)
    assert len(parts) >= 4
    for part in parts:
        assert part.endswith("."), "Every subdivided chapter part must end cleanly at a sentence/paragraph boundary"
