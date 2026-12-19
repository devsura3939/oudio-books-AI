# -*- coding: utf-8 -*-
"""
Unit & integration tests for:
  1. Whole-Page / Whole-Chapter Discourse Context Engine (`app/chapter_context.py`)
  2. Rolling Bilingual Discourse Memory (`RollingDiscourseMemory`)
  3. Post-Chapter Terminology & Entity Cohesion Auditor (`audit_chapter_cohesion`)
  4. Meta NLLB-200-distilled-600M CTranslate2 int8 translator (`app/nllb_translator.py`)
     including em-dash truncation guard & Two-Stage Hybrid Power-Up pipeline
  5. TranslateGemma 4B explicit opt-in prompt formatting (exact 2-blank-line template),
     strict non-default policy, and expanded foreign-script safety guards
  6. FastAPI endpoints: `/api/ai/engines`, `/api/settings/ai-status`, `/api/book/glossary`,
     `/api/server-translate`
"""

from __future__ import annotations

import os
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("TESTING", "1")

from fastapi.testclient import TestClient

from app.chapter_context import (
    POLYSEME_LEXICON,
    RollingDiscourseMemory,
    audit_chapter_cohesion,
    build_chapter_context_brief,
    split_chapter_brief_and_anchor,
)
from app.main import app
from app.nllb_translator import (
    get_nllb_ct2_dir,
    reset_nllb_cache,
    sanitize_text_for_nllb,
    translate_with_nllb,
)
from app.ollama_client import (
    format_translategemma_prompt,
    is_translategemma_model,
    select_local_model,
)
from app.text_integrity import translation_is_valid
from app.translation_engine import (
    diagnose_georgian_translation,
    translate_text,
    translate_with_kona,
)


EXPECTED_35_POLYSEMES = [
    "bank", "order", "league", "speaker", "spring", "vessel", "sentence", "watch",
    "passage", "court", "charge", "grave", "arms", "spirit", "figure", "party",
    "cell", "plant", "suit", "capital", "bar", "seal", "current", "draft", "mine",
    "chest", "scale", "bow", "light", "cold", "fair", "match", "letter", "state", "lead",
]


def test_polyseme_lexicon_covers_all_35_required_words():
    for lemma in EXPECTED_35_POLYSEMES:
        assert lemma in POLYSEME_LEXICON, f"Missing required polyseme: {lemma}"
        assert len(POLYSEME_LEXICON[lemma]["senses"]) >= 2


def test_chapter_context_brief_page1_riverbank_clockshop_dual_contrast_and_allcaps():
    page1 = (
        "I\n\n"
        "On the misty lower bank of the river stood the narrow workshop of ARTHUR V. HALE, "
        "clockmaker for fifty-nine years. Outside his bench window, a heavy river vessel drifted "
        "slowly against the dark current, moored near the reeds along the riverbank.\n\n"
        "Inside, he wound the coiled steel spring of a brass pocket watch until the gears ticked "
        "cleanly. Unlike the merchant's bank vault across the bridge where gold coins and loans "
        "slept behind locked doors, his shop kept only time.\n\n"
        "Outside, the early spring thaw melted the winter snow into the swollen river."
    )
    brief = build_chapter_context_brief(page1, source_lang="en", target_lang="ka", book_title="The Clockmaker of the Lower Bank")
    assert brief["pov_tense"] == "third_person_past"
    assert brief["domain"] in ("nautical_maritime", "clockwork_craft")
    assert "Arthur V. Hale" in brief["allcaps_names"]

    poly_map = {p["lemma"]: p for p in brief["polysemes"]}
    assert poly_map["bank"]["ka"] == "ნაპირი"
    assert poly_map["bank"]["contrast"] is not None
    assert poly_map["bank"]["contrast"]["ka"] == "ბანკი"
    assert poly_map["watch"]["ka"] == "ჯიბის საათი"
    assert poly_map["vessel"]["ka"] == "ხომალდი"
    assert poly_map["current"]["ka"] == "დინება"
    assert poly_map["spring"]["ka"] in ("ზამბარა", "გაზაფხული")
    assert poly_map["spring"]["contrast"] is not None

    # Compact & byte-deterministic for Ollama KV-cache reuse
    brief_text = brief["brief_text"]
    assert brief_text.startswith("[Chapter Context Brief]")
    assert brief_text.endswith("[/Chapter Context Brief]")
    assert len(brief_text) <= 680
    assert brief_text == build_chapter_context_brief(page1, "en", "ka", "The Clockmaker of the Lower Bank")["brief_text"]


