# -*- coding: utf-8 -*-
"""Regression tests proving real bugs found during app-wide bug hunt."""
import asyncio
import io
import json
import threading
import time
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PIL import Image


def test_tts_coalesced_waiter_does_not_deadlock_when_owner_cancelled(tmp_path, monkeypatch):
    """Bug: CancelledError in synthesize_single_speech skips `except Exception`, leaving _IN_FLIGHT_TTS future unresolved -> permanent deadlock for coalesced waiters."""
    import app.tts_engine as tts

    monkeypatch.setattr(tts, "TTS_CACHE_DIR", tmp_path)
    tts._IN_FLIGHT_TTS.clear()

    started = asyncio.Event()
    calls = 0

    class FakeCommunicate:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def stream(self):
            nonlocal calls
            calls += 1
            my_call = calls
            if my_call == 1:
                started.set()
                # Hold open until owner task is cancelled
                await asyncio.sleep(10)
            yield {"type": "audio", "data": b"ID3" + b"\x00" * 500}

    monkeypatch.setattr(tts.edge_tts, "Communicate", FakeCommunicate)
    monkeypatch.setattr(tts, "trim_speech_silence", lambda b, *a, **kw: b)

    async def scenario():
        owner = asyncio.create_task(tts.synthesize_single_speech("Unique deadlock test sentence.", lang="en"))
        await asyncio.wait_for(started.wait(), timeout=2.0)
        waiter = asyncio.create_task(tts.synthesize_single_speech("Unique deadlock test sentence.", lang="en"))
        await asyncio.sleep(0.05)
        owner.cancel()
        with pytest.raises(asyncio.CancelledError):
            await owner
        # Waiter must NOT hang forever; it should recover and synthesize cleanly within 2s
        audio = await asyncio.wait_for(waiter, timeout=2.0)
        assert len(audio) > 400

    asyncio.run(scenario())


def test_tts_synthesize_text_to_file_rejects_zero_byte_empty_spoken_text(tmp_path, monkeypatch):
    """Bug: (1) verbalize_georgian_for_tts converted '[1]' -> '[ერთი]' before prepare_ka_tts_utterance could strip footnotes;
    (2) when all chunks become empty after utterance stripping, synthesize_text_to_file wrote a 0-byte MP3 and returned True."""
    import app.tts_engine as tts
    from app.georgian_phonetics import prepare_ka_tts_utterance, verbalize_georgian_for_tts

    # Footnote markers must be stripped BEFORE number verbalization so TTS never speaks "[ერთი]"
    spoken_sentence = prepare_ka_tts_utterance(verbalize_georgian_for_tts("„გამარჯობა!“ — თქვა გიორგიმ[1]."))
    assert "ერთი" not in spoken_sentence, f"Footnote [1] was verbalized instead of stripped: {spoken_sentence}"
    assert "[1]" not in spoken_sentence

    def _forbid_network(*args, **kwargs):
        raise AssertionError("edge_tts.Communicate must not be called for empty spoken text")

    monkeypatch.setattr(tts.edge_tts, "Communicate", _forbid_network)

    out_path = tmp_path / "empty_chapter.mp3"
    ok = asyncio.run(tts.synthesize_text_to_file("[1] ***", out_path, voice="ka-GE-GiorgiNeural"))
    assert ok is False
    assert not out_path.exists()


def test_georgian_phonetics_preserves_alphanumeric_codes_after_georgian_words():
    """Bug: Monarch regex `([KA]+)\\s+([IVXLCDM]+)(?![a-zA-Z KA])` mangles V8/X5/I3 into 'მეხუთე რვა' / 'მეათე ხუთი' / 'პირველი სამი'."""
    from app.georgian_phonetics import verbalize_georgian_for_tts

    v8 = verbalize_georgian_for_tts("მოდელი V8")
    assert "მეხუთე" not in v8, f"V8 was wrongly treated as Roman monarch V: {v8}"
    assert "ვი რვა" in v8, f"Expected alphanumeric verbalization 'ვი რვა', got: {v8}"

    x5 = verbalize_georgian_for_tts("სექტორი X5")
    assert "მეათე" not in x5, f"X5 was wrongly treated as Roman monarch X: {x5}"
    assert "ექს ხუთი" in x5, f"Expected alphanumeric verbalization 'ექს ხუთი', got: {x5}"

    # Real monarchs must still work
    assert "ერეკლე მეორე" in verbalize_georgian_for_tts("ერეკლე II")
    assert "გიორგი მეხუთე." in verbalize_georgian_for_tts("გიორგი V.")


