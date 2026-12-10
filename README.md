<div align="center">

# job-hunt-agents

**A security-first, model-agnostic multi-agent job search for people who need a visa to work abroad.**

It finds roles at employers that sponsor visas or offer relocation, checks that every link still
opens the application, scores fit honestly, and writes tailored, ATS-ready CVs and cover letters.
Then it critiques and improves them in a measured loop. **You press Apply.**

[![CI](https://github.com/Ayege/job-hunt-agents/actions/workflows/ci.yml/badge.svg)](https://github.com/Ayege/job-hunt-agents/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-3776AB?logo=python&logoColor=white)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
![Models](https://img.shields.io/badge/models-any%20via%20Agent%20Router-1f3a5f)
[![OWASP](https://img.shields.io/badge/OWASP-LLM%20%2B%20Agentic%20Top%2010%20mapped-b42318)](docs/security/frameworks.md)

[Quick start](#quick-start) · [How it works](#how-it-works) · [Configuration](#configuration) ·
[Privacy](#privacy) · [Security](#security-and-responsible-ai) · [Contributing](#contributing)

</div>

---

## Why this exists

Job boards are full of roles that won't sponsor a visa, links that are already dead, and
application forms that reward keyword matching. This project does the tedious, error-prone parts
for one candidate at a time, keeps the human in charge of what gets sent, and is tuned entirely
through a profile file. The code holds nothing about any particular person: your details live in
git-ignored files on your machine.

- **Only roles worth your time.** Visa and relocation evidence per job, free language and seniority
  filters, and a fit score that names your gaps honestly.
- **Every link works.** Each job is checked on the employer's live board before any AI is spent, and
  again before you see it. No dead postings, no "apply via account" detours.
- **Applications that pass HR software.** International reverse-chronological CV layout, standard
  headings, keyword coverage, PDF, Word and JSON Resume, plus a matching business-style cover letter.
- **Quality you can measure.** An independent panel scores each application out of 100. A quality
  loop fixes what the panel finds and keeps a version only if it scores higher with no new claims.
- **Truthful by construction.** Your master CV is the only source of facts. A reviewer, the panel
  and a deterministic scanner all check for invented claims.
- **Any model, any provider.** Agents are defined without naming a vendor. They run on the Claude
  Agent SDK or on any OpenAI-compatible model, optionally routed through
  [Agent Router](docs/agent-router.md) (Envoy AI Gateway).
- **Cost-aware.** A free filter chain runs before any model call, visa checks run only for jobs
  worth it, prompts are cache-friendly, and every command and agent has a budget.

> [!IMPORTANT]
> **It never applies for you.** There is no browser automation, form filling or email. Every
> document is an AI-assisted draft that you read, edit and send yourself
> ([ADR 0003](docs/adr/0003-never-submit.md)).

## How this started

I started this project to learn agentic AI by building something I actually needed. I was looking
for cloud security and platform roles abroad, and because I need an employer-sponsored work visa,
most of my time went into ruling jobs out: postings that don't sponsor, links that had already
closed, and a CV re-tailored by hand for every application. A real problem with real stakes turned
out to be a better teacher than any tutorial.

Coming from cloud security, I also wanted to learn what it takes to give AI agents real work without
trusting them blindly. Job postings are untrusted text that lands in a model's context, and what
comes out is a document with my name on it. So every feature had to answer two questions: does it
help, and what happens when a posting tries to hijack an agent or a model invents a claim?

What I learned building it:

| Area | What I learned | Where it lives |
|---|---|---|
| Multi-agent design | Keep the orchestration in plain code and give each agent one narrow job; a separate reviewer and an independent evaluator catch what the writer misses | `agents/catalog.py`, [ADR 0001](docs/adr/0001-code-orchestration.md) |
| Tools for agents | Wrap a sandboxed toolbox as MCP tools and give each agent only the tools it needs | `agents/toolbox.py`, `agents/backends/claude_sdk.py` |
| Model-agnostic agents | Define agents once without naming a vendor, then run them on the Claude Agent SDK or any OpenAI-compatible model, routed through Agent Router (Envoy AI Gateway) | [ADR 0002](docs/adr/0002-agent-neutral-backends.md), [docs/agent-router.md](docs/agent-router.md) |
| AI security | Prompt-injection fencing and detection, least privilege, SSRF blocking, and mapping each control to the OWASP LLM and Agentic Top 10, MITRE ATLAS and NIST AI RMF | [docs/security/](docs/security/frameworks.md) |
| Deterministic guardrails | Some checks shouldn't be left to a model: a plain-Python scanner flags numbers, employers, dates and certifications the master CV doesn't support | `domain/guardrails.py`, [ADR 0004](docs/adr/0004-deterministic-guardrails.md) |
| Measuring quality | Score every application with an independent panel, keep a revision only if it scores higher with no new claims, and roll back otherwise | `documents/quality.py`, `services/drafting.py` |
| Cost control | Run free filters before any model call, order prompts so providers can cache them, and cap the budget per command and per agent | [Costs](#costs) |
| Privacy by design | Personal data lives only in git-ignored files, never in images, and a test fails if it leaks into the repo | [Privacy](#privacy), [ADR 0005](docs/adr/0005-personal-data-out-of-repo.md) |

## How it works

```mermaid
flowchart LR
    A[Job feeds<br/>company boards · EURES · Bundesagentur ·<br/>Arbeitnow · visajobs · Job Bank] --> B[Collect + dedupe]
    B --> C[Pre-filter<br/>title · country · seniority ·<br/>language · excluded companies]
    C --> D[Link check<br/>live board / page loads]
    D --> E[Injection detector]
    E --> F[Triage agents<br/>visa analyst + fit scorer]
    F -->|fit ≥ 70 or near-miss| G[Draft<br/>tailor ⇄ reviewer]
    G --> H[Render<br/>PDF · Word · JSON · ATS check ·<br/>claims scanner]
    H --> I[Evaluate<br/>independent panel /100]
    I --> J[Quality loop<br/>improve → re-evaluate,<br/>keep only better + honest]
    J --> K[Tracker<br/>HTML · Excel · Apply links]
    K --> L((You review<br/>and apply))
```

All orchestration is plain Python. Every agent call goes through one runtime that picks the
configured backend, enforces budgets and writes an audit record. With a gateway configured, all model
traffic flows through Agent Router to Anthropic, AWS Bedrock, GCP Vertex, OpenAI, Azure, Ollama or
any OpenAI-compatible provider.

## Quick start

Requires Python 3.10+ and either an Anthropic login/API key or any OpenAI-compatible endpoint.

```bash
git clone https://github.com/Ayege/job-hunt-agents.git && cd job-hunt-agents
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.lock && pip install -e . --no-deps   # pinned, reproducible
pytest -q                          # offline test suite: no network, no API key

jobhunt init                       # creates config/profile.yaml and data/cv.md from fictional templates
cp .env.example .env               # placeholders for keys, paths and your privacy-guard terms
ant auth login                     # or set ANTHROPIC_API_KEY in .env
jobhunt llm --check                # confirm which backend and models run the agents
jobhunt config check               # validate your profile
```

Then make the personal files yours. All of them are git-ignored and never leave your machine except
as prompts to the model provider you configure:

| File | What to put in it |
|---|---|
| `data/cv.md` | Your master CV in Markdown: the **only** source of facts the agents may use |
| `config/profile.yaml` | Target roles and countries, languages, work authorization and permit routes, allowed headlines, excluded companies and titles, scoring priorities, `llm:` backend and models |
| `.env` | API keys, optional paths and budget, and `JOBHUNT_PRIVATE_TERMS` for the [privacy guard](#privacy) |

`config/companies.yaml` (tracked, shared) lists the employer job boards to watch. Add any employer
with `jobhunt add-company <careers URL>`.

## Daily workflow

```bash
jobhunt collect                        # free: fetch, dedupe, filter
jobhunt triage --limit 40              # link check + visa/fit agents  (~$0.006 / job)
jobhunt draft-all --include-maybe      # tailored CV + letter for shortlisted and near-miss jobs
jobhunt improve                        # quality loop: evaluate → fix → re-evaluate (target 80/100)
jobhunt report                         # open output/applications.html
jobhunt mark <job_id> applied          # after you submit
```

Or run `jobhunt daily` to do collect, triage and report in one step.

Open **`output/applications.html`** in any browser. It lists every application with a verified
**Apply** button, its CV and letter, the ATS score, the panel score and any guardrail warnings. The same
data is in `output/applications.xlsx`. Edit Status and Notes there, and `jobhunt report` reads them back.

Found a posting yourself? `jobhunt add-job --title … --company … --location … --file posting.txt`
puts it through the same pipeline.

## What you get per application

`output/<Company>_<Role>_<City>_<id8>/`

| File | Purpose |
|---|---|
| `<Name>_CV_<Company>.pdf` · `.docx` | Tailored CV: single column, standard headings, a letterhead with clickable email and profile links, `Title \| Company \| Location` role lines with right-aligned dates, real text (not images), PDF metadata |
| `<Name>_Cover_Letter_<Company>.pdf` · `.docx` | Business letter matching the CV: letterhead, date, recipient, subject line, human voice |
| `evaluation.md` | Independent panel score /100 (role fit, evidence, ATS, letter, honesty, clarity), verdict, top fixes |
| `quality.md` | Quality-loop history: score per round, kept or rolled back, remaining defects |
| `ats.md` | Keyword coverage (supported posting keywords shown vs missing), honest gaps, PDF parse check |
| `guardrails.md` | Deterministic check for numbers, certifications, employers or dates not in your master CV |
| `review.md` · `match.md` | Reviewer verdict and likely interview questions with evidence; requirement-by-requirement map |
| `resume.json` | Machine-readable copy in the open [JSON Resume](https://jsonresume.org/) schema |
| `company.md` (optional, yours) | Employer facts you checked in public sources, with links. The tailor, improver and evaluator read it, so a letter can cite them |

Across all jobs you also get `output/blockers.html`, which has one improvement plan per recurring gap,
ranked by how many near-miss roles it holds back. `output/skill_gaps.md` lists the skills and
certifications you miss most often.

## The quality pipeline

| Stage | Who | What it guarantees |
|---|---|---|
| Tailor | agent | Rewrites the master CV for the role: posting keywords, scope-first summary, ATS structure, human-voice letter |
| Reviewer | agent (read-only) | Hiring-manager critique; up to 2 revise rounds |
| ATS + claims check | code | Keyword coverage, PDF parse check, and a flag on anything not in the master CV |
| Panel | agent (read-only) | Independent score /100 on a fixed rubric; any fabrication forces "don't send" |
| Quality loop | agent + code | Fixes panel findings and deterministic defects (length, stock phrases, empty roles, missing keywords…). A round is **kept only if the score rises with no new unsupported claims**; otherwise it is rolled back |
| You | human | Final read, then Apply |

## Job sources

| Source | Coverage |
|---|---|
| Company boards | ~70 employers with relocation or sponsorship evidence on Greenhouse (incl. EU), Lever (incl. EU), Ashby, SmartRecruiters, Personio, Workable, Recruitee |
| [EURES](https://eures.europa.eu/) | The EU's job-mobility portal, covering every national employment service. Jobs are kept only with a direct apply link and an open deadline |
| [Bundesagentur für Arbeit](https://www.arbeitsagentur.de/) | Germany's federal job board (the data behind Make it in Germany) |
| [Arbeitnow](https://www.arbeitnow.com/) | Employers that flag visa sponsorship |
| visajobs | A community daily list with quoted sponsorship evidence |
| [Job Bank](https://www.jobbank.gc.ca/) (Canada) | Your saved searches; postings open to international candidates are flagged as visa-friendly. Honors the site's 5-second crawl delay |

The tool uses only official APIs and public feeds. It never scrapes past bot protection: sites that
block automated clients (LinkedIn, Make it in Germany, Relomote) are reached through their data
sources or not at all.

## Configuration

Everything is a setting in your profile, `config/profile.yaml`. The full annotated example is
[`config/profile.example.yaml`](config/profile.example.yaml). Only `candidate`, `search` and
`scoring` are required; every `hunt:` value has a sensible default.

<details>
<summary><strong>Profile settings reference</strong></summary>

| Setting | What it controls | Default |
|---|---|---|
| `candidate.*` | Name, base, citizenship, languages, work authorization, permit routes per country, allowed headlines, differentiators. Drafting agents see these (never `relocating_with`) | — |
| `search.keywords` · `target_countries` | What the sources search for, and where | — |
| `search.exclude_countries` · `exclude_companies` · `exclude_title_words` | Hard filters applied in plain Python, before any AI | — |
| `search.languages_you_cannot_work_in_yet` | Postings written in these languages are skipped for free | — |
| `search.companies_file` | Which company-board list to use | `config/companies.yaml` |
| `scoring.shortlist_min_score` · `priorities` | Shortlist bar, and what matters to you (the fit scorer reads it verbatim) | `70` |
| `hunt.cost_mode` | `economy` · `balanced` · `quality`: model per role and review/polish rounds | `balanced` |
| `hunt.sources.*` | Turn each source on or off | all on |
| `hunt.source_options.*` | Arbeitnow pages, Bundesagentur days, EURES period and results per keyword, Job Bank searches and limits | 3 · 7 · last week · 50 · none |
| `hunt.role_keywords` | What counts as an in-scope role (ordering, board narrowing) | cloud/platform/security set |
| `hunt.triage.visa_check` | `after_fit` (visa agent only for jobs worth it) or `always` | `after_fit` |
| `hunt.triage.visa_check_min_fit` · `description_chars` · `concurrency` | Visa-check bar, posting length sent to agents, parallel jobs | `55` · `8000` · `8` |
| `hunt.thresholds.near_miss` · `gap_min_fit` | "Worth a look" band; roles counted in gap reports | `60` · `45` |
| `hunt.drafting.*` | Review rounds, quality rounds and target (from `cost_mode` unless set), near-miss drafting, max drafts per run, skip unchanged evaluations | preset · on · 10 · on |
| `hunt.documents.file_prefix` | File names, e.g. `Alex_Rivera_CV_<Company>.pdf` | candidate name |
| `hunt.retention.*` | Days to keep closed jobs, filtered jobs and audit entries (`jobhunt purge`) | 90 · 30 · 365 |
| `hunt.gap_plans_file` | Your personal improvement plans (overrides the generic ones) | `config/gap_plans.yaml` |
| `llm.*` | Backend, Agent Router gateway, model per role (overrides the preset), price table | see [Models](#models-and-providers) |

</details>

<details>
<summary><strong>Environment variables</strong></summary>

Set these in your shell or in `.env`: copy [`.env.example`](.env.example). `.env` is git-ignored.
All are optional.

| Variable | What it controls | Default |
|---|---|---|
| `ANTHROPIC_API_KEY` | Claude API key | your `ant auth login` session |
| `OPENAI_API_KEY` · `OPENAI_BASE_URL` | Key and endpoint for the OpenAI-compatible backend (key name set by `llm.api_key_env`) | — · `https://api.openai.com/v1` |
| `JOBHUNT_GATEWAY` | Agent Router URL; overrides `llm.gateway` | — |
| `JOBHUNT_PROFILE` | Profile file to load | `config/profile.yaml` |
| `JOBHUNT_DB` | SQLite tracker | `data/jobs.db` |
| `JOBHUNT_OUTPUT` | Folder for tailored CVs and letters | `output` |
| `JOBHUNT_AUDIT_LOG` | Guardrail and agent-run audit log | `data/audit.jsonl` |
| `JOBHUNT_MAX_BUDGET_USD` | Spending cap per command | `2.00` |
| `JOBHUNT_PRIVATE_TERMS` | Comma-separated personal details (name, email, phone, city, LinkedIn handle, former employers) that must never appear in committed files; see [Privacy](#privacy) | candidate name from your profile |

</details>

**Several searches side by side:** `jobhunt --profile config/profile-berlin.yaml collect` (or
`JOBHUNT_PROFILE=...`). Every `config/profile*.yaml` except the example is git-ignored. Set
`JOBHUNT_DB` and `JOBHUNT_OUTPUT` to keep each search's tracker and files apart.

### Models and providers

Choose the backend and a model per role in `config/profile.yaml`:

```yaml
llm:
  backend: openai-compatible        # or claude-agent-sdk
  gateway: http://localhost:1975    # Agent Router: aigw run --listen-address 127.0.0.1 deploy/agent-router/config.yaml
  models:
    triage: gpt-4.1-mini            # cheap model for scoring every job
    tailor: claude-sonnet-5-5       # strong writer
    reviewer: claude-opus-5-5
    evaluator: gpt-4.1              # a different vendor from the writer, for a more independent judge
```

[`deploy/agent-router/config.yaml`](deploy/agent-router/config.yaml) routes `claude-*` models to
Anthropic, with automatic fallback to Claude on AWS Bedrock. Every other model goes to an
OpenAI-compatible provider. Keys come from your environment and never touch the file. Full guide:
**[docs/agent-router.md](docs/agent-router.md)**.

### Costs

| Step | Typical cost |
|---|---|
| Collect, link checks, filters, reports | free |
| Triage / rescore | ~$0.006 per job |
| Draft (tailor + reviewer) | ~$0.75–0.85 per application |
| Evaluate | ~$0.15 per application |
| Quality loop round (improve + re-evaluate) | ~$0.20–0.25 |

<details>
<summary><strong>How costs are kept down</strong></summary>

| Lever | Effect |
|---|---|
| Free filter chain | Plain Python removes jobs by title, country, seniority, language, excluded company and dead link before any model sees them |
| `cost_mode` presets | `economy` runs the reviewer and evaluator on mid-tier models with 1 review and 1 polish round; `balanced` keeps a strong evaluator; `quality` spends more rounds |
| Visa check after fit | The web-searching visa agent (the pricier triage agent) runs only when the fit score clears `visa_check_min_fit` |
| Cache-friendly prompts | Stable content (master CV, candidate context) comes first and the job last, so providers can reuse the cached prefix |
| Shorter postings | `description_chars` caps the posting text sent to agents |
| No repeat evaluations | The panel is skipped when the CV and letter haven't changed since the last rating |
| Reversible quality loop | Stops at the target score; rounds that don't help are rolled back, never repeated |
| Budgets everywhere | Per-agent turn and budget caps, a per-command budget (`JOBHUNT_MAX_BUDGET_USD`), gateway token limits |
| Mix providers per role | Route cheap roles to cheap models through Agent Router (`llm.models`) |

</details>

## Command reference

| Group | Commands |
|---|---|
| Set up | `init` · `config check` · `llm [--check]` · `--profile <file>` (global) · `--log-json` (global) |
| Find and score | `collect` · `triage [--limit N]` · `rescore [--min-fit 45]` · `verify [--all]` · `add-company <url\|name>` · `add-job --title … --company … --location … [--file F]` |
| Write and polish | `draft <id>` · `draft-all [--max N] [--include-maybe]` · `evaluate [id]` · `improve [id] [--target 80] [--rounds 3]` · `humanize [id]` · `ats` · `pdf <id>` |
| Review progress | `report` · `export` · `gaps` · `blockers` · `mark <id> <status>` · `show <id>` · `organize` · `daily [--limit N]` |
| Operations | `stats [--days N]` · `backup [--to FILE]` · `purge` · `privacy export\|delete --confirm DELETE` · `eval-fit labels.csv` |

Run `jobhunt <command> --help` for every option.

## Privacy

The code never holds personal data. These are git-ignored and excluded from container images:
`config/profile*.yaml` (except the example), `config/gap_plans.yaml`, `config/watchlist.yaml` (your
own notes on employers to check by hand), `data/` (your CV, stories, tracker and audit log),
`output/`, `.env`, backups and privacy exports. The repo ships fictional templates instead
(`config/profile.example.yaml`, `data/cv.example.md`). Family details in your profile are never sent
to the drafting agents.

The repo never lists your details, not even inside the privacy check. Put them in your git-ignored
`.env`:

```bash
JOBHUNT_PRIVATE_TERMS=Your Name,you@example.com,+00 000 000 0000,Your City,linkedin.com/in/your-handle
```

`test_repo_code_has_no_personal_details` (also run by the pre-commit hook) then fails if any of those
terms, or the candidate name in your profile, appears in a file git would commit. With neither set,
the check is skipped. Don't list the GitHub handle your fork is published under, or the README's own
links will trip the check.

`jobhunt privacy export` bundles everything the tool holds about you into
`data/privacy-export-<timestamp>.zip`, readable only by your user. `jobhunt privacy delete --confirm
DELETE` erases it all, including the database's WAL files, tracker backups and earlier exports.

## Security and responsible AI

| Control | Where |
|---|---|
| Untrusted web text is fenced and scanned for prompt injection before any agent runs | `domain/rules.py`, `domain/guardrails.py` |
| Least privilege on every backend: allowlisted tools, folder sandbox, `.md`-only writes, SSRF block, no shell, browser or email | `agents/catalog.py`, `agents/toolbox.py` |
| The reviewer, which holds your CV, can fetch only the job's own links and the sources in `company.md`; agent-written drafts have images and resource-loading HTML removed, so previewing one can't leak data | `agents/toolbox.py`, `domain/rules.py` |
| Honesty is checked by the reviewer, the panel and a deterministic claims scanner | `agents/prompts.py`, `domain/guardrails.py` |
| Reports treat job text as hostile: HTML is escaped under a strict CSP, Excel cells never hold live formulas, the digest escapes Markdown, and only `http(s)`/`mailto` links are rendered | `reporting/` |
| Audit trail of every agent run and guardrail hit | `infra/audit.py` → `data/audit.jsonl` |
| Budgets and turn caps per agent and command; gateway token limits | `agents/spec.py`, `deploy/agent-router/` |
| Never submits; family details never reach drafting agents | by design |

Documentation: [framework map](docs/security/frameworks.md) (OWASP LLM Top 10 2025/2026, OWASP
Agentic Top 10 2026, MITRE ATLAS, NIST AI RMF + AI 600-1, ISO/IEC 42001, EU AI Act) ·
[threat model](docs/security/threat-model.md) · [system card](docs/security/system-card.md) ·
[incident runbook](docs/security/incident-response.md) · [SECURITY.md](SECURITY.md)

<details>
<summary><strong>Engineering baseline</strong></summary>

| Area | What's in place |
|---|---|
| **Quality gates (CI)** | Tests on Python 3.10–3.13 with an 80% coverage gate, ruff, mypy, bandit, pip-audit and gitleaks ([`ci.yml`](.github/workflows/ci.yml)) |
| **Supply chain** | Pinned lockfiles (`requirements.lock`, `requirements-dev.lock`), a CycloneDX SBOM in CI, and release images built with SBOM + provenance and signed keylessly with cosign ([`release.yml`](.github/workflows/release.yml)) |
| **Configuration** | Profiles validated against a typed schema at load time: typos and wrong types are errors (`jobhunt config check`) |
| **Reliability** | HTTP retries with exponential backoff and jitter, `Retry-After` support, per-host rate limits and timeouts; failed jobs retry on the next run; link errors never close jobs |
| **Data** | SQLite with WAL and busy timeouts, versioned migrations (`PRAGMA user_version`), online backups, retention (`jobhunt purge`) |
| **Observability** | JSON logs with a per-command run id (`--log-json`), an audit trail of every agent run (model, backend, prompt version, tools, cost), `jobhunt stats`, optional OpenTelemetry spans (`[observability]` extra) |
| **AI quality** | Independent evaluator, reversible quality loop, deterministic checks, and `jobhunt eval-fit` to measure the fit scorer against your own labels before you change prompts or models |
| **Container and Kubernetes** | Multi-stage image containing only public files, non-root, read-only root filesystem, dropped capabilities, seccomp, no service-account token, personal files mounted from a Secret, network policy allowing only DNS and public HTTPS |
| **Governance** | [ADRs](docs/adr/), [CONTRIBUTING](CONTRIBUTING.md), [CHANGELOG](CHANGELOG.md) (semver), [SECURITY](SECURITY.md), Apache-2.0 [LICENSE](LICENSE) |

Deliberately not built yet ([ADR 0006](docs/adr/0006-sqlite-single-user.md)): a multi-user API,
SSO and per-user tenancy. The services layer is ready for an API on top when one is needed.

</details>

## Architecture

```
src/jobhunt/
├── domain/      models · rules · guardrails            pure logic, no I/O
├── infra/       config · schema (validated profile) · db (SQLite, migrations) · http (retries,
│                rate limits) · audit · logging_setup (JSON logs, run ids) · telemetry (OpenTelemetry)
├── sources/     boards (7 ATS) · eures · bundesagentur · arbeitnow · visajobs · jobbank
├── agents/      spec · catalog · toolbox · prompts · models · runtime
│   └── backends/    claude_sdk · openai_compat
├── services/    collect · prefilter · links · triage · drafting · discover · gaps · operations
├── documents/   pdf · word · letter · json_resume · ats · quality · files
├── reporting/   tracker · excel · html · digest · blockers · outputs
└── cli.py       argument parsing only
```

Dependencies point inward: `cli` → `services`/`reporting` → `agents`/`documents`/`infra` →
`domain`. Agents are vendor-neutral `AgentSpec`s and backends are adapters, so behaviour is the same
whichever model runs underneath. Key decisions are recorded in [`docs/adr/`](docs/adr/).

## Deploy

- **Locally:** run `jobhunt daily` from cron or launchd.
- **Kubernetes:** [`k8s/cronjob.yaml`](k8s/cronjob.yaml). Your CV and profile are mounted from a
  Secret and are never baked into the image.
- **Agent Router:** run `aigw run --listen-address 127.0.0.1 deploy/agent-router/config.yaml`
  locally (in Docker, publish with `-p 127.0.0.1:1975:1975`, never `-p 1975:1975`: anyone who can
  reach the port spends your provider keys), or deploy the same resources to a cluster running
  Agent Router. See [docs/agent-router.md](docs/agent-router.md).
- **GitHub Actions:** [`deploy/github-actions-daily.yml`](deploy/github-actions-daily.yml) runs the
  pipeline every weekday morning.

> [!WARNING]
> The GitHub Actions job needs your CV and profile in the repository, so run it **only from a
> private copy**, never from a public fork. Add your API key as an Actions secret.

## Limitations

- Fit scores vary by about ±8 points between identical runs; treat 60–70 as one band.
- Sponsorship evidence is often third-party, so confirm it with the recruiter early.
- Drafting quality depends on the model, and smaller models may follow the long instructions less
  well. The panel, quality checks and claims scanner still check every draft.
- Prompts, including your CV, are sent to the model provider you configure.

## Contributing

Contributions are welcome: new job sources, ATS parsers, agents and fixes. Read
[CONTRIBUTING.md](CONTRIBUTING.md) first. In short: never commit personal data, keep the honesty
checks in the path, use official APIs only, and keep CI green.

```bash
pip install -r requirements-dev.lock && pip install -e . --no-deps
pre-commit install                     # ruff, mypy, gitleaks, no-personal-data check
pytest -q                              # recorded API fixtures and mocked models: no network
python -m coverage run -m pytest -q && python -m coverage report    # gate: 80%
python -m mypy src/jobhunt && ruff check src tests && bandit -q -r src -c pyproject.toml
pip-audit -r requirements.lock
```

Report security issues privately; see [SECURITY.md](SECURITY.md).

## License

[Apache License 2.0](LICENSE).

This project is not affiliated with any job board, employer or model provider named here.
Applications are AI-assisted drafts: review every document before you send it.
