# Contributing

Thanks for helping. This project helps one candidate at a time and handles personal data, so a few
rules matter more than usual.

## Ground rules

- **Never commit personal data.** Profiles, CVs, trackers and outputs are git-ignored; use the
  fictional templates (`config/profile.example.yaml`, `data/cv.example.md`) in tests and docs. The
  test `test_repo_code_has_no_personal_details` and the gitleaks hook enforce this. Put your own
  name, email, phone, city and LinkedIn handle in `JOBHUNT_PRIVATE_TERMS` in your `.env` so the test
  can check for them; the terms never enter the repo.
- **The tool never submits applications.** Don't add browser automation, form filling or email.
- **Honesty first.** Agents may only use facts from the master CV; new features must keep the
  reviewer, evaluator and claims-scanner checks in the path.
- **Respect sources.** Use official APIs and feeds; never scrape past bot protection.

## Development setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.lock && pip install -e . --no-deps
pre-commit install
pytest -q && python -m mypy src/jobhunt && ruff check src tests
```

## Making a change

1. Open an issue or a short design note for anything non-trivial (see `docs/adr/` for decisions).
2. Keep the layers: `domain` (pure) ← `agents`/`documents`/`infra` ← `services`/`reporting` ← `cli`.
3. Add or update tests: parsers get fixture tests, guardrails get abuse cases, agents get catalog
   tests (least privilege).
4. Update `CHANGELOG.md` under "Unreleased" and the README if behaviour or settings change.
5. CI must pass: tests with coverage ≥ 80%, ruff, mypy, pip-audit, bandit, gitleaks.

## Adding things

- **A job source:** `sources/<name>.py` with `parse()` (pure, tested with a recorded fixture in
  `tests/fixtures/`) and `fetch()`; register it in `services/collect.py` and `hunt.sources`.
- **An agent:** one function in `agents/catalog.py` (prompt, role, logical tools, budget). It runs
  on every backend; add it to the least-privilege test.
- **A setting:** add it to `HUNT_DEFAULTS` and the schema in `infra/schema.py`, document it in
  `config/profile.example.yaml` and the README configuration table.
- **A dependency:** add it to `pyproject.toml`, then regenerate both hash-pinned lockfiles (the
  Docker build installs with `--require-hashes`, so a stale lockfile breaks it):

  ```bash
  pip install pip-tools
  pip-compile --generate-hashes --allow-unsafe --strip-extras --output-file=requirements.lock pyproject.toml
  pip-compile --generate-hashes --allow-unsafe --extra=dev --strip-extras --output-file=requirements-dev.lock pyproject.toml
  ```

## Security issues

Please report them privately; see [SECURITY.md](SECURITY.md).
