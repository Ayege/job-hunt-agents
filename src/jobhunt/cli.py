"""Command line: parses arguments and calls services. No business logic lives here.

  Set up
    jobhunt init                    create your profile and CV from the fictional templates
    jobhunt --profile other.yaml …  run any command with another profile (or $JOBHUNT_PROFILE)
  Find and score
    jobhunt collect                 fetch + de-duplicate + pre-filter (no AI, free)
    jobhunt triage [--limit N]      link check, then visa analyst + fit scorer on new jobs
    jobhunt rescore [--min-fit 45]  re-run the fit scorer after you change your CV
    jobhunt verify [--all]          re-check job links
    jobhunt add-company <url|name>  detect a company's job board and watch it
    jobhunt add-job --title … --company … --location … --file posting.txt
                                    add a posting you found yourself, then `jobhunt draft <id>`
  Write and polish applications
    jobhunt draft <job_id>          lead agent + tailor + reviewer write one application
    jobhunt draft-all [--max N] [--include-maybe]
    jobhunt evaluate [job_id]       independent panel rates CV + cover letter (evaluation.md)
    jobhunt improve [job_id] [--target 80] [--rounds 3]
                                    quality loop: evaluate -> fix -> re-evaluate, keep only better versions
    jobhunt humanize [job_id]       rewrite cover letters in a natural voice (no new facts)
    jobhunt ats                     ATS-normalise, re-render and re-check every application
    jobhunt pdf <job_id>            re-render files after you edit cv.md / cover_letter.md
  See where you stand
    jobhunt report                  digest, Excel + HTML trackers, skill gaps, blocker reports
    jobhunt export                  only the trackers (reads your Excel edits back first)
    jobhunt gaps | blockers         skills/certs you miss most; one plan per blocker
    jobhunt mark <job_id> <status>  e.g. applied, interview, rejected
    jobhunt show <job_id>
    jobhunt daily                   collect + triage + report (what the scheduler runs)
  Models and gateway
    jobhunt llm [--check]           backend, Agent Router gateway and model per role
    jobhunt config check            validate the profile and show the effective settings
  Operations
    jobhunt stats [--days 30]       cost/runs/failures by agent, model, backend; guardrail hits
    jobhunt organize                rename output folders to <Company>_<Role>_<City>_<id8>
    jobhunt backup [--to FILE]      consistent online backup of the tracker
    jobhunt purge                   apply retention (hunt.retention)
    jobhunt privacy export|delete   data portability / erasure (delete needs --confirm DELETE)
    jobhunt eval-fit labels.csv     measure the fit scorer against your own labels
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import date

from .documents.ats import ats_score
from .documents.files import render_for_job
from .domain.models import STATUSES
from .infra import config, db
from .infra.paths import app_dir
from .reporting import blockers, excel, outputs
from .services import collect, discover, drafting, gaps, links, triage

# ---------------------------------------------------------------- helpers

def _for_each(settings, ids, step, label: str, verbose: bool, show=None) -> float:
    """Run an async per-application step over many jobs, print one line each, return the cost."""
    total = 0.0
    conn = db.connect(settings.db_path)
    for jid in ids:
        try:
            res = asyncio.run(step(settings, jid, verbose=verbose))
        except SystemExit as exc:             # e.g. link closed since scoring: nothing spent
            print(f"  skipped {jid}: {exc}")
            continue
        total += res.cost_usd
        row = db.require(conn, jid)
        print("  " + (show(row, res) if show else f"{row['title'][:50]} — {row['company']}"))
    outputs.refresh_trackers(settings)
    print(f"{label}: {len(ids)} application(s), ${total:.2f}")
    return total


def _eval_line(row, _res) -> str:
    verdict = (row["eval_verdict"] or "?").replace("_", " ")
    return f"{row['eval_score'] or '?':>3}/100  {verdict:<10} {row['title'][:45]} — {row['company']}"


def _ids(settings, job_id):
    return [job_id] if job_id else drafting.drafted_ids(settings)


# ---------------------------------------------------------------- commands

def cmd_collect(s, a):
    print(json.dumps(collect.run(s), indent=2))


def cmd_triage(s, a):
    print(json.dumps(asyncio.run(triage.triage(s, a.limit, a.concurrency, a.verbose)), indent=2))


def cmd_rescore(s, a):
    print(json.dumps(asyncio.run(triage.rescore(s, a.min_fit, a.concurrency, a.verbose)), indent=2))


def cmd_verify(s, a):
    conn = db.connect(s.db_path)
    statuses = ["shortlisted", "drafted"] + (["new", "triaged"] if a.all else [])
    rows = [r for st in statuses for r in db.by_status(conn, st, 100_000)
            if st != "new" or r["filter_reason"] == "passed"]
    live = links.verify_links(s, rows)
    print(json.dumps({"checked": len(rows), "open": len(live), "closed_or_indirect": len(rows) - len(live)},
                     indent=2))


def cmd_add_company(s, a):
    found = discover.discover(a.url)
    if not found:
        sys.exit("Couldn't find a supported job board (Greenhouse, Lever, Ashby, SmartRecruiters, "
                 "Personio, Workable, Recruitee) on that page. Try a link to one of its job postings.")
    name = a.name or found.token
    path = config.ROOT / "config/companies.yaml"
    added = discover.add_to_config(path, found, name, a.note)
    print(f"{name}: {found.ats} board '{found.token}', {found.total} open jobs, {found.relevant} look relevant")
    for line in found.sample:
        print(f"  - {line}")
    print(f"{'Added to' if added else 'Already in'} {path}. Run `jobhunt collect` to fetch them.")


def cmd_draft(s, a):
    res = asyncio.run(drafting.draft(s, a.job_id, verbose=True))
    folder = app_dir(s.output_dir, db.require(db.connect(s.db_path), a.job_id))
    print(f"\n{res.text}\n\nFiles: {folder}/   cost ${res.cost_usd:.3f}")


def cmd_draft_all(s, a):
    from .reporting.tracker import near_misses, unique
    conn = db.connect(s.db_path)
    d = s.hunt["drafting"]
    include = a.include_maybe or d.get("include_near_misses")
    todo = list(db.by_status(conn, "shortlisted", 1000)) + (
        near_misses(conn, s.hunt["thresholds"]["near_miss"]) if include else [])
    from .reporting.tracker import not_already_handled
    todo = not_already_handled(conn, unique(todo, s.excluded_companies))[:(a.max or d.get("max_per_run") or 10)]
    for i, row in enumerate(todo, 1):
        print(f"=== [{i}/{len(todo)}] {row['title']} — {row['company']} ({row['id']})")
    _for_each(s, [r["id"] for r in todo], drafting.draft, "Drafted", a.verbose,
              show=lambda row, res: f"files: output/{row['id']}/   cost ${res.cost_usd:.3f}")


def cmd_evaluate(s, a):
    _for_each(s, _ids(s, a.job_id), drafting.evaluate, "Evaluated", a.verbose, show=_eval_line)


def cmd_improve(s, a):
    """Quality loop per application: evaluate, improve, re-evaluate; keep only better, honest versions."""
    conn = db.connect(s.db_path)
    ids = _ids(s, a.job_id)
    before = {j: db.require(conn, j)["eval_score"] for j in ids}

    async def step(settings, jid, verbose=False):
        return await drafting.polish(settings, jid, target=a.target, rounds=a.rounds, verbose=verbose, force=a.force)

    _for_each(s, ids, step, "Polished", a.verbose,
              show=lambda row, res: f"{before.get(row['id']) or '-':>3} -> " + _eval_line(row, res))


def cmd_humanize(s, a):
    _for_each(s, _ids(s, a.job_id), drafting.humanize, "Humanized", a.verbose)


def cmd_ats(s, a):
    conn = db.connect(s.db_path)
    for jid in drafting.drafted_ids(s, ("drafted", "applied", "interview")):
        row = db.require(conn, jid)
        render_for_job(s, row)
        print(f"  ATS {ats_score(app_dir(s.output_dir, row)) or 0:>3}%  {row['title'][:50]} — {row['company']}")
    outputs.refresh_trackers(s)


def _job_or_exit(conn, job_id: str):
    """The tracked job with this id, or exit with a clear message."""
    row = db.get(conn, job_id)
    if not row:
        sys.exit(f"No job with id {job_id}")
    return row


def cmd_pdf(s, a):
    made = render_for_job(s, _job_or_exit(db.connect(s.db_path), a.job_id))
    print("\n".join(str(p) for p in made) or f"No cv.md/cover_letter.md in output/{a.job_id}/")


def cmd_report(s, a):
    out = outputs.full_report(s)
    print(f"Read {out['edits']} edit(s) from Excel.")
    for key in ("digest", "excel", "html", "gaps", "blockers"):
        print(f"Wrote {out[key]}" + ("  (open this one in a browser)" if key == "html" else ""))


def cmd_export(s, a):
    n = excel.sync_from_excel(s)
    xlsx, page = outputs.refresh_trackers(s)
    print(f"Read {n} edit(s) from Excel. Wrote {xlsx} and {page}")


def cmd_gaps(s, a):
    path, rep = gaps.write(s)
    print(f"Across {rep.roles} roles (fit >= {rep.min_fit}):")
    for g in rep.skills[:10]:
        print(f"  {g.jobs:4} roles {g.share:4.0%}  {g.name}")
    for g in rep.certs[:8]:
        print(f"  {g.jobs:4} roles  cert: {g.name}")
    print(f"Full report: {path}")


def cmd_blockers(s, a):
    path = blockers.write_blocker_reports(s)
    for d in gaps.blocker_reports(s):
        print(f"  {d['near']:3} near-misses  {d['roles']:4} roles  {d['name']}")
    print(f"Open {path}  (Markdown copies in {s.output_dir / 'gaps'})")


def cmd_mark(s, a):
    conn = db.connect(s.db_path)
    _job_or_exit(conn, a.job_id)
    extra = {"applied_at": date.today().isoformat()} if a.status == "applied" else {}
    db.set_status(conn, a.job_id, a.status, **extra)
    outputs.refresh_trackers(s)
    print(f"{a.job_id} -> {a.status}")


def cmd_show(s, a):
    row = _job_or_exit(db.connect(s.db_path), a.job_id)
    print(json.dumps({k: row[k] for k in row.keys() if k != "description"},  # noqa: SIM118 - sqlite3.Row
                     indent=2, ensure_ascii=False))


def cmd_llm(s, a):
    """Show which backend, gateway and models run the agents; --check sends one tiny request."""
    from .agents.models import model_for
    from .agents.runtime import backend_name, run
    from .agents.spec import AgentSpec
    llm = s.llm
    print(f"backend: {backend_name(s)}")
    print(f"gateway: {llm.get('gateway') or '(direct to provider)'}")
    for role in ("triage", "lead", "tailor", "reviewer", "evaluator"):
        print(f"  {role:<9} -> {model_for(s, role)}")
    if a.check:
        res = asyncio.run(run(AgentSpec(name="llm-check", role="triage",
                                        system_prompt="Reply with exactly: OK"), "ping", s))
        print(f"check: {'OK' if res.ok else 'FAILED'}  reply={res.text.strip()[:40]!r}  cost=${res.cost_usd:.4f}")


def cmd_add_job(s, a):
    """Add a posting you found yourself (pasted text) so it can be drafted like any other job."""
    from pathlib import Path

    from .domain.models import Job
    text = Path(a.file).read_text() if a.file else sys.stdin.read()
    apply = a.url or (f"mailto:{a.email}" if a.email else "")
    job = Job(source="manual", source_id=a.ref or a.url or a.email or a.title, title=a.title, company=a.company,
              location=a.location, url=apply, description=text)
    conn = db.connect(s.db_path)
    db.upsert_new(conn, [job])
    db.set_status(conn, job.id, "shortlisted", filter_reason="passed")
    db.save_link(conn, job.id, "open", apply, "added by you")
    if a.visa:
        db.save_visa(conn, job.id, a.visa, a.visa_evidence or "stated in the posting")
    print(f"Added {job.id}: {a.title} — {a.company} ({a.location}). Draft it with `jobhunt draft {job.id}`.")


def cmd_organize(s, a):
    """Rename legacy output/<job_id>/ folders to output/<Company>_<Role>_<City>_<id8>/."""
    from .infra.paths import organize
    conn = db.connect(s.db_path)
    moved = organize(s.output_dir, conn.execute("SELECT * FROM jobs"))
    for old, new in moved:
        print(f"  {old} -> {new}")
    outputs.refresh_trackers(s)
    print(f"Renamed {len(moved)} application folder(s).")


def cmd_backup(s, a):
    from pathlib import Path
    target = Path(a.to) if a.to else s.db_path.with_name(f"jobs-backup-{date.today().isoformat()}.db")
    print(f"Backed up the tracker to {db.backup(db.connect(s.db_path), target)}")


def cmd_purge(s, a):
    from .services import operations
    print(json.dumps(operations.purge(s), indent=2))


def cmd_stats(s, a):
    from .services import operations
    print(json.dumps(operations.stats(a.days), indent=2))


def cmd_privacy(s, a):
    from .services import operations
    if a.action == "export":
        print(f"Exported your personal data to {operations.export(s)}")
    else:
        for p_ in operations.delete(s, a.confirm or ""):
            print(f"deleted {p_}")


def cmd_eval_fit(s, a):
    from pathlib import Path

    from .services import operations
    print(json.dumps(operations.eval_fit(s, Path(a.labels)), indent=2))


def cmd_daily(s, a):
    cmd_collect(s, a)
    print(json.dumps(asyncio.run(triage.triage(s, a.limit, verbose=a.verbose)), indent=2))
    cmd_report(s, a)


# ---------------------------------------------------------------- argument parsing

def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="jobhunt", description="Multi-agent job search")
    p.add_argument("-v", "--verbose", action="store_true", help="stream every agent step")
    p.add_argument("--profile", help="profile YAML to use (default: config/profile.yaml or $JOBHUNT_PROFILE)")
    p.add_argument("--log-json", action="store_true", help="structured JSON logs (with a run id) on stderr")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_=None):
        sp = sub.add_parser(name, help=help_)
        sp.set_defaults(fn=fn)
        return sp

    add("init", None, "create config/profile.yaml and data/cv.md from the templates")
    sub.add_parser("config", help="validate the profile and show the effective settings").add_argument(
        "action", nargs="?", default="check", choices=["check"])
    add("collect", cmd_collect)
    t = add("triage", cmd_triage)
    t.add_argument("--limit", type=int, default=20)
    t.add_argument("--concurrency", type=int, default=None, help="default: hunt.triage.concurrency")
    r = add("rescore", cmd_rescore, "re-run the fit scorer after you change your CV")
    r.add_argument("--min-fit", type=int, default=45)
    r.add_argument("--concurrency", type=int, default=8)
    add("verify", cmd_verify).add_argument("--all", action="store_true", help="also check untriaged jobs")
    ac = add("add-company", cmd_add_company)
    ac.add_argument("url", help="careers page, any job link, or just the company name")
    ac.add_argument("--name", help="company name to show (default: the board token)")
    ac.add_argument("--note", default="", help="e.g. evidence of relocation support")
    add("draft", cmd_draft).add_argument("job_id")
    da = add("draft-all", cmd_draft_all)
    da.add_argument("--max", type=int, default=None, help="most drafts this run (default: hunt.drafting.max_per_run)")
    da.add_argument("--include-maybe", action="store_true", help="also draft fit 60-69 jobs at sponsors")
    for name, fn, h in (("evaluate", cmd_evaluate, "independent panel rates each application"),
                        ("humanize", cmd_humanize, "rewrite cover letters in a natural voice")):
        add(name, fn, h).add_argument("job_id", nargs="?", help="one job; default: every drafted application")
    im = add("improve", cmd_improve, "quality loop: evaluate, fix, re-evaluate; keep only better versions")
    im.add_argument("job_id", nargs="?", help="one job; default: every drafted application")
    im.add_argument("--target", type=int, default=None, help="default: hunt.drafting.quality_target (cost preset)")
    im.add_argument("--rounds", type=int, default=None, help="default: hunt.drafting.quality_rounds (cost preset)")
    im.add_argument("--force", action="store_true", help="apply remaining fixes even when already at target/send")
    add("ats", cmd_ats)
    add("pdf", cmd_pdf).add_argument("job_id")
    add("report", cmd_report)
    add("export", cmd_export)
    add("gaps", cmd_gaps)
    add("blockers", cmd_blockers)
    m = add("mark", cmd_mark)
    m.add_argument("job_id")
    m.add_argument("status", choices=STATUSES)
    add("show", cmd_show).add_argument("job_id")
    add("daily", cmd_daily).add_argument("--limit", type=int, default=20)
    aj = add("add-job", cmd_add_job, "add a posting you found yourself (text from a file or stdin)")
    aj.add_argument("--title", required=True)
    aj.add_argument("--company", required=True)
    aj.add_argument("--location", required=True)
    aj.add_argument("--url", help="where to apply")
    aj.add_argument("--email", help="apply-by-email address (used when there is no URL)")
    aj.add_argument("--ref", help="the board's reference number, e.g. a Job Bank id")
    aj.add_argument("--file", help="posting text (default: read from stdin)")
    aj.add_argument("--visa", choices=["yes", "likely", "unclear", "no"], help="sponsorship, if the posting says")
    aj.add_argument("--visa-evidence", help="the posting's wording about who can apply")
    add("organize", cmd_organize, "rename application folders to Company_Role_City_id")
    add("backup", cmd_backup, "consistent online backup of the tracker").add_argument("--to", help="target file")
    add("purge", cmd_purge, "apply hunt.retention (old closed/filtered jobs, audit log)")
    add("stats", cmd_stats, "cost, runs, failures and guardrail hits from the audit log").add_argument(
        "--days", type=int, default=30)
    pv = add("privacy", cmd_privacy, "export or erase all your personal data")
    pv.add_argument("action", choices=["export", "delete"])
    pv.add_argument("--confirm", help="type DELETE to confirm erasure")
    add("eval-fit", cmd_eval_fit, "measure the fit scorer against your hand labels").add_argument(
        "labels", help="CSV with job_id,label (see data/labels.example.csv)")
    add("llm", cmd_llm, "show / check the agent backend and Agent Router gateway").add_argument(
        "--check", action="store_true", help="send one tiny request through the configured backend")
    return p


def cmd_config(a) -> None:
    """Validate the profile and print the effective settings (defaults + cost preset + overrides)."""
    import yaml

    from .infra.schema import validate_profile
    path = config.profile_path(a.profile)
    if not path.exists():
        sys.exit(f"No profile at {path}. Run `jobhunt init`.")
    problems = validate_profile(yaml.safe_load(path.read_text()) or {})
    if problems:
        print(f"{path}: {len(problems)} problem(s)")
        for p_ in problems:
            print(f"  - {p_}")
        sys.exit(1)
    s = config.load(a.profile)
    print(f"{path}: valid")
    print(yaml.safe_dump({"hunt": s.hunt, "llm": {**s.llm, "prices": s.llm.get("prices")}},
                         sort_keys=False, allow_unicode=True))


def cmd_init(a) -> None:
    """Create your personal files from the fictional templates (never overwrites)."""
    import shutil
    for src, dst in (("config/profile.example.yaml", "config/profile.yaml"), ("data/cv.example.md", "data/cv.md")):
        target = config.ROOT / dst
        if target.exists():
            print(f"exists, kept: {dst}")
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(config.ROOT / src, target)
            print(f"created: {dst}  (edit it: it's git-ignored and stays on your machine)")
    print("Next: edit config/profile.yaml and data/cv.md, then `jobhunt llm --check` and `jobhunt collect`.")


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    from .infra import logging_setup
    logging_setup.setup(verbose=args.verbose, json_logs=args.log_json)
    if args.cmd == "init":
        cmd_init(args)
    elif args.cmd == "config":
        cmd_config(args)
    else:
        args.fn(config.load(args.profile), args)


if __name__ == "__main__":
    main()
