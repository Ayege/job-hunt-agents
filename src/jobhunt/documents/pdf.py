"""PDF rendering: the CV in the international reverse-chronological layout and the cover letter
as a matching business letter."""
from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from fpdf import FPDF

from .cv_markdown import EMAIL, Bullet, CvDocument, Dated, Labeled, Role, Section, parse_cv
from .letter import letter_layout
from .text import ACCENT, INK, MUTED, NAVY, RULE, add_fonts, bold_spans, clean, doc_title

_URL = re.compile(r"^(https?://)?(www\.)?[\w-]+(\.[\w-]+)+/\S+$", re.I)
_SEP = "  |  "


def contact_link(segment: str) -> str:
    """Clickable target for an email address or profile URL in the header ('' for anything else)."""
    s = segment.strip()
    if EMAIL.fullmatch(s):
        return f"mailto:{s}"
    if _URL.match(s):
        return s if s.lower().startswith("http") else f"https://{s}"
    return ""


def _new_pdf(side: float, top: float, *, title: str, author: str, subject: str,
             keywords: str = "") -> tuple[FPDF, str, Callable[[str], str]]:
    """An A4 page with margins, fonts and the metadata ATS index. Returns (pdf, font family, encoder)."""
    pdf = FPDF(format="A4")
    pdf.set_margins(side, top, side)
    pdf.set_auto_page_break(True, margin=top)
    family, encode = add_fonts(pdf)
    pdf.set_title(encode(title))
    pdf.set_author(encode(author))
    pdf.set_subject(encode(subject))
    if keywords:
        pdf.set_keywords(encode(keywords))
    pdf.set_creator("job-hunt-agents")
    pdf.add_page()
    return pdf, family, encode


def _accent_rule(pdf: FPDF) -> None:
    """The letterhead's accent line across the text width (CV and letter alike)."""
    pdf.set_draw_color(*ACCENT)
    pdf.set_line_width(0.6)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())


def _save(pdf: FPDF, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(path))
    return path


def md_to_pdf(md_path: Path, pdf_path: Path, keywords: str = "") -> Path:
    """International reverse-chronological CV (single column, the layout recruiters and applicant-
    tracking software read most reliably), styled for people too:
      - letterhead: name, target headline, contact details packed without breaking an item, clickable
        email and profile links, an accent rule
      - section headings in spaced capitals over a hairline, never stranded at the foot of a page
      - role lines: bold title, company in the accent colour, location, dates right-aligned
      - hanging-indent bullets; **bold** lead-ins kept (project names, skill categories)
    Real selectable text in Arial, and PDF metadata (title, author, keywords) that ATS index."""
    doc = parse_cv(md_path.read_text())
    pdf, family, encode = _new_pdf(
        16, 13, title=f"{doc.name} - {doc_title(pdf_path)}" if doc.name else pdf_path.stem, author=doc.name,
        subject="Curriculum Vitae" if "CV" in pdf_path.stem else "Cover letter", keywords=keywords)
    _CvPdf(pdf, family, encode).draw(doc)
    return _save(pdf, pdf_path)


