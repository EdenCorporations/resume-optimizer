"""Build the sample files. Everyone in them is fictional.

Run from the project root:  python -m tests.make_samples
Writes the public sample (DOCX and PDF) and the job description beside it.
"""

from __future__ import annotations

import json
from pathlib import Path

from docx import Document
from docx.enum.text import WD_TAB_ALIGNMENT
from docx.shared import Pt, RGBColor
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph, SimpleDocTemplate

OUT = Path(__file__).resolve().parent.parent / "public" / "static" / "samples"

NAME = "Elena Marsh"
CONTACT = "Leeds, UK | elena.marsh@example.com | +44 20 7946 0142 | linkedin.com/in/elena-marsh-sample"
SUMMARY = (
    "Data analyst with six years of experience in retail and logistics. Responsible for reporting, "
    "dashboards and helping teams make sense of their numbers."
)
JOBS = [
    ("Data Analyst", "Northgate Retail Group", "Mar 2021 \u2013 Present", [
        "Responsible for weekly sales reporting in SQL and Excel for 42 stores.",
        "Worked on Tableau dashboards that are used by regional managers to look at stock levels and returns.",
        "Helped with A/B testing of the loyalty emails, which raised repeat purchases by 9%.",
        "Did data cleaning on supplier files using Python and pandas, cutting manual checks from 6 hours to 1 hour a week.",
    ]),
    ("Junior Analyst", "Calder Freight", "Sep 2018 \u2013 Feb 2021", [
        "Made monthly delivery performance reports for the operations team.",
        "Was involved in moving reports from spreadsheets to a PostgreSQL database.",
        "Answered data questions from finance, planning and customer service.",
    ]),
]
EDUCATION = ("BSc Mathematics", "University of Leeds", "Sep 2015 \u2013 Jun 2018")
SKILLS = "SQL, PostgreSQL, Python, pandas, Tableau, Excel, A/B testing, data visualization"

JOB = {
    "file": "/static/samples/sample-resume.docx",
    "file_name": "sample-resume.docx",
    "job_title": "Senior Data Analyst",
    "company": "",
    "job_description": (
        "We are a grocery delivery company looking for a Senior Data Analyst to join our operations team.\n\n"
        "What you will do\n"
        "- Build and maintain dashboards in Tableau or Looker that store and warehouse managers rely on\n"
        "- Write clear, efficient SQL against our Snowflake data warehouse\n"
        "- Design and analyse A/B testing for pricing and promotions\n"
        "- Work with stakeholders in finance, planning and customer service to turn questions into analysis\n"
        "- Document data definitions and mentor two junior analysts\n\n"
        "What we are looking for\n"
        "- 5+ years in data analysis, ideally in retail, logistics or e-commerce\n"
        "- Strong SQL and Python, including pandas\n"
        "- Experience with forecasting and statistics\n"
        "- Clear written communication and stakeholder management\n\n"
        "Nice to have\n"
        "- dbt or Airflow\n"
        "- Experience with supply chain data"
    ),
}


def build_docx(path: Path) -> None:
    document = Document()
    document.styles["Normal"].font.name = "Calibri"
    document.styles["Normal"].font.size = Pt(10.5)
    document.core_properties.author = "Resume Optimizer sample"
    heading = document.add_heading(NAME, 0)
    heading.runs[0].font.color.rgb = RGBColor(0x14, 0x20, 0x2B)
    document.add_paragraph(CONTACT)
    document.add_heading("Summary", 1)
    document.add_paragraph(SUMMARY)
    document.add_heading("Experience", 1)
    for title, employer, dates, bullets in JOBS:
        line = document.add_paragraph()
        line.paragraph_format.tab_stops.add_tab_stop(Pt(430), WD_TAB_ALIGNMENT.RIGHT)
        line.add_run(title).bold = True
        line.add_run(f", {employer}")
        line.add_run(f"\t{dates}").italic = True
        for text in bullets:
            bullet = document.add_paragraph(style="List Bullet")
            for number, part in enumerate(text.split("Tableau")):
                if number:
                    bullet.add_run("Tableau").bold = True
                bullet.add_run(part)
    document.add_heading("Education", 1)
    line = document.add_paragraph()
    line.add_run(EDUCATION[0]).bold = True
    line.add_run(f", {EDUCATION[1]}, {EDUCATION[2]}")
    document.add_heading("Skills", 1)
    document.add_paragraph(SKILLS)
    document.save(str(path))


def build_pdf(path: Path) -> None:
    body = ParagraphStyle("body", fontName="Times-Roman", fontSize=10.5, leading=14, spaceAfter=5)
    name = ParagraphStyle("name", body, fontName="Helvetica-Bold", fontSize=20, leading=26)
    heading = ParagraphStyle("heading", body, fontName="Helvetica-Bold", fontSize=12, leading=16, spaceBefore=10, textColor=HexColor("#1F4E5F"))
    bullet = ParagraphStyle("bullet", body, leftIndent=14, bulletIndent=2)
    story = [Paragraph(NAME, name), Paragraph(CONTACT, body), Paragraph("Summary", heading), Paragraph(SUMMARY, body)]
    story.append(Paragraph("Experience", heading))
    for title, employer, dates, bullets in JOBS:
        story.append(Paragraph(f"<b>{title}</b>, {employer}, <i>{dates}</i>", body))
        story.extend(Paragraph(text.replace("Tableau", "<b>Tableau</b>"), bullet, bulletText="\u2022") for text in bullets)
    story += [
        Paragraph("Education", heading),
        Paragraph(f"<b>{EDUCATION[0]}</b>, {EDUCATION[1]}, {EDUCATION[2]}", body),
        Paragraph("Skills", heading), Paragraph(SKILLS, body),
    ]
    SimpleDocTemplate(str(path), pagesize=LETTER, title="Sample resume", invariant=1).build(story)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    build_docx(OUT / "sample-resume.docx")
    build_pdf(OUT / "sample-resume.pdf")
    (OUT / "sample.json").write_text(json.dumps(JOB, indent=2) + "\n", encoding="utf-8")
    print("Wrote samples to", OUT)
