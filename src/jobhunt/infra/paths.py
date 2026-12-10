"""Where each application's files live: output/<Company>_<Role>_<City>_<id8>/.

Readable for people (company, role and city), unique and traceable for the tracker (the first 8
characters of the job id). Folders from before this layout (output/<job_id>/) are still found, and
`jobhunt organize` renames them.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

from ..domain.models import GUESSED_COMPANY, company_label

_NOISE = re.compile(r"\((?:[mfwdxhv]\s*/\s*)+[mfwdxhv]\)|\((?:all genders?|gn|x/f/m|f/m/x|m/f/x)\)|\*", re.I)


def slug(text: str, limit: int) -> str:
    """ASCII words joined by hyphens, at most `limit` characters: 'Ingénieur (m/w/d)' -> 'Ingenieur'."""
    text = unicodedata.normalize("NFKD", _NOISE.sub(" ", text or "")).encode("ascii", "ignore").decode()
    words = re.findall(r"[A-Za-z0-9]+", text)
    out = "-".join(words)
    return out[:limit].rstrip("-") or "x"


def folder_name(row: Any) -> str:
    company = row["company"] or ""
    if company.startswith(GUESSED_COMPANY):
        company = company_label(company).split(".")[0]          # '~acme.com' -> 'acme'
    city = re.split(r"[,/|;]", row["location"] or "")[0]
    return "_".join([slug(company, 28), slug(row["title"], 48), slug(city, 24), row["id"][:8]])


def app_dir(output_dir: Path, row: Any) -> Path:
    """The application's folder: the readable one, or a legacy id-named folder not yet renamed."""
    readable = output_dir / folder_name(row)
    legacy = output_dir / row["id"]
    if not readable.exists() and legacy.exists():
        return legacy
    return readable


def organize(output_dir: Path, rows) -> list[tuple[str, str]]:
    """Rename legacy output/<job_id>/ folders to the readable layout. Returns (old, new) pairs."""
    moved = []
    for row in rows:
        legacy, readable = output_dir / row["id"], output_dir / folder_name(row)
        if legacy.exists() and not readable.exists():
            legacy.rename(readable)
            moved.append((legacy.name, readable.name))
    return moved