def test_transcription_falls_back_to_local_vision_when_gemini_key_set_but_gemini_fails(monkeypatch):
    """Bug: Tier 2.5 local Vision LLM rescue was gated on `and not effective_key`, blocking rescue whenever GEMINI_API_KEY was set and Gemini failed (429/timeout)."""
    import app.transcription_engine as te
    import app.ollama_client as oc

    img = Image.new("RGB", (300, 300), color="white")
    # Draw dark stripes so blank-page detector sees ink
    for y in range(40, 260, 10):
        for x in range(30, 270):
            img.putpixel((x, y), (10, 10, 10))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    img_bytes = buf.getvalue()

    class FailingModels:
        def generate_content(self, **kwargs):
            raise RuntimeError("429 RESOURCE_EXHAUSTED")

    fake_genai = SimpleNamespace(Client=lambda **kw: SimpleNamespace(models=FailingModels()))
    fake_http = SimpleNamespace(post=lambda *a, **kw: SimpleNamespace(status_code=429, json=lambda: {}))
    vision_called = []

    def fake_ollama_vision(image_bytes, prompt, **kwargs):
        vision_called.append(True)
        return "Rescued local vision text from page.", "qwen3.5:4b"

    monkeypatch.setattr(te, "genai", fake_genai)
    monkeypatch.setattr(te, "types", SimpleNamespace(Part=SimpleNamespace(from_bytes=lambda **kw: kw)))
    monkeypatch.setattr(te, "get_sync_http_client", lambda: fake_http)
    monkeypatch.setattr(te, "pytesseract", None)
    monkeypatch.setattr(te, "enhance_page_image", lambda im: im)
    monkeypatch.setattr(oc, "ollama_vision_ocr", fake_ollama_vision)

    res = te.transcribe_image_bytes(img_bytes, language="en", api_key="AIzaFakeQuotaExhaustedKey")
    assert vision_called, "Tier 2.5 local Vision LLM rescue must trigger when Gemini fails even if an api_key was provided"
    assert res["success"] is True
    assert "Rescued local vision text" in res["text"]
    assert "ollama-vision" in res["engine"]


def test_transcription_cleans_detected_georgian_even_when_hint_was_en(monkeypatch):
    """Bug: `if detected_lang == 'en' or lang in ('en', 'eng'):` runs English cleaner instead of Georgian cleaner when actual OCR text is Georgian."""
    import app.transcription_engine as te

    img = Image.new("RGB", (100, 100), color="black")
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    img_bytes = buf.getvalue()

    fake_tess = SimpleNamespace(image_to_string=lambda im, lang="eng": "სახლ-\nში შევიდა,.\u200b")
    monkeypatch.setattr(te, "genai", None)
    monkeypatch.setattr(te, "pytesseract", fake_tess)
    monkeypatch.setattr(te, "enhance_page_image", lambda im: im)
    monkeypatch.setattr(te, "refine_georgian_with_kona", lambda text, task="ocr_repair": text)
    monkeypatch.setattr(te, "load_active_pack", lambda l: {"enabled": False, "items": []})

    res = te.transcribe_image_bytes(img_bytes, language="en", force_engine="tesseract")
    assert res["language"] == "ka"
    assert "\u200b" not in res["text"]
    assert ",." not in res["text"]
    assert "სახლში" in res["text"]


def test_english_linguistics_preserves_dotted_abbreviations_and_domains():
    """Bug: `re.sub(r'([,.;:!?])(?=[A-Za-z])', r'\\1 ', t)` shreds e.g., i.e., U.S.A., a.m., Ph.D., and domains."""
    from app.english_linguistics import clean_english_ocr

    sample = "Use tools (e.g., clocks, i.e., springs) in the U.S.A. at 9 a.m. with Dr. Hale, Ph.D. Visit example.com.Next sentence."
    cleaned = clean_english_ocr(sample)
    assert "e.g.," in cleaned, f"e.g. shredded: {cleaned}"
    assert "i.e.," in cleaned, f"i.e. shredded: {cleaned}"
    assert "U.S.A." in cleaned, f"U.S.A. shredded: {cleaned}"
    assert "a.m." in cleaned, f"a.m. shredded: {cleaned}"
    assert "Ph.D." in cleaned, f"Ph.D. shredded: {cleaned}"
    assert "example.com." in cleaned, f"domain shredded: {cleaned}"
    assert "Next sentence." in cleaned


