# -*- coding: utf-8 -*-
"""Regression tests for Georgian translation QA verification, Ollama deadlock fix,
morphology safety, /api/ai routing, and TTS voice resolution."""
import os
from unittest.mock import patch, MagicMock
from starlette.testclient import TestClient

from app.text_integrity import translation_is_valid
from app.translation_engine import (
    clean_georgian_morphology,
    synthesize_georgian_morphology,
    diagnose_georgian_translation,
    _repair_improves_georgian,
    translate_with_kona,
    translate_text,
    reset_kona_circuit,
)
from app.tts_engine import resolve_tts_voice


def test_diagnose_georgian_translation_catches_real_defects_and_scores_clean_high():
    src = "In 1999, Peter said he had two loyal dogs. Do not leave the big city because he loves it."
    glossary = {"Peter": "პიტერი"}

    bad = "1998 წელს კაცმა თქვა, რომ მას აქვს ორი ძაღლები. არ წახვიდე დიდი ქალაქში because ის უყვარს и точка."
    diag_bad = diagnose_georgian_translation(src, bad, glossary=glossary)
    assert diag_bad["needs_repair"] is True
    assert diag_bad["score"] < 40
    rules = {i["rule"] for i in diag_bad["issues"]}
    assert "cyrillic_leak" in rules
    assert "english_word_leak" in rules
    assert "missing_number" in rules
    assert "numeral_plural" in rules
    assert "prohibitive_ar" in rules
    assert "oblique_adj_i" in rules
    assert "nominative_experiencer" in rules
    assert "glossary_drift" in rules

    good = "1999 წელს პიტერმა თქვა, რომ ორი ერთგული ძაღლი ჰყავდა. ნუ წახვალ დიდ ქალაქში, რადგან მას უყვარს იგი."
    diag_good = diagnose_georgian_translation(src, good, glossary=glossary)
    assert diag_good["needs_repair"] is False
    assert diag_good["score"] == 100

    assert _repair_improves_georgian(src, bad, good, diag_bad, glossary=glossary) is True
    assert _repair_improves_georgian(src, good, "მოკლე.", diag_good, glossary=glossary) is False


def test_morphology_cleaners_do_not_corrupt_valid_georgian():
    valid_sentences = [
        "დიდი პრობლემა და ახალი სისტემა.",
        "ცივი წვიმა და მშვიდი ხმა.",
        "საკუთარი ძმა და ახალი გეგმა.",
        "ეს დიდი რომ იყო, ყველამ იცოდა.",
        "ქვეყანაზე და ქვეყნის ისტორია.",
        "გიორგიზე და ტაქსიში ვისაუბრეთ.",
        "ქალბატონი რამფორდი მოვიდა.",
        "მატარებელი შუაღამემდე ჩამოდგა მშვიდ სადგურში.",
        "მასწავლებელი კლასში შევიდა და გული მკერდში უცემდა.",
        "მწერალი ქალაქში დაბრუნდა, სახელი წიგნში ეწერა.",
    ]
    for sent in valid_sentences:
        assert synthesize_georgian_morphology(sent) == sent, f"Corrupted: {sent}"

    assert clean_georgian_morphology("მეორეს მხრივ, ჩემსკენ წამოვიდა და და გაჩერდა.") == "მეორე მხრივ, ჩემკენ წამოვიდა და გაჩერდა."


def test_translation_is_valid_rejects_cyrillic_and_partial_english_hybrid():
    src = "He studied metaphysics and epistemology."
    assert not translation_is_valid(src, "He studied მეტაფიზიკა and ეპისტემოლოგია.", "ka")
    assert not translation_is_valid(src, "მან შეისწავლა მეტაფიზიკა და философия.", "ka")
    assert translation_is_valid(src, "მან მეტაფიზიკა და ეპისტემოლოგია შეისწავლა.", "ka")


def test_translate_with_kona_does_not_self_deadlock_on_local_bulkhead():
    """Verify production native ollama_chat path acquires LOCAL_LLM_BULKHEAD only once."""
    reset_kona_circuit()
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {
        "message": {"content": "მატარებელი ძველ სადგურში ჩამოდგა."},
        "done_reason": "stop",
    }
    fake_client = MagicMock()
    fake_client.post.return_value = fake_resp

    with patch("app.ollama_client.get_sync_http_client", return_value=fake_client), \
         patch("app.ollama_client.select_local_model", return_value="kona2-small-3.8B:latest"):
        out = translate_with_kona(
            "The train arrived at the old station.",
            "en",
            "ka",
            force=True,
            wait_timeout=0.5,
            glossary_hint="[Book Glossary]: Station => სადგური",
        )
    assert out == "მატარებელი ძველ სადგურში ჩამოდგა."
    # Verify glossary hint is placed in the book-stable system prompt for Ollama KV-cache reuse
    sent_payload = fake_client.post.call_args.kwargs["json"]
    sys_msg = sent_payload["messages"][0]["content"]
    assert "Station => სადგური" in sys_msg
    assert sent_payload["think"] is False
    assert sent_payload["options"]["num_ctx"] >= 4096


