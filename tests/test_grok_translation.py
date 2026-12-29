from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.mark.parametrize("status", ["completed", "incomplete"])
def test_grok_only_forwards_translation_and_returns_final_text(status):
    response = Mock(status_code=200)
    response.json.return_value = {
        "status": status, "usage": {"total_tokens": 87},
        "output": [{"type": "reasoning", "text": "ignore"},
                   {"type": "message", "role": "assistant",
                    "content": [{"type": "output_text", "text": "გამარჯობა"}]}],
    }
    upstream = AsyncMock()
    upstream.post.return_value = response
    with patch("app.main.get_async_http_client", return_value=upstream):
        res = TestClient(app).post("/api/translate/grok", headers={"X-Grok-Key": "xai-fixture-key"},
                                   json={"prompt": "Hello", "model": "unused", "tools": ["unused"]})
    assert res.status_code == 200
    assert res.json() == {"text": "გამარჯობა" if status == "completed" else "", "usage": {"total_tokens": 87}}
    args = upstream.post.call_args
    assert args.args == ("https://api.grok.com/v1/responses",)
    assert args.kwargs["follow_redirects"] is False
    assert args.kwargs["headers"] == {"Authorization": "Bearer xai-fixture-key"}
    body = args.kwargs["json"]
    assert body["store"] is False and body["reasoning"]["effort"] == "low"
    assert body["model"] == "grok-4.7" and "tools" not in body


def test_grok_auth_and_rate_limit_responses():
    upstream = AsyncMock()
    upstream.post.return_value = Mock(status_code=429, text="private response")
    client = TestClient(app)
    with patch("app.main.get_async_http_client", return_value=upstream):
        with patch("app.main._is_authenticated_request_async", return_value=False):
            assert client.post("/api/translate/grok", json={"prompt": "Hello"}).status_code == 401
        assert client.post("/api/translate/grok", json={"prompt": "Hello"}).status_code == 400
        upstream.post.assert_not_called()
        res = client.post("/api/translate/grok", headers={"X-Grok-Key": "xai-fixture-key"}, json={"prompt": "Hello"})
        assert res.status_code == 429 and "private" not in res.text
