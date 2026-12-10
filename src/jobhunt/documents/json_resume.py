"""Machine-readable CV in the open JSON Resume schema."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .cv_markdown import Block, Role, Section, parse_cv

SCHEMA = "https://raw.githubusercontent.com/jsonresume/resume-schema/v1.0.0/schema.json"
_PHONE = re.compile(r"\+?[\d\s()-]{8,}")
_MONTH_YEAR = re.compile(r"(\d{2})/(\d{4})")
_LIST_ITEM = re.compile(r",\s*(?![^()]*\))")          # commas outside parentheses


def md_to_json_resume(md_path: Path, json_path: Path) -> Path:
    """Machine-readable copy in the open JSON Resume schema (jsonresume.org), for tools that import
    structured CVs. Built from the ATS-normalised Markdown, so it says exactly what the PDF says."""
    cv = parse_cv(md_path.read_text())
    out: dict = {"$schema": SCHEMA, "basics": _basics(cv.name, cv.header), "work": [], "skills": [],
                 "certificates": [], "education": [], "languages": [], "projects": []}
    section = ""
    for block in cv.blocks:
        if isinstance(block, Section):
            section = block.title.lower()
        elif section in _SECTIONS:
            _SECTIONS[section](out, block)
    json_path.write_text(json.dumps(out, indent=2, ensure_ascii=False))
    return json_path


def _basics(name: str, header: list[str]) -> dict:
    """Name, headline, email, phone, profile links and location from the letterhead lines."""
    basics: dict = {"profiles": []}
    if name:
        basics["name"] = name
    if header:
        basics["label"] = header[0]
    for i, line in enumerate(header):
        for part in (p.strip() for p in line.split("|")):
            if "@" in part:
                basics["email"] = part
            elif _PHONE.fullmatch(part):
                basics["phone"] = part
            elif "linkedin" in part or "github" in part:
                basics["profiles"].append({"network": "LinkedIn" if "linkedin" in part else "GitHub",
                                           "url": part if part.startswith("http") else f"https://{part}"})
            elif i == 1 and "," in part and "location" not in basics:
                city, _, country = part.partition(",")
                basics["location"] = {"city": city.strip(), "region": country.strip()}
    return basics


def _summary(out: dict, block: Block) -> None:
    basics = out["basics"]
    basics["summary"] = (basics.get("summary", "") + " " + block.plain).strip()


def _work(out: dict, block: Block) -> None:
    if isinstance(block, Role):
        parts = block.parts
        job = {"position": parts[0] if parts else "", "name": parts[1] if len(parts) > 1 else "",
               "location": parts[2] if len(parts) > 2 else "", "highlights": []}
        months = _MONTH_YEAR.findall(block.dates)
        for key, (month, year) in zip(("startDate", "endDate"), months, strict=False):
            job[key] = f"{year}-{month}"
        out["work"].append(job)
    elif out["work"]:
        out["work"][-1]["highlights"].append(block.plain)


def _skills(out: dict, block: Block) -> None:
    name, _, keywords = block.plain.partition(":")
    out["skills"].append({"name": name.strip(), "keywords": [k.strip() for k in keywords.split(",") if k.strip()]}
                         if keywords else {"name": block.plain})


def _languages(out: dict, block: Block) -> None:
    for item in _LIST_ITEM.split(block.plain):
        language, _, level = item.partition("(")
        out["languages"].append({"language": language.strip(), "fluency": level.rstrip(")").strip()})


_SECTIONS = {
    "professional summary": _summary,
    "work experience": _work,
    "skills": _skills,
    "certifications": lambda out, block: out["certificates"].append({"name": block.plain}),
    "education": lambda out, block: out["education"].append({"studyType": block.plain}),
    "languages": _languages,
    "projects and open source": lambda out, block: out["projects"].append({"description": block.plain}),
}
