"""Loads the profile, companies list and CV, and resolves every tunable job-hunt parameter.

Personal files (your profile, CV, tracker, outputs) are git-ignored; the repo ships fictional
templates (`config/profile.example.yaml`, `data/cv.example.md`). `jobhunt init` copies them.
Pick another profile with `jobhunt --profile path/to/profile.yaml ...` or JOBHUNT_PROFILE.
"""
from __future__ import annotations

import os
import shutil
import subprocess  # nosec B404 - only runs the fixed `ant auth print-credentials` command
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from ..domain.rules import DEFAULT_ROLE_KEYWORDS, role_pattern

ROOT = Path(os.environ.get("JOBHUNT_ROOT", Path(__file__).resolve().parents[3]))


LLM_DEFAULTS = {
    "backend": "claude-agent-sdk",   # or "openai-compatible" (any model Agent Router can route to)
    "gateway": "",                   # Agent Router base URL, e.g. http://localhost:1975 ("" = direct)
    "api_key_env": "",               # env var holding a key for the gateway/provider (optional)
    "models": {},                    # explicit per-role models; empty roles come from the cost preset
    "prices": {},                    # optional {model: [usd_per_1M_input, usd_per_1M_output]}
}

# Cost presets: model per role and how many review/polish rounds to spend. Explicit llm.models and
# hunt.* values always win over the preset.
COST_PRESETS: dict[str, dict[str, dict]] = {
    "economy": {"models": {"triage": "haiku", "lead": "haiku", "tailor": "sonnet", "reviewer": "sonnet",
                           "evaluator": "sonnet"},
                "drafting": {"review_rounds": 1, "quality_rounds": 1, "quality_target": 75}},
    "balanced": {"models": {"triage": "haiku", "lead": "haiku", "tailor": "sonnet", "reviewer": "sonnet",
                            "evaluator": "opus"},
                 "drafting": {"review_rounds": 2, "quality_rounds": 2, "quality_target": 80}},
    "quality": {"models": {"triage": "haiku", "lead": "sonnet", "tailor": "sonnet", "reviewer": "opus",
                           "evaluator": "opus"},
                "drafting": {"review_rounds": 2, "quality_rounds": 3, "quality_target": 85}},
}

# Every tunable job-hunt parameter with its default. Override any of them under `hunt:` in the profile.
HUNT_DEFAULTS: dict[str, Any] = {
    "cost_mode": "balanced",                 # economy | balanced | quality
    "sources": {"arbeitnow": True, "bundesagentur": True, "eures": True, "visajobs": True,
                "company_boards": True, "jobbank": True},
    "source_options": {"arbeitnow_pages": 3, "bundesagentur_days": 7, "eures_period": "LAST_WEEK",
                       "eures_per_keyword": 50,
                       "jobbank_searches": [],       # Job Bank (Canada) search URLs, filters included
                       "jobbank_max_pages": 3, "jobbank_max_details": 40},
    "role_keywords": list(DEFAULT_ROLE_KEYWORDS),
    "triage": {"visa_check": "after_fit",    # after_fit: only check visas for jobs worth it | always
               "visa_check_min_fit": 55,
               "description_chars": 8000,    # posting text sent to agents (cost)
               "concurrency": 8},
    "thresholds": {"near_miss": 60,          # 'worth a look' band starts here (shortlist is scoring.shortlist_min_score)
                   "gap_min_fit": 45},       # only roles at or above this count in gap reports
    "drafting": {"review_rounds": None, "quality_rounds": None, "quality_target": None,
                 "include_near_misses": True, "max_per_run": 10,
                 "skip_unchanged_evaluations": True,
                 "noise_tolerance": 3},              # panel-score dip allowed when measured defects drop
    "documents": {"file_prefix": ""},        # default: the candidate's name, e.g. Alex_Rivera_CV_<Company>.pdf
    "retention": {"closed_jobs_days": 90, "filtered_jobs_days": 30, "audit_days": 365},
    "gap_plans_file": "config/gap_plans.yaml",
}


def _merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for k, v in (extra or {}).items():
        out[k] = _merge(out[k], v) if isinstance(out.get(k), dict) and isinstance(v, dict) else v
    return out


