# -*- coding: utf-8 -*-
"""
Comprehensive TDD test suite for Native Fluency & Smart Brain upgrades:
  1. score_georgian_fluency & score_english_fluency (translationese & native prose scoring)
  2. Fluency-aware non-degradation gates (_repair_improves_georgian / _repair_improves_english)
  3. Literary Polish APE trigger (orig_fluency < 88) & fluency_score on translate_text()
  4. KA -> EN AI proofreading via Gemini & fast server qwen3.5:4b routing
  5. Safe gemini_model allowlist & /api/translate + /api/server-translate pass-through
  6. Active Knowledge Pack (prompt_block + qa_rule) wiring & contrastive few-shots
  7. EmbeddingGemma book_id scoping fix + BookTranslationMemory LRU cross-chapter recall
  8. Exhibit A-E deterministic repairs, `party` 4-sense polyseme, KA character gender roster, v10ctx cache bump
"""

import os
import sys
from unittest.mock import MagicMock, patch

os.environ["TESTING"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from app.chapter_context import (
    audit_chapter_cohesion,
    build_chapter_context_brief,
    detect_georgian_character_genders,
    disambiguate_chapter_polysemes,
)
from app.text_integrity import polish_georgian_literary_syntax
import app.translation_engine as te
from app.translation_engine import (
    ALLOWED_GEMINI_MODELS,
    BOOK_TRANSLATION_MEMORY,
    BookTranslationMemory,
    _repair_improves_english,
    _repair_improves_georgian,
    audit_with_final_checker,
    diagnose_english_translation,
    diagnose_georgian_translation,
    normalize_gemini_model,
    repair_source_aligned_georgian,
    score_english_fluency,
    score_georgian_fluency,
    select_active_pack_prompt_blocks,
    translate_text,
    translate_with_gemini,
    translate_with_kona,
)


# ---------------------------------------------------------------------------
# 1. Native Fluency & Translationese Scorers (KA & EN)
# ---------------------------------------------------------------------------
def test_score_georgian_fluency_detects_unda_aorist_violations():
    stiff = (
        "მე უნდა გავქრი და უნდა წავედი, სანამ ყველაფერს უნდა გავაკეთე და უნდა ვთქვი."
    )
    res = score_georgian_fluency("", stiff)
    assert res["metrics"]["aorist_after_unda_count"] == 4
    assert res["score"] < 75
    assert any("უნდა გავქრე" in s for s in res["suggestions"])


def test_score_georgian_fluency_detects_human_romelits_and_chain_bloat():
    stiff = (
        "ლიდერი, რომელიც უსმენს, არის ადამიანი, რომელიც სხვებს ეხმარება და საქმე, რომელიც დაიწყო, გრძელდება."
    )
    res = score_georgian_fluency("", stiff)
    assert res["metrics"]["human_romelits_count"] >= 2
    assert res["score"] < 85
    assert any("ვინც" in s for s in res["suggestions"])


def test_score_georgian_fluency_detects_bureaucratic_passives():
    stiff = (
        "ეს წინადადება გადატანილ იქნას საბჭოზე და უნდა იქნას განხილული, რათა წესრიგი შენარჩუნებულ იყოს."
    )
    res = score_georgian_fluency("", stiff)
    assert res["metrics"]["bureaucratic_passive_count"] >= 3
    assert res["score"] < 82
    assert any("passive" in s.lower() for s in res["suggestions"])


def test_score_georgian_fluency_detects_pronoun_bloat_over_3_2_percent():
    # >= 25 Georgian words with heavy redundant pronouns (ის/მან/მისი/მე)
    stiff = (
        "მე ვიცი, რომ ის დილით ადგა და მან თავისი წიგნი აიღო, შემდეგ ის წავიდა ქალაქში, "
        "სადაც მან მისი ძველი წერილი წაიკითხა და ის დიდხანს ფიქრობდა, რადგან მას მისი საქმე ახსოვდა."
    )
    res = score_georgian_fluency("", stiff)
    assert res["metrics"]["pronoun_density"] > 3.2
    assert res["score"] < 95
    assert any("pronoun" in s.lower() for s in res["suggestions"])


def test_score_georgian_fluency_detects_servant_leader_calques_and_animate_aqvs():
    stiff = (
        "ეს იწვევს, რომ ლიდერმა მუდმივად უნდა იკითხოს, რაც ვარაუდობს პირველი მოსმენით მოქმედებას "
        "და აღმართულ ბრძოლას. არამოსამსახურე ცუდ საქმეებს ასრულებს, ხოლო შემოთავაზებული როგორ იდეა "
        "მიიღო და კანონად აქციეს. მას ორი ერთგული მეგობარი აქვს."
    )
    res = score_georgian_fluency("", stiff)
    calques = res["metrics"]["translationese_calques"]
    for expected in (
        "იწვევს, რომ",
        "რაც ვარაუდობს",
        "უნდა იკითხოს",
        "პირველი მოსმენით",
        "აღმართული ბრძოლა",
        "არამოსამსახურე",
        "ცუდ საქმეებს",
        "შემოთავაზებული როგორ",
        "მიიღო ... კანონად აქციეს",
    ):
        assert expected in calques, f"Expected calque {expected!r} in {calques}"
    assert res["metrics"]["animate_aqvs_count"] >= 1
    assert res["score"] <= 40


def test_score_georgian_fluency_no_false_positive_on_conjunction_da_aqvs():
    clean = "ლიდერს მკაფიო ხედვა და მიზანი აქვს, ხოლო გამოცდილი გუნდი გვერდით უდგას."
    res = score_georgian_fluency("", clean)
    assert res["metrics"]["animate_aqvs_count"] == 0
    assert res["score"] >= 95


def test_score_georgian_fluency_detects_wythe_surname_duplication():
    src = "Thomas Jefferson studied law under George Wythe in Williamsburg."
    bad_ka = "თომას ჯეფერსონი სამართალს უილიამ უილიამსთან სწავლობდა უილიამსბურგში."
    res = score_georgian_fluency(src, bad_ka)
    assert res["metrics"]["entity_drift_count"] >= 1
    assert res["score"] <= 88


def test_score_georgian_fluency_rewards_native_literary_georgian():
    src = "The leader who listens first helps people grow wiser and freer."
    native_ka = "ლიდერი, ვინც უპირველესად მოსმენას ირჩევს, ადამიანებს სიბრძნისა და თავისუფლების ზრდაში ეხმარება."
    res = score_georgian_fluency(src, native_ka)
    assert res["score"] >= 96
    assert res["suggestions"] == []


def test_score_english_fluency_detects_calques_particles_and_gender_mismatch():
    ka_src = "ნინომ სული მოითქვა და თურმე ყველაფერი წინასწარ იცოდა."
    stiff_en = "Nino caught the soul and he took a decision in the given moment turme."
    res = score_english_fluency(ka_src, stiff_en)
    assert res["score"] < 60
    assert res["metrics"]["ka_particle_or_script_count"] >= 1
    assert res["metrics"]["gender_mismatch_count"] == 1
    assert len(res["metrics"]["translationese_calques"]) >= 2

    fluent_en = "Nino caught her breath; she had evidently known everything all along."
    good = score_english_fluency(ka_src, fluent_en)
    assert good["score"] >= 96


# ---------------------------------------------------------------------------
# 2. Fluency-Aware Non-Degradation Gate (_repair_improves_georgian / _english)
# ---------------------------------------------------------------------------
def test_repair_improves_georgian_accepts_fluency_upgrade_at_equal_qa_score():
    src = "The leader who listens carefully must keep order in the institution in 1970."
    # Both drafts can score qa=100 on core grammar, while `stiff` has bureaucratic passive + human რომელიც
    stiff = "ლიდერი, რომელიც ყურადღებით უსმენს, 1970 წელს წესრიგი შენარჩუნებულ იყოს ინსტიტუტში, რომელიც იზრდება."
    polished = "ლიდერი, ვინც ყურადღებით უსმენს, 1970 წელს მზარდ ინსტიტუტში წესრიგს ინარჩუნებს."
    orig_diag = diagnose_georgian_translation(src, stiff)
    orig_fl = score_georgian_fluency(src, stiff)
    new_fl = score_georgian_fluency(src, polished)
    assert new_fl["score"] >= orig_fl["score"] + 4
    assert _repair_improves_georgian(src, stiff, polished, orig_diag, orig_fluency=orig_fl) is True


def test_repair_improves_georgian_rejects_dropped_digits():
    src = "In 1970, Greenleaf published the essay after 38 years of service."
    orig = "1970 წელს გრინლიფმა 38 წლის მსახურების შემდეგ ესე გამოაქვეყნა, რომელიც იქნას მიჩნეული მთავარ ნაშრომად."
    bad_digits = "გრინლიფმა მრავალი წლის მსახურების შემდეგ ესე გამოაქვეყნა."
    orig_diag = diagnose_georgian_translation(src, orig)
    assert _repair_improves_georgian(src, orig, bad_digits, orig_diag) is False


def test_repair_improves_english_fluency_gate_accepts_upgrade_and_blocks_digit_loss():
    src = "ნინომ 1991 წელს მნიშვნელოვანი გადაწყვეტილება მიიღო და სული მოითქვა."
    stiff = "In 1991 Nino took a decision and he caught the soul."
    fluent = "In 1991, Nino made an important decision and caught her breath."
    dropped_year = "Nino made an important decision and caught her breath."
    orig_diag = diagnose_english_translation(src, stiff)
    assert _repair_improves_english(src, stiff, fluent, orig_diag) is True
    assert _repair_improves_english(src, stiff, dropped_year, orig_diag) is False


# ---------------------------------------------------------------------------
# 3. Literary Polish APE Trigger + fluency_score on translate_text()
# ---------------------------------------------------------------------------
def test_translate_text_triggers_literary_polish_ape_and_exposes_fluency_score():
    src = "The leader who guides the group ensures the tradition is preserved."
    # Draft passes basic QA cleanly, but has bureaucratic passive + human `, რომელიც` -> fluency < 88
    stiff_draft = "ლიდერი, რომელიც ჯგუფს უძღვება, ზრუნავს, რომ ტრადიცია შენარჩუნებულ იყოს და წესრიგი შენარჩუნებულ იყოს."
    polished_ape = "ლიდერი, ვინც ჯგუფს უძღვება, ტრადიციისა და წესრიგის შენარჩუნებაზე ზრუნავს."

    audit_calls = []

    def fake_audit(**kwargs):
        audit_calls.append(kwargs)
        return polished_ape

    with patch.object(te, "translate_with_gemini", return_value=stiff_draft), \
         patch.object(te, "audit_with_final_checker", side_effect=fake_audit):
        res = translate_text(
            src,
            source_lang="en",
            target_lang="ka",
            api_key="fake-key",
            request_context={"task_tier": "big"},
        )

    assert res["success"] is True
    assert len(audit_calls) == 1
    # Verify fluency suggestions were passed into audit_with_final_checker diagnostics
    diag_rules = [d.get("rule") for d in (audit_calls[0].get("diagnostics") or [])]
    assert "native_fluency" in diag_rules
    assert res["translated"] == polished_ape
    assert res["qa_repaired"] is True
    assert isinstance(res["fluency_score"], int)
    assert res["fluency_score"] >= 95


# ---------------------------------------------------------------------------
# 4. KA -> EN AI Proofreading via Gemini & qwen3.5:4b Server Routing
# ---------------------------------------------------------------------------
def test_ka_to_en_ai_repair_runs_with_gemini_key_without_checker_url():
    ka_src = "ნინომ სული მოითქვა და თურმე ყველაფერი იცოდა."
    stiff_en = "Nino caught the soul and he took a decision in the given moment."
    polished_en = "Nino caught her breath; she had evidently known everything all along."

    audit_calls = []

    def fake_audit(**kwargs):
        audit_calls.append(kwargs)
        return polished_en

    with patch.object(te, "translate_with_gemini", return_value=stiff_en), \
         patch.object(te, "audit_with_final_checker", side_effect=fake_audit):
        res = translate_text(
            ka_src,
            source_lang="ka",
            target_lang="en",
            api_key="fake-gemini-key",
        )

    assert res["success"] is True
    assert len(audit_calls) == 1
    assert audit_calls[0]["src"] == "ka" and audit_calls[0]["tgt"] == "en"
    assert res["translated"] == polished_en
    assert res["qa_repaired"] is True
    assert res["fluency_score"] >= 95


def test_translate_with_kona_routes_ka_to_en_to_qwen35_and_en_to_ka_to_kona2():
    captured_models = []

    def fake_ollama_chat(messages, **kwargs):
        captured_models.append((kwargs.get("language"), kwargs.get("model")))
        if kwargs.get("language") == "en":
            return "Nino walked quietly down the old Tbilisi street.", "qwen3.5:4b"
        return "ნინო ძველ თბილისურ ქუჩაზე მშვიდად მიაბიჯებდა.", "kona2-small-3.8B"

    with patch("app.ollama_client.ollama_chat", side_effect=fake_ollama_chat), \
         patch("app.ollama_client.select_local_model", side_effect=lambda language="en", task_type="translate": "kona2-small-3.8B:latest"):
        out_en = translate_with_kona("ნინო ძველ ქუჩაზე მიდიოდა.", "ka", "en", force=True)
        out_ka = translate_with_kona("Nino walked down the old street.", "en", "ka", force=True)

    assert out_en is not None
    assert out_ka is not None
    assert captured_models[0] == ("en", "qwen3.5:4b")
    assert captured_models[1] == ("ka", "kona2-small-3.8B:latest")


# ---------------------------------------------------------------------------
# 5. gemini_model Allowlist & /api/translate Pass-Through
# ---------------------------------------------------------------------------
def test_normalize_gemini_model_allowlist():
    for m in ALLOWED_GEMINI_MODELS:
        assert normalize_gemini_model(m) == m
    assert normalize_gemini_model("GEMINI-2.5-PRO") == "gemini-2.5-pro"
    assert normalize_gemini_model("../../evil-model") == "gemini-2.5-flash"
    assert normalize_gemini_model("unknown-model-999") == "gemini-2.5-flash"
    assert normalize_gemini_model(None) == "gemini-2.5-flash"


def test_gemini_model_passed_to_rest_url_and_api_endpoints():
    called_urls = []

    class FakeResp:
        status_code = 200

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "მზე ამოვიდა და ქალაქი განათდა."}]}}]}

    def fake_post(url, **kwargs):
        called_urls.append(url)
        return FakeResp()

    with patch.object(te, "genai", None), patch.object(te, "_http_post", side_effect=fake_post):
        out = translate_with_gemini(
            "The sun rose and lit the city.", "en", "ka", "fake-key", gemini_model="gemini-2.5-pro"
        )
        assert out == "მზე ამოვიდა და ქალაქი განათდა."
        audited = audit_with_final_checker(
            "The sun rose and lit the city.",
            "მზე ამოვიდა.",
            "en",
            "ka",
            api_key="fake-key",
            gemini_model="gemini-2.5-flash-lite",
        )
        assert audited is not None

    assert any("models/gemini-2.5-pro:generateContent" in u for u in called_urls)
    assert any("models/gemini-2.5-flash-lite:generateContent" in u for u in called_urls)

    # Verify /api/translate and /api/server-translate pass gemini_model in request_context
    import app.main as main_mod
    seen_req_ctx = []

    def fake_translate_text(text, source_lang="auto", target_lang="ka", api_key=None, request_context=None):
        seen_req_ctx.append(request_context or {})
        return {"translated": "გამარჯობა.", "engine": "gemini-2.5-pro", "success": True, "fluency_score": 100}

    client = TestClient(main_mod.app)
    with patch.object(main_mod, "translate_text", side_effect=fake_translate_text):
        r1 = client.post(
            "/api/translate",
            json={"text": "Hello.", "target_lang": "ka", "api_key": "k", "gemini_model": "gemini-2.5-pro"},
        )
        r2 = client.post(
            "/api/server-translate",
            json={"text": "Hello.", "target_lang": "ka", "api_key": "k", "gemini_model": "gemini-2.0-flash"},
        )
    assert r1.status_code == 200 and r2.status_code == 200
    assert seen_req_ctx[0].get("gemini_model") == "gemini-2.5-pro"
    assert seen_req_ctx[1].get("gemini_model") == "gemini-2.0-flash"


