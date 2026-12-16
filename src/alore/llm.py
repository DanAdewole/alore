"""AI providers, behind one small interface so they can be swapped or chained.

A provider has a `model` name and one method:
    complete_json(system, user, schema) -> str   (JSON text; the caller validates it)

Providers:
- Gemini: Google's REST API.
- OpenAICompatible: the common chat-completions format (OpenRouter, and others).
- Fallback: tries a list of providers in order, for when one is down or out of quota.

Which models run, and in what order, comes from AI_MODELS in .env, e.g.
    AI_MODELS=gemini:gemini-3.8-flash,openrouter:nvidia/nemotron-3.5-super-vl:free
Keys are read from the environment and sent in headers, never in URLs.
"""

import copy
import json
import os
import sys
import time

import httpx
from pydantic import BaseModel

from alore.http import USER_AGENT

DEFAULT_MODELS = "gemini:gemini-3.8-flash"
TIMEOUT_SECONDS = 120  # a batch of job posts takes longer than a normal request
RETRY_WAITS = (5, 15, 45)  # seconds to wait before each retry of a temporary failure
_TEMPORARY = {500, 502, 503, 504}

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
OPENROUTER_URL = "https://openrouter.ai/api/v1"


class RateLimited(Exception):
    """The provider said 'too many requests' (e.g. a free-tier daily limit)."""


def _client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT_SECONDS, headers={"User-Agent": USER_AGENT})


def _post(client: httpx.Client, url: str, headers: dict, body: dict, waits: tuple[float, ...]) -> httpx.Response:
    """POST, retrying network failures and temporary server errors with growing waits."""
    for wait in (*waits, None):
        try:
            resp = client.post(url, headers=headers, json=body)
        except httpx.TransportError:  # connection lost, timed out...
            if wait is None:
                raise
            time.sleep(wait)
            continue
        if resp.status_code not in _TEMPORARY or wait is None:
            break
        time.sleep(wait)
    if resp.status_code == 429:
        raise RateLimited("rate limited")
    if resp.status_code >= 400:
        # Error bodies explain bad requests; they never contain our key.
        raise RuntimeError(f"error {resp.status_code}: {resp.text[:500]}")
    return resp


# --- Gemini ----------------------------------------------------------------------


class _GeminiPart(BaseModel):
    text: str = ""


class _GeminiContent(BaseModel):
    parts: list[_GeminiPart] = []


class _GeminiCandidate(BaseModel):
    content: _GeminiContent


class _GeminiResponse(BaseModel):
    candidates: list[_GeminiCandidate] = []


def to_gemini_schema(schema: dict) -> dict:
    """Gemini's schema dialect: upper-case type names, no additionalProperties."""
    out = copy.deepcopy(schema)

    def fix(node):
        if isinstance(node, dict):
            node.pop("additionalProperties", None)
            if isinstance(node.get("type"), str):
                node["type"] = node["type"].upper()
            for value in node.values():
                fix(value)
        elif isinstance(node, list):
            for value in node:
                fix(value)

    fix(out)
    return out


class Gemini:
    def __init__(self, api_key: str, model: str, client: httpx.Client | None = None,
                 retry_waits: tuple[float, ...] = RETRY_WAITS):
        self.model = model
        self._key = api_key
        self._client = client or _client()
        self._waits = retry_waits

    def complete_json(self, system: str, user: str, schema: dict) -> str:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": to_gemini_schema(schema),
                "temperature": 0,
            },
        }
        resp = _post(self._client, GEMINI_URL.format(model=self.model),
                     {"x-goog-api-key": self._key}, body, self._waits)
        data = _GeminiResponse.model_validate(resp.json())
        if not data.candidates or not data.candidates[0].content.parts:
            raise RuntimeError("no answer")
        return "".join(p.text for p in data.candidates[0].content.parts)

    def close(self) -> None:
        self._client.close()


# --- OpenAI-compatible (OpenRouter) ------------------------------------------------


class _ChatMessage(BaseModel):
    content: str | None = None


class _ChatChoice(BaseModel):
    message: _ChatMessage


