"""The interface in a real browser, with the model mocked and no outside network.

Needs Playwright and its Chromium (`pip install playwright`, `playwright install chromium`).
Skipped when they are missing. Set SHOTS to a folder to save screenshots at 375, 768 and 1440 px.
"""

from __future__ import annotations

import io
import json
import os
import re
from pathlib import Path

import pymupdf
import pytest
from docx import Document

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import Error, expect, sync_playwright

from src import placeholders
from src.docx_editor import DocxEditor
from tests.conftest import SAMPLES, groq_key
from tests.live import running
from tests.test_honesty import BLANK, FINE

SHOTS = os.getenv("SHOTS", "")
SIZES = {375: 780, 768: 1024, 1440: 900}
FIRST = "Produces reports and dashboards, and helps finance, planning and operations teams make sense of their numbers."


@pytest.fixture(scope="module")
def chromium():
    with sync_playwright() as play:
        try:
            browser = play.chromium.launch()
        except Error:
            pytest.skip("Chromium is not installed")
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def site():
    with running() as url:
        yield url


@pytest.fixture
def visit(chromium):
    """Opens a fresh browser profile and fails the test on any page or console error."""
    contexts, problems = [], []

    def start(url, width=1440, **options):
        origin = "/".join(url.split("/")[:3])
        context = chromium.new_context(viewport={"width": width, "height": SIZES[width]}, has_touch=width == 375, accept_downloads=True, **options)
        contexts.append(context)
        page = context.new_page()
        page.set_default_timeout(8000)
        page.on("pageerror", lambda error: problems.append(str(error)))
        page.on("console", lambda message: problems.append(message.text) if message.type == "error" and "Failed to load resource" not in message.text else None)
        page.on("request", lambda request: problems.append(f"left the site: {request.url}") if not request.url.startswith((origin, f"blob:{origin}", "data:")) else None)
        page.goto(url)
        return page

    yield start
    for context in contexts:
        context.close()
    assert not problems


def shot(page, name):
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        page.evaluate("Promise.all(document.getAnimations().map((one) => one.finished.catch(() => {})))")
        page.screenshot(path=Path(SHOTS) / f"{name}-{page.viewport_size['width']}.png", full_page=True)


def fill_sample(page):
    page.click("#sample")
    expect(page.locator("#file-name")).to_have_text("sample-resume.docx")


def open_book(page):
    fill_sample(page)
    page.click("#submit")
    expect(page.locator("#case")).to_contain_text("7 in pencil", timeout=15000)


def add_file(page, name, data):
    page.set_input_files("#file", {"name": name, "mimeType": "application/octet-stream", "buffer": data})
    expect(page.locator("#file-name")).to_have_text(name)


def docx(*lines) -> bytes:
    document = Document()
    for line in lines:
        document.add_paragraph(line[2:], style="List Bullet") if line.startswith("- ") else document.add_paragraph(line)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def row(page, text):
    return page.locator(".row", has_text=text).first


def line_is_visible(page):
    """Playwright calls a fully transparent element visible, so look at what is painted."""
    page.evaluate("Promise.all(document.getAnimations().map((one) => one.finished.catch(() => {})))")
    assert page.locator(".slab").evaluate("(node) => getComputedStyle(node).opacity + getComputedStyle(node).clipPath") == "1none"


def no_sideways_scroll(page):
    assert page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 0


# -- the main flow, at every width -----------------------------------------


