"""Render every document in one application folder: named PDF and Word files, JSON Resume, ats.md
and guardrails.md."""
from __future__ import annotations

from pathlib import Path

from ..domain.guardrails import unsupported_claims
from ..domain.rules import posting_text
from ..infra import audit
from ..infra.paths import app_dir
from . import ats
from .folder import file_stem
from .letter import sender_lines


def render_documents(folder: Path, company: str | None = None, candidate: str = "Candidate",
                     posting: str | None = None, master_cv: str | None = None,
                     role: str = "", location: str = "") -> list[Path]:
    """For cv.md and cover_letter.md: normalise for ATS, then write a named PDF and Word file
    (e.g. Alex_Rivera_CV_Acme.pdf/.docx). With the posting and master CV, also writes ats.md."""
    # Imported here, not at module level: fpdf and python-docx take longer to load than the whole
    # CLI, and most commands never render a document.
    from .json_resume import md_to_json_resume
    from .pdf import letter_to_pdf, md_to_pdf
    from .word import letter_to_docx, md_to_docx

    made: list[Path] = []
    cv, letter = folder / "cv.md", folder / "cover_letter.md"
    if cv.exists():
        cv.write_text(ats.normalize_md(cv.read_text(), master_cv or ""))
        stem = file_stem("CV", company, candidate)
        _remove_stale(folder, "cv", "CV", stem)
        keywords = ""
        if posting is not None and master_cv is not None:
            keywords = ", ".join(ats.keyword_report(cv.read_text(), posting, master_cv).matched)
        made += [md_to_pdf(cv, folder / f"{stem}.pdf", keywords=keywords), md_to_docx(cv, folder / f"{stem}.docx")]
        md_to_json_resume(cv, folder / "resume.json")
    if letter.exists():
        stem = file_stem("Cover_Letter", company, candidate)
        _remove_stale(folder, "cover_letter", "Cover_Letter", stem)
        sender = sender_lines(master_cv, candidate)
        made += [render(letter, folder / f"{stem}{ext}", sender, company or "", role, location)
                 for render, ext in ((letter_to_pdf, ".pdf"), (letter_to_docx, ".docx"))]
    if posting is not None and master_cv is not None:
        ats.write_ats_report(folder, posting, master_cv)
    if master_cv:
        write_guardrail_report(folder, master_cv)
    return made


def _remove_stale(folder: Path, name: str, kind: str, stem: str) -> None:
    """Delete a document's files saved under earlier names (e.g. before the company was known)."""
    stale = [*folder.glob(f"*_{kind}_*.pdf"), *folder.glob(f"*_{kind}_*.docx"), folder / f"{name}.pdf"]
    for old in stale:
        if old.exists() and old.stem != stem:
            old.unlink()


def write_guardrail_report(folder: Path, master_cv: str) -> bool:
    """Output guardrail: facts in the tailored CV/letter that the master CV doesn't contain.
    Writes guardrails.md; returns True when clean."""
    known = ats.employers(master_cv)
    lines, clean = ["# Guardrail check (deterministic, no AI)", ""], True
    for name in ("cv.md", "cover_letter.md"):
        f = folder / name
        if not f.exists():
            continue
        check = unsupported_claims(f.read_text(), master_cv, known)
        clean &= check.clean
        findings = [f"- ⚠ {line}" for line in check.lines()] or \
            ["- ✅ every number, certification, employer and date is in the master CV"]
        lines += [f"## {name}", "", *findings, ""]
    if not clean:
        lines.append("Check each flagged item against the master CV before sending; remove it if it isn't true.")
        audit.record("guardrail", check="unsupported_claims", folder=str(folder))
    (folder / "guardrails.md").write_text("\n".join(lines) + "\n")
    return clean


def render_for_job(settings, row) -> list[Path]:
    """Render every document for one tracked job (the one call sites use)."""
    prefix = settings.hunt["documents"].get("file_prefix") or settings.candidate_name
    return render_documents(app_dir(settings.output_dir, row), company=row["company"], candidate=prefix,
                            posting=posting_text(row, settings.description_chars), master_cv=settings.cv_text,
                            role=row["title"], location=row["location"])
