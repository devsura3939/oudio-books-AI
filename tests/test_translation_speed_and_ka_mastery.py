# -*- coding: utf-8 -*-
"""Regression tests for translation efficiency (KV-cache uniform num_ctx, paragraph coalescing,
Gemini thinkingBudget=0) and deep Georgian linguistic mastery."""
from unittest.mock import MagicMock, patch

from app.ollama_client import DEFAULT_OLLAMA_NUM_CTX, get_uniform_num_ctx, ollama_chat
from app.translation_engine import (
    _coalesce_short_paragraphs,
    _format_glossary_prompt_hint,
    clean_georgian_morphology,
    diagnose_georgian_translation,
    translate_text,
    translate_with_gemini,
)


def test_uniform_ollama_num_ctx_prevents_kv_cache_flushes():
    assert DEFAULT_OLLAMA_NUM_CTX >= 4096
    assert get_uniform_num_ctx(None) == DEFAULT_OLLAMA_NUM_CTX
    assert get_uniform_num_ctx(2048) == DEFAULT_OLLAMA_NUM_CTX
    assert get_uniform_num_ctx(4096) == DEFAULT_OLLAMA_NUM_CTX

    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {"message": {"content": "გამარჯობა."}, "done_reason": "stop"}
    fake_client = MagicMock()
    fake_client.post.return_value = fake_resp

    with patch("app.ollama_client.get_sync_http_client", return_value=fake_client):
        text, _ = ollama_chat(
            [{"role": "user", "content": "Hello"}],
            model="kona2-small-3.8B:latest",
            language="ka",
            num_ctx=2048,
        )
    assert text == "გამარჯობა."
    payload = fake_client.post.call_args.kwargs["json"]
    assert payload["options"]["num_ctx"] == DEFAULT_OLLAMA_NUM_CTX


def test_format_glossary_supports_frontend_list_of_en_ka_dicts():
    hint = _format_glossary_prompt_hint([
        {"en": "Malachi Constant", "ka": "მალაქი კონსტანტი"},
        {"en": "Tralfamadore", "ka": "ტრალფამადორი"},
    ])
    assert "Malachi Constant => მალაქი კონსტანტი" in hint
    assert "Tralfamadore => ტრალფამადორი" in hint


def test_short_paragraph_coalescing_reduces_calls_and_preserves_breaks():
    paras = [
        "“Wait here,” he whispered.",
        "“Why?” she asked softly.",
        "“Because the storm is coming.”",
        "She nodded and closed the heavy door.",
    ]
    batches = _coalesce_short_paragraphs(paras, max_chars=1050, max_paras=5)
    assert len(batches) == 1
    assert batches[0] == paras

    long_batches = _coalesce_short_paragraphs(["A" * 600, "B" * 600, "C" * 300], max_chars=1050, max_paras=5)
    assert len(long_batches) == 2
    assert len(long_batches[0]) == 1
    assert len(long_batches[1]) == 2

    # End-to-end coalescing inside translate_text: 3 short paragraphs become 1 Kona call
    src = "Hello my friend.\n\nHow are you today?\n\nI am very well."
    ka_batch = "გამარჯობა, ჩემო მეგობარო.\n\nროგორ ხარ დღეს?\n\nძალიან კარგად ვარ."
    with patch("app.translation_engine.translate_with_kona", return_value=ka_batch) as mock_kona:
        res = translate_text(src, source_lang="en", target_lang="ka", request_context={"prefer_engine": "kona"})
    assert res["success"] is True
    assert res["translated"] == ka_batch
    assert mock_kona.call_count == 1

    # Lossless fallback if a coalesced batch accidentally drops a blank line
    call_idx = {"n": 0}
    single_outputs = ["გამარჯობა, ჩემო მეგობარო.", "როგორ ხარ დღეს?", "ძალიან კარგად ვარ."]

    def fake_kona_merged(chunk_text, *args, **kwargs):
        call_idx["n"] += 1
        if "\n\n" in chunk_text:
            return "გამარჯობა, ჩემო მეგობარო. როგორ ხარ დღეს? ძალიან კარგად ვარ."
        return single_outputs.pop(0)

    with patch("app.translation_engine.translate_with_kona", side_effect=fake_kona_merged):
        res_fb = translate_text(src, source_lang="en", target_lang="ka", request_context={"prefer_engine": "kona"})
    assert res_fb["success"] is True
    assert res_fb["translated"].count("\n\n") == 2


def test_deep_georgian_knowledge_repairs_and_diagnostics():
    # Valid Georgian "დროის" MUST NOT be corrupted or flagged as impossible -ოის
    clean_time = "დროის სვლა არ ჩერდება და იმდროის მოგონებები ცოცხალია."
    assert clean_georgian_morphology(clean_time) == clean_time
    diag_time = diagnose_georgian_translation("Time moves on and memories of that time live.", clean_time)
    assert "impossible_genitive_ois" not in {i["rule"] for i in diag_time["issues"]}

    # Impossible -ოის, passive იქნა, orthography, verbal calques, double negators ARE fixed cleanly
    raw = (
        "რათქმაუნდა, სხვათაშორის, საქართველოის შესახებ წიგნი დაწერილი იქნა და "
        "გადაწყვეტილი იქნა. მან მისცა პასუხი და დღითიდღე არ ვერ ჩერდებოდა."
    )
    fixed = clean_georgian_morphology(raw)
    assert "რა თქმა უნდა" in fixed
    assert "სხვათა შორის" in fixed
    assert "საქართველოს" in fixed
    assert "დაიწერა" in fixed
    assert "გადაწყდა" in fixed
    assert "უპასუხა" in fixed
    assert "დღითი დღე" in fixed
    assert "არ ვერ" not in fixed

    # Diagnostics catch nominative subject + transitive aorist, passive იქნა, and expanded false friends
    src_ff = "A decade ago he read an accurate magazine about billion data prospects."
    bad_ff = "დეკადა წინ ის დაწერა აკურატული მაღაზია ბილიონ დატა პროსპექტზე, რომელიც შექმნილი იქნა."
    diag = diagnose_georgian_translation(src_ff, bad_ff)
    rules = {i["rule"] for i in diag["issues"]}
    assert "nominative_transitive_aorist" in rules
    assert "bureaucratic_passive_ikna" in rules
    assert "false_friend" in rules
    assert diag["needs_repair"] is True


def test_gemini_translation_sets_thinking_budget_zero_and_falls_back_on_400():
    resp_400 = MagicMock(status_code=400)
    resp_200 = MagicMock(status_code=200)
    resp_200.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": "მეცნიერმა ძველი რვეული გააღო."}]}}]
    }
    sent_payloads = []

    def fake_post(url, json=None, timeout=None):
        sent_payloads.append(dict(json["generationConfig"]))
        return resp_400 if len(sent_payloads) == 1 else resp_200

    with patch("app.translation_engine.genai", None), \
         patch("app.translation_engine._http_post", side_effect=fake_post):
        out = translate_with_gemini("The scientist opened the old notebook.", "en", "ka", api_key="test-key")

    assert out == "მეცნიერმა ძველი რვეული გააღო."
    assert sent_payloads[0].get("thinkingConfig") == {"thinkingBudget": 0}
    assert "thinkingConfig" not in sent_payloads[1]
