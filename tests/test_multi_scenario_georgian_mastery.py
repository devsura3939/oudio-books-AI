# -*- coding: utf-8 -*-
"""
TDD suite for Multi-Scenario Georgian Mastery & Bidirectional EN<->KA Intelligence:
1. Georgian vigesimal ordinal off-by-10 detector & deterministic auto-repair (31st..99th)
2. 1-word Georgian preamble stripper, compound magnitude drift & safe duplicate-word cleanup
3. Domain-aware polyseme polarity (Medical/Science, Historical/Diplomatic, Tech/Finance, Legal)
   + 9 source-aligned false-friend deterministic fixes
4. Colloquial English idioms -> natural Georgian + Bidirectional KA -> EN intelligence
"""
import pytest

from app.chapter_context import (
    build_chapter_context_brief,
    audit_chapter_cohesion,
    POLYSEME_LEXICON,
)
from app.translation_engine import (
    _strip_translation_wrappers,
    clean_georgian_morphology,
    diagnose_georgian_translation,
    repair_source_aligned_georgian,
    diagnose_english_translation,
    clean_ka_to_en_translation,
)
from app.text_integrity import translation_is_valid


# ---------------------------------------------------------------------------
# 1. Georgian Vigesimal Ordinal Off-by-10 Detector & Auto-Repair
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "en_src,wrong_ka,expected_ka",
    [
        ("On the seventy-fourth day of the voyage, they sighted land.", "მოგზაურობის სამოცდამეოთხე დღეს ხმელეთი გამოჩნდა.", "სამოცდამეთოთხმეტე"),
        ("He sat in the fifty-third row near the aisle.", "ის ორმოცდამესამე რიგში იჯდა.", "ორმოცდამეცამეტე"),
        ("In the ninety-second year of her life, she finished the memoir.", "სიცოცხლის ოთხმოცდამეორე წელს მან მემუარი დაასრულა.", "ოთხმოცდამეთორმეტე"),
        ("They entered the thirty-eighth chamber of the archive.", "ისინი არქივის ოცდამერვე დარბაზში შევიდნენ.", "ოცდამეთვრამეტე"),
        ("Her thirty-first birthday arrived in winter.", "მისი ოცდამეერთე დაბადების დღე ზამთარში დადგა.", "ოცდამეთერთმეტე"),
        ("Chapter 74th was archived in the vault.", "სამოცდამეოთხე თავი საცავში შეინახეს.", "სამოცდამეთოთხმეტე"),
        ("In the seventy-fourth section, the record ended.", "სამოცდამეოთხეში ჩანაწერი დასრულდა.", "სამოცდამეთოთხმეტეში"),
        ("The ninety-ninth bell tolled at dawn.", "ოთხმოცდამეცხრე ზარმა გარიჟრაჟზე დარეკა.", "ოთხმოცდამეცხრამეტე"),
    ],
)
def test_vigesimal_ordinal_off_by_10_detected_and_repaired(en_src, wrong_ka, expected_ka):
    diag = diagnose_georgian_translation(en_src, wrong_ka)
    rules = {i["rule"] for i in diag["issues"]}
    assert "vigesimal_ordinal_error" in rules, f"Expected vigesimal_ordinal_error for {en_src} / {wrong_ka}, got {rules}"
    assert diag["needs_repair"] is True

    repaired = repair_source_aligned_georgian(en_src, wrong_ka)
    assert expected_ka in repaired, f"Expected {expected_ka} in {repaired}"
    diag_after = diagnose_georgian_translation(en_src, repaired)
    assert "vigesimal_ordinal_error" not in {i["rule"] for i in diag_after["issues"]}


def test_vigesimal_ordinal_guard_skips_when_even_decade_also_in_source():
    src = "Between the sixty-fourth and seventy-fourth pages, the notes were missing."
    ka = "სამოცდამეოთხე და სამოცდამეთოთხმეტე გვერდებს შორის შენიშვნები აკლდა."
    diag = diagnose_georgian_translation(src, ka)
    assert "vigesimal_ordinal_error" not in {i["rule"] for i in diag["issues"]}
    assert repair_source_aligned_georgian(src, ka) == ka

    src_both_wrong = "From the sixty-fourth to the seventy-fourth hall."
    ka_even = "სამოცდამეოთხე დარბაზიდან დაიწყო."
    # Guard must NOT mutate სამოცდამეოთხე because sixty-fourth is genuinely present in source
    assert repair_source_aligned_georgian(src_both_wrong, ka_even) == ka_even


