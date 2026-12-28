"""Held-out English contexts and preservation checks shared with the browser."""
import json
from pathlib import Path

from app.ka_senses import local_senses
from app.text_integrity import translation_is_valid
from app.training_engine import apply_pack
from app.translation_engine import (
    build_chunk_targeted_hints,
    clean_georgian_morphology,
    diagnose_georgian_translation,
    repair_source_aligned_georgian,
    synthesize_georgian_morphology,
)

CASES = json.loads(Path(__file__).with_name("ka-meaning.json").read_text(encoding="utf8"))


def test_ka_preservation():
    path = Path(__file__).resolve().parents[1] / "data/training/active_pack_ka.json"
    items = json.loads(path.read_text(encoding="utf8"))["items"]
    for source, text in CASES["preservation"]:
        clean = clean_georgian_morphology(synthesize_georgian_morphology(text))
        fixed = repair_source_aligned_georgian(source, clean)
        assert apply_pack(fixed, items, "translate") == text, source
        assert translation_is_valid(source, text, "ka"), source
        assert not any(i["rule"] == "prohibitive_ar" for i in diagnose_georgian_translation(source, text)["issues"])


def test_ka_senses_and_abstention():
    for source, lemma, sense in CASES["senses"]:
        assert local_senses(source)[lemma] == sense, source
        assert f"{lemma} => {sense}" in build_chunk_targeted_hints(source, "en", "ka")
    for source, lemma in CASES["abstain"]:
        assert local_senses(source)[lemma] == "", source


def test_ka_sense_precedence():
    brief = {"polysemes": [{"lemma": "cell", "ka": "საკანი"}, {"lemma": "bank", "ka": "ბანკი"}]}
    source = "Each cell divided twice."
    candidate = "თითოეული უჯრედი ორჯერ გაიყო."
    assert repair_source_aligned_georgian(source, candidate, brief) == candidate
    hints = build_chunk_targeted_hints(source, "en", "ka", brief)
    assert "უჯრედი" in hints and "საკანი" not in hints
    explicit = build_chunk_targeted_hints("A bank approved my loan.", "en", "ka", brief,
                                         glossary={"bank": "საფინანსო დაწესებულება"})
    assert "საფინანსო დაწესებულება" in explicit and "ბანკი" not in explicit
    assert not build_chunk_targeted_hints("The bank made a loan. He sat on the bank of a river.", "en", "ka", brief)
    assert "გონება დაკარგა" in build_chunk_targeted_hints("She lost consciousness.", "en", "ka")


def test_kona_aligned_grammar():
    from app.translation_engine import _repair_kona_clauses

    for source, draft, expected in [
        ("The bank approved the loan.", "ბანკი სესხი დაამტკიცა.", "ბანკმა სესხი დაამტკიცა."),
        ("The committee approved it.", "კომიტეტი დაამტკიცა.", "კომიტეტმა დაამტკიცა."),
        ("I want you not to leave.", "მე მინდა, რომ არ დატოვო.", "მე მინდა, რომ არ წახვიდე."),
        ("We want you to go.", "გვინდა, რომ დატოვოთ.", "გვინდა, რომ წახვიდეთ."),
        ("After the fall, he fainted.", "გონების დაკარგვა დაცემის შემდეგ.", "დაცემის შემდეგ გონება დაკარგა."),
        ("She lost consciousness.", "გონების დაკარგვა.", "გონება დაკარგა."),
    ]:
        assert _repair_kona_clauses(source, draft) == expected
        assert _repair_kona_clauses(source, expected) == expected
    for source, draft in [
        ("I want you to leave the bag.", "მინდა, რომ ჩანთა დატოვო."),
        ("The minister approved the bank.", "ბანკი მინისტრმა დაამტკიცა."),
        ("He approved the committee.", "კომიტეტი დაამტკიცა."),
        ("Loss of consciousness after a fall.", "გონების დაკარგვა დაცემის შემდეგ."),
        ("He fainted. She left.", "გონების დაკარგვა."),
    ]:
        assert _repair_kona_clauses(source, draft) == draft


def test_kona_local_model_messages(monkeypatch):
    from app import ollama_client
    from app.translation_engine import translate_with_kona

    def fake_chat(messages, **kwargs):
        assert kwargs["temperature"] == 0
        assert "Vocabulary (inflect as needed)" in messages[1]["content"]
        assert messages[1]["content"].endswith("The bank approved the loan.")
        return "პრობლემა:\n\nბანკი სესხი დაამტკიცა.", "kona2-small-3.8B"

    monkeypatch.setattr(ollama_client, "ollama_chat", fake_chat)
    out = translate_with_kona("The bank approved the loan.", "en", "ka", force=True, model_override="kona2-small-3.8B")
    assert out == "ბანკმა სესხი დაამტკიცა."


def test_word_sense_coverage_against_chapter_baseline():
    from app.chapter_context import disambiguate_chapter_polysemes

    original = 0
    tuned = 0
    for source, word, gold in CASES["additional_contexts"]:
        prior = {row["lemma"]: row["ka"] for row in disambiguate_chapter_polysemes(source)}
        original += prior.get(word) == gold
        meaning = local_senses(source)[word]
        assert meaning in {"", gold}, source
        tuned += meaning == gold
    assert tuned >= 29
    assert tuned >= original