def test_supabase_jwt_negative_cache_bounded_and_transient_errors_not_cached(monkeypatch):
    """Bug: Invalid tokens grow _TOKEN_VERIFY_CACHE unboundedly (memory DoS), and transient network timeouts lock out valid tokens for 10s."""
    import app.supabase_bridge as sb

    monkeypatch.delenv("SUPABASE_JWT_SECRET", raising=False)
    monkeypatch.delenv("JWT_SECRET", raising=False)
    monkeypatch.setattr(sb, "SUPABASE_JWT_SECRET", "")
    sb._TOKEN_VERIFY_CACHE.clear()

    # 1. Flood with 350 401-rejected tokens -> cache must stay bounded <= 256
    def fake_401(req, timeout=5):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(sb.urllib.request, "urlopen", fake_401)
    for i in range(350):
        assert sb.verify_supabase_jwt(f"aaa.bbb.token{i}") is None
    assert len(sb._TOKEN_VERIFY_CACHE) <= 256

    # 2. Transient timeout must NOT poison negative cache for subsequent valid response
    sb._TOKEN_VERIFY_CACHE.clear()
    attempts = {"n": 0}

    class FakeResp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps({"id": "user-1", "email": "ok@example.com"}).encode("utf-8")

    def flaky_urlopen(req, timeout=5):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise TimeoutError("transient timeout")
        return FakeResp()

    monkeypatch.setattr(sb.urllib.request, "urlopen", flaky_urlopen)
    tok = "hdr.pay.validtoken"
    assert sb.verify_supabase_jwt(tok) is None
    claims = sb.verify_supabase_jwt(tok)
    assert claims is not None and claims["sub"] == "user-1"


def test_storage_rejects_book_id_path_traversal_and_concurrent_saves(tmp_path, monkeypatch):
    """Bug: get_book_session allows '../' traversal and save_book_session shares a fixed .json.tmp filename across concurrent threads."""
    import app.storage as st
    from app.models import BookData, Chapter

    monkeypatch.setattr(st, "UPLOAD_DIR", tmp_path)
    st._BOOKS_CACHE.clear()

    # Create a secret file outside UPLOAD_DIR
    outside = tmp_path.parent / "secret_meta.json"
    outside.write_text('{"id":"../secret","filename":"x","title":"Secret","total_pages":1,"total_words":1,"estimated_total_duration_sec":1,"chapters":[]}', encoding="utf-8")
    try:
        assert st.get_book_session("../secret") is None
    finally:
        outside.unlink(missing_ok=True)

    # sanitize_filename must never return '..' or '.'
    assert st.sanitize_filename("..") not in ("..", ".", "")
    assert len(st.sanitize_filename("a" * 300)) <= 120

    # Concurrent saves of the same book must not race on a shared .json.tmp file
    book = BookData(
        id="race1234",
        filename="race.pdf",
        title="Race Book",
        total_pages=1,
        total_words=2,
        estimated_total_duration_sec=1.0,
        chapters=[Chapter(id=1, title="Ch 1", start_page=1, end_page=1, text="Hello world", word_count=2, estimated_duration_sec=1.0)],
    )
    errors = []

    def worker():
        try:
            for _ in range(15):
                st.save_book_session(book)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, f"Concurrent save_book_session raised: {errors}"


def test_pdf_processor_same_page_outline_does_not_duplicate_pages(tmp_path, monkeypatch):
    """Bug: Two PDF outline entries pointing to the same page extract that page twice into two chapters."""
    import app.pdf_processor as pp

    class FakePage:
        def __init__(self, text):
            self._text = text
        def extract_text(self):
            return self._text
        def get(self, key, default=None):
            return default

    class FakeOutlineItem:
        def __init__(self, title, page_idx):
            self.title = title
            self.page_idx = page_idx

    class FakePdfReader:
        def __init__(self, path):
            self.metadata = {"/Title": "Test Novel", "/Author": "Author"}
            self.pages = [
                FakePage("Page one unique text about the clockmaker."),
                FakePage("Page two continues the story."),
                FakePage("Page three starts chapter two."),
            ]
            self.outline = [
                FakeOutlineItem("Part I", 0),
                FakeOutlineItem("Chapter 1", 0),
                FakeOutlineItem("Chapter 2", 2),
            ]
        def get_destination_page_number(self, item):
            return item.page_idx

    monkeypatch.setattr(pp, "PdfReader", FakePdfReader)
    fake_pdf = tmp_path / "novel.pdf"
    fake_pdf.write_bytes(b"%PDF-1.4")

    book = pp.extract_pdf_data(fake_pdf)
    all_text = "\n".join(c.text for c in book.chapters)
    assert all_text.count("Page one unique text") == 1, f"Page 1 duplicated across chapters: {[c.title for c in book.chapters]}"


