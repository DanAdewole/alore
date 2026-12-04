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