def test_local_occurrence_weighting_prevents_distant_chapter_polyseme_poisoning():
    # 1. "firm capitals" engraved on a brass plaque must NOT be poisoned by bank/merchant words elsewhere
    chap_cap = (
        "Above the doorway hung a brass plaque engraved in firm capitals: ARTHUR V. HALE.\n\n"
        "Across the bridge stood the merchant's bank vault full of gold coins, loans, and interest."
    )
    b_cap = build_chapter_context_brief(chap_cap, "en", "ka")
    p_cap = {p["lemma"]: p for p in b_cap["polysemes"]}
    assert p_cap["capital"]["ka"] == "მთავრული ასოები"
    assert p_cap["capital"]["contrast"] is None

    # 2. Single-occurrence "spring showers" in a clockshop chapter must NOT be poisoned by watch/pendulum words
    chap_spr = (
        "The clockmaker's workshop hummed with brass pendulums, escapements, gears, and ticking watches.\n\n"
        "He pulled his wool overcoat tighter to shelter it from spring showers."
    )
    b_spr = build_chapter_context_brief(chap_spr, "en", "ka")
    p_spr = {p["lemma"]: p for p in b_spr["polysemes"]}
    assert p_spr["spring"]["ka"] == "გაზაფხული"
    assert p_spr["spring"]["contrast"] is None

    # 3. "hollowed grandfather clock cases" in a courtroom chapter must stay casing (NOT legal საქმე)
    chap_case = (
        "In the courtroom the judge and magistrate read the formal charge and pronounced a grave prison sentence behind iron bars.\n\n"
        "The prosecutor accused him of smuggling arms inside hollowed grandfather clock cases."
    )
    b_case = build_chapter_context_brief(chap_case, "en", "ka")
    p_case = {p["lemma"]: p for p in b_case["polysemes"]}
    assert p_case["case"]["ka"] == "ბუდე/ფუტლარი"
    assert p_case["case"]["contrast"] is None
    assert p_case["arms"]["ka"] == "იარაღი"


def test_chapter_context_brief_tv_formality_pov_and_courtroom_escape_senses():
    page2 = (
        "Elder Magistrate Bramwell entered the hall alongside the Speaker of the Order. "
        "\"Do you still serve the Order, clockmaker?\" Elder Magistrate Bramwell asked with a grave expression. "
        "\"I have always kept my vow to the Order,\" Arthur answered politely.\n\n"
        "Later, his younger sister Clara whispered in the kitchen, \"Do not go to the court alone. "
        "You must hide before they come.\""
    )
    brief2 = build_chapter_context_brief(page2, "en", "ka")
    # Quoted "I" in dialogue must NOT fool 3rd-person past narration!
    assert brief2["pov_tense"] == "third_person_past"
    assert any("Elder Magistrate Bramwell" in n for n in brief2["formal_names"])
    assert any("the Speaker" in n for n in brief2["formal_names"])
    assert any("Clara" in n for n in brief2["intimate_names"])
    assert "თქვენ" in brief2["tv_guidance"]
    assert "შენ" in brief2["tv_guidance"]
    p2 = {p["lemma"]: p for p in brief2["polysemes"]}
    assert p2["order"]["ka"] == "ორდენი"
    assert p2["speaker"]["ka"] == "მომხსენებელი"

    page3 = (
        "In the courtroom the judge read the formal charge of concealing arms and pronounced a harsh "
        "prison sentence of seventy-three days. Apparently the magistrate had written the verdict in advance. "
        "Guards threw him into a damp stone cell behind cold iron bars with a grave warning."
    )
    brief3 = build_chapter_context_brief(page3, "en", "ka")
    assert brief3["domain"] == "legal_courtroom"
    assert brief3["evidential_cues"] is True
    assert "თურმე" in brief3["ka_screeve_guidance"]
    p3 = {p["lemma"]: p for p in brief3["polysemes"]}
    assert p3["court"]["ka"] == "სასამართლო"
    assert p3["sentence"]["ka"] == "განაჩენი"
    assert p3["charge"]["ka"] == "ბრალდება"
    assert p3["cell"]["ka"] == "საკანი"
    assert p3["bar"]["ka"] == "გისოსი"
    assert p3["arms"]["ka"] == "იარაღი"
    assert p3["grave"]["ka"] == "მძიმე/სერიოზული"

    page4 = (
        "He struck a sulfur match in the narrow stone passage and broke the red wax seal on the letter. "
        "Beside the ironbound chest stood a lantern; soon he reached the river barge and stood at the bow."
    )
    brief4 = build_chapter_context_brief(page4, "en", "ka")
    p4 = {p["lemma"]: p for p in brief4["polysemes"]}
    assert p4["passage"]["ka"] == "დერეფანი/გასასვლელი"
    assert p4["seal"]["ka"] == "ბეჭედი"
    assert p4["chest"]["ka"] == "სკივრი"
    assert p4["bow"]["ka"] == "ხომალდის ცხვირი"
    assert p4["match"]["ka"] == "ასანთი"
    assert p4["letter"]["ka"] == "წერილი"

    analytical = (
        "Monopoly is the condition of every successful business. Therefore, modern economic analysis "
        "shows how capital and market strategy create lasting value. However, competition erodes profit."
    )
    brief_ana = build_chapter_context_brief(analytical, "en", "ka")
    assert brief_ana["pov_tense"] == "present_analytical"
    assert brief_ana["domain"] == "financial_nonfiction"