@dataclass
class Settings:
    profile: dict
    boards: list[dict]
    cv_text: str
    db_path: Path
    output_dir: Path
    max_budget_usd: float

    @property
    def hunt(self) -> dict:
        """All job-hunt parameters: defaults, then the cost preset, then your `hunt:` overrides."""
        mode = str((self.profile.get("hunt") or {}).get("cost_mode") or HUNT_DEFAULTS["cost_mode"]).lower()
        preset = COST_PRESETS.get(mode, COST_PRESETS["balanced"])
        cfg = _merge(HUNT_DEFAULTS, {"drafting": preset["drafting"]})
        user = self.profile.get("hunt") or {}
        drafting = {k: v for k, v in (user.get("drafting") or {}).items() if v is not None}
        return _merge(cfg, {**user, "drafting": drafting, "cost_mode": mode})

    @property
    def llm(self) -> dict:
        """Which backend and models run the agents, and the Agent Router gateway (if any)."""
        user = self.profile.get("llm") or {}
        preset = COST_PRESETS.get(self.hunt["cost_mode"], COST_PRESETS["balanced"])
        cfg = _merge(LLM_DEFAULTS, {k: v for k, v in user.items() if k != "models"})
        cfg["models"] = {**dict(preset["models"]), **(user.get("models") or {})}
        return cfg

    @property
    def role_pattern(self):
        return role_pattern(self.hunt.get("role_keywords"))

    @property
    def description_chars(self) -> int:
        return int(self.hunt["triage"].get("description_chars") or 12000)

    @property
    def candidate(self) -> dict:
        return self.profile.get("candidate") or {}

    @property
    def candidate_name(self) -> str:
        return self.candidate.get("name") or "Candidate"

    @property
    def excluded_companies(self) -> list[str]:
        return list(self.profile.get("search", {}).get("exclude_companies") or [])

    @property
    def shortlist_min(self) -> int:
        return int(self.profile.get("scoring", {}).get("shortlist_min_score", 70))


def _load_dotenv(path: Path) -> None:
    """Tiny .env loader so you don't need another dependency."""
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def _load_ant_credentials() -> None:
    """If no API key is set, borrow the `ant` CLI login (ant auth login).

    `ant auth print-credentials --env` refreshes the short-lived OAuth token when it is near
    expiry and prints ANTHROPIC_AUTH_TOKEN (plus ANTHROPIC_BASE_URL if the profile sets one).
    The token is only held in this process's environment, never written to disk by us.
    """
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return
    ant = shutil.which("ant")
    if not ant:
        return
    try:
        out = subprocess.run([ant, "auth", "print-credentials", "--env"], capture_output=True,  # nosec B603
                             text=True, timeout=30, check=True).stdout
    except (subprocess.SubprocessError, OSError):
        return  # not logged in: the agents will report the missing credentials themselves
    for line in out.splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key.startswith("ANTHROPIC_"):
            os.environ.setdefault(key, value.strip().strip('"'))


def _route_through_gateway(profile: dict) -> None:
    """Point the Claude Agent SDK at Agent Router's Anthropic endpoint when a gateway is set.
    Agent Router then routes each model to Anthropic, AWS Bedrock or GCP Vertex (with fallback),
    holds the provider keys and enforces token limits."""
    llm = profile.get("llm") or {}
    gateway = (llm.get("gateway") or os.environ.get("JOBHUNT_GATEWAY") or "").rstrip("/")
    if gateway and (llm.get("backend") or "claude-agent-sdk") == "claude-agent-sdk":
        os.environ["ANTHROPIC_BASE_URL"] = f"{gateway}/anthropic"


def profile_path(explicit: str | None = None) -> Path:
    raw = explicit or os.environ.get("JOBHUNT_PROFILE") or "config/profile.yaml"
    p = Path(raw)
    return p if p.is_absolute() else ROOT / p


def load(profile_file: str | None = None) -> Settings:
    _load_dotenv(ROOT / ".env")
    _load_ant_credentials()
    path = profile_path(profile_file)
    if not path.exists():
        raise SystemExit(f"No profile at {path}. Run `jobhunt init` to create one from the template, "
                         "or pass --profile.")
    profile = yaml.safe_load(path.read_text()) or {}
    from .schema import validate_profile
    problems = validate_profile(profile)
    if problems:
        raise SystemExit(f"{path} has {len(problems)} problem(s):\n  - " + "\n  - ".join(problems)
                         + "\nFix them (see config/profile.example.yaml) or run `jobhunt config check`.")
    _route_through_gateway(profile)
    companies_file = ROOT / ((profile.get("search") or {}).get("companies_file") or "config/companies.yaml")
    companies = yaml.safe_load(companies_file.read_text()) or {} if companies_file.exists() else {}
    cv_file = ROOT / (profile.get("candidate") or {}).get("cv_file", "data/cv.md")
    if not cv_file.exists():
        raise SystemExit(f"No CV at {cv_file}. Run `jobhunt init` or set candidate.cv_file in the profile.")
    return Settings(
        profile=profile,
        boards=companies.get("boards") or [],
        cv_text=cv_file.read_text(),
        db_path=ROOT / os.environ.get("JOBHUNT_DB", "data/jobs.db"),
        output_dir=ROOT / os.environ.get("JOBHUNT_OUTPUT", "output"),
        max_budget_usd=float(os.environ.get("JOBHUNT_MAX_BUDGET_USD", "2.00")),
    )
