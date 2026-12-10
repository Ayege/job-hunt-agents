# 0003. The system never submits applications

**Context.** Auto-applying tools exist; they send unreviewed applications under a person's name,
click through captchas and break site terms.

**Decision.** No browser automation, form filling or email. The output is a verified Apply link plus
reviewed documents; a human submits.

**Consequences.** Lower throughput, much lower risk of false claims, account bans or reputational
damage (OWASP LLM06/ASI09). Stated in the README and enforced by having no such tools.
