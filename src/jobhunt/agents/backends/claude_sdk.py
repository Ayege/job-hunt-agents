"""Backend 1: the Claude Agent SDK. With `llm.gateway` set, its requests go through Agent Router's
Anthropic endpoint (`<gateway>/anthropic`), which routes to Anthropic, AWS Bedrock or GCP Vertex.

All project tools (file, fetch, save) run in-process from agents/toolbox.py as an MCP server, so
the same sandbox rules apply as on every other backend. Only web search uses the SDK's built-in.
"""
from __future__ import annotations

import logging

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
    create_sdk_mcp_server,
    query,
    tool,
)

from .. import toolbox
from ..models import model_for
from ..spec import AgentSpec, RunResult

log = logging.getLogger(__name__)

SERVER_KEY = "jobhunt"
BUILTIN = {"web_search": "WebSearch"}        # provided by the SDK itself
SECURE_DEFAULTS = dict(
    permission_mode="dontAsk",   # anything not in allowed_tools is denied, never prompted
    setting_sources=[],          # ignore local Claude settings: same behaviour everywhere
)


def tool_name(name: str) -> str:
    return f"mcp__{SERVER_KEY}__{name}"


def agent_options(**kwargs) -> ClaudeAgentOptions:
    """ClaudeAgentOptions with the secure defaults applied (callers can't forget them)."""
    return ClaudeAgentOptions(**{**SECURE_DEFAULTS, **kwargs})


def build_mcp_server(names, ctx: toolbox.ToolContext):
    """Expose the given toolbox tools to the SDK as an in-process MCP server."""
    wrapped = []
    for name in names:
        defn = toolbox.TOOLS[name]

        async def handler(args, _name=name):
            text, err = toolbox.call(_name, args, ctx)
            return {"content": [{"type": "text", "text": text}], **({"is_error": True} if err else {})}

        wrapped.append(tool(defn.name, defn.description, defn.schema)(handler))
    return create_sdk_mcp_server(name=SERVER_KEY, version="2.0.0", tools=wrapped)


def options_for(spec: AgentSpec, settings) -> ClaudeAgentOptions:
    builtins = [BUILTIN[t] for t in spec.tools if t in BUILTIN]
    custom = [t for t in spec.tools if t not in BUILTIN]
    ctx = toolbox.ToolContext(db_path=settings.db_path, cwd=spec.cwd, job_id=spec.job_id,
                              fetch_allow=spec.fetch_allow)
    return agent_options(
        model=model_for(settings, spec.role),
        system_prompt=spec.system_prompt,
        tools=builtins,                                  # no Read/Write/Bash: file access is sandboxed
        allowed_tools=builtins + [tool_name(t) for t in custom],
        mcp_servers={SERVER_KEY: build_mcp_server(custom, ctx)} if custom else {},
        cwd=str(spec.cwd) if spec.cwd else None,
        max_turns=spec.max_turns,
        max_budget_usd=spec.max_budget_usd,
    )


async def run(spec: AgentSpec, prompt: str, settings, verbose: bool = False) -> RunResult:
    text, cost, ok = "", 0.0, False
    try:
        async for msg in query(prompt=prompt, options=options_for(spec, settings)):
            if isinstance(msg, AssistantMessage) and verbose:
                for block in msg.content:
                    if isinstance(block, ToolUseBlock):
                        target = block.input.get("path") or block.input.get("query") or block.input.get("url") or ""
                        log.info("[%s] tool: %s %s", spec.name, block.name, target)
                    elif isinstance(block, TextBlock) and block.text.strip():
                        log.info("[%s] %s", spec.name, block.text.strip()[:200])
            elif isinstance(msg, ResultMessage):
                cost = msg.total_cost_usd or 0.0
                ok = msg.subtype == "success"
                text = msg.result or ""
                if not ok:
                    log.warning("[%s] ended with %s", spec.name, msg.subtype)
    except Exception as exc:
        log.warning("[%s] failed: %s", spec.name, exc)
    return RunResult(text=text, cost_usd=cost, ok=ok)