# ---------------------------------------------------------------------------
# 6. Active Knowledge Packs (prompt_block + qa_rule) + Contrastive Few-Shots
# ---------------------------------------------------------------------------
def test_active_pack_prompt_blocks_selected_and_injected_into_prompts():
    block_text = select_active_pack_prompt_blocks(
        "ka", domain="leadership_ethics_essay", register="philosophical_essay", max_blocks=4, max_chars=900
    )
    assert block_text.startswith("[Active Knowledge Pack Guidance]")
    assert len(block_text) <= 900

    sent_payloads = []

    class FakeResp:
        status_code = 200

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "ლიდერი მსახურია."}]}}]}

    def fake_post(url, **kwargs):
        sent_payloads.append(kwargs.get("json", {}))
        return FakeResp()

    with patch.object(te, "genai", None), patch.object(te, "_http_post", side_effect=fake_post):
        translate_with_gemini("The leader is a servant.", "en", "ka", "fake-key", compact_prompt=False)
    sys_txt = sent_payloads[0]["systemInstruction"]["parts"][0]["text"]
    assert "[Active Knowledge Pack Guidance]" in sys_txt
    assert "CONTRASTIVE NATIVE FLUENCY EXAMPLES" in sys_txt


def test_active_pack_qa_rules_execute_in_both_ka_and_en_diagnostics():
    # Georgian active_pack_ka.json contains qa_rule for '*ერთმანეთმა დაინახეს'
    diag_ka = diagnose_georgian_translation(
        "They saw each other in the hall.",
        "დარბაზში ერთმანეთმა დაინახეს.",
    )
    assert any(i["rule"] == "active_pack_qa_rule" for i in diag_ka["issues"])

    # English active pack qa_rule via mocked pack (bounded max 4 findings)
    fake_en_pack = {
        "version": 999,
        "enabled": True,
        "items": [
            {"type": "qa_rule", "pattern": r"\bvery\s+unique\b", "replacement": "Avoid 'very unique'", "severity": "warn"},
            {"type": "qa_rule", "pattern": r"\bactually\s+in\s+fact\b", "replacement": "Redundant 'actually in fact'", "severity": "error"},
            {"type": "qa_rule", "pattern": r"\breturn\s+back\b", "replacement": "Pleonastic 'return back'", "severity": "warn"},
            {"type": "qa_rule", "pattern": r"\bfree\s+gift\b", "replacement": "Pleonastic 'free gift'", "severity": "warn"},
            {"type": "qa_rule", "pattern": r"\bexact\s+same\b", "replacement": "Redundant 'exact same'", "severity": "warn"},
        ],
    }
    with patch.object(te, "load_active_pack", return_value=fake_en_pack):
        diag_en = diagnose_english_translation(
            "ეს საჩუქარია.",
            "It is a very unique free gift, actually in fact you return back the exact same item.",
        )
    pack_hits = [i for i in diag_en["issues"] if i["rule"] == "active_pack_qa_rule"]
    assert len(pack_hits) == 4  # strictly capped at 4 findings
    assert diag_en["major_count"] >= 1


