# Threat model

## Data flow and trust boundaries

```
 [Untrusted]                      [Trusted process: jobhunt]                         [Trusted, human]
 job feeds, company boards  ──▶  collect → pre-filter → link check → injection detector
 fetched web pages               │                                   │
                                 ▼                                   ▼
                          SQLite tracker ◀── typed save tools ◀── agents (AgentSpec, least privilege)
                          data/jobs.db                               │  tools: toolbox (sandboxed)
                                 │                                   ▼
                                 └──────▶ output/<job>/ (md, pdf, docx) ──▶ guardrails.md, evaluation.md
                                                                                   │
 [Semi-trusted]  model providers via Agent Router (Anthropic, Bedrock, Vertex,     ▼
                 OpenAI, Ollama...) — sees prompts, never provider keys       you review and submit
```

Boundaries: (1) web content → process (everything from the web is untrusted, fenced and scanned);
(2) process → model provider (prompts leave the machine; keys stay in the gateway or memory);
(3) process → human (outputs are drafts with reports, never auto-sent).

## Assets

| Asset | Why it matters |
|---|---|
| Master CV and profile | Personal data; the single source of truth for every claim |
| Tailored CVs and letters | Sent under the candidate's name; a false claim harms their reputation |
| Provider credentials | Spend and account access |
| Tracker and audit log | Integrity of decisions and history |

## STRIDE

| Threat | Example | Mitigation | Residual risk |
|---|---|---|---|
| **S**poofing | A fake posting impersonates a sponsoring employer | Company boards from config, link verification on the employer's own ATS, recruiter confirmation | Feed postings can still be misleading; human checks |
| **T**ampering | Posting text alters an agent's output or a score | Fencing (postings, fetched pages and triage notes; tag look-alikes stripped), detector, typed tools that re-validate every value (enums, ranges, list sizes) and only write the job the agent was given, code-run loops | A subtle bias in a score; bounded by guardrails and review |
| **R**epudiation | "Which agent wrote this claim?" | Audit log of every agent run (agent, backend, model, tools, cost, folder) | Log is local; back it up if needed |
| **I**nformation disclosure | CV or keys exfiltrated via a tool or prompt; a fetch steered to cloud metadata or the LAN (SSRF) | No outbound-write tools; `fetch_url` and the link checker only reach public http(s) addresses, checked on every redirect hop and on the address actually connected to (`infra/netguard.py`); keys never in context; family details excluded; privacy exports written to `data/` with mode 0600. Agents that hold the CV can't choose a URL: the reviewer fetches only an exact allowlist (the job's posting and apply links, the sources in the candidate's `company.md`), and every other CV-holding agent has no network tool. Model-written Markdown loses images and resource-loading HTML, so previewing a draft can't send data anywhere (`domain.rules.strip_remote_content`). Agent Router runs on loopback (`--listen-address 127.0.0.1`; Docker publishes to `127.0.0.1` only) | Prompts (CV included) are sent to the chosen provider by design. The visa analyst can fetch any public URL, but it sees only the posting and the candidate's citizenship. Web-search queries (Claude backend) go to the provider's search service, not to an attacker. Plain Markdown links still work and need a click |
| **D**enial of service | Token floods, endless loops | Turn and budget caps per agent and command; gateway token limits | Provider outages: Agent Router failover |
| **E**levation of privilege | An agent gets file, shell or network powers it shouldn't | Deny-by-default, allowlists enforced in code, folder sandbox, writes limited to the agent drafts (`match.md`, `cv.md`, `cover_letter.md`, `review.md`: never the candidate's `company.md` or code-written reports), no shell/browser/email tool | Claude SDK built-in web search remains for two agents (read-only) |

## Abuse cases tested

Prompt injection in postings (6 patterns), fence escape (`</untrusted_posting>` in text), path
traversal (`../../etc/passwd`), non-Markdown writes, SSRF to `127.0.0.1` and `file://`, a model
calling a tool outside its allowlist, invented numbers/certifications/employers/dates in a draft.
See `tests/test_offline.py`.

Also, in `tests/test_security_hardening.py`: SSRF through a redirect to cloud metadata and through
DNS rebinding, feed links pointing at private addresses, fence escapes in fetched pages, out-of-schema
tool values (an HTML verdict, a score of 1000) and writes to another job, agent writes to
`company.md`, formula injection in the Excel tracker (`=HYPERLINK(...)` job titles), `javascript:`
links and markup in the HTML and Markdown reports, the privacy export's location and permissions, a
reviewer asked to fetch a URL carrying CV data, and remote images (inline, reference, shortcut, HTML)
in agent-written Markdown.

## Output encoding

Text from feeds and agents is data in every report: HTML is escaped and served under a
Content-Security-Policy that allows no script; Excel cells that would start a formula are stored as
text; the Markdown digest (published to the GitHub Actions run summary) escapes Markdown and HTML;
links become clickable only for `http`, `https` and `mailto` (`domain.rules.safe_url`).

## Supply chain

Every Python dependency is pinned with its sha256 hash (`requirements.lock`, `requirements-dev.lock`,
generated with `pip-compile --generate-hashes --allow-unsafe`), so pip refuses any download that
doesn't match. The container installs with `--require-hashes` from a base image pinned by digest,
and the GitHub Actions in every workflow are pinned to commit SHAs. Residual: if a future
dependency ships only as source, pip's build isolation fetches its build tools without a hash check
(today every dependency installs from a prebuilt wheel: checked in the container build), and the
pinned base image doesn't pick up OS security fixes until its digest is
bumped (let Dependabot do this for `docker` and `github-actions`).