# ---------------------------------------------------------------------------
# 2. Preamble Stripper, Compound Magnitude Drift & Safe Duplicate-Word Cleanup
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("preamble", ["მზადაა:", "შედეგი:", "გასწორებული:", "პასუხი:"])
def test_one_word_georgian_preamble_stripped_and_rejected(preamble):
    src = "The lantern flickered in the damp corridor."
    dirty = f"{preamble} ფარანი ნესტიან დერეფანში აციმციმდა."

    stripped = _strip_translation_wrappers(dirty)
    assert stripped == "ფარანი ნესტიან დერეფანში აციმციმდა."

    assert translation_is_valid(src, dirty, "ka") is False
    diag = diagnose_georgian_translation(src, dirty)
    assert "markup_or_preamble_leak" in {i["rule"] for i in diag["issues"]}

    # Clean version passes
    assert translation_is_valid(src, stripped, "ka") is True
    assert "markup_or_preamble_leak" not in {i["rule"] for i in diagnose_georgian_translation(src, stripped)["issues"]}


def test_legitimate_source_header_not_falsely_rejected():
    src = "Result: The patient recovered fully."
    ka = "შედეგი: პაციენტი სრულად გამოჯანმრთელდა."
    assert translation_is_valid(src, ka, "ka") is True
    assert "markup_or_preamble_leak" not in {i["rule"] for i in diagnose_georgian_translation(src, ka)["issues"]}


@pytest.mark.parametrize(
    "src,bad_ka",
    [
        ("He worked at the bench for fifty-nine years.", "ის დაზგასთან ხუთი წელი მუშაობდა."),
        ("The archive held fifty-five ledgers.", "არქივში ხუთი დავთარი ინახებოდა."),
        ("Thirty-four lanterns hung along the wall.", "კედელზე სამი ფარანი ეკიდა."),
        ("Forty-two merchants signed the charter.", "ქარტიას ოთხმა ვაჭარმა მოაწერა ხელი."),
        ("Sixty-eight sailors boarded at dawn.", "გარიჟრაჟზე ექვსი მეზღვაური ავიდა."),
        ("Eighty-one manuscripts survived the fire.", "ხანძარს რვა ხელნაწერი გადაურჩა."),
        ("Ninety-seven coins lay inside the chest.", "სკივრში ცხრა მონეტა ეწყო."),
    ],
)
def test_number_magnitude_drift_catches_compound_decade_collapse(src, bad_ka):
    diag = diagnose_georgian_translation(src, bad_ka)
    assert "number_magnitude_drift" in {i["rule"] for i in diag["issues"]}


def test_number_magnitude_drift_guard_allows_real_single_digit_in_source():
    src = "He waited fifty-nine days and five hours."
    ka = "ის ორმოცდაცხრამეტი დღე და ხუთი საათი ელოდა."
    diag = diagnose_georgian_translation(src, ka)
    assert "number_magnitude_drift" not in {i["rule"] for i in diag["issues"]}


def test_safe_adjacent_duplicate_georgian_word_cleanup_preserves_valid_reduplications():
    # Accidental duplicates cleaned in both clean_georgian_morphology and repair_source_aligned_georgian
    assert clean_georgian_morphology("რიყის რიყის ქვები ბზინავდა.") == "რიყის ქვები ბზინავდა."
    assert repair_source_aligned_georgian(
        "The river stones gleamed.", "რიყის რიყის ქვები ბზინავდა."
    ) == "რიყის ქვები ბზინავდა."

    # Valid hyphenated reduplications, comma interjections & expressive reduplications strictly preserved
    preserved_cases = [
        "არა, არა, ეს შეუძლებელია!",
        "ნელ-ნელა მიუახლოვდა კარს.",
        "დიდი დიდი მადლობა დახმარებისთვის.",
        "ნელა ნელა გაიფანტა ნისლი.",
    ]
    for valid_ka in preserved_cases:
        assert clean_georgian_morphology(valid_ka) == valid_ka
        assert repair_source_aligned_georgian("Test sentence.", valid_ka) == valid_ka
        assert "adjacent_word_duplication" not in {
            i["rule"] for i in diagnose_georgian_translation("Test sentence.", valid_ka)["issues"]
        }


