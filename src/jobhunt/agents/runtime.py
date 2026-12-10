"""Running an agent, backend-neutral: pick the configured backend, run the AgentSpec, audit it.

  llm.backend: claude-agent-sdk   -> agents/backends/claude_sdk.py   (Claude, optionally via Agent Router)
  llm.backend: openai-compatible  -> agents/backends/openai_compat.py (any model via Agent Router)
"""
from __future__ import annotations

import hashlib
from typing import Any

from ..infra import audit, telemetry
from .models import model_for
from .spec import AgentSpec, RunResult

__all__ = ["run", "RunResult", "AgentSpec", "backend_name"]


def backend_name(settings: Any) -> str:
    return (settings.llm.get("backend") or "claude-agent-sdk").lower()


async def run(spec: AgentSpec, prompt: str, settings: Any, verbose: bool = False) -> RunResult:
    name = backend_name(settings)
    model = model_for(settings, spec.role)
    version = hashlib.sha256(spec.system_prompt.encode()).hexdigest()[:10]
    with telemetry.span("agent.run", agent=spec.name, backend=name, model=model, prompt_version=version) as sp:
        res = await _dispatch(name, spec, prompt, settings, verbose)
        if sp is not None:  # pragma: no cover
            sp.set_attribute("jobhunt.cost_usd", res.cost_usd)
            sp.set_attribute("jobhunt.ok", res.ok)
    audit.record("agent_run", agent=spec.name, backend=name, model=model, prompt_version=version,
                 tools=list(spec.tools), folder=str(spec.cwd) if spec.cwd else None,
                 ok=res.ok, cost_usd=round(res.cost_usd, 4))
    return res


async def _dispatch(name: str, spec: AgentSpec, prompt: str, settings: Any, verbose: bool) -> RunResult:
    if name in ("openai", "openai-compatible", "agent-router"):
        from .backends import openai_compat
        res = await openai_compat.run(spec, prompt, settings, verbose)
    elif name in ("claude", "claude-agent-sdk", "anthropic"):
        from .backends import claude_sdk
        res = await claude_sdk.run(spec, prompt, settings, verbose)
    else:
        raise SystemExit(f"Unknown llm.backend '{name}': use claude-agent-sdk or openai-compatible")
    return res
