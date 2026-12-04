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


def test_production_admin_auth_requires_cryptographic_jwt_and_rejects_spoofed_header(monkeypatch):
    import base64
    import hashlib
    import hmac
    import json

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("TESTING", raising=False)
    monkeypatch.setenv("SUPABASE_JWT_SECRET", "unit-test-super-secret-jwt-key-32bytes!")
    monkeypatch.setenv("ADMIN_EMAIL", "ananiadevsurashvili@gmail.com")

    client = TestClient(app)

    # 1. Spoofed X-Admin-Email header MUST be rejected in production mode
    r_spoof = client.get("/api/supabase/books", headers={"X-Admin-Email": "ananiadevsurashvili@gmail.com"})
    assert r_spoof.status_code == 403

    r_key_spoof = client.post(
        "/api/settings/ai-key",
        json={"gemini_key": "fake"},
        headers={"X-Admin-Email": "ananiadevsurashvili@gmail.com"},
    )
    assert r_key_spoof.status_code == 403

    # 2. Unsigned or wrong-secret JWT MUST be rejected
    def _make_jwt(payload, secret):
        h = base64.urlsafe_b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()).rstrip(b"=").decode()
        p = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
        sig = base64.urlsafe_b64encode(
            hmac.new(secret.encode(), f"{h}.{p}".encode(), hashlib.sha256).digest()
        ).rstrip(b"=").decode()
        return f"{h}.{p}.{sig}"

    bad_jwt = _make_jwt({"sub": "u1", "email": "ananiadevsurashvili@gmail.com", "exp": int(time.time()) + 3600}, "wrong-secret")
    assert client.get("/api/supabase/books", headers={"Authorization": f"Bearer {bad_jwt}"}).status_code == 403

    # 3. Valid HMAC-signed admin JWT is accepted
    good_jwt = _make_jwt({"sub": "u1", "email": "ananiadevsurashvili@gmail.com", "exp": int(time.time()) + 3600}, "unit-test-super-secret-jwt-key-32bytes!")
    with patch("app.main.fetch_supabase_books", return_value=[]):
        ok_resp = client.get("/api/supabase/books", headers={"Authorization": f"Bearer {good_jwt}"})
        assert ok_resp.status_code == 200

    # 4. Unauthenticated Ollama proxy must return 401 in production mode
    r_proxy = client.get("/api/v1/models")
    assert r_proxy.status_code == 401


def test_audio_endpoints_block_path_traversal():
    client = TestClient(app)
    r1 = client.get("/api/audio/preview/..%2F..%2F.env")
    assert r1.status_code in (400, 404)
    r2 = client.get("/api/audio/..%2Fapp/main.py")
    assert r2.status_code in (400, 404)


def test_training_pack_ram_cache_avoids_repeated_disk_reads(tmp_path, monkeypatch):
    import app.training_engine as te

    ka_file = tmp_path / "active_pack_ka.json"
    monkeypatch.setattr(te, "ACTIVE_PACK_KA_FILE", ka_file)
    monkeypatch.setattr(te, "_STORAGE_INITIALIZED", True)
    te._PACK_FILE_CACHE.clear()
    te.save_active_pack("ka", {"language": "ka", "version": 3, "enabled": True, "items": [{"type": "autofix", "pattern": "foo", "replacement": "bar"}]})

    first = te.load_active_pack("ka")
    assert first["version"] == 3
    with patch("pathlib.Path.read_text", side_effect=AssertionError("Should hit RAM cache when mtime_ns unchanged")):
        second = te.load_active_pack("ka")
        assert second["version"] == 3
    assert te.apply_pack("foo baz", second["items"], kind="translate") == "bar baz"


def test_embeddinggemma_thread_safety_and_atomic_save(tmp_path):
    import numpy as np
    from app.embeddinggemma_engine import EmbeddingGemmaEngine

    eng = EmbeddingGemmaEngine(target_dim=64)
    eng.storage_file = str(tmp_path / "eg_test.json")

    # Verify global numpy random state is untouched by encode_text
    np.random.seed(12345)
    expected_next = np.random.random()
    np.random.seed(12345)
    _ = eng.encode_text("Georgian literature and neural audio synthesis", dim=64)
    actual_next = np.random.random()
    assert actual_next == expected_next, "encode_text must use thread-local RNG, never mutate global np.random"

    # Atomic save + anonymous OCR does NOT pollute index
    before_len = len(eng.index_records)
    eng.enhance_ocr_with_embeddinggemma("Sample scanned text without book id.")
    assert len(eng.index_records) == before_len
    eng.enhance_ocr_with_embeddinggemma("Sample book page text.", book_context_id="book_unit_1")
    assert any(r["doc_id"] == "book_unit_1" for r in eng.index_records)
    assert (tmp_path / "eg_test.json").exists()


