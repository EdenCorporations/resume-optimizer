"""Read and edit PDFs in place.

An edit removes only the words that change (and whatever follows them in the
same paragraph), then sets the new words on the original baselines with matching
font, size and colour. Every edit is checked afterwards: if any other character
on the page changed, or the new text does not fit, the page is restored and the
edit is reported as not applied.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass

import pymupdf

from src.textmatch import find_span, fold, word_changes

logger = logging.getLogger(__name__)

BULLETS = "\u2022\u25cf\u25aa\u25a0\u25cb\u2023\u2043\u00b7\uf0b7\uf0a7\u27a2"
SCALES = (1.0, 0.97, 0.94, 0.91, 0.88)
_BASE_FONTS = {
    # family: (regular, bold, italic, bold italic)
    "sans": ("helv", "hebo", "heit", "hebi"),
    "serif": ("tiro", "tibo", "tiit", "tibi"),
    "mono": ("cour", "cobo", "coit", "cobi"),
}
_SERIF = re.compile(r"times|roman|serif|georgia|garamond|cambria|minion|palatino|book|cmr|caslon", re.I)
_MONO = re.compile(r"cour|mono|consol|typewriter", re.I)
_SANS = re.compile(r"sans|arial|helvet|calibri|verdana|lato|roboto|inter|open", re.I)


@dataclass(frozen=True)
class Style:
    font: str
    size: float
    color: tuple[float, float, float]
    flags: int


@dataclass
class Char:
    text: str
    x0: float
    x1: float
    style: Style


@dataclass
class Line:
    chars: list[Char]
    block: int
    baseline: float
    top: float
    bottom: float
    horizontal: bool

    @property
    def text(self) -> str:
        return "".join(char.text for char in self.chars)

    @property
    def x0(self) -> float:
        return self.chars[0].x0

    @property
    def x1(self) -> float:
        return next((c.x1 for c in reversed(self.chars) if c.text.strip()), self.chars[-1].x1)


def _rgb(value: int) -> tuple[float, float, float]:
    return ((value >> 16) & 255) / 255, ((value >> 8) & 255) / 255, (value & 255) / 255


def _read_lines(page) -> list[Line]:
    lines: list[Line] = []
    raw = page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)
    for number, block in enumerate(raw["blocks"]):
        for line in block.get("lines", []):
            chars, baseline = [], None
            for span in line["spans"]:
                style = Style(span["font"], span["size"], _rgb(span["color"]), span["flags"])
                for char in span["chars"]:
                    if baseline is None:
                        baseline = char["origin"][1]
                    chars.append(Char(char["c"], char["bbox"][0], char["bbox"][2], style))
            if any(char.text.strip() for char in chars):
                horizontal = abs(line["dir"][0] - 1) < 0.01
                lines.append(Line(chars, number, baseline, line["bbox"][1], line["bbox"][3], horizontal))
    return _stitch(lines)


def _stitch(lines: list[Line]) -> list[Line]:
    """Rejoin lines whose second half was drawn later, as our own edits are."""
    ordered: list[Line] = []
    moved: dict[int, int] = {}  # block drawn later -> where its next line belongs
    for line in lines:
        host = next((
            index for index, other in enumerate(ordered)
            if other.block != line.block and other.horizontal and line.horizontal
            and abs(other.baseline - line.baseline) < 1
            and -1 < line.x0 - other.x1 < line.chars[0].style.size * 0.6
        ), None)
        if host is not None:
            other = ordered[host]
            if line.x0 - other.x1 > 1 and other.chars[-1].text.strip():
                other.chars.append(Char(" ", other.x1, line.x0, other.chars[-1].style))
            other.chars.extend(line.chars)
            moved[line.block] = host + 1
        elif line.block in moved:
            position = moved[line.block]
            line_block, line.block = line.block, ordered[position - 1].block
            ordered.insert(position, line)
            moved[line_block] = position + 1
        else:
            ordered.append(line)
    return ordered


def _joiner(previous: Line, line: Line, right: float) -> str:
    """How two neighbouring lines connect: a gap, a soft wrap or a real break."""
    if abs(previous.baseline - line.baseline) < 2 and line.x0 >= previous.x1 - 1:
        return "\t"
    if previous.block != line.block or line.text.lstrip()[:1] in BULLETS:
        return "\n"
    first_word = 0.0
    start = None
    for char in line.chars:
        if char.text.strip():
            start = char.x0 if start is None else start
            first_word = char.x1 - start
        elif start is not None:
            break
    # The line wrapped only if its next word would not have fitted.
    return " " if previous.x1 + first_word + 2 > right else "\n"


class _Page:
    """A page as one string, with every character traceable to its line."""

    def __init__(self, page):
        self.page = page
        self.lines = _read_lines(page)
        self.right = max((line.x1 for line in self.lines), default=page.rect.x1)
        block_right: dict[int, float] = {}
        for line in self.lines:
            block_right[line.block] = max(block_right.get(line.block, 0), line.x1)
        parts: list[str] = []
        self.where: list[tuple[int, int] | None] = []
        self.joins: list[str] = [""]
        for index, line in enumerate(self.lines):
            if index:
                previous = self.lines[index - 1]
                join = _joiner(previous, line, block_right[line.block])
                self.joins.append(join)
                parts.append(join)
                self.where.append(None)
            parts.append(line.text)
            self.where.extend((index, offset) for offset in range(len(line.chars)))
        self.text = "".join(parts)

    def paragraph_end(self, index: int) -> int:
        while index + 1 < len(self.lines) and self.joins[index + 1] == " ":
            index += 1
        return index

    def right_limit(self, index: int) -> float:
        """Right edge available to a line without touching a neighbour."""
        line = self.lines[index]
        limit = self.right
        for other in self.lines:
            overlaps = other.top < line.bottom - 1 and other.bottom > line.top + 1
            if other is not line and overlaps and other.x0 > line.x0 + 1 and other.x0 >= line.x1 - 1:
                limit = min(limit, other.x0 - 6)
        return limit

    def room_below(self, index: int, height: float) -> bool:
        line = self.lines[index]
        bottom = line.bottom + height
        if bottom > self.page.rect.y1 - 24:
            return False
        return not any(
            other.top < bottom + 1 and other.bottom > line.bottom + 1 and other.x1 > line.x0 and other.x0 < self.right
            for other in self.lines
        )


def _clean(text: str) -> str:
    for bullet in BULLETS:
        text = text.replace(bullet, "\u2022")
    text = re.sub(r"\u2022[ \t\n]*", "\u2022 ", text)
    lines = (re.sub(r"[ \t]*\t[ \t]*", "  ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


def _signature(text: str) -> Counter:
    return Counter(char for char in fold(text)[0] if char != " ")


class PdfEditor:
    def __init__(self, data: bytes):
        self.doc = pymupdf.open(stream=data, filetype="pdf")
        self._fonts: dict[tuple, pymupdf.Font | None] = {}

    # -- reading -----------------------------------------------------------

    def extract_text(self) -> str:
        return "\n".join(filter(None, (_clean(_Page(page).text) for page in self.doc)))

    @property
    def page_count(self) -> int:
        return len(self.doc)

    @property
    def image_count(self) -> int:
        return sum(
            1 for page in self.doc for info in page.get_image_info()
            if (info["bbox"][2] - info["bbox"][0]) * (info["bbox"][3] - info["bbox"][1]) > 900
        )

    @property
    def has_columns(self) -> bool:
        """True when long lines of text sit side by side."""
        for page in self.doc:
            lines = [line for line in _read_lines(page) if len(line.text.strip()) > 18]
            pairs = sum(
                1 for a in lines for b in lines
                if b.x0 > a.x1 + 8 and abs(a.baseline - b.baseline) < 6
            )
            if lines and pairs >= max(5, len(lines) * 0.2):
                return True
        return False

    def page_images(self, limit: int = 3) -> list[bytes]:
        return [page.get_pixmap(dpi=130).tobytes("jpeg") for page in list(self.doc)[:limit]]

    # -- editing -----------------------------------------------------------

    def replace(self, original: str, replacement: str) -> tuple[bool, str]:
        """Replace the first match. Returns (applied, reason if not)."""
        original = original.strip().lstrip(BULLETS + " ").strip()
        replacement = " ".join(replacement.strip().lstrip(BULLETS + " ").split())
        for number in range(len(self.doc)):
            view = _Page(self.doc[number])
            span = find_span(view.text, original)
            if not span:
                continue
            expected = _signature(view.text[:span[0]] + " " + replacement + " " + view.text[span[1]:])
            for embedded in (True, False):
                snapshot = self.doc.tobytes()
                try:
                    problem = self._rewrite(view, span, replacement, embedded)
                except (RuntimeError, ValueError) as exc:
                    logger.warning("PDF edit failed: %s", type(exc).__name__)
                    problem = "The PDF could not be edited at this spot."
                if not problem and _signature(_Page(self.doc[number]).text) == expected:
                    return True, ""
                self.doc = pymupdf.open(stream=snapshot, filetype="pdf")
                self._fonts.clear()
                view = _Page(self.doc[number])
                if problem and not embedded:
                    return False, problem
            return False, "Editing here would have disturbed other text, so it was left alone."
        return False, "This text was not found in the PDF."

    def insert_after(self, anchor: str, text: str) -> tuple[bool, str]:
        """A PDF has no flow: a new line would have to push everything below it down."""
        return False, "A PDF has no room for a new line without moving the rest of the page."

    def _rewrite(self, view: _Page, span: tuple[int, int], replacement: str, embedded: bool) -> str:
        start, end = span
        changes = word_changes(re.sub(r"[\t\n]", " ", view.text[start:end]), replacement)
        if not changes:
            return ""

        chars = [view.where[i] for i in range(start, end)]
        first_line = next(place for place in chars if place)[0]
        last_line = next(place for place in reversed(chars) if place)[0]
        if not all(view.lines[i].horizontal for i in range(first_line, last_line + 1)):
            return "Rotated text cannot be edited."

        # The new wording as styled characters. Unchanged words keep their style.
        styled: list[tuple[str, Style]] = []

        def style_at(position: int) -> Style:
            for index in [*range(position, end), *range(position - 1, start - 1, -1)]:
                if view.where[index]:
                    line, offset = view.where[index]
                    return view.lines[line].chars[offset].style
            raise ValueError("no style")

        def keep(left: int, right: int) -> None:
            for index in range(left, right):
                styled.append((" " if view.text[index].isspace() else view.text[index], style_at(index)))

        # Start at the beginning of a word, so there is always a glyph to anchor to.
        begin = min(start + changes[0][0], end - 1)
        while begin > start and (view.text[begin].isspace() or not view.text[begin - 1].isspace()):
            begin -= 1
        cursor = begin
        for left, right, new in changes:
            keep(cursor, start + left)
            style = style_at(start + left if right > left else max(start, start + left - 1))
            styled.extend((char, style) for char in new)
            cursor = start + right
        keep(cursor, end)

        first_line, first_offset = view.where[begin]
        origin_x = view.lines[first_line].chars[first_offset].x0
        end_line, end_offset = next(place for place in reversed(chars) if place)

        choice = self._fit(view, styled, origin_x, first_line, end_line, end_offset, embedded)
        if choice is None:
            return "The new wording is too long for the space in this PDF."
        placed, last = choice

        page = view.page
        areas = []
        for index in range(first_line, last + 1):
            row = view.lines[index]
            doomed = [
                c for offset, c in enumerate(row.chars)
                if c.text.strip() and (index > first_line or offset >= first_offset)
            ]
            if doomed:
                middle, reach = (row.top + row.bottom) / 2, (row.bottom - row.top) * 0.2
                inset = min(0.4, (doomed[0].x1 - doomed[0].x0) * 0.2)
                areas.append(pymupdf.Rect(
                    doomed[0].x0 + inset, middle - reach, doomed[-1].x1 - inset, middle + reach
                ))
        # A link's underline and click area would stay behind if its text moved.
        if any(link["from"].intersects(area) for link in page.get_links() for area in areas):
            return "This line contains a link, which cannot be moved safely in a PDF."
        for area in areas:
            page.add_redact_annot(area, fill=False, cross_out=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)

        writers: dict[tuple, pymupdf.TextWriter] = {}
        for x, y, text, style, scale in placed:
            writer = writers.setdefault(style.color, pymupdf.TextWriter(page.rect))
            writer.append((x, y), text, font=self._font(style, text, embedded), fontsize=style.size * scale)
        for color, writer in writers.items():
            writer.write_text(page, color=color)
        return ""

    def _fit(self, view, styled, origin_x, first_line, end_line, end_offset, embedded):
        """Lay the text out, taking in more of the paragraph only when needed."""
        paragraph_end = view.paragraph_end(end_line)
        same_row = [
            i for i in range(first_line, end_line + 1)
            if i > first_line and view.joins[i] == "\t"
        ]
        if same_row:
            return None  # the match crosses a tab gap, such as "Title     2021"
        content = list(styled)
        content.extend((c.text, c.style) for c in view.lines[end_line].chars[end_offset + 1:])
        height = view.lines[end_line].bottom - view.lines[end_line].top

        for last in range(end_line, paragraph_end + 1):
            if last > end_line:
                content.append((" ", content[-1][1]))
                content.extend((c.text, c.style) for c in view.lines[last].chars)
            rows = [
                (origin_x if i == first_line else view.lines[i].x0, view.lines[i].baseline, view.right_limit(i))
                for i in range(first_line, last + 1)
            ]
            placed = self._layout(content, rows, 1.0, embedded)
            if placed is None:
                continue
            if last == paragraph_end:
                return placed, last
            # Stop early only if the text still fills the lines it replaces.
            tail = [p for p in placed if p[1] == rows[-1][1]]
            if tail:
                x, _, text, style, _ = tail[-1]
                reach = x + self._font(style, text, embedded).text_length(text, style.size)
                if reach >= view.lines[last].x1 - (view.right - view.lines[last].x0) * 0.15:
                    return placed, last

        last = paragraph_end
        pitch = height * 1.15
        if last > 0 and view.joins[last] == " ":
            pitch = view.lines[last].baseline - view.lines[last - 1].baseline
        roomy = rows + [(view.lines[last].x0 if last > first_line or paragraph_end > first_line else self._indent(view, first_line),
                         view.lines[last].baseline + pitch, view.right_limit(last))]
        for scale in SCALES[1:]:
            placed = self._layout(content, rows, scale, embedded)
            if placed is not None:
                return placed, last
        if view.room_below(last, pitch):
            placed = self._layout(content, roomy, 1.0, embedded)
            if placed is not None:
                return placed, last
        return None

    @staticmethod
    def _indent(view: _Page, index: int) -> float:
        """Left edge for a wrapped line: past the bullet, if the line has one."""
        line = view.lines[index]
        skipping = line.chars[0].text in BULLETS
        for offset, char in enumerate(line.chars):
            if skipping and offset and char.text.strip():
                return char.x0
        return line.x0

    def _layout(self, content, rows, scale, embedded):
        """Greedy line breaking. Returns placements, or None if it does not fit."""
        words: list[list[tuple[str, Style]]] = [[]]
        for char, style in content:
            if char.isspace():
                if words[-1]:
                    words.append([])
                continue
            word = words[-1]
            if word and word[-1][1] == style:
                word[-1] = (word[-1][0] + char, style)
            else:
                word.append((char, style))
        if not words[-1]:
            words.pop()

        placed = []
        row = 0
        x, y, limit = rows[0]
        fresh = True
        for word in words:
            width = sum(self._font(s, t, embedded).text_length(t, s.size * scale) for t, s in word)
            style = word[0][1]
            space = self._font(style, " ", embedded).text_length(" ", style.size * scale)
            if x + (0 if fresh else space) + width > limit + 0.5:
                row += 1
                if row >= len(rows):
                    return None
                x, y, limit = rows[row]
                fresh = True
                if x + width > limit + 0.5:
                    return None
            if not fresh:
                x += space
            for text, part_style in word:
                placed.append((x, y, text, part_style, scale))
                x += self._font(part_style, text, embedded).text_length(text, part_style.size * scale)
            fresh = False
        return placed

    # -- fonts -------------------------------------------------------------

    def _font(self, style: Style, text: str, embedded: bool) -> pymupdf.Font:
        if embedded:
            font = self._embedded_font(style.font)
            if font and all(font.has_glyph(ord(char)) for char in text + "aen"):
                return font
        font = self._base_font(style)
        if not all(font.has_glyph(ord(char)) for char in text):
            raise ValueError("glyph missing")
        return font

    def _embedded_font(self, name: str) -> pymupdf.Font | None:
        key = ("embedded", name)
        if key not in self._fonts:
            self._fonts[key] = None
            for page in self.doc:
                for entry in page.get_fonts(full=True):
                    if entry[3].split("+")[-1] != name:
                        continue
                    buffer = self.doc.extract_font(entry[0])[3]
                    if buffer:
                        try:
                            self._fonts[key] = pymupdf.Font(fontbuffer=buffer)
                        except (RuntimeError, ValueError):
                            pass
                    return self._fonts[key]
        return self._fonts[key]

    def _base_font(self, style: Style) -> pymupdf.Font:
        name = style.font
        if _MONO.search(name) or style.flags & pymupdf.TEXT_FONT_MONOSPACED:
            family = "mono"
        elif _SANS.search(name):
            family = "sans"
        elif _SERIF.search(name) or style.flags & pymupdf.TEXT_FONT_SERIFED:
            family = "serif"
        else:
            family = "sans"
        bold = bool(re.search(r"bold|black|heavy|semibold", name, re.I) or style.flags & pymupdf.TEXT_FONT_BOLD)
        italic = bool(re.search(r"ital|obli", name, re.I) or style.flags & pymupdf.TEXT_FONT_ITALIC)
        code = _BASE_FONTS[family][bold + 2 * italic]
        if ("base", code) not in self._fonts:
            self._fonts[("base", code)] = pymupdf.Font(code)
        return self._fonts[("base", code)]

    def save(self) -> bytes:
        try:
            self.doc.subset_fonts()
        except Exception:  # optional size optimisation; the edits are already in place
            logger.info("Font subsetting skipped")
        return self.doc.tobytes(garbage=3, deflate=True)
