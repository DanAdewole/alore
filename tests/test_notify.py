"""Telegram alerts, against fake HTTP responses (no network, no real token)."""

import json
from datetime import UTC, datetime

import httpx
import pytest

from alore.jobs import Job
from alore.notify import Telegram, TelegramError, format_alert
from alore.rules import RuleResult
from alore.screen import Verdict
from alore.store import Store

TOKEN = "123456:SECRET-token"


def job(n: int = 1, **over) -> Job:
    data = dict(source="hn", source_id=str(n), url=f"https://example.com/{n}", title=f"Engineer {n}",
                company="Acme", description="d", posted_at=datetime(2026, 12, 1, tzinfo=UTC))
    data.update(over)
    return Job(**data)


def verdict(**over) -> Verdict:
    data = dict(nigeria_ok="yes", nigeria_reason="worldwide", pay="not stated",
                red_flags=[], match=7, match_reason="good fit")
    data.update(over)
    return Verdict(**data)


def telegram(handler) -> Telegram:
    return Telegram(TOKEN, "42", client=httpx.Client(transport=httpx.MockTransport(handler)),
                    connect_retry_waits=(0, 0))


# --- message text -----------------------------------------------------------------


def test_alert_escapes_untrusted_text():
    j = job(title='<b>Boss</b> & <a href="x">click</a>', company="A<i>cme")
    text = format_alert(j, "job", verdict(match_reason="</b><script>"))
    assert "<script>" not in text and "<a href=\"x\">" not in text
    assert "&lt;b&gt;Boss&lt;/b&gt; &amp;" in text and "A&lt;i&gt;cme" in text


def test_only_web_links_are_clickable():
    text = format_alert(job(url="javascript:alert(1)", apply_url="https://acme.com/apply"), "job", verdict())
    assert '<a href="javascript' not in text
    assert '<a href="https://acme.com/apply">Apply</a>' in text


def test_alert_shows_kind_and_red_flags():
    text = format_alert(job(), "ai_training", verdict(red_flags=["pay to train"]))
    assert "AI-training gig" in text and "Red flags: pay to train" in text


# --- Telegram API -----------------------------------------------------------------


def test_send_message_request():
    seen = {}

    def handler(request):
        seen["path"], seen["body"] = request.url.path, json.loads(request.content)
        return httpx.Response(200, json={"ok": True, "result": {}})

    telegram(handler).send("hi")
    assert seen["path"] == f"/bot{TOKEN}/sendMessage"
    body = seen["body"]
    assert body["chat_id"] == "42" and body["text"] == "hi" and body["parse_mode"] == "HTML"
    assert body["link_preview_options"] == {"is_disabled": True}


def test_errors_never_show_the_token():
    reply = {"ok": False, "description": f"Unauthorized for bot{TOKEN}"}
    with pytest.raises(TelegramError) as err:
        telegram(lambda r: httpx.Response(401, json=reply)).send("hi")
    assert TOKEN not in str(err.value) and "401" in str(err.value)


def test_network_errors_never_show_the_token():
    def handler(request):
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    with pytest.raises(TelegramError) as err:
        telegram(handler).send("hi")
    assert TOKEN not in str(err.value) and err.value.__cause__ is None


def test_waits_when_told_to_slow_down(monkeypatch):
    monkeypatch.setattr("alore.notify.time.sleep", lambda s: None)
    replies = iter([
        httpx.Response(429, json={"ok": False, "description": "Too Many Requests",
                                  "parameters": {"retry_after": 3}}),
        httpx.Response(200, json={"ok": True, "result": {}}),
    ])
    telegram(lambda r: next(replies)).send("hi")


def test_not_a_telegram_reply_is_an_error():
    with pytest.raises(TelegramError, match="not a Telegram reply"):
        telegram(lambda r: httpx.Response(502, text="<html>bad gateway</html>")).send("hi")


def test_recent_chats_for_setup():
    updates = [{"update_id": 1, "message": {"chat": {"id": 555, "first_name": "Dan"}}},
               {"update_id": 2, "edited_message": {}}]
    t = telegram(lambda r: httpx.Response(200, json={"ok": True, "result": updates}))
    assert t.recent_chats() == {"555": "Dan"}


# --- which jobs get alerted -------------------------------------------------------


def test_to_alert_picks_good_unsent_matches_best_first():
    store = Store(":memory:")
    cases = {1: verdict(match=6, nigeria_ok="unclear"), 2: verdict(match=9),
             3: verdict(match=9, nigeria_ok="no"), 4: verdict(match=5), 5: verdict(match=8)}
    jobs = {n: job(n) for n in cases}
    store.add_new(list(jobs.values()))
    for n, v in cases.items():
        store.save_rule_result(jobs[n], RuleResult(passed=True, reason="", category="job"))
        store.save_verdict(jobs[n], v, "fake")
    store.mark_alerted(jobs[5])

    picked = [j.source_id for j, _, _ in store.to_alert(min_match=6)]
    assert picked == ["2", "1"]  # 3 is closed to Nigeria, 4 is too weak, 5 was already sent


def test_send_returns_message_id_and_documents_reply_to_it(tmp_path):
    seen = []

    def handler(request):
        seen.append((request.url.path, request.headers["content-type"], request.content))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 77}})

    t = telegram(handler)
    assert t.send("hi") == 77
    pdf = tmp_path / "Dan_CV.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    t.send_document(pdf, "Tailored CV", reply_to=77)
    path, ctype, body = seen[-1]
    assert path.endswith("/sendDocument") and ctype.startswith("multipart/form-data")
    assert b'"message_id": 77' in body and b"Dan_CV.pdf" in body and b"%PDF-1.4 fake" in body


def test_connection_failures_are_retried_but_read_timeouts_are_not():
    calls = []

    def flaky(request):
        calls.append(1)
        if len(calls) < 3:
            raise httpx.ConnectError("connection reset by peer", request=request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    assert telegram(flaky).send("hi") == 1 and len(calls) == 3

    calls.clear()

    def slow(request):  # the message may have arrived: don't send it again
        calls.append(1)
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(TelegramError):
        telegram(slow).send("hi")
    assert len(calls) == 1


def test_run_summary_is_one_short_message():
    from alore.notify import format_run_summary

    quiet = format_run_summary(collected=301, new=27, passed=2, checked=2, sent=0)
    assert "Alore run done" in quiet
    assert "301 collected (27 new) · 2 passed the rules · 2 AI-checked · 0 alerts sent" in quiet
    assert quiet.count("\n") == 1  # nothing else to say on a normal run

    busy = format_run_summary(collected=5, new=5, passed=3, checked=1, sent=1,
                              ai_left=2, waiting=4, failed_sources=["<b>boards</b>"])
    assert "1 alert sent" in busy and "4 alerts waiting" in busy and "2 jobs left" in busy
    assert "Sources failed: &lt;b&gt;boards&lt;/b&gt;" in busy  # names escaped for Telegram HTML