def test_server_stats_active_translation_uses_utilization_percent(monkeypatch):
    """Bug: get_active_processes read cpu_metrics.get('util_percent') instead of 'utilization_percent', always returning 0.0%."""
    import app.server_stats as ss
    import app.translation_engine as te

    monkeypatch.setattr(ss.sys, "platform", "win32")
    monkeypatch.setattr(te, "get_active_translations_count", lambda: 2)
    monkeypatch.setattr(ss, "get_cpu_metrics", lambda: {"utilization_percent": 67.4})

    res = ss.get_active_processes()
    assert res["workload"]["is_active"] is True
    assert res["workload"]["cpu_percent"] == 67.4


def test_embeddinggemma_semantic_context_filters_by_book_id(tmp_path):
    """Bug: get_semantic_context_for_translation ignored book_id, leaking invoice/medical demo corpus into novel translations."""
    from app.embeddinggemma_engine import EmbeddingGemmaEngine

    eng = EmbeddingGemmaEngine(target_dim=64)
    eng.storage_file = str(tmp_path / "eg_filter.json")
    eng.index_page(
        doc_id="novel_clockmaker",
        page_number=1,
        title="Clockmaker Page 1",
        text_content="Arthur Hale inspected the invoice and prescription by the river bank.",
        translations={"ka": "ართურ ჰეილმა მდინარის ნაპირას ქაღალდები დაათვალიერა."},
    )

    # Requesting context for a brand-new book with no indexed pages must NOT inject unrelated tax invoices or medical prescriptions
    ctx_other = eng.get_semantic_context_for_translation("Commercial Tax Invoice payment due amoxicillin", book_id="unrelated_novel_999")
    assert ctx_other["prompt_hint"] == "", f"Leaked unrelated corpus into book_id context: {ctx_other['prompt_hint']}"

    # Requesting context for the indexed book MUST return that book's context
    ctx_same = eng.get_semantic_context_for_translation("Arthur Hale river bank", book_id="novel_clockmaker")
    assert "ართურ ჰეილმა" in ctx_same["prompt_hint"]


def test_training_propose_does_not_mutate_cached_pack_in_place(tmp_path, monkeypatch):
    """Bug: load_active_pack returns the live RAM cache dict and propose_training_rules mutates it in place."""
    import app.training_engine as te

    monkeypatch.setattr(te, "TRAINING_DIR", tmp_path)
    monkeypatch.setattr(te, "KEYS_FILE", tmp_path / "keys.json")
    monkeypatch.setattr(te, "ACTIVE_PACK_KA_FILE", tmp_path / "pack_ka.json")
    monkeypatch.setattr(te, "ACTIVE_PACK_EN_FILE", tmp_path / "pack_en.json")
    monkeypatch.setattr(te, "BENCHMARK_CASES_KA_FILE", tmp_path / "bench_ka.json")
    monkeypatch.setattr(te, "BENCHMARK_CASES_EN_FILE", tmp_path / "bench_en.json")
    monkeypatch.setattr(te, "SESSIONS_FILE", tmp_path / "sessions.json")
    monkeypatch.setattr(te, "ITERATIONS_FILE", tmp_path / "iterations.json")
    monkeypatch.setattr(te, "_STORAGE_INITIALIZED", False)
    te._PACK_FILE_CACHE.clear()
    te.init_training_storage()

    # Seed one simple benchmark case that a glossary rule fixes
    (tmp_path / "bench_ka.json").write_text(json.dumps([
        {"id": "c1", "language": "ka", "kind": "translate", "source": "foo bar", "expected": "baz bar", "weight": 1.0}
    ]), encoding="utf-8")

    before_ref = te.load_active_pack("ka")
    before_version = before_ref["version"]
    before_items_len = len(before_ref["items"])

    key_info = {"id": "k1", "language": "ka", "scope": "both"}
    sess = te.open_training_session(key_info)
    res = te.propose_training_rules(sess["session_id"], key_info, [{"type": "glossary", "pattern": "foo", "replacement": "baz"}])
    assert res["accepted"] is True
    # The snapshot held by another thread before promotion must NOT have been mutated in place
    assert before_ref["version"] == before_version
    assert len(before_ref["items"]) == before_items_len
    assert te.load_active_pack("ka")["version"] == before_version + 1