def test_rolling_discourse_memory_and_brief_splitter():
    mem = RollingDiscourseMemory(source_lang="en", target_lang="ka", window_size=2)
    mem.record("I", "I")  # Roman headings must be skipped
    assert mem.get_last_pair() is None

    mem.record("Elder Magistrate Bramwell addressed the hall.", "უხუცესმა მაგისტრატმა ბრამველმა დარბაზს მიმართა.")
    anchor = mem.format_anchor()
    assert "[Previous EN -> KA Anchor" in anchor
    assert "EN: Elder Magistrate Bramwell" in anchor
    assert "KA: უხუცესმა მაგისტრატმა" in anchor

    brief_txt = "[Chapter Context Brief]\nPOV/Tense: third_person_past\n[/Chapter Context Brief]"
    combined = f"{brief_txt}\n\n{anchor}"
    hoisted_brief, rest = split_chapter_brief_and_anchor(combined)
    assert hoisted_brief == brief_txt
    assert "[Previous EN -> KA Anchor" in rest
    assert "[Chapter Context Brief]" not in rest


def test_post_chapter_cohesion_audit_catches_and_safely_unifies_drift_without_false_positives():
    src_paras = [
        "The Order kept its secret chronicle on the lower bank of the river.",
        "Inside the merchant's bank vault, gold coins gleamed behind steel doors.",
        "Guards locked him inside a damp prison cell behind cold iron bars.",
        "By dawn the members of the Order gathered beside the river.",
    ]
    tr_paras = [
        "ორდენი თავის საიდუმლო ქრონიკას მდინარის ქვედა ნაპირზე ინახავდა.",
        "ვაჭრის ბანკის სარდაფში ოქროს მონეტები ფოლადის კარს მიღმა ბზინავდა.",
        "მცველებმა იგი ცივ რკინის გისოსებს მიღმა ნესტიან უჯრედში ჩაკეტეს.",
        "განთიადისას ლიგის წევრები მდინარის პირას შეიკრიბნენ.",
    ]
    report = audit_chapter_cohesion(
        src_paras,
        tr_paras,
        book_glossary={"the Order": "ორდენი"},
        target_lang="ka",
        auto_unify=True,
    )
    assert report["auto_unified_count"] >= 2
    # Para 2 (index 1) genuinely talks about merchant's bank vault -> MUST NOT be falsely flagged!
    assert not any(i["paragraph_index"] == 1 and i["term"] == "bank" for i in report["issues"])
    # Para 3 (index 2) prison cell "უჯრედში" safely unified -> "საკანში"
    assert "საკანში" in report["unified_paragraphs"][2]
    assert "უჯრედში" not in report["unified_paragraphs"][2]
    # Para 4 (index 3) "ლიგის" safely unified -> "ორდენის" preserving genitive suffix!
    assert "ორდენის" in report["unified_paragraphs"][3]
    assert "ლიგის" not in report["unified_paragraphs"][3]


