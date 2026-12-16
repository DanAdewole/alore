"""Company hiring boards on Greenhouse, Lever and Ashby, via their official public job APIs.

Which companies to check comes from config/watchlist.yaml. Each board is one request.
Only postings from the last MAX_AGE_DAYS are kept; older ones would fail the rules anyway.
"""

import html
import logging
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import httpx
import yaml
from pydantic import BaseModel, ConfigDict

from alore.config import ROOT
from alore.jobs import Job
from alore.text import html_to_text

log = logging.getLogger(__name__)

NAME = "boards"
WATCHLIST = ROOT / "config" / "watchlist.yaml"
MAX_AGE_DAYS = 30
PAUSE_SECONDS = 1.0

URLS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{slug}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true",
}


class Company(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company: str
    ats: Literal["greenhouse", "lever", "ashby"]
    slug: str
    why: str = ""


class Watchlist(BaseModel):
    model_config = ConfigDict(extra="forbid")
    companies: list[Company] = []


def load_watchlist(path: Path = WATCHLIST) -> list[Company]:
    if not path.exists():
        return []
    return Watchlist.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {}).companies


def _workplace(value: str | None) -> str:
    v = (value or "").lower().replace("-", "").replace(" ", "")
    return {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite", "inoffice": "onsite"}.get(v, "")


def _job(c: Company, source_id: str, **fields) -> Job:
    return Job(source=NAME, source_id=f"{c.ats}/{c.slug}/{source_id}", company=c.company, **fields)


# --- Greenhouse ------------------------------------------------------------------------


class _GhLocation(BaseModel):
    name: str = ""


class _GhJob(BaseModel):
    id: int
    title: str
    absolute_url: str
    location: _GhLocation = _GhLocation()
    first_published: datetime | None = None
    updated_at: datetime
    content: str = ""  # HTML, itself HTML-escaped


def _greenhouse(c: Company, data: dict) -> list[Job]:
    out = []
    for raw in data.get("jobs", []):
        j = _GhJob.model_validate(raw)
        location = j.location.name
        out.append(_job(
            c, str(j.id), url=j.absolute_url, title=j.title,
            description=html_to_text(html.unescape(j.content)),
            posted_at=j.first_published or j.updated_at, location=location,
            # Greenhouse has no workplace field; "Remote, Nigeria" style locations say it.
            workplace="remote" if "remote" in location.lower() else "",
        ))
    return out


# --- Lever ------------------------------------------------------------------------------


class _LeverCategories(BaseModel):
    location: str = ""
    commitment: str = ""
    allLocations: list[str] = []


class _LeverList(BaseModel):
    text: str = ""
    content: str = ""  # HTML


class _LeverJob(BaseModel):
    id: str
    text: str
    hostedUrl: str
    applyUrl: str = ""
    createdAt: int  # milliseconds
    workplaceType: str | None = None
    country: str | None = None
    categories: _LeverCategories = _LeverCategories()
    descriptionPlain: str = ""
    lists: list[_LeverList] = []
    additionalPlain: str = ""


def _lever(c: Company, data: list) -> list[Job]:
    out = []
    for raw in data:
        j = _LeverJob.model_validate(raw)
        sections = [j.descriptionPlain] + [f"{x.text}\n{html_to_text(x.content)}" for x in j.lists] + [j.additionalPlain]
        locations = j.categories.allLocations or [j.categories.location]
        out.append(_job(
            c, j.id, url=j.hostedUrl, apply_url=j.applyUrl, title=j.text,
            description="\n\n".join(s for s in sections if s.strip()),
            posted_at=datetime.fromtimestamp(j.createdAt / 1000, UTC),
            location="; ".join(x for x in locations if x),
            employment_type=j.categories.commitment, workplace=_workplace(j.workplaceType),
        ))
    return out


# --- Ashby ------------------------------------------------------------------------------


class _AshbyCompensation(BaseModel):
    compensationTierSummary: str | None = None


class _AshbyJob(BaseModel):
    id: str
    title: str
    jobUrl: str
    applyUrl: str = ""
    publishedAt: datetime
    location: str = ""
    secondaryLocations: list[dict] = []
    isRemote: bool | None = None
    workplaceType: str | None = None
    employmentType: str = ""
    descriptionPlain: str = ""
    compensation: _AshbyCompensation | None = None


def _ashby(c: Company, data: dict) -> list[Job]:
    out = []
    for raw in data.get("jobs", []):
        if raw.get("isListed") is False:
            continue
        j = _AshbyJob.model_validate(raw)
        extra = [str(x.get("location", "")) for x in j.secondaryLocations if isinstance(x, dict)]
        pay = j.compensation.compensationTierSummary if j.compensation else None
        description = j.descriptionPlain + (f"\n\nCompensation: {pay}" if pay else "")
        # workplaceType is the precise field; isRemote alone is set even for hybrid roles.
        workplace = _workplace(j.workplaceType) or ("remote" if j.isRemote else "")
        out.append(_job(
            c, j.id, url=j.jobUrl, apply_url=j.applyUrl, title=j.title, description=description,
            posted_at=j.publishedAt, location="; ".join(x for x in [j.location, *extra] if x),
            employment_type=j.employmentType, workplace=workplace,
        ))
    return out


PARSERS = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby}


def collect(client: httpx.Client, companies: list[Company] | None = None,
            max_age_days: int = MAX_AGE_DAYS, pause: float = PAUSE_SECONDS) -> list[Job]:
    """Every fresh posting on every watched board. A board that fails is skipped."""
    companies = load_watchlist() if companies is None else companies
    cutoff = datetime.now(UTC) - timedelta(days=max_age_days)
    jobs: list[Job] = []
    failed = []
    for i, c in enumerate(companies):
        if i:
            time.sleep(pause)
        try:
            resp = client.get(URLS[c.ats].format(slug=c.slug))
            resp.raise_for_status()
            jobs += [j for j in PARSERS[c.ats](c, resp.json()) if j.posted_at >= cutoff]
        except Exception as exc:  # one bad board must not hide the others
            failed.append(f"{c.company} ({type(exc).__name__})")
            log.warning("board %s/%s failed: %s", c.ats, c.slug, exc)
    if failed and len(failed) == len(companies):
        raise RuntimeError("every board failed: " + ", ".join(failed))
    return jobs