# ---------------------------------------------------------------------------
# 7. EmbeddingGemma book_id Scoping Fix + BookTranslationMemory LRU Recall
# ---------------------------------------------------------------------------
def test_embeddinggemma_receives_scoped_book_id_and_book_memory_recalls_across_chapters():
    BOOK_TRANSLATION_MEMORY.clear("book_servant_test")

    mock_eg = MagicMock()
    mock_eg.index_records = [{"doc_id": "book_servant_test", "translations": {"ka": "ლეო მსახური იყო."}}]
    mock_eg.get_semantic_context_for_translation.return_value = {"prompt_hint": "", "matches": []}

    seen_before_contexts = []

    def fake_gemini(text, src, tgt, api_key, context_before="", **kwargs):
        seen_before_contexts.append(context_before)
        if "Leo" in text and "East" in text:
            return "ლეო აღმოსავლეთისკენ მიმავალ მოგზაურთა ჯგუფს მსახურად ახლდა."
        return "ლეომ ჯგუფს გზა გაუნათა და სიმშვიდე შეინარჩუნა."

    with patch("app.embeddinggemma_engine.get_embeddinggemma_engine", return_value=mock_eg), \
         patch.object(te, "translate_with_gemini", side_effect=fake_gemini):
        r1 = translate_text(
            "Leo accompanied the traveling party on the Journey to the East as a servant.",
            source_lang="en",
            target_lang="ka",
            api_key="fake-key",
            request_context={"book_id": "book_servant_test"},
        )
        r2 = translate_text(
            "Leo lit the way for the group and kept calm.",
            source_lang="en",
            target_lang="ka",
            api_key="fake-key",
            request_context={"book_id": "book_servant_test"},
        )

    assert r1["success"] is True and r2["success"] is True
    # Verify EmbeddingGemma was called WITH book_id="book_servant_test"!
    assert mock_eg.get_semantic_context_for_translation.call_count >= 2
    for call in mock_eg.get_semantic_context_for_translation.call_args_list:
        assert call.kwargs.get("book_id") == "book_servant_test"
    # Verify Chapter 2 received Book Translation Memory from Chapter 1!
    assert "[Book Translation Memory" in seen_before_contexts[1]
    assert "ლეო" in seen_before_contexts[1]
    BOOK_TRANSLATION_MEMORY.clear("book_servant_test")


