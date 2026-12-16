"""The Gemini provider, against fake HTTP responses (no network, no real key)."""

import json
import re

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


# --- OpenAI-compatible (OpenRouter) -------------------------------------------

from alore.llm import Fallback, OpenAICompatible, to_gemini_schema  # noqa: E402

CHAT_ANSWER = {"choices": [{"message": {"content": '{"verdicts": []}'}}]}
SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}}, "additionalProperties": False}


def openai_compat(handler, strict=True) -> OpenAICompatible:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return OpenAICompatible("https://example.test/api/v1", "or-key", "vendor/model:free",
                            strict=strict, client=client, retry_waits=(0,))


def test_openai_compatible_strict_request():
    seen = {}

    def handler(request):
        seen["url"], seen["auth"] = str(request.url), request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=CHAT_ANSWER)

    assert openai_compat(handler).complete_json("sys", "user", SCHEMA) == '{"verdicts": []}'
    assert seen["url"] == "https://example.test/api/v1/chat/completions"
    assert seen["auth"] == "Bearer or-key" and "or-key" not in seen["url"]
    body = seen["body"]
    assert body["model"] == "vendor/model:free" and body["temperature"] == 0
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    assert body["messages"][0] == {"role": "system", "content": "sys"}


def test_openai_compatible_without_strict_puts_schema_in_prompt():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=CHAT_ANSWER)

    openai_compat(handler, strict=False).complete_json("sys", "user", SCHEMA)
    assert seen["body"]["response_format"] == {"type": "json_object"}
    assert '"additionalProperties": false' in seen["body"]["messages"][0]["content"]


def test_connection_errors_are_retried():
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("network is unreachable", request=request)
        return httpx.Response(200, json=CHAT_ANSWER)

    assert openai_compat(handler).complete_json("s", "u", SCHEMA) == '{"verdicts": []}'


def test_gemini_schema_dialect():
    nested = {"type": "object", "additionalProperties": False,
              "properties": {"xs": {"type": "array", "items": {"type": "object", "additionalProperties": False}}}}
    assert to_gemini_schema(nested) == {
        "type": "OBJECT", "properties": {"xs": {"type": "ARRAY", "items": {"type": "OBJECT"}}}}
    assert nested["type"] == "object"  # the original is not changed


class _Stub:
    def __init__(self, model, answer=None, error=None):
        self.model, self.answer, self.error, self.closed = model, answer, error, False

    def complete_json(self, system, user, schema):
        if self.error:
            raise self.error
        return self.answer

    def close(self):
        self.closed = True


def test_fallback_uses_next_provider_and_reports_who_answered():
    chain = Fallback([_Stub("a", error=RateLimited("quota")), _Stub("b", answer="{}")])
    assert chain.complete_json("s", "u", {}) == "{}"
    assert chain.model == "b"


def test_fallback_fails_when_all_fail():
    chain = Fallback([_Stub("a", error=RuntimeError("down")), _Stub("b", error=RateLimited("quota"))])
    with pytest.raises(RuntimeError, match=re.escape("all providers failed: a: RuntimeError: down | b: RateLimited")):
        chain.complete_json("s", "u", {})
    chain.close()
    assert all(p.closed for p in chain.providers)


class _Counting(_Stub):
    def __init__(self, model, answer=None, error=None):
        super().__init__(model, answer, error)
        self.calls = 0

    def complete_json(self, system, user, schema):
        self.calls += 1
        return super().complete_json(system, user, schema)


def test_fallback_skips_a_failed_provider_for_the_rest_of_the_run():
    down, up = _Counting("a", error=RuntimeError("overloaded")), _Counting("b", answer="{}")
    chain = Fallback([down, up])
    for _ in range(3):
        assert chain.complete_json("s", "u", {}) == "{}"
    assert down.calls == 1 and up.calls == 3


def test_fallback_retries_everyone_once_all_have_failed():
    a = _Counting("a", error=RuntimeError("down"))
    chain = Fallback([a])
    for _ in range(2):
        with pytest.raises(RuntimeError):
            chain.complete_json("s", "u", {})
    assert a.calls == 2
