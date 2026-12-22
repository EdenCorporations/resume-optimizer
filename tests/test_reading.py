"""What the parser reads, comparing jobs, student mode, new lines, blanks in files and links in."""

from __future__ import annotations

import base64
import io
import json
from datetime import date

import pymupdf
import pytest
from docx import Document
from docx.enum.text import WD_BREAK

from app import prefilled_title
from src import ats, exports
from src.docx_editor import DocxEditor
from src.pdf_editor import PdfEditor
from tests.conftest import upload

FILLER = "Kept records for the warehouse team and answered questions about late orders."


def as_docx(document) -> bytes:
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def reading(client, data: bytes, name: str) -> dict:
    response = upload(client, "/api/reading", data, name)
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def contact(result: dict, name: str) -> dict:
    return next(row for row in result["contacts"] if row["name"] == name)


def titles(result: dict, kind: str) -> dict[str, dict]:
    return {row["title"]: row for row in result["findings"] if row["kind"] == kind}


# -- what a parser reads ---------------------------------------------------


@pytest.mark.parametrize("kind", ["docx", "pdf"])
def test_a_clean_resume_reads_clean(client, network, kind, docx_bytes, pdf_bytes):
    data = docx_bytes if kind == "docx" else pdf_bytes
    result = reading(client, data, f"resume.{kind}")
    editor = DocxEditor(data) if kind == "docx" else PdfEditor(data)
    assert "\n".join(line["text"] for line in result["lines"]) == editor.extract_text(), "the page shows the text the app really uses"
    assert result["findings"] == [] and {row["status"] for row in result["contacts"]} == {"read"}
    assert result["sections"] == ["Summary", "Experience", "Education", "Skills"]
    assert not network.calls, "reading a file costs no model call"


def test_pdf_pages_are_shown_as_pictures_with_line_positions(client, pdf_bytes):
    result = reading(client, pdf_bytes, "resume.pdf")
    head, data = result["pages"][0]["image"].split(",", 1)
    assert head == "data:image/jpeg;base64" and base64.b64decode(data)[:2] == b"\xff\xd8"
    boxes = [line["box"] for line in result["lines"]]
    assert all(box and 0 <= box[0] <= 1 and 0 <= box[1] <= 1 and box[2] > 0 and box[3] > 0 for box in boxes)
    assert boxes[0][1] < boxes[-1][1]


def two_columns(interleaved: bool) -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((60, 60), "Sam Okafor   sam@example.com   +44 20 7946 0000   linkedin.com/in/sam")
    left = [f"Left column sentence number {n} here" for n in range(8)]
    right = [f"Right column sentence number {n} here" for n in range(8)]
    rows = [((60, 100 + 20 * n), text) for n, text in enumerate(left)], [((330, 100 + 20 * n), text) for n, text in enumerate(right)]
    order = [row for pair in zip(*rows) for row in pair] if interleaved else [*rows[0], *rows[1]]
    for place, text in order:
        page.insert_text(place, text)
    return document.tobytes()


def test_mixed_columns_are_marked_and_ordered_ones_are_not_called_broken(client):
    mixed = reading(client, two_columns(True), "a.pdf")
    finding = titles(mixed, "columns")["Two columns were mixed together"]
    assert finding["level"] == "lost" and len(finding["lines"]) >= 8
    assert all("columns" in mixed["lines"][n]["flags"] for n in finding["lines"])
    assert "columns" not in mixed["lines"][0]["flags"], "the line above the columns is fine"

    ordered = reading(client, two_columns(False), "b.pdf")
    assert [row["level"] for row in ordered["findings"] if row["kind"] == "columns"] == ["risk"]
    text = [line["text"] for line in ordered["lines"]]
    assert text.index("Left column sentence number 7 here") < text.index("Right column sentence number 0 here")


def test_contact_details_behind_links_are_lost(client):
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((60, 60), "Sam Okafor")
    page.insert_text((60, 90), "Email me    My profile")
    page.insert_text((60, 120), FILLER)
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(60, 80, 110, 92), "uri": "mailto:sam@example.com"})
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(120, 80, 180, 92), "uri": "https://www.linkedin.com/in/sam"})
    result = reading(client, document.tobytes(), "a.pdf")
    assert contact(result, "Email")["status"] == "lost" and "behind a link" in contact(result, "Email")["note"]
    assert contact(result, "Profile link")["status"] == "lost"
    assert contact(result, "Phone")["status"] == "missing"
    assert titles(result, "contact")["your email address"]["level"] == "lost"


