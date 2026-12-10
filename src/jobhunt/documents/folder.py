"""One application folder: how its files are named and how to find the current ones."""
from __future__ import annotations

import re
from pathlib import Path

from ..domain.models import company_label

_PATTERNS = {
    "cv_pdf": ("*_CV_*.pdf", "*_CV.pdf", "cv.pdf"),
    "cv_docx": ("*_CV_*.docx", "*_CV.docx"),
    "letter_pdf": ("*_Cover_Letter_*.pdf", "*_Cover_Letter.pdf", "cover_letter.pdf"),
    "letter_docx": ("*_Cover_Letter_*.docx", "*_Cover_Letter.docx"),
    "review": ("review.md",),
    "ats": ("ats.md",),
    "evaluation": ("evaluation.md",),
    "guardrails": ("guardrails.md",),
}


def file_stem(kind: str, company: str | None, candidate: str) -> str:
    """Recruiters see the file name: '<Name>_CV_<Company>' beats 'cv'."""
    who = re.sub(r"[^A-Za-z0-9]+", "_", candidate).strip("_") or "Candidate"
    org = re.sub(r"[^A-Za-z0-9]+", "_", company_label(company).split(".")[0]).strip("_")
    return f"{who}_{kind}" + (f"_{org}" if org else "")


def find(folder: Path, key: str) -> Path | None:
    """The current file of one kind ('cv_pdf', 'ats', ...), whatever it's called."""
    for pattern in _PATTERNS[key]:
        hits = sorted(folder.glob(pattern))
        if hits:
            return hits[0]
    return None


def application_files(folder: Path) -> dict[str, Path]:
    """The current files for one application, whatever they're called."""
    found = {key: find(folder, key) for key in _PATTERNS}
    return {k: v for k, v in found.items() if v}
