"""Which rows the trackers show, shared by the Excel and HTML views."""
from __future__ import annotations

from ..domain.rules import is_excluded
from ..infra import db

XLSX_NAME = "applications.xlsx"
SHEET = "Applications"
HEADERS = ["Status", "Fit", "Visa", "ATS", "Eval", "Verdict", "Role", "Company", "Location", "Apply", "CV (PDF)", "CV (Word)",
           "Cover letter (PDF)", "Applied on", "Link checked", "Notes", "Job ID"]
EDITABLE = {"Status", "Notes"}
STATUS_CHOICES = ["triaged", "shortlisted", "drafted", "applied", "interview", "offer", "rejected", "skipped"]
TRACKED = ["shortlisted", "drafted", "applied", "interview", "offer", "rejected"]
# How each visa assessment reads in the HTML page and the digest.
VISA_LABELS = {"yes": "✅ sponsors", "likely": "🟢 likely", "unclear": "❔ unclear", "no": "⛔ no"}


def near_misses(conn, min_fit: int = 60) -> list:
    """Scored just under the bar but the employer sponsors: worth a human look ("triaged" rows)."""
    rows = conn.execute(
        """SELECT * FROM jobs WHERE status = 'triaged' AND fit_score >= ? AND visa_status IN ('yes', 'likely')
           AND link_status = 'open' ORDER BY fit_score DESC LIMIT 60""", (min_fit,)).fetchall()
    return unique(rows)[:25]


def excluded(r, names) -> bool:
    return is_excluded(r["company"], f"{r['url'] or ''} {r['apply_url'] or ''}", names)


def posting_keys(r) -> set:
    """Identity of a posting across sources: its apply link (without query) and title + company."""
    link = (r["apply_url"] or r["url"] or "").split("?")[0].rstrip("/").lower()
    return {k for k in (link, ((r["title"] or "").strip().lower(), (r["company"] or "").strip().lower())) if k}


def not_already_handled(conn, rows) -> list:
    """Drop rows whose posting is already drafted, applied or further along under another id."""
    done: set = set()
    for r in conn.execute("SELECT * FROM jobs WHERE status IN ('drafted','applied','interview','offer','rejected')"):
        done |= posting_keys(r)
    return [r for r in rows if not (posting_keys(r) & done)]


def unique(rows, excluded_names=()) -> list:
    """The same posting can arrive from two sources (a company board and a feed): show it once.
    Companies listed in exclude_companies never appear."""
    seen, out = set(), []
    for r in rows:
        if excluded(r, excluded_names):
            continue
        key = (r["apply_url"] or r["url"] or "").split("?")[0].rstrip("/").lower() or r["id"]
        alt = ((r["title"] or "").strip().lower(), (r["company"] or "").strip().lower())
        if key in seen or alt in seen:
            continue
        seen.update({key, alt})
        out.append(r)
    return out




def tracked_rows(settings) -> list:
    """Applications plus 'worth a look' jobs, de-duplicated, excluded companies removed,
    sorted by status then evaluation then fit. Both tracker views use this."""
    conn = db.connect(settings.db_path)
    rows = unique([r for st in TRACKED for r in db.by_status(conn, st, 500)]
                  + near_misses(conn, settings.hunt["thresholds"]["near_miss"]),
                  settings.excluded_companies)
    order = TRACKED + ["triaged"]
    rows.sort(key=lambda r: (order.index(r["status"]), -(r["eval_score"] or 0), -(r["fit_score"] or 0)))
    return rows
