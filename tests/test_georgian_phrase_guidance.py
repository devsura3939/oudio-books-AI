import json
from pathlib import Path

import pytest

from app.translation_engine import build_chunk_targeted_hints


CASES = json.loads(Path(__file__).with_name("georgian-phrase-cases.json").read_text(encoding="utf-8"))
CHAPTER = {"polysemes": [
    {"lemma": term, "ka": value}
    for term, value in (("bank", "ბანკი"), ("light", "სინათლე"), ("charge", "ბრალდება"),
                        ("sentence", "წინადადება"), ("court", "სამეფო კარი"))
]}


@pytest.mark.parametrize("case", CASES)
def test_literary_georgian_hints(case):
    source, expected, *forbidden = case
    hints = build_chunk_targeted_hints(source, "en", "ka", CHAPTER)
    assert expected in hints
    assert all(unwanted not in hints for unwanted in forbidden)
    assert len(hints) <= 480


def test_explicit_glossary_precedence_and_language():
    source = "The tennis court was empty."
    hints = build_chunk_targeted_hints(source, "en", "ka", CHAPTER, glossary={"court": "კორტი"})
    assert "court => კორტი" in hints and "tennis court =" not in hints
    assert "ჩოგბურთის" not in build_chunk_targeted_hints(source, "en", "fr")
