"""The Gemini provider, against fake HTTP responses (no network, no real key)."""

import json

import httpx
import pytest

from alore.llm import Gemini, RateLimited

ANSWER = {"candidates": [{"content": {"parts": [{"text": '{"verdicts": []}'}]}}]}


def gemini(handler) -> Gemini:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return Gemini("test-key", "some-model", client=client, retry_waits=(0, 0))


def test_sends_key_in_header_and_asks_for_json():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("x-goog-api-key")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=ANSWER)

    assert gemini(handler).complete_json("sys", "user", {"type": "OBJECT"}) == '{"verdicts": []}'
    assert "test-key" not in seen["url"]  # URLs end up in logs; the key must not
    assert seen["key"] == "test-key"
    assert "some-model:generateContent" in seen["url"]
    config = seen["body"]["generationConfig"]
    assert config["responseMimeType"] == "application/json" and config["responseSchema"] == {"type": "OBJECT"}
    assert seen["body"]["systemInstruction"]["parts"][0]["text"] == "sys"


def test_retries_overload_then_succeeds():
    replies = iter([httpx.Response(503), httpx.Response(503), httpx.Response(200, json=ANSWER)])
    assert gemini(lambda r: next(replies)).complete_json("s", "u", {}) == '{"verdicts": []}'


def test_retries_timeouts():
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json=ANSWER)

    assert gemini(handler).complete_json("s", "u", {}) == '{"verdicts": []}'


def test_gives_up_after_retries():
    with pytest.raises(RuntimeError, match="503"):
        gemini(lambda r: httpx.Response(503, text="busy")).complete_json("s", "u", {})


def test_rate_limit_is_its_own_error():
    with pytest.raises(RateLimited):
        gemini(lambda r: httpx.Response(429)).complete_json("s", "u", {})


def test_empty_answer_is_an_error():
    with pytest.raises(RuntimeError, match="no answer"):
        gemini(lambda r: httpx.Response(200, json={"candidates": []})).complete_json("s", "u", {})
