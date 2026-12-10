# 0005. Personal data lives only in git-ignored files and runtime mounts

**Context.** The tool processes a CV, profile, application history and personal stories.

**Decision.** Personal files are git-ignored and excluded from images (`.dockerignore`); the repo
ships fictional templates; Kubernetes mounts personal files from a Secret. A test and a pre-commit
hook fail if personal details appear in tracked code or docs. `jobhunt privacy export|delete`
implement portability and erasure.

**Consequences.** Safe to publish the repo and images; each user runs `jobhunt init`.
