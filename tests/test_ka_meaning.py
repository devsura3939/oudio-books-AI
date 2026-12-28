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