@pytest.mark.parametrize("width", SIZES)
def test_main_flow(visit, site, width):
    page = visit(site, width)
    no_sideways_scroll(page)
    shot(page, "01-cover")
    fill_sample(page)
    shot(page, "02-label-filled")
    page.click("#submit")
    expect(page.locator("#case")).to_contain_text("7 in pencil", timeout=15000)
    assert page.url.endswith("#resume")
    no_sideways_scroll(page)

    if width == 375:
        expect(page.locator(".one .where")).to_contain_text("Line 1 of 7, Summary")
        shot(page, "03-one-line")
        page.click("text=Yours")
        expect(page.locator(".slab")).to_have_text("Responsible for reporting, dashboards and helping teams make sense of their numbers.")
        page.click("text=Suggested")
        expect(page.locator(".slab")).to_have_text(FIRST)
        page.click("text=Use this")
        expect(page.locator(".one .where")).to_contain_text("Line 2 of 7, Data Analyst")
        line_is_visible(page)
        page.click("text=Keep mine")
        expect(page.locator(".one .where")).to_contain_text("Line 3 of 7")
        line_is_visible(page)
        shot(page, "04-one-line-decided")
        page.click("text=Show me the page")
        expect(page.locator(".sheet")).to_be_visible()
    else:
        shot(page, "03-book")
        row(page, FIRST).get_by_role("button", name="Ink it").click()
        row(page, "Produce weekly sales").get_by_role("button", name="Rub it out").click()
    expect(page.locator("#case")).to_contain_text("5 in pencil, 1 in ink")
    shot(page, "05-book-decided")
    no_sideways_scroll(page)

    with page.expect_download() as download:
        page.locator("#case").get_by_role("button", name="Download the ink").click()
    text = DocxEditor(Path(download.value.path()).read_bytes()).extract_text()
    assert FIRST in text, "ink reaches the file"
    assert "Responsible for weekly sales reporting" in text and "Helped move reports" not in text, "pencil and rubbed-out lines do not"
    expect(page.locator("#report")).to_contain_text("with 1 line in ink. 5 pencilled lines stayed out.")

    page.click("#page-parser")
    expect(page.locator(".read-out li")).to_have_count(18)
    expect(page.locator(".title-block")).to_contain_text("our own parser")
    no_sideways_scroll(page)
    shot(page, "06-parser")

    page.click("#page-letter")
    page.click("text=Pencil a letter")
    expect(page.locator("textarea.letter")).to_have_value(re.compile("Dear Hiring Team"))
    expect(page.get_by_role("button", name="Download DOCX")).to_have_count(0)
    page.click("text=Ink this letter")
    with page.expect_download() as download:
        page.get_by_role("button", name="Download DOCX").click()
    assert "3 million" not in DocxEditor(Path(download.value.path()).read_bytes()).extract_text()
    no_sideways_scroll(page)
    shot(page, "07-letter")

    page.click("#page-interview")
    page.click("text=Pencil some questions")
    expect(page.locator(".questions > li")).to_have_count(3)
    no_sideways_scroll(page)
    shot(page, "08-interview")

    page.click("#page-versions")
    page.fill("#version-name", "Grocer, first go")
    page.click("text=Save this version")
    expect(page.locator("#page")).to_contain_text("1 in ink, 5 in pencil")
    no_sideways_scroll(page)
    shot(page, "09-versions")


@pytest.mark.parametrize("width", SIZES)
def test_waiting_and_compare_screens(visit, width):
    with running(delay="1.2") as url:
        page = visit(url, width)
        fill_sample(page)
        page.click("#add-job")
        page.fill("#job-title-2", "Reporting Analyst")
        page.fill("#job-description-2", "You need SQL, Excel and Snowflake.\nNice to have: Tableau, dbt")
        expect(page.locator("#submit")).to_have_text("Compare 2 jobs")
        page.click("#submit")
        expect(page.locator(".jobs > section")).to_have_count(2)
        expect(page.locator(".jobs")).to_contain_text("9 of 21")
        expect(page.locator("#v-compare")).to_contain_text("Missing for both")
        no_sideways_scroll(page)
        shot(page, "10-compare")
        page.get_by_role("button", name="Tailor for Senior Data Analyst").click()
        ask = page.locator(".ask")
        expect(ask).to_contain_text("Looker")
        expect(ask).to_contain_text("Build and maintain dashboards in Tableau or Looker")
        if SHOTS:
            page.wait_for_timeout(900)
            page.screenshot(path=Path(SHOTS) / f"11-waiting-{width}.png")
        ask.get_by_role("button", name="Looker is not true of me").click()
        expect(ask).to_contain_text("Snowflake")
        expect(page.locator("#case")).to_contain_text("7 in pencil", timeout=20000)
        page.click("#page-interview")
        expect(page.locator("#page")).to_contain_text("Be ready if they ask")
        expect(page.locator("#page")).to_contain_text("Looker")