class _CvPdf:
    """Draws a parsed CV: the letterhead, then one method per block type."""
    BODY, LH = 10.0, 4.6

    def __init__(self, pdf: FPDF, family: str, encode: Callable[[str], str]):
        self.pdf, self.family, self.encode = pdf, family, encode
        self.left = pdf.l_margin
        self.width = pdf.w - pdf.l_margin - pdf.r_margin

    def draw(self, doc: CvDocument) -> None:
        self.letterhead(doc.name, doc.header)
        for block in doc.blocks:
            match block:
                case Section():
                    self.section(block)
                case Role():
                    self.role(block)
                case Bullet():
                    self.bullet(block)
                case Labeled():                       # "Category: a, b, c" skills lines
                    self.rich(block.markup, self.left)
                    self.pdf.ln(1.1)
                case Dated():                         # "Degree — School, 2019–2023": dates right
                    self.dated(block)
                case _:
                    self.rich(block.line, self.left)
                    self.pdf.ln(1.0)

    # ------------------------------------------------------------ primitives

    def font(self, style: str = "", size: float = BODY, color: tuple[int, int, int] = INK) -> None:
        self.pdf.set_font(self.family, style, size)
        self.pdf.set_text_color(*color)

    def text_width(self, text: str) -> float:
        return self.pdf.get_string_width(self.encode(text))

    def keep_with_next(self, mm: float) -> None:
        if self.pdf.get_y() + mm > self.pdf.page_break_trigger:
            self.pdf.add_page()

    def rich(self, text: str, x: float, size: float = BODY, height: float = LH) -> None:
        """Flowing text that wraps back to x (a hanging indent), with bold spans."""
        pdf = self.pdf
        pdf.set_left_margin(x)
        pdf.set_x(x)
        for chunk, bold in bold_spans(text):
            self.font("B" if bold else "", size)
            pdf.write(height, self.encode(chunk))
        pdf.ln(height)
        pdf.set_left_margin(self.left)

    # ------------------------------------------------------------ letterhead

    def letterhead(self, name: str, header: list[str]) -> None:
        pdf = self.pdf
        if name:
            self.font("B", 22, NAVY)
            pdf.set_char_spacing(0.4)
            pdf.cell(self.width, 10, self.encode(name), align="C", new_x="LMARGIN", new_y="NEXT")
            pdf.set_char_spacing(0)
        for i, line in enumerate(header):
            if i == 0:
                self.font("B", 11.5, ACCENT)
                pdf.multi_cell(self.width, 5.6, self.encode(line), align="C", new_x="LMARGIN", new_y="NEXT")
                pdf.ln(1.0)
                continue
            segments = [seg.strip() for seg in line.split("|") if seg.strip()]
            plain = not any(contact_link(seg) or "@" in seg for seg in segments)
            self.centred_segments(segments, 8.8, "I" if plain else "", INK if plain else MUTED)
        if name or header:
            pdf.ln(1.2)
            _accent_rule(pdf)
            pdf.ln(1.5)

    def centred_segments(self, segments: list[str], size: float, style: str, color: tuple[int, int, int]) -> None:
        """Header line(s): items joined by separators, packed so no item breaks across lines."""
        pdf = self.pdf
        self.font(style, size, color)
        padding, pdf.c_margin = pdf.c_margin, 0          # no per-item padding: measured width == drawn width
        for row in self._pack(segments):
            text = _SEP.join(row)
            if self.text_width(text) > self.width:      # one very long item: wrap it
                pdf.multi_cell(self.width, size * 0.48, self.encode(text), align="C", new_x="LMARGIN", new_y="NEXT")
                continue
            pdf.set_x(self.left + (self.width - self.text_width(text)) / 2)
            for i, seg in enumerate(row):
                if i:
                    self.font("", size, RULE)
                    pdf.write(size * 0.48, self.encode(_SEP))
                link = contact_link(seg)
                self.font(style, size, ACCENT if link else color)
                pdf.write(size * 0.48, self.encode(seg), link=link)
            pdf.ln(size * 0.48)
            pdf.ln(0.6)
        pdf.c_margin = padding

    def _pack(self, segments: list[str]) -> list[list[str]]:
        """Greedy rows of segments that fit the width; two rows are balanced instead of leaving an orphan."""
        def row_width(items: list[str]) -> float:
            return self.text_width(_SEP.join(items))

        rows: list[list[str]] = [[]]
        for seg in segments:
            if rows[-1] and row_width(rows[-1] + [seg]) > self.width:
                rows.append([seg])
            else:
                rows[-1].append(seg)
        if len(rows) == 2:
            flat = rows[0] + rows[1]
            cut = min(range(1, len(flat)), key=lambda k: max(row_width(flat[:k]), row_width(flat[k:])))
            if row_width(flat[:cut]) <= self.width:
                rows = [flat[:cut], flat[cut:]]
        return rows

    # ------------------------------------------------------------ body blocks

    def section(self, block: Section) -> None:
        pdf = self.pdf
        self.keep_with_next(18)
        pdf.ln(2.3)
        self.font("B", 10.5, NAVY)
        pdf.set_char_spacing(0.9)
        pdf.cell(self.width, 5.4, self.encode(block.title.upper()), new_x="LMARGIN", new_y="NEXT")
        pdf.set_char_spacing(0)
        pdf.set_draw_color(*RULE)
        pdf.set_line_width(0.3)
        pdf.line(self.left, pdf.get_y() + 0.3, self.left + self.width, pdf.get_y() + 0.3)
        pdf.ln(2.0)

    def role(self, block: Role) -> None:
        """Bold title, company in the accent colour, the rest muted; dates right-aligned when it fits."""
        pdf, parts, dates = self.pdf, block.parts, block.dates
        self.keep_with_next(12)
        pdf.ln(1.0)
        styled = [(parts[0], "B", 10.5, INK)] if parts else []
        if len(parts) > 1:
            styled.append((parts[1], "B", 10, ACCENT))
        styled += [(p, "", 10, MUTED) for p in parts[2:]]

        def styled_width(items) -> float:
            total = 0.0
            for i, (t, st, sz, _) in enumerate(items):
                pdf.set_font(self.family, st, sz)
                total += self.text_width((_SEP if i else "") + t)
            return total

        pdf.set_font(self.family, "", 9.5)
        date_w = self.text_width(dates) + 1 if dates else 0.0
        pdf.set_x(self.left)
        if styled_width(styled) + date_w + 3 <= self.width:
            for i, (t, st, sz, col) in enumerate(styled):
                if i:
                    self.font("", 10, RULE)
                    pdf.cell(pdf.get_string_width(_SEP), 5.4, _SEP)
                self.font(st, sz, col)
                pdf.cell(self.text_width(t), 5.4, self.encode(t))
            if dates:
                self.font("", 9.5, MUTED)
                pdf.set_x(self.left + self.width - date_w)
                pdf.cell(date_w, 5.4, self.encode(dates), align="R")
        else:                                           # too long for one line: let it wrap, dates inline
            pdf.set_left_margin(self.left)
            for i, (t, st, sz, col) in enumerate(styled + ([(dates, "", 9.5, MUTED)] if dates else [])):
                self.font(st, sz, col)
                pdf.write(5.4, self.encode((_SEP if i else "") + t))
        pdf.ln(5.8)

    def bullet(self, block: Bullet) -> None:
        """Hanging-indent bullet, never split across pages."""
        pdf = self.pdf
        x = self.left + 1.2 + block.depth * 4
        self.font("", self.BODY)
        rows = pdf.multi_cell(self.left + self.width - x - 3.8, self.LH, self.encode(clean(block.text)),
                              dry_run=True, output="LINES")
        self.keep_with_next((len(rows) if isinstance(rows, list) else 1) * self.LH + 0.6)
        self.font("B", self.BODY, ACCENT)
        pdf.set_x(x)
        pdf.cell(3.8, self.LH, self.encode("•" if self.family == "Body" else "-"))
        self.rich(block.text, x + 3.8)
        pdf.ln(0.55)

    def dated(self, block: Dated) -> None:
        """Text first (ATS read order), then the dates drawn right-aligned on its first line."""
        pdf = self.pdf
        self.font("", self.BODY, MUTED)
        date_w = self.text_width(block.dates) + 1
        top = pdf.get_y()
        pdf.set_right_margin(pdf.r_margin + date_w + 4)
        self.rich(block.markup, self.left)
        pdf.set_right_margin(pdf.r_margin - date_w - 4)
        end = pdf.get_y()
        pdf.set_xy(self.left, top)
        self.font("", self.BODY, MUTED)
        pdf.cell(self.width, self.LH, self.encode(block.dates), align="R")
        pdf.set_y(end)
        pdf.ln(1.0)