# ---------------------------------------------------------------------------
# 3. Domain-Aware Polyseme Polarity & 9 False-Friend Deterministic Fixes
# ---------------------------------------------------------------------------
def test_medical_science_domain_locks_polysemes_and_repairs_polarity():
    med_chapter = (
        "In the hospital clinic, the physician examined the patient's blood cell sample under the microscope. "
        "Each damaged vessel showed signs of constriction, while the bacterial culture revealed a resistant viral strain.\n\n"
        "After the phase II clinical trial stabilized her fever and common cold symptoms, "
        "the doctor signed the hospital discharge summary."
    )
    brief = build_chapter_context_brief(med_chapter, source_lang="en", target_lang="ka")
    assert brief["domain"] == "medical_science"
    pmap = {p["lemma"]: p["ka"] for p in brief["polysemes"]}
    assert pmap["cell"] == "უჯრედი"
    assert pmap["vessel"] == "სისხლძარღვი"
    assert pmap["culture"] == "კულტურა"
    assert pmap["strain"] == "შტამი"
    assert pmap["discharge"] == "გაწერა"
    assert pmap["cold"] == "გაციება"
    assert pmap["trial"] == "კლინიკური კვლევა"

    # Polarity repair: medical chapter MUST repair საკანი -> უჯრედი and ხომალდი -> სისხლძარღვი
    bad_med = "ექიმმა საკანში ცვლილება შენიშნა და დაზიანებული ხომალდები შეამოწმა."
    fixed_med = repair_source_aligned_georgian(
        "The doctor noticed a change in the cell and examined the damaged vessels.",
        bad_med,
        chapter_context=brief,
    )
    assert "უჯრედში" in fixed_med and "საკანში" not in fixed_med
    assert "სისხლძარღვები" in fixed_med and "ხომალდები" not in fixed_med

    # Cohesion auto-unify also repairs medical polarity drift
    cohesion = audit_chapter_cohesion(
        ["The doctor examined the blood cell and vessel under the microscope."],
        ["ექიმმა მიკროსკოპით შეამოწმა საკანი და ხომალდი."],
        chapter_brief=brief,
        auto_unify=True,
    )
    assert "უჯრედი" in cohesion["unified_paragraphs"][0]
    assert "სისხლძარღვი" in cohesion["unified_paragraphs"][0]


def test_historical_diplomatic_vs_courtroom_polarity_and_first_count_repair():
    hist_chapter = (
        "At the royal court, the ambassador presented the treaty to the king and his loyal subjects. "
        "Count Valmont arrived from his ancestral estate to advise the monarch before the imperial decree."
    )
    brief_hist = build_chapter_context_brief(hist_chapter, source_lang="en", target_lang="ka")
    assert brief_hist["domain"] == "historical_diplomatic"
    pmap_h = {p["lemma"]: p["ka"] for p in brief_hist["polysemes"]}
    assert pmap_h["court"] == "სამეფო კარი"
    assert pmap_h["subject"] == "ქვეშევრდომი"
    assert pmap_h["estate"] == "წოდება/მამული"
    assert pmap_h["count"] == "გრაფი"

    repaired_royal = repair_source_aligned_georgian(
        "The ambassador waited at court for the king.",
        "ელჩი სასამართლოში ელოდა მეფეს.",
        chapter_context=brief_hist,
    )
    assert "სამეფო კარზე" in repaired_royal and "სასამართლოში" not in repaired_royal

    # Legal courtroom: "first count" MUST fix "*პირველმა გრაფმა" -> "ბრალდების პირველი პუნქტი"
    legal_chapter = (
        "In the courtroom, the judge and jury heard the prosecutor read the indictment. "
        "The defendant pleaded not guilty on the first count of treason and the second count of conspiracy."
    )
    brief_leg = build_chapter_context_brief(legal_chapter, source_lang="en", target_lang="ka")
    assert brief_leg["domain"] == "legal_courtroom"
    pmap_l = {p["lemma"]: p["ka"] for p in brief_leg["polysemes"]}
    assert pmap_l["court"] == "სასამართლო"
    assert pmap_l["count"] == "ბრალდების პუნქტი"

    fixed_count = repair_source_aligned_georgian(
        "The jury deliberated on the first count of treason.",
        "ნაფიცმა მსაჯულებმა პირველმა გრაფმა განიხილეს.",
        chapter_context=brief_leg,
    )
    assert "ბრალდების პირველი პუნქტი" in fixed_count
    assert "გრაფ" not in fixed_count