# -- one behaviour each ----------------------------------------------------


def test_keyboard_only_decisions(visit, site):
    page = visit(site)
    open_book(page)
    page.evaluate("Promise.all(document.getAnimations().map((one) => one.finished))")
    row(page, FIRST).get_by_role("button", name="Ink it").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#case")).to_contain_text("6 in pencil, 1 in ink")
    assert page.evaluate("document.activeElement.textContent") == "Undo"
    assert page.evaluate("document.getAnimations().length") == 0, "keyboard decisions do not animate"
    page.keyboard.press("Enter")
    expect(page.locator("#case")).to_contain_text("7 in pencil, 0 in ink")
    page.keyboard.press("r")
    expect(page.locator("#case")).to_contain_text("6 in pencil, 0 in ink")
    page.locator("#case").get_by_role("button", name="Rub out all pencil").click()
    expect(page.locator("#case")).to_contain_text("0 in pencil, 0 in ink")
    page.locator("#case").get_by_role("button", name="Download the ink").click()
    expect(page.locator("#report")).to_contain_text("Nothing is in ink yet")


def test_reasons_sources_and_refusals_are_shown(visit, site):
    page = visit(site)
    open_book(page)
    note = row(page, "Answered data questions from finance").locator(".note")
    expect(note).to_contain_text("The job says: Work with stakeholders in finance, planning and customer service to turn questions into analysis")
    expect(note).to_contain_text("From the job: stakeholders")
    refused = page.locator("section", has=page.get_by_role("heading", name="Rubbed out before you saw it"))
    expect(refused).to_contain_text("These 5 failed")
    expect(refused).to_contain_text("Nothing in your line says \u201cpromotions\u201d")
    expect(page.get_by_text(re.compile("accept all", re.I))).to_have_count(0)


def test_strengthen_a_line(visit, site):
    page = visit(site)
    open_book(page)
    page.locator(".row", has_text="Made monthly delivery performance reports").first.get_by_role("button", name="Strengthen it").click()
    form = page.locator(".li.write")
    first = form.get_by_label("How many people used this, and how often?")
    expect(first).to_be_focused()
    form.get_by_role("button", name="Rewrite my line").click()
    expect(form).to_contain_text("Answer at least one")
    first.fill("Not sure, maybe 40?")
    form.get_by_role("button", name="Rewrite my line").click()
    expect(form).to_contain_text("something you are sure of")
    first.fill("About 12 planners used it every month.")
    form.get_by_role("button", name="Rewrite my line").click()
    changed = row(page, "about 12 planners used it every month")
    expect(changed.locator(".pcl")).to_be_visible()
    expect(changed.locator(".note")).to_contain_text("From your answers: about, 12, planners")
    expect(page.locator("#case")).to_contain_text("8 in pencil")
    changed.get_by_role("button", name="Ink it").click()
    expect(page.locator("#case")).to_contain_text("7 in pencil, 1 in ink")


def test_true_of_me_writes_a_line_into_the_file(visit, site):
    page = visit(site)
    open_book(page)
    page.get_by_role("button", name="True of me: dbt").click()
    form = page.locator(".words .write")
    form.locator("textarea").fill("Wrote dbt models for the returns data.")
    form.get_by_label("Put it after").select_option("Did data cleaning on supplier files using Python and pandas, cutting manual checks from 6 hours to 1 hour a week.")
    form.get_by_role("button", name="Write it in").click()
    expect(page.locator("[data-added]")).to_contain_text("Wrote dbt models")
    page.get_by_role("button", name="Not me: Looker").click()
    expect(page.locator("[data-term=Looker]")).to_contain_text("Be ready if they ask")
    with page.expect_download() as download:
        page.locator("#case").get_by_role("button", name="Download the ink").click()
    lines = DocxEditor(Path(download.value.path()).read_bytes()).extract_text().split("\n")
    at = lines.index("\u2022 Wrote dbt models for the returns data.")
    assert "Did data cleaning" in lines[at - 1] and "Junior Analyst" in lines[at + 1]