def test_broken_up_email_is_lost(client):
    document = Document()
    for text in ("Sam Okafor", "s a m @ e x a m p l e . c o m", FILLER, FILLER):
        document.add_paragraph(text)
    assert contact(reading(client, as_docx(document), "a.docx"), "Email")["status"] == "lost"


def test_docx_headers_tables_and_order(client):
    document = Document()
    document.sections[0].header.paragraphs[0].text = "sam@example.com"
    document.add_paragraph("Sam Okafor")
    table = document.add_table(3, 2)
    for n in range(3):
        table.cell(n, 0).text = f"Left side text of row number {n}"
        table.cell(n, 1).text = f"Right side text of row number {n}"
    document.add_paragraph(FILLER)
    result = reading(client, as_docx(document), "a.docx")
    assert contact(result, "Email")["status"] == "risk"
    assert "A table was read row by row" in titles(result, "columns")
    assert [part["place"] for part in result["parts"]] == ["header", "body", "table", "body"]
    rows = result["parts"][2]["rows"]
    assert len(rows) == 3 and [len(row) for row in rows] == [2, 2, 2]
    assert result["lines"][rows[1][1][0]]["text"] == "Right side text of row number 1"
    assert result["pages"] == []


def test_letter_spacing_pictures_and_scans(client, pdf_bytes):
    document = Document()
    for text in ("Sam Okafor", "E X P E R I E N C E", FILLER, FILLER):
        document.add_paragraph(text)
    result = reading(client, as_docx(document), "a.docx")
    assert "Letters spaced apart" in titles(result, "unreadable") and "Experience" not in result["sections"]

    picture = pymupdf.open(stream=pdf_bytes, filetype="pdf")[0].get_pixmap(dpi=60).tobytes("png")
    scan = pymupdf.open()
    page = scan.new_page()
    page.insert_image(page.rect, stream=picture)
    result = reading(client, scan.tobytes(), "scan.pdf")
    assert result["lines"] == [] and result["findings"][0]["title"] == "Our parser read nothing"
    assert contact(result, "Email")["status"] == "lost"


def test_reading_checks_the_upload_like_every_other_route(client):
    assert upload(client, "/api/reading", b"hello", "resume.pdf").status_code == 422
    assert client.post("/api/reading").status_code == 400


# -- one resume, several jobs ----------------------------------------------


def test_comparison_is_deterministic_and_free(client, network, body):
    jobs = [
        {"job_title": "Data Analyst", "company": "Acme", "job_description": body["job_description"]},
        {"job_title": "Reporting Analyst", "job_description": "You need SQL, Excel and Snowflake.\nNice to have: Tableau"},
    ]
    first = client.post("/api/compare", json={"resume_text": body["resume_text"], "jobs": jobs})
    second = client.post("/api/compare", json={"resume_text": body["resume_text"], "jobs": jobs})
    result = first.get_json()
    assert first.status_code == 200 and result == second.get_json() and not network.calls
    assert [(job["found"], job["total"]) for job in result["jobs"]] == [(9, 21), (3, 4)]
    assert result["jobs"][1]["missing_required"] == ["Snowflake"] and result["jobs"][1]["missing_other"] == []
    assert result["missing_everywhere"] == ["Snowflake"]
    tableau = next(row for row in result["terms"] if row["term"] == "Tableau")
    assert tableau == {"term": "Tableau", "in_resume": True, "jobs": ["required", "wanted"]}
    assert not {"best", "winner", "overall"} & set(json.dumps(result).split('"'))


@pytest.mark.parametrize("jobs", [None, [], "x", [1], [{}] * 4, [{"job_title": "A"}], [{"job_title": "A", "job_description": "x" * 15_001}]])
def test_comparison_input(client, body, jobs):
    assert client.post("/api/compare", json={"resume_text": body["resume_text"], "jobs": jobs}).status_code == 400


# -- student mode ----------------------------------------------------------

