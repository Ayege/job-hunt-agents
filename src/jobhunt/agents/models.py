"""Model per role, from config/profile.yaml (llm.models). Names are whatever your backend or
Agent Router routes: aliases like "sonnet" for the Claude Agent SDK, or any gateway model name
(e.g. "gpt-4.1-mini", "claude-sonnet-5-5", "llama3.1") for the OpenAI-compatible backend."""
from __future__ import annotations


def model_for(settings, role: str) -> str:
    models = settings.llm["models"]
    return models.get(role) or models.get("tailor") or "sonnet"
