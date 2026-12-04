"""Himalayas remote job board, via its public search API.

The search can filter by the applicant's country, so every job returned is one
Himalayas says someone in Nigeria may apply for. Results are read newest first
and paging stops once jobs are older than MAX_AGE_DAYS.
"""

import time
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import BaseModel

from alore.jobs import Job
from alore.text import html_to_text

NAME = "himalayas"
SEARCH_URL = "https://himalayas.app/jobs/api/search"
COUNTRY = "Nigeria"
QUERIES = ("python", "backend", "llm")
MAX_AGE_DAYS = 7
MAX_PAGES = 5  # per query; a safety cap on requests
PAUSE_SECONDS = 1.0  # between requests, to be polite


class _Job(BaseModel):
    guid: str
    title: str
    companyName: str
    pubDate: datetime
    description: str = ""
    applicationLink: str = ""
    locationRestrictions: list[str] = []
    employmentType: str | None = None
    minSalary: float | None = None
    maxSalary: float | None = None
    currency: str | None = None
    salaryPeriod: str | None = None


class _Page(BaseModel):
    jobs: list[_Job]


def to_job(j: _Job) -> Job:
    return Job(
        source=NAME,
        source_id=j.guid,
        url=j.guid,
        apply_url=j.applicationLink,
        title=j.title,
        company=j.companyName,
        description=html_to_text(j.description),
        posted_at=j.pubDate,
        location="Remote",
        allowed_countries=j.locationRestrictions,
        employment_type=j.employmentType or "",
        salary_min=j.minSalary,
        salary_max=j.maxSalary,
        salary_currency=j.currency or "",
        # Himalayas fills in a period even when there is no salary.
        salary_period=(j.salaryPeriod or "") if j.minSalary or j.maxSalary else "",
    )


def collect(
    client: httpx.Client,
    queries: tuple[str, ...] = QUERIES,
    max_age_days: int = MAX_AGE_DAYS,
    pause: float = PAUSE_SECONDS,
) -> list[Job]:
    cutoff = datetime.now(UTC) - timedelta(days=max_age_days)
    found: dict[str, Job] = {}
    first_request = True
    for query in queries:
        for page in range(1, MAX_PAGES + 1):
            if not first_request:
                time.sleep(pause)
            first_request = False
            resp = client.get(
                SEARCH_URL,
                params={"q": query, "country": COUNTRY, "sort": "recent", "page": page},
            )
            resp.raise_for_status()
            jobs = _Page.model_validate(resp.json()).jobs
            fresh = [j for j in jobs if j.pubDate >= cutoff]
            for j in fresh:
                found.setdefault(j.guid, to_job(j))
            if len(fresh) < len(jobs) or not jobs:
                break  # reached jobs older than the cutoff, or the end
    return list(found.values())
