"""A vendor-neutral description of an agent: what it is told, which logical tools it may use,
which model role it runs as, and its limits. Backends turn this into SDK- or API-specific calls."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class AgentSpec:
    name: str                          # label in logs and the audit trail
    role: str                          # model role: triage | lead | tailor | reviewer | evaluator
    system_prompt: str
    tools: tuple[str, ...] = ()        # logical tool names from agents/toolbox.py
    cwd: Path | None = None            # the only folder file tools can touch
    job_id: str | None = None          # the only job save tools can write (None: not bound)
    fetch_allow: frozenset[str] | None = None   # the only URLs fetch_url may fetch (None: any public URL)
    max_turns: int = 8
    max_budget_usd: float = 0.25
    extra: dict = field(default_factory=dict)

    def with_(self, **changes: Any) -> AgentSpec:
        return replace(self, **changes)


@dataclass
class RunResult:
    text: str
    cost_usd: float
    ok: bool
