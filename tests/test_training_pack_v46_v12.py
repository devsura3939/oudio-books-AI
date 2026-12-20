# -*- coding: utf-8 -*-
"""
Iteration-2 Verification Suite:
1. Active Pack KA v46 (1,060+ benchmark cases, 100.0% pass, 0 regressions, 0 ReDoS, 0 QA FPs, <=60 prompt blocks)
2. Active Pack EN v12 (175+ benchmark cases, 100.0% pass, 0 regressions, 0 ReDoS, 0 QA FPs, zero Queen Tamar in prompt_blocks)
3. KA -> EN Precision Upgrades in app/english_linguistics.py:
   - Sentence-level female/male pro-drop gender detection & repair (including multi-sentence mixed chunks,
     while strictly skipping any single sentence mentioning both a female and a male actor)
   - სული მოითქვა -> calm down / calmed down / to calm down -> caught her/his breath / to catch her/his breath
   - ნეტავ + 1pl optative (გვეთქვა / გვცოდნოდა / გვექნა) person-flip repair
   - KA_PARONYM_LOCKS dictionary export + კედარი/მეფე/ტყვე/მთავარი/ბრალი/მსახური/წყალი coverage & repair
4. Studio mirror byte-identical parity for all 4 owned JS files.
"""
from pathlib import Path

from app.english_linguistics import (
    KA_PARONYM_LOCKS,
    clean_ka_to_en_translation,
    diagnose_english_translation,
    get_en_prompt_rules,
    score_english_fluency,
)
from app.training_engine import (
    PACK_LIMITS,
    apply_pack,
    evaluate_pack,
    load_active_pack,
    load_benchmark_cases,
    run_qa_rules,
    validate_item,
)

REPO_DIR = Path(__file__).resolve().parent.parent


def test_ka_paronym_locks_complete_and_exported():
    required_lemmas = ("კედარი", "მეფე", "ტყვე", "მთავარი", "ბრალი", "მსახური", "წყალი")
    for lemma in required_lemmas:
        assert lemma in KA_PARONYM_LOCKS, f"Missing paronym lock for {lemma}"
        entry = KA_PARONYM_LOCKS[lemma]
        assert entry.get("forms") and entry.get("meaning") and entry.get("hint")

    # Source-triggered prompt rules include paronym locks only for terms in source
    rules_cedar = get_en_prompt_rules("უძველესი კედრის ჩრდილში მგზავრი ისვენებდა.", max_chars=2400)
    assert "cedar" in rules_cedar.lower()

    # Deterministic paronym repairs
    src_mefe = "თურმე ეს ტაძარი მეფეს აუშენებია."
    bad_mefe = "Apparently Queen Tamar had built this cathedral."
    diag_mefe = diagnose_english_translation(src_mefe, bad_mefe)
    assert any(i["rule"] == "ka_paronym_drift" for i in diag_mefe["issues"])
    fixed_mefe = clean_ka_to_en_translation(src_mefe, bad_mefe)
    assert "Queen Tamar" not in fixed_mefe
    assert "the king" in fixed_mefe.lower()

    # When თამარ IS genuinely in source, Queen Tamar must NOT be stripped
    src_tamar = "თამარ მეფეს ეს ტაძარი აუშენებია."
    ok_tamar = "Evidently, Queen Tamar had built this cathedral."
    assert "Queen Tamar" in clean_ka_to_en_translation(src_tamar, ok_tamar)

    # კედრის (cedar) vs fortress walls
    src_cedar = "უძველესი კედრის ჩრდილში ნინომ დაისვენა."
    bad_cedar = "In the shade of the oldest fortress walls, Nino rested."
    diag_cedar = diagnose_english_translation(src_cedar, bad_cedar)
    assert any(i["rule"] == "ka_paronym_drift" for i in diag_cedar["issues"])
    fixed_cedar = clean_ka_to_en_translation(src_cedar, bad_cedar)
    assert "fortress wall" not in fixed_cedar.lower()
    assert "cedar" in fixed_cedar.lower()