def test_translategemma_prompt_template_strict_opt_in_and_foreign_script_guards():
    assert is_translategemma_model("translategemma:4b") is True
    assert is_translategemma_model("translategemma:latest") is True
    assert is_translategemma_model("kona2-small-3.8B:latest") is False

    # Official Ollama TranslateGemma template: EXACTLY TWO blank lines (\n\n\n) before {TEXT}
    plain = format_translategemma_prompt("The watch ticked softly.", "en", "ka")
    assert plain.startswith("You are a professional English (en) to Georgian (ka) translator.")
    assert "Please translate the following English text into Georgian:\n\n\nThe watch ticked softly." in plain

    with_ctx = format_translategemma_prompt(
        "The watch ticked softly.",
        "en",
        "ka",
        chapter_brief="[Chapter Context Brief]\nWord Senses: watch=>ჯიბის საათი\n[/Chapter Context Brief]",
        glossary_hint="[Book Glossary]: the Order => ორდენი",
        prev_anchor="EN: He opened the shop.\nKA: მან სახელოსნო გააღო.",
    )
    assert "Context reference (do not translate or output):" in with_ctx
    assert "Terminology reference (do not translate or output):" in with_ctx
    assert "Preceding continuity (do not translate or repeat):" in with_ctx
    assert with_ctx.endswith("Please translate the following English text into Georgian:\n\n\nThe watch ticked softly.")

    # Empirical safety rule: select_local_model NEVER auto-selects TranslateGemma even if hot in RAM!
    with patch("app.ollama_client.get_loaded_ollama_models", return_value={"translategemma:4b"}), \
         patch("app.ollama_client.get_installed_ollama_models", return_value={"translategemma:4b", "kona2-small-3.8B:latest"}):
        assert select_local_model(language="ka", task_type="translate") == "kona2-small-3.8B:latest"
        assert not is_translategemma_model(select_local_model(language="en", task_type="recap"))
        # Explicit opt-in still works when admin specifically requests it
        assert select_local_model(language="ka", task_type="translate", requested_model="translategemma:4b") == "translategemma:4b"

    # Expanded foreign script guards catch real TranslateGemma leaks (Bengali, Tamil, Devanagari, Armenian, Kurdish/Arabic)
    src = "The magistrate smiled warmly and replied."
    for leaked in (
        "მაგისტრატმა თბილად გაიღიმა და উত্তরს გასცა.",
        "მაஜிस्ट्रेटმა თბილად გაიღიმა.",
        "მან ხმადაბლա უპასუხაեց.",
        "მێრცხალი გაფრინდა მდინარის თავზე.",
    ):
        assert not translation_is_valid(src, leaked, "ka"), f"Must reject leaked script: {leaked}"
        diag = diagnose_georgian_translation(src, leaked)
        assert diag["needs_repair"] is True
        assert diag["critical_count"] >= 1


def test_nllb_em_dash_guard_and_ctranslate2_pipeline(tmp_path, monkeypatch):
    # Em-dash guard converts em/en-dashes to commas while preserving hyphenated compounds
    sanitized = sanitize_text_for_nllb(
        "He was fifty-nine years old — a well-known anti-war clockmaker — yet he never faltered."
    )
    assert "—" not in sanitized
    assert "fifty-nine" in sanitized
    assert "well-known" in sanitized
    assert "anti-war" in sanitized
    assert "years old, a well-known" in sanitized

    # Default model dir honors NLLB_CT2_MODEL_DIR
    fake_dir = tmp_path / "nllb-200-600m-ct2-int8"
    fake_dir.mkdir()
    (fake_dir / "model.bin").write_bytes(b"fake")
    (fake_dir / "sentencepiece.bpe.model").write_bytes(b"fake")
    monkeypatch.setenv("NLLB_CT2_MODEL_DIR", str(fake_dir))
    assert get_nllb_ct2_dir() == fake_dir.resolve()

    # Mock CTranslate2 + SentencePiece end-to-end (verifies beam_size=2, intra_threads=4, inter_threads=1, Roman I passthrough)
    captured = {}

    class FakeTranslator:
        def __init__(self, model_dir, **kwargs):
            captured["init"] = (model_dir, kwargs)

        def translate_batch(self, batch, **kwargs):
            captured["batch"] = batch
            captured["kwargs"] = kwargs
            return [types.SimpleNamespace(hypotheses=[["kat_Geor", "▁მან", "▁საათი", "▁მომართა."]]) for _ in batch]

    class FakeSPM:
        def load(self, path):
            captured["spm_path"] = path

        def encode(self, text, out_type=str):
            captured["encoded_text"] = text
            return ["▁He", "▁wound", "▁the", "▁watch."]

        def decode(self, pieces):
            return "".join(pieces).replace("▁", " ").strip()

    fake_ct2_mod = types.SimpleNamespace(Translator=FakeTranslator)
    fake_sp_mod = types.SimpleNamespace(SentencePieceProcessor=FakeSPM)

    reset_nllb_cache()
    try:
        with patch.dict(sys.modules, {"ctranslate2": fake_ct2_mod, "sentencepiece": fake_sp_mod}), \
             patch("app.nllb_translator._detect_backend", return_value=("ctranslate2", str(fake_dir))):
            out = translate_with_nllb("I\n\nHe wound the watch — fifty-nine ticks.", source_lang="en", target_lang="ka")
        assert out == "I\n\nმან საათი მომართა."
        assert captured["init"][1]["compute_type"] == "int8"
        assert captured["init"][1]["intra_threads"] == 4
        assert captured["init"][1]["inter_threads"] == 1
        assert captured["kwargs"]["beam_size"] == 2
        assert captured["kwargs"]["target_prefix"] == [["kat_Geor"]]
        assert "—" not in captured["encoded_text"]
        assert "fifty-nine" in captured["encoded_text"]
    finally:
        reset_nllb_cache()