def test_tech_finance_domain_locks_all_six_polysemes():
    fin_chapter = (
        "The quarterly earnings report showed strong operating margins and rising venture capital inflows. "
        "Company shares surged after the new semiconductor manufacturing plant expanded output, "
        "lifting shareholders' equity and pushing the exact revenue figure above two billion dollars."
    )
    brief = build_chapter_context_brief(fin_chapter, source_lang="en", target_lang="ka")
    assert brief["domain"] == "financial_nonfiction"
    pmap = {p["lemma"]: p["ka"] for p in brief["polysemes"]}
    assert pmap["capital"] == "კაპიტალი"
    assert pmap["figure"] == "რიცხვი"
    assert pmap["plant"] == "ქარხანა"
    assert pmap["equity"] == "კაპიტალი/წილი"
    assert pmap["shares"] == "აქციები"
    assert pmap["margin"] == "მარჟა"


@pytest.mark.parametrize(
    "src,bad_ka,expected_substr,forbidden_substr",
    [
        ("The fund raised two billion dollars.", "ფონდმა ორი ბილიონი დოლარი მოიზიდა.", "მილიარდი", "ბილიონ"),
        ("Over three decades, the valley transformed.", "სამი დეკადის განმავლობაში ხეობა შეიცვალა.", "ათწლეულის", "დეკად"),
        ("This bread contains no artificial preservatives.", "ეს პური ხელოვნურ პრეზერვატივებს არ შეიცავს.", "კონსერვანტებს", "პრეზერვატივ"),
        ("Her pale complexion betrayed her fatigue.", "მისმა ფერმკრთალმა კომპლექციამ დაღლილობა გასცა.", "სახის ფერმა", "კომპლექცი"),
        ("The actual cost exceeded the estimate.", "აქტუალური ხარჯი შეფასებას აღემატებოდა.", "რეალური", "აქტუალურ"),
        ("His accurate calculations saved the bridge.", "მისმა აკურატულმა გათვლებმა ხიდი გადაარჩინა.", "ზუსტმა", "აკურატულ"),
        ("We met at the morning meeting.", "დილის მიტინგზე შევხვდით.", "შეხვედრაზე", "მიტინგ"),
        ("The laboratory analyzed the clinical data.", "ლაბორატორიამ კლინიკური დატა გააანალიზა.", "მონაცემები", "დატა"),
        ("She read the article in a monthly magazine.", "მან სტატია ყოველთვიურ მაღაზიაში წაიკითხა.", "ჟურნალში", "მაღაზიაში"),
    ],
)
def test_nine_source_aligned_false_friend_repairs(src, bad_ka, expected_substr, forbidden_substr):
    fixed = repair_source_aligned_georgian(src, bad_ka)
    assert expected_substr in fixed
    assert forbidden_substr not in fixed


def test_magazine_false_friend_guard_preserves_shop_when_shop_in_source():
    src = "She bought a magazine at the corner shop."
    ka = "მან ჟურნალი კუთხის მაღაზიაში იყიდა."
    assert repair_source_aligned_georgian(src, ka) == ka


