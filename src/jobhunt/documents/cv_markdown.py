"""The CV Markdown the tailor writes, parsed once for every renderer (PDF, Word, JSON Resume).

    # Name                                  (or a plain first line)
    Headline
    City | phone | email | profile links
    ## Section
    ### Title | Company | Location | MM/YYYY – Present
    - bullet, **bold lead-in** kept         (two spaces of indent per nesting level)
    Category: values                        (skills lines)
    Degree — School, 2019–2023              (education lines: dates go right)
    plain paragraph
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .text import clean, split_header

DATES = re.compile(r"^(\d{2}/)?\d{4}\s*[–-]\s*((\d{2}/)?\d{4}|present|current|today)$", re.I)
TRAILING_DATES = re.compile(r"^(.{10,}?)[,\s]+((?:\d{2}/)?\d{4}\s*[–-]\s*(?:(?:\d{2}/)?\d{4}|present|current))$", re.I)
BULLET = re.compile(r"^\s*[-*•] ", re.M)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_LABELED = re.compile(r"^([^:*]{2,40}):\s+(.+)$")


@dataclass(frozen=True)
class Block:
    line: str                                   # the Markdown line as written

    @property
    def plain(self) -> str:
        """The line as plain text: bullet marker and inline markup removed."""
        return clean(BULLET.sub("", self.line))


@dataclass(frozen=True)
class Section(Block):
    title: str


@dataclass(frozen=True)
class Role(Block):
    parts: list[str]                            # title, company, location, ...
    dates: str


@dataclass(frozen=True)
class Bullet(Block):
    text: str                                   # inline markup kept: renderers draw the bold spans
    depth: int


@dataclass(frozen=True)
class Labeled(Block):
    label: str
    value: str

    @property
    def markup(self) -> str:
        return f"**{self.label}:** {self.value}"


@dataclass(frozen=True)
class Dated(Block):
    what: str
    dates: str

    @property
    def markup(self) -> str:
        """'Degree — School' with the degree in bold."""
        degree, dash, school = self.what.partition(" — ")
        return f"**{degree}**{dash}{school}" if dash else self.what


@dataclass(frozen=True)
class Paragraph(Block):
    pass


@dataclass
class CvDocument:
    name: str
    header: list[str]                           # headline, then contact lines
    blocks: list[Block] = field(default_factory=list)


def split_role(text: str) -> tuple[list[str], str]:
    """'Title | Company | Location | 01/2026 – Present' -> (['Title', 'Company', 'Location'], dates)."""
    parts = [p.strip() for p in clean(text).split("|") if p.strip()]
    dates = parts.pop() if len(parts) > 1 and DATES.match(parts[-1]) else ""
    return parts, dates


def classify(line: str) -> Block:
    """One non-empty body line (trailing whitespace already stripped) as a typed block."""
    if line.startswith("## "):
        return Section(line, clean(line[3:]))
    if line.startswith("### "):
        return Role(line, *split_role(line[4:]))
    if BULLET.match(line):
        return Bullet(line, BULLET.sub("", line), (len(line) - len(line.lstrip())) // 2)
    text = clean(line)
    if (m := _LABELED.match(text)) and not line.lstrip().startswith("**"):
        return Labeled(line, m.group(1), m.group(2))
    if m := TRAILING_DATES.match(text):
        return Dated(line, m.group(1).rstrip(" ,"), m.group(2))
    return Paragraph(line)


def parse_cv(md: str) -> CvDocument:
    lines = md.splitlines()
    name, header, body_start = split_header(lines)
    blocks = [classify(raw.rstrip()) for raw in lines[body_start:] if raw.strip()]
    return CvDocument(name, header, blocks)
