"""Free rule filters: they run before any AI call.

Rules only reject what is clearly ineligible. Anything unclear passes on to the
AI check, because losing a good job costs more than one extra AI call.
"""

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel

from alore.jobs import Job

HOME_COUNTRY = "Nigeria"
MAX_AGE_DAYS = 30  # HN threads run a month
MIN_MONTHLY_USD = 1000

# --- word lists ----------------------------------------------------------------

# Words that mean "open to someone in Nigeria", or at least "maybe": leave to the AI.
_OPEN = re.compile(
    r"\b(worldwide|anywhere|global(ly)?|international|emea|africa|nigeria|lagos|"
    r"any (country|location|time ?zone)|gmt|utc|wat|cet|cest)\b"
    r"|\b(europe(an)?|eu)\b[^|)]{0,20}\b(time ?zones?|hours|tz)\b",
    re.I,
)
# Places and US time zones that, next to "remote", mean the job is limited to them.
_RESTRICTED_WORDS = re.compile(
    r"\b(united states|america|americas|canada|united kingdom|britain|europe|"
    r"latin america|asia|india|australia|new zealand|east coast|west coast|eastern|pacific)\b",
    re.I,
)
# Short codes only count in capitals, so "work with us" is not read as "US".
_RESTRICTED_CODES = re.compile(
    r"(?<![\w.])(US|USA|U\.S\.A?\.?|UK|EU|EEA|LATAM|APAC|EST|EDT|PST|PDT|CST|CDT|MST|ET|PT|CT)(?![\w])"
)
# Phrases in the body that limit who can apply, whatever the header says.
_BODY_RESTRICTED = re.compile(
    r"\b(us[- ]based (applicants|candidates) only|"
    r"(must|need to|required to) (be )?(located|based|reside|live) in the (us|u\.s\.|united states|uk|united kingdom)|"
    r"(only|exclusively) (open|available) to (candidates|applicants|residents) (in|of|from) the (us|u\.s\.|united states|uk)|"
    r"(us|u\.s\.) citizens?(hip)? (only|required)|"
    r"must be (legally )?authori[sz]ed to work in the (us|u\.s\.|united states|uk|united kingdom)|"
    r"security clearance)\b",
    re.I,
)
# Not "AI" alone: "AI Sales Rep" and "Physics PhD - AI Trainer" are not software roles.
_TECH_TITLE = re.compile(
    r"engineer|developer|programmer|backend|back-end|full[- ]?stack|python|django|fastapi|"
    r"software|devops|\bsre\b|platform|infrastructure|\bml\b|machine learning|coding|"
    r"architect|tech(nical)? lead|\bcto\b",
    re.I,
)
# "Engineer" in other fields.
_OTHER_ENGINEERING = re.compile(
    r"mechanical|structural|nuclear|civil|chemical|cad design|fpga|physic|chemist|"
    r"biolog|genomic|actuar|mathematic",
    re.I,
)
# Roles that are clearly not building software, unless the title also says engineer/developer.
_NON_TECH_ROLE = re.compile(
    r"\bsales\b|marketing|growth|recruit|account (exec|manager)|evangelist|creator|copywrit|"
    r"customer success|appointment setter|affiliate|\bsdr\b|\bbdr\b|designer|scientist",
    re.I,
)
_BUILDER = re.compile(r"engineer|developer|programmer", re.I)
# Remote is only partial or an exception.
_NOT_FULLY_REMOTE = re.compile(
    r"not remote|\bonsite\b|\bon-site\b|in[- ]person|\bhybrid\b|some remote|"
    r"potentially remote|remote for exception",
    re.I,
)
_INTERN = re.compile(r"\bintern(ship)?s?\b", re.I)
# Stacks outside the profile; a title naming one (without Python) is not a fit.
_OFF_STACK = re.compile(
    r"\.net\b|\bc#|c\+\+|\bjava\b(?!script)|\bios\b|\bandroid\b|\bswift\b|\bkotlin\b|"
    r"\bunity\b|\bunreal\b|salesforce|\bsap\b|\bphp\b|\bruby\b|\brails\b|\belixir\b|"
    r"\bscala\b|\brust\b|\bflutter\b",
    re.I,
)
_TOO_SENIOR = re.compile(
    r"\b(principal|staff|director|vp|vice president|head of|chief|distinguished)\b", re.I
)
_PYTHON = re.compile(r"\bpython\b", re.I)
# A title listing several roles ("Backend, ML, DevOps") is left to the AI.
_MULTI_ROLE = re.compile(r"[,/|&;]| and ", re.I)

AI_TRAINING_COMPANIES = {
    "mercor", "micro1", "invisible technologies", "turing", "alignerr", "outlier",
    "dataannotation", "data annotation", "scale ai", "remotasks", "appen", "toloka",
    "rise data labs", "prolific", "surge ai",
}
_AI_TRAINING_TITLE = re.compile(
    r"ai trainer|ai training|ai tutor|data annotat|\brlhf\b|llm evaluation|model evaluation", re.I
)

