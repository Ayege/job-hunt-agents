# Changelog

All notable changes are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/)
and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- `JOBHUNT_PRIVATE_TERMS`: personal details (name, email, phone, city, LinkedIn handle, former
  employers) that must never appear in committed files, set in the git-ignored `.env`.
- GitHub issue forms, a pull-request checklist and Dependabot updates for GitHub Actions.
- `.env.example` documents every environment variable the tool reads.

### Changed
- The personal-data guard (`test_repo_code_has_no_personal_details` and the `no-personal-data`
  pre-commit hook) no longer hardcodes any terms. It reads them from `JOBHUNT_PRIVATE_TERMS` and the
  active profile's candidate name, and scans every file git would commit instead of only `src/`,
  `docs/` and the README. With no terms configured it is skipped.
- Test fixtures use fictional candidates and employers only.
- The `watchlist:` notes moved out of `config/companies.yaml` into the git-ignored
  `config/watchlist.yaml`; the shared file now holds only `boards:`.
- README rewritten for the public repository; package metadata (version, URLs, classifiers) aligned
  with this changelog.
- `jobhunt privacy export` writes to `data/privacy-export-<timestamp>.zip` with owner-only
  permissions instead of the repository root.
- The digest's visa column uses the same labels as the HTML tracker ("✅ sponsors", "🟢 likely", …).
- The Word cover letter uses the same navy as the PDF and the Word CV.
- Internal clean-up with no change to the rendered PDF or Word output: one Markdown CV parser shared
  by the PDF, Word and JSON Resume renderers, one letter layout for both letter formats, shared
  application-folder file names, date and location helpers for the job sources, a shared HTML page
  shell, and smaller functions in the Excel tracker, digest, board fetchers and CLI. PDF and Word
  libraries load only when documents are rendered.

### Fixed
- `.gitignore` now covers extra profiles (`config/profile-*.yaml`), `jobhunt privacy export`
  archives, tracker backups, `.env.*` and `config/watchlist.yaml`, and `output/.gitkeep` is tracked
  as intended. `.dockerignore` excludes the same personal files.
- JSON Resume export: positions no longer keep a leading `### `, and a CV without a `# Name` heading
  no longer has its first contact line taken as the name.
- `jobhunt privacy delete` also removes the SQLite WAL/SHM files, tracker backups and privacy exports.

### Security
- `fetch_url` and the link checker only reach public http(s) hosts, checked on every redirect hop and
  on the connected address (no localhost, private networks or cloud metadata endpoints).
- Agents can write only their own drafts (`match.md`, `cv.md`, `cover_letter.md`, `review.md`);
  fetched pages are size-capped and fenced as untrusted, and save-tool results are validated.
- Reports treat job text as hostile: escaped HTML with a Content-Security-Policy, no live formulas in
  Excel, Markdown escaping in the digest, and no `javascript:`, `data:` or `file:` links.
- The reviewer agent, which holds the CV, can fetch only the job's own links and the sources listed
  in `company.md`; it cannot choose URLs.
- Agent-written Markdown (`cv.md`, `cover_letter.md`, `review.md`, `evaluation.md`,
  `improvements.md`) has images and resource-loading HTML removed, so previewing a draft cannot send
  data anywhere.
- GitHub Actions are pinned to commit SHAs; the SBOM tool is pinned in CI.
- Lockfiles pin every dependency by sha256 hash, the container build installs with
  `--require-hashes`, and the Docker base image is pinned by digest.
- Agent Router docs bind the gateway to `127.0.0.1` (`aigw run --listen-address 127.0.0.1`,
  `docker run -p 127.0.0.1:1975:1975`) so other hosts cannot spend your provider keys.
- Dependabot also bumps the pinned Docker base image, so the container picks up OS security fixes.
- The Kubernetes network policy allows HTTPS only to public addresses, blocking private, link-local
  (cloud metadata) and carrier-grade NAT ranges.

## [1.0.0] - 2026-12-01

### Added
- Agent-neutral architecture: vendor-free `AgentSpec` catalog, sandboxed toolbox, Claude Agent SDK
  and OpenAI-compatible backends, optional routing through Agent Router (Envoy AI Gateway).
- Sources: company boards on seven ATS (Greenhouse, Lever, Ashby, SmartRecruiters, Personio,
  Workable, Recruitee, incl. EU hosts), EURES, Bundesagentur, Arbeitnow, visajobs; `add-company`.
- Link verification before any AI spend; tracker with HTML and Excel views and one-click Apply.
- Drafting with tailor ⇄ reviewer loop, ATS-ready CV (PDF, Word, JSON Resume), business-letter
  cover letter, independent evaluator, measured and reversible quality loop.
- AI protections: prompt-injection fencing and detection, unsupported-claims scanner, audit log,
  least privilege on every backend; mapping to OWASP LLM and Agentic Top 10, MITRE ATLAS, NIST AI
  RMF, ISO/IEC 42001 and the EU AI Act.
- Parametrisable hunt (`hunt:` settings), cost presets, multi-profile support, `jobhunt init`.
- Skill-gap and blocker reports.
- Enterprise baseline: config schema validation, structured logging, versioned DB migrations with
  backups and retention, HTTP retries and rate limits, CI with tests, coverage, types, lint and
  security scans, pinned dependencies, SBOM, hardened container and Kubernetes manifests, ADRs,
  privacy export/delete.

### Security
- Personal data is never baked into container images (`.dockerignore`, template-only `COPY`).
