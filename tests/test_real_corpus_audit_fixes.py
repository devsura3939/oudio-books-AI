# -*- coding: utf-8 -*-
"""
Empirical regression suite derived directly from auditing real books in the admin
library (Hermann Hesse's The Journey to the East, Peter Thiel's Zero to One,
and Kurt Vonnegut's The Sirens of Titan) across English OCR, PDF reflow,
Georgian translation QA & morphology, transcription, and EN/KA TTS narration.
"""
import pytest

from app.english_linguistics import (
    clean_english_ocr,
    repair_english_contractions,
    rescue_corrupted_english_ocr,
)
from app.text_integrity import (
    polish_georgian_literary_syntax,
    reflow_narrative_paragraphs,
    translation_is_valid,
    vision_prompt,
)
from app.translation_engine import (
    _format_glossary_prompt_hint,
    clean_georgian_morphology,
    diagnose_georgian_translation,
    extract_book_glossary_hint,
    repair_source_aligned_georgian,
    translate_text,
)
from app.transcription_engine import clean_georgian_ocr_and_transcript
from app.georgian_phonetics import (
    prepare_ka_tts_utterance,
    verbalize_georgian_for_tts,
)
from app.tts_engine import prepare_en_tts_utterance


def test_english_contractions_never_corrupt_ordinary_words():
    prose = (
        "There were well-known leaders who knew its members as well as its disciples. "
        "They were never in hell, she lets them go, and they shed no tears while ill."
    )
    cleaned = clean_english_ocr(prose)
    assert "There were well-known leaders" in cleaned
    assert "its members as well as its disciples" in cleaned
    assert "They were never in hell" in cleaned
    assert "she lets them go" in cleaned
    assert "shed no tears while ill" in cleaned
    assert "we're" not in cleaned
    assert "we'll" not in cleaned
    assert "it's" not in cleaned
    assert "he'll" not in cleaned
    assert "let's" not in cleaned
    # Spaced broken contractions still repair properly
    assert repair_english_contractions("don t you think it s time we ve left at 5 o clock?") == (
        "don't you think it's time we've left at 5 o'clock?"
    )


def test_english_digit_repair_protects_ordinals_decades_units_and_codes():
    text = (
        "From the 16th and 19th centuries through the 20th and 21st centuries, "
        "between the 1760s and 1960s, spacecraft M13 flew 100m at 5pm in 3D using H2O "
        "near London EC4P4AH. Th1s b00k is Eng1ish."
    )
    cleaned = clean_english_ocr(text)
    for token in ("16th", "19th", "20th", "21st", "1760s", "1960s", "M13", "100m", "5pm", "3D", "H2O", "EC4P4AH"):
        assert token in cleaned, f"Expected protected token {token} in: {cleaned}"
    assert "This book is English." in cleaned


def test_rescue_corrupted_english_ocr_fixes_legacy_admin_book_scars():
    legacy = (
        "H ERMANN HESSE wrote that there we're we'll-known pilgrims who lived their Iife "
        "in the I9th and 2oth centuries, as we'll as the 2ist century and the I96os and I76os. "
        "They we're proud of it's members and it's 20-year plan; We we're sorry our funds as we'll."
    )
    rescued = rescue_corrupted_english_ocr(legacy)
    assert "HERMANN HESSE" in rescued
    assert "there were well-known pilgrims" in rescued
    assert "their life" in rescued
    assert "19th and 20th centuries" in rescued
    assert "as well as the 21st century" in rescued
    assert "1960s and 1760s" in rescued
    assert "They were proud of its members and its 20-year plan" in rescued
    assert "We were sorry" in rescued
    assert "funds as well." in rescued
    # Valid English contractions are untouched
    valid = "We're glad we'll see how we'll finish it's time."
    assert rescue_corrupted_english_ocr(valid) == valid


def test_reflow_preserves_roman_headings_and_stitches_mid_sentence_breaks():
    raw = (
        "I\n"
        "It was my destiny to join in a great experience.\n\n"
        "The pilgrims marched in more or less\n\n"
        "closed columns, playing the reed-pipe\n\n"
        "to the girls."
    )
    reflowed = reflow_narrative_paragraphs(raw)
    paras = reflowed.split("\n\n")
    assert paras[0] == "I"
    assert paras[1] == "It was my destiny to join in a great experience."
    assert paras[2] == "The pilgrims marched in more or less closed columns, playing the reed-pipe to the girls."


