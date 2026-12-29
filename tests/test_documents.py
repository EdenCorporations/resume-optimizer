"""Upload validation and format-preserving edits on real files."""

from __future__ import annotations

import io
import json
import zipfile

import pymupdf
import pytest
from docx import Document
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from src import documents, exports
from src.documents import DocumentError
from src.docx_editor import DocxEditor
from src.pdf_editor import PdfEditor, _Page
from tests.conftest import ROOT, upload

DASHBOARDS = "Worked on Tableau dashboards that are used by regional managers to look at stock levels and returns."
DASHBOARDS_NEW = "Built Tableau dashboards that regional managers use to track stock levels and returns."


def runs(data: bytes, containing: str):
    paragraph = next(p for p in Document(io.BytesIO(data)).paragraphs if containing in p.text)
    return paragraph.text, [(run.text, bool(run.bold), bool(run.italic)) for run in paragraph.runs if run.text]


def spans(data: bytes):
    page = pymupdf.open(stream=data, filetype="pdf")[0]
    return [
        (span["text"].strip(), span["font"].split("+")[-1], round(span["size"], 1), span["color"], round(span["origin"][1], 1))
        for block in page.get_text("dict")["blocks"] for line in block.get("lines", []) for span in line["spans"] if span["text"].strip()
    ]


# -- uploads ---------------------------------------------------------------


def docx_with(extra: dict[str, bytes], base: bytes) -> bytes:
    buffer = io.BytesIO(base)
    with zipfile.ZipFile(buffer, "a", zipfile.ZIP_DEFLATED) as archive:
        for name, content in extra.items():
            archive.writestr(name, content)
    return buffer.getvalue()


@pytest.mark.parametrize("name,content", [
    ("resume.txt", b"hello"), ("resume", b"%PDF-1.7"), ("resume.pdf", b"PK\x03\x04 not a pdf"), ("resume.pdf", b""),
    ("resume.docx", b"%PDF-1.7 pretending"), ("resume.docx", b"PK\x03\x04 broken"), ("resume.pdf", b"%PDF-1.7 broken"),
    ("resume.pdf.exe", b"MZ"),
])
def test_wrong_content_is_rejected(client, name, content):
    response = upload(client, "/api/parse", content, name)
    assert response.status_code == 422, response.get_json()
    assert response.get_json()["error"]["code"] == "bad_document"


def test_a_plain_zip_is_not_a_word_document(client):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("hello.txt", "hi")
    assert upload(client, "/api/parse", buffer.getvalue(), "resume.docx").status_code == 422


def test_macros_and_zip_bombs_are_rejected(settings, docx_bytes):
    with pytest.raises(DocumentError, match="macros"):
        documents.parse(docx_with({"word/vbaProject.bin": b"x"}, docx_bytes), "a.docx", settings)
    bomb = docx_with({"word/media/big.bin": b"\0" * (documents.MAX_UNZIPPED + 1)}, docx_bytes)
    assert len(bomb) < settings.max_upload_bytes
    with pytest.raises(DocumentError, match="unpacks"):
        documents.parse(bomb, "a.docx", settings)


def test_size_and_page_limits(client, settings):
    big = upload(client, "/api/parse", b"%PDF-1.7" + b"0" * settings.max_upload_bytes, "resume.pdf")
    assert big.status_code == 413
    document = pymupdf.open()
    for _ in range(settings.max_pages + 1):
        document.new_page().insert_text((72, 72), "Page of text")
    response = upload(client, "/api/parse", document.tobytes(), "resume.pdf")
    assert response.status_code == 422 and "pages" in response.get_json()["error"]["message"]


def test_password_protected_pdf(client):
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "secret")
    data = document.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="o")
    assert "password" in upload(client, "/api/parse", data, "resume.pdf").get_json()["error"]["message"]


@pytest.mark.parametrize("kind", ["docx", "pdf"])
def test_parse_reads_the_sample(client, kind, docx_bytes, pdf_bytes):
    data = docx_bytes if kind == "docx" else pdf_bytes
    result = upload(client, "/api/parse", data, f"resume.{kind}").get_json()
    assert result["file_type"] == kind and result["editable"] is True
    assert result["text"].startswith("Elena Marsh\n")
    assert f"\u2022 {DASHBOARDS}" in result["text"].split("\n")
    assert result["pages"] == (1 if kind == "pdf" else None)


def test_scanned_pdf_is_transcribed_and_marked_uneditable(client, network, pdf_bytes):
    picture = pymupdf.open(stream=pdf_bytes, filetype="pdf")[0].get_pixmap(dpi=60).tobytes("png")
    scan = pymupdf.open()
    page = scan.new_page()
    page.insert_image(page.rect, stream=picture)
    result = upload(client, "/api/parse", scan.tobytes(), "scan.pdf").get_json()
    assert result["editable"] is False and result["layout"]["scanned"] is True
    assert "image" in result["notes"][0] and result["text"].startswith("Elena Marsh")
    network.fail(500)
    assert upload(client, "/api/parse", scan.tobytes(), "scan.pdf").status_code == 422


