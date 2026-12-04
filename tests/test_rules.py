"""Rule filters, checked against cases taken from real postings."""

from datetime import UTC, datetime, timedelta

import pytest

from alore.jobs import Job
from alore.rules import check, monthly_usd

NOW = datetime(2026, 12, 4, tzinfo=UTC)


def hn(header: str, body: str = "We use Python.", days_old: int = 1) -> Job:
    company, _, title = header.partition(" | ")
    return Job(
        source="hn", source_id="1", url="u", title=title, company=company,
        description=f"{header}\n{body}", posted_at=NOW - timedelta(days=days_old),
    )


def him(title: str, company: str = "X Labs", **extra) -> Job:
    fields = dict(
        source="himalayas", source_id="1", url="u", title=title, company=company,
        description="Build things.", posted_at=NOW, location="Remote",
        allowed_countries=["Kenya", "Nigeria"],
    )
    fields.update(extra)
    return Job(**fields)


# HN headers that must pass on to the AI check.
@pytest.mark.parametrize("header", [
    "Enveritas | Backend Software Engineer | Remote (Global) | https://enveritas.org/jobs/",
    "Mastra | AI Engineer | REMOTE (AMER or EMEA time zones) | Full-time",
    "StaysUp | AI Engineer / Founding Engineer | REMOTE (2h CET overlap) | Full-time/Contract",
    "FUTO | https://futo.tech/ | Austin, TX | REMOTE(Worldwide) or ONSITE | Full Time",
    "Grist Labs | Software Engineer | Full-time | NYC OR REMOTE | $100k-$120k + equity",
    "Checkly | https://www.checklyhq.com | REMOTE | Full-time",  # role unclear: AI decides
    "Acme | Backend Engineer | Remote, come work with us",  # "us" is not "US"
])
def test_hn_open_or_unclear_posts_pass(header):
    assert check(hn(header), NOW).passed


# HN headers that are clearly not for someone in Nigeria, or not a fit.
@pytest.mark.parametrize("header, reason", [
    ("Shepherd | ONSITE | San Francisco, CA & New York City, NY", "not remote"),
    ("Sumble | Multiple Roles | Remote (US) | Full-time", "remote limited to US"),
    ("Hightouch | Multiple Roles | Remote (US or Canada) | Full-time", "remote limited to"),
    ("Confidential | Remote (EU) | Full time", "remote limited to EU"),
    ("Tasig | Founding engineer | REMOTE (US; East Coast time preferred)", "remote limited to"),
    ("ClearWatt | Product Engineer | London, UK | ONSITE (in person, not remote)", "not fully remote"),
    ("Paramark | Software Engineer | San Francisco HYBRID (3 days/wk) or REMOTE (US)", "not fully remote"),
    ("Pulse | Commission-only appointment setter | REMOTE", "not a software role"),
    ("Topcalls | Independent Sales Rep, AI Voice Calling Software | REMOTE", "not a software role"),
])
def test_hn_ineligible_posts_rejected(header, reason):
    result = check(hn(header), NOW)
    assert not result.passed and reason in result.reason


def test_body_restriction_overrides_header():
    job = hn("Pinterest | Sr Software Engineer | Remote", body="US based applicants only.")
    assert "US based applicants only" in check(job, NOW).reason


def test_old_posts_rejected():
    assert "older than" in check(hn("Acme | Engineer | Remote (Global)", days_old=40), NOW).reason


@pytest.mark.parametrize("title, reason", [
    ("Senior Backend Engineer II (.NET)", "stack outside profile"),
    ("Senior Software Engineer – C++ (LLM Evaluation)", "stack outside profile"),
    ("Mechanical Engineering Expert, Remote - Contract", "not a software role"),
    ("Econometrics Instructor", "not a software role"),
    ("Principal Platform Engineer", "too senior"),
    ("Machine Learning Engineer (Intern)", "internship"),
])
def test_himalayas_titles_rejected(title, reason):
    assert reason in check(him(title), NOW).reason


@pytest.mark.parametrize("title", [
    "Remote Backend Django Engineer – AI & Algorithmic Systems",
    "Senior Full Stack Engineer",
    "Python Developer (Django/.NET migration)",  # mentions .NET but also Python
])
def test_himalayas_fitting_titles_pass(title):
    assert check(him(title), NOW).passed


def test_country_list_without_nigeria_rejected():
    job = him("Backend Engineer", allowed_countries=["United States", "Canada"])
    assert "Nigeria not in allowed countries" in check(job, NOW).reason


def test_ai_training_gigs_pass_but_are_flagged():
    gig = check(him("AI Training Specialist - Python Developer", company="Rise Data Labs"), NOW)
    assert gig.passed and gig.category == "ai_training"
    assert check(him("Senior Software Engineer", company="micro1"), NOW).category == "ai_training"
    assert check(him("Senior Software Engineer"), NOW).category == "job"


def test_pay_converted_to_monthly_usd():
    annual = him("Backend Engineer", salary_max=60000, salary_currency="USD", salary_period="annual")
    hourly = him("Backend Engineer", salary_max=22, salary_currency="USD", salary_period="hourly")
    pounds = him("Backend Engineer", salary_max=1000, salary_currency="GBP", salary_period="monthly")
    assert monthly_usd(annual) == 5000
    assert monthly_usd(hourly) == 3520
    assert monthly_usd(pounds) == 1270
    assert monthly_usd(him("Backend Engineer")) is None


@pytest.mark.parametrize("extra, reason", [
    (dict(salary_max=8000, salary_currency="USD", salary_period="annual"), "pays about $667/month"),
    (dict(salary_max=900000, salary_currency="INR", salary_period="annual"), "pays in INR"),
])
def test_low_or_local_currency_pay_rejected(extra, reason):
    assert check(him("Backend Engineer", **extra), NOW).reason == reason


def test_unknown_pay_passes():
    assert check(him("Backend Engineer"), NOW).passed