def test_blanks_stop_the_download_until_they_are_fixed(visit, site):
    page = visit(site)
    add_file(page, "blank.docx", docx(
        "Sam Okafor", "sam@example.com", "Experience", "Analyst, Northgate, Mar 2021 \u2013 Present",
        "- Cut waste by X% across N+ stores", "- Kept records for the warehouse team and answered questions.", "- Wrote weekly notes for the planning team.",
    ))
    page.fill("#job-title", "Analyst")
    page.fill("#job-description", "We need SQL, Python and Excel.")
    page.click("#submit")
    case = page.locator("#case")
    expect(case).to_contain_text("1 line with a blank to fill", timeout=15000)
    page.get_by_role("button", name="Plain DOCX").click()
    report = page.locator("#report")
    expect(report).to_contain_text("Fill in or take out 1 blank line")
    report.get_by_role("button", name="Go to the line").click()
    broken = row(page, "Cut waste by")
    expect(broken.locator(".txt .blank")).to_have_count(2)
    broken.get_by_role("button", name="Fix this line").click()
    page.locator(".li.write textarea").fill("Cut waste across [number] stores")
    page.get_by_role("button", name="Save my line").click()
    expect(case).to_contain_text("1 line with a blank to fill")
    page.locator(".row", has_text="Cut waste across").first.get_by_role("button", name="Change it").click()
    page.locator(".li.write textarea").fill("Cut waste across the stores")
    page.get_by_role("button", name="Save my line").click()
    expect(case).not_to_contain_text("blank")
    with page.expect_download() as download:
        case.get_by_role("button", name="Download the ink").click()
    assert "Cut waste across the stores" in DocxEditor(Path(download.value.path()).read_bytes()).extract_text()


def test_blank_patterns_match_the_server(visit, site):
    page = visit(site)
    sent = json.loads(page.locator("#data").text_content())["blanks"]
    assert [tuple(pattern) for pattern in sent] == placeholders.PATTERNS
    found = page.evaluate("async (texts) => { const m = await import('/static/js/model.js'); return texts.map((t) => m.blanksIn(t).length > 0); }", BLANK + FINE)
    assert found == [True] * len(BLANK) + [False] * len(FINE)


def test_parser_page_marks_mixed_columns_and_lost_contacts(visit, site):
    document = pymupdf.open()
    sheet = document.new_page()
    sheet.insert_text((60, 60), "Sam Okafor")
    sheet.insert_text((60, 80), "Email me")
    sheet.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(60, 70, 110, 84), "uri": "mailto:sam@example.com"})
    for n in range(8):
        sheet.insert_text((60, 120 + 20 * n), f"Left column sentence number {n} here")
        sheet.insert_text((330, 120 + 20 * n), f"Right column sentence number {n} here")
    for width in SIZES:
        page = visit(site, width)
        add_file(page, "columns.pdf", document.tobytes())
        page.fill("#job-title", "Analyst")
        page.fill("#job-description", "We need SQL, Python and Excel.")
        page.click("#submit")
        page.click("#page-parser")
        expect(page.locator(".contacts")).to_contain_text("Email: lost")
        expect(page.locator(".findings")).to_contain_text("Lost: two columns were mixed together")
        page.get_by_role("button", name="Show the lines for: Two columns were mixed together").click()
        assert page.locator(".read-out button[aria-pressed=true]").count() >= 8
        if width != 375:
            image = page.locator(".view img")
            expect(image).to_be_visible()
            assert image.evaluate("(node) => node.naturalWidth") > 500
            assert page.locator(".view .box.bad:visible").count() >= 8
        no_sideways_scroll(page)
        shot(page, "12-parser-problems")