def test_translate_text_auto_verifies_and_repairs_flagged_georgian_without_checker_url():
    """When a draft has Georgian defects and a Gemini key is present, pre-return verification runs even without checker_url."""
    src = "He has two dogs because he loves them. Do not leave."
    flawed = "მას აქვს ორი ძაღლები because ის უყვარს. არ წახვიდე."
    repaired = "მას ორი ძაღლი ჰყავს, რადგან უყვარს ისინი. ნუ წახვალ."

    with patch("app.translation_engine.translate_with_gemini", return_value=flawed), \
         patch("app.translation_engine.audit_with_final_checker", return_value=repaired) as mock_audit:
        res = translate_text(src, source_lang="en", target_lang="ka", api_key="fake-gemini-key")

    assert res["success"] is True
    assert res["translated"] == repaired
    assert res["qa_checked"] is True
    assert res["qa_repaired"] is True
    assert res["qa_score"] == 100
    assert "+verified" in res["engine"]
    assert mock_audit.called
    # Diagnostics must have been passed to the proofreader
    assert len(mock_audit.call_args.kwargs.get("diagnostics") or []) >= 2


def test_resolve_tts_voice_protects_georgian_from_english_multilingual_voice():
    assert resolve_tts_voice(preset="multi-puck", voice="en-US-GuyNeural - en-US (Male)", text="გამარჯობა", lang="ka") == "ka-GE-GiorgiNeural"
    assert resolve_tts_voice(preset="en-gb-female", voice="en-GB-SoniaNeural", text="Hello world", lang="en") == "en-GB-SoniaNeural"
    assert resolve_tts_voice(preset="ka-female", voice="ka-GE-EkaNeural", text="გამარჯობა", lang="ka") == "ka-GE-EkaNeural"


def test_api_ai_routes_georgian_translation_prompts_to_ka_with_json_mode():
    from app.main import app
    client = TestClient(app)
    captured = {}

    async def fake_completion(prompt, system_prompt="", **kwargs):
        captured.update(kwargs)
        return '{"translation":"გამარჯობა."}', "kona2-small-3.8B"

    with patch("app.main._run_server_llm_completion", side_effect=fake_completion):
        res = client.post("/api/ai", json={
            "prompt": 'Translate into natural literary Georgian: "Hello."',
            "json_mode": True,
            "maxTokens": 4096,
        })
    assert res.status_code == 200
    assert captured["language"] == "ka"
    assert captured["task_type"] == "translate"
    assert captured["json_mode"] is True


def test_translate_text_with_production_server_cache_miss_and_hit():
    """Verify TRANSLATION_CACHE.get_or_compute works cleanly with 3-tuple QA chunk compute on miss & hit."""
    from app.runtime_guard import TRANSLATION_CACHE
    TRANSLATION_CACHE.clear()
    src = "The train arrived at the quiet station before midnight."
    ka_out = "მატარებელი შუაღამემდე ჩამოდგა მშვიდ სადგურში."

    with patch("app.translation_engine.is_testing_env", return_value=False), \
         patch("app.translation_engine.translate_with_kona", return_value=ka_out) as mock_kona, \
         patch("app.runtime_guard.redis_cache_get", return_value=None), \
         patch("app.runtime_guard.redis_cache_set", return_value=None):
        res1 = translate_text(src, source_lang="en", target_lang="ka", request_context={"prefer_engine": "kona"})
        res2 = translate_text(src, source_lang="en", target_lang="ka", request_context={"prefer_engine": "kona"})

    assert res1["success"] is True
    assert res1["translated"] == ka_out
    assert res1["qa_checked"] is True
    assert res1["qa_score"] == 100
    assert res2["success"] is True
    assert res2["translated"] == ka_out
    assert "+cache" in res2["engine"]
    assert res2["qa_checked"] is True
    assert mock_kona.call_count == 1
    TRANSLATION_CACHE.clear()