# ---------------------------------------------------------------------------
# 4. Colloquial English Idioms -> Natural Georgian + Bidirectional KA -> EN
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "src,calque_ka,expected_ka",
    [
        ("The exam was a piece of cake.", "გამოცდა ნამცხვრის ნაჭერი იყო.", "უმარტივესი საქმე"),
        ("He decided to bite the bullet and confess.", "მან გადაწყვიტა, ტყვიას უკბინა და ეღიარებინა.", "კბილი კბილს დააჭირა და გაბედა"),
        ("At the last moment, he got cold feet.", "ბოლო წუთს მას ცივი ფეხები დაემართა.", "ბოლო წუთს შეშინდა"),
        ("You hit the nail on the head.", "შენ ლურსმანს თავში დაარტყა.", "ზუსტად მიზანში მოარტყა"),
        ("Stop pulling my leg!", "შეწყვიტე, ფეხს მიქაჩავს!", "ეხუმრება"),
        ("Don't spill the beans before the party.", "წვეულებამდე ლობიო დაღვარა არ გაბედო.", "საიდუმლო გასცა"),
        ("She felt a bit under the weather today.", "დღეს თავს ცოტა ამინდის ქვეშ გრძნობდა.", "შეუძლოდ"),
        ("We are finally on the same page.", "ბოლოს და ბოლოს იმავე გვერდზე ვართ.", "ერთ აზრზე"),
        ("That repair cost an arm and a leg.", "იმ შეკეთებამ ხელი და ფეხი დაჯდა.", "ცეცხლის ფასი"),
        ("Let's call it a day.", "მოდი, ამას დღე დავარქვათ.", "დღეისთვის დავამთავროთ"),
        ("Speak of the devil, here comes George!", "ეშმაკზე ლაპარაკი, აი გიორგიც მოდის!", "ძაღლი ახსენე და ჯოხი ხელში დაიჭირეო"),
        ("Break a leg tonight on stage!", "ფეხი მოიტეხე ამაღამ სცენაზე!", "წარმატებებს გისურვებ"),
        ("Fair enough, I agree with your plan.", "საკმარისად სამართლიანი, ვეთანხმები შენს გეგმას.", "კარგი, მართალია"),
        ("Beats me why he left so early.", "მცემს, რატომ წავიდა ასე ადრე.", "აზრზე არა ვარ"),
    ],
)
def test_colloquial_idiom_calques_diagnosed_and_repaired(src, calque_ka, expected_ka):
    diag = diagnose_georgian_translation(src, calque_ka)
    assert "colloquial_idiom_calque" in {i["rule"] for i in diag["issues"]}
    fixed = repair_source_aligned_georgian(src, calque_ka)
    assert expected_ka in fixed


def test_colloquial_idiom_literal_guard_does_not_mangle_real_book_page():
    src = "Both footnotes appear on the same page of the printed book."
    ka = "ორივე სქოლიო ნაბეჭდი წიგნის იმავე გვერდზეა."
    assert "colloquial_idiom_calque" not in {i["rule"] for i in diagnose_georgian_translation(src, ka)["issues"]}
    assert repair_source_aligned_georgian(src, ka) == ka


def test_ka_to_en_context_diagnostics_and_deterministic_cleanup():
    ka_src = (
        "თურმე ვაჟა-ფშაველა თბილისიდან მცხეთაში, სვეტიცხოველში გაემგზავრა, "
        "ხომ იცოდი, რომ შემდეგ სვანეთშიც წავიდა და საქართველოზე წერდა?"
    )
    brief = build_chapter_context_brief(ka_src, source_lang="ka", target_lang="en")
    assert brief["evidential_cues"] is True
    canon = dict(brief["ka_canonical_names"])
    assert canon["თბილისი"] == "Tbilisi"
    assert canon["მცხეთა"] == "Mtskheta"
    assert canon["სვანეთი"] == "Svaneti"
    assert canon["სვეტიცხოველი"] == "Svetitskhoveli"
    assert canon["ვაჟა-ფშაველა"] == "Vazha-Pshavela"
    assert "Canonical Names:" in brief["brief_text"]

    broken_en = (
        "Here is the English translation: Turme Vaja-Pshavela traveled from Tbilissi to Mcheta "
        "and Svetickhoveli, ხომ you knew that for today's day he visited Svanetia on the territory of Gruzia "
        "and carried out a meeting at the given moment."
    )
    diag = diagnose_english_translation(ka_src, broken_en)
    rules = {i["rule"] for i in diag["issues"]}
    assert "markup_or_preamble_leak" in rules
    assert "georgian_script_leak" in rules
    assert "untranslated_ka_particle" in rules
    assert "georgian_name_transliteration" in rules
    assert "soviet_english_calque" in rules
    assert diag["needs_repair"] is True

    cleaned = clean_ka_to_en_translation(ka_src, broken_en)
    assert "Here is the English translation:" not in cleaned
    assert "Apparently" in cleaned
    assert "Vazha-Pshavela" in cleaned
    assert "Tbilisi" in cleaned and "Tbilissi" not in cleaned
    assert "Mtskheta" in cleaned and "Mcheta" not in cleaned
    assert "Svetitskhoveli" in cleaned and "Svetickhoveli" not in cleaned
    assert "Svaneti" in cleaned and "Svanetia" not in cleaned
    assert "Georgia" in cleaned and "Gruzia" not in cleaned
    assert "ხომ" not in cleaned
    assert "for today's day" not in cleaned
    assert "at the given moment" not in cleaned
    assert "held a meeting" in cleaned

    diag_after = diagnose_english_translation(ka_src, cleaned)
    assert diag_after["needs_repair"] is False
    assert diag_after["score"] == 100


