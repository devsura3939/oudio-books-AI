"""Local reproductions of incomplete work and private book access."""
import io
import json
from base64 import b64encode
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main
from app import transcription_engine as ocr
from app.english_linguistics import diagnose_english_translation
from app.text_integrity import translation_is_valid
from app.translation_engine import diagnose_georgian_translation


def test_private_books_require_the_creating_account(monkeypatch):
    monkeypatch.setattr(main._runtime_guard, "is_testing_env", lambda: False)
    monkeypatch.setattr(main, "_extract_verified_claims", lambda request: (
        {"sub": request.headers["authorization"]} if "authorization" in request.headers else None
    ))
    monkeypatch.setattr(main, "get_book_session", lambda book_id: SimpleNamespace(id=book_id, owner_id="owner"))
    client = TestClient(main.app)
    assert client.get("/api/book/synthetic").status_code == 401
    assert client.get("/api/book/synthetic", headers={"Authorization": "other"}).status_code == 404
    owner = client.get("/api/book/synthetic", headers={"Authorization": "owner"})
    assert owner.status_code == 200
    assert owner.headers["cache-control"] == "no-store"
    assert client.post("/api/embeddinggemma/search", json={"query": "synthetic"}).status_code == 403


def test_interrupted_recap_returns_error_without_caching():
    def failing_stream(*args, **kwargs):
        yield "A sentence that should never be cached as a complete recap.", "fixture"
        raise RuntimeError("Interrupted fixture stream")

    payload = {"title": "Interrupted stream fixture", "excerpt": "A tree grew near the road.",
               "language": "en", "force_server": True}
    with TestClient(main.app) as client, patch("app.ollama_client.ollama_chat_stream", side_effect=failing_stream), \
            patch.object(main, "_pick_server_llm_model", return_value="fixture:1"):
        for _ in range(2):
            result = client.post("/api/book/recap/stream", json=payload)
            events = [json.loads(line[5:]) for line in result.text.splitlines() if line.startswith("data:")]
            assert [item["type"] for item in events] == ["meta", "delta", "error"]
            assert events[0]["cached"] is False


@pytest.mark.parametrize("route", ["/api/ocr", "/api/parse-page"])
def test_force_refresh_bypasses_inner_ocr_cache(route):
    image = io.BytesIO()
    Image.new("RGB", (240, 240), "white").save(image, "PNG")
    blob = image.getvalue()
    key = ocr._make_ocr_cache_key(blob, "en", "tesseract", None, None)
    ocr._ocr_cache_put(key, {"text": "stale fixture", "success": True, "language": "en", "engine": "fixture"})
    try:
        result = TestClient(main.app).post(route, json={
            "lang": "eng", "force_engine": "tesseract", "force_refresh": True,
            "image": "data:image/png;base64," + b64encode(blob).decode("ascii"),
        })
        assert result.status_code == 200
        assert "stale fixture" not in result.text
    finally:
        ocr.clear_ocr_cache()


def test_fidelity_flags_negation_and_changed_year():
    english = diagnose_english_translation("მან კარი არ გააღო.", "She opened the door.")
    georgian = diagnose_georgian_translation("She did not open the door.", "მან კარი გააღო.")
    for diagnosis in (english, georgian):
        assert diagnosis["needs_repair"]
        assert any(issue["rule"] == "check_negation" for issue in diagnosis["issues"])
    assert not translation_is_valid("ის 1998 წელს დაიბადა.", "He was born in 2007.", "en")
    assert not translation_is_valid("He left in 1998.", "მან 2007 წელს დატოვა ქალაქი.", "ka")
