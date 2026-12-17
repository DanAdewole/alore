"""Telegram alerts through the official Bot API (https://core.telegram.org/bots/api).

Telegram puts the bot token in the URL path, so this module never lets a URL reach an
error message or a log: errors are re-raised as TelegramError with the token removed.
Job text is untrusted: every field is HTML-escaped and only http(s) links become links.
"""

import html
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel

from alore.http import USER_AGENT
from alore.jobs import Job
from alore.screen import Verdict

API = "https://api.telegram.org/bot{token}/{method}"
TIMEOUT_SECONDS = 20
MAX_RETRY_WAIT = 60  # longest "retry_after" we accept before giving up
CONNECT_RETRY_WAITS = (3, 10, 30)  # only for failures to connect: nothing was sent yet
PAUSE_SECONDS = 1.1  # Telegram allows about one message a second to one chat
MESSAGE_LIMIT = 4096

# httpx logs request URLs at INFO level; ours contain the token.
logging.getLogger("httpx").setLevel(logging.WARNING)


class TelegramError(Exception):
    """A Telegram call failed. The message never contains the token."""


class _Parameters(BaseModel):
    retry_after: int | None = None


class _Reply(BaseModel):
    ok: bool
    description: str = ""
    result: Any = None
    parameters: _Parameters | None = None


class Telegram:
    def __init__(self, token: str, chat_id: str = "", client: httpx.Client | None = None,
                 connect_retry_waits: tuple[float, ...] = CONNECT_RETRY_WAITS):
        self.connect_retry_waits = connect_retry_waits
        self.token = token
        self.chat_id = chat_id
        self.client = client or httpx.Client(timeout=TIMEOUT_SECONDS, headers={"User-Agent": USER_AGENT})

    def close(self) -> None:
        self.client.close()

    def _clean(self, text: str) -> str:
        return text.replace(self.token, "<token>") if self.token else text

    def _post(self, url: str, body: dict, files: dict | None) -> httpx.Response:
        """POST, retrying only when the connection was never made (so nothing is sent twice)."""
        for wait in (*self.connect_retry_waits, None):
            try:
                if files:  # file uploads go as a form, not JSON
                    return self.client.post(url, data=body, files=files)
                return self.client.post(url, json=body)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if wait is None:
                    raise
                time.sleep(wait)
        raise AssertionError("unreachable")

    def call(self, method: str, body: dict, files: dict | None = None) -> Any:
        url = API.format(token=self.token, method=method)
        for attempt in range(2):
            try:
                resp = self._post(url, body, files)
                reply = _Reply.model_validate_json(resp.content)
            except httpx.HTTPError as exc:
                raise TelegramError(f"{method} failed: {type(exc).__name__}: {self._clean(str(exc))}") from None
            except ValueError:
                raise TelegramError(f"{method} failed: HTTP {resp.status_code}, not a Telegram reply") from None
            if reply.ok:
                return reply.result
            wait = reply.parameters.retry_after if reply.parameters else None
            if resp.status_code == 429 and wait is not None and wait <= MAX_RETRY_WAIT and attempt == 0:
                time.sleep(wait)
                continue
            break
        raise TelegramError(f"{method} failed: HTTP {resp.status_code}: {self._clean(reply.description)[:300]}")

    def send(self, text: str) -> int | None:
        """Send a message; returns its id (to reply to it later)."""
        result = self.call("sendMessage", {
            "chat_id": self.chat_id,
            "text": text[:MESSAGE_LIMIT],
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        })
        return result.get("message_id") if isinstance(result, dict) else None

    def send_document(self, path: Path, caption: str = "", reply_to: int | None = None) -> None:
        body = {"chat_id": self.chat_id, "caption": caption[:1000]}
        if reply_to:
            body["reply_parameters"] = json.dumps({"message_id": reply_to, "allow_sending_without_reply": True})
        data = path.read_bytes()  # bytes, not a file handle, so a retry resends the whole file
        self.call("sendDocument", body, files={"document": (path.name, data, "application/pdf")})

    def recent_chats(self) -> dict[str, str]:
        """Chats that recently messaged the bot: {chat_id: name}. Used once, during setup."""
        chats = {}
        for update in self.call("getUpdates", {"limit": 100}) or []:
            chat = ((update or {}).get("message") or {}).get("chat") or {}
            if "id" in chat:
                name = chat.get("username") or chat.get("first_name") or chat.get("title") or ""
                chats[str(chat["id"])] = str(name)
        return chats


