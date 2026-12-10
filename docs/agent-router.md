# Running job-hunt-agents through Agent Router (any model, any provider)

job-hunt-agents is **agent-neutral**. Every agent is described once, without naming a vendor
(`agents/catalog.py`: instructions, model role, logical tools, folder, budget), and runs on one of
two interchangeable backends. Point both at [Agent Router](https://theagentrouter.ai) (formerly
Envoy AI Gateway) and you choose providers and models in configuration, not code.

```
 jobhunt ──▶ AgentSpec ──▶ backend ──────────────▶ Agent Router :1975 ──▶ Anthropic
            (catalog)      claude-agent-sdk ──▶ /anthropic/v1/messages    AWS Bedrock (Claude)
                           openai-compatible ─▶ /v1/chat/completions      GCP Vertex
                                                                          OpenAI / Azure OpenAI
            tools (toolbox): read_file · write_file · fetch_url ·          Ollama / vLLM / any
            save_* — same sandbox on every backend                         OpenAI-compatible API
```

## Choose a backend

| `llm.backend` | Talks to | Models | Notes |
|---|---|---|---|
| `claude-agent-sdk` (default) | Anthropic Messages API, directly or via `<gateway>/anthropic` | Claude, served by Anthropic, AWS Bedrock or GCP Vertex | Has a built-in web-search tool used by the visa analyst and reviewer |
| `openai-compatible` | `<gateway>/v1/chat/completions` (or `OPENAI_BASE_URL`) | Any model Agent Router routes: OpenAI, Azure OpenAI, Bedrock, Vertex, Anthropic, Ollama, vLLM... | Built-in tool loop in `agents/backends/openai_compat.py`; no web search, agents use `fetch_url` |

Both backends use the same tools from `agents/toolbox.py`, so the safety rules are identical:
file tools only see the application folder and only write `.md`; `fetch_url` refuses private
networks; save tools validate input; an agent can only call the tools in its spec.

## Setup

1. Install the CLI (`aigw`): see the Agent Router docs, "CLI installation". Use a recent release:
   the commands below pass `--listen-address`, and an older `aigw` that rejects the flag is one
   that may listen on every network interface.
2. Start the gateway. Either:
   - **Quick, Claude only:** `ANTHROPIC_API_KEY=sk-ant-... aigw run --listen-address 127.0.0.1`
     (auto-configures Anthropic on `http://localhost:1975/anthropic/v1/messages`)
   - **Claude + any OpenAI-compatible model:**
     `ANTHROPIC_API_KEY=... OPENAI_API_KEY=... aigw run --listen-address 127.0.0.1`
     (`claude-*` to Anthropic, every other model to OpenAI)
   - **This repo's config** (Anthropic with automatic fallback to Claude on AWS Bedrock, plus any
     OpenAI-compatible provider): `aigw run --listen-address 127.0.0.1 deploy/agent-router/config.yaml`.
     Keys are read from your environment (`${ANTHROPIC_API_KEY}`, `${AWS_ACCESS_KEY_ID}`, ...),
     never stored in the file.

   **Keep the gateway on loopback.** It has no client authentication: anyone who can reach port
   1975 spends your provider keys. `aigw run` defaults to `127.0.0.1` in current releases and the
   flag above makes that explicit. The Docker image is different: it sets
   `AIGW_LISTEN_ADDRESS=0.0.0.0` (needed for port publishing), so publish the port to loopback only:
   `docker run -p 127.0.0.1:1975:1975 ... envoyproxy/ai-gateway-cli run`, never `-p 1975:1975`.
   (Verified with `envoyproxy/ai-gateway-cli`, December 2026: plain `-p 1975:1975` let another host
   on the network send requests through the gateway with its keys.)
3. Tell job-hunt-agents to use it, in `config/profile.yaml`:

```yaml
llm:
  backend: claude-agent-sdk          # Claude via Agent Router
  gateway: http://localhost:1975
  models: {triage: claude-haiku-5-5, lead: claude-sonnet-5-5, tailor: claude-sonnet-5-5,
           reviewer: claude-opus-5-5, evaluator: claude-opus-5-5}
```

or, for any model:

```yaml
llm:
  backend: openai-compatible
  gateway: http://localhost:1975
  models: {triage: gpt-4.1-mini, lead: gpt-4.1, tailor: gpt-4.1, reviewer: claude-sonnet-5-5,
           evaluator: claude-sonnet-5-5}        # mix providers per role
  prices: {gpt-4.1-mini: [0.4, 1.6], gpt-4.1: [2.0, 8.0]}   # optional, for cost estimates
```

Use the model names your gateway routes (check them with a `curl` to the gateway). Mixing
providers per role is a feature: e.g. a cheap model for triage, a different vendor for the
evaluator so the judge is independent of the writer.

4. Check it: `jobhunt llm --check` sends one tiny request through the configured backend.

## Why route through Agent Router

| Benefit | How it helps this project |
|---|---|
| Provider neutrality | Switch or mix model vendors per role without touching code |
| Failover | Claude on Anthropic falls back to Claude on Bedrock automatically (`config.yaml`) |
| Keys stay in the gateway | Agents never see provider keys; Agent Router adds them (OWASP ASI03) |
| Token rate limits and cost metadata | Gateway-level caps on top of the per-agent budgets (OWASP LLM10) |
| One observability point | Every model call is logged with model, provider and tokens, complementing `data/audit.jsonl` |

## Limits to know

- The Anthropic endpoint (`/anthropic/v1/messages`) serves Anthropic-family backends only
  (Anthropic, AWS Bedrock, GCP Vertex). For other vendors use `openai-compatible`.
- Quality depends on the model: the drafting steps need a model that follows long instructions
  and calls tools reliably. The evaluator and the deterministic guardrails still check every draft.
- `openai-compatible` costs are estimates from `llm.prices`; the gateway's logs are authoritative.