class _ChatResponse(BaseModel):
    choices: list[_ChatChoice] = []


class OpenAICompatible:
    """Any chat-completions API. `strict` asks the server to enforce the schema;
    models without that support get the schema in the prompt instead (we validate anyway)."""

    def __init__(self, base_url: str, api_key: str, model: str, strict: bool = True,
                 client: httpx.Client | None = None, retry_waits: tuple[float, ...] = RETRY_WAITS):
        self.model = model
        self.strict = strict
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._key = api_key
        self._client = client or _client()
        self._waits = retry_waits

    def complete_json(self, system: str, user: str, schema: dict) -> str:
        if self.strict:
            response_format = {"type": "json_schema",
                               "json_schema": {"name": "answer", "strict": True, "schema": schema}}
        else:
            system = f"{system}\n\nReply with JSON only, matching this JSON Schema:\n{json.dumps(schema)}"
            response_format = {"type": "json_object"}
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0,
            "response_format": response_format,
        }
        headers = {"Authorization": f"Bearer {self._key}", "X-Title": "alore"}
        resp = _post(self._client, self._url, headers, body, self._waits)
        data = _ChatResponse.model_validate(resp.json())
        if not data.choices or not data.choices[0].message.content:
            raise RuntimeError("no answer")
        return data.choices[0].message.content

    def close(self) -> None:
        self._client.close()


# --- chaining ----------------------------------------------------------------------


class Fallback:
    """Try each provider in order; the first that answers wins. `model` names who answered.

    A provider that fails is skipped for the rest of the run (an overloaded or exhausted
    model usually stays that way, and each try can cost a minute of retries). If every
    provider has failed, all are tried again.
    """

    def __init__(self, providers: list):
        if not providers:
            raise ValueError("no providers")
        self.providers = providers
        self.model = providers[0].model
        self.failed: set[int] = set()

    def complete_json(self, system: str, user: str, schema: dict) -> str:
        if len(self.failed) == len(self.providers):
            self.failed.clear()
        failures = []
        for i, provider in enumerate(self.providers):
            if i in self.failed:
                continue
            start = time.monotonic()
            try:
                answer = provider.complete_json(system, user, schema)
            except Exception as exc:  # down, overloaded, out of quota: try the next one
                self.failed.add(i)
                failures.append(f"{provider.model}: {type(exc).__name__}: {exc}"[:300])
                print(f"  ({provider.model} failed after {time.monotonic() - start:.0f}s: "
                      f"{type(exc).__name__}; using the next model for the rest of this run)", file=sys.stderr)
                continue
            self.model = provider.model
            return answer
        raise RuntimeError("all providers failed: " + " | ".join(failures))

    def close(self) -> None:
        for provider in self.providers:
            provider.close()


# Free OpenRouter models without strict schema support (checked 2026-12-05).
_NOT_STRICT = {"google/gemma-4-31b-it:free", "google/gemma-4-26b-a4b-it:free",
               "nvidia/nemotron-3-ultra-550b-a55b:free"}


def make_provider(spec: str):
    """'gemini:<model>' or 'openrouter:<model>'."""
    kind, _, model = spec.strip().partition(":")
    if kind == "gemini":
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("GEMINI_API_KEY is not set. Add it to .env")
        return Gemini(key, model)
    if kind == "openrouter":
        key = os.environ.get("OPENROUTER_API_KEY")
        if not key:
            raise RuntimeError("OPENROUTER_API_KEY is not set. Add it to .env")
        return OpenAICompatible(OPENROUTER_URL, key, model, strict=model not in _NOT_STRICT)
    raise RuntimeError(f"unknown AI provider '{kind}' in '{spec}'")


def make_providers(setting: str = "AI_MODELS") -> Fallback:
    """The chain named by an .env setting. WRITE_MODELS (for writing) falls back to AI_MODELS."""
    value = os.environ.get(setting) or os.environ.get("AI_MODELS") or DEFAULT_MODELS
    specs = [s for s in value.split(",") if s.strip()]
    return Fallback([make_provider(s) for s in specs])
