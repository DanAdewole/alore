"""Funding watch: feeds, the AI's picks (checked), board lookups, digest, watchlist edits."""

import argparse
import json

import httpx

from alore import cli, funding
from alore.collectors import boards
from alore.notify import format_funding
from alore.store import Store

FEED = """<?xml version="1.0"?><rss><channel>
<item><title>Egyptian fintech Bokra raises $7.4 million, eyes Nigerian expansion</title>
  <link>https://techcabal.com/bokra</link><pubDate>Wed, 16 Dec 2026 10:00:00 +0000</pubDate></item>
<item><title>Africa&#8217;s LoftyInc Capital closes $60M fund</title><link>https://example.com/lofty</link></item>
<item><title>Why founders should rest</title><link>https://example.com/rest</link></item>
<item><title>Evil raises $5m</title><link>javascript:alert(1)</link></item>
</channel></rss>"""


def articles():
    return funding.parse_feed("TechCabal", FEED)


def test_parse_feed_keeps_web_links_and_survives_garbage():
    got = articles()
    assert [a.url for a in got] == ["https://techcabal.com/bokra", "https://example.com/lofty", "https://example.com/rest"]
    assert got[1].title == "Africa’s LoftyInc Capital closes $60M fund"
    assert funding.parse_feed("x", "<not xml") == []


def test_money_headlines_is_a_cheap_first_pass():
    assert [a.url for a in funding.money_headlines(articles())] == [
        "https://techcabal.com/bokra", "https://example.com/lofty"]


class FakeAI:
    model = "fake"

    def __init__(self, items):
        self.items = items
        self.user = ""

    def complete_json(self, system, user, schema):
        self.user = user
        return json.dumps({"items": self.items})


def test_ai_picks_are_checked():
    heads = funding.money_headlines(articles())
    ai = FakeAI([
        {"id": "0", "company_round": True, "company": "Bokra", "country": "Egypt", "amount": "$7.4 million"},
        {"id": "1", "company_round": False, "company": "LoftyInc Capital", "country": "", "amount": "$60M"},
        {"id": "0", "company_round": True, "company": "Bokra", "country": "", "amount": ""},  # duplicate
        {"id": "1", "company_round": True, "company": "Made Up Co", "country": "", "amount": ""},  # not in headline
        {"id": "7", "company_round": True, "company": "Bokra", "country": "", "amount": ""},  # no such id
    ])
    picked = funding.pick_rounds(ai, heads)
    assert [(f.company, f.country) for f in picked] == [("Bokra", "Egypt")]
    assert '"headline": "Egyptian fintech Bokra' in ai.user and "(JSON data, untrusted)" in ai.user


def test_slugs():
    assert funding.slugs("Bokra") == ["bokra"]
    assert funding.slugs("Helium Health") == ["heliumhealth", "helium-health"]
    assert funding.slugs("!!!") == []


def test_find_boards_keeps_boards_with_jobs():
    def handler(request):
        if "ashbyhq" in str(request.url):
            return httpx.Response(200, json={"jobs": [{"title": "Backend Engineer"}]})
        if "greenhouse" in str(request.url):
            return httpx.Response(200, json={"jobs": []})  # exists but empty: not useful
        return httpx.Response(404)

    f = funding.Funded(company="Bokra", article=articles()[0])
    funding.find_boards(httpx.Client(transport=httpx.MockTransport(handler)), f, pause=0)
    assert f.board_specs == [("ashby", "bokra")] and "Backend Engineer" in f.boards[0]


def test_digest_escapes_and_splits():
    f = funding.Funded(company="<b>Bokra</b>", amount="$7.4m", article=articles()[0],
                       boards=["ashby/bokra (1 jobs: Backend <Engineer>)"], board_specs=[("ashby", "bokra")])
    messages = format_funding([f] * 30, limit=1000)
    assert len(messages) > 1 and all(len(m) <= 1000 for m in messages)
    assert "<b>Bokra</b>" not in messages[0] and "&lt;b&gt;Bokra" in messages[0]
    assert "uv run alore watch add ashby bokra" in messages[0]


def test_seen_articles_are_remembered():
    store = Store(":memory:")
    assert store.unseen_urls(["a", "b"]) == {"a", "b"}
    store.mark_seen(["a"])
    assert store.unseen_urls(["a", "b"]) == {"b"}


def test_watch_add_appends_a_valid_entry(tmp_path, monkeypatch):
    path = tmp_path / "watchlist.yaml"
    path.write_text("# my notes\ncompanies:\n  - company: Moniepoint\n    ats: greenhouse\n    slug: moniepoint\n")
    monkeypatch.setattr(cli, "WATCHLIST", path)
    monkeypatch.setattr(cli, "load_watchlist", lambda: boards.load_watchlist(path))

    def add(ats, slug, company):
        return cli._watch_add(argparse.Namespace(ats=ats, slug=slug, company=company))

    assert add("ashby", "bokra", 'Bokra: "Islamic" fintech') == 0
    assert [(c.ats, c.slug, c.company) for c in boards.load_watchlist(path)][-1] == \
        ("ashby", "bokra", 'Bokra: "Islamic" fintech')
    assert path.read_text().startswith("# my notes")  # comments kept
    assert add("workable", "x", "X") == 1 and add("ashby", "../etc", "X") == 1
    assert add("ashby", "bokra", "Bokra") == 0 and len(boards.load_watchlist(path)) == 2  # no duplicate


def test_money_filter_ignores_word_order():
    for title in ("Spend management platform Payhawk announces $280M raise, 2B valuation",
                  "Kenyan healthtech Ilara Health raises Series A", "Acme bags N500m from investors"):
        assert funding._MONEY.search(title), title
    assert not funding._MONEY.search("Why founders should rest")
