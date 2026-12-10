"""Cover-letter structure: salutation, body, closing, signature; letterhead lines; and the full
business-letter layout every renderer (PDF, Word) draws."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from ..domain.models import company_label
from .text import clean

_CLOSING = re.compile(r"^(sincerely|kind regards|best regards|warm regards|regards|best|thank you|"
                      r"with thanks|yours sincerely|atentamente|cordialement)[,.!]?$", re.I)


def parse_letter(md: str) -> dict:
    """Split a drafted letter into salutation, body paragraphs, closing and signature."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", md.strip()) if p.strip()]
    paras = [p for p in paras if not p.startswith("#")]
    out = {"salutation": "", "body": [], "closing": "Kind regards,", "signature": ""}
    if paras and re.match(r"^(dear|hello|hi|estimad|bonjour)", paras[0], re.I):
        out["salutation"] = paras.pop(0)
    if paras:
        tail = paras[-1].splitlines()
        if tail and _CLOSING.match(tail[0].strip()):
            paras.pop()
            out["closing"] = tail[0].strip().rstrip(",.") + ","
            out["signature"] = " ".join(t.strip() for t in tail[1:]).strip()
    out["body"] = [" ".join(line.strip() for line in p.splitlines()) for p in paras]
    return out


def sender_lines(master_cv: str | None, candidate: str) -> list[str]:
    """Name and contact line from the master CV, for the letterhead."""
    if not master_cv:
        return [candidate]
    lines = [line.strip() for line in master_cv.splitlines() if line.strip()]
    name = lines[0].lstrip("# ").strip() if lines else candidate
    contact = next((line for line in lines if "@" in line), "")
    return [name] + ([contact] if contact else [])


@dataclass(frozen=True)
class LetterLayout:
    """What a business letter says, top to bottom; renderers only decide how it looks."""
    name: str                 # letterhead name
    contact: list[str]        # letterhead lines under the name
    date: str
    recipient: list[str]      # "Hiring Team", company, location
    subject: str
    salutation: str
    body: list[str]           # plain-text paragraphs
    closing: str
    signature: str


def letter_layout(md: str, sender: list[str], company: str = "", role: str = "", location: str = "") -> LetterLayout:
    letter = parse_letter(md)
    name = sender[0] if sender else ""
    return LetterLayout(
        name=name,
        contact=sender[1:],
        date=date.today().strftime("%d %B %Y").lstrip("0"),
        recipient=[line for line in ("Hiring Team", company_label(company), location) if line],
        subject=f"Application for {role}" if role else "",
        salutation=letter["salutation"],
        body=[clean(p) for p in letter["body"]],
        closing=letter["closing"],
        signature=letter["signature"] or name,
    )
