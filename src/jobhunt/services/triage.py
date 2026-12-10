"""Scoring jobs. CODE orchestrates: Python loops over jobs; for each one the fit scorer runs and,
depending on hunt.triage.visa_check, the visa analyst runs alongside it ("always") or only when the
fit score makes the job worth it ("after_fit", the cheaper default: the visa analyst searches the
web and costs more). Predictable cost, easy to test.
"""
from __future__ import annotations

import asyncio

from ..agents import catalog
from ..agents.runtime import RunResult, run
from ..domain.guardrails import detect_injection
from ..domain.rules import posting_text, relevance, written_in_german
from ..infra import audit, db
from ..infra.config import Settings
from ..infra.logging_setup import progress
from .links import verify_links


async def _triage_one(settings: Settings, row, verbose: bool) -> float:
    posting = posting_text(row, settings.description_chars)
    opts = settings.hunt["triage"]
    hits = detect_injection(f"{row['title']}\n{row['description'] or ''}")
    if hits:   # input guardrail: record it; the agents are told to treat it as a red flag
        conn0 = db.connect(settings.db_path)
        conn0.execute("UPDATE jobs SET security_flags = ? WHERE id = ?", ("injection: " + ", ".join(hits), row["id"]))
        conn0.commit()
        audit.record("guardrail", check="prompt_injection", job_id=row["id"], hits=hits)
        progress.warning("! %s posting contains possible prompt injection: %s", row["id"], ", ".join(hits))
    label = f"{row['id']} {row['title'][:40]}"
    # Stable content (the CV) first, the job last: providers cache the shared prefix across jobs.
    fit_prompt = f"CANDIDATE CV:\n{settings.cv_text}\n\nJOB:\n{posting}"
    visa_prompt = f"Assess visa sponsorship for this job.\n\n{posting}"
    conn = db.connect(settings.db_path)
    if opts.get("visa_check", "after_fit") == "always":
        visa, fit = await asyncio.gather(
            run(catalog.visa_analyst(settings.profile, row["id"]), visa_prompt, settings, verbose),
            run(catalog.fit_scorer(settings.profile, row["id"]), fit_prompt, settings, verbose))
    else:
        fit = await run(catalog.fit_scorer(settings.profile, row["id"]), fit_prompt, settings, verbose)
        scored = db.require(conn, row["id"])["fit_score"]
        if scored is not None and scored >= int(opts.get("visa_check_min_fit", 55)):
            visa = await run(catalog.visa_analyst(settings.profile, row["id"]), visa_prompt, settings, verbose)
        else:
            visa = RunResult(text="skipped: fit below visa_check_min_fit", cost_usd=0.0, ok=True)

    fresh = db.require(conn, row["id"])
    if fresh["fit_score"] is None:
        # The scorer never saved a result (API error, budget hit...). Leave the job as 'new'
        # so the next run retries it instead of silently dropping it.
        progress.warning("! %-52s not scored, will retry next run", label)
        return visa.cost_usd + fit.cost_usd
    score = fresh["fit_score"]
    visa_status = fresh["visa_status"] or "unclear"
    shortlisted = score >= settings.shortlist_min and visa_status != "no"
    db.set_status(conn, row["id"], "shortlisted" if shortlisted else "triaged")
    progress.info("%s %-52s fit %3d  visa %s", "★" if shortlisted else "·", label, score, visa_status)
    return visa.cost_usd + fit.cost_usd


# ---------------------------------------------------------------- link checks (no AI, free)

def pick_live_jobs(settings: Settings, limit: int) -> list:
    """The `limit` most relevant untriaged jobs whose links are verified open right now.
    Postings written in German are set aside (no AI spent) while German is below working level."""
    conn = db.connect(settings.db_path)
    german_ok = "german" not in [l.lower() for l in settings.profile.get("search", {})
                                 .get("languages_you_cannot_work_in_yet", [])]
    queue = []
    for row in db.ready_for_triage(conn, 100_000):
        if not german_ok and written_in_german(row):
            db.set_status(conn, row["id"], "filtered_out", filter_reason="posting written in German")
        else:
            queue.append(row)
    pattern = settings.role_pattern
    queue.sort(key=lambda r: relevance(r, pattern), reverse=True)
    live: list = []
    batch = max(limit * 2, 10)
    for i in range(0, len(queue), batch):
        live += verify_links(settings, queue[i:i + batch])
        if len(live) >= limit:
            break
    return live[:limit]


async def triage(settings: Settings, limit: int = 20, concurrency: int | None = None,
                 verbose: bool = False) -> dict:
    rows = pick_live_jobs(settings, limit)
    if not rows:
        return {"processed": 0, "cost_usd": 0.0}
    sem = asyncio.Semaphore(concurrency or int(settings.hunt["triage"].get("concurrency", 8)))
    spent = 0.0

    async def guarded(row):
        nonlocal spent
        async with sem:
            if spent >= settings.max_budget_usd:   # global budget across all jobs
                return
            spent += await _triage_one(settings, row, verbose)

    await asyncio.gather(*(guarded(r) for r in rows))
    return {"processed": len(rows), "cost_usd": round(spent, 4)}


# ---------------------------------------------------------------- rescore (after a CV change)

async def _rescore_one(settings: Settings, row, verbose: bool) -> tuple[float, int | None, int | None]:
    """Fit scorer only (visa checks are kept), same agent definition as triage."""
    before = row["fit_score"]
    res = await run(catalog.fit_scorer(settings.profile, row["id"]),
                    f"CANDIDATE CV:\n{settings.cv_text}\n\nJOB:\n{posting_text(row, settings.description_chars)}", settings, verbose)
    conn = db.connect(settings.db_path)
    fresh = db.require(conn, row["id"])
    after = fresh["fit_score"]
    if fresh["status"] in ("triaged", "shortlisted"):
        ok = (after or 0) >= settings.shortlist_min and (fresh["visa_status"] or "unclear") != "no"
        db.set_status(conn, row["id"], "shortlisted" if ok else "triaged")
    return res.cost_usd, before, after


async def rescore(settings: Settings, min_fit: int = 45, concurrency: int = 8, verbose: bool = False) -> dict:
    """Re-run only the fit scorer (visa checks are kept) on jobs already scored >= min_fit whose
    links are still open. Drafted/applied jobs get a new score but keep their status."""
    conn = db.connect(settings.db_path)
    rows = conn.execute(
        """SELECT * FROM jobs WHERE fit_score >= ? AND status IN ('triaged', 'shortlisted', 'drafted')
           AND link_status = 'open' ORDER BY fit_score DESC""", (min_fit,)).fetchall()
    sem = asyncio.Semaphore(concurrency)
    spent, moved = 0.0, []

    async def one(row):
        nonlocal spent
        async with sem:
            if spent >= settings.max_budget_usd:
                return
            cost, before, after = await _rescore_one(settings, row, verbose)
            spent += cost
            if before is not None and after is not None and after != before:
                moved.append((after - before, before, after, row["title"], row["company"]))

    await asyncio.gather(*(one(r) for r in rows))
    moved.sort(reverse=True)
    for delta, b, a, t, c in moved[:15]:
        progress.info("  %3d -> %3d (%+d)  %s — %s", b, a, delta, t[:55], c)
    return {"rescored": len(rows), "changed": len(moved),
            "up": sum(1 for m in moved if m[0] > 0), "down": sum(1 for m in moved if m[0] < 0),
            "cost_usd": round(spent, 4)}
