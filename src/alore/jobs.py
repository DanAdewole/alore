"""The one shape every collector produces, whatever the source."""

from datetime import datetime

from pydantic import BaseModel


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
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str = ""
    salary_period: str = ""  # "annual", "monthly", "hourly"...

    @property
    def key(self) -> str:
        """Unique across all sources; used to avoid alerting twice."""
        return f"{self.source}:{self.source_id}"
