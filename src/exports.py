"""New documents: cover letters, interview notes and a plain copy of the resume."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from xml.sax.saxutils import escape

from docx import Document
from docx.shared import Pt
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph, SimpleDocTemplate

HEADING_WORDS = re.compile(
    r"^(professional |work |career |technical |core |key |relevant |selected |additional |academic |personal |course |university )?"
    r"(summary|profile|objective|about|experience|employment|history|education|skills|competencies|projects|"
    r"certifications?|licen[cs]es|awards|honou?rs|publications|languages|interests|volunteer(ing)?|training|"
    r"achievements|references|coursework|modules|internships?|placements?|activities|leadership)\b.{0,25}$", re.I,
)

_DATES = re.compile(r"(?:19|20)\d{2}\s*(?:-|\u2013|\u2014|to|until)\s*(?:[A-Za-z]{3,9}\.?\s*)?(?:\d{1,2}/)?(?:(?:19|20)\d{2}|present|current|now)", re.I)


@dataclass
class Block:
    kind: str  # title, heading, body, bullet or label
    text: str


def is_heading(line: str) -> bool:
    text = line.strip().rstrip(":")
    if not text or len(text) > 45 or text[-1] in ".,;" or text.startswith("\u2022"):
        return False
    letters = [char for char in text if char.isalpha()]
    shouting = len(letters) > 3 and all(char.isupper() for char in letters) and "@" not in text
    return bool(HEADING_WORDS.match(text)) or shouting


def line_kinds(text: str) -> list[str]:
    """What each line of a resume is: name, contact, heading, role, bullet or body."""
    kinds = []
    started = False
    for number, raw in enumerate(text.split("\n")):
        line = raw.strip()
        if not started and line and len(line) < 60 and not is_heading(line) and "@" not in line:
            kinds.append("name")
        elif line.startswith("\u2022"):
            kinds.append("bullet")
        elif is_heading(line):
            kinds.append("heading")
        elif number < 8 and re.search(r"@|linkedin\.com|\+?\d[\d ().-]{8,}\d", line, re.I) and not _DATES.search(line):
            kinds.append("contact")
        elif len(line) < 130 and _DATES.search(line):
            kinds.append("role")
        else:
            kinds.append("body")
        started = started or bool(line)
    return kinds


def resume_blocks(text: str) -> list[Block]:
    blocks = []
    for number, line in enumerate(filter(None, (raw.strip() for raw in text.split("\n")))):
        if number == 0 and len(line) < 60:
            blocks.append(Block("title", line))
        elif line.startswith("\u2022"):
            blocks.append(Block("bullet", line.lstrip("\u2022 ")))
        elif is_heading(line):
            blocks.append(Block("heading", line))
        else:
            blocks.append(Block("body", line))
    return blocks


def letter_blocks(text: str) -> list[Block]:
    return [Block("body", part.strip()) for part in re.split(r"\n\s*\n", text) if part.strip()]


def interview_blocks(questions: list[dict], job_title: str) -> list[Block]:
    blocks = [Block("title", "Interview preparation"), Block("body", job_title)]
    for number, item in enumerate(questions, 1):
        blocks.append(Block("heading", f"{number}. {item['question']}"))
        if item.get("why"):
            blocks.append(Block("body", item["why"]))
        blocks.extend(Block("bullet", point) for point in item.get("talking_points", []))
    return blocks


def to_docx(blocks: list[Block]) -> bytes:
    document = Document()
    normal = document.styles["Normal"]
    normal.font.name, normal.font.size = "Calibri", Pt(11)
    styles = {"bullet": "List Bullet", "body": "Normal"}
    for block in blocks:
        if block.kind == "title":
            document.add_heading(block.text, 0)
        elif block.kind == "heading":
            document.add_heading(block.text, 2)
        else:
            paragraph = document.add_paragraph(style=styles[block.kind])
            for number, line in enumerate(block.text.split("\n")):
                if number:
                    paragraph.add_run().add_break()
                paragraph.add_run(line)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


class UnprintableText(ValueError):
    """The text needs characters the built-in PDF fonts do not have."""


def _printable(text: str) -> str:
    for source, target in (("\u2010", "-"), ("\u2011", "-"), ("\u2212", "-"), ("\u00a0", " "), ("\u2192", "->")):
        text = text.replace(source, target)
    try:
        text.encode("cp1252")
    except UnicodeEncodeError:
        raise UnprintableText from None
    return text


def to_pdf(blocks: list[Block], title: str, paper: str = "letter") -> bytes:
    base = ParagraphStyle("body", fontName="Helvetica", fontSize=10.5, leading=15, spaceAfter=7)
    styles = {
        "body": base,
        "title": ParagraphStyle("title", base, fontName="Helvetica-Bold", fontSize=19, leading=23, spaceAfter=6),
        "heading": ParagraphStyle("heading", base, fontName="Helvetica-Bold", fontSize=11.5, spaceBefore=9, spaceAfter=4, keepWithNext=1),
        "bullet": ParagraphStyle("bullet", base, leftIndent=14, bulletIndent=3, spaceAfter=3),
    }
    story = []
    for block in blocks:
        markup = escape(_printable(block.text)).replace("\n", "<br/>")
        bullet = "\u2022" if block.kind == "bullet" else None
        story.append(Paragraph(markup, styles[block.kind], bulletText=bullet))
    buffer = io.BytesIO()
    SimpleDocTemplate(
        buffer, pagesize=A4 if paper == "a4" else LETTER, title=title, author="",
        leftMargin=60, rightMargin=60, topMargin=54, bottomMargin=54,
    ).build(story)
    return buffer.getvalue()
