from datetime import UTC, datetime

from alore.jobs import Job


def job(**pay) -> Job:
    return Job(
        source="himalayas", source_id="1", url="u", title="Backend Engineer", company="X",
        description="d", posted_at=datetime(2026, 12, 1, tzinfo=UTC), **pay,
    )


def test_pay_shown_as_monthly_usd():
    assert job(salary_max=60000, salary_currency="USD", salary_period="annual").monthly_usd == 5000
    assert job(salary_max=22, salary_currency="USD", salary_period="hourly").monthly_usd == 3520
    assert job(salary_max=1000, salary_currency="GBP", salary_period="monthly").monthly_usd == 1270


def test_unknown_pay_is_none():
    assert job().monthly_usd is None
    assert job(salary_max=900000, salary_currency="INR", salary_period="annual").monthly_usd is None


def posting(title: str, company: str = "Xperteez") -> Job:
    return Job(
        source="hn", source_id=title, url="u", title=title, company=company,
        description="d", posted_at=datetime(2026, 12, 1, tzinfo=UTC),
    )


def test_same_role_reposted_or_reworded_has_one_fingerprint():
    from alore.jobs import role_fingerprint

    # Real pairs from the database: emoji, location and order of words differ.
    assert role_fingerprint(posting("Sr. Full-Stack Software Engineer | Global, Remote - Contract")) == \
        role_fingerprint(posting("🌍 Sr. Full-Stack Software Engineer, Remote- Contract"))
    assert role_fingerprint(posting("Senior Engineer | Remote", "Odoo")) == \
        role_fingerprint(posting("Senior Engineer | Remote (EU)", "Odoo"))


def test_different_roles_keep_different_fingerprints():
    from alore.jobs import role_fingerprint

    rise = "Rise Data Labs"
    assert role_fingerprint(posting("AI Training Specialist - Python Developer", rise)) != \
        role_fingerprint(posting("AI Training Specialist - Python/Typescript Engineer", rise))
    # Same title at two companies is two jobs.
    assert role_fingerprint(posting("Backend Engineer", "Acme")) != \
        role_fingerprint(posting("Backend Engineer", "Globex"))
