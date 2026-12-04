"""The AI provider, behind one small interface so it can be swapped.

Any provider needs one method: complete_json(system, user, schema) -> str (JSON text).
Today that is Gemini, called over its REST API with httpx.
"""

import os
import time

import httpx
from pydantic import BaseModel

from alore.http import USER_AGENT

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"  # Lite misjudged time-zone rules in tests
TIMEOUT_SECONDS = 120  # a batch of job posts takes longer than a normal request
RETRY_WAITS = (5, 15, 45)  # seconds to wait before each retry of a temporary error
_TEMPORARY = {500, 502, 503, 504}


class RateLimited(Exception):
    """The provider said 'too many requests' (e.g. the free-tier daily limit)."""


class _Part(BaseModel):
    text: str = ""


class _Content(BaseModel):
    parts: list[_Part] = []


class _Candidate(BaseModel):
    content: _Content
    finishReason: str = ""


class _Response(BaseModel):
    candidates: list[_Candidate] = []


class Gemini:
    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_GEMINI_MODEL,
        client: httpx.Client | None = None,
        retry_waits: tuple[float, ...] = RETRY_WAITS,
    ):
        self.model = model
        self._retry_waits = retry_waits
        self._client = client or httpx.Client(timeout=TIMEOUT_SECONDS, headers={"User-Agent": USER_AGENT})
        self._api_key = api_key

    def complete_json(self, system: str, user: str, schema: dict) -> str:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": schema,
                "temperature": 0,
            },
        }
        resp = self._post(body)
        if resp.status_code == 429:
            raise RateLimited(f"{self.model}: rate limited")
        if resp.status_code >= 400:
            # The error body explains bad requests; it never contains our key.
            raise RuntimeError(f"Gemini error {resp.status_code}: {resp.text[:500]}")
        data = _Response.model_validate(resp.json())
        if not data.candidates or not data.candidates[0].content.parts:
            raise RuntimeError("Gemini returned no answer")
        return "".join(p.text for p in data.candidates[0].content.parts)

    def _post(self, body: dict) -> httpx.Response:
        """POST, retrying temporary server errors ("model overloaded") with growing waits."""
        for wait in (*self._retry_waits, None):
            try:
                resp = self._client.post(
                    GEMINI_URL.format(model=self.model),
                    headers={"x-goog-api-key": self._api_key},
                    json=body,
                )
            except httpx.TimeoutException:
                if wait is None:
                    raise
                time.sleep(wait)
                continue
            if resp.status_code not in _TEMPORARY or wait is None:
                return resp
            time.sleep(wait)
        raise AssertionError("unreachable")

    def close(self) -> None:
        self._client.close()


def make_provider() -> Gemini:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set. Add it to .env")
    return Gemini(key, os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL))