def test_acadnusx_decoder_and_book_glossary_and_timed_tts():
    from app.pdf_processor import decode_acadnusx, is_acadnusx_font, looks_like_acadnusx
    from app.translation_engine import extract_book_glossary_hint

    assert is_acadnusx_font("AcadNusx-Bold") is True
    assert is_acadnusx_font("TimesNewRoman") is False
    decoded = decode_acadnusx("saqarTvelo da vefxistyaosani — Cemi Jurnali da jvari, Zveli Wuri")
    assert decoded == "საქართველო და ვეფხისტყაოსანი — ჩემი ჟურნალი და ჯვარი, ძველი ჭური"
    assert looks_like_acadnusx("saqarTvelo aris Zveli qveyana da qarTuli wigni TbilisSi") is True
    assert looks_like_acadnusx("This is completely normal English prose from a modern novel.") is False

    sample = (
        "Winston Churchill met Salvor Hardin in Terminus. Later, Salvor Hardin spoke to Winston Churchill "
        "about Foundation politics and Terminus energy reactors."
    )
    hint = extract_book_glossary_hint(sample)
    assert "Winston Churchill" in hint["terms"]
    assert "Salvor Hardin" in hint["terms"]

    client = TestClient(app)
    r_gl = client.post("/api/book/glossary", json={"title": "Foundation", "sample_text": sample, "target_lang": "ka"})
    assert r_gl.status_code == 200
    gl_data = r_gl.json()
    assert "Salvor Hardin" in gl_data["terms"]

    # Timed TTS endpoint contract (mocked synthesizer so test runs offline)
    fake_timed = {
        "audio_base64": "SUQzAw==",
        "mime_type": "audio/mpeg",
        "voice": "en-GB-RyanNeural",
        "rate": "+0%",
        "pitch": "+0Hz",
        "boundary_type": "WordBoundary",
        "timings": [{"text": "Hello", "offset_ms": 50.0, "duration_ms": 220.0}],
    }
    with patch("app.tts_engine.synthesize_speech_with_timings", return_value=fake_timed):
        r_tts = client.post("/api/tts/timed", json={"text": "Hello world", "lang": "en"})
        assert r_tts.status_code == 200
        payload = r_tts.json()
        assert payload["audio_base64"] == "SUQzAw=="
        assert payload["timings"][0]["text"] == "Hello"