def test_book_translation_memory_lru_bounds_and_qa_threshold():
    mem = BookTranslationMemory(max_books=2, max_anchors_per_book=3)
    # Low QA score (<95) must NOT be recorded
    assert mem.record("b1", "Low quality source sentence here.", "დაბალი ხარისხი.", qa_score=80) is False
    assert mem.stats()["total_anchors"] == 0

    # Record 4 anchors into b1 -> bounded to 3
    for i in range(4):
        assert mem.record("b1", f"Chapter {i} mentions Arthur Hale in Tbilisi.", f"თავი {i} ართურ ჰეილი.", qa_score=98) is True
    assert mem.stats()["total_anchors"] == 3

    # Record b2, touch b1, then record b3 -> b2 should be evicted by LRU while b1 stays
    mem.record("b2", "Book two mentions Clara Vance at the pier.", "წიგნი ორი კლარა ვენსი.", qa_score=100)
    assert len(mem.retrieve("b1", "Arthur Hale returned.")) >= 1
    mem.record("b3", "Book three mentions Leo on the journey.", "წიგნი სამი ლეო.", qa_score=100)
    assert mem.stats()["books"] == 2
    assert mem.retrieve("b2", "Clara Vance") == []
    assert len(mem.retrieve("b1", "Arthur Hale")) >= 1


