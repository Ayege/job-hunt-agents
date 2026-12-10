"""Markdown digest of the pipeline: what's new, what to apply to, what's waiting on you."""
from __future__ import annotations

import json
from datetime import date

from ..domain.rules import safe_url
from ..infra import db
from ..infra.config import Settings
from ..services.links import verify_links
from .tracker import VISA_LABELS, near_misses

_MD_SPECIAL = str.maketrans({c: "\\" + c for c in "\\`*_[]<>|"})
_URL_UNSAFE = str.maketrans({" ": "%20", "(": "%28", ")": "%29", "<": "%3C", ">": "%3E", "\\": "%5C"})


def md(value: object) -> str:
    """Untrusted text (job feeds, agent notes) as inert Markdown: no links, images, HTML or table
    breaks. The digest is published to the GitHub Actions run summary, so it must not render markup
    an attacker put in a job title."""
    return " ".join(str(value if value is not None else "").split()).translate(_MD_SPECIAL)


def build(settings: Settings, verify: bool = True) -> str:
    conn = db.connect(settings.db_path)
    if verify:   # never list a job without re-checking that its link still works
        verify_links(settings, db.by_status(conn, "shortlisted", 25) + db.by_status(conn, "drafted", 25))
    counts = db.counts(conn)
    lines = [f"# Job hunt digest — {date.today().isoformat()}", "",
             "Pipeline: " + " · ".join(f"{k} {v}" for k, v in sorted(counts.items())), ""]
    lines += _shortlist(conn)
    near_miss = settings.hunt["thresholds"]["near_miss"]
    if verify:
        verify_links(settings, near_misses(conn, near_miss))
    lines += _worth_a_look(conn, near_miss) + _drafted(conn) + _closed(conn) + _applied(conn)
    return "\n".join(lines) + "\n"


def _shortlist(conn) -> list[str]:
    rows = db.by_status(conn, "shortlisted", 25)
    lines = ["## Shortlist: ready to draft", ""]
    if not rows:
        return lines + ["_Nothing new cleared the bar. Lower `shortlist_min_score` or add sources._"]
    lines += ["Every link below was checked just now and opens the application directly.", "",
              *_job_table(rows), "", "Draft one with `jobhunt draft <id>`.", ""]
    for r in rows[:10]:
        reasons = json.loads(r["fit_reasons"] or "[]")
        gaps = json.loads(r["fit_gaps"] or "[]")
        lines.append(f"**{md(r['title'])} — {md(r['company'])}** (`{r['id']}`)")
        if reasons:
            lines.append("- Why: " + "; ".join(md(x) for x in reasons))
        if gaps:
            lines.append("- Gaps: " + "; ".join(md(x) for x in gaps))
        if r["visa_evidence"]:
            lines.append(f"- Visa: {md(r['visa_evidence'])}")
        lines.append("")
    return lines


def _worth_a_look(conn, min_fit: int) -> list[str]:
    rows = near_misses(conn, min_fit)
    if not rows:
        return []
    return ["## Worth a look: just under the bar at employers that sponsor", "", *_job_table(rows),
            "", "Draft any of these with `jobhunt draft <id>` if the gaps look closable.", ""]


def _drafted(conn) -> list[str]:
    rows = db.by_status(conn, "drafted", 25)
    if not rows:
        return []
    return ["## Drafted: review and submit yourself", "",
            *(f"- `{r['id']}` {md(r['title'])} — {md(r['company'])} · {_apply(r)} → "
              f"`output/{r['id']}/` then `jobhunt mark {r['id']} applied`" for r in rows), ""]


def _closed(conn) -> list[str]:
    rows = conn.execute(
        """SELECT * FROM jobs WHERE status = 'closed' AND fit_score IS NOT NULL
           AND link_checked_at >= datetime('now', '-7 days') ORDER BY fit_score DESC LIMIT 10""").fetchall()
    if not rows:
        return []
    return ["## Closed since scoring (removed from your list)", "",
            *(f"- {md(r['title'])} — {md(r['company'])} (fit {r['fit_score']}): {md(r['link_reason'])}"
              for r in rows), ""]


def _applied(conn) -> list[str]:
    rows = db.by_status(conn, "applied", 50)
    if not rows:
        return []
    return ["## Applied: follow up after ~10 days", "",
            *(f"- `{r['id']}` {md(r['title'])} — {md(r['company'])} (updated {r['updated_at'][:10]})" for r in rows)]


def _job_table(rows) -> list[str]:
    """Markdown table of jobs with their verified Apply links (every feed value escaped)."""
    return ["| id | fit | visa | role | company | location | apply |", "|---|---|---|---|---|---|---|"] + [
        f"| `{r['id']}` | {r['fit_score']} | {VISA_LABELS.get(r['visa_status'], '?')} "
        f"| {md(r['title'])} | {md(r['company'])} | {md(r['location'])} | {_apply(r)} |" for r in rows]


def _apply(r) -> str:
    url = safe_url(r["apply_url"]) if r["link_status"] == "open" else None
    if url:
        via = " (via Arbeitnow)" if r["source"] == "arbeitnow" else ""
        return f"[Apply]({url.translate(_URL_UNSAFE)}){via}"
    return f"⚠ link not verified ({md(r['link_reason'] or 'network error')}); retried next run"
