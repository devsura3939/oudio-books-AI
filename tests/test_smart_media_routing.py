"""Provider counts and source preservation for the smart media routes."""
import io
import wave
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image, ImageDraw

from app import transcription_engine as te
from app.image_processor import is_blank_page_image


def page_image(line_count=2):
    image = Image.new("RGB", (480, 640), "white")
    draw = ImageDraw.Draw(image)
    for i in range(line_count):
        y = 70 + i * 24
        for x in range(50, 425, 24):
            draw.rectangle((x, y, x + 13, y + 5), fill="black")
    encoded = io.BytesIO()
    image.save(encoded, format="PNG")
    return encoded.getvalue()


def test_auto_ocr_uses_both_languages_and_skips_vision_on_clean_text(monkeypatch):
    expected = "This printed page is clear and contains several complete words in each sentence."
    tess = Mock(return_value=expected)
    cloud = Mock(side_effect=AssertionError("A clean local page must not call cloud vision"))
    local_vision = Mock(side_effect=AssertionError("A clean local page must not call local vision"))
    monkeypatch.setattr(te, "pytesseract", SimpleNamespace(image_to_string=tess))
    monkeypatch.setattr(te, "_gemini_media", cloud)
    monkeypatch.setattr("app.ollama_client.ollama_vision_ocr", local_vision)
    result = te.transcribe_image_bytes(page_image(), mime_type="image/png", api_key="fixture",
                                      language="auto", use_cache=False)
    assert tess.call_count == 1
    assert tess.call_args.kwargs["lang"] == "kat+eng"
    cloud.assert_not_called()
    local_vision.assert_not_called()
    assert result["text"] == expected
    assert result["raw_text"] == expected
    assert result["engine"] == "tesseract-local"


def test_visual_rescue_can_improve_noisy_ocr_without_accepting_a_short_excerpt(monkeypatch):
    broken = "The b x y z q r l m p n k t text was printed on this page in 1941."
    full = "The title appears at the top and the complete text was printed on this page in 1941."
    tess = Mock(return_value=broken)
    monkeypatch.setattr(te, "pytesseract", SimpleNamespace(image_to_string=tess))
    monkeypatch.setattr(te, "_gemini_media", Mock(return_value="The title."))
    vision = Mock(return_value=(full, "fixture-vision"))
    monkeypatch.setattr("app.ollama_client.ollama_vision_ocr", vision)
    result = te.transcribe_image_bytes(page_image(), mime_type="image/png", api_key="fixture",
                                      language="en", use_cache=False)
    assert result["text"] == full
    assert vision.call_count == 1


def test_vision_only_route_does_not_repeat_tesseract_and_marks_uncertainty(monkeypatch):
    tess = Mock(side_effect=AssertionError("The browser already tried Tesseract"))
    monkeypatch.setattr(te, "pytesseract", SimpleNamespace(image_to_string=tess))
    monkeypatch.setattr(te, "_gemini_media", Mock(return_value=""))
    monkeypatch.setattr("app.ollama_client.ollama_vision_ocr",
                        Mock(return_value=("The printed words were [[UNCLEAR]] in the last part.", "fixture")))
    result = te.transcribe_image_bytes(page_image(), mime_type="image/png", language="en",
                                      force_engine="vision_auto", use_cache=False)
    assert result["needs_review"] is True
    assert "[[UNCLEAR]]" in result["text"]
    tess.assert_not_called()


def test_bright_page_with_sparse_ink_is_not_blank():
    page = Image.new("RGB", (480, 640), "white")
    assert is_blank_page_image(page)
    ImageDraw.Draw(page).rectangle((211, 560, 221, 573), fill="black")
    assert not is_blank_page_image(page)


def test_dense_page_does_not_accept_a_clean_heading_as_full_ocr(monkeypatch):
    image = page_image(line_count=14)
    expected = "\n".join(f"Every line of this printed page appears in the output {i}." for i in range(14))
    monkeypatch.setattr(te, "pytesseract", SimpleNamespace(image_to_string=Mock(return_value="A clear heading")))
    vision = Mock(return_value=expected)
    monkeypatch.setattr(te, "_gemini_media", vision)
    result = te.transcribe_image_bytes(image, mime_type="image/png", language="en",
                                      api_key="fixture", use_cache=False)
    assert vision.call_count == 1
    assert result["engine"] == "gemini-2.5-flash"
    assert "output 13" in result["text"]