def test_sentence_level_gender_prodrop_and_mixed_actor_guard():
    # Live KA_EN_1 scenario: Sentence 1 centers on female Nino; Sentence 2 mentions male king!
    src = (
        "ნინო დილაუთენია მიადგა მცხეთას, სული მოითქვა და ბებიას მოყოლილი ამბავი გაახსენდა. "
        "თურმე ეს ტაძარი მეფეს აუშენებია."
    )
    bad = (
        "Nino, at dawn, arrived in Mtskheta, calmed down, and he remembered the story his grandmother had told him. "
        "Apparently the king had built this cathedral."
    )

    fl_before = score_english_fluency(src, bad)
    assert fl_before["metrics"]["gender_mismatch_count"] >= 3
    assert fl_before["metrics"]["idiom_calque_count"] >= 1
    assert fl_before["score"] < 75

    fixed = clean_ka_to_en_translation(src, bad)
    assert "caught her breath" in fixed
    assert "she remembered" in fixed
    assert "her grandmother" in fixed
    assert "told her" in fixed
    assert "calmed down" not in fixed.lower()
    assert "the king had built this cathedral" in fixed

    fl_after = score_english_fluency(src, fixed)
    assert fl_after["metrics"]["gender_mismatch_count"] == 0
    assert fl_after["metrics"]["idiom_calque_count"] == 0
    assert fl_after["score"] >= 95

    # Mixed single sentence guard: sentence mentions BOTH female (Nino) and male (king) -> MUST NOT touch 'his'!
    src_mixed = "ნინომ მეფეს შეხედა და მის სიტყვებს ყური დაუგდო."
    good_mixed = "Nino looked at the king and listened closely to his words."
    assert score_english_fluency(src_mixed, good_mixed)["metrics"]["gender_mismatch_count"] == 0
    assert clean_ka_to_en_translation(src_mixed, good_mixed) == good_mixed


def test_suli_moitqva_calm_down_and_netav_1pl_optative_repairs():
    # სული მოითქვა -> to calm down / calmed down -> to catch her/his breath / caught her/his breath
    src_inf = "ნინო წამით შეჩერდა, რათა სული მოეთქვა."
    bad_inf = "Nino paused for a moment to calm down."
    fixed_inf = clean_ka_to_en_translation(src_inf, bad_inf)
    assert "to catch her breath" in fixed_inf

    src_male = "გიორგიმ მწვერვალზე სული მოითქვა."
    bad_male = "Giorgi calmed down on the summit."
    fixed_male = clean_ka_to_en_translation(src_male, bad_male)
    assert "caught his breath" in fixed_male

    # Guard: if source literally says დამშვიდდა (calmed down), do NOT rewrite
    src_real_calm = "ნინო მალევე დამშვიდდა."
    real_calm = "Nino soon calmed down."
    assert clean_ka_to_en_translation(src_real_calm, real_calm) == real_calm

    # ნეტავ + 1pl optative person-flip repairs (KA_EN_2)
    src_opt1 = "ნეტავ თავიდანვე გვეთქვა სიმართლე."
    bad_opt1 = "You would have told us the truth from the beginning."
    fixed_opt1 = clean_ka_to_en_translation(src_opt1, bad_opt1)
    assert fixed_opt1.startswith("If only we had told them")

    src_opt2 = "ნეტავ ადრევე გვცოდნოდა ეს ამბავი."
    bad_opt2 = "You would have known us earlier about this story."
    fixed_opt2 = clean_ka_to_en_translation(src_opt2, bad_opt2)
    assert fixed_opt2.startswith("If only we had known")

    src_opt3 = "ნეტავ სხვანაირად გვექნა."
    bad_opt3 = "You would have done it for us differently."
    fixed_opt3 = clean_ka_to_en_translation(src_opt3, bad_opt3)
    assert fixed_opt3.startswith("If only we had done")


