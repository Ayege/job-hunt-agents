"""Shared data types. Every job source normalises its data into a Job."""
from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class Job:
    source: str            # e.g. "arbeitnow", "greenhouse:acme"
    source_id: str         # id inside that source
    title: str
    company: str
    location: str
    url: str
    description: str = ""
    remote: bool = False
    posted_at: str = ""    # ISO date string when known
    tags: list[str] = field(default_factory=list)
    visa_hint: bool | None = None  # True when the source itself flags sponsorship

    @property
    def id(self) -> str:
        """Stable short id, so the same posting is never stored twice."""
        raw = f"{self.source}|{self.source_id}".encode()
        return hashlib.sha1(raw, usedforsecurity=False).hexdigest()[:12]  # an id, not a security hash


_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"[ \t]+")


def html_to_text(raw: str | None) -> str:
    """Cheap HTML-to-text so the models get clean descriptions (and we pay for fewer tokens)."""
    if not raw:
        return ""
    text = html.unescape(raw)          # Greenhouse double-escapes its HTML
    text = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>", "\n", text)
    text = _TAG.sub(" ", text)
    text = html.unescape(text)
    lines = [_SPACE.sub(" ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def iso_day(value: str | None) -> str:
    """The date part of an ISO timestamp ('2026-12-01T09:30:00Z' -> '2026-12-01'); '' when missing."""
    return (value or "")[:10]


def epoch_day(timestamp: object, millis: bool = False) -> str:
    """UTC date of a Unix timestamp in seconds (or milliseconds); '' when the feed sent none."""
    if not isinstance(timestamp, (int, float)):
        return ""
    return datetime.fromtimestamp(timestamp / 1000 if millis else timestamp, tz=timezone.utc).date().isoformat()


def place(*parts: str | None) -> str:
    """'City, Country' from whichever parts a feed filled in."""
    return ", ".join(p for p in parts if p)


# A company name guessed from the apply link's host is stored as '~acme.com' (see sources/eures.py).
GUESSED_COMPANY = "~"


def company_label(company: str | None) -> str:
    """The company name to show people and use in file names: '~acme.com' -> 'acme.com'."""
    return (company or "").lstrip(GUESSED_COMPANY)


# The tracker's pipeline states (see infra/db.py for the transitions).
STATUSES = ["new", "filtered_out", "triaged", "shortlisted", "drafted",
            "applied", "interview", "offer", "rejected", "skipped", "closed"]
