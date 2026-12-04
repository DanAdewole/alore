"""SQLite storage: remembers every job seen, so nothing is checked or alerted twice.

All queries use parameters; job text never becomes part of the SQL.
"""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from alore.jobs import Job
from alore.rules import RuleResult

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