def make_telegram() -> Telegram:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set in .env")
    return Telegram(token, os.environ.get("TELEGRAM_CHAT_ID", "").strip())


# --- message text -----------------------------------------------------------------


def _e(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return html.escape(text, quote=False)


def _link(label: str, url: str) -> str:
    url = url.strip()
    if url.startswith(("https://", "http://")) and len(url) <= 500:
        return f'<a href="{html.escape(url, quote=True)}">{label}</a>'
    return f"{label}: {_e(url, 200)}"


def format_alert(job: Job, category: str, verdict: Verdict) -> str:
    kind = "AI-training gig" if category == "ai_training" else "Job"
    lines = [
        f"<b>{verdict.match}/10 · {_e(job.title, 150)}</b>",
        f"{_e(job.company, 80)} · {kind}",
        f"Nigeria: {verdict.nigeria_ok} ({_e(verdict.nigeria_reason, 150)})",
        f"Pay: {_e(verdict.pay, 100)}",
        f"Why: {_e(verdict.match_reason, 300)}",
    ]
    if verdict.red_flags:
        lines.append(f"⚠️ Red flags: {_e(', '.join(verdict.red_flags), 200)}")
    links = [_link("Posting", job.url)]
    if job.apply_url and job.apply_url != job.url:
        links.append(_link("Apply", job.apply_url))
    lines.append(" · ".join(links))
    return "\n".join(lines)


def format_documents_header(job: Job) -> str:
    """Heads the documents sent on request (`alore tailor --send`)."""
    return f"<b>Documents for:</b> {_e(job.title, 150)}\n{_e(job.company, 80)} · {_link('Posting', job.url)}"


def format_run_summary(
    collected: int, new: int, passed: int, checked: int, sent: int,
    ai_left: int = 0, waiting: int = 0, failed_sources: list[str] = (),
) -> str:
    """One message at the end of every run, so a missing message means a missed run."""
    lines = [
        "✅ <b>Alore run done</b>",
        f"{collected} collected ({new} new) · {passed} passed the rules · "
        f"{checked} AI-checked · {sent} alert{'' if sent == 1 else 's'} sent",
    ]
    if waiting:
        lines.append(f"{waiting} alert{'' if waiting == 1 else 's'} waiting for the next run")
    if ai_left:
        lines.append(f"{ai_left} job{'' if ai_left == 1 else 's'} left for the next AI check (quota?)")
    if failed_sources:
        lines.append("Sources failed: " + ", ".join(_e(s, 40) for s in failed_sources))
    return "\n".join(lines)


def format_funding(items, limit: int = 3500) -> list[str]:
    """Digest of newly funded companies (funding.Funded), split into messages under `limit`."""
    blocks = []
    for f in items:
        where = f" ({_e(f.country, 40)})" if f.country else ""
        amount = f", {_e(f.amount, 40)}" if f.amount else ""
        lines = [f"<b>{_e(f.company, 80)}</b>{where}{amount} · {_link(_e(f.article.feed, 30), f.article.url)}"]
        if f.boards:
            lines += [f"Possible board: {_e(b, 160)}" for b in f.boards[:2]]
            ats, slug = f.board_specs[0]
            name = _e(f.company.replace('"', ""), 80)
            lines.append(f'If it\'s theirs: <code>uv run alore watch add {_e(ats, 20)} {_e(slug, 60)} "{name}"</code>')
        else:
            lines.append("No public hiring board found.")
        blocks.append("\n".join(lines))
    messages, current = [], "<b>💰 Newly funded: may be hiring soon</b>"
    for block in blocks:
        if len(current) + len(block) + 2 > limit:
            messages.append(current)
            current = "<b>💰 Newly funded (continued)</b>"
        current += "\n\n" + block
    messages.append(current)
    return messages


def format_email_draft(draft) -> str:
    """An apply-by-email draft (tailor.EmailDraft) as tap-to-copy blocks."""
    return (
        "📧 <b>Apply by email</b> (read and correct before sending; attach the CV above)\n"
        f"To: <code>{_e(draft.to, 120)}</code>\n"
        f"Subject: <code>{_e(draft.subject, 150)}</code>\n\n"
        f"<pre>{_e(draft.body, 2500)}</pre>"
    )
