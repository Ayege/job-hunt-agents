"""Step 1 of the pipeline: pull jobs from every source, de-duplicate, pre-filter, store.

Plain Python, no AI. Each source failing on its own never stops the others.
"""
from __future__ import annotations

import logging
import re

from ..domain.models import Job
from ..infra import db, http
from ..infra.config import Settings
from ..sources import arbeitnow, boards, bundesagentur, eures, jobbank, visajobs
from . import prefilter

log = logging.getLogger(__name__)


def gather(settings: Settings) -> list[Job]:
    jobs: list[Job] = []
    on, opt = settings.hunt["sources"], settings.hunt["source_options"]
    search = settings.profile.get("search") or {}
    keywords, countries = search.get("keywords", []), search.get("target_countries", [])
    with http.client() as client:
        if on.get("arbeitnow"):
            _try("arbeitnow", lambda: jobs.extend(arbeitnow.fetch(client, opt["arbeitnow_pages"])))
        if on.get("visajobs"):
            _try("visajobs", lambda: jobs.extend(visajobs.fetch(client)))
        if on.get("bundesagentur"):
            for kw in keywords:
                _try(f"bundesagentur '{kw}'", lambda kw=kw: jobs.extend(
                    bundesagentur.fetch(client, kw, days=opt["bundesagentur_days"])))
        if on.get("eures"):
            _try("eures", lambda: jobs.extend(eures.fetch(client, keywords, countries,
                                                          per_keyword=opt["eures_per_keyword"],
                                                          period=opt["eures_period"])))
        if on.get("jobbank"):
            for url in opt.get("jobbank_searches") or []:
                _try("jobbank", lambda u=url: jobs.extend(jobbank.fetch(
                    client, u, opt["jobbank_max_pages"], opt["jobbank_max_details"])))
        if on.get("company_boards"):
            pattern = settings.role_pattern
            for board in settings.boards:
                name = board.get("name") or board["token"]
                _try(f"{board['ats']}:{board['token']}",
                     lambda b=board, n=name: jobs.extend(boards.fetch_board(client, b["ats"], b["token"], n, pattern)))
    return dedupe_cross_source(jobs)


_NOISE = re.compile(r"\((?:m|f|w|d|x|all genders?|gn|h|v)[/|,\s]*(?:[mfwdxhv][/|,\s]*)*\)|\*|[^a-z0-9 ]", re.I)


def _key(job: Job) -> tuple[str, str]:
    title = " ".join(_NOISE.sub(" ", job.title.lower()).split())
    company = " ".join(re.sub(r"[^a-z0-9 ]", " ", job.company.lower()).split())
    return title, company


def dedupe_cross_source(jobs: list[Job]) -> list[Job]:
    """EURES re-publishes national job-board postings. Keep one copy per (title, company):
    the copy with a direct apply link wins, so an Arbeitsagentur-only posting is replaced by its
    EURES copy when that one names the employer's application page."""
    def direct(j: Job) -> bool:
        return not (j.source == "bundesagentur" and "arbeitsagentur.de" in j.url)
    best: dict[tuple[str, str], Job] = {}
    out: list[Job] = []
    for j in jobs:
        if j.source not in ("eures", "bundesagentur") or not j.company:
            out.append(j)
            continue
        k = _key(j)
        if k not in best or (direct(j) and not direct(best[k])):
            best[k] = j
    others = {_key(j) for j in out if j.company}
    out += [j for k, j in best.items() if not (j.source == "eures" and k in others)]
    return out


def run(settings: Settings) -> dict[str, int]:
    jobs = gather(settings)
    conn = db.connect(settings.db_path)
    inserted = db.upsert_new(conn, jobs)

    kept = dropped = 0
    for row in db.unfiltered(conn):
        job = Job(source=row["source"], source_id="", title=row["title"], company=row["company"] or "",
                  location=row["location"] or "", url=row["url"] or "", remote=bool(row["remote"]))
        ok, reason = prefilter.check(job, settings.profile)
        if ok:
            db.set_status(conn, row["id"], "new", filter_reason="passed")  # ready for the agents
            kept += 1
        else:
            db.set_status(conn, row["id"], "filtered_out", filter_reason=reason)
            dropped += 1
    return {"fetched": len(jobs), "new": inserted, "passed_filter": kept, "filtered_out": dropped}


def _try(label: str, fn) -> None:
    try:
        fn()
    except Exception as exc:  # one broken source must not break the run
        log.warning("source %s failed: %s", label, exc)