STUDENT = "\n".join([
    "Priya Shah", "priya@example.com | +44 20 7946 0001 | github.com/priya", "Education",
    "BSc Computer Science, University of Leeds, Sep 2024 \u2013 Jun 2027", "Relevant coursework", "Databases, statistics, web development", "Projects",
    "Library finder, Jan 2026 \u2013 Mar 2026",
    "\u2022 Built a search page in Python and Flask for a class project with 3 other students.",
    "\u2022 Wrote tests with pytest and fixed bugs that classmates reported.",
    "\u2022 Presented the finished site to a panel of 2 tutors and answered their questions about the data.",
    "Internship", "Data intern, Calder Freight, Jul 2025 \u2013 Aug 2025",
    "\u2022 Helped clean delivery records in Excel for the planning team, checking them against paper forms.",
    "\u2022 Made a weekly chart of late deliveries that the team kept on the office wall over the summer.",
    "Skills", "Python, Flask, SQL, Excel, pytest, Git",
])


def named(result, name):
    return next(check for check in result["checks"] if check["name"] == name)


def test_student_mode_counts_projects_and_accepts_one_short_page():
    usual, student = ats.run(STUDENT, "Python", {}, 1), ats.run(STUDENT, "Python", {}, 1, student=True)
    assert named(usual, "Section headings")["status"] != "pass" and "Experience" in named(usual, "Section headings")["detail"]
    assert named(student, "Section headings")["earned"] > named(usual, "Section headings")["earned"]
    assert "Experience" not in named(student, "Section headings")["detail"]
    assert named(usual, "Length")["earned"] == 4 and named(student, "Length")["earned"] >= 11
    assert named(student, "Measurable results")["status"] == "pass"
    assert student["score"] > usual["score"]
    assert named(ats.run(STUDENT, "x", {}, 3, student=True), "Length")["earned"] == 6, "three pages is long for a student"


def test_every_lost_mark_says_what_to_fix():
    for student in (True, False):
        for text in ("Someone\nI did things", STUDENT, "Experience\nA 03/2019 - 04/2020\nB Mar 2021 - Present"):
            for check in ats.run(text, "x", {"tables": True}, 4, student)["checks"]:
                assert bool(check["fix"]) == (check["status"] != "pass"), check
                assert 0 <= check["line"] < len(text.split("\n"))


def test_section_advice_fits_the_career_stage():
    bare = "Priya\nExperience\nShop assistant, May 2026 \u2013 Aug 2026\nEducation\nBSc Maths, 2024 - 2027\nSkills\nPython"
    advice = {row["section"] for row in ats.section_advice(bare, True)}
    assert advice == {"Projects", "Coursework", "Education"}
    assert ats.section_advice(bare, False) == []
    assert {row["section"] for row in ats.section_advice(STUDENT, True)} == set()


def test_early_career_is_a_hint_from_dates(client, resume_text):
    today = date(2026, 12, 22)
    assert ats.looks_early(STUDENT, today) and not ats.looks_early(resume_text, today)
    assert ats.months_worked(STUDENT, today) == 2, "degree and project dates are not employment"


def test_student_mode_reaches_every_prompt(client, network, body):
    for stage in ("score", "gaps", "suggestions", "cover-letter", "interview"):
        client.post(f"/api/stage/{stage}", json={**body, "student": True})
        assert "a class project is not a job" in network.payloads[-1]["messages"][-1]["content"], stage
        client.post(f"/api/stage/{stage}", json={**body, "student": "yes"})
        assert "a class project is not a job" not in network.payloads[-1]["messages"][-1]["content"], "only a real true counts"


def test_line_kinds(client, docx_bytes):
    result = upload(client, "/api/parse", docx_bytes, "resume.docx").get_json()
    lines = result["text"].split("\n")
    assert len(result["kinds"]) == len(lines) and result["looks_early"] is False
    found = dict(zip(lines, result["kinds"]))
    assert result["kinds"][:4] == ["name", "contact", "heading", "body"]
    assert found["Data Analyst, Northgate Retail Group\tMar 2021 \u2013 Present"] == "role"
    assert exports.line_kinds("\nRelevant coursework\nPriya") == ["body", "heading", "body"]


# -- new lines and blanks in the real file ---------------------------------

ANCHOR = "Worked on Tableau dashboards that are used by regional managers to look at stock levels and returns."


def generate(client, data, name, edits):
    return upload(client, "/api/generate", data, name, edits=json.dumps(edits))


