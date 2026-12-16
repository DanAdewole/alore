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