def test_text_integrity_rejects_bengali_devanagari_tamil_armenian_leaks_in_georgian():
    """Guard against translategemma / LLM foreign-script leakage (Bengali, Devanagari, Tamil, Armenian)."""
    from app.text_integrity import translation_is_valid

    src = "The elder magistrate answered genially from the riverbank."
    assert translation_is_valid(src, "უხუცესმა მოსამართლემ მდინარის ნაპირიდან თბილად უპასუხა.", "ka") is True
    assert translation_is_valid(src, "უხუცესმა მოსამართლემ উত্তরს უპასუხა.", "ka") is False  # Bengali
    assert translation_is_valid(src, "უხუცესმა მაஜிस्ट्रेट უპასუხა.", "ka") is False  # Tamil + Devanagari
    assert translation_is_valid(src, "უხუცესმა მოსამართლემ եց უპასუხა.", "ka") is False  # Armenian


def test_main_recap_stream_bounds_recap_cache_memory(monkeypatch):
    """Bug: /api/book/recap/stream inserts into _RECAP_CACHE without enforcing _RECAP_CACHE_MAX."""
    from fastapi.testclient import TestClient
    import app.main as m

    monkeypatch.setattr(m, "_RECAP_CACHE_MAX", 2)
    m._RECAP_CACHE.clear()
    m._RECAP_CACHE["seed1"] = (1.0, {"recap": "old1"})
    m._RECAP_CACHE["seed2"] = (2.0, {"recap": "old2"})

    async def fake_completion(**kwargs):
        return ("A crisp summary of the story so far.", "gemini-2.5-flash")

    monkeypatch.setattr(m, "_run_server_llm_completion", fake_completion)
    client = TestClient(m.app)
    res = client.post(
        "/api/book/recap/stream",
        json={"title": "Book", "excerpt": "Arthur Hale walked by the river.", "language": "en", "api_key": "test-key"},
    )
    assert res.status_code == 200
    assert len(m._RECAP_CACHE) <= 2, f"_RECAP_CACHE grew past _RECAP_CACHE_MAX=2: {len(m._RECAP_CACHE)}"


def test_main_ollama_proxy_blocks_path_traversal_and_strips_auth(monkeypatch):
    """Bug: /api/v1/{path:path} forwards '..' segments (e.g. ../api/delete) and leaks caller Authorization header."""
    from fastapi.testclient import TestClient
    import app.main as m

    forwarded = []

    class FakeResp:
        content = b'{"data":[]}'
        status_code = 200
        headers = {"content-type": "application/json"}

    class FakeClient:
        async def request(self, method, url, headers=None, content=None, params=None, timeout=None):
            forwarded.append((method, url, dict(headers or {})))
            return FakeResp()

    monkeypatch.setattr(m, "get_async_http_client", lambda: FakeClient())
    client = TestClient(m.app)

    # Traversal and admin Ollama paths must be blocked (400 from handler; 404 if client normalized out of /api/v1)
    for bad_path in ("..%2Fapi%2Fdelete", "models/..%2F..%2Fapi%2Fdelete", "api/pull", "foo\\bar"):
        r = client.post(f"/api/v1/{bad_path}", json={"name": "kona2-small-3.8B"})
        assert r.status_code in (400, 403), f"Expected traversal/disallowed path '{bad_path}' blocked with 400/403, got {r.status_code}"
    assert len(forwarded) == 0, f"Disallowed paths should never reach local Ollama: {forwarded}"

    # Legitimate OpenAI /v1/models request must succeed AND must NOT forward caller Authorization JWT
    r_ok = client.get("/api/v1/models", headers={"Authorization": "Bearer super-secret-jwt"})
    assert r_ok.status_code == 200
    assert len(forwarded) == 1
    assert "authorization" not in {k.lower() for k in forwarded[0][2].keys()}


def test_main_progress_stream_cleans_empty_subscriber_keys():
    """Bug: progress_stream removes disconnected queue but leaves empty list key in _PROGRESS_SUBSCRIBERS forever."""
    import app.main as m

    m._PROGRESS_SUBSCRIBERS.clear()

    class FakeDisconnectRequest:
        async def is_disconnected(self):
            return True

    async def scenario():
        resp = await m.progress_stream("ephemeral-book-99", FakeDisconnectRequest())
        chunks = []
        async for chunk in resp.body_iterator:
            chunks.append(chunk)
        assert chunks and "connected" in chunks[0]

    from unittest.mock import AsyncMock
    with patch.object(m, "_get_private_book", new_callable=AsyncMock):
        asyncio.run(scenario())
    assert "ephemeral-book-99" not in m._PROGRESS_SUBSCRIBERS, (
        f"Empty subscriber key leaked in _PROGRESS_SUBSCRIBERS: {m._PROGRESS_SUBSCRIBERS}"
    )