# ---------------------------------------------------------------------------
# 8. Exhibit A-E Deterministic Repairs + party Polyseme + KA Gender Roster + v10ctx
# ---------------------------------------------------------------------------
def test_party_polyseme_disambiguates_all_four_senses_and_cohesion_unifies():
    travel_ch = (
        "Leo accompanies the party as a servant who does the menial chores on the journey. "
        "When Leo disappears, the party falls into disarray and the expedition is abandoned."
    )
    pol_ch = "Before the parliamentary election, the opposition party published its political manifesto for voters."
    legal_ch = "Neither contracting party shall assign liability under this agreement without written consent of the third party."
    social_ch = "Guests arrived with champagne and birthday cake to celebrate at the festive garden party."

    assert disambiguate_chapter_polysemes(travel_ch)[0]["sense_id"] == "traveling_group"
    pol_res = {p["lemma"]: p for p in disambiguate_chapter_polysemes(pol_ch)}
    assert pol_res["party"]["sense_id"] == "political_party"
    leg_res = {p["lemma"]: p for p in disambiguate_chapter_polysemes(legal_ch)}
    assert leg_res["party"]["sense_id"] == "legal_party"
    soc_res = {p["lemma"]: p for p in disambiguate_chapter_polysemes(social_ch)}
    assert soc_res["party"]["sense_id"] == "social_party"

    cohesion = audit_chapter_cohesion(
        [
            "Leo accompanies the party on the journey.",
            "Later, one of the party realized Leo was the true leader.",
        ],
        [
            "ლეო მოგზაურობისას ჯგუფს ახლავს.",
            "მოგვიანებით ერთ-ერთი პარტია მიხვდა, რომ ლეო ნამდვილი ლიდერი იყო.",
        ],
        auto_unify=True,
    )
    assert cohesion["auto_unified_count"] >= 1
    assert "ჯგუფის ერთ-ერთი წევრი" in cohesion["unified_paragraphs"][1]


