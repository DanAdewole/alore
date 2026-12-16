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


# --- company boards ---------------------------------------------------------------------

from alore.collectors import boards  # noqa: E402

NOW = datetime.now(UTC)
RECENT, OLD = NOW.isoformat(), "2020-01-01T00:00:00+00:00"

GREENHOUSE = {"jobs": [
    {"id": 1, "title": "Backend Engineer", "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/1",
     "location": {"name": "Remote, Nigeria"}, "first_published": RECENT, "updated_at": RECENT,
     "content": "&lt;p&gt;Build &amp;amp; ship APIs&lt;/p&gt;"},
    {"id": 2, "title": "Old Role", "absolute_url": "u", "location": {"name": "Lagos"},
     "first_published": OLD, "updated_at": OLD, "content": ""},
]}
LEVER = [{"id": "abc", "text": "Python Developer", "hostedUrl": "https://jobs.lever.co/acme/abc",
          "applyUrl": "https://jobs.lever.co/acme/abc/apply", "createdAt": int(NOW.timestamp() * 1000),
          "workplaceType": "hybrid", "country": "NG",
          "categories": {"location": "Lagos", "commitment": "Full-time", "allLocations": ["Lagos"]},
          "descriptionPlain": "About us", "lists": [{"text": "You will", "content": "<li>Write Python</li>"}],
          "additionalPlain": ""}]
ASHBY = {"jobs": [
    {"id": "x1", "title": "Software Engineer", "jobUrl": "https://jobs.ashbyhq.com/acme/x1", "applyUrl": "a",
     "publishedAt": RECENT, "location": "London", "secondaryLocations": [], "isRemote": True,
     "workplaceType": "Hybrid", "employmentType": "FullTime", "descriptionPlain": "Do things",
     "isListed": True, "compensation": {"compensationTierSummary": "£80K – £100K"}},
    {"id": "x2", "title": "Hidden", "jobUrl": "u", "publishedAt": RECENT, "isListed": False},
]}


def boards_client(replies: dict) -> httpx.Client:
    def handler(request):
        for host, body in replies.items():
            if host in str(request.url):
                return body if isinstance(body, httpx.Response) else httpx.Response(200, json=body)
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


def companies(*specs):
    return [boards.Company(company=name, ats=ats, slug=slug) for name, ats, slug in specs]


def test_boards_reads_all_three_systems_and_keeps_fresh_postings():
    client = boards_client({"greenhouse": GREENHOUSE, "lever.co": LEVER, "ashbyhq": ASHBY})
    jobs = boards.collect(client, companies(("Acme GH", "greenhouse", "acme"), ("Acme LV", "lever", "acme"),
                                            ("Acme AB", "ashby", "acme")), pause=0)
    by_title = {j.title: j for j in jobs}
    assert set(by_title) == {"Backend Engineer", "Python Developer", "Software Engineer"}  # old + unlisted dropped

    gh = by_title["Backend Engineer"]
    assert gh.key == "boards:greenhouse/acme/1" and gh.company == "Acme GH"
    assert gh.description == "Build & ship APIs" and gh.workplace == "remote"

    lv = by_title["Python Developer"]
    assert lv.workplace == "hybrid" and lv.location == "Lagos" and "Write Python" in lv.description

    ab = by_title["Software Engineer"]
    assert ab.workplace == "hybrid"  # workplaceType wins over isRemote
    assert "£80K – £100K" in ab.description


def test_one_failing_board_does_not_hide_the_others():
    client = boards_client({"greenhouse": httpx.Response(500), "ashbyhq": ASHBY})
    jobs = boards.collect(client, companies(("A", "greenhouse", "a"), ("B", "ashby", "b")), pause=0)
    assert [j.company for j in jobs] == ["B"]


def test_all_boards_failing_is_an_error():
    client = boards_client({})
    with pytest.raises(RuntimeError, match="every board failed"):
        boards.collect(client, companies(("A", "greenhouse", "a")), pause=0)


def test_watchlist_file_is_valid():
    assert all(c.slug for c in boards.load_watchlist())


WORKABLE = {"name": "Acme", "jobs": [
    {"shortcode": "AB12", "title": "Java Developer", "url": "https://apply.workable.com/j/AB12",
     "application_url": "https://apply.workable.com/j/AB12/apply", "published_on": NOW.date().isoformat(),
     "employment_type": "Full-time", "telecommuting": False, "city": "Lagos", "country": "Nigeria",
     "locations": [{"country": "Nigeria", "city": "Lagos", "hidden": False}],
     "description": "<p>Build <b>APIs</b> &amp; more</p>"},
    {"shortcode": "CD34", "title": "Backend Developer", "url": "u", "published_on": NOW.date().isoformat(),
     "telecommuting": True, "locations": [{"country": "Serbia", "city": "", "hidden": False}]},
    {"shortcode": "OLD1", "title": "Old", "url": "u", "published_on": "2020-01-01"},
]}


def test_workable_board():
    client = boards_client({"workable.com": WORKABLE})
    jobs = boards.collect(client, companies(("Acme", "workable", "acme")), pause=0)
    by_code = {j.source_id.split("/")[-1]: j for j in jobs}
    assert set(by_code) == {"AB12", "CD34"}
    lagos = by_code["AB12"]
    assert lagos.location == "Lagos, Nigeria" and lagos.workplace == ""  # not remote may still be hybrid
    assert lagos.description == "Build APIs & more" and lagos.apply_url.endswith("/apply")
    assert by_code["CD34"].workplace == "remote" and by_code["CD34"].location == "Serbia"


def test_workable_nulls_and_malformed_postings():
    data = {"jobs": [
        {"shortcode": "N1", "title": "Python Developer", "url": "u", "published_on": NOW.date().isoformat(),
         "city": None, "locations": [{"country": "Nigeria", "city": "Lagos", "region": None}]},
        {"shortcode": "BAD", "title": None, "url": "u", "published_on": "not a date"},
    ]}
    jobs = boards.collect(boards_client({"workable.com": data}), companies(("Acme", "workable", "acme")), pause=0)
    assert [j.title for j in jobs] == ["Python Developer"]  # the malformed one is skipped, not fatal