# -- DOCX edits ------------------------------------------------------------


def test_docx_edit_keeps_formatting(docx_bytes):
    editor = DocxEditor(docx_bytes)
    assert editor.replace(DASHBOARDS, DASHBOARDS_NEW) == (True, "")
    text, parts = runs(editor.save(), "regional managers")
    assert text == DASHBOARDS_NEW
    assert [part for part in parts if part[1]] == [("Tableau", True, False)], "only the bold word stays bold"
    before = [p.text for p in Document(io.BytesIO(docx_bytes)).paragraphs if DASHBOARDS not in p.text]
    after = [p.text for p in Document(io.BytesIO(editor.save())).paragraphs if DASHBOARDS_NEW not in p.text]
    assert before == after


def test_docx_edit_on_the_repository_sample():
    data = (ROOT / "tests" / "test_resume.docx").read_bytes()
    editor = DocxEditor(data)
    assert editor.replace("microservices architecture", "microservices platform")[0]
    assert editor.replace("Backend Engineer with 5+ years in building", "Backend Engineer with 5+ years building")[0]
    text, parts = runs(editor.save(), "microservices")
    assert "microservices platform that processed 1M+" in text
    assert ("microservices platform", True, False) in parts
    summary, parts = runs(editor.save(), "Backend Engineer")
    assert "5+ years building scalable" in summary and ("5+ years", False, True) in parts


def test_docx_edits_reach_tables_links_and_text_boxes():
    document = Document()
    document.add_table(1, 1).cell(0, 0).text = "Managed the front desk"
    paragraph = document.add_paragraph("See ")
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    paragraph._p.append(parse_xml(f'<w:hyperlink {nsdecls("w")}><w:r><w:t>my portfolio site</w:t></w:r></w:hyperlink>'))
    paragraph.add_run(" for more")
    document.sections[0].header.paragraphs[0].text = "Header line here"
    buffer = io.BytesIO()
    document.save(buffer)
    editor = DocxEditor(buffer.getvalue())
    assert editor.extract_text().split("\n") == ["Header line here", "Managed the front desk", "See my portfolio site for more"]
    assert editor.replace("Managed the front desk", "Ran the front desk")[0]
    assert editor.replace("my portfolio site", "my portfolio")[0]
    assert editor.replace("Header line here", "New header")[0]
    assert DocxEditor(editor.save()).extract_text().split("\n") == ["New header", "Ran the front desk", "See my portfolio for more"]


def test_docx_tolerates_smart_quotes_and_spacing():
    document = Document()
    document.add_paragraph("Won the team\u2019s  award \u2013 twice")
    buffer = io.BytesIO()
    document.save(buffer)
    editor = DocxEditor(buffer.getvalue())
    assert editor.replace("Won the team's award - twice", "Won the team award twice")[0]
    assert editor.replace("not there", "x") == (False, "This text was not found in the document.")


# -- PDF edits -------------------------------------------------------------


def test_pdf_edit_keeps_position_font_and_everything_else(pdf_bytes):
    editor = PdfEditor(pdf_bytes)
    assert editor.replace(DASHBOARDS, DASHBOARDS_NEW) == (True, "")
    output = editor.save()
    assert PdfEditor(output).extract_text().count(DASHBOARDS_NEW) == 1
    before = {span for span in spans(pdf_bytes)}
    after = spans(output)
    baseline = next(s[4] for s in before if "dashboards that are" in s[0])
    assert [s for s in before if s[4] != baseline and s not in after] == [], "other lines must not change"
    edited = [s for s in after if abs(s[4] - baseline) < 0.5 and s[0] != "\u2022"]
    assert all(size == 10.5 for _, _, size, _, _ in edited)
    assert any("Bold" in font and text == "Tableau" for text, font, *_ in edited)


def test_pdf_edit_that_grows_wraps_within_its_own_space(pdf_bytes):
    editor = PdfEditor(pdf_bytes)
    original = "Data analyst with six years of experience in retail and logistics."
    longer = "Data analyst with six years of experience across retail and logistics operations and planning."
    assert editor.replace(original, longer)[0]
    assert editor.replace("helping teams make sense", "helping teams to make sense")[0], "the same paragraph can be edited twice"
    lines = PdfEditor(editor.save()).extract_text().split("\n")
    assert f"{longer} Responsible for reporting, dashboards and helping teams to make sense of their numbers." in lines
    assert lines.index("Summary") < lines.index("Experience") == 4, "reading order is kept"


def test_pdf_edit_that_cannot_fit_leaves_the_page_alone(pdf_bytes):
    editor = PdfEditor(pdf_bytes)
    before = editor.extract_text()
    applied, reason = editor.replace("Answered data questions from finance, planning and customer service.", "Answered data questions " * 40)
    assert not applied and "too long" in reason
    assert editor.extract_text() == before