def test_server_llm_model_selection_and_book_recap_language_matching(monkeypatch):
    from unittest.mock import AsyncMock
    import app.main as main_mod

    # 1. Model routing: KA always picks kona2; EN recap picks qwen2.5:3b when hot in RAM
    monkeypatch.delenv("ENGBOT_EN_LLM_MODEL", raising=False)
    with patch.object(main_mod, "_get_loaded_ollama_models", return_value={"kona2-small-3.8B:latest", "qwen2.5:3b"}):
        assert "kona2" in main_mod._pick_server_llm_model("ka", "recap")
        assert main_mod._pick_server_llm_model("en", "recap") == "qwen2.5:3b"
    with patch.object(main_mod, "_get_loaded_ollama_models", return_value={"kona2-small-3.8B:latest"}):
        assert "kona2" in main_mod._pick_server_llm_model("en", "recap")

    # 2. English book recap endpoint + caching
    main_mod._RECAP_CACHE.clear()
    client = TestClient(app)
    en_mock = AsyncMock(return_value=("**Core Recap** — Thiel explains why monopolies outlast fierce competition.", "qwen2.5"))
    with patch.object(main_mod, "_run_server_llm_completion", en_mock):
        r1 = client.post("/api/book/recap", json={
            "title": "Zero to One",
            "chapter_title": "Party Like It's 1999",
            "excerpt": "Peter Thiel argues that startups should build unique monopolies rather than competing head-on.",
            "language": "en",
            "progress_pct": 18,
        })
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["language"] == "en"
        assert d1["source"] == "llm"
        assert d1["engine"] == "qwen2.5"
        assert d1["cached"] is False

        # Second identical request hits in-memory TTL cache with 0 LLM calls
        r2 = client.post("/api/book/recap", json={
            "title": "Zero to One",
            "chapter_title": "Party Like It's 1999",
            "excerpt": "Peter Thiel argues that startups should build unique monopolies rather than competing head-on.",
            "language": "en",
            "progress_pct": 18,
        })
        assert r2.status_code == 200
        assert r2.json()["cached"] is True
        assert en_mock.call_count == 1

    # 3. Georgian book recap strictly produces Georgian
    ka_mock = AsyncMock(return_value=("**მოკლე შეჯამება** — რუსთაველი აღწერს ტარიელისა და ავთანდილის ძმობას.", "kona2-small-3.8B"))
    with patch.object(main_mod, "_run_server_llm_completion", ka_mock):
        r_ka = client.post("/api/book/recap", json={
            "title": "ვეფხისტყაოსანი",
            "chapter_title": "პროლოგი",
            "excerpt": "რომელმან შექმნა სამყარო ძალითა მით ძლიერითა, ჩვენ კაცთა მოგვცა ქვეყანა.",
            "language": "ka",
        })
        assert r_ka.status_code == 200
        d_ka = r_ka.json()
        assert d_ka["language"] == "ka"
        assert "რუსთაველი" in d_ka["recap"]
        assert d_ka["engine"] == "kona2-small-3.8B"


def test_ollama_native_think_false_strip_and_vision_ocr_quality_gate():
    from app.ollama_client import strip_thinking_tags, select_local_model
    from app.transcription_engine import _estimate_ocr_quality
    from app.main import _condense_excerpt_for_llm

    # Think tags are cleanly stripped defensively
    assert strip_thinking_tags("<think>hidden chain of thought</think>\n**Core Recap** — Clear answer.") == "**Core Recap** — Clear answer."
    assert strip_thinking_tags("<think>unclosed reasoning") == ""

    # Vision model routing prefers qwen3.5:4b when installed
    with patch("app.ollama_client.get_loaded_ollama_models", return_value={"kona2-small-3.8B:latest", "qwen3.5:4b"}), \
         patch("app.ollama_client.get_installed_ollama_models", return_value={"kona2-small-3.8B:latest", "qwen3.5:4b"}):
        assert select_local_model(language="en", task_type="recap") == "qwen3.5:4b"
        assert select_local_model(vision=True) == "qwen3.5:4b"
        assert "kona2" in (select_local_model(language="ka", task_type="recap") or "")

    # OCR confidence gate separates clean print (>= 0.72) from garbled noise (< 0.72)
    clean_en = "The startup founders focused on building a unique product rather than copying existing competitors."
    garbled = "### %%^ @@@ 111 ||| ~~~ !!!"
    assert _estimate_ocr_quality(clean_en, "en") >= 0.72
    assert _estimate_ocr_quality(garbled, "en") < 0.72

    # Sentence-boundary condensation NEVER chops mid-word
    long_passage = " ".join([f"Sentence number {i} explains how creative monopolies outlast intense market competition." for i in range(1, 35)])
    condensed = _condense_excerpt_for_llm(long_passage, max_chars=420)
    assert condensed.startswith("Sentence number 1")
    assert condensed.endswith("competition.")
    assert len(condensed) <= 460


