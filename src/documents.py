"""Checking uploads, extracting text and applying accepted edits."""

from __future__ import annotations

import io
import logging
import zipfile
from dataclasses import dataclass, field
from typing import Callable, Sequence

import pymupdf

from config import Settings
from src import ats, exports, placeholders, reading
from src.docx_editor import DocxEditor
from src.llm import LLMError
from src.pdf_editor import PdfEditor

logger = logging.getLogger(__name__)

MIN_TEXT = 100
MAX_UNZIPPED = 60 * 1024 * 1024
MAX_ZIP_ENTRIES = 2000
MIME = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}


class DocumentError(ValueError):
    """The upload cannot be used. The message is safe to show."""


class BlanksLeft(ValueError):
    """The finished resume still has a gap such as "X%" in it."""

    def __init__(self, blanks: list[dict]):
        super().__init__("blanks left")
        self.blanks = blanks


@dataclass
class Parsed:
    text: str
    file_type: str
    pages: int | None
    editable: bool
    notes: list[str] = field(default_factory=list)
    layout: dict = field(default_factory=dict)

    @property
    def kinds(self) -> list[str]:
        return exports.line_kinds(self.text)

    @property
    def early(self) -> bool:
        return ats.looks_early(self.text)


def sniff(data: bytes, filename: str) -> str:
    """Return ``docx`` or ``pdf`` if the content and the extension agree."""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in MIME:
        raise DocumentError("Upload a .docx or .pdf file.")
    if not data:
        raise DocumentError("This file is empty.")
    is_pdf = b"%PDF-" in data[:1024]
    if extension == "pdf":
        if not is_pdf:
            raise DocumentError("This file is named .pdf but is not a PDF.")
        return "pdf"
    _check_docx(data)
    return "docx"


def _check_docx(data: bytes) -> None:
    wrong = DocumentError("This file is named .docx but is not a Word document. Older .doc files need to be saved as .docx first.")
    if not data.startswith(b"PK"):
        raise wrong
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            names = {entry.filename for entry in entries}
    except zipfile.BadZipFile:
        raise wrong from None
    if "[Content_Types].xml" not in names or "word/document.xml" not in names:
        raise wrong
    if len(entries) > MAX_ZIP_ENTRIES or sum(entry.file_size for entry in entries) > MAX_UNZIPPED:
        raise DocumentError("This document unpacks to more data than a resume should.")
    if any(name.lower().endswith("vbaproject.bin") for name in names):
        raise DocumentError("Documents with macros are not accepted.")


def _open_pdf(data: bytes, settings: Settings) -> PdfEditor:
    try:
        editor = PdfEditor(data)
    except (RuntimeError, ValueError):
        raise DocumentError("This PDF is damaged and could not be opened.") from None
    if editor.doc.needs_pass or editor.doc.is_encrypted:
        raise DocumentError("This PDF is password protected. Save an unprotected copy first.")
    if editor.page_count == 0:
        raise DocumentError("This PDF has no pages.")
    if editor.page_count > settings.max_pages:
        raise DocumentError(f"This PDF has {editor.page_count} pages. The limit is {settings.max_pages}.")
    return editor


def _open_docx(data: bytes) -> DocxEditor:
    try:
        return DocxEditor(data)
    except Exception:  # python-docx raises many types for malformed files
        raise DocumentError("This Word document is damaged and could not be opened.") from None


def _docx_images(data: bytes) -> list[bytes]:
    """Embedded pictures as JPEG, for documents that are really scans."""
    images = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in archive.namelist():
            if name.startswith("word/media/") and archive.getinfo(name).file_size > 20_000:
                try:
                    images.append(pymupdf.Pixmap(archive.read(name)).tobytes("jpeg"))
                except (RuntimeError, ValueError):
                    continue
    return images[:3]


def parse(
    data: bytes,
    filename: str,
    settings: Settings,
    read_images: Callable[[Sequence[bytes]], str] | None = None,
) -> Parsed:
    if len(data) > settings.max_upload_bytes:
        raise DocumentError(f"This file is larger than {settings.max_upload_bytes // (1024 * 1024)} MB.")
    kind = sniff(data, filename)
    if kind == "pdf":
        editor = _open_pdf(data, settings)
        pages = editor.page_count
        layout = {"images": editor.image_count, "columns": editor.has_columns, "tables": False, "text_boxes": False}
    else:
        editor = _open_docx(data)
        pages = None  # Word only knows this after laying the document out
        layout = {
            "images": editor.image_count, "columns": editor.has_columns,
            "tables": editor.has_tables, "text_boxes": editor.has_text_boxes,
        }

    text = editor.extract_text()
    notes: list[str] = []
    editable = True
    if len(text) < MIN_TEXT:
        images = editor.page_images() if kind == "pdf" else _docx_images(data)
        text, editable = _transcribe(images, read_images), False
        layout["scanned"] = True
        notes.append(
            "This resume is an image, so most tracking systems cannot read it. The text below was "
            "transcribed from the picture. Check it for mistakes. Edits will be saved to a clean "
            "copy, not to your original layout."
        )
    if len(text) > settings.max_resume_chars:
        raise DocumentError("This document has more text than a resume should. Upload a shorter version.")
    return Parsed(text, kind, pages, editable, notes, layout)


def _transcribe(images: list[bytes], read_images) -> str:
    if images and read_images:
        try:
            return read_images(images)
        except LLMError as exc:
            logger.info("Transcription unavailable: %s", exc.code)
            raise DocumentError("This resume is an image, and it could not be transcribed right now. Try again shortly, or upload a version with selectable text.") from None
    raise DocumentError("No readable text was found in this file. Upload a version with selectable text.")


def read_as_parser(data: bytes, filename: str, settings: Settings) -> dict:
    """The original beside what our parser gets out of it. Uses no model."""
    if len(data) > settings.max_upload_bytes:
        raise DocumentError(f"This file is larger than {settings.max_upload_bytes // (1024 * 1024)} MB.")
    kind = sniff(data, filename)
    return reading.read(_open_pdf(data, settings) if kind == "pdf" else _open_docx(data))


def apply_edits(data: bytes, filename: str, edits: list[dict], settings: Settings) -> tuple[bytes, str, list[dict]]:
    """Apply accepted edits to the original file. Returns bytes, type and results.

    Raises ``BlanksLeft`` if the finished file would still contain a placeholder.
    """
    kind = sniff(data, filename)
    editor = _open_pdf(data, settings) if kind == "pdf" else _open_docx(data)
    results = []
    # New lines go in first, while the line they follow still has its own words.
    # Reversed, so that several lines after one anchor keep their order.
    for edit in reversed([edit for edit in edits if edit.get("insert")]):
        applied, reason = editor.insert_after(edit["original"], edit["replacement"])
        results.append({"id": edit["id"], "applied": applied, "reason": reason})
    for edit in edits:
        if not edit.get("insert"):
            applied, reason = editor.replace(edit["original"], edit["replacement"])
            results.append({"id": edit["id"], "applied": applied, "reason": reason})
    if blanks := placeholders.find(editor.extract_text()):
        raise BlanksLeft(blanks)
    return editor.save(), kind, results