# ---------------------------------------------------------------------------
# 5. Phase 2 Live 5-Scenario Audit Regression Tests (P0-1..P0-6, P1-1..P1-4, P2-1..P2-2)
# ---------------------------------------------------------------------------
def test_p0_1_nllb_corrupt_pseudo_ordinals_detected_and_repaired():
    src = "Records covered the thirty-eighth, fifty-third, seventy-fourth, and ninety-second years."
    nllb_bad = "ჩანაწერები მოიცავდა ოცდამეცმეტე, თხუთმეტი, შვიდმოცდაოთხმეტე და ცხრამეორე წლებს."
    diag = diagnose_georgian_translation(src, nllb_bad)
    assert "vigesimal_ordinal_error" in {i["rule"] for i in diag["issues"]}

    fixed = repair_source_aligned_georgian(src, nllb_bad)
    assert "ოცდამეთვრამეტე" in fixed
    assert "ორმოცდამეცამეტე" in fixed
    assert "სამოცდამეთოთხმეტე" in fixed
    assert "ოთხმოცდამეთორმეტე" in fixed


def test_p0_2_medical_vessel_gemi_churcheli_and_winter_cold_repaired():
    med = (
        "Chapter 4: Inside the Vessel Wall.\n\n"
        "In cardiology clinic, the patient was fighting a stubborn winter cold with fever and took 50 mg aspirin. "
        "The coronary vessel wall can spasm when a narrow vessel develops a benign lesion."
    )
    brief = build_chapter_context_brief(med, source_lang="en", target_lang="ka")
    assert brief["domain"] == "medical_science"
    pmap = {p["lemma"]: p["ka"] for p in brief["polysemes"]}
    assert pmap["vessel"] == "სისხლძარღვი"
    assert pmap["cold"] == "გაციება"

    fixed_v = repair_source_aligned_georgian(
        "The coronary vessel narrowed while the narrow vessel went into spasm.",
        "კორონარული გემის კედელი შევიწროვდა, ხოლო ვიწრო ჭურჭელი სპაზმში ჩავარდა.",
        chapter_context=brief,
    )
    assert "სისხლძარღვის" in fixed_v and "გემის" not in fixed_v
    assert "სისხლძარღვი" in fixed_v and "ჭურჭელი" not in fixed_v

    fixed_c = repair_source_aligned_georgian(
        "She was fighting a stubborn winter cold.",
        "ის ებრძოდა ზამთრის ჯიუტ სიცივეს.",
        chapter_context=brief,
    )
    assert "გაციებას" in fixed_c and "სიცივეს" not in fixed_c

    # P2-2: complexion + color tautology
    fixed_comp = repair_source_aligned_georgian(
        "Warm color returned to her complexion.",
        "თბილი ფერი დაუბრუნდა მის ფერს.",
        chapter_context=brief,
    )
    assert "მის სახეს" in fixed_comp and "მის ფერს" not in fixed_comp


def test_p0_3_historical_diplomatic_subject_and_merchant_estate_repaired():
    hist = (
        "The Persian shah and vizier sent an envoy with an imperial dispatch to the court. "
        "Every subject of the realm paid tribute, including the military aristocracy, the provincial clergy, and the merchant estate."
    )
    brief = build_chapter_context_brief(hist, source_lang="en", target_lang="ka")
    assert brief["domain"] == "historical_diplomatic"
    # P2-1: Persian / Boston must NOT be extracted as character names
    char_names = {c["name"] for c in brief["characters"]}
    assert "Persian" not in char_names

    fixed = repair_source_aligned_georgian(
        "Every subject of the realm respected the merchant estate.",
        "სამეფოს ყოველი სუბიექტი პატივს სცემდა სავაჭრო საკუთრებას.",
        chapter_context=brief,
    )
    assert "ქვეშევრდომი" in fixed and "სუბიექტი" not in fixed
    assert "ვაჭართა წოდებას" in fixed and "სავაჭრო საკუთრებას" not in fixed