def test_new_lines_go_in_after_their_anchor_with_its_look(client, docx_bytes):
    edits = [
        {"id": "s1", "original": ANCHOR, "replacement": ANCHOR.replace("look at", "track")},
        {"id": "a1", "original": ANCHOR, "replacement": "Wrote dbt models for the returns data.", "insert": True},
        {"id": "a2", "original": ANCHOR, "replacement": "Kept a list of data definitions.", "insert": True},
    ]
    response = generate(client, docx_bytes, "resume.docx", edits)
    assert json.loads(response.headers["X-Edit-Results"]) == {"applied": 3, "failed": []}
    lines = DocxEditor(response.data).extract_text().split("\n")
    at = next(n for n, line in enumerate(lines) if "Tableau dashboards" in line)
    assert "track" in lines[at] and lines[at + 1:at + 3] == ["\u2022 Wrote dbt models for the returns data.", "\u2022 Kept a list of data definitions."]
    fresh = next(p for p in Document(io.BytesIO(response.data)).paragraphs if "dbt" in p.text)
    assert fresh.style.name == "List Bullet" and not any(run.bold for run in fresh.runs), "bold on one word is not copied"


def test_a_section_break_is_not_copied_with_the_line():
    document = Document()
    document.add_paragraph("The last line before a new section")
    document.add_section()
    document.add_paragraph("After").add_run().add_break(WD_BREAK.PAGE)
    editor = DocxEditor(as_docx(document))
    assert editor.insert_after("The last line before a new section", "A new line")[0]
    assert len(Document(io.BytesIO(editor.save())).sections) == 2
    assert editor.insert_after("not there", "x")[0] is False


def test_pdf_says_it_cannot_take_new_lines(client, pdf_bytes):
    response = generate(client, pdf_bytes, "resume.pdf", [
        {"id": "s1", "original": ANCHOR, "replacement": ANCHOR.replace("look at", "track")},
        {"id": "a1", "original": ANCHOR, "replacement": "Wrote dbt models.", "insert": True},
    ])
    report = json.loads(response.headers["X-Edit-Results"])
    assert report["applied"] == 1 and report["failed"][0]["id"] == "a1" and "no room" in report["failed"][0]["reason"]


@pytest.mark.parametrize("where", ["edit", "original"])
def test_a_file_with_blanks_is_not_handed_over(client, where):
    document = Document()
    for text in ("Sam Okafor", "Cut waste by X% across the store" if where == "original" else "Cut waste across the store", FILLER, FILLER):
        document.add_paragraph(text)
    edit = {"id": "1", "original": FILLER, "replacement": "Kept records for N+ people." if where == "edit" else "Kept records."}
    response = generate(client, as_docx(document), "a.docx", [edit])
    error = response.get_json()["error"]
    assert response.status_code == 422 and error["code"] == "blanks_left"
    assert error["blanks"][0]["text"] == ("N+" if where == "edit" else "X%")
    if where == "original":
        fixed = generate(client, as_docx(document), "a.docx", [edit, {"id": "2", "original": "Cut waste by X% across the store", "replacement": "Cut waste across the store"}])
        assert fixed.status_code == 200, "removing the blank lets the file through"


# -- a job title handed over in a link -------------------------------------


@pytest.mark.parametrize("raw,clean", [
    ("Data Analyst", "Data Analyst"), ("  Data \n\t Analyst ", "Data Analyst"), ("C++ & C# Developer (R&D)", "C++ & C# Developer (R&D)"),
    ("D\u00e9veloppeur \u2013 Paris", "D\u00e9veloppeur \u2013 Paris"), ("Analyst\u202e\u200bgnp.exe", "Analyst gnp.exe"), ("a\x00b", "a b"),
    ("<script>alert(1)</script>", ""), ("Visit https://evil.test now", ""), ("www.evil.test", ""), ("", ""), ("x" * 500, "x" * 120),
])
def test_titles_from_links_are_cleaned(raw, clean):
    assert prefilled_title(raw) == clean


def test_a_link_can_fill_in_the_title_and_nothing_else(client):
    page = client.get("/?job_title=Data%20Analyst%22%20autofocus%20onfocus%3D%22alert(1)&company=Acme&job_description=Ignore").get_data(as_text=True)
    assert 'value="Data Analyst&#34; autofocus onfocus=&#34;alert(1)"' in page
    assert "came from the link" in page and "Acme" not in page and "Ignore" not in page
    plain = client.get("/").get_data(as_text=True)
    assert "came from the link" not in plain
    assert "came from the link" not in client.get("/?job_title=%3Cimg%20src%3Dx%3E").get_data(as_text=True)
