"""SQLite storage: remembers every job seen, so nothing is checked or alerted twice.

All queries use parameters; job text never becomes part of the SQL.
"""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from alore.jobs import Job
from alore.rules import RuleResult
from alore.screen import Verdict

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    key         TEXT PRIMARY KEY,   -- source:source_id
    source      TEXT NOT NULL,
    first_seen  TEXT NOT NULL,      -- ISO time, UTC
    data        TEXT NOT NULL,      -- the Job as JSON
    category    TEXT NOT NULL DEFAULT 'job',
    rule_passed INTEGER,            -- 1 passed, 0 rejected, NULL not checked
    rule_reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS ai_checks (
    key         TEXT PRIMARY KEY REFERENCES jobs(key),
    checked_at  TEXT NOT NULL,
    model       TEXT NOT NULL,
    verdict     TEXT NOT NULL       -- the Verdict as JSON
);
CREATE TABLE IF NOT EXISTS news_seen (
    url         TEXT PRIMARY KEY,   -- a news article already read by the funding watch
    seen_at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS duplicates (
    key         TEXT PRIMARY KEY REFERENCES jobs(key),
    same_as     TEXT NOT NULL,      -- the key of the job that was alerted instead
    found_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alerts (
    key         TEXT PRIMARY KEY REFERENCES jobs(key),
    sent_at     TEXT NOT NULL
);
"""


class Store:
    def __init__(self, path: Path | str):
        self.conn = sqlite3.connect(path)
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def add_new(self, jobs: list[Job]) -> list[Job]:
        """Save jobs not seen before and return only those."""
        now = datetime.now(UTC).isoformat()
        new = []
        with self.conn:
            for job in jobs:
                cur = self.conn.execute(
                    "INSERT OR IGNORE INTO jobs (key, source, first_seen, data) VALUES (?, ?, ?, ?)",
                    (job.key, job.source, now, job.model_dump_json()),
                )
                if cur.rowcount:
                    new.append(job)
        return new

    def save_rule_result(self, job: Job, result: RuleResult) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE jobs SET category = ?, rule_passed = ?, rule_reason = ? WHERE key = ?",
                (result.category, int(result.passed), result.reason, job.key),
            )

    def all_jobs(self) -> list[Job]:
        rows = self.conn.execute("SELECT data FROM jobs ORDER BY first_seen").fetchall()
        return [Job.model_validate_json(data) for (data,) in rows]

    def passed(self, category: str | None = None) -> list[Job]:
        sql = "SELECT data FROM jobs WHERE rule_passed = 1"
        params: tuple = ()
        if category:
            sql += " AND category = ?"
            params = (category,)
        rows = self.conn.execute(sql + " ORDER BY first_seen DESC", params).fetchall()
        return [Job.model_validate_json(data) for (data,) in rows]

    def needs_ai_check(self) -> list[Job]:
        """Jobs that passed the rules but have no AI verdict yet, oldest first."""
        rows = self.conn.execute(
            """SELECT j.data FROM jobs j
               WHERE j.rule_passed = 1
                 AND NOT EXISTS (SELECT 1 FROM ai_checks a WHERE a.key = j.key)
               ORDER BY j.first_seen""",
        ).fetchall()
        return [Job.model_validate_json(data) for (data,) in rows]

    def save_verdict(self, job: Job, verdict: Verdict, model: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO ai_checks (key, checked_at, model, verdict) VALUES (?, ?, ?, ?)",
                (job.key, datetime.now(UTC).isoformat(), model, verdict.model_dump_json()),
            )

    def screened(self) -> list[tuple[Job, str, Verdict]]:
        """(job, category, verdict) for jobs that pass the rules and have a verdict."""
        rows = self.conn.execute(
            """SELECT j.data, j.category, a.verdict FROM jobs j
               JOIN ai_checks a ON a.key = j.key
               WHERE j.rule_passed = 1""",
        ).fetchall()
        return [
            (Job.model_validate_json(d), cat, Verdict.model_validate_json(v)) for d, cat, v in rows
        ]

    def to_alert(self, min_match: int) -> list[tuple[Job, str, Verdict]]:
        """Checked jobs not yet alerted, not closed to Nigeria, matching at least min_match.

        Best first: higher match, then a clear "yes" for Nigeria, then the newest.
        """
        rows = self.conn.execute(
            """SELECT j.data, j.category, a.verdict FROM jobs j
               JOIN ai_checks a ON a.key = j.key
               WHERE j.rule_passed = 1
                 AND json_extract(a.verdict, '$.nigeria_ok') != 'no'
                 AND json_extract(a.verdict, '$.match') >= ?
                 AND NOT EXISTS (SELECT 1 FROM alerts s WHERE s.key = j.key)
                 AND NOT EXISTS (SELECT 1 FROM duplicates d WHERE d.key = j.key)
               ORDER BY json_extract(a.verdict, '$.match') DESC,
                        json_extract(a.verdict, '$.nigeria_ok') = 'yes' DESC,
                        j.first_seen DESC""",
            (min_match,),
        ).fetchall()
        return [
            (Job.model_validate_json(d), cat, Verdict.model_validate_json(v)) for d, cat, v in rows
        ]

    def mark_alerted(self, job: Job) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR IGNORE INTO alerts (key, sent_at) VALUES (?, ?)",
                (job.key, datetime.now(UTC).isoformat()),
            )

    def find(self, ref: str) -> Job | None:
        """A stored job by its key (e.g. hn:123) or its posting URL."""
        row = self.conn.execute(
            "SELECT data FROM jobs WHERE key = ? OR json_extract(data, '$.url') = ? LIMIT 1", (ref, ref),
        ).fetchone()
        return Job.model_validate_json(row[0]) if row else None

    def unseen_urls(self, urls: list[str]) -> set[str]:
        seen = set()
        for url in urls:
            if self.conn.execute("SELECT 1 FROM news_seen WHERE url = ?", (url,)).fetchone():
                seen.add(url)
        return set(urls) - seen

    def mark_seen(self, urls: list[str]) -> None:
        now = datetime.now(UTC).isoformat()
        with self.conn:
            self.conn.executemany("INSERT OR IGNORE INTO news_seen (url, seen_at) VALUES (?, ?)",
                                  [(u, now) for u in urls])

    def alerted_jobs(self) -> list[Job]:
        rows = self.conn.execute("SELECT j.data FROM jobs j JOIN alerts a ON a.key = j.key").fetchall()
        return [Job.model_validate_json(d) for (d,) in rows]

    def mark_duplicate(self, job: Job, same_as: Job) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR IGNORE INTO duplicates (key, same_as, found_at) VALUES (?, ?, ?)",
                (job.key, same_as.key, datetime.now(UTC).isoformat()),
            )

    def is_duplicate(self, job: Job) -> bool:
        return self.conn.execute("SELECT 1 FROM duplicates WHERE key = ?", (job.key,)).fetchone() is not None
