"""Collectors, tested against fake responses shaped like the real APIs (no network)."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import ValidationError

from alore.collectors import collect_all, himalayas, hn
from alore.text import html_to_text


def client_for(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


# --- text --------------------------------------------------------------------


def test_html_to_text_keeps_paragraphs_and_unescapes():
    html = "Acme | Engineer<p>We&#x27;re hiring &amp; <b>remote</b>.<p>Apply: <a href='x'>here</a>"
    assert html_to_text(html) == "Acme | Engineer\nWe're hiring & remote.\nApply: here"
    assert html_to_text(None) == ""


# --- Hacker News -------------------------------------------------------------

HN_SEARCH = {
    "hits": [
        {"objectID": "200", "title": "Ask HN: Who wants to be hired? (December 2026)"},
        {"objectID": "100", "title": "Ask HN: Who is hiring? (December 2026)"},
    ]
}
HN_THREAD = {
    "id": 100,
    "children": [
        {
            "id": 1,
            "created_at": "2026-12-01T16:02:00.000Z",
            "text": "Acme | Backend Engineer | REMOTE (Worldwide) | $90k<p>We use Python.",
        },
        {"id": 2, "created_at": "2026-12-01T17:00:00.000Z", "text": "Is anyone hiring in Lagos?"},
        {"id": 3, "created_at": "2026-12-01T18:00:00.000Z", "text": None},  # deleted
    ],
}


def hn_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/search_by_date"):
        return httpx.Response(200, json=HN_SEARCH)
    assert request.url.path.endswith("/items/100"), "must fetch the hiring thread, not another"
    return httpx.Response(200, json=HN_THREAD)


def test_hn_collects_posts_from_latest_hiring_thread():
    jobs = hn.collect(client_for(hn_handler))
    assert len(jobs) == 1  # the question and the deleted post are skipped
    job = jobs[0]
    assert job.company == "Acme"
    assert job.title == "Backend Engineer | REMOTE (Worldwide) | $90k"
    assert job.url == "https://news.ycombinator.com/item?id=1"
    assert "We use Python." in job.description
    assert job.key == "hn:1"


def test_hn_fails_clearly_when_no_thread_found():
    def handler(request):
        return httpx.Response(200, json={"hits": [{"objectID": "5", "title": "Other"}]})

    with pytest.raises(RuntimeError, match="Who is hiring"):
        hn.collect(client_for(handler))


def test_hn_rejects_malformed_response():
    def handler(request):
        return httpx.Response(200, json={"unexpected": True})

    with pytest.raises(ValidationError):
        hn.collect(client_for(handler))


# --- Himalayas ---------------------------------------------------------------


def him_job(guid: str, days_old: float, **extra) -> dict:
    posted = datetime.now(UTC) - timedelta(days=days_old)
    return {
        "guid": f"https://himalayas.app/companies/x/jobs/{guid}",
        "title": f"Python Engineer {guid}",
        "companyName": "X Labs",
        "pubDate": int(posted.timestamp()),
        "description": "<p>Build &amp; ship.</p>",
        "applicationLink": f"https://himalayas.app/companies/x/jobs/{guid}?utm_source=api",
        "locationRestrictions": ["Kenya", "Nigeria"],
        "employmentType": "Full Time",
        "minSalary": None,
        "maxSalary": None,
        "currency": None,
        "salaryPeriod": "annual",
        **extra,
    }


def test_himalayas_pages_until_jobs_are_too_old():
    pages = {
        1: [him_job("a", 0), him_job("b", 1)],
        2: [him_job("c", 3), him_job("old", 30)],
        3: [him_job("never-fetched", 40)],
    }
    seen = []

    def handler(request):
        params = request.url.params
        assert params["country"] == "Nigeria" and params["sort"] == "recent"
        seen.append(int(params["page"]))
        return httpx.Response(200, json={"jobs": pages[int(params["page"])]})

    jobs = himalayas.collect(client_for(handler), queries=("python",), pause=0)
    assert seen == [1, 2]
    assert [j.title for j in jobs] == ["Python Engineer a", "Python Engineer b", "Python Engineer c"]
    job = jobs[0]
    assert job.allowed_countries == ["Kenya", "Nigeria"]
    assert job.description == "Build & ship."
    assert job.salary_period == ""  # no salary given, so no period either


def test_himalayas_dedupes_across_queries_and_keeps_salary():
    paid = him_job("a", 0, minSalary=40000, maxSalary=60000, currency="USD")

    def handler(request):
        return httpx.Response(200, json={"jobs": [paid]} if request.url.params["page"] == "1" else {"jobs": []})

    jobs = himalayas.collect(client_for(handler), queries=("python", "backend"), pause=0)
    assert len(jobs) == 1
    assert (jobs[0].salary_min, jobs[0].salary_max, jobs[0].salary_currency) == (40000, 60000, "USD")
    assert jobs[0].salary_period == "annual"


# --- running all collectors --------------------------------------------------


def test_one_failing_source_does_not_stop_the_others():
    def broken(client):
        raise httpx.ConnectTimeout("timed out")

    def working(client):
        return hn.collect(client_for(hn_handler))

    jobs, errors = collect_all(client_for(hn_handler), {"broken": broken, "hn": working})
    assert len(jobs) == 1
    assert list(errors) == ["broken"] and "ConnectTimeout" in errors["broken"]
