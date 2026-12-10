"""SQLite application tracker. One row per job; the status column is the pipeline.

    new -> filtered_out                 (pre-filter rejected it, no AI spent)
    new -> triaged -> shortlisted       (agents scored it and it cleared the bar)
    shortlisted -> drafted -> applied -> interview -> offer | rejected
    any pre-applied status -> closed    (link checker: posting gone or no direct apply link)
"""
from __future__ import annotations

import contextlib
import json
import sqlite3
from pathlib import Path

from ..domain.models import STATUSES, Job

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id            TEXT PRIMARY KEY,
    source        TEXT NOT NULL,
    title         TEXT NOT NULL,
    company       TEXT,
    location      TEXT,
    url           TEXT,
    description   TEXT,
    remote        INTEGER DEFAULT 0,
    posted_at     TEXT,
    visa_hint     INTEGER,
    status        TEXT NOT NULL DEFAULT 'new',
    filter_reason TEXT,
    visa_status   TEXT,          -- yes | likely | unclear | no
    visa_evidence TEXT,
    fit_score     INTEGER,
    fit_reasons   TEXT,          -- JSON list
    fit_gaps      TEXT,          -- JSON list
    notes         TEXT,
    first_seen    TEXT DEFAULT (date('now')),
    updated_at    TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_status ON jobs(status);
"""

# Versioned migrations, applied in order and recorded in PRAGMA user_version. Never edit a released
# step: append a new one. Steps are idempotent so older databases (pre-versioning) upgrade cleanly.
MIGRATIONS: list[tuple[str, list[tuple[str, str]]]] = [
    ("link checks", [("link_status", "TEXT"), ("apply_url", "TEXT"), ("link_reason", "TEXT"),
                     ("link_checked_at", "TEXT")]),
    ("applied date", [("applied_at", "TEXT")]),
    ("independent evaluation", [("eval_score", "INTEGER"), ("eval_verdict", "TEXT"), ("eval_json", "TEXT")]),
    ("guardrail flags", [("security_flags", "TEXT")]),
]
SCHEMA_VERSION = len(MIGRATIONS)
_ready: set[str] = set()


def _migrate(conn: sqlite3.Connection) -> None:
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    if current >= SCHEMA_VERSION:
        return
    have = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)")}
    for _name, columns in MIGRATIONS[current:]:
        for col, kind in columns:
            if col not in have:
                conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} {kind}")
                have.add(col)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()


def connect(path: Path) -> sqlite3.Connection:
    """Open the tracker: WAL journaling and a busy timeout so concurrent commands don't collide,
    schema and migrations applied once per process."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")
    key = str(path.resolve())
    if key not in _ready:
        with contextlib.suppress(sqlite3.OperationalError):   # another process holds a lock: keep the mode
            conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_updated ON jobs(updated_at)")
        _migrate(conn)
        _ready.add(key)
    return conn


def backup(conn: sqlite3.Connection, target: Path) -> Path:
    """Consistent online backup (safe while other commands are running)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    dest = sqlite3.connect(target)
    with dest:
        conn.backup(dest)
    dest.close()
    return target


def purge(conn: sqlite3.Connection, closed_days: int, filtered_days: int) -> dict[str, int]:
    """Retention: delete closed and filtered-out jobs older than the given ages. Applied, drafted,
    interview and offer records are never purged automatically."""
    done = {}
    for status, days in (("closed", closed_days), ("filtered_out", filtered_days)):
        cur = conn.execute("DELETE FROM jobs WHERE status = ? AND updated_at < datetime('now', ?)",
                           (status, f"-{int(days)} days"))
        done[status] = cur.rowcount
    conn.commit()
    conn.execute("VACUUM")
    return done


def upsert_new(conn: sqlite3.Connection, jobs: list[Job]) -> int:
    """Insert jobs we have never seen. Returns how many were new."""
    before = conn.total_changes
    conn.executemany(
        """INSERT OR IGNORE INTO jobs
           (id, source, title, company, location, url, description, remote, posted_at, visa_hint)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        [(j.id, j.source, j.title, j.company, j.location, j.url, j.description,
          int(j.remote), j.posted_at, None if j.visa_hint is None else int(j.visa_hint))
         for j in jobs],
    )
    conn.commit()
    return conn.total_changes - before


