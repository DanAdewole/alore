from datetime import UTC, datetime

from alore.jobs import Job
from alore.rules import RuleResult
from alore.store import Store


def job(source_id: str, title: str = "Backend Engineer") -> Job:
    return Job(
        source="hn", source_id=source_id, url="u", title=title, company="Acme",
        description="text", posted_at=datetime(2026, 12, 1, tzinfo=UTC),
    )


def test_only_new_jobs_are_returned(tmp_path):
    store = Store(tmp_path / "t.db")
    assert [j.key for j in store.add_new([job("1"), job("2")])] == ["hn:1", "hn:2"]
    assert [j.key for j in store.add_new([job("2"), job("3")])] == ["hn:3"]
    store.close()


def test_rule_results_saved_and_queried(tmp_path):
    store = Store(tmp_path / "t.db")
    a, b, c = job("1"), job("2"), job("3")
    store.add_new([a, b, c])
    store.save_rule_result(a, RuleResult(passed=True))
    store.save_rule_result(b, RuleResult(passed=False, reason="not remote"))
    store.save_rule_result(c, RuleResult(passed=True, category="ai_training"))
    assert {j.key for j in store.passed()} == {"hn:1", "hn:3"}
    assert [j.key for j in store.passed("ai_training")] == ["hn:3"]
    store.close()


def test_job_text_cannot_break_sql(tmp_path):
    store = Store(tmp_path / "t.db")
    nasty = job("x'); DROP TABLE jobs; --", title="Robert'); DROP TABLE jobs;--")
    assert store.add_new([nasty]) == [nasty]
    store.save_rule_result(nasty, RuleResult(passed=True))
    assert store.passed()[0].title == nasty.title
    store.close()


def test_all_jobs_returns_everything_stored(tmp_path):
    store = Store(tmp_path / "t.db")
    store.add_new([job("1"), job("2")])
    assert [j.key for j in store.all_jobs()] == ["hn:1", "hn:2"]
    store.close()


def test_ai_verdicts_saved_and_pending_tracked(tmp_path):
    from alore.screen import Verdict

    store = Store(tmp_path / "t.db")
    a, b, c = job("1"), job("2"), job("3")
    store.add_new([a, b, c])
    store.save_rule_result(a, RuleResult(passed=True))
    store.save_rule_result(b, RuleResult(passed=True, category="ai_training"))
    store.save_rule_result(c, RuleResult(passed=False, reason="not remote"))
    assert [j.key for j in store.needs_ai_check()] == ["hn:1", "hn:2"]  # rejected jobs never go to AI

    v = Verdict(nigeria_ok="yes", nigeria_reason="worldwide", pay="$5k", red_flags=[], match=8, match_reason="fit")
    store.save_verdict(a, v, "fake-model")
    assert [j.key for j in store.needs_ai_check()] == ["hn:2"]
    [(saved_job, category, saved)] = store.screened()
    assert saved_job.key == "hn:1" and category == "job" and saved == v

    store.save_rule_result(a, RuleResult(passed=False, reason="rules changed"))
    assert store.screened() == []  # a job the rules now reject leaves the shortlist
    store.close()