def test_two_stage_hybrid_nllb_kona_and_kv_cached_chapter_brief_and_rolling_anchor():
    # 1. Verify translate_with_kona puts [Chapter Context Brief] in system msg and NLLB reference in user msg
    captured_msgs = []

    def fake_ollama_chat(messages, **kwargs):
        captured_msgs.append((messages, kwargs))
        return "მან მდინარის ნაპირზე ჯიბის საათი ამოიღო.", "kona2-small-3.8B"

    brief_txt = "[Chapter Context Brief]\nWord Senses: bank=>ნაპირი; watch=>ჯიბის საათი\n[/Chapter Context Brief]"
    with patch("app.ollama_client.ollama_chat", side_effect=fake_ollama_chat), \
         patch("app.ollama_client.select_local_model", return_value="kona2-small-3.8B:latest"):
        out = translate_with_kona(
            "He took the watch on the river bank.",
            "en",
            "ka",
            context_before="[Previous EN -> KA Anchor — reference only]:\nEN: Mist rose.\nKA: ნისლი ამოვიდა.",
            chapter_brief=brief_txt,
            reference_draft="მან მდინარის ნაპირზე საათი აიღო.",
            force=True,
        )
    assert out == "მან მდინარის ნაპირზე ჯიბის საათი ამოიღო."
    msgs0, _ = captured_msgs[0]
    assert msgs0[0]["role"] == "system"
    assert "[Chapter Context Brief]" in msgs0[0]["content"]
    assert "[Previous EN -> KA Anchor" in msgs0[1]["content"]
    assert "[NLLB-200 Semantic Reference" in msgs0[1]["content"]

    # 2. Explicit force_model="translategemma:4b" uses TranslateGemma 2-blank-line user prompt
    captured_msgs.clear()
    with patch("app.ollama_client.ollama_chat", side_effect=fake_ollama_chat):
        out_tg = translate_with_kona(
            "He took the watch.",
            "en",
            "ka",
            model_override="translategemma:4b",
            chapter_brief=brief_txt,
            force=True,
        )
    assert out_tg is not None
    tg_msgs, tg_kw = captured_msgs[0]
    assert len(tg_msgs) == 1 and tg_msgs[0]["role"] == "user"
    assert tg_msgs[0]["content"].endswith(":\n\n\nHe took the watch.")
    assert tg_kw["model"] == "translategemma:4b"

    # 3. End-to-end Two-Stage Hybrid Power-Up (prefer_engine="hybrid_nllb_kona"):
    #    Stage 1 NLLB-200 draft feeds Stage 2 Kona2 + Chapter Context + Rolling Anchor across 2 paragraphs,
    #    and Post-Chapter Cohesion Audit catches & auto-unifies para-2 "ლიგის" -> "ორდენის"!
    chapter_src = (
        "The Order kept its archives on the lower bank of the river, where ARTHUR V. HALE repaired brass watches.\n\n"
        "At dusk the keepers of the Order walked past the moored river vessel."
    )
    kona_calls = []

    def fake_stage2_kona(p, s, t, **kw):
        kona_calls.append(kw)
        if "archives" in p:
            return "ორდენი თავის არქივებს მდინარის ქვედა ნაპირზე ინახავდა, სადაც ართურ ვ. ჰეილი თითბრის საათებს აკეთებდა."
        return "შებინდებისას ლიგის მცველებმა გაჩერებულ სამდინარო ხომალდს ჩაუარეს."

    with patch("app.nllb_translator.is_nllb_available", return_value=True), \
         patch("app.nllb_translator.translate_with_nllb", side_effect=[
             "ორდენი ინახავდა არქივებს მდინარის ნაპირზე, სადაც ართურ ვ. ჰეილი საათებს აკეთებდა.",
             "შებინდებისას ორდენის მცველებმა გაჩერებულ ხომალდს ჩაუარეს.",
         ]), \
         patch("app.translation_engine.translate_with_kona", side_effect=fake_stage2_kona), \
         patch("app.translation_engine.load_active_pack", None):
        res = translate_text(
            chapter_src,
            source_lang="en",
            target_lang="ka",
            request_context={"prefer_engine": "hybrid_nllb_kona", "_no_coalesce": True},
        )
    assert res["success"] is True
    assert res["engine"] == "hybrid_nllb_kona"
    assert res["chapter_context_used"] is True
    assert len(kona_calls) == 2
    # Both paragraphs receive the EXACT SAME chapter_brief (100% KV-cache hit!)
    assert kona_calls[0]["chapter_brief"] == kona_calls[1]["chapter_brief"]
    assert "[Chapter Context Brief]" in kona_calls[0]["chapter_brief"]
    # Both receive Stage-1 NLLB semantic reference
    assert kona_calls[0]["reference_draft"]
    assert kona_calls[1]["reference_draft"]
    # Paragraph 2 receives Paragraph 1's accepted bilingual anchor
    assert "[Previous EN -> KA Anchor" in kona_calls[1]["context_before"]
    assert "ორდენი თავის არქივებს" in kona_calls[1]["context_before"]
    # Post-chapter cohesion audit auto-unified para 2 "ლიგის" -> "ორდენის"!
    assert "ორდენის მცველებმა" in res["translated"]
    assert "ლიგის" not in res["translated"]
    assert res["cohesion_audit"]["auto_unified_count"] >= 1


