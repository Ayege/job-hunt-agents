# Architecture decision records

Short records of decisions that shape the system: context, the decision, and its consequences.
Add a new numbered file for each significant decision; never rewrite an accepted one (supersede it).

| # | Decision | Status |
|---|---|---|
| [0001](0001-code-orchestration.md) | Orchestrate agents in code, not inside an agent | Accepted |
| [0002](0002-agent-neutral-backends.md) | Vendor-neutral agent specs with interchangeable backends, routed via Agent Router | Accepted |
| [0003](0003-never-submit.md) | The system never submits applications | Accepted |
| [0004](0004-deterministic-guardrails.md) | Deterministic guardrails alongside AI reviewers | Accepted |
| [0005](0005-personal-data-out-of-repo.md) | Personal data lives only in git-ignored files and runtime mounts | Accepted |
| [0006](0006-sqlite-single-user.md) | SQLite tracker and a single-user CLI; service mode deferred | Accepted |