def test_versions_reopen_rename_and_start_another_job(visit, site):
    page = visit(site)
    open_book(page)
    row(page, FIRST).get_by_role("button", name="Ink it").click()
    page.click("#page-versions")
    page.fill("#version-name", "Grocer")
    page.click("text=Save this version")
    expect(page.get_by_role("button", name="Open Grocer")).to_be_focused()
    page.fill("#version-name", "grocer")
    page.click("text=Save this version")
    expect(page.locator("#version-error")).to_contain_text("already have a version")
    page.get_by_role("button", name="Rename Grocer").click()
    page.get_by_label("New name for Grocer").fill("Grocer final")
    page.keyboard.press("Enter")
    expect(page.locator("#page")).to_contain_text("Grocer final")

    page.goto(site)
    expect(page.locator("#saved")).to_contain_text("Grocer final")
    page.get_by_role("button", name="Open Grocer final").click()
    expect(page.locator("#case")).to_contain_text("6 in pencil, 1 in ink")
    page.click("#page-versions")
    page.get_by_role("button", name="Use it for another job").click()
    expect(page.locator("#file-name")).to_have_text("sample-resume (edited).docx")
    expect(page.locator("#file-notes")).to_contain_text("with 1 inked line")
    assert page.input_value("#job-title") == ""
    page.fill("#job-title", "Reporting Analyst")
    page.fill("#job-description", "You need SQL, Excel and Snowflake.")
    page.click("#submit")
    expect(page.locator("#v-book")).to_contain_text(FIRST)
    expect(page.locator("#book-title")).to_have_text("Reporting Analyst")


def test_pick_up_where_you_left_off_and_delete(visit, site):
    page = visit(site)
    open_book(page)
    row(page, FIRST).get_by_role("button", name="Ink it").click()
    page.reload()
    expect(page.locator("#case")).to_contain_text("6 in pencil, 1 in ink")
    page.goto(site)
    last = page.locator("#resume-last")
    expect(last).to_contain_text("1 in ink, 6 in pencil")
    if SHOTS:
        shot(page, "13-shelf")
    last.get_by_role("button", name="Carry on").click()
    expect(page.locator("#case")).to_contain_text("6 in pencil, 1 in ink")
    page.go_back()
    last.get_by_role("button", name=re.compile("^Delete")).click()
    expect(page.locator("#shelf")).to_be_hidden()
    page.reload()
    expect(page.locator("#shelf")).to_be_hidden()


def test_a_busy_service_still_shows_what_code_did_and_takes_your_own_key(visit):
    stages = "scoreoutput,gapoutput,suggestionoutput"
    for width in SIZES:
        with running(busy=stages) as url:
            page = visit(url, width)
            fill_sample(page)
            page.click("#submit")
            band = page.locator(".band")
            expect(band).to_contain_text("The shared limit is reached", timeout=20000)
            expect(page.locator(".sheet")).to_contain_text("89 / 100")
            expect(page.locator("section.unused, .words")).to_contain_text("Snowflake")
            no_sideways_scroll(page)
            shot(page, "14-shared-limit")
            band.get_by_label("Your Groq API key").fill("nonsense")
            band.get_by_role("button", name="Use this key").click()
            expect(band).to_contain_text("does not look like a Groq key")
            band.get_by_label("Your Groq API key").fill(groq_key("m"))
            band.get_by_role("button", name="Use this key").click()
            expect(page.locator("#case")).to_contain_text("7 in pencil", timeout=15000)
            expect(band).to_be_hidden()


def test_a_failed_step_can_be_tried_again(visit):
    with running(fail="scoreoutput") as url:
        page = visit(url)
        open_book(page)
        band = page.locator(".band")
        expect(band).to_contain_text("Score the match", timeout=30000)
        expect(page.locator("#v-book")).to_contain_text("Couldn\u2019t score this")
        os.environ["MOCK_FAIL"] = ""
        band.get_by_role("button", name="Try again: Score the match").click()
        expect(band).to_be_hidden(timeout=15000)
        expect(page.locator(".wk")).to_contain_text("68 / 100")


