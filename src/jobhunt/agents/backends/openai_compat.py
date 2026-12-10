"""Backend 2: any model behind an OpenAI-compatible Chat Completions API, normally Agent Router
(`<gateway>/v1/chat/completions`), which can route each model name to OpenAI, Azure OpenAI,
AWS Bedrock, GCP Vertex, Anthropic, Ollama or any OpenAI-compatible provider.

A small, explicit agent loop: send the conversation and the allowed tools as functions, run the
tool calls locally (agents/toolbox.py, same sandbox as every backend), repeat until the model
answers without tool calls or a limit is hit (turns, estimated budget). Web search is not
available here; agents fall back to fetch_url.
"""
from __future__ import annotations

import logging
import os
from typing import Any

import httpx

from .. import toolbox
from ..models import model_for
from ..spec import AgentSpec, RunResult

log = logging.getLogger(__name__)

NO_SEARCH_NOTE = ("\n\nNote: no web-search tool is available in this environment. Where the instructions "
                  "mention web searches, use the fetch_url tool on the job URL or the company's careers page "
                  "instead, within the same limits.")


def base_url(settings) -> str:
    llm = settings.llm
    gateway = (llm.get("gateway") or os.environ.get("JOBHUNT_GATEWAY") or "").rstrip("/")
    return f"{gateway}/v1" if gateway else os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")


def _headers(settings) -> dict[str, str]:
    env = settings.llm.get("api_key_env") or "OPENAI_API_KEY"
    key = os.environ.get(env, "")
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _functions(spec: AgentSpec) -> list[dict]:
    return [{"type": "function", "function": {"name": t, "description": toolbox.TOOLS[t].description,
                                              "parameters": toolbox.TOOLS[t].schema}}
            for t in spec.tools if t in toolbox.TOOLS and toolbox.TOOLS[t].handler is not None]


def _cost(settings, model: str, usage: dict) -> float:
    price = (settings.llm.get("prices") or {}).get(model)
    if not price or not usage:
        return 0.0
    return (usage.get("prompt_tokens", 0) * price[0] + usage.get("completion_tokens", 0) * price[1]) / 1_000_000


async def run(spec: AgentSpec, prompt: str, settings, verbose: bool = False,
              transport: httpx.AsyncBaseTransport | None = None) -> RunResult:
    model = model_for(settings, spec.role)
    system = spec.system_prompt + (NO_SEARCH_NOTE if "web_search" in spec.tools else "")
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    functions = _functions(spec)
    ctx = toolbox.ToolContext(db_path=settings.db_path, cwd=spec.cwd, job_id=spec.job_id,
                              fetch_allow=spec.fetch_allow)
    cost, text = 0.0, ""
    async with httpx.AsyncClient(base_url=base_url(settings), headers=_headers(settings),
                                 timeout=180, transport=transport) as client:
        for _turn in range(spec.max_turns):
            body = {"model": model, "messages": messages, **({"tools": functions} if functions else {})}
            try:
                r = await client.post("/chat/completions", json=body)
                r.raise_for_status()
                data = r.json()
            except (httpx.HTTPError, ValueError) as exc:
                log.warning("[%s] request failed: %s", spec.name, exc)
                return RunResult(text=text, cost_usd=cost, ok=False)
            cost += _cost(settings, model, data.get("usage") or {})
            msg = (data.get("choices") or [{}])[0].get("message") or {}
            calls = msg.get("tool_calls") or []
            text = msg.get("content") or text
            turn: dict[str, Any] = {"role": "assistant", "content": msg.get("content")}
            if calls:
                turn["tool_calls"] = calls
            messages.append(turn)
            if not calls:
                return RunResult(text=text, cost_usd=cost, ok=True)
            for call in calls:
                fn = call.get("function") or {}
                name = fn.get("name", "")
                if name not in spec.tools:                       # least privilege: refuse anything else
                    result, err = f"Tool not allowed for this agent: {name}", True
                else:
                    result, err = toolbox.call(name, toolbox.parse_args(fn.get("arguments")), ctx)
                log.info("[%s] tool: %s%s", spec.name, name, " (error)" if err else "")
                messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": result})
            if spec.max_budget_usd and cost >= spec.max_budget_usd:
                log.warning("[%s] budget reached", spec.name)
                return RunResult(text=text, cost_usd=cost, ok=False)
    log.warning("[%s] max turns reached", spec.name)
    return RunResult(text=text, cost_usd=cost, ok=False)
