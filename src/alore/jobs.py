"""The one shape every collector produces, whatever the source."""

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
