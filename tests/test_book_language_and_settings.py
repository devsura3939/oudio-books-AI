"""Regression tests for book language detection (EN vs KA) and per-book settings isolation."""
from pathlib import Path
import re
from pypdf import PdfWriter

from app.pdf_processor import extract_pdf_data

ROOT = Path(__file__).resolve().parent.parent


def test_pdf_processor_detects_english_book_even_with_georgian_imprint(tmp_path, monkeypatch):
    """An English PDF containing >100 Georgian chars in a publisher note/imprint must stay EN."""
    import app.pdf_processor as pp

    class FakePage:
        def __init__(self, text):
            self._text = text
        def extract_text(self):
            return self._text

    class FakeReader:
        def __init__(self, _path):
            self.metadata = {"/Title": "The Great English Novel", "/Author": "Jane Doe"}
            self.outline = []
            imprint_ka = "გამომცემლობა თბილისი წიგნის სახლი სპეციალური გამოცემა ინგლისურ ენაზე ყველა უფლება დაცულია საქართველოში და მის ფარგლებს გარეთ. " * 2
            en_body = (
                "Chapter 1. It was a bright cold day in April, and the clocks were striking thirteen. "
                "The wind moved quickly across the courtyard while the narrator walked down the long corridor. "
            ) * 8
            self.pages = [FakePage(imprint_ka + "\n" + en_body)] + [FakePage(en_body) for _ in range(10)]

    monkeypatch.setattr(pp, "PdfReader", FakeReader)
    book = extract_pdf_data(tmp_path / "english_with_ka_note.pdf")
    assert book.language == "en"
    assert all(ch.text_ka is None for ch in book.chapters)


def test_pdf_processor_detects_georgian_book(tmp_path, monkeypatch):
    import app.pdf_processor as pp

    class FakePage:
        def __init__(self, text):
            self._text = text
        def extract_text(self):
            return self._text

    class FakeReader:
        def __init__(self, _path):
            self.metadata = {"/Title": "ვეფხისტყაოსანი"}
            self.outline = []
            ka_body = (
                "თავი 1. იყო არაბეთს როსტევან, მეფე ღმრთისაგან სვიანი, "
                "მაღალი, უხვი, მდაბალი, ლაშქარ-მრავალი, ყმიანი. "
            ) * 8
            self.pages = [FakePage(ka_body) for _ in range(4)]

    monkeypatch.setattr(pp, "PdfReader", FakeReader)
    book = extract_pdf_data(tmp_path / "georgian_book.pdf")
    assert book.language == "ka"
    assert all(ch.text_ka for ch in book.chapters)


def test_js_no_single_char_georgian_poisoning_or_100_char_threshold():
    app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    scanner_js = (ROOT / "static" / "scanner.js").read_text(encoding="utf-8")
    # Old broken heuristics must not reappear
    assert "kaCount >= enCount * 0.25 || kaCount > 100" not in app_js
    assert "ka >= en * 0.25 || ka > 100" not in scanner_js
    # Per-book settings manager must be wired into selectBook & openReader
    assert "applyBookSettings(currentBook)" in app_js
    assert "applyBookSettings(readerBook" in app_js
    assert "healBookLanguageMetadata" in app_js
    assert "detectBookLanguageFromPages" in app_js


def test_studio_mirror_parity_for_modified_files():
    mirror = ROOT / "lovable-app" / "public" / "studio"
    for rel in ("index.html", "sw.js", "static/app.js", "static/engine-core.js", "static/scanner.js", "static/translation-machine.js"):
        assert (ROOT / rel).read_bytes() == (mirror / rel).read_bytes(), f"{rel} drifted from studio mirror"


def test_tts_resolve_voice_respects_explicit_english_even_with_stray_georgian_char():
    from app.tts_engine import resolve_tts_voice

    # Explicit lang='en' with a stray Georgian character must stay English British narrator
    assert resolve_tts_voice(preset="", voice="", text="He quoted the Georgian letter ა in his lecture.", lang="en") == "en-GB-RyanNeural"
    assert resolve_tts_voice(preset="en-gb-male", voice="", text="London chapter with ა symbol.", lang="en") == "en-GB-RyanNeural"
    # Genuine Georgian text with no lang resolves to Georgian
    assert resolve_tts_voice(preset="", voice="", text="გამარჯობა, ეს არის ქართული წიგნი.", lang="") == "ka-GE-GiorgiNeural"

