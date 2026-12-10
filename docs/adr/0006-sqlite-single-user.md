# 0006. SQLite tracker and a single-user CLI; service mode deferred

**Context.** Enterprise deployments may want many users, an API and a web UI.

**Decision.** Keep a single-user CLI with a SQLite tracker (WAL, versioned migrations, online backups,
retention). The services layer has no CLI dependencies, so an API (e.g. FastAPI) and a worker queue
can be added on top without rewriting the core.

**Consequences.** Simple to run and secure by default. Multi-user needs, when they arise: an API
layer, authentication (OIDC/SSO), per-user isolation of profiles/CVs/trackers, a server database
(PostgreSQL) behind the same `infra/db.py` interface, and a GDPR/AI-Act review if the tool is ever used
to assess other people.
