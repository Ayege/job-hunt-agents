"""Profile schema: catches typos and wrong types at load time instead of silently using a default.

`hunt:` and `llm:` are strict (unknown keys are errors, because a misspelled setting would otherwise
be ignored). `candidate:` allows extra keys: it is free-form context for the drafting agents.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Candidate(BaseModel):
    model_config = ConfigDict(extra="allow")
    name: str
    cv_file: str = "data/cv.md"
    base: str = ""
    citizenship: str = ""
    languages: dict[str, str] = Field(default_factory=dict)
    work_authorization: dict[str, str] = Field(default_factory=dict)
    work_permit_routes: dict[str, str] = Field(default_factory=dict)
    headlines: list[str] = Field(default_factory=list)
    differentiators: list[str] = Field(default_factory=list)


class Search(_Strict):
    keywords: list[str]
    target_countries: list[str]
    companies_file: str = "config/companies.yaml"
    exclude_countries: list[str] = Field(default_factory=list)
    exclude_companies: list[str] = Field(default_factory=list)
    exclude_title_words: list[str] = Field(default_factory=list)
    languages_you_cannot_work_in_yet: list[str] = Field(default_factory=list)


class Scoring(_Strict):
    shortlist_min_score: int = Field(70, ge=0, le=100)
    priorities: str = ""


class Sources(_Strict):
    arbeitnow: bool = True
    bundesagentur: bool = True
    eures: bool = True
    visajobs: bool = True
    company_boards: bool = True
    jobbank: bool = True


class SourceOptions(_Strict):
    arbeitnow_pages: int = Field(3, ge=1, le=20)
    bundesagentur_days: int = Field(7, ge=1, le=60)
    eures_period: Literal["LAST_DAY", "LAST_THREE_DAYS", "LAST_WEEK", "LAST_MONTH"] = "LAST_WEEK"
    eures_per_keyword: int = Field(50, ge=1, le=100)
    jobbank_searches: list[str] = Field(default_factory=list)
    jobbank_max_pages: int = Field(3, ge=1, le=20)
    jobbank_max_details: int = Field(40, ge=0, le=500)


class Triage(_Strict):
    visa_check: Literal["after_fit", "always"] = "after_fit"
    visa_check_min_fit: int = Field(55, ge=0, le=100)
    description_chars: int = Field(8000, ge=1000, le=50000)
    concurrency: int = Field(8, ge=1, le=32)


class Thresholds(_Strict):
    near_miss: int = Field(60, ge=0, le=100)
    gap_min_fit: int = Field(45, ge=0, le=100)


class Drafting(_Strict):
    review_rounds: int | None = Field(None, ge=1, le=5)
    quality_rounds: int | None = Field(None, ge=0, le=10)
    quality_target: int | None = Field(None, ge=0, le=100)
    include_near_misses: bool = True
    max_per_run: int = Field(10, ge=1, le=200)
    skip_unchanged_evaluations: bool = True
    noise_tolerance: int = Field(3, ge=0, le=10)


class Documents(_Strict):
    file_prefix: str = ""


class Retention(_Strict):
    closed_jobs_days: int = Field(90, ge=1)
    filtered_jobs_days: int = Field(30, ge=1)
    audit_days: int = Field(365, ge=1)


class Hunt(_Strict):
    cost_mode: Literal["economy", "balanced", "quality"] = "balanced"
    sources: Sources = Field(default_factory=Sources)
    source_options: SourceOptions = Field(default_factory=SourceOptions)
    role_keywords: list[str] | None = None
    triage: Triage = Field(default_factory=Triage)
    thresholds: Thresholds = Field(default_factory=Thresholds)
    drafting: Drafting = Field(default_factory=Drafting)
    documents: Documents = Field(default_factory=Documents)
    retention: Retention = Field(default_factory=Retention)
    gap_plans_file: str = "config/gap_plans.yaml"


class LLM(_Strict):
    backend: Literal["claude-agent-sdk", "claude", "anthropic", "openai-compatible", "openai", "agent-router"] = \
        "claude-agent-sdk"
    gateway: str = ""
    api_key_env: str = ""
    models: dict[Literal["triage", "lead", "tailor", "reviewer", "evaluator"], str] = Field(default_factory=dict)
    prices: dict[str, list[float]] = Field(default_factory=dict)


class Profile(_Strict):
    candidate: Candidate
    search: Search
    scoring: Scoring = Field(default_factory=Scoring)
    hunt: Hunt = Field(default_factory=Hunt)
    llm: LLM = Field(default_factory=LLM)


def validate_profile(data: dict) -> list[str]:
    """Human-readable problems with a profile (empty list = valid)."""
    try:
        Profile.model_validate(data or {})
    except ValidationError as exc:
        return [f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()]
    return []
