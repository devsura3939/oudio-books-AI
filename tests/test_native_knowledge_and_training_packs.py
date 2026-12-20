# -*- coding: utf-8 -*-
"""
TDD Suite for Native EN/KA Literary Knowledge Base & Trained Autonomous Rule Packs.
Covers:
1. Deep Native English & KA -> EN literary knowledge (60+ Georgian idioms, Series III evidentials,
   modal particles, 45+ canonical Georgian proper nouns, Soviet anti-calque, live #48/#49 traps).
2. score_english_fluency (script/particle leaks, idiom calques, gender mismatch on Georgian pro-drop,
   repetitive starters, transliteration errors).
3. get_en_knowledge_base & get_en_prompt_rules (source/domain-aware bounded prompt selection).
4. app.training_engine.get_domain_prompt_blocks for both KA and EN.
5. Full benchmark verification of active_pack_en (100+ cases, 110+ items, 100.0% pass, 0 QA FP,
   0 ReDoS warnings) and active_pack_ka (980+ cases, 100.0% pass, 0 QA FP, zero regressions,
   and zero conflicts with clean literary Georgian).
6. Studio mirror byte-for-byte parity for owned JS files.
"""
from pathlib import Path

import pytest

from app.english_linguistics import (
    EN_LITERARY_KNOWLEDGE_BLOCKS,
    KA_CANONICAL_PROPER_NOUNS,
    KA_TO_EN_IDIOMS,
    clean_ka_to_en_translation,
    diagnose_english_translation,
    get_en_knowledge_base,
    get_en_prompt_rules,
    score_english_fluency,
)
from app.training_engine import (
    PACK_LIMITS,
    apply_pack,
    evaluate_pack,
    get_domain_prompt_blocks,
    load_active_pack,
    load_benchmark_cases,
    run_qa_rules,
    validate_item,
)

REPO_DIR = Path(__file__).resolve().parent.parent


def test_ka_to_en_knowledge_depth_and_coverage():
    assert len(KA_TO_EN_IDIOMS) >= 55
    assert len(KA_CANONICAL_PROPER_NOUNS) >= 35
    ka_idiom_keys = {it["ka"] for it in KA_TO_EN_IDIOMS}
    for required in (
        "სული მოითქვა",
        "ენით დაკოდილი",
        "თვალი შეავლო",
        "გულთან ახლოს მიიტანა",
        "ხელი ჩაიქნია",
        "ფეხი აუწყო",
        "ყური დაუგდო",
        "თვალი დახუჭა",
        "ენა ჩაუვარდა",
        "თავბრუ დაეხვა",
        "გული გაუტყდა",
        "ფრთები შეესხა",
        "წყალს გაატანა",
        "ცამდე აიყვანა",
        "ქვა ქვაზე არ დატოვა",
        "ჭკუაზე არ იყო",
        "გული დასწყდა",
        "მხრები აიჩეჩა",
        "თავი გააქნია",
        "თვალი ვერ მოსწყვიტა",
        "გული გადაუშალა",
        "კბილი კბილს დააჭირა",
        "ცივი წყალი გადაასხა",
    ):
        assert required in ka_idiom_keys, f"Missing required idiom: {required}"

    for ka_name, en_name in (
        ("თბილისი", "Tbilisi"),
        ("მცხეთა", "Mtskheta"),
        ("სვანეთი", "Svaneti"),
        ("სვეტიცხოველი", "Svetitskhoveli"),
        ("ვაჟა-ფშაველა", "Vazha-Pshavela"),
        ("შოთა რუსთაველი", "Shota Rustaveli"),
        ("ვეფხისტყაოსანი", "The Knight in the Panther's Skin"),
        ("ილია ჭავჭავაძე", "Ilia Chavchavadze"),
        ("აკაკი წერეთელი", "Akaki Tsereteli"),
        ("გალაკტიონ ტაბიძე", "Galaktion Tabidze"),
        ("დავით აღმაშენებელი", "David the Builder"),
        ("თამარ მეფე", "Queen Tamar"),
        ("ერეკლე II", "Erekle II"),
    ):
        assert KA_CANONICAL_PROPER_NOUNS.get(ka_name) == en_name

    kb = get_en_knowledge_base()
    assert len(EN_LITERARY_KNOWLEDGE_BLOCKS) >= 5
    assert "თურმე" in kb and "Svetitskhoveli" in kb and "caught one's breath" in kb