# Rough rates to compare pay. Other currencies count as "not paid in hard currency".
USD_PER = {"USD": 1.0, "GBP": 1.27, "EUR": 1.08, "CAD": 0.73, "AUD": 0.66, "CHF": 1.13, "SGD": 0.75}
# Multiply pay for one period by this to get pay for a month (160 working hours).
TO_MONTHLY = {"annual": 1 / 12, "yearly": 1 / 12, "monthly": 1, "weekly": 4.33, "daily": 21, "hourly": 160}


class RuleResult(BaseModel):
    passed: bool
    reason: str = ""  # why it was rejected
    category: str = "job"  # "job" or "ai_training"


# --- single rules: each returns a rejection reason, or None -------------------


def _role(job: Job) -> str:
    """The role part of a title: HN titles also carry location, pay and links after '|'."""
    return job.title.split("|", 1)[0]


def too_old(job: Job, now: datetime) -> str | None:
    if job.posted_at < now - timedelta(days=MAX_AGE_DAYS):
        return f"older than {MAX_AGE_DAYS} days"
    return None


def country_list_excludes_home(job: Job) -> str | None:
    if job.allowed_countries and HOME_COUNTRY not in job.allowed_countries:
        return f"{HOME_COUNTRY} not in allowed countries"
    return None


def remote_restricted(job: Job) -> str | None:
    """Read the parts of the title/header that mention remote work."""
    header = f"{job.title} | {job.location}"
    segments = [s for s in header.split("|") if "remote" in s.lower()]
    if job.source == "hn" and not segments:
        return "not remote"
    for seg in segments:
        if _OPEN.search(seg):
            continue  # e.g. "REMOTE (Worldwide) or ONSITE": the remote option is open
        if m := _NOT_FULLY_REMOTE.search(seg):
            return f"not fully remote ({m.group(0)})"
        if m := _RESTRICTED_WORDS.search(seg) or _RESTRICTED_CODES.search(seg):
            return f"remote limited to {m.group(0)}"
    return None


def body_restricted(job: Job) -> str | None:
    if m := _BODY_RESTRICTED.search(job.description):
        return f"says '{m.group(0)}'"
    return None


def not_tech_role(job: Job) -> str | None:
    if m := _OTHER_ENGINEERING.search(_role(job)):
        return f"not a software role ({m.group(0)})"
    if (m := _NON_TECH_ROLE.search(job.title)) and not _BUILDER.search(job.title):
        return f"not a software role ({m.group(0)})"
    # A header with '|' may hold the role anywhere, or not at all: leave that to the AI.
    if "|" not in job.title and not _TECH_TITLE.search(job.title):
        return "not a software role"
    return None


def off_stack(job: Job) -> str | None:
    role = _role(job)
    if _PYTHON.search(role):
        return None
    if m := _OFF_STACK.search(role):
        return f"stack outside profile ({m.group(0)})"
    return None


def wrong_level(job: Job) -> str | None:
    role = _role(job)
    if _MULTI_ROLE.search(role):
        return None  # several roles listed; one may fit
    if m := _TOO_SENIOR.search(role):
        return f"too senior ({m.group(0)})"
    if _INTERN.search(role):
        return "internship"
    return None


def monthly_usd(job: Job) -> float | None:
    """Best pay figure in USD a month, or None when the source gives none."""
    amount = job.salary_max or job.salary_min
    if not amount:
        return None
    rate = USD_PER.get(job.salary_currency.upper())
    factor = TO_MONTHLY.get(job.salary_period.lower())
    if rate is None or factor is None:
        return None
    return amount * rate * factor


def low_pay(job: Job) -> str | None:
    if (job.salary_max or job.salary_min) and job.salary_currency:
        if job.salary_currency.upper() not in USD_PER:
            return f"pays in {job.salary_currency}"
    pay = monthly_usd(job)
    if pay is not None and pay < MIN_MONTHLY_USD:
        return f"pays about ${pay:,.0f}/month"
    return None


def category(job: Job) -> str:
    if job.company.strip().lower() in AI_TRAINING_COMPANIES or _AI_TRAINING_TITLE.search(job.title):
        return "ai_training"
    return "job"


RULES: list[Callable[[Job], str | None]] = [
    country_list_excludes_home,
    remote_restricted,
    body_restricted,
    not_tech_role,
    off_stack,
    wrong_level,
    low_pay,
]


def check(job: Job, now: datetime | None = None) -> RuleResult:
    cat = category(job)
    reason = too_old(job, now or datetime.now(UTC))
    for rule in RULES:
        if reason:
            break
        reason = rule(job)
    return RuleResult(passed=reason is None, reason=reason or "", category=cat)
