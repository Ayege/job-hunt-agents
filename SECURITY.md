# Security policy

## Reporting a vulnerability

Please report security issues privately via GitHub's **"Report a vulnerability"** (Security
Advisories) on this repository rather than opening a public issue. Include steps to reproduce,
the affected file or command, and the impact. You'll get an acknowledgement within a few days.

In scope: prompt-injection bypasses, sandbox escapes in `agents/toolbox.py` (path traversal,
writing files outside the agent drafts, SSRF via `fetch_url` or the link checker, including through
redirects or DNS rebinding), script or formula injection in the generated reports (HTML, Excel,
Markdown digest), an agent reaching a tool outside its allowlist,
leaks of credentials or personal data, and fabricated claims slipping past the guardrails.

## How the system protects itself

- [Framework map](docs/security/frameworks.md): OWASP Top 10 for LLM Applications (2025/2026),
  OWASP Top 10 for Agentic Applications (2026), MITRE ATLAS, NIST AI RMF and AI 600-1,
  ISO/IEC 42001, EU AI Act
- [Threat model](docs/security/threat-model.md) · [System card](docs/security/system-card.md) ·
  [Incident response](docs/security/incident-response.md) ·
  [Agent Router setup](docs/agent-router.md)

## Handling secrets

Never commit keys. Use `ant auth login`, environment variables, or let Agent Router hold provider
keys (`deploy/agent-router/config.yaml` reads them from the environment).