def test_ka_to_en_live_baseline_traps_repaired_deterministically():
    # Live traps from #48 / #49 baseline
    src_1 = "ნინო დილაუთენია მიადგა მცხეთას, სული მოითქვა და სვეტიცხოველს თვალი შეავლო."
    bad_1 = "Nino Dilautenia reached Mtskheti, spoke her soul and filled her eye over Svetitskhovli."
    diag_1 = diagnose_english_translation(src_1, bad_1)
    assert diag_1["needs_repair"] is True
    fixed_1 = clean_ka_to_en_translation(src_1, bad_1)
    assert "Dilautenia" not in fixed_1
    assert "at dawn" in fixed_1
    assert "Mtskheta" in fixed_1
    assert "Svetitskhoveli" in fixed_1
    assert "caught her breath" in fixed_1
    assert "glanced over" in fixed_1

    src_2 = "ენით დაკოდილი მოგზაური წავიდა; მან ხელი ჩაიქნია და ვერ აუწყო ფეხი ახალ დროს."
    bad_2 = "The tongue-tied traveler left; he shook his hand and could not keep up."
    fixed_2 = clean_ka_to_en_translation(src_2, bad_2)
    assert "wounded by harsh words" in fixed_2
    assert "gave up" in fixed_2

    src_3 = "დავით აღმაშენებელი და ვეფხისტყაოსანი ქართული კულტურის სიმბოლოებია."
    bad_3 = "Davit Agmashenebeli and The Leopardskin are symbols of Georgian culture."
    fixed_3 = clean_ka_to_en_translation(src_3, bad_3)
    assert "David the Builder" in fixed_3
    assert "The Knight in the Panther's Skin" in fixed_3


def test_ka_to_en_particles_and_soviet_calques():
    src = "თურმე მეფეს ეს ტაძარი აუშენებია, განა არ იცოდი? ნეტავ თავიდანვე გვეთქვა."
    bad = "Turme the king built it in the frames of Gruzia, gana you didn't know? Netav we spoke for today's day."
    diag = diagnose_english_translation(src, bad)
    rules = {i["rule"] for i in diag["issues"]}
    assert "untranslated_ka_particle" in rules
    assert "soviet_english_calque" in rules

    cleaned = clean_ka_to_en_translation(src, bad)
    assert "turme" not in cleaned.lower()
    assert "gana" not in cleaned.lower()
    assert "netav" not in cleaned.lower()
    assert "Gruzia" not in cleaned
    assert "within" in cleaned
    assert "today" in cleaned


def test_score_english_fluency_metrics_and_gender_mismatch():
    src_female = "ნინომ დილაუთენია სული მოითქვა და ბებიას გაუღიმა."
    bad_gender = "Nino spoke his soul and smiled at Auntie. He walked inside."
    good_en = "At dawn, Nino caught her breath and smiled at Grandmother. She walked inside."

    bad_fl = score_english_fluency(src_female, bad_gender)
    good_fl = score_english_fluency(src_female, good_en)

    assert bad_fl["metrics"]["gender_mismatch_count"] >= 2
    assert bad_fl["metrics"]["idiom_calque_count"] >= 2
    assert bad_fl["score"] < 65
    assert good_fl["score"] >= 95
    assert good_fl["metrics"]["gender_mismatch_count"] == 0

    # Repetitive sentence starters penalty
    rep_en = "He walked down the road. He opened the gate. He entered the hall. He sat by the fire."
    rep_fl = score_english_fluency("", rep_en)
    assert rep_fl["metrics"]["repetitive_starter_count"] >= 2
    assert rep_fl["score"] < 100


def test_get_en_prompt_rules_source_aware_and_bounded():
    src = "ნინომ სული მოითქვა, სვეტიცხოველს თვალი შეავლო და თურმე ვეფხისტყაოსანი წაუკითხავს."
    rules = get_en_prompt_rules(source=src, domain="literary_narrative", max_chars=1800)
    assert len(rules) <= 1800
    assert "სული მოითქვა" in rules
    assert "Svetitskhoveli" in rules
    assert "The Knight in the Panther's Skin" in rules
    assert "თურმე" in rules