def test_mixed_script_and_arabic_presentation_forms_rejected_and_diagnosed():
    src = "He poured out his own story without doubt, remembering Simplicissimus."
    for bad in (
        "მან უсомნოდ მოჰყვა საკუთარი ამბავი.",
        "მან უეჭველად მოჰყვა საკუთari ამბავი.",
        "ცეცხლი იღვrებოდა მის თვალებში.",
        "მას გაახსენდა სიმპლიცი\uFEB4იმუსის ამბავი.",
    ):
        assert not translation_is_valid(src, bad, "ka"), f"Should reject corrupted word in: {bad}"
        diag = diagnose_georgian_translation(src, bad)
        assert diag["needs_repair"] is True
        assert diag["critical_count"] >= 1


def test_real_corpus_georgian_grammar_false_friends_vigesimal_and_allcaps_qa():
    # 1. Vigesimal off-by-10 error: fifty-nine (59) mistranslated as ორმოცდაცხრა (49)
    d_vig = diagnose_georgian_translation(
        "The dog had been dead for fifty-nine days.",
        "ძაღლი ორმოცდაცხრა დღის მკვდარი იყო.",
    )
    assert any(i["rule"] == "vigesimal_number_error" for i in d_vig["issues"])
    # Correct 59 = ორმოცდაცხრამეტი passes cleanly
    d_vig_ok = diagnose_georgian_translation(
        "The dog had been dead for fifty-nine days.",
        "ძაღლი ორმოცდაცხრამეტი დღის მკვდარი იყო.",
    )
    assert not any(i["rule"] == "vigesimal_number_error" for i in d_vig_ok["issues"])

    # 2. ALL-CAPS person name half-Latin leak
    d_caps = diagnose_georgian_translation(
        "RANSOM K. FERN walked into the hall.",
        "გამოსასყიდი K. FERN დარბაზში შევიდა.",
    )
    assert any(i["rule"] == "allcaps_name_untranslated" for i in d_caps["issues"])

    # 3. 6 real-corpus false friends / meaning traps
    traps = [
        ("He smiled genially at the guests.", "მან გენიალურად გაუღიმა სტუმრებს."),
        ("The doctor was a famous quack.", "ექიმი ცნობილი ყაჩაღი იყო."),
        ("It was a famous antiwar novel.", "ეს ცნობილი ომისწინა რომანი იყო."),
        ("The crowd was ravenous for miracles.", "ბრბოს სასწაულები სძულდა."),
        ("She asked a glancing question.", "მან თვალწარმტაცი კითხვა დასვა."),
        ("She gave a coy smile.", "მან თავხედი ღიმილი გაუღიმა."),
    ]
    for en, ka in traps:
        d = diagnose_georgian_translation(en, ka)
        assert any(i["rule"] == "false_friend" for i in d["issues"]), f"Missed trap for: {en} -> {ka}"

    # 4. Negative quantifier + plural, nominative იგი + transitive aorist, genitive plural missing -ი, double punct
    d_gram = diagnose_georgian_translation(
        "No names were remembered. He repented and looked toward distant worlds.",
        "არცერთი სახელები არ ახსოვდათ. იგი მოინანია და შორეულ სამყაროებისკენ გაიხედა,.",
    )
    rules = {i["rule"] for i in d_gram["issues"]}
    assert "numeral_plural" in rules
    assert "nominative_igi_aorist_or_exp" in rules
    assert "oblique_genitive_missing_i" in rules
    assert "broken_double_punctuation" in rules


def test_deterministic_georgian_polish_repairs_real_corpus_errors():
    raw = (
        "არცერთი სახელები არ დარჩა, მაღაზებში სიჩუმე იყო,. "
        "იგი მოინანია და შორეულ სამყაროებისკენ გაიხედა;. "
        "მას გაუფუჭდა მადას და ჩემს დიდ სიამოვნებას ეს არ დამაღვევინოს."
    )
    polished = clean_georgian_morphology(polish_georgian_literary_syntax(raw))
    assert "არცერთი სახელი" in polished
    assert "მაღაზიებში" in polished
    assert "მან მოინანია" in polished
    assert "შორეული სამყაროებისკენ" in polished
    assert "მადა გაუფუჭდა" in polished
    assert "ჩემდა დიდად გასახარად" in polished
    assert "დამარღვევინოს" in polished
    assert ",." not in polished
    assert ";." not in polished


