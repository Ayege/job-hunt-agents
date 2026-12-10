"""Shared helpers for rendering Markdown documents: palette, fonts and inline-markup cleanup."""
from __future__ import annotations

import re
from pathlib import Path

# One palette for every CV and letter (PDF and Word): dark ink for reading, navy for structure,
# one accent colour, muted grey for secondary text, a light rule.
INK, NAVY, ACCENT, MUTED, RULE = (33, 37, 41), (22, 50, 92), (31, 97, 141), (96, 103, 112), (190, 200, 212)

_FONT_DIR = Path("/System/Library/Fonts/Supplemental")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_MARKS = r"__|`|(?<!\w)\*(?!\s)|(?<!\s)\*(?!\w)"         # inline markup other than **bold**
_INLINE = re.compile(r"\*\*|" + _MARKS)
_NON_BOLD = re.compile(_MARKS)


def clean(text: str) -> str:
    text = _LINK.sub(r"\1", text)
    return _INLINE.sub("", text).strip()


def bold_spans(text: str) -> list[tuple[str, bool]]:
    """Inline text as (chunk, is_bold) pieces: **bold** kept, links and other markup removed,
    spacing between pieces preserved."""
    pieces = _LINK.sub(r"\1", text.strip()).split("**")
    spans = ((_NON_BOLD.sub("", piece), i % 2 == 1) for i, piece in enumerate(pieces))
    return [(chunk, bold) for chunk, bold in spans if chunk]


def split_header(lines: list[str]) -> tuple[str, list[str], int]:
    """(name, header lines after the name, index of the first section heading).
    Agents write the name either as a '# Name' heading or as a plain first line; both work."""
    name, start = "", len(lines)
    header: list[str] = []
    for i, raw in enumerate(lines):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("## "):
            start = i
            break
        if not name and not header:
            name = clean(line.removeprefix("# "))
        else:
            header.append(clean(line))
    return name, header, start


def doc_title(path: Path) -> str:
    """Document title from its file name: 'Alex_Rivera_CV_Acme' -> 'Alex Rivera CV Acme'."""
    return path.stem.replace("_", " ")


def add_fonts(pdf):
    """Arial with full Unicode when the system has it; core Helvetica (Latin-1) otherwise.
    Returns (font family, text encoder)."""
    regular, bold = _FONT_DIR / "Arial.ttf", _FONT_DIR / "Arial Bold.ttf"
    italic = _FONT_DIR / "Arial Italic.ttf"
    if regular.exists() and bold.exists():
        pdf.add_font("Body", "", str(regular))
        pdf.add_font("Body", "B", str(bold))
        pdf.add_font("Body", "I", str(italic if italic.exists() else regular))
        return "Body", (lambda s: s)

    def encode(s: str) -> str:
        s = s.replace("·", "|").replace("–", "-").replace("—", "-").replace("→", "->")
        return s.encode("latin-1", "replace").decode("latin-1")
    return "Helvetica", encode