def test_training_engine_get_domain_prompt_blocks():
    ka_leadership = get_domain_prompt_blocks("ka", domain="leadership_ethics_essay", register="philosophical_essay", max_blocks=4, max_chars=900)
    assert ka_leadership and len(ka_leadership) <= 900
    assert ("მსახური" in ka_leadership or "უნდა" in ka_leadership or "ვინც" in ka_leadership)

    en_hist = get_domain_prompt_blocks("en", domain="historical_diplomatic", register="historical_diplomatic", max_blocks=4, max_chars=900)
    assert en_hist and len(en_hist) <= 900
    assert ("Tbilisi" in en_hist or "David the Builder" in en_hist or "თურმე" in en_hist)

    assert get_domain_prompt_blocks("xx") == ""


def test_active_pack_en_expanded_and_100_percent_green():
    pack = load_active_pack("en")
    cases = load_benchmark_cases("en")

    assert len(cases) >= 100, f"Expected >=100 EN benchmark cases, got {len(cases)}"
    assert len(pack["items"]) >= 110, f"Expected >=110 EN pack items, got {len(pack['items'])}"

    item_types = {it["type"] for it in pack["items"]}
    assert item_types == {"prompt_block", "qa_rule", "autofix", "glossary", "ocr_fix"}

    # Every single EN pack item must pass strict ReDoS & schema validation
    for it in pack["items"]:
        ok, err = validate_item(it, "en")
        assert ok, f"EN item {it.get('id')} failed validation: {err}"

    res = evaluate_pack(pack, cases)
    assert res["score"] == 100.0, f"EN pack score {res['score']} != 100.0 | failures={res['failures'][:3]}"
    assert res["passed"] == res["total"] == len(cases)
    assert res["qa_false_positives"] == 0


def test_active_pack_ka_expanded_and_100_percent_green_zero_regressions():
    pack = load_active_pack("ka")
    cases = load_benchmark_cases("ka")

    assert len(cases) >= 980, f"Expected >=980 KA benchmark cases, got {len(cases)}"
    assert pack["version"] >= 45

    pb_count = sum(1 for it in pack["items"] if it.get("type") == "prompt_block")
    assert pb_count <= PACK_LIMITS["max_prompt_blocks"]

    # Every newly trained 2026 item must pass strict validate_item with zero ReDoS warnings
    new_items = [it for it in pack["items"] if str(it.get("id", "")).startswith("ka-native-2026-")]
    assert len(new_items) >= 80
    for it in new_items:
        ok, err = validate_item(it, "ka")
        assert ok, f"KA 2026 item {it.get('id')} failed validation: {err}"

    res = evaluate_pack(pack, cases)
    assert res["score"] == 100.0, f"KA pack score {res['score']} != 100.0 | failures={res['failures'][:3]}"
    assert res["passed"] == res["total"] == len(cases)
    assert res["qa_false_positives"] == 0

    # Ensure zero interference on December clean literary Georgian prose
    clean_samples = [
        "ადამიანი, ვინც სხვებს ემსახურება, საკუთარი ბუნებიდან გამომდინარე ხდება ლიდერი.",
        "ის უნდა გაიზარდოს, მე კი უნდა გავქრე.",
        "მას ჰქონდა წვდომა ახალ ცოდნაზე და სახლი დატოვა.",
    ]
    for s in clean_samples:
        assert apply_pack(s, pack["items"], "translate") == s
        assert run_qa_rules(s, pack["items"]) == []


def test_owned_js_studio_mirrors_byte_identical():
    owned_js = [
        "english-linguistics.js",
        "georgian-linguistics.js",
        "chapter-context.js",
        "translation-phases.js",
    ]
    for fname in owned_js:
        src = (REPO_DIR / "static" / fname).read_bytes()
        dst = (REPO_DIR / "lovable-app" / "public" / "studio" / "static" / fname).read_bytes()
        assert src == dst, f"Studio mirror out of sync for {fname}"