def test_student_mode(visit, site):
    page = visit(site)
    add_file(page, "student.docx", docx(
        "Priya Shah", "priya@example.com", "Education", "BSc Computer Science, Leeds, Sep 2024 \u2013 Jun 2027", "Projects",
        "- Wrote a search page in Python for a class project with 3 students.", "- Tested it with 12 classmates and fixed what they reported.", "Skills", "Python, SQL",
    ))
    expect(page.locator("#file-notes")).to_contain_text("start of a career")
    page.check("#student")
    page.fill("#job-title", "Graduate Developer")
    page.fill("#job-description", "We need SQL, Python and Git.")
    page.click("#submit")
    expect(page.locator("#book-sub")).to_contain_text("early career")
    expect(page.locator("#v-book")).to_contain_text("name two to four modules")
    expect(page.locator(".sheet")).not_to_contain_text("No standard heading found for Experience")


def test_a_title_from_a_link(visit, site):
    page = visit(site + "/?job_title=Data%20Analyst%22%3E%26%20more")
    assert page.input_value("#job-title") == ""
    page.goto(site + "/?job_title=Data%20%22Analyst%22%20%26%20more&job_description=hidden")
    assert page.input_value("#job-title") == 'Data "Analyst" & more'
    expect(page.locator("#prefill-note")).to_contain_text("came from the link")
    assert "job_title" not in page.url and page.input_value("#job-description") == ""
    expect(page.locator("#v-cover")).to_be_visible()


@pytest.mark.parametrize("width", SIZES)
def test_keys_page_with_and_without_donations(visit, site, width):
    page = visit(site + "/keys", width)
    expect(page.locator("#donate-form")).to_have_count(0)
    no_sideways_scroll(page)
    shot(page, "15-keys")
    page.fill("#own-key input", groq_key("m"))
    page.get_by_role("button", name="Use this key").click()
    expect(page.locator("#own-key")).to_contain_text("ending in Zz9m")
    page.get_by_role("button", name="Forget my key").click()
    expect(page.locator("#own-key input")).to_be_visible()

    with running(donations_enabled=True) as url:
        page = visit(url + "/keys", width)
        page.fill("#key", groq_key("d"))
        page.click("#donate-submit")
        expect(page.locator("#donate-error")).to_contain_text("Tick the box")
        page.check("#consent")
        page.click("#donate-submit")
        expect(page.locator("#token")).to_contain_text("remove_")
        no_sideways_scroll(page)
        shot(page, "16-keys-lent")
        token = page.locator("#token").text_content()
        page.fill("#removal-token", token)
        page.get_by_role("button", name="Return this key").click()
        expect(page.locator("#remove-result")).to_contain_text("is deleted")


def test_reduced_motion_runs_no_animation(visit, site):
    page = visit(site, reduced_motion="reduce")
    fill_sample(page)
    page.evaluate("() => { window.seen = 0; const old = Element.prototype.animate; Element.prototype.animate = function (...a) { window.seen++; return old.apply(this, a); }; }")
    page.click("#submit")
    expect(page.locator("#lid")).to_be_hidden()
    expect(page.locator("#case")).to_contain_text("7 in pencil", timeout=15000)
    row(page, FIRST).get_by_role("button", name="Ink it").click()
    row(page, "Produce weekly").get_by_role("button", name="Rub it out").click()
    expect(page.locator("#case")).to_contain_text("5 in pencil, 1 in ink")
    assert page.evaluate("window.seen") == 0


def test_controls_have_names_and_room_to_tap(visit, site):
    page = visit(site, 375)
    open_book(page)
    page.click("text=Show me the page")
    for name in ("resume", "parser", "letter", "interview", "versions"):
        page.click(f"#page-{name}")
        expect(page.locator(f"#page-{name}")).to_have_attribute("aria-current", "page")
        small = page.evaluate("""() => [...document.querySelectorAll('main button, main a, main input, main select, main textarea')]
          .filter((node) => node.offsetParent && !node.classList.contains('sr-only'))
          .map((node) => [node.getBoundingClientRect(), (node.textContent || node.getAttribute('aria-label') || node.labels?.[0]?.textContent || '').trim()])
          .filter(([box, label]) => box.height < 24 || box.width < 22 || !label).map(([box, label]) => `${label || 'no name'} ${box.width}x${box.height}`)""")
        assert small == [], name
        ids = page.evaluate("[...document.querySelectorAll('[id]')].map((node) => node.id)")
        assert len(ids) == len(set(ids)), "ids are unique"