def test_active_pack_ka_v46_100_percent_and_limits():
    pack = load_active_pack("ka")
    cases = load_benchmark_cases("ka")

    assert pack["version"] >= 46
    assert len(cases) >= 1060, f"Expected >= 1,060 KA cases, got {len(cases)}"

    pb_count = sum(1 for it in pack["items"] if it.get("type") == "prompt_block")
    assert pb_count <= PACK_LIMITS["max_prompt_blocks"] == 60

    iter2_items = [it for it in pack["items"] if str(it.get("id", "")).startswith("ka-iter2-")]
    assert len(iter2_items) >= 40
    for it in iter2_items:
        ok, err = validate_item(it, "ka")
        assert ok, f"KA iter2 item {it['id']} failed validation: {err}"

    res = evaluate_pack(pack, cases)
    assert res["score"] == 100.0, f"KA v46 score {res['score']} != 100.0 | failures={res['failures'][:3]}"
    assert res["passed"] == res["total"] == len(cases)
    assert res["qa_false_positives"] == 0

    # Spot-check real Iteration-2 transformations
    assert apply_pack("წერილი დაწერილ იქნა ღამით.", pack["items"], "translate") == "წერილი დაიწერა ღამით."
    assert apply_pack("თუმცა წვიმდა, მაგრამ წავედით.", pack["items"], "translate") == "თუმცა წვიმდა, წავედით."
    assert apply_pack("ადამიანი, რომელიც უსმენს, სწავლობს.", pack["items"], "translate") == "ადამიანი, ვინც უსმენს, სწავლობს."
    assert apply_pack("მას ორი შვილი აქვს.", pack["items"], "translate") == "მას ორი შვილი ჰყავს."
    assert apply_pack("მას სურდა, რომ სასულიერო პირად გამხდარიყო.", pack["items"], "translate") == "მას სურდა, რომ სასულიერო პირი გამხდარიყო."
    assert apply_pack("გადასცით მას ეს წერილი.", pack["items"], "translate") == "გადაეცით მას ეს წერილი."
    assert apply_pack("ეს არის მცდელობა ახსნას არსი.", pack["items"], "translate") == "ეს ცდილობს ახსნას არსი."
    assert run_qa_rules("მას ორი შვილი ჰყავს და სახლი აქვს.", pack["items"]) == []


def test_active_pack_en_v12_100_percent_and_no_queen_tamar_prompt_leak():
    pack = load_active_pack("en")
    cases = load_benchmark_cases("en")

    assert pack["version"] >= 12
    assert len(cases) >= 175, f"Expected >= 175 EN cases, got {len(cases)}"

    for it in pack["items"]:
        ok, err = validate_item(it, "en")
        assert ok, f"EN v12 item {it.get('id')} failed validation: {err}"
        if it.get("type") == "prompt_block":
            txt = str(it.get("text") or it.get("replacement") or "")
            assert "Queen Tamar" not in txt, f"Prompt block {it.get('id')} leaks unrelated 'Queen Tamar' example!"

    res = evaluate_pack(pack, cases)
    assert res["score"] == 100.0, f"EN v12 score {res['score']} != 100.0 | failures={res['failures'][:3]}"
    assert res["passed"] == res["total"] == len(cases)
    assert res["qa_false_positives"] == 0


