# 0001. Orchestrate agents in code, not inside an agent

**Context.** Drafting first used a lead agent that delegated to tailor and reviewer subagents. That
tied the flow to one SDK's subagent feature, made cost less predictable and let an agent decide the
process.

**Decision.** All flows (triage, draft, evaluate, quality loop) are plain Python. Agents do one job
each; code decides the order, the number of rounds and when to stop.

**Consequences.** Identical behaviour on every backend; bounded, testable loops (max review and
quality rounds); goals can't be hijacked by content (OWASP ASI01). We lose some agent flexibility,
which we don't need.
