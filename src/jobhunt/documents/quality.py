"""Deterministic quality checks for a drafted CV and cover letter (no AI, so they can't be argued
with). They feed the improver as concrete defects and act as a gate between improvement rounds."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .ats import read_report
from .cv_markdown import BULLET
from .folder import find

BANNED = ["i am writing to", "i am excited", "i'm excited", "passionate", "leverage", "delve", "dynamic",
          "fast-paced", "team player", "synergy", "spearheaded", "proven track record", "in today's",
          "i believe i would be a great fit", "esteemed", "tapestry", "navigate the landscape",
          "results-driven", "go-getter", "think outside the box"]
REQUIRED_HEADINGS = ["Professional Summary", "Skills", "Work Experience", "Education"]


@dataclass
class QualityReport:
    defects: list[str] = field(default_factory=list)     # must fix
    notes: list[str] = field(default_factory=list)       # measurements, for the record
    letter_words: int = 0
    cv_pages: int | None = None
    ats_score: int | None = None

    @property
    def clean(self) -> bool:
        return not self.defects


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def check_letter(text: str) -> tuple[list[str], int]:
    body = re.sub(r"^(dear|hello)[^\n]*\n|\n(kind regards|best regards|sincerely)[\s\S]*$", "", text.strip(),
                  flags=re.I)
    words = len(body.split())
    defects = []
    if not 250 <= words <= 350:
        defects.append(f"Cover letter is {words} words; it must be 250-350.")
    low = text.lower()
    found = [b for b in BANNED if b in low]
    if found:
        defects.append(f"Cover letter uses stock phrases: {', '.join(found)}.")
    if text.count("—") > 1:
        defects.append(f"Cover letter has {text.count('—')} em dashes; use at most one.")
    long = [s for s in _sentences(body) if len(s.split()) > 30]
    if long:
        defects.append(f"{len(long)} sentence(s) over 30 words, e.g. \"{long[0][:90]}...\"")
    if BULLET.search(text) or "**" in text:
        defects.append("Cover letter contains bullets or bold; it must be plain paragraphs.")
    return defects, words


def check_cv(text: str) -> list[str]:
    defects = []
    headings = re.findall(r"^##\s+(.+?)\s*$", text, re.M)
    missing = [h for h in REQUIRED_HEADINGS if h not in headings]
    if missing:
        defects.append(f"CV is missing standard headings: {', '.join(missing)}.")
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("### ") and "|" in line:
            nxt = next((ln for ln in lines[i + 1:] if ln.strip()), "")
            if nxt.startswith(("### ", "## ")) and "earlier" not in line.lower():
                defects.append(f"Empty role entry: \"{line[4:60]}\" (add supported bullets or fold it into a one-liner).")
    for line in lines:
        if line.startswith(("-", "*")):
            plain = re.sub(r"\*\*[^*]+\*\*|\([^)]*\)", " ", line)        # skip bold names and asides
            words = [w.lower() for w in re.findall(r"\b[a-z][a-z]{4,}\b", plain)]   # lowercase words only: no proper nouns
            dup = {w for w in words if words.count(w) > 1 and w not in {"cloud", "security", "across"}}
            if dup:
                defects.append(f"Repeated word in one bullet ({', '.join(sorted(dup))}): \"{line[2:80]}...\"")
                break
    return defects


def pdf_pages(folder: Path) -> int | None:
    return pdf_layout(folder)[0]


def pdf_layout(folder: Path, max_pages: int = 2) -> tuple[int | None, int, str]:
    """(pages, words past the last allowed page, start of the overflow text) for the CV PDF."""
    pdf = find(folder, "cv_pdf")
    if pdf is None:
        return None, 0, ""
    from pypdf import PdfReader
    pages = PdfReader(str(pdf)).pages
    extra = " ".join((pg.extract_text() or "") for pg in pages[max_pages:]).split()
    return len(pages), len(extra), " ".join(extra[:12])


def page_defect(pages: int, overflow_words: int, overflow_start: str, max_pages: int = 2) -> str:
    """A length defect the improver can act on: how much is over, and how much to cut."""
    cut = max(60, overflow_words * 2 + 30)          # headings and spacing take room too
    return (f"CV PDF is {pages} pages; keep it to {max_pages}. {overflow_words} words spill past page "
            f"{max_pages} (starting \"{overflow_start}...\"). Cut at least {cut} words: tighten the summary, "
            "merge or shorten bullets, fold minor or older roles into one-liners. Keep Education and Languages.")


def assess(folder: Path) -> QualityReport:
    rep = QualityReport()
    cv, letter = folder / "cv.md", folder / "cover_letter.md"
    if cv.exists():
        rep.defects += check_cv(cv.read_text())
    if letter.exists():
        d, rep.letter_words = check_letter(letter.read_text())
        rep.defects += d
    rep.cv_pages, overflow, start = pdf_layout(folder)
    if rep.cv_pages and rep.cv_pages > 2:
        rep.defects.append(page_defect(rep.cv_pages, overflow, start))
    rep.ats_score, missing = read_report(folder)
    if missing:
        rep.defects.append(f"Supported posting keywords missing from the CV: {missing}.")
    g = folder / "guardrails.md"
    if g.exists() and "⚠" in g.read_text():
        rep.defects += [line[4:] for line in g.read_text().splitlines() if line.startswith("- ⚠")]
    rep.notes = [f"letter {rep.letter_words} words", f"CV {rep.cv_pages or '?'} pages",
                 f"ATS keywords {rep.ats_score if rep.ats_score is not None else '?'}%"]
    return rep


def as_markdown(rep: QualityReport) -> str:
    if rep.clean:
        return "All deterministic quality checks pass (" + ", ".join(rep.notes) + ")."
    return "\n".join(f"- {d}" for d in rep.defects) + "\n(" + ", ".join(rep.notes) + ")"

