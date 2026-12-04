"""Hacker News "Ask HN: Who is hiring?" (monthly), via the official Algolia API.

Each top-level comment is one job post. By HN convention the first line reads
`Company | Role | Location | ...`; posts without that shape are skipped.
"""

from datetime import datetime

import httpx
from pydantic import BaseModel

from alore.jobs import Job
from alore.text import html_to_text

NAME = "hn"
SEARCH_URL = "https://hn.algolia.com/api/v1/search_by_date"
ITEM_URL = "https://hn.algolia.com/api/v1/items/{}"
POST_URL = "https://news.ycombinator.com/item?id={}"
THREAD_TITLE = "Ask HN: Who is hiring?"


class _Hit(BaseModel):
    objectID: str
    title: str


class _Search(BaseModel):
    hits: list[_Hit]


class _Comment(BaseModel):
    id: int
    created_at: datetime
    text: str | None = None  # None when deleted


class _Thread(BaseModel):
    id: int
    children: list[_Comment] = []


def latest_thread_id(client: httpx.Client) -> str:
    resp = client.get(SEARCH_URL, params={"tags": "story,author_whoishiring", "hitsPerPage": 10})
    resp.raise_for_status()
    for hit in _Search.model_validate(resp.json()).hits:
        if hit.title.startswith(THREAD_TITLE):
            return hit.objectID
    raise RuntimeError("no 'Who is hiring?' thread among the latest whoishiring posts")


def parse_post(comment: _Comment) -> Job | None:
    text = html_to_text(comment.text)
    header = text.split("\n", 1)[0]
    parts = [p.strip() for p in header.split("|") if p.strip()]
    if len(parts) < 2:
        return None
    return Job(
        source=NAME,
        source_id=str(comment.id),
        url=POST_URL.format(comment.id),
        title=" | ".join(parts[1:])[:200],
        company=parts[0][:100],
        description=text,
        posted_at=comment.created_at,
    )


def collect(client: httpx.Client) -> list[Job]:
    resp = client.get(ITEM_URL.format(latest_thread_id(client)))
    resp.raise_for_status()
    thread = _Thread.model_validate(resp.json())
    jobs = (parse_post(c) for c in thread.children if c.text)
    return [j for j in jobs if j is not None]