def test_pdf_edits_do_not_overlap(pdf_bytes):
    editor = PdfEditor(pdf_bytes)
    assert editor.replace(DASHBOARDS, DASHBOARDS_NEW)[0]
    assert editor.replace("Made monthly delivery performance reports for the operations team.", "Reported on monthly delivery performance for the operations team, planners and drivers.")[0]
    lines = _Page(pymupdf.open(stream=editor.save(), filetype="pdf")[0]).lines
    for a in lines:
        for b in lines:
            if a is not b and abs(a.baseline - b.baseline) < 3:
                assert a.x1 <= b.x0 + 1 or b.x1 <= a.x0 + 1


def test_pdf_line_with_a_link_is_refused():
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 100), "See my long portfolio at example.com for details")
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(170, 88, 240, 104), "uri": "https://example.com"})
    applied, reason = PdfEditor(document.tobytes()).replace("See my long portfolio", "See the portfolio")
    assert not applied and "link" in reason


def test_pdf_with_embedded_subset_fonts():
    """Word processors embed only the letters a document uses, so edits must cope with a partial font."""
    pdfmetrics.registerFont(TTFont("Vera", "Vera.ttf"))  # ships with reportlab
    buffer = io.BytesIO()
    page = canvas.Canvas(buffer, pagesize=LETTER)
    page.setFont("Vera", 9)
    teams = ["finance", "planning", "delivery", "warehouse", "support"]
    for row, team in enumerate(teams):
        page.drawString(60, 700 - 24 * row, f"Prepared weekly reports for the {team} team and explained every change in the numbers.")
    page.save()
    editor = PdfEditor(buffer.getvalue())
    lines = [line for line in editor.extract_text().split("\n") if len(line) > 70]
    assert len(lines) == len(teams)
    for line in lines:
        words = line.split()
        assert editor.replace(" ".join(words), " ".join(words[:4] + words[5:]))[0]
    text = PdfEditor(editor.save()).extract_text()
    assert all(f"for {team} team" in text for team in teams)


# -- endpoints -------------------------------------------------------------


@pytest.mark.parametrize("kind", ["docx", "pdf"])
def test_generate_applies_only_what_was_sent(client, network, kind, docx_bytes, pdf_bytes):
    data = docx_bytes if kind == "docx" else pdf_bytes
    edits = [
        {"id": "s1", "original": DASHBOARDS, "replacement": DASHBOARDS_NEW},
        {"id": "s2", "original": "This is not in the file", "replacement": "Nor this"},
    ]
    response = upload(client, "/api/generate", data, f"My r\u00e9sum\u00e9.{kind}", edits=json.dumps(edits))
    assert response.status_code == 200 and response.mimetype == documents.MIME[kind]
    report = json.loads(response.headers["X-Edit-Results"])
    assert report["applied"] == 1 and [row["id"] for row in report["failed"]] == ["s2"]
    text = documents.parse(response.data, f"x.{kind}", client.application.extensions["resume_optimizer"].settings).text
    assert DASHBOARDS_NEW in text and "Responsible for weekly sales reporting" in text
    assert not network.calls


@pytest.mark.parametrize("edits", ["", "[]", "nope", '[{"id": 1}]', '{"a": 1}', "5"])
def test_generate_rejects_bad_edit_lists(client, docx_bytes, edits):
    assert upload(client, "/api/generate", docx_bytes, "a.docx", edits=edits).status_code == 400


@pytest.mark.parametrize("kind", ["docx", "pdf"])
def test_exports(client, kind, resume_text):
    questions = [{"question": "Why <b>us</b> & them?", "why": "", "talking_points": ["One", "Two"]}]
    for payload, expected in (
        ({"kind": "resume", "text": resume_text}, "Northgate"),
        ({"kind": "cover-letter", "text": "Dear team,\n\nHello & <welcome>.\n\nRegards,\nElena"}, "<welcome>"),
        ({"kind": "interview", "questions": questions, "job_title": "Analyst"}, "<b>us</b>"),
    ):
        response = client.post("/api/export", json={**payload, "format": kind})
        assert response.status_code == 200, response.get_json()
        editor = DocxEditor(response.data) if kind == "docx" else PdfEditor(response.data)
        assert expected in editor.extract_text()


def test_pdf_export_refuses_text_it_would_garble(client):
    payload = {"kind": "cover-letter", "text": "\u60a8\u597d, I am applying for this role."}
    assert client.post("/api/export", json={**payload, "format": "pdf"}).get_json()["error"]["code"] == "unprintable"
    assert client.post("/api/export", json={**payload, "format": "docx"}).status_code == 200


def test_heading_detection():
    assert exports.is_heading("Work Experience") and exports.is_heading("TECHNICAL SKILLS")
    assert not exports.is_heading("I have experience with many things, honestly.")
