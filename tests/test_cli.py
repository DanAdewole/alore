"""Command-level behaviour that matters when nobody is watching (scheduled runs)."""

import argparse

from alore import cli


class FakeTelegram:
    chat_id = "42"

    def __init__(self):
        self.sent = []

    def send(self, text):
        self.sent.append(text)

    def close(self):
        pass


def test_a_run_where_every_source_fails_is_reported_on_telegram(monkeypatch, tmp_path):
    fake = FakeTelegram()
    monkeypatch.setattr(cli, "make_telegram", lambda: fake)
    monkeypatch.setattr(cli, "collect_all", lambda client, chosen: ([], {n: "<b>down</b>" for n in chosen}))
    args = argparse.Namespace(source=None, db=str(tmp_path / "t.db"), no_ai=True, no_alert=True, no_funding=True, show=5)

    assert cli._collect(args) == 1
    assert len(fake.sent) == 1 and "Alore run failed" in fake.sent[0]
    assert "<b>" not in fake.sent[0]  # error text is escaped before Telegram formats it


def test_a_role_already_alerted_is_not_sent_again(monkeypatch, tmp_path):
    from datetime import UTC, datetime

    from alore.jobs import Job
    from alore.rules import RuleResult
    from alore.screen import Verdict
    from alore.store import Store

    class NumberedTelegram(FakeTelegram):
        def send(self, text):
            super().send(text)
            return len(self.sent)

    fake = NumberedTelegram()
    monkeypatch.setattr(cli, "make_telegram", lambda: fake)
    monkeypatch.setattr(cli, "_make_writer", lambda: None)
    monkeypatch.setattr(cli, "PAUSE_SECONDS", 0)

    def posting(source_id, title, description="Build web products with Python and React."):
        return Job(source="hn", source_id=source_id, url="u", title=title, company="Xperteez",
                   description=description, posted_at=datetime(2026, 12, 1, tzinfo=UTC))

    store = Store(tmp_path / "t.db")
    first = posting("1", "Sr. Full-Stack Software Engineer | Remote - Contract")
    repost = posting("2", "🌍 Sr. Full-Stack Software Engineer, Remote- Contract")
    other = posting("3", "Rust Architect | Remote")
    same_title = posting("4", first.title, "Maintain payment systems in Java for a bank in Lagos.")
    verdict = Verdict(nigeria_ok="yes", nigeria_reason="worldwide", pay="", red_flags=[], match=8, match_reason="fit")

    store.add_new([first])
    store.save_rule_result(first, RuleResult(passed=True))
    store.save_verdict(first, verdict, "m")
    assert cli._send_alerts(store) == 1

    store.add_new([repost, other, same_title])
    for j in (repost, other, same_title):
        store.save_rule_result(j, RuleResult(passed=True))
        store.save_verdict(j, verdict, "m")
    assert cli._send_alerts(store) == 2  # the repost is skipped; a new job with an old title is not
    assert any("Rust Architect" in text for text in fake.sent[1:])
    assert store.is_duplicate(repost)
    assert not store.is_duplicate(other) and not store.is_duplicate(same_title)
    assert store.to_alert(6) == []  # the repost does not wait for a later run
    store.close()


def test_every_run_ends_with_a_summary_on_telegram(monkeypatch, tmp_path):
    from datetime import UTC, datetime

    from alore.jobs import Job

    fake = FakeTelegram()
    monkeypatch.setattr(cli, "make_telegram", lambda: fake)
    found = Job(source="hn", source_id="1", url="u", title="Backend Engineer", company="Acme",
                description="Remote, worldwide.", posted_at=datetime.now(UTC))
    monkeypatch.setattr(cli, "collect_all", lambda client, chosen: ([found], {"boards": "timed out"}))
    args = argparse.Namespace(source=None, db=str(tmp_path / "t.db"), no_ai=True, no_alert=False,
                              no_funding=True, show=5)

    assert cli._collect(args) == 0
    assert len(fake.sent) == 1 and "Alore run done" in fake.sent[0]
    assert "1 collected (1 new)" in fake.sent[0] and "Sources failed: boards" in fake.sent[0]


def test_a_failed_run_sends_only_the_failure_note(monkeypatch, tmp_path):
    fake = FakeTelegram()
    monkeypatch.setattr(cli, "make_telegram", lambda: fake)
    monkeypatch.setattr(cli, "collect_all", lambda client, chosen: ([], {n: "down" for n in chosen}))
    args = argparse.Namespace(source=None, db=str(tmp_path / "t.db"), no_ai=True, no_alert=False,
                              no_funding=True, show=5)

    assert cli._collect(args) == 1
    assert len(fake.sent) == 1 and "Alore run failed" in fake.sent[0]