def letter_to_pdf(md_path: Path, pdf_path: Path, sender: list[str], company: str = "", role: str = "",
                  location: str = "") -> Path:
    """Business-letter layout that matches the CV: the CV's centred name and contact header, then
    date, recipient block, subject line, salutation, body, closing and signature."""
    lay = letter_layout(md_path.read_text(), sender, company, role, location)
    pdf, family, encode = _new_pdf(22, 18, title=f"{lay.name} - Cover letter - {company}".strip(" -"),
                                   author=lay.name, subject="Cover letter")
    width = pdf.w - pdf.l_margin - pdf.r_margin

    def text(t: str, size: float = 10.5, style: str = "", color=INK, align: str = "L", gap: float = 0.0,
             lh: float | None = None) -> None:
        pdf.set_text_color(*color)
        pdf.set_font(family, style, size)
        pdf.multi_cell(width, lh or size * 0.52, encode(t), align=align, new_x="LMARGIN", new_y="NEXT")
        if gap:
            pdf.ln(gap)

    pdf.set_char_spacing(0.4)
    text(lay.name, 22, "B", NAVY, "C", 1.0)
    pdf.set_char_spacing(0)
    for line in lay.contact:
        text(line, 9.5, "", MUTED, "C", 0.3)
    pdf.ln(2)
    _accent_rule(pdf)
    pdf.ln(7)
    text(lay.date, color=MUTED, gap=5)
    for line in lay.recipient:
        text(line)
    pdf.ln(5)
    if lay.subject:
        text(lay.subject, 11, "B", ACCENT, gap=5)
    if lay.salutation:
        text(lay.salutation, gap=3.5)
    for para in lay.body:
        text(para, lh=5.6, gap=4.0)
    pdf.ln(1)
    text(lay.closing, gap=9)
    text(lay.signature, style="B")
    return _save(pdf, pdf_path)
