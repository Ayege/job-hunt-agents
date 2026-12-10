"""Every agent in the system, defined once. Least privilege lives here: each agent gets only the
logical tools it needs, a model role, a working folder and a budget."""
from __future__ import annotations

import json
from pathlib import Path

from . import prompts
from .spec import AgentSpec


def visa_analyst(profile: dict, job_id: str | None = None) -> AgentSpec:
    cand = profile["candidate"]
    return AgentSpec(
        name="visa", role="triage",
        system_prompt=prompts.VISA_ANALYST_PROMPT.format(
            citizenship=cand.get("citizenship", "a non-EU country"), save_tool="save_visa_assessment"),
        tools=("web_search", "fetch_url", "save_visa_assessment"), job_id=job_id)


def fit_scorer(profile: dict, job_id: str | None = None) -> AgentSpec:
    cand = profile["candidate"]
    return AgentSpec(
        name="fit", role="triage",
        system_prompt=prompts.FIT_SCORER_PROMPT.format(
            priorities=profile["scoring"]["priorities"],
            languages=json.dumps(cand.get("languages", {})), save_tool="save_fit_assessment"),
        tools=("save_fit_assessment",), job_id=job_id)   # no web, no files: it only reads and scores


def tailor(folder: Path) -> AgentSpec:
    return AgentSpec(name="cv-tailor", role="tailor", system_prompt=prompts.CV_TAILOR_PROMPT,
                     tools=("read_file", "write_file"), cwd=folder, max_turns=20, max_budget_usd=0.80)


def reviewer(folder: Path, fetch_allow: frozenset[str] = frozenset()) -> AgentSpec:
    # The reviewer holds the master CV and reads web pages, so it never picks a URL itself: it may
    # fetch only the exact URLs given here (the job's own links, the candidate's company.md sources).
    return AgentSpec(name="reviewer", role="reviewer", system_prompt=prompts.REVIEWER_PROMPT,
                     tools=("read_file", "web_search", "fetch_url"), cwd=folder,   # read-only
                     fetch_allow=fetch_allow, max_turns=12, max_budget_usd=0.60)


def review_writer(folder: Path) -> AgentSpec:
    return AgentSpec(name="review-writer", role="lead", system_prompt=prompts.REVIEW_WRITER_PROMPT,
                     tools=("read_file", "write_file"), cwd=folder, max_turns=6, max_budget_usd=0.25)


def humanizer(folder: Path) -> AgentSpec:
    return AgentSpec(name="humanize", role="tailor", system_prompt=prompts.HUMANIZER_PROMPT,
                     tools=("read_file", "write_file"), cwd=folder, max_turns=8, max_budget_usd=0.30)


def evaluator(folder: Path, job_id: str | None = None) -> AgentSpec:
    return AgentSpec(name="evaluate", role="evaluator", system_prompt=prompts.EVALUATOR_PROMPT,
                     tools=("read_file", "save_evaluation"), cwd=folder, job_id=job_id,   # read-only
                     max_turns=10, max_budget_usd=0.60)


def improver(folder: Path) -> AgentSpec:
    return AgentSpec(name="improve", role="tailor", system_prompt=prompts.IMPROVER_PROMPT,
                     tools=("read_file", "write_file"), cwd=folder, max_turns=12, max_budget_usd=0.60)