def test_p0_4_and_p1_3_live_google_nllb_dialogue_idioms_and_vocative():
    live_cases = [
        ("Cold Feet in Boston", "ცივი ფეხები ბოსტონში", "ბოლო წუთს დაფრთხობა"),
        ("Speak of the devil!", "ელაპარაკე ეშმაკს!", "ძაღლი ახსენე და ჯოხი ხელში დაიჭირეო"),
        ("If you don't bite the bullet now, we lose.", "თუ ახლა ტყვიას არ დაკბენ, წავაგებთ.", "გამბედაობას არ მოიკრებ"),
        ("That server costs an arm and a leg.", "ის სერვერი ხელ-ფეხი ჯდება.", "ცეცხლის ფასი"),
        ("I felt under the weather yesterday.", "გუშინ ამინდში ვგრძნობ თავს.", "შეუძლოდ ვგრძნობ თავს"),
        ("You're pulling my leg!", "ფეხს მიჭერ!", "მეხუმრები"),
        ("You hit the nail on the head.", "ლურსმანი დაარტყა თავზე.", "ზუსტად მიზანში მოარტყა"),
        ("Don't spill the beans to Davis.", "ლობიო დაასხი დევისს არ გაბედო.", "საიდუმლო გასცე"),
        ("Beats me.", "მცემეს.", "აზრზე არა ვარ"),
        ("We must be on the same page.", "უნდა ვიყოთ ერთსა და იმავე გვერდზე.", "ერთ აზრზე"),
        ("Fair enough.", "საკმაოდ სამართლიანია.", "კარგი, მართალია"),
        ("Deal.", "გარიგება.", "შევთანხმდით."),
        ("Mr. Davis, please come in.", "— მისტერ დევისი, გთხოვ შემოდი.", "მისტერ დევის,"),
    ]
    for src, bad_ka, expected in live_cases:
        fixed = repair_source_aligned_georgian(src, bad_ka)
        assert expected in fixed, f"Expected {expected!r} in {fixed!r} for {src!r}"

    # P2-1: Boston not extracted as a character
    brief_e = build_chapter_context_brief("Cold Feet in Boston. In Boston we met at Boston Harbor.", source_lang="en", target_lang="ka")
    assert "Boston" not in {c["name"] for c in brief_e["characters"]}


def test_p0_5_nllb_preserves_year_ranges_and_splits_every_sentence():
    from app.nllb_translator import sanitize_text_for_nllb, _split_for_nllb

    san = sanitize_text_for_nllb("1918–1921 წლებში „ეს დღეები“ — დიდი ამბავი იყო.")
    assert "1918-1921" in san
    assert "1918, 1921" not in san

    para = (
        "1918–1921 წლებში თბილისში ბევრი რამ შეიცვალა. "
        "ხალხი თავისუფლებაზე ოცნებობდა. "
        "„ეს დღეები არასოდეს დაგავიწყდეს, შვილო“, — უთხრა ბებიამ."
    )
    segs = _split_for_nllb(para)
    assert len(segs) == 3, f"Expected 3 individual sentences so NLLB never drops sentence 3, got {len(segs)}: {segs}"


