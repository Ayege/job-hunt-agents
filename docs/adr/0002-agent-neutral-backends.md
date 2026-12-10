# 0002. Vendor-neutral agent specs with interchangeable backends

**Context.** Users want to choose providers and models, mix them per role, and route traffic
through a gateway for keys, failover and limits.

**Decision.** Agents are `AgentSpec`s (prompt, role, logical tools, folder, budget) in
`agents/catalog.py`. Tools are defined once in `agents/toolbox.py`. Two backends adapt specs:
the Claude Agent SDK and an OpenAI-compatible tool loop. Both can go through Agent Router.

**Consequences.** One sandbox and one least-privilege model for every backend; new providers need no
code. Web search exists only on the Claude backend; other backends fall back to `fetch_url`.
