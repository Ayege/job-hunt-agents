"""`jobhunt add-company <careers page URL>`: find which applicant-tracking system a company uses,
prove its public feed works, and add it to config/companies.yaml.

Works from a job link or a careers page: it looks for an ATS address in the URL itself, then in
the page's HTML (careers sites embed or link their ATS board). Plain HTTP, no AI.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

import httpx

from ..domain.rules import ROLE_PATTERN
from ..sources import boards as ats

log = logging.getLogger(__name__)

PATTERNS: list[tuple[str, re.Pattern]] = [
    ("greenhouse_eu", re.compile(r"(?:boards|job-boards)\.eu\.greenhouse\.io/(?:embed/job_board(?:/js)?\?for=)?([A-Za-z0-9_-]+)")),
    ("greenhouse", re.compile(r"(?:boards|job-boards)\.greenhouse\.io/(?:embed/job_board(?:/js)?\?for=)?([A-Za-z0-9_-]+)")),
    ("greenhouse", re.compile(r"greenhouse\.io/embed/job_board(?:/js)?\?for=([A-Za-z0-9_-]+)")),
    ("lever_eu", re.compile(r"jobs\.eu\.lever\.co/([A-Za-z0-9._-]+)")),
    ("lever", re.compile(r"jobs\.lever\.co/([A-Za-z0-9._-]+)")),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9._%-]+)")),
    ("smartrecruiters", re.compile(r"(?:jobs|careers)\.smartrecruiters\.com/([A-Za-z0-9_-]+)")),
    ("personio", re.compile(r"([a-z0-9-]+)\.jobs\.personio\.(?:de|com)")),
    ("workable", re.compile(r"apply\.workable\.com/([A-Za-z0-9_-]+)")),
    ("recruitee", re.compile(r"([a-z0-9-]+)\.recruitee\.com")),
]
_NOT_TOKENS = {"embed", "api", "v1", "jobs", "j", "o", "static", "assets", "careers", "www", "widget"}


@dataclass
class Found:
    ats: str
    token: str
    total: int
    relevant: int
    sample: list[str]


def candidates(text: str) -> list[tuple[str, str]]:
    seen: dict[tuple[str, str], None] = {}
    for name, pat in PATTERNS:
        for m in pat.finditer(text):
            token = m.group(1).rstrip(".")
            if token.lower() not in _NOT_TOKENS:
                seen.setdefault((name, token), None)
    return list(seen)


def guesses(name: str) -> list[tuple[str, str]]:
    """A bare company name ("Picnic", "multiverse-computing") -> likely tokens on every ATS."""
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    variants = list(dict.fromkeys([base.replace("-", ""), base, name.strip().replace(" ", ""),
                                   base.replace("-", "") + "hq", base.split("-")[0]]))
    order = ["greenhouse", "greenhouse_eu", "ashby", "lever", "lever_eu", "workable", "recruitee", "personio", "smartrecruiters"]
    return [(a, v) for a in order for v in variants if v]


def discover(url: str, client: httpx.Client | None = None) -> Found | None:
    own = client is None
    client = client or httpx.Client(timeout=30, follow_redirects=True,
                                    headers={"User-Agent": "Mozilla/5.0 (job-hunt-agents)"})
    try:
        if not re.match(r"https?://", url):          # a company name, not a link
            return _first_working(client, guesses(url), require_jobs=True)
        cands = candidates(url)
        if not cands:
            try:
                r = client.get(url)
                cands = candidates(str(r.url) + "\n" + r.text)
            except httpx.HTTPError:
                cands = []
        return _first_working(client, cands)
    finally:
        if own:
            client.close()


def _first_working(client: httpx.Client, cands, require_jobs: bool = False) -> Found | None:
    for name, token in cands:
        try:
            jobs = ats.fetch_board(client, name, token, token)
        except Exception as exc:  # noqa: BLE001 - a wrong guess is expected; try the next ATS
            log.debug("no %s board for %s: %s", name, token, exc)
            continue
        if require_jobs and not jobs:      # guessed tokens: an empty board is probably someone else's
            continue
        relevant = [j for j in jobs if ROLE_PATTERN.search(j.title)]
        return Found(name, token, len(jobs), len(relevant), [f"{j.title} ({j.location})" for j in relevant[:5]])
    return None


def add_to_config(path: Path, found: Found, name: str, note: str = "") -> bool:
    """Appends the board to companies.yaml, keeping your comments. False if already there."""
    text = path.read_text()
    if re.search(rf"ats:\s*{re.escape(found.ats)}\s*\n\s*token:\s*{re.escape(found.token)}\b", text):
        return False
    marker = "  # --- Added with `jobhunt add-company` ---"
    if marker not in text:
        text = text.rstrip() + "\n\n" + marker + "\n"
    comment = f"  # {note}" if note else ""
    text = text.rstrip() + (f"\n  - ats: {found.ats}\n    token: {found.token}{comment}\n    name: {name}\n")
    path.write_text(text)
    return True
