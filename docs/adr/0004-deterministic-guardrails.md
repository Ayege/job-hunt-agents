# 0004. Deterministic guardrails alongside AI reviewers

**Context.** AI reviewers can miss fabrications or be influenced by injected text.

**Decision.** Pair every AI check with a deterministic one: an injection detector before triage, an
unsupported-claims scanner and quality checks after rendering, and a quality loop that keeps a round
only if the score rises with no new unsupported claims.

**Consequences.** Checks that can't be argued with; false positives are tuned against real data
(the detector flags 0 of 1,443 real postings) and covered by tests.