def test_p0_6_and_p1_2_finance_scale_figure_and_comma_grouped_numbers():
    fin = (
        "Our quarterly balance sheet remained solid while the business reached commercial scale. "
        "The actual figure for net recurring revenue reached 3,000 enterprise accounts across the global market."
    )
    brief = build_chapter_context_brief(fin, source_lang="en", target_lang="ka")
    pmap = {p["lemma"]: p["ka"] for p in brief["polysemes"]}
    assert pmap["scale"] == "მასშტაბი"
    assert pmap["figure"] == "რიცხვი"

    # P0-6: Kona2 *ფიგურა -> მაჩვენებელი
    fixed_fig = repair_source_aligned_georgian(
        "The actual figure for net recurring revenue rose.",
        "წმინდა შემოსავლის ფაქტობრივი ფიგურა გაიზარდა.",
        chapter_context=brief,
    )
    assert "მაჩვენებელი" in fixed_fig and "ფიგურა" not in fixed_fig

    # P1-2: 3,000 -> 3000 must NOT produce false-positive missing_number: "000"
    diag = diagnose_georgian_translation(
        "We signed 3,000 enterprise clients in 2025.",
        "2025 წელს 3000 კორპორაციულ კლიენტთან გავაფორმეთ ხელშეკრულება.",
    )
    assert "missing_number" not in {i["rule"] for i in diag["issues"]}


def test_p1_1_ka_to_en_mtskheti_idioms_kinship_and_omission():
    ka_src = (
        "მცხეთის გზაზე ნინომ სული მოითქვა. "
        "ბებიამ უთხრა, რომ ენით დაკოდილი ადამიანი ძნელად იკურნება. "
        "ეს სიტყვები ნინომ მთელი სიცოცხლე გულთან ახლოს მიიტანა."
    )
    bad_en = "On the road to Mtskheti, Nino spoke her soul. Auntie told her that a person whose tongue was gagged heals slowly."
    diag = diagnose_english_translation(ka_src, bad_en)
    rules = {i["rule"] for i in diag["issues"]}
    assert "georgian_name_transliteration" in rules
    assert "ka_to_en_idiom_calque" in rules
    assert "sentence_omission" in rules

    cleaned = clean_ka_to_en_translation(ka_src, bad_en)
    assert "Mtskheta" in cleaned and "Mtskheti" not in cleaned
    assert "caught her breath" in cleaned and "spoke her soul" not in cleaned
    assert "Grandmother" in cleaned and "Auntie" not in cleaned
    assert "wounded by harsh words" in cleaned and "tongue was gagged" not in cleaned


def test_p1_4_live_ka_and_en_tts_verbalization_fixes():
    from app.georgian_phonetics import verbalize_georgian_for_tts, prepare_ka_tts_utterance
    from app.tts_engine import prepare_en_tts_utterance

    v_usd = prepare_ka_tts_utterance(verbalize_georgian_for_tts("$4.2 მილიარდი"))
    assert "$" not in v_usd and "ოთხი მთელი ორი მილიარდი დოლარი" in v_usd

    v_pct_mde = prepare_ka_tts_utterance(verbalize_georgian_for_tts("37,5%-მდე"))
    assert "%" not in v_pct_mde and "," not in v_pct_mde and "ოცდაჩვიდმეტი მთელი ხუთ პროცენტამდე" in v_pct_mde

    v_pct = prepare_ka_tts_utterance(verbalize_georgian_for_tts("37.5%"))
    assert "%" not in v_pct and "." not in v_pct and "ოცდაჩვიდმეტი მთელი ხუთი პროცენტი" in v_pct

    v_temp = prepare_ka_tts_utterance(verbalize_georgian_for_tts("37,8°C"))
    assert "°" not in v_temp and "ოცდაჩვიდმეტი მთელი რვა გრადუსი ცელსიუსით" in v_temp

    v_bp = prepare_ka_tts_utterance(verbalize_georgian_for_tts("წნევა 120/80"))
    assert "/" not in v_bp and "ას ოცი ოთხმოცზე" in v_bp

    v_b2b = prepare_ka_tts_utterance(verbalize_georgian_for_tts("B2B გაყიდვები"))
    assert "B" not in v_b2b and "2" not in v_b2b and "ბი ორი ბი" in v_b2b

    v_yr = prepare_ka_tts_utterance(verbalize_georgian_for_tts("1918–1921 წლებში"))
    assert "წლამდე წლებში" not in v_yr and "წლამდე" in v_yr

    v_mg = prepare_ka_tts_utterance(verbalize_georgian_for_tts("50 მგ ასპირინი"))
    assert "ორმოცდაათი მილიგრამი" in v_mg

    en_tts = prepare_en_tts_utterance("Her fever reached 37.8°C, e.g. mild influenza.")
    assert "37.8 degrees Celsius" in en_tts
    assert "for example," in en_tts