def test_ka_character_gender_roster_emitted_in_chapter_brief_without_false_positives():
    ka_text = (
        "ნინომ დილით ფანჯარა გააღო და ბებიას გაუღიმა. გიორგიმ და მამამ წერილი წაიკითხეს. "
        "მათ ანალიზი ჩაატარეს და მარილი მაგიდაზე დადეს."
    )
    genders = detect_georgian_character_genders(ka_text)
    assert genders["ნინო"] == "she/her"
    assert genders["ბებია"] == "she/her"
    assert genders["გიორგი"] == "he/him"
    assert genders["მამა"] == "he/him"
    # Zero false positives from 'ანალიზი' (must NOT match 'ანა') or 'მარილი' (must NOT match 'მარიამ')
    assert "ანა" not in genders
    assert "მარიამ" not in genders

    brief = build_chapter_context_brief(ka_text, source_lang="ka", target_lang="en")
    assert brief["character_genders"]["ნინო"] == "she/her"
    assert "Character Genders" in brief["brief_text"]
    assert "ნინო=>she/her" in brief["brief_text"]
    assert "გიორგი=>he/him" in brief["brief_text"]


def test_exhibit_a_to_e_and_unda_aorist_deterministic_repairs():
    # Unconditional უნდა + Aorist repair in both text_integrity & translation_engine
    assert "უნდა გავქრე" in polish_georgian_literary_syntax("მე უნდა გავქრი ამ ქალაქიდან.")
    assert "უნდა წავიდე" in polish_georgian_literary_syntax("ახლა უნდა წავედი.")

    src = (
        "Leo accompanies the party and does the menial chores. "
        "A true leader responds by listening first and must constantly ask what causes people to grow "
        "in an uphill fight, unlike a non-servant. One of the party finally understood."
    )
    bad_ka = (
        "ლეო ახლავს წვეულებას და ცუდ საქმეებს აკეთებს. "
        "ნამდვილი ლიდერი პასუხობს პირველი მოსმენით და მუდმივად უნდა იკითხოს, რა იწვევს, რომ "
        "ხალხი გაიზარდოს აღმართულ ბრძოლაში, განსხვავებით არამოსამსახურისგან — არამოსამსახურე ასე არ იქცევა. "
        "ერთ-ერთი პარტია ბოლოს მიხვდა, რომ უნდა გავქრი."
    )
    fixed = repair_source_aligned_georgian(src, bad_ka)
    assert "ჯგუფს" in fixed and "წვეულებას" not in fixed
    assert "შავ საქმეებს" in fixed and "ცუდ საქმეებს" not in fixed
    assert "უპირველესად მოსმენით" in fixed and "პირველი მოსმენით" not in fixed
    assert "საკუთარ თავს უნდა ჰკითხოს" in fixed and "უნდა იკითხოს" not in fixed
    assert "განაპირობებს იმას, რომ" in fixed and "იწვევს, რომ" not in fixed
    assert "მძიმე ბრძოლაში" in fixed and "აღმართულ ბრძოლაში" not in fixed
    assert "არამსახური" in fixed and "არამოსამსახურე" not in fixed
    assert "ჯგუფის ერთ-ერთი წევრი" in fixed and "ერთ-ერთი პარტია" not in fixed
    assert "უნდა გავქრე" in fixed and "უნდა გავქრი" not in fixed

    # Guard: real birthday party must NOT be turned into ჯგუფი!
    bday_src = "They attended her birthday party with music and cake."
    bday_ka = "ისინი მის დაბადების დღის წვეულებას დაესწრნენ."
    assert "წვეულებას" in repair_source_aligned_georgian(bday_src, bday_ka)


def test_cache_prefix_bumped_to_v10ctx():
    import inspect
    src_code = inspect.getsource(te._translate_text_impl)
    assert "v14ctx:" in src_code
    assert "v9ctx:" not in src_code
    assert "v10ctx:" not in src_code
    assert "v11ctx:" not in src_code
    assert "v12ctx:" not in src_code
    assert "v13ctx:" not in src_code
