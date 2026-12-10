"""Contract tests against recorded API responses, plus the enterprise baseline: config schema,
HTTP retries, DB migrations/backup/retention, operations commands, structured logging."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import httpx
import pytest
import yaml

from jobhunt.domain.models import Job
from jobhunt.infra import db
from jobhunt.infra.config import ROOT, Settings
from jobhunt.sources import arbeitnow, boards, bundesagentur, eures, visajobs

FIX = Path(__file__).parent / "fixtures"
EXAMPLE = yaml.safe_load((ROOT / "config/profile.example.yaml").read_text())


def _load(name):
    return json.loads((FIX / f"{name}.json").read_text())


@pytest.fixture
def settings(tmp_path):
    return Settings(profile=json.loads(json.dumps(EXAMPLE)), boards=[], cv_text="# Alex Rivera\n",
                    db_path=tmp_path / "jobs.db", output_dir=tmp_path / "out", max_budget_usd=1.0)


# ---------------------------------------------------------------- contract tests (recorded responses)

@pytest.mark.parametrize("name,parse", [
    ("greenhouse_catawiki", lambda d: boards.parse_greenhouse("catawiki", "Catawiki", d)),
    ("lever_spotify", lambda d: boards.parse_lever("spotify", "Spotify", d)),
    ("ashby_clickhouse", lambda d: boards.parse_ashby("clickhouse", "ClickHouse", d)),
    ("bundesagentur_v6", bundesagentur.parse),
    ("arbeitnow", arbeitnow.parse),
    ("visajobs", lambda d: visajobs.parse(d, today="2000-01-01")),
])
def test_sources_parse_recorded_responses(name, parse):
    jobs = parse(_load(name))
    assert jobs, f"{name}: no jobs parsed from the recorded response"
    for j in jobs:
        assert isinstance(j, Job) and j.title and j.url.startswith("http") and j.source and j.id


def test_eures_detail_recorded_response():
    job = eures.parse_detail(_load("eures_detail"), now_ms=0)
    assert job and job.url.startswith("http") and job.source == "eures" and job.title


# ---------------------------------------------------------------- config schema

def test_schema_accepts_template_and_rejects_typos():
    from jobhunt.infra.schema import validate_profile
    assert validate_profile(EXAMPLE) == []
    bad = json.loads(json.dumps(EXAMPLE))
    bad["hunt"]["triage"]["visa_chek"] = "always"
    bad["hunt"]["cost_mode"] = "cheap"
    bad["llm"]["models"]["writer"] = "x"
    problems = " | ".join(validate_profile(bad))
    assert "visa_chek" in problems and "cost_mode" in problems and "writer" in problems
    assert validate_profile({"candidate": {"name": "x"}}) and "search" in " ".join(validate_profile({"candidate": {"name": "x"}}))


# ---------------------------------------------------------------- HTTP retries and throttling

def test_retry_transport_retries_transient_errors():
    from jobhunt.infra.http import RetryTransport
    calls, sleeps = [], []

    def handler(request):
        calls.append(1)
        return httpx.Response(503 if len(calls) < 3 else 200, json={"ok": True})

    t = RetryTransport(httpx.MockTransport(handler), retries=3, backoff=0.01, min_interval=0, sleep=sleeps.append)
    with httpx.Client(transport=t) as c:
        assert c.get("https://api.example.com/x").status_code == 200
    assert len(calls) == 3 and len(sleeps) == 2


def test_retry_transport_gives_up_and_returns_last_response():
    from jobhunt.infra.http import RetryTransport
    t = RetryTransport(httpx.MockTransport(lambda r: httpx.Response(429)), retries=1, backoff=0, min_interval=0,
                       sleep=lambda s: None)
    with httpx.Client(transport=t) as c:
        assert c.get("https://api.example.com/x").status_code == 429


# ---------------------------------------------------------------- database: migrations, backup, retention

def test_migrates_a_pre_versioning_database(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE jobs (id TEXT PRIMARY KEY, source TEXT NOT NULL, title TEXT NOT NULL, "
                "status TEXT NOT NULL DEFAULT 'new', updated_at TEXT DEFAULT (datetime('now')))")
    old.execute("INSERT INTO jobs (id, source, title) VALUES ('a', 's', 't')")
    old.commit()
    old.close()
    db._ready.discard(str(path.resolve()))
    conn = db.connect(path)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)")}
    assert {"link_status", "eval_score", "security_flags", "applied_at"} <= cols
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    assert db.get(conn, "a")["title"] == "t"                        # data kept


def test_backup_and_retention(tmp_path):
    conn = db.connect(tmp_path / "jobs.db")
    for i, status in enumerate(["closed", "filtered_out", "applied"]):
        j = Job(source="x", source_id=str(i), title="SRE", company="A", location="Berlin", url=f"u{i}")
        db.upsert_new(conn, [j])
        db.set_status(conn, j.id, status)
    conn.execute("UPDATE jobs SET updated_at = datetime('now', '-400 days')")
    conn.commit()
    backup = db.backup(conn, tmp_path / "backup.db")
    assert sqlite3.connect(backup).execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 3
    removed = db.purge(conn, closed_days=90, filtered_days=30)
    assert removed == {"closed": 1, "filtered_out": 1}
    assert [r["status"] for r in conn.execute("SELECT status FROM jobs")] == ["applied"]   # never purged


# ---------------------------------------------------------------- operations

def test_stats_from_audit_log(tmp_path, monkeypatch):
    from jobhunt.infra import audit
    from jobhunt.services import operations
    monkeypatch.setenv("JOBHUNT_AUDIT_LOG", str(tmp_path / "audit.jsonl"))
    audit.record("agent_run", agent="fit", model="haiku", backend="claude-agent-sdk", ok=True, cost_usd=0.01)
    audit.record("agent_run", agent="fit", model="haiku", backend="claude-agent-sdk", ok=False, cost_usd=0.02)
    audit.record("guardrail", check="prompt_injection")
    s = operations.stats(days=1)
    row = s["by_agent_model_backend"]["fit | haiku | claude-agent-sdk"]
    assert row == {"runs": 2, "failed": 1, "cost_usd": 0.03} and s["guardrail_hits"] == {"prompt_injection": 1}


def test_privacy_delete_requires_confirmation(settings):
    from jobhunt.services import operations
    with pytest.raises(SystemExit):
        operations.delete(settings, confirm="yes")


def test_eval_fit_harness(settings, tmp_path):
    from jobhunt.services import operations
    conn = db.connect(settings.db_path)
    ids = []
    for i, score in enumerate([80, 50, 75]):
        j = Job(source="x", source_id=str(i), title="SRE", company="A", location="Berlin", url=f"u{i}")
        db.upsert_new(conn, [j])
        db.save_fit(conn, j.id, score, [], [])
        ids.append(j.id)
    labels = tmp_path / "labels.csv"
    labels.write_text(f"job_id,label\n{ids[0]},yes\n{ids[1]},yes\n{ids[2]},no\nmissing,yes\n")
    out = operations.eval_fit(settings, labels)
    assert out["confusion"] == {"tp": 1, "fp": 1, "fn": 1, "tn": 0, "bar": 70}
    assert out["shortlist_precision"] == 0.5 and out["missing_or_unscored"] == ["missing"]


def test_json_logs_carry_run_id(capsys):
    import logging

    from jobhunt.infra import logging_setup
    logging_setup.setup(verbose=True, json_logs=True)
    logging.getLogger("jobhunt.test").warning("hello")
    line = capsys.readouterr().err.strip().splitlines()[-1]
    entry = json.loads(line)
    assert entry["msg"] == "hello" and entry["run_id"] == logging_setup.RUN_ID and entry["level"] == "WARNING"
    logging_setup.setup()


def _no_network_links(monkeypatch):
    from jobhunt.services import links
    monkeypatch.setattr(links, "check_many",
                        lambda rows, **kw: {r["id"]: links.LinkCheck("open", f"{r['url']}/apply", "stub") for r in rows})


def test_html_tracker_and_reports_render(settings, monkeypatch):
    from jobhunt.reporting import outputs
    _no_network_links(monkeypatch)
    conn = db.connect(settings.db_path)
    j = Job(source="greenhouse:acme", source_id="1", title="SRE", company="Acme", location="Berlin", url="https://x/1")
    db.upsert_new(conn, [j])
    db.set_status(conn, j.id, "drafted")
    db.save_link(conn, j.id, "open", "https://x/1/apply", "ok")
    out = outputs.full_report(settings)
    page = Path(out["html"]).read_text()
    assert "https://x/1/apply" in page and "<html" in page and Path(out["excel"]).exists()



# ---------------------------------------------------------------- CLI end to end (offline)

@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    prof = json.loads(json.dumps(EXAMPLE))
    prof["candidate"]["cv_file"] = "data/cv.example.md"
    path = tmp_path / "profile.yaml"
    path.write_text(yaml.safe_dump(prof))
    monkeypatch.setenv("JOBHUNT_DB", str(tmp_path / "jobs.db"))
    monkeypatch.setenv("JOBHUNT_OUTPUT", str(tmp_path / "out"))
    monkeypatch.setenv("JOBHUNT_AUDIT_LOG", str(tmp_path / "audit.jsonl"))
    _no_network_links(monkeypatch)
    conn = db.connect(tmp_path / "jobs.db")
    j = Job(source="greenhouse:acme", source_id="1", title="Site Reliability Engineer", company="Acme",
            location="Berlin, Germany", url="https://x/1")
    db.upsert_new(conn, [j])
    db.set_status(conn, j.id, "shortlisted")
    db.save_fit(conn, j.id, 75, ["SLOs"], ["No on-call rotation in the CV"])
    return str(path), j.id, tmp_path


def test_cli_offline_commands(cli_env, capsys):
    from jobhunt import cli
    profile, job_id, tmp = cli_env
    for argv in (["config", "check"], ["llm"], ["show", job_id], ["verify"], ["export"], ["gaps"], ["blockers"],
                 ["stats"], ["backup", "--to", str(tmp / "b.db")], ["purge"], ["mark", job_id, "applied"],
                 ["report"]):
        cli.main(["--profile", profile, *argv])
    out = capsys.readouterr().out
    assert "valid" in out and "backend:" in out and job_id in out and "Wrote" in out
    assert db.get(db.connect(tmp / "jobs.db"), job_id)["status"] == "applied"
    with pytest.raises(SystemExit):
        cli.main(["--profile", profile, "privacy", "delete"])          # refuses without --confirm DELETE


def test_triage_checks_visa_only_after_a_good_fit(cli_env, monkeypatch):
    import asyncio

    from jobhunt.agents.spec import RunResult
    from jobhunt.infra import config
    from jobhunt.services import triage
    profile, _, tmp = cli_env
    s = config.load(profile)
    conn = db.connect(s.db_path)
    low = Job(source="greenhouse:acme", source_id="2", title="Cloud Engineer", company="Acme",
              location="Berlin, Germany", url="https://x/2", description="We use Kubernetes and the team is great.")
    db.upsert_new(conn, [low])
    db.set_status(conn, low.id, "new", filter_reason="passed")
    called = []

    async def fake_run(spec, prompt, settings, verbose=False):
        called.append(spec.name)
        if spec.name == "fit":
            db.save_fit(conn, low.id, 40, [], ["gap"])
        return RunResult("ok", 0.001, True)

    monkeypatch.setattr(triage, "run", fake_run)
    res = asyncio.run(triage.triage(s, limit=5))
    assert res["processed"] == 1 and called == ["fit"]                   # visa analyst skipped: fit 40 < 55
    assert db.get(conn, low.id)["status"] == "triaged"


def test_runtime_dispatches_to_configured_backend(settings, monkeypatch):
    import asyncio

    from jobhunt.agents import runtime
    from jobhunt.agents.backends import openai_compat
    from jobhunt.agents.spec import AgentSpec, RunResult

    async def fake(spec, prompt, s, verbose=False):
        return RunResult("from openai-compatible", 0.0, True)

    monkeypatch.setattr(openai_compat, "run", fake)
    settings.profile["llm"] = {"backend": "openai-compatible"}
    res = asyncio.run(runtime.run(AgentSpec(name="t", role="triage", system_prompt="x"), "p", settings))
    assert res.text == "from openai-compatible"
    settings.profile["llm"] = {"backend": "nope"}
    with pytest.raises(SystemExit):
        asyncio.run(runtime.run(AgentSpec(name="t", role="triage", system_prompt="x"), "p", settings))


def test_cover_letter_renders_as_business_letter(tmp_path):
    from jobhunt.documents import files
    from jobhunt.documents.ats import extract_pdf_text
    folder = tmp_path / "job"
    folder.mkdir()
    (folder / "cover_letter.md").write_text("Dear Acme Hiring Team,\n\nI run Kubernetes platforms.\n\n"
                                            "Kind regards,\nAlex Rivera")
    made = files.render_documents(folder, company="Acme", candidate="Alex Rivera",
                                  master_cv="# Alex Rivera\nSRE\nMedellín | +57 300 000 0000 | alex@example.com\n",
                                  role="Site Reliability Engineer", location="Berlin, Germany")
    pdf = next(p for p in made if p.suffix == ".pdf")
    text = extract_pdf_text(pdf)
    assert pdf.name == "Alex_Rivera_Cover_Letter_Acme.pdf" and any(p.suffix == ".docx" for p in made)
    assert "Application for Site Reliability Engineer" in text and "Kind regards" in text and "Acme" in text


def test_collect_runs_every_source_from_recorded_responses(cli_env, monkeypatch):
    from jobhunt.infra import config, http
    from jobhunt.services import collect
    profile, _, tmp = cli_env
    s = config.load(profile)
    s.boards = [{"ats": "greenhouse", "token": "catawiki", "name": "Catawiki"},
                {"ats": "lever", "token": "spotify", "name": "Spotify"},
                {"ats": "ashby", "token": "clickhouse", "name": "ClickHouse"}]
    eures_detail = _load("eures_detail")

    def handler(request):
        host, path = request.url.host, request.url.path
        if host == "boards-api.greenhouse.io":
            return httpx.Response(200, json=_load("greenhouse_catawiki"))
        if host == "api.lever.co":
            return httpx.Response(200, json=_load("lever_spotify"))
        if host == "api.ashbyhq.com":
            return httpx.Response(200, json=_load("ashby_clickhouse"))
        if host == "rest.arbeitsagentur.de":
            return httpx.Response(200, json=_load("bundesagentur_v6"))
        if host == "www.arbeitnow.com":
            return httpx.Response(200, json={**_load("arbeitnow"), "links": {"next": None}})
        if host == "raw.githubusercontent.com":
            return httpx.Response(200, json=_load("visajobs"))
        if host == "europa.eu" and path.endswith("/jv-search/search"):
            return httpx.Response(200, json={"jvs": [{"id": eures_detail["id"]}]})
        if host == "europa.eu":
            return httpx.Response(200, json=eures_detail)
        return httpx.Response(404)

    monkeypatch.setattr(http, "client", lambda **kw: httpx.Client(transport=httpx.MockTransport(handler),
                                                                  follow_redirects=True))
    out = collect.run(s)
    assert out["fetched"] > 0 and out["new"] > 0
    sources = {r["source"].split(":")[0] for r in db.connect(s.db_path).execute("SELECT source FROM jobs")}
    assert {"greenhouse", "lever", "ashby", "bundesagentur", "arbeitnow"} <= sources


def test_draft_flow_with_simulated_agents(cli_env, monkeypatch):
    import asyncio

    from jobhunt.agents.spec import RunResult
    from jobhunt.infra import config
    from jobhunt.services import drafting
    profile, job_id, tmp = cli_env
    s = config.load(profile)
    from jobhunt.infra.paths import app_dir
    out = app_dir(s.output_dir, db.get(db.connect(s.db_path), job_id))
    out.mkdir(parents=True, exist_ok=True)
    seen = []

    async def fake_run(spec, prompt, settings, verbose=False):
        seen.append(spec.name)
        if spec.name == "cv-tailor":
            (out / "match.md").write_text("match")
            (out / "cv.md").write_text((ROOT / "data/cv.example.md").read_text())
            (out / "cover_letter.md").write_text("Dear Acme Hiring Team,\n\nI run platforms.\n\nKind regards,\nAlex Rivera")
        if spec.name == "review-writer":
            (out / "review.md").write_text("Verdict: APPROVE")
        return RunResult("Verdict: APPROVE" if spec.name == "reviewer" else "done", 0.01, True)

    monkeypatch.setattr(drafting, "run", fake_run)
    res = asyncio.run(drafting.draft(s, job_id, verbose=False))
    assert seen == ["cv-tailor", "reviewer", "review-writer"]            # approved on the first review
    assert db.get(db.connect(s.db_path), job_id)["status"] == "drafted"
    assert any(out.glob("Alex_Rivera_CV_*.pdf")) and (out / "ats.md").exists() and (out / "guardrails.md").exists()
    assert round(res.cost_usd, 2) == 0.03


def test_privacy_export_zips_personal_data(cli_env):
    import zipfile

    from jobhunt.infra import config
    from jobhunt.services import operations
    profile, _, tmp = cli_env
    s = config.load(profile)
    target = operations.export(s, tmp / "export.zip")
    names = zipfile.ZipFile(target).namelist()
    assert "tracker.json" in names and len(names) > 1



def test_draft_all_skips_postings_already_drafted_from_another_source(settings):
    from jobhunt.reporting.tracker import not_already_handled
    conn = db.connect(settings.db_path)
    a = Job(source="greenhouse:n26", source_id="1", title="SRE - Data Platform", company="N26", location="Berlin",
            url="https://n26.com/careers/positions/8378357?gh_jid=8378357")
    b = Job(source="visajobs", source_id="2", title="SRE - Data Platform", company="N26", location="Berlin",
            url="https://n26.com/careers/positions/8378357")
    db.upsert_new(conn, [a, b])
    db.set_status(conn, a.id, "drafted")
    db.set_status(conn, b.id, "triaged")
    assert not_already_handled(conn, [db.get(conn, b.id)]) == []



@pytest.mark.parametrize("location,keep", [
    ("London, United Kingdom", False), ("Zurich, Switzerland", False), ("Paris, France", False),
    ("Boston, MA", False), ("Berlin", True), ("Amsterdam, Netherlands", True), ("Remote - EMEA", True),
])
def test_location_filter_blocks_non_target_places(location, keep):
    from jobhunt.services import prefilter
    job = Job(source="greenhouse:acme", source_id="1", title="Site Reliability Engineer", company="Acme",
              location=location, url="u", remote="remote" in location.lower())
    assert prefilter.check(job, EXAMPLE)[0] is keep



@pytest.mark.parametrize("args,keep", [
    ((70, 72, 0, 0, 3, 3, 0, 0), True),     # higher score
    ((70, 70, 0, 0, 3, 1, 0, 0), True),     # same score, fewer defects
    ((79, 77, 0, 0, 3, 2, 0, 0), True),     # small panel dip (noise) but measured defects fell: keep the fixes
    ((79, 75, 0, 0, 3, 2, 0, 0), False),    # dip beyond the tolerance: roll back
    ((70, 70, 0, 0, 3, 3, 0, 0), False),    # no change
    ((64, 61, 2, 0, 3, 3, 0, 0), True),     # fabrications removed, small score drop allowed
    ((64, 55, 2, 0, 3, 3, 0, 0), False),    # fabrications removed but score collapsed
    ((70, 80, 0, 1, 3, 0, 0, 0), False),    # higher score but a new fabrication: never kept
    ((70, 80, 0, 0, 3, 0, 0, 1), False),    # scanner found a new unsupported claim
])
def test_quality_loop_keep_rule(args, keep):
    from jobhunt.services.drafting import keep_round
    assert keep_round(*args)[0] is keep



def test_readable_application_folders(tmp_path):
    from jobhunt.infra.paths import app_dir, folder_name, organize
    row = {"id": "9ffa23817916abcd", "company": "Prior Labs", "title": "Security Engineer (m/w/d)",
           "location": "Berlin, Germany"}
    assert folder_name(row) == "Prior-Labs_Security-Engineer_Berlin_9ffa2381"
    accents = {"id": "abcdef123456", "company": "~werkenbijeneco.nl", "title": "Ingénieur(e) Cloud",
               "location": "Düsseldorf"}
    assert folder_name(accents) == "werkenbijeneco_Ingenieur-e-Cloud_Dusseldorf_abcdef12"
    legacy = tmp_path / row["id"]
    legacy.mkdir()
    assert app_dir(tmp_path, row) == legacy                       # still found before renaming
    assert organize(tmp_path, [row]) == [(row["id"], "Prior-Labs_Security-Engineer_Berlin_9ffa2381")]
    assert app_dir(tmp_path, row).name == "Prior-Labs_Security-Engineer_Berlin_9ffa2381"



def test_add_job_for_a_pasted_posting(cli_env, tmp_path, capsys):
    from jobhunt import cli
    profile, _, tmp = cli_env
    posting = tmp_path / "posting.txt"
    posting.write_text("Design and secure information systems. DevOps, microservices, firewall.")
    cli.main(["--profile", profile, "add-job", "--title", "Information Systems Specialist", "--company", "Acme Inc.",
              "--location", "Markham, ON", "--email", "hr@acme.example", "--ref", "JB-1", "--file", str(posting),
              "--visa", "likely", "--visa-evidence", "accepts candidates without a work permit"])
    conn = db.connect(tmp / "jobs.db")
    row = conn.execute("SELECT * FROM jobs WHERE source = 'manual'").fetchone()
    assert row["status"] == "shortlisted" and row["apply_url"] == "mailto:hr@acme.example"
    assert row["visa_status"] == "likely" and "firewall" in row["description"]


# ---------------------------------------------------------------- Job Bank (Canada)

def test_jobbank_parses_recorded_search_and_detail():
    from jobhunt.sources import jobbank
    jobs = jobbank.parse_search((FIX / "jobbank_search.html").read_text(), international=True)
    assert len(jobs) == 2
    j = jobs[0]
    assert j.source == "jobbank" and j.url.startswith("https://www.jobbank.gc.ca/jobsearch/jobposting/")
    assert j.title and j.company and j.location.endswith(", Canada") and j.posted_at.startswith("20")
    assert j.visa_hint is True                              # fglo=1: open to international candidates
    text = jobbank.parse_detail((FIX / "jobbank_detail.html").read_text())
    assert text.startswith("Job details") and "Tasks" in text


def test_jobbank_fetch_pages_until_empty(monkeypatch):
    from jobhunt.sources import jobbank
    page = (FIX / "jobbank_search.html").read_text()
    detail = (FIX / "jobbank_detail.html").read_text()
    seen_pages = []

    def handler(request):
        if "/jobsearch/jobsearch" in request.url.path:
            n = request.url.params.get("page")
            seen_pages.append(n)
            return httpx.Response(200, text=page if n == "1" else "<html></html>")
        return httpx.Response(200, text=detail)

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        jobs = jobbank.fetch(c, "https://www.jobbank.gc.ca/jobsearch/jobsearch?fn21=21220&fglo=1&page=1", 3, 1)
    assert seen_pages == ["1", "2"] and len(jobs) == 2
    assert jobs[0].description.startswith("Job details") and jobs[1].description == ""   # max_details=1


def test_jobbank_crawl_delay_is_honoured():
    from jobhunt.infra.http import HOST_MIN_INTERVAL, _HostThrottle
    assert HOST_MIN_INTERVAL["www.jobbank.gc.ca"] == 5.0
    t = _HostThrottle(0.0)
    assert t.overrides["www.jobbank.gc.ca"] == 5.0


def test_jobbank_jobs_skip_keyword_match_but_keep_other_filters():
    from jobhunt.services import prefilter
    prof = json.loads(json.dumps(EXAMPLE))
    prof["search"]["target_countries"] = ["Canada"]
    ok = Job(source="jobbank", source_id="1", title="Business systems manager", company="A",
             location="Mississauga (ON), Canada", url="u")
    junior = Job(source="jobbank", source_id="2", title="Junior web developer", company="A",
                 location="Toronto (ON), Canada", url="u")
    assert prefilter.check(ok, prof)[0] is True                      # occupation chosen in the saved search
    assert prefilter.check(junior, prof)[0] is False                 # title exclusions still apply


def test_page_defect_says_how_much_to_cut():
    from jobhunt.documents.quality import page_defect
    msg = page_defect(3, 26, "EDUCATION B.S. Computer Science")
    assert "26 words spill past page 2" in msg and "EDUCATION" in msg
    assert "Cut at least 82 words" in msg and "Keep Education" in msg
    assert "Cut at least 60 words" in page_defect(3, 5, "LANGUAGES")


def test_employer_research_is_optional_and_labelled(tmp_path):
    from jobhunt.services.drafting import employer_research
    assert employer_research(tmp_path) == ""
    (tmp_path / "company.md").write_text("- Based in Markham (source: https://example.org)\n" + "x" * 5000)
    section = employer_research(tmp_path)
    assert section.startswith("EMPLOYER RESEARCH") and "never about the candidate" in section
    assert "Markham" in section and len(section) < 3400


def test_cv_header_works_with_or_without_a_markdown_name_heading():
    from jobhunt.documents.text import split_header
    for first in ("# Alex Rivera", "Alex Rivera"):
        name, header, start = split_header([first, "Site Reliability Engineer", "a@b.co | x.com/in/alex", "",
                                            "## Summary", "Text"])
        assert name == "Alex Rivera" and header == ["Site Reliability Engineer", "a@b.co | x.com/in/alex"]
        assert start == 4


def test_cv_pdf_layout_reads_in_order_for_ats(tmp_path):
    from jobhunt.documents.ats import extract_pdf_text
    from jobhunt.documents.pdf import contact_link, md_to_pdf
    md = tmp_path / "cv.md"
    md.write_text("Alex Rivera\nPlatform Engineer\nMedellín | alex@example.com | linkedin.com/in/alex\n\n"
                  "## Work Experience\n\n### SRE | Acme | Remote | 01/2022 – Present\n- Ran **Kubernetes** upgrades.\n\n"
                  "## Education\nB.Sc. Systems Engineering — Universidad Nacional, 2015–2020\n")
    text = extract_pdf_text(md_to_pdf(md, tmp_path / "Alex_CV_Acme.pdf"))
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    assert lines[0] == "Alex Rivera" and lines[1] == "Platform Engineer"
    role = next(l for l in lines if l.startswith("SRE"))
    assert "Acme" in role and "01/2022 – Present" in role          # dates stay on the role's line
    assert "Ran Kubernetes upgrades." in text and "**" not in text
    assert "2015–2020" in next(l for l in lines if l.startswith("B.Sc."))
    assert contact_link("alex@example.com") == "mailto:alex@example.com"
    assert contact_link("linkedin.com/in/alex") == "https://linkedin.com/in/alex"
    assert contact_link("Medellín") == "" and contact_link("+57 300 123 4567") == ""
