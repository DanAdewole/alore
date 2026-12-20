"""The one shape every collector produces, whatever the source."""

import re
from datetime import datetime

from pydantic import BaseModel

# Rough rates, only to show pay in one comparable unit. Never used to reject a job.
USD_PER = {"USD": 1.0, "GBP": 1.27, "EUR": 1.08, "CAD": 0.73, "AUD": 0.66, "CHF": 1.13, "SGD": 0.75}
# Multiply pay for one period by this to get pay for a month (160 working hours).
TO_MONTHLY = {"annual": 1 / 12, "yearly": 1 / 12, "monthly": 1, "weekly": 4.33, "daily": 21, "hourly": 160}


class Job(BaseModel):
    source: str  # collector name, e.g. "hn"
    source_id: str  # unique within the source
    url: str  # the posting on the source site (alerts always link here)
    apply_url: str = ""
    title: str
    company: str
    description: str  # plain text, untrusted
    posted_at: datetime
    location: str = ""  # free text, as the source gives it
    # Countries the source says may apply. Empty means the source doesn't say.
    allowed_countries: list[str] = []
    employment_type: str = ""
    # "remote", "hybrid" or "onsite" when the source states it; empty when it doesn't.
    workplace: str = ""
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str = ""
    salary_period: str = ""  # "annual", "monthly", "hourly"...

    @property
    def key(self) -> str:
        """Unique across all sources; used to avoid alerting twice."""
        return f"{self.source}:{self.source_id}"

    @property
    def monthly_usd(self) -> float | None:
        """Best pay figure in USD a month, or None when it can't be worked out."""
        amount = self.salary_max or self.salary_min
        rate = USD_PER.get(self.salary_currency.upper())
        factor = TO_MONTHLY.get(self.salary_period.lower())
        if not amount or rate is None or factor is None:
            return None
        return amount * rate * factor


def company_name(raw: str) -> str:
    """'Enveritas (YC S18, non-profit)' -> 'Enveritas': HN headers add notes and URLs."""
    name = re.sub(r"\s*\(.*?(\)|$)", "", raw).split(" | ")[0].strip()
    return name or raw.strip()


# Words that describe where or how a role is worked, not what the role is.
_NOT_ROLE_WORDS = {
    "remote", "global", "globally", "worldwide", "anywhere", "contract", "contractor", "freelance",
    "fulltime", "parttime", "hybrid", "onsite", "emea", "us", "uk", "eu", "europe", "latam", "apac",
    "americas", "only", "the", "a", "an", "and", "or", "of", "for", "to", "in", "at", "with",
}


def role_fingerprint(job: Job) -> str:
    """Company + the role's words, ignoring order, emoji and location/arrangement words.

    The same fingerprint only suggests a repeat: generic titles ("Backend Engineer") are
    reused for different jobs, so `same_posting` also compares the text.
    """
    role = job.title.split("|")[0].lower()
    role = re.sub(r"\b(full|part)[- ]time\b", lambda m: m.group(1) + "time", role)
    role = re.sub(r"\bon[- ]site\b", "onsite", role)
    words = {w for w in re.findall(r"[a-z0-9+#]+", role) if w not in _NOT_ROLE_WORDS}
    return company_name(job.company).lower() + "|" + " ".join(sorted(words))


# Real repeats share 68-100% of their three-word phrases; two different micro1 jobs with the
# same title share 11% (419 stored jobs, 2026-12-20).
SAME_TEXT = 0.5


def _phrases(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"\w+", re.sub(r"<[^>]+>", " ", text).lower())
    return {tuple(words[i : i + 3]) for i in range(max(1, len(words) - 2))}


def same_posting(a: Job, b: Job) -> bool:
    """True if b is the same job posted again: same company and role, mostly the same text."""
    if role_fingerprint(a) != role_fingerprint(b):
        return False
    x, y = _phrases(a.description), _phrases(b.description)
    return len(x & y) / min(len(x), len(y)) >= SAME_TEXT