def test_glossary_hint_extracts_allcaps_names_definite_entities_and_register():
    sample = (
        "RANSOM K. FERN worked for Malachi Constant. Malachi Constant waited for RANSOM K. FERN. "
        "He traveled in a spacecraft toward Mars and Titan with the League. Later the League sent the Speaker. "
        "Once more the Speaker addressed the Martian colony."
    )
    hint = extract_book_glossary_hint(sample)
    assert hint["tone"] == "satirical_scifi"
    assert "Ransom K. Fern" in hint["terms"]
    assert "the League" in hint["terms"]
    assert "the Speaker" in hint["terms"]

    prompt_hint = _format_glossary_prompt_hint({"tone": hint["tone"], "mappings": {"the League": "ორდენი", "Ransom K. Fern": "რენსომ კ. ფერნი"}})
    assert "[Book Register]:" in prompt_hint
    assert "the League => ორდენი" in prompt_hint


def test_georgian_ocr_transcript_and_vision_prompt_guards():
    raw_ka = "საქართვე-\nლოში მწერალმა დაწერა,. სიტყვა\uFEB4."
    cleaned = clean_georgian_ocr_and_transcript(raw_ka)
    assert "საქართველოში" in cleaned
    assert ",." not in cleaned
    assert "\uFEB4" not in cleaned

    vp = vision_prompt("auto")
    assert "19th" in vp and "were vs we're" in vp and "გ/ვ" in vp


def test_ka_and_en_tts_utterance_shaping_fixes_real_book_glitches():
    # Georgian TTS: spaced "და ა. შ.", Latin -დ suffix, M13 catalog code, ASCII hyphen dialogue, glued Latin glitch
    ka_src = "მეცნიერმა აღწერა M13, terra incognita-დ და ა. შ. „რატომ?“ - იკითხა მან საკუთari ხმით, სიმპლიცი\uFEB4იმუსი."
    ka_spoken = prepare_ka_tts_utterance(verbalize_georgian_for_tts(ka_src))
    assert "ემ ცამეტი" in ka_spoken
    assert "ტერა ინკოგნიტად" in ka_spoken
    assert "და ასე შემდეგ" in ka_spoken
    assert "საკუთარი" in ka_spoken
    assert " - " not in ka_spoken
    assert "\uFEB4" not in ka_spoken

    # English TTS: rescues legacy OCR scars, footnotes, markdown & glued dashes
    en_src = "H ERMANN wrote in the I9th and 2oth centuries [12] that there we're we'll-known *truths*--as we'll as I96os Iife...."
    en_spoken = prepare_en_tts_utterance(en_src)
    assert "HERMANN wrote in the 19th and 20th centuries" in en_spoken
    assert "[12]" not in en_spoken
    assert "there were well-known truths, as well as 1960s life..." in en_spoken
    assert "*" not in en_spoken


def test_deterministic_vigesimal_repair_and_roman_heading_passthrough():
    fixed = repair_source_aligned_georgian(
        "The materializations occurred once every fifty-nine days.",
        "მატერიალიზაციები ორმოცდაცხრა დღეში ერთხელ ხდებოდა.",
    )
    assert "ორმოცდაცხრამეტ დღეში" in fixed

    fixed_nom = repair_source_aligned_georgian(
        "He was ninety-eight years old.",
        "ის ოთხმოცდარვა წლის იყო.",
    )
    assert "ოთხმოცდათვრამეტი წლის" in fixed_nom

    # Standalone Roman heading "I" is preserved verbatim, never translated as "მე" or "ი"
    res = translate_text("I", source_lang="en", target_lang="ka")
    assert res["success"] is True
    assert res["translated"] == "I"
    assert res["engine"] == "roman_heading_preserved"

    # Live-verified calques cleaned deterministically
    cleaned = clean_georgian_morphology("ცნობილი ანტი-ომის მწერალი უფრო ან ნაკლებად მშვიდად იდგა.")
    assert "ანტისაომარი" in cleaned
    assert "მეტ-ნაკლებად" in cleaned
