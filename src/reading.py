"""What a parser makes of a file: the original beside the text, in extraction order.

This is this app's own parser, the one every other check uses. It is not a copy
of any named tracking system, and the page says so. No model is involved.

A finding has a ``level``: "lost" means our parser did not get it, "risk" means
it did but a simpler parser may not.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field

import pymupdf

from src import ats
from src.docx_editor import DocxEditor
from src.pdf_editor import BULLETS, PdfEditor, _clean, _Page

PAGE_WIDTH = 900          # pixels; enough to read, small enough to send
MAX_IMAGE_BYTES = 3_200_000  # Vercel caps a response at 4.5 MB
_LONG = 18                # characters; shorter side-by-side text is usually a date
_SPACED = re.compile(r"(?:\S ){4,}\S")
_CONTACT_LINK = re.compile(r"^(?:mailto:|tel:)|(?:linkedin|github|gitlab|behance|dribbble)\.", re.I)


@dataclass
class Line:
    text: str
    page: int = 0
    box: tuple[float, float, float, float] | None = None  # share of the page: left, top, width, height
    place: str = "body"
    flags: list[str] = field(default_factory=list)


def _garbled(text: str) -> bool:
    odd = sum(1 for char in text if char == "\ufffd" or "\ue000" <= char <= "\uf8ff" or (ord(char) < 32 and char not in "\t\n"))
    return odd >= 3 or (odd >= 1 and odd >= 0.2 * len(text.strip()))


def _is_dateish(text: str) -> bool:
    return bool(ats._RANGE.search(text)) and len(text) < 34


def _finding(kind: str, level: str, title: str, detail: str, lines: list[int] = (), page: int | None = None) -> dict:
    return {"kind": kind, "level": level, "title": title, "detail": detail, "lines": sorted(set(lines))[:60], "page": page}


# -- PDF -------------------------------------------------------------------


def _pdf_lines(view: _Page, page: int) -> list[Line]:
    """The page's text as our parser joins it, each line with its place on the page."""
    groups: list[list[int]] = []
    for index in range(len(view.lines)):
        if index and view.joins[index] != "\n":
            groups[-1].append(index)
        else:
            groups.append([index])
    out: list[Line] = []
    width, height = view.page.rect.width, view.page.rect.height
    pending: list[int] = []
    for group in groups:
        group = pending + group
        raw = "".join((view.joins[i] if place else "") + view.lines[i].text for place, i in enumerate(group))
        if not raw.strip(BULLETS + " \t\n"):
            pending = group  # a bullet drawn on its own belongs to the next line
            continue
        pending = []
        text = _clean(raw)
        if not text:
            continue
        rows = [view.lines[i] for i in group]
        left, top = min(row.x0 for row in rows), min(row.top for row in rows)
        right, bottom = max(row.x1 for row in rows), max(row.bottom for row in rows)
        line = Line(" ".join(text.split("\n")), page, (left / width, top / height, (right - left) / width, (bottom - top) / height))
        if not all(row.horizontal for row in rows):
            line.flags.append("sideways")
        out.append(line)
    return out