def test_recap_stream_sse_and_key_ideas_mode():
    import app.main as main_mod
    from unittest.mock import AsyncMock

    main_mod._RECAP_CACHE.clear()
    client = TestClient(app)

    # Key Ideas mode via non-streaming endpoint
    ideas_mock = AsyncMock(return_value=("**Central Thesis** — Power laws govern venture returns.\n• Focus on monopolies.", "qwen3.5"))
    with patch.object(main_mod, "_run_server_llm_completion", ideas_mock):
        r = client.post("/api/book/recap", json={
            "title": "Zero to One",
            "chapter_title": "Follow the Money",
            "excerpt": "Venture capital returns follow a stark power law where one winner beats the rest of the fund.",
            "language": "en",
            "mode": "key_ideas",
        })
        assert r.status_code == 200
        assert r.json()["mode"] == "key_ideas"

    # Streaming SSE endpoint emits meta + delta + done frames
    def fake_stream(*args, **kwargs):
        yield "**Core Recap** — ", "qwen3.5"
        yield "Power laws drive venture outcomes.", "qwen3.5"

    with patch("app.ollama_client.ollama_chat_stream", side_effect=fake_stream), \
         patch.object(main_mod, "_pick_server_llm_model", return_value="qwen3.5:4b"):
        r_sse = client.post("/api/book/recap/stream", json={
            "title": "Zero to One",
            "chapter_title": "Follow the Money",
            "excerpt": "A single breakout company can outperform every other investment in a venture portfolio.",
            "language": "en",
            "mode": "catch_up",
            "force_refresh": True,
        })
        assert r_sse.status_code == 200
        assert "text/event-stream" in r_sse.headers.get("content-type", "")
        assert "Power laws drive venture outcomes." in r_sse.text
        assert '"type": "done"' in r_sse.text


def test_admin_ai_override_backend_recap_ocr_and_status(monkeypatch):
    import app.main as main_mod
    from app.transcription_engine import transcribe_image_bytes
    from unittest.mock import AsyncMock
    from PIL import Image, ImageDraw
    import io

    # 1. /api/settings/ai-status exposes installed/loaded Ollama model lists
    client = TestClient(app)
    r_status = client.get("/api/settings/ai-status")
    assert r_status.status_code == 200
    s_data = r_status.json()
    assert "installed_ollama_models" in s_data
    assert "loaded_ollama_models" in s_data
    assert "en_model" in s_data and "ka_model" in s_data

    # 2. /api/book/recap with force_server=True & force_model skips Gemini API key and passes requested_model
    main_mod._RECAP_CACHE.clear()
    captured = {}

    async def fake_llm(**kwargs):
        captured.update(kwargs)
        return ("**Core Recap** — Forced server model response.", "qwen3.5")

    with patch.object(main_mod, "_run_server_llm_completion", side_effect=fake_llm):
        r_force = client.post(
            "/api/book/recap",
            headers={"x-gemini-key": "AIzaFakeUserKey123"},
            json={
                "title": "Zero to One",
                "chapter_title": "Follow the Money",
                "excerpt": "Venture capital returns obey a stark power law where one company outweighs the entire fund.",
                "language": "en",
                "force_server": True,
                "force_model": "qwen3.5:4b",
                "force_refresh": True,
            },
        )
        assert r_force.status_code == 200
        assert captured.get("api_key") == ""
        assert captured.get("requested_model") == "qwen3.5:4b"
        assert r_force.json()["engine"] == "qwen3.5"

    # 3. Georgian heading localizer cleans English headings cleanly
    localized = main_mod._localize_ka_recap_headings("**Core Recap** — ტექსტი\n**Key Figures & Ideas**\n**Where You Left Off** — დასასრული")
    assert "**მოკლე შეჯამება**" in localized
    assert "**მთავარი გმირები და იდეები**" in localized
    assert "**სად გაჩერდი**" in localized

    # 4. transcribe_image_bytes with force_engine="server_vision" calls ollama_vision_ocr directly without Gemini
    img = Image.new("RGB", (320, 120), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, 300, 100], fill="black")
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    vision_called = {}

    def fake_vision(img_bytes, prompt, model=None, max_edge=1280, timeout=65.0):
        vision_called["model"] = model
        return ("Direct Qwen Vision extracted book paragraph text.", "qwen3.5")

    with patch("app.ollama_client.ollama_vision_ocr", side_effect=fake_vision):
        res_ocr = transcribe_image_bytes(
            buf.getvalue(),
            language="en",
            api_key="AIzaFakeKeyMustBeSkipped",
            force_engine="server_vision",
            force_model="qwen3.5:4b",
        )
        assert res_ocr["success"] is True
        assert vision_called.get("model") == "qwen3.5:4b"
        assert "ollama-vision:qwen3.5" in res_ocr["engine"]
        assert "Direct Qwen Vision" in res_ocr["text"]




