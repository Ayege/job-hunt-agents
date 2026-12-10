# AI incident response runbook

Keep it simple: contain, check the audit log, fix, record what changed.

| Incident | Detect | Contain | Fix and follow up |
|---|---|---|---|
| **A false claim was sent** in a CV or letter | Recruiter question; `guardrails.md` or `evaluation.md` flagged it | Stop using that draft; `jobhunt mark <id> skipped` if needed | Send a short correction to the recruiter. Find the run in `data/audit.jsonl` (folder = job id). Add the pattern to `domain/guardrails.unsupported_claims` or the tailor's rules, with a test |
| **Prompt injection detected** (`⚠ suspicious posting`, `security_flags`) | Tracker badge; audit event `guardrail/prompt_injection` | Don't draft that job; mark it skipped | Read the posting; if the detector missed a variant, add the pattern and a test case |
| **Unexpected spend** | Command cost summary; gateway logs; audit `cost_usd` | Lower `JOBHUNT_MAX_BUDGET_USD`; stop the run (Ctrl-C) | Check which agent and model in the audit log; tighten `max_turns`/budget in `agents/catalog.py`; add gateway token limits |
| **Leaked API key** | Key seen in a file, log or commit | Revoke it at the provider (or `ant auth logout`) | Rotate; keep keys in env or the gateway only; check `.env` is git-ignored |
| **Wrong company or job keeps appearing** | Tracker | Add it to `search.exclude_companies` / `exclude_title_words` | Re-run `jobhunt report`; the exclusion applies everywhere |
| **Provider outage** | Agent runs fail (`ok: false` in audit) | Retry later; failed jobs stay `new` and are retried | Route through Agent Router with fallback (`deploy/agent-router/config.yaml`) or switch `llm.models` |

Record each incident (date, what happened, what changed) in the commit message of the fix.