def _columns(view: _Page) -> tuple[str, list[int]]:
    """Whether a page has columns, and which lines were read across them.

    Returns ("", []), ("ordered", []) or ("scrambled", indexes of raw lines).
    """
    long = [
        (number, line) for number, line in enumerate(view.lines)
        if line.horizontal and len(line.text.strip()) > _LONG and not _is_dateish(line.text)
    ]
    pairs = [(a, b) for _, a in long for _, b in long if b.x0 > a.x1 + 8 and abs(a.baseline - b.baseline) < 6]
    if len(pairs) < 3:
        return "", []
    gutter = sorted(b.x0 for _, b in pairs)[len(pairs) // 2] - 4
    sides = [
        (number, "R" if line.x0 >= gutter - 2 else "L") for number, line in enumerate(view.lines)
        if line.horizontal and line.text.strip() and (line.x0 >= gutter - 2 or line.x1 <= gutter + 2)
    ]
    jumps = [
        (previous[0], current[0]) for previous, current in zip(sides, sides[1:]) if previous[1] != current[1]
    ]
    if len(jumps) < 4:
        return "ordered", []
    first, last = jumps[0][0], jumps[-1][1]
    return "scrambled", [number for number, _ in sides if first <= number <= last]


def _read_pdf(editor: PdfEditor) -> tuple[list[Line], list[dict], list[dict], list[str]]:
    lines: list[Line] = []
    findings: list[dict] = []
    originals: list[dict] = []
    links: list[str] = []
    spent = 0
    for number, page in enumerate(editor.doc):
        view = _Page(page)
        start = len(lines)
        rows = _pdf_lines(view, number)
        lines.extend(rows)
        links.extend(link["uri"] for link in page.get_links() if link.get("uri"))

        state, raw = _columns(view)
        if state == "scrambled":
            boxes = [view.lines[i] for i in raw]
            top = min(box.top for box in boxes) / page.rect.height
            bottom = max(box.bottom for box in boxes) / page.rect.height
            hit = [start + i for i, row in enumerate(rows) if row.box and row.box[1] >= top - 0.002 and row.box[1] + row.box[3] <= bottom + 0.002]
            for i in hit:
                lines[i].flags.append("columns")
            findings.append(_finding(
                "columns", "lost", "Two columns were mixed together",
                "Our parser jumped between the columns, so these lines are out of order. One column of text fixes it.", hit, number,
            ))
        elif state == "ordered":
            findings.append(_finding(
                "columns", "risk", "Two columns, read in the right order",
                "Our parser read one column and then the other. A simpler one may read straight across the page.", (), number,
            ))

        area = page.rect.width * page.rect.height
        for info in page.get_image_info():
            box = pymupdf.Rect(info["bbox"]) & page.rect
            if box.is_empty or box.width * box.height < 900:
                continue
            share = box.width * box.height / area
            findings.append(_finding(
                "unreadable", "lost" if share > 0.5 else "risk",
                "This page is a picture" if share > 0.5 else "A picture our parser skips",
                "Any words inside it are invisible to a parser. Type them as text.", (), number,
            ) | {"box": [box.x0 / page.rect.width, box.y0 / page.rect.height, box.width / page.rect.width, box.height / page.rect.height]})

        image = b""
        if spent < MAX_IMAGE_BYTES:
            zoom = min(PAGE_WIDTH / page.rect.width, 3)
            image = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("jpeg", jpg_quality=72)
            spent += len(image)
        originals.append({
            "image": "data:image/jpeg;base64," + base64.b64encode(image).decode() if image and spent <= MAX_IMAGE_BYTES else "",
            "width": round(page.rect.width), "height": round(page.rect.height),
        })
    return lines, findings, originals, links


# -- DOCX ------------------------------------------------------------------

_PLACES = {
    "header": ("in the page header", "Some systems skip headers"),
    "footer": ("in the page footer", "Some systems skip footers"),
    "box": ("in a text box", "Some systems skip text boxes"),
}


def _read_docx(editor: DocxEditor) -> tuple[list[Line], list[dict], list[dict], list[str]]:
    lines: list[Line] = []
    findings: list[dict] = []
    parts: list[dict] = []
    tables: dict[int, dict] = {}
    for row in editor.read_lines():
        number = len(lines)
        lines.append(Line(row["text"], 0, None, row["place"]))
        if row["place"] == "table":
            if row["table"] not in tables:
                tables[row["table"]] = {"place": "table", "rows": {}}
                parts.append(tables[row["table"]])
            tables[row["table"]]["rows"].setdefault(row["row"], {}).setdefault(row["cell"], []).append(number)
        elif parts and parts[-1]["place"] == row["place"] and row["place"] != "box":
            parts[-1]["lines"].append(number)
        elif parts and row["place"] == "box" and parts[-1].get("box") == row["box"]:
            parts[-1]["lines"].append(number)
        else:
            parts.append({"place": row["place"], "lines": [number], "box": row.get("box")})

    for part in tables.values():
        part["rows"] = [[cell for _, cell in sorted(cells.items())] for _, cells in sorted(part["rows"].items())]
        wide = [row for row in part["rows"] if sum(max(len(lines[i].text) for i in cell) > _LONG for cell in row) >= 2]
        inside = [i for row in part["rows"] for cell in row for i in cell]
        if len(wide) >= 2:
            for i in inside:
                lines[i].flags.append("columns")
            findings.append(_finding(
                "columns", "lost", "A table was read row by row",
                "Our parser reads across each row, so text that sits in columns is mixed together. Use one column of text.", inside,
            ))
        elif any(len(row) >= 2 for row in part["rows"]):
            findings.append(_finding(
                "columns", "risk", "A table holds some of your text",
                "Our parser read it cell by cell, in order. Some systems flatten tables or skip them.", inside,
            ))
    if editor.has_columns:
        findings.append(_finding(
            "columns", "risk", "This section is set in columns",
            "Our parser follows the order you typed in, so it read them correctly. A PDF made from this file may not be.",
        ))
    for place, (where, risk) in _PLACES.items():
        inside = [i for i, line in enumerate(lines) if line.place == place]
        if inside:
            findings.append(_finding(
                "unreadable", "risk", f"Some text sits {where}", f"Our parser read it. {risk}, so keep anything important in the main page.", inside,
            ))
    if editor.image_count:
        findings.append(_finding(
            "unreadable", "risk", "A picture our parser skips" if editor.image_count == 1 else f"{editor.image_count} pictures our parser skips",
            "Any words inside are invisible to a parser. Type them as text.",
        ))
        parts.append({"place": "picture", "lines": [], "box": None})
    links = [
        relation.target_ref for part in editor.document.part.package.iter_parts() if part.partname.startswith("/word/")
        for relation in part.rels.values() if relation.is_external and relation.reltype.endswith("/hyperlink")
    ]
    for part in parts:
        part.pop("box", None)
    return lines, findings, parts, links


# -- contact details -------------------------------------------------------


def _contacts(lines: list[Line], links: list[str], pictures: bool) -> tuple[list[dict], list[dict]]:
    text = "\n".join(line.text for line in lines)
    squeezed = re.sub(r"\s+", "", text)
    email_link = next((link[7:].split("?")[0] for link in links if link.lower().startswith("mailto:")), "")
    phone_link = next((link[4:] for link in links if link.lower().startswith("tel:")), "")
    profile_link = next((link for link in links if _CONTACT_LINK.search(link) and ":" in link and "@" not in link and not link.lower().startswith("tel:")), "")
    broken = ats._EMAIL.search(squeezed) if "@" in text and not ats.email_in(text) else None

    rows, findings = [], []
    for name, value, link in (
        ("Email", ats.email_in(text), email_link), ("Phone", ats.phone_in(text), phone_link),
        ("Profile link", next(iter(re.findall(r"\S*(?:linkedin|github|gitlab|behance|dribbble)\.\S+", text, re.I)), "") or ats.link_in(text), profile_link),
    ):
        where = next((i for i, line in enumerate(lines) if value and value.split()[0] in line.text), None)
        place = lines[where].place if where is not None else "body"
        if value and place in _PLACES:
            status, note = "risk", f"Read, but it sits {_PLACES[place][0]}. {_PLACES[place][1]}."
        elif value:
            status, note = "read", "Read as text."
        elif link:
            status = "lost"
            note = "It is only behind a link. The words on the page do not say it, so a parser reads nothing."
        elif name == "Email" and broken:
            status, note = "lost", "It was broken up by spaces or split across lines, so it is no longer an address."
        elif pictures:
            status, note = "lost", "Not found in the text. If it is inside a picture or an icon, a parser cannot see it."
        else:
            status, note = "missing", "Not found anywhere in the file."
        rows.append({"name": name, "value": value[:120], "status": status, "note": note, "line": where})
        if status in ("lost", "risk"):
            title = {"Email": "your email address", "Phone": "your phone number", "Profile link": "your profile link"}[name]
            findings.append(_finding("contact", status, title, note, [] if where is None else [where]))
            if where is not None:
                lines[where].flags.append("contact")
    return rows, findings


def _text_problems(lines: list[Line]) -> list[dict]:
    findings = []
    for flag, test, title, detail in (
        ("garbled", _garbled, "Characters our parser cannot read", "The font in this file does not say which letters these are. Export the file again with standard fonts."),
        ("spaced", lambda text: bool(_SPACED.fullmatch(text.strip())), "Letters spaced apart", "Our parser sees single letters, not a word, so a heading like this is not recognised. Use letter spacing in the font settings instead of typing spaces."),
    ):
        hit = [i for i, line in enumerate(lines) if test(line.text)]
        for i in hit:
            lines[i].flags.append(flag)
        if hit:
            findings.append(_finding("unreadable", "lost", title, detail, hit))
    sideways = [i for i, line in enumerate(lines) if "sideways" in line.flags]
    if sideways:
        findings.append(_finding("unreadable", "risk", "Sideways text", "Our parser read it, but out of place. Some systems drop it.", sideways))
    return findings


def read(editor: PdfEditor | DocxEditor) -> dict:
    """The original, the extracted lines in order, and what went wrong between them."""
    is_pdf = isinstance(editor, PdfEditor)
    lines, layout, originals, links = _read_pdf(editor) if is_pdf else _read_docx(editor)
    pictures = any("picture" in finding["title"] for finding in layout)
    contacts, lost = _contacts(lines, links, pictures)
    findings = [*lost, *layout, *_text_problems(lines)]
    if not "".join(line.text for line in lines).strip():
        findings.insert(0, _finding("unreadable", "lost", "Our parser read nothing", "The file holds a picture of a resume, not its text."))
    findings.sort(key=lambda row: row["level"] != "lost")
    text = "\n".join(line.text for line in lines)
    return {
        "kind": "pdf" if is_pdf else "docx",
        "pages": originals if is_pdf else [],
        "parts": [] if is_pdf else originals,
        "lines": [
            {"text": line.text[:2000], "page": line.page, "box": [round(v, 4) for v in line.box] if line.box else None,
             "place": line.place, "flags": sorted(set(line.flags))}
            for line in lines
        ],
        "contacts": contacts,
        "sections": [name for name, _ in sorted(ats.section_lines(text).items(), key=lambda item: item[1])],
        "findings": findings,
    }