def test_gemini_transcript_retains_repeated_words_and_georgian_wording(monkeypatch):
    original = "მე მე არ ვიცი, [[UNCLEAR]] 1998."
    provider = Mock(return_value=original)
    polish = Mock(side_effect=AssertionError("Cloud speech already returned a verbatim transcript"))
    monkeypatch.setattr(te, "_gemini_media", provider)
    monkeypatch.setattr(te, "refine_georgian_with_kona", polish)
    result = te.transcribe_audio_bytes(b"fixture", mime_type="audio/mp3", language="ka", api_key="fixture")
    assert provider.call_args.args[1] == "audio/mpeg"
    assert result["raw_text"] == result["text"] == original
    assert result["needs_review"] is True
    polish.assert_not_called()


def test_speech_punctuation_proposal_cannot_remove_negation_or_repetition(monkeypatch):
    original = "ის არ წავიდა და ისევ ისევ უკან დაბრუნდა"
    monkeypatch.setattr(te, "refine_georgian_with_kona", lambda text, **_: "ის წავიდა და ისევ უკან დაბრუნდა.")
    result = te._audio_result(original, "ka", "fixture", polish=True)
    assert result["text"] == original
    assert result["engine"] == "fixture"
    monkeypatch.setattr(te, "refine_georgian_with_kona", lambda text, **_: text + ".")
    result = te._audio_result(original, "ka", "fixture", polish=True)
    assert result["text"] == original + "."
    assert result["raw_text"] == original


def test_long_google_speech_input_cannot_be_silently_truncated(monkeypatch):
    recording = io.BytesIO()
    with wave.open(recording, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(bytes(56 * 8000 * 2))
    recognition = Mock()
    if te.sr is None:
        from contextlib import nullcontext
        monkeypatch.setattr(te, "sr", SimpleNamespace(
            AudioFile=lambda _: nullcontext(SimpleNamespace(DURATION=56)), Recognizer=lambda: recognition,
        ))
    else:
        monkeypatch.setattr(te.sr, "Recognizer", lambda: recognition)
    result = te.transcribe_audio_bytes(recording.getvalue(), language="en", force_engine="google_speech")
    assert result["success"] is False
    assert "55 seconds" in result["error"]
    recognition.recognize_google.assert_not_called()


def test_sdk_quota_error_does_not_retry_via_rest(monkeypatch):
    sdk = Mock(side_effect=RuntimeError("429 RESOURCE_EXHAUSTED"))
    monkeypatch.setattr(te, "genai", SimpleNamespace())
    monkeypatch.setattr(te, "get_genai_client",
                        lambda *args, **kwargs: SimpleNamespace(models=SimpleNamespace(generate_content=sdk)))
    rest = Mock(side_effect=AssertionError("REST would duplicate the failed SDK request"))
    monkeypatch.setattr(te, "get_sync_http_client", rest)
    key = "smart-media-quota-fixture"
    assert te._gemini_media(b"fixture", "image/png", "Read the page.", key, "gemini-2.5-flash") == ""
    assert te._gemini_media(b"fixture", "image/png", "Read the page.", key, "gemini-2.5-flash") == ""
    assert sdk.call_count == 1
    rest.assert_not_called()


def test_translation_batch_recovery_does_not_accept_a_merged_partial_result(monkeypatch):
    from app import translation_engine as engine
    first = "The first witness spoke in court."
    second = "The second witness left silently."
    ka_first = "პირველმა მოწმემ სასამართლოში ისაუბრა."
    merged = "პირველმა მოწმემ სასამართლოში ისაუბრა. მეორე მოწმე ჩუმად წავიდა."
    model = Mock(side_effect=lambda text, *_args, **_kwargs: merged if "\n\n" in text else (
        ka_first if text == first else None
    ))
    monkeypatch.setattr(engine, "translate_with_kona", model)
    monkeypatch.setattr(engine, "translate_with_google", lambda *_args, **_kwargs: (None, "unavailable"))
    monkeypatch.setattr("app.local_neural.available", lambda: False)
    nllb_available = Mock(return_value=False)
    monkeypatch.setattr("app.nllb_translator.is_nllb_available", nllb_available)
    monkeypatch.setattr(engine, "_coalesce_short_paragraphs", lambda paragraphs, **_: [paragraphs])
    monkeypatch.setattr(engine, "is_testing_env", lambda: True)
    result = engine._translate_text_impl(
        first + "\n\n" + second, "en", "ka",
        request_context={"prefer_engine": "kona", "force_server": True, "force_model": "fixture"},
    )
    assert result["success"] is False
    assert result["needs_review"] is True
    assert result["accepted_chunks"] == [ka_first]
    assert result["failed_paragraph"] == 1
    assert nllb_available.call_count == 1, "Reuse the failed NLLB attempt across fallback stages"