def set_status(conn: sqlite3.Connection, job_id: str, status: str, **fields) -> None:
    if status not in STATUSES:
        raise ValueError(f"Unknown status {status!r}. Use one of: {', '.join(STATUSES)}")
    cols = {"status": status, **fields}
    assignments = ", ".join(f"{k} = ?" for k in cols)
    conn.execute(
        f"UPDATE jobs SET {assignments}, updated_at = datetime('now') WHERE id = ?",  # noqa: S608  # nosec B608 - internal column names; values are bound
        [*cols.values(), job_id],
    )
    conn.commit()


def save_visa(conn: sqlite3.Connection, job_id: str, visa_status: str, evidence: str) -> None:
    conn.execute(
        "UPDATE jobs SET visa_status = ?, visa_evidence = ?, updated_at = datetime('now') WHERE id = ?",
        (visa_status, evidence, job_id),
    )
    conn.commit()


def save_fit(conn: sqlite3.Connection, job_id: str, score: int,
             reasons: list[str], gaps: list[str]) -> None:
    conn.execute(
        """UPDATE jobs SET fit_score = ?, fit_reasons = ?, fit_gaps = ?,
           updated_at = datetime('now') WHERE id = ?""",
        (score, json.dumps(reasons), json.dumps(gaps), job_id),
    )
    conn.commit()


def save_link(conn: sqlite3.Connection, job_id: str, link_status: str, apply_url: str,
              reason: str) -> None:
    """Record a link check. Closed or indirect jobs leave the pipeline (status 'closed')
    unless you've already applied; network errors change nothing and are retried."""
    conn.execute(
        """UPDATE jobs SET link_status = ?, apply_url = ?, link_reason = ?,
           link_checked_at = datetime('now'), updated_at = datetime('now') WHERE id = ?""",
        (link_status, apply_url or None, reason, job_id),
    )
    if link_status in ("closed", "indirect"):
        conn.execute(
            """UPDATE jobs SET status = 'closed' WHERE id = ?
               AND status IN ('new', 'triaged', 'shortlisted', 'drafted')""", (job_id,))
    conn.commit()


def save_evaluation(conn: sqlite3.Connection, job_id: str, score: int, verdict: str, details: dict) -> None:
    conn.execute("UPDATE jobs SET eval_score = ?, eval_verdict = ?, eval_json = ?, updated_at = datetime('now') "
                 "WHERE id = ?", (score, verdict, json.dumps(details, ensure_ascii=False), job_id))
    conn.commit()


def require(conn: sqlite3.Connection, job_id: str) -> sqlite3.Row:
    """Like get(), for jobs that must exist: raises a clear error instead of returning None."""
    row = get(conn, job_id)
    if row is None:
        raise SystemExit(f"No job with id {job_id}")
    return row


def get(conn: sqlite3.Connection, job_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()


def by_status(conn: sqlite3.Connection, status: str, limit: int = 1000) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM jobs WHERE status = ? ORDER BY fit_score DESC, first_seen DESC LIMIT ?",
        (status, limit),
    ).fetchall()


def unfiltered(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM jobs WHERE status = 'new' AND filter_reason IS NULL").fetchall()


def ready_for_triage(conn: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT * FROM jobs WHERE status = 'new' AND filter_reason = 'passed'
           ORDER BY visa_hint DESC, first_seen DESC LIMIT ?""",
        (limit,),
    ).fetchall()


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status").fetchall()
    return {r["status"]: r["n"] for r in rows}