def test_main_upload_pdf_handles_missing_filename_and_empty_chapter_tts_errors(tmp_path, monkeypatch):
    """Bug: (1) upload_pdf crashes with AttributeError when file.filename is None;
    (2) _process_chapter_tts leaves chapter stuck in 'processing' when synthesize_text_to_file returns False."""
    import app.main as m
    from app.models import BookData, Chapter
    import app.storage as st

    # 1. Missing filename must raise HTTPException(400), NOT AttributeError
    class FakeUpload:
        filename = None
        file = None

    class FakeReq:
        client = type("C", (), {"host": "127.0.0.1"})()
        headers = {}

    with pytest.raises(m.HTTPException) as exc_info:
        asyncio.run(m.upload_pdf(FakeReq(), FakeUpload()))
    assert exc_info.value.status_code == 400

    # 2. _process_chapter_tts must transition chapter to status='error' when synthesize_text_to_file returns False
    monkeypatch.setattr(st, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(m, "AUDIO_DIR", tmp_path / "audio")
    st._BOOKS_CACHE.clear()
    ch = Chapter(id=1, title="Empty", start_page=1, end_page=1, text="[1] ***", word_count=1, estimated_duration_sec=1.0)
    book = BookData(
        id="emptytts1",
        filename="e.pdf",
        title="Empty Book",
        total_pages=1,
        total_words=1,
        estimated_total_duration_sec=1.0,
        chapters=[ch],
    )
    st.save_book_session(book)

    async def fake_synth(*args, **kwargs):
        return False

    monkeypatch.setattr(m, "synthesize_text_to_file", fake_synth)
    asyncio.run(m._process_chapter_tts("emptytts1", ch, 1, "ka-GE-GiorgiNeural", "+0%", "+0Hz", "+0%"))
    assert ch.status == "error", f"Chapter stayed stuck at status={ch.status!r} instead of 'error'"
    assert ch.error


def test_nllb_translator_preserves_standalone_dash_scene_divider(monkeypatch):
    """Bug: A standalone em-dash / '---' scene divider paragraph causes translate_with_nllb to abort the whole chapter and return None."""
    import app.nllb_translator as nllb

    monkeypatch.setattr(nllb, "_detect_backend", lambda: ("ctranslate2", "/fake/dir"))
    monkeypatch.setattr(
        nllb,
        "_translate_ct2",
        lambda segs, src, tgt, model_dir, beam_size=2, max_new_tokens=512: [f"KA:{s}" for s in segs],
    )
    chapter = "First paragraph.\n\n---\n\nSecond paragraph."
    out = nllb.translate_with_nllb(chapter, source_lang="en", target_lang="ka")
    assert out is not None, "Standalone '---' scene divider must not abort translate_with_nllb"
    assert "KA:First paragraph." in out
    assert "KA:Second paragraph." in out


def test_georgian_phonetics_handles_unspaced_emdash_and_decade_ordinal_prefix():
    """Bug (Phase 2 live audit P1-2): (1) unspaced em-dash 'მდინარისგან—მეცხრამეტე' stayed unspaced in prepare_ka_tts_utterance;
    (2) malformed 'მე-1760-იანი' became 'მეათას შვიდას სამოცე-იანი' instead of 'ათას შვიდას სამოციანი'."""
    from app.georgian_phonetics import prepare_ka_tts_utterance, verbalize_georgian_for_tts

    spoken_dash = prepare_ka_tts_utterance(verbalize_georgian_for_tts("მდინარისგან—მე-19 საუკუნის ხიდი."))
    assert "—" not in spoken_dash, f"Unspaced em-dash survived in KA TTS utterance: {spoken_dash}"
    assert "მდინარისგან, მეცხრამეტე" in spoken_dash, f"Expected comma pause around unspaced em-dash: {spoken_dash}"

    spoken_decade = verbalize_georgian_for_tts("მე-1760-იანი წლების საათი")
    assert "მეათას" not in spoken_decade, f"Malformed decade prefix produced 'მეათას': {spoken_decade}"
    assert "ათას შვიდას სამოციანი" in spoken_decade, f"Expected 'ათას შვიდას სამოციანი', got: {spoken_decade}"


def test_text_integrity_rejects_chatbot_preambles_meta_lists_and_inflected_latin_leaks():
    """Bug (Phase 2 live audit P0-4): translation_is_valid passed Georgian chatbot preambles,
    unprompted numbered step lists, and inflected lowercase English+Georgian leaks."""
    from app.text_integrity import translation_is_valid

    src = "Arthur walked beneath the stone viaduct carrying folded pamphlets toward the dock."
    # Valid Georgian translation (including capitalized brand/proper name with suffix) must pass
    assert translation_is_valid(src, "ართურმა ქვის ვიადუკის ქვეშ გაიარა და დაკეცილი ბროშურები ნავსადგომისკენ წაიღო.", "ka") is True
    assert translation_is_valid("Google released a report.", "Google-ის ანგარიში დღეს გამოქვეყნდა.", "ka") is True

    # Chatbot preambles & meta-wrapper leaks must be rejected
    assert translation_is_valid(src, "მცოდნეო, ჩემო ძვირფასო! აი, როგორ ჟღერს ეს: ართურმა ქვის ხიდის ქვეშ გაიარა.", "ka") is False
    assert translation_is_valid(src, "შევფუთვა:\nართურმა ქვის ხიდის ქვეშ გაიარა და ბროშურები ნავსადგომისკენ წაიღო.", "ka") is False
    assert translation_is_valid(src, "იმისათვის, რომ ეს ტექსტი ქართულად გადაითარგმნოს, ჯერ საჭიროა კონტექსტის გაანალიზება.", "ka") is False

    # Unprompted numbered multi-step meta-list when source is plain prose must be rejected
    meta_list = "1. ართურმა გაიარა.\n2. მან წაიღო ბროშურები.\n3. ის მივიდა ნავსადგომთან."
    assert translation_is_valid(src, meta_list, "ka") is False
    # Whereas genuinely numbered source lists must STILL be allowed
    src_list = "1. First rule of the watchmaker.\n2. Second rule of the watchmaker.\n3. Third rule of the watchmaker."
    ka_list = "1. მესაათის პირველი წესი.\n2. მესაათის მეორე წესი.\n3. მესაათის მესამე წესი."
    assert translation_is_valid(src_list, ka_list, "ka") is True

    # Inflected lowercase Latin+Georgian leaks must be rejected
    assert translation_is_valid(src, "ართურმა ქვის viaduct-ის ქვეშ გაიარა და ბროშურები ნავსადგომისკენ წაიღო.", "ka") is False
    assert translation_is_valid(src, "ართურმა დაკეცილი pamphlets-ის შეკვრა წაიღო ნავსადგომისკენ.", "ka") is False
    assert translation_is_valid(src, "ართური ძველ bastionში შევიდა და გემის sternში დაიმალა.", "ka") is False
    assert translation_is_valid(src, "ართური ძველ dock-ის ნაპირთან გაჩერდა და წყალს დააკვირდა.", "ka") is False


def test_supabase_jwt_verifies_es256_via_gotrue_even_when_hs256_secret_configured(monkeypatch):
    """Regression: Live Supabase issues ES256 JWTs while .env sets SUPABASE_JWT_SECRET.
    verify_supabase_jwt must NOT reject ES256 early; it must verify ES256 live via GoTrue /auth/v1/user
    while still rejecting alg:none, expired JWTs, forged HS256 JWTs, and spoofed X-Admin-Email in production."""
    import base64
    import hashlib
    import hmac
    import app.supabase_bridge as sb
    import app.runtime_guard as rg
    from fastapi.testclient import TestClient
    import app.main as m

    def _b64u(obj):
        raw = json.dumps(obj, separators=(",", ":")).encode("utf-8") if isinstance(obj, dict) else obj
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    monkeypatch.setenv("SUPABASE_JWT_SECRET", "super-secret-hs256-key-for-test-only")
    monkeypatch.setattr(sb, "SUPABASE_JWT_SECRET", "super-secret-hs256-key-for-test-only")
    sb._TOKEN_VERIFY_CACHE.clear()

    future_exp = int(time.time()) + 3600
    past_exp = int(time.time()) - 120

    es256_valid_tok = f"{_b64u({'alg': 'ES256', 'typ': 'JWT', 'kid': 'k1'})}.{_b64u({'sub': sb.ADMIN_USER_ID, 'email': sb.ADMIN_EMAIL, 'exp': future_exp})}.sig_es256"
    es256_nonadmin_tok = f"{_b64u({'alg': 'ES256', 'typ': 'JWT', 'kid': 'k1'})}.{_b64u({'sub': 'user-999', 'email': 'reader@example.com', 'exp': future_exp})}.sig_reader"
    es256_expired_tok = f"{_b64u({'alg': 'ES256', 'typ': 'JWT', 'kid': 'k1'})}.{_b64u({'sub': sb.ADMIN_USER_ID, 'email': sb.ADMIN_EMAIL, 'exp': past_exp})}.sig_exp"
    alg_none_tok = f"{_b64u({'alg': 'none', 'typ': 'JWT'})}.{_b64u({'sub': sb.ADMIN_USER_ID, 'email': sb.ADMIN_EMAIL, 'exp': future_exp})}.nosig"
    hs256_forged_tok = f"{_b64u({'alg': 'HS256', 'typ': 'JWT'})}.{_b64u({'sub': sb.ADMIN_USER_ID, 'email': sb.ADMIN_EMAIL, 'exp': future_exp})}.{_b64u(b'wrongsig')}"

    # Valid HS256 token signed with configured secret must still verify locally without hitting GoTrue
    hs_hdr = _b64u({"alg": "HS256", "typ": "JWT"})
    hs_pld = _b64u({"sub": sb.ADMIN_USER_ID, "email": sb.ADMIN_EMAIL, "exp": future_exp})
    hs_sig = _b64u(hmac.new(b"super-secret-hs256-key-for-test-only", f"{hs_hdr}.{hs_pld}".encode("ascii"), hashlib.sha256).digest())
    hs256_valid_tok = f"{hs_hdr}.{hs_pld}.{hs_sig}"

    gotrue_calls = []

    class FakeResp:
        def __init__(self, payload):
            self.status = 200
            self._payload = payload
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps(self._payload).encode("utf-8")

    def fake_urlopen(req, timeout=5):
        gotrue_calls.append(req.headers.get("Authorization", ""))
        auth = req.headers.get("Authorization", "")
        if auth == f"Bearer {es256_valid_tok}":
            return FakeResp({"id": sb.ADMIN_USER_ID, "email": sb.ADMIN_EMAIL, "role": "authenticated"})
        if auth == f"Bearer {es256_nonadmin_tok}":
            return FakeResp({"id": "user-999", "email": "reader@example.com", "role": "authenticated"})
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(sb.urllib.request, "urlopen", fake_urlopen)

    # 1. alg:none, expired ES256, and forged HS256 must fail immediately WITHOUT calling GoTrue
    assert sb.verify_supabase_jwt(alg_none_tok) is None
    assert sb.verify_supabase_jwt(es256_expired_tok) is None
    assert sb.verify_supabase_jwt(hs256_forged_tok) is None
    assert len(gotrue_calls) == 0

    # 2. Valid HS256 verifies locally without calling GoTrue
    hs_claims = sb.verify_supabase_jwt(hs256_valid_tok)
    assert hs_claims is not None and hs_claims["email"] == sb.ADMIN_EMAIL
    assert len(gotrue_calls) == 0

    # 3. Valid ES256 verifies via GoTrue /auth/v1/user and is cached
    es_claims = sb.verify_supabase_jwt(es256_valid_tok)
    assert es_claims is not None and es_claims["email"] == sb.ADMIN_EMAIL
    assert len(gotrue_calls) == 1
    assert sb.verify_supabase_jwt(es256_valid_tok) is not None
    assert len(gotrue_calls) == 1  # served from 60s TTL cache

    # 4. End-to-end production-mode admin auth check on /api/admin/server-stats and /api/admin/kona-reset
    monkeypatch.setattr(rg, "is_testing_env", lambda: False)
    client = TestClient(m.app)

    # Spoofed X-Admin-Email without Bearer token MUST be 403 in production
    r_spoof = client.get("/api/admin/server-stats", headers={"X-Admin-Email": sb.ADMIN_EMAIL})
    assert r_spoof.status_code == 403

    # Verified non-admin ES256 JWT MUST be 403
    r_reader = client.get("/api/admin/server-stats", headers={"Authorization": f"Bearer {es256_nonadmin_tok}"})
    assert r_reader.status_code == 403

    # Verified admin ES256 JWT MUST return 200 OK with live telemetry
    r_admin = client.get("/api/admin/server-stats", headers={"Authorization": f"Bearer {es256_valid_tok}"})
    assert r_admin.status_code == 200, f"Expected 200 for verified admin ES256 JWT, got {r_admin.status_code}: {r_admin.text}"
    assert r_admin.json().get("status") == "online"

    # Verified admin ES256 JWT also unlocks /api/admin/kona-reset
    r_kona = client.post("/api/admin/kona-reset", headers={"Authorization": f"Bearer {es256_valid_tok}"})
    assert r_kona.status_code == 200
