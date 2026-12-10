"""Word (.docx) rendering: some applicant-tracking systems parse .docx more reliably than PDF."""
from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.shared import Cm, Pt, RGBColor

from .cv_markdown import Bullet, CvDocument, Dated, Labeled, Role, Section, parse_cv
from .letter import letter_layout
from .text import ACCENT, INK, MUTED, NAVY, bold_spans, doc_title

_INK, _NAVY, _ACCENT, _MUTED = (RGBColor(*c) for c in (INK, NAVY, ACCENT, MUTED))


def md_to_docx(md_path: Path, docx_path: Path) -> Path:
    """Word version: some ATS (Workday, Taleo, iCIMS) parse .docx more reliably than PDF.
    Same design as the PDF: letterhead, spaced-capital section headings, role lines with the company
    in the accent colour and dates on a right tab stop, bold lead-ins. Real Word headings and bullet
    styles, Arial, no tables or text boxes."""
    cv = parse_cv(md_path.read_text())
    doc = _CvDocx().draw(cv)
    doc.core_properties.title = doc_title(docx_path)
    doc.core_properties.author = cv.name
    doc.save(str(docx_path))
    return docx_path


class _CvDocx:
    """Draws a parsed CV into an A4 Word document: the letterhead, then one method per block type."""

    def __init__(self):
        self.doc = Document()
        sec = self.doc.sections[0]
        sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)           # A4, like the PDF
        sec.left_margin = sec.right_margin = Cm(1.6)
        sec.top_margin = sec.bottom_margin = Cm(1.3)
        self.text_width = sec.page_width - sec.left_margin - sec.right_margin
        normal = self.doc.styles["Normal"]
        normal.font.name, normal.font.size, normal.font.color.rgb = "Arial", Pt(10), _INK
        normal.paragraph_format.space_after = Pt(2)
        for level, size in (("Heading 1", 20), ("Heading 2", 10.5), ("Heading 3", 10.5)):
            st = self.doc.styles[level]
            st.font.name, st.font.size, st.font.bold = "Arial", Pt(size), True
            st.font.color.rgb = _NAVY

    def draw(self, cv: CvDocument):
        self.letterhead(cv.name, cv.header)
        for block in cv.blocks:
            match block:
                case Section():
                    h = self.doc.add_heading(block.title.upper(), level=2)
                    h.paragraph_format.space_before, h.paragraph_format.space_after = Pt(9), Pt(3)
                case Role():
                    self.role(block)
                case Bullet():
                    par = self.doc.add_paragraph(style="List Bullet")
                    par.paragraph_format.space_after = Pt(1.5)
                    self.runs(par, block.text)
                case Labeled():
                    self.runs(self.doc.add_paragraph(), block.markup)
                case Dated():
                    par = self.doc.add_paragraph()
                    self.right_tab(par)
                    self.runs(par, block.markup)
                    par.add_run("\t" + block.dates).font.color.rgb = _MUTED
                case _:
                    self.runs(self.doc.add_paragraph(), block.line)
        return self.doc

    def runs(self, par, text: str):
        """Inline text with its **bold** spans."""
        for chunk, bold in bold_spans(text):
            par.add_run(chunk).bold = bold or None
        return par

    def right_tab(self, par) -> None:
        par.paragraph_format.tab_stops.add_tab_stop(self.text_width, WD_TAB_ALIGNMENT.RIGHT)

    def letterhead(self, name: str, header: list[str]) -> None:
        if name:
            h = self.doc.add_heading(name, level=1)
            h.alignment = WD_ALIGN_PARAGRAPH.CENTER
            h.paragraph_format.space_after = Pt(2)
        for i, line in enumerate(header):
            par = self.doc.add_paragraph()
            par.alignment = WD_ALIGN_PARAGRAPH.CENTER
            par.paragraph_format.space_after = Pt(2 if i else 4)
            r = par.add_run(line.replace("|", " | ").replace("  ", " "))
            r.font.size = Pt(11.5 if i == 0 else 9)
            r.bold = i == 0 or None
            r.italic = (i > 0 and "@" not in line) or None
            r.font.color.rgb = _ACCENT if i == 0 else _MUTED

    def role(self, block: Role) -> None:
        """Bold title, company in the accent colour, the rest muted; dates on a right tab stop."""
        h = self.doc.add_heading(level=3)
        h.paragraph_format.space_before, h.paragraph_format.space_after = Pt(5), Pt(1)
        self.right_tab(h)
        colours = [_INK, _ACCENT] + [_MUTED] * len(block.parts)
        for j, (part, color) in enumerate(zip(block.parts, colours, strict=False)):
            r = h.add_run(("  |  " if j else "") + part)
            r.font.color.rgb, r.bold = color, j < 2
            r.font.size = Pt(10.5 if j == 0 else 10)
        if block.dates:
            r = h.add_run("\t" + block.dates)
            r.font.color.rgb, r.bold, r.font.size = _MUTED, False, Pt(9.5)


def letter_to_docx(md_path: Path, docx_path: Path, sender: list[str], company: str = "", role: str = "",
                   location: str = "") -> Path:
    lay = letter_layout(md_path.read_text(), sender, company, role, location)
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Arial", Pt(10.5)

    def para(text: str, bold: bool = False, size: float | None = None, color: RGBColor | None = None,
             center: bool = False, after: float = 6) -> None:
        p = doc.add_paragraph()
        run = p.add_run(text)
        run.bold = bold
        if size:
            run.font.size = Pt(size)
        if color is not None:
            run.font.color.rgb = color
        if center:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(after)

    if lay.name or lay.contact:
        para(lay.name, bold=True, size=20, color=_NAVY, center=True, after=2)
        for line in lay.contact:
            para(line, size=9.5, center=True, after=0)
    para("", after=6)
    para(lay.date, after=10)
    for line in lay.recipient:
        para(line, after=0)
    para("", after=4)
    if lay.subject:
        para(lay.subject, bold=True, color=_NAVY, after=10)
    if lay.salutation:
        para(lay.salutation, after=8)
    for body in lay.body:
        para(body, after=8)
    para(lay.closing, after=24)
    para(lay.signature, bold=True)
    doc.core_properties.title = doc_title(docx_path)
    doc.save(str(docx_path))
    return docx_path