def test_ka_en_1_four_sentence_cross_sentence_and_matrix_clause_prodrop_carryover():
    """Exact live KA_EN_1 4-sentence raw Google MT regression test."""
    src = (
        "ნინო დილაუთენია მიადგა მცხეთას და სვეტიცხოვლის ეზოში შედგა. "
        "გრძელი გზით დაღლილმა წამით სული მოითქვა, ძველ ქვის კედლებს თვალი შეავლო და ბებიის მოყოლილი ამბავი გაახსენდა. "
        "ბებია ხშირად ეუბნებოდა, რომ თურმე ეს წმინდა ტაძარი მეფეს აუშენებია უძველესი კედრის ადგილას. "
        "ნინომ ბებიის სიტყვები გულთან ახლოს მიიტანა; იგი ჩუმად იდგა და ხეობას გადაჰყურებდა."
    )
    raw_google_mixed_her = (
        "Nino, at dawn, arrived in Mtskheta and stood in the courtyard of Svetitskhoveli. "
        "Tired of the long journey, he took a moment to catch her breath, looked at the old stone walls and remembered his grandmother's story. "
        "His grandmother often told him that the king had built this holy temple on the site of an ancient cedar. "
        "Nino took her grandmother's words to heart; She stood silently looking out over the valley."
    )

    # 1. Fluency scorer must detect ALL 4 mismatched pronouns across S2 (he, his) and S3 matrix (His, him)
    fl_before = score_english_fluency(src, raw_google_mixed_her)
    assert fl_before["metrics"]["gender_mismatch_count"] == 4
    assert fl_before["score"] < 80

    # 2. Cleaner must fix S2 (even with 'her' already in 'catch her breath'), S3 matrix before ' that ', and '; She ' -> '; she '
    cleaned = clean_ka_to_en_translation(src, raw_google_mixed_her)
    assert "she took a moment to catch her breath" in cleaned
    assert "remembered her grandmother's story" in cleaned
    assert "Her grandmother often told her that the king had built this holy temple" in cleaned
    assert "; she stood silently" in cleaned
    assert "; She " not in cleaned
    assert "His grandmother" not in cleaned
    assert "told him" not in cleaned

    fl_after = score_english_fluency(src, cleaned)
    assert fl_after["metrics"]["gender_mismatch_count"] == 0
    assert fl_after["score"] == 100

    # 3. Also verify symmetric male carryover & matrix-clause repair
    src_male = (
        "გიორგი დილაუთენია მიადგა თბილისს. "
        "გრძელი გზით დაღლილმა წამით შეისვენა და პაპის წერილი წაიკითხა. "
        "პაპა ხშირად ეუბნებოდა, რომ დედოფალმა ეს ციხე დაიცვა."
    )
    bad_male = (
        "Giorgi, at dawn, arrived in Tbilisi. "
        "Tired from the long road, she rested a moment and read her grandfather's letter. "
        "Her grandfather often told her that the queen had defended this fortress."
    )
    assert score_english_fluency(src_male, bad_male)["metrics"]["gender_mismatch_count"] == 4
    fixed_male = clean_ka_to_en_translation(src_male, bad_male)
    assert "he rested a moment and read his grandfather's letter" in fixed_male
    assert "His grandfather often told him that the queen had defended this fortress" in fixed_male
    assert score_english_fluency(src_male, fixed_male)["metrics"]["gender_mismatch_count"] == 0

    # 4. Strict single-clause mixed-actor guard: must NEVER touch 'his' in 'Nino looked at the king and listened to his words.'
    src_mixed_same = "ნინომ მეფეს შეხედა და მის სიტყვებს ყური დაუგდო."
    good_mixed_same = "Nino looked at the king and listened to his words."
    assert score_english_fluency(src_mixed_same, good_mixed_same)["metrics"]["gender_mismatch_count"] == 0
    assert clean_ka_to_en_translation(src_mixed_same, good_mixed_same) == good_mixed_same


def test_all_four_owned_js_studio_mirrors_byte_identical():
    for fname in ("app.js", "translation-machine.js", "georgian-linguistics.js", "english-linguistics.js"):
        src = (REPO_DIR / "static" / fname).read_bytes()
        dst = (REPO_DIR / "lovable-app" / "public" / "studio" / "static" / fname).read_bytes()
        assert src == dst, f"Studio mirror mismatch for {fname}"