def test_fastapi_ai_engines_glossary_and_server_translate_endpoints():
    client = TestClient(app)

    # 1. /api/ai/engines & /api/settings/ai-status expose NLLB + TranslateGemma + structured engines list
    for ep in ("/api/ai/engines", "/api/settings/ai-status"):
        r = client.get(ep)
        assert r.status_code == 200
        data = r.json()
        assert "nllb_available" in data
        assert "translategemma_available" in data
        assert "engines" in data
        ids = {e["id"] for e in data["engines"]}
        assert "kona2-small-3.8B" in ids
        assert "nllb-200-600m" in ids
        assert "hybrid_nllb_kona" in ids

    # 2. /api/book/glossary returns enriched chapter_context summary
    r_gloss = client.post(
        "/api/book/glossary",
        json={
            "title": "The Clockmaker of the Lower Bank",
            "sample_text": (
                "ARTHUR V. HALE worked by the river bank winding a steel watch spring while "
                "Elder Magistrate Bramwell spoke for the Order."
            ),
            "target_lang": "ka",
        },
    )
    assert r_gloss.status_code == 200
    g_data = r_gloss.json()
    assert "chapter_context" in g_data
    assert "[Chapter Context Brief]" in g_data["chapter_context"]["brief_text"]

    # 3. /api/server-translate accepts chapter_context, full_chapter_sample, prev_en, prev_ka & prefer_engine="nllb"
    with patch("app.nllb_translator.is_nllb_available", return_value=True), \
         patch("app.nllb_translator.translate_with_nllb", return_value="მან მდინარის ნაპირზე ვერცხლის საათი გახსნა."), \
         patch("app.translation_engine.load_active_pack", None):
        r_tr = client.post(
            "/api/server-translate",
            json={
                "text": "He opened the silver watch on the bank.",
                "source_lang": "en",
                "target_lang": "ka",
                "prefer_engine": "nllb-200-600m",
                "full_chapter_sample": "Along the misty lower bank of the river stood the clockmaker's workshop.",
                "prev_en": "The barge drifted past.",
                "prev_ka": "ბარჟამ ჩაუარა.",
            },
        )
    assert r_tr.status_code == 200
    tr_data = r_tr.json()
    assert tr_data["success"] is True
    assert tr_data["engine"] == "nllb-200-600m"
    assert tr_data["chapter_context_used"] is True
    assert "ვერცხლის საათი" in tr_data["translated"]
