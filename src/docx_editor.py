"""Read and edit .docx files in place, keeping run formatting intact.

Works on the ``w:t`` elements directly, so text in tables, hyperlinks, text
boxes, headers and footers can be read and edited too.
"""

from __future__ import annotations

import copy
import io

from docx import Document
from docx.oxml.ns import qn

from src.textmatch import find_span, word_changes

_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
_P, _T, _TAB, _BR, _CR = (qn(f"w:{name}") for name in ("p", "t", "tab", "br", "cr"))
_HYPHEN = qn("w:noBreakHyphen")
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_TBL, _TR, _TC, _BOX = (qn(f"w:{name}") for name in ("tbl", "tr", "tc", "txbxContent"))
_HDR, _FTR = qn("w:hdr"), qn("w:ftr")
_FIXED = {_TAB: "\t", _BR: "\n", _CR: "\n", _HYPHEN: "-"}


class DocxEditor:
    def __init__(self, data: bytes):
        self.document = Document(io.BytesIO(data))

    # -- reading -----------------------------------------------------------

    def _roots(self) -> list:
        """Header, body and footer elements, each part once, in reading order."""
        headers, footers, seen = [], [], set()
        for section in self.document.sections:
            for part, bucket in (
                (section.header, headers), (section.first_page_header, headers),
                (section.footer, footers), (section.first_page_footer, footers),
            ):
                if part.is_linked_to_previous or id(part._element) in seen:
                    continue
                seen.add(id(part._element))
                bucket.append(part._element)
        return [*headers, self.document.element.body, *footers]

    def _paragraphs(self):
        for root in self._roots():
            yield from root.iter(_P)

    @staticmethod
    def _pieces(paragraph) -> list[tuple[object, str]]:
        """(element, text) for this paragraph only, not for nested text boxes."""
        pieces = []
        for element in paragraph.iter(_T, *_FIXED):
            owner = next(element.iterancestors(_P))
            if owner is not paragraph:
                continue
            if element.tag == _T:
                pieces.append((element, element.text or ""))
            elif element.getparent().tag == qn("w:r"):  # not a tab stop definition
                pieces.append((None, _FIXED[element.tag]))
        return pieces

    @staticmethod
    def _place(paragraph) -> dict:
        """Where a paragraph sits: the body, a header, a footer, a text box or a table cell."""
        above = list(paragraph.iterancestors())
        tags = [element.tag for element in above]
        path = paragraph.getroottree().getpath
        if _BOX in tags:
            return {"place": "box", "box": path(above[tags.index(_BOX)])}
        if _HDR in tags or _FTR in tags:
            return {"place": "header" if _HDR in tags else "footer"}
        tables = [number for number, tag in enumerate(tags) if tag == _TBL]
        if not tables:
            return {"place": "body"}
        outer = tables[-1]
        row = next(number for number in range(outer - 1, -1, -1) if tags[number] == _TR)
        cell = next(number for number in range(row - 1, -1, -1) if tags[number] == _TC)
        return {
            "place": "table", "table": path(above[outer]),
            "row": above[outer].index(above[row]), "cell": above[row].index(above[cell]),
        }

    def read_lines(self) -> list[dict]:
        """Each line of text in reading order, with the place it was found."""
        lines = []
        for paragraph in self._paragraphs():
            # Word stores text boxes twice. The fallback copy is only for old readers.
            if next(paragraph.iterancestors(_FALLBACK), None) is not None:
                continue
            text = "".join(text for _, text in self._pieces(paragraph)).strip()
            if text:
                bullet = paragraph.pPr is not None and paragraph.pPr.numPr is not None
                style = (paragraph.style or "").lower() if hasattr(paragraph, "style") else ""
                place = self._place(paragraph)
                marked = f"\u2022 {text}" if bullet or "bullet" in style else text
                lines.extend({"text": piece, **place} for piece in marked.split("\n") if piece.strip())
        return lines

    def extract_text(self) -> str:
        return "\n".join(line["text"] for line in self.read_lines())

    @property
    def has_tables(self) -> bool:
        return bool(self.document.tables)

    @property
    def has_columns(self) -> bool:
        columns = self.document.element.body.iter(qn("w:cols"))
        return any(int(column.get(qn("w:num")) or 1) > 1 for column in columns)

    @property
    def has_text_boxes(self) -> bool:
        return next(self.document.element.body.iter(qn("w:txbxContent")), None) is not None

    @property
    def image_count(self) -> int:
        return len(self.document.inline_shapes)

    # -- editing -----------------------------------------------------------

    def replace(self, original: str, replacement: str) -> tuple[bool, str]:
        """Replace the first match. Returns (applied, reason if not)."""
        original = original.lstrip("\u2022 ").strip()
        replacement = " ".join(replacement.lstrip("\u2022 ").split())
        applied = False
        for paragraph in list(self._paragraphs()):
            in_fallback = next(paragraph.iterancestors(_FALLBACK), None) is not None
            if applied and not in_fallback:
                continue
            pieces = self._pieces(paragraph)
            text = "".join(piece for _, piece in pieces)
            span = find_span(text, original)
            if span:
                self._rewrite(pieces, text, span, replacement)
                applied = True
        return applied, "" if applied else "This text was not found in the document."

    def insert_after(self, anchor: str, text: str) -> tuple[bool, str]:
        """Add a new line after ``anchor``, looking the same as it does."""
        anchor = anchor.lstrip("\u2022 ").strip()
        text = " ".join(text.lstrip("\u2022 ").split())
        for paragraph in list(self._paragraphs()):
            if next(paragraph.iterancestors(_FALLBACK), None) is not None:
                continue
            pieces = self._pieces(paragraph)
            if not find_span("".join(piece for _, piece in pieces), anchor):
                continue
            # The longest run carries the line's ordinary look, not one bold word's.
            model = max((element for element, _ in pieces if element is not None), key=lambda element: len(element.text or ""))
            run = copy.deepcopy(model.getparent())
            for child in list(run):
                if child.tag != qn("w:rPr"):
                    run.remove(child)
            fresh = copy.deepcopy(paragraph)
            for name in list(fresh.attrib):
                del fresh.attrib[name]  # paragraph ids must stay unique
            for child in list(fresh):
                if child.tag != qn("w:pPr"):
                    fresh.remove(child)
                else:
                    for section in child.findall(qn("w:sectPr")):
                        child.remove(section)
            fresh.append(run)
            piece = run.makeelement(_T, {_XML_SPACE: "preserve"})
            piece.text = text
            run.append(piece)
            paragraph.addnext(fresh)
            return True, ""
        return False, "The line to put this after was not found in the document."

    @staticmethod
    def _rewrite(pieces, text: str, span: tuple[int, int], replacement: str) -> None:
        owners: list[tuple[int, int]] = []  # character -> (piece, offset in piece)
        for number, (_, piece) in enumerate(pieces):
            owners.extend((number, offset) for offset in range(len(piece)))
        values = [list(piece) for _, piece in pieces]
        editable = [number for number, (element, _) in enumerate(pieces) if element is not None]

        start, end = span
        # Work from the end so earlier offsets stay valid.
        for left, right, new in reversed(word_changes(text[start:end], replacement)):
            left, right = left + start, right + start
            touched = [owners[i] for i in range(left, right) if owners[i][0] in editable]
            if touched:
                target, offset = touched[0]
            elif left > 0 and owners[left - 1][0] in editable:
                target, offset = owners[left - 1][0], owners[left - 1][1] + 1
            else:
                following = next((n for n in editable if n >= owners[min(left, len(owners) - 1)][0]), editable[-1])
                target, offset = following, 0
            for piece_number, piece_offset in touched:
                values[piece_number][piece_offset] = ""
            values[target].insert(offset, new)

        for (element, piece), value in zip(pieces, values):
            joined = "".join(value)
            if element is not None and joined != piece:
                element.text = joined
                element.set(_XML_SPACE, "preserve")

    def save(self) -> bytes:
        buffer = io.BytesIO()
        self.document.save(buffer)
        return buffer.getvalue()
