"""The guard, placeholders, provenance, job quotes and strengthening a line."""

from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess

import httpx
import pytest

from src import guard, placeholders, stages, wording
from tests.conftest import groq_key
from tests.mock_groq import ANSWERS

EMAILS = "Helped with A/B testing of the loyalty emails, which raised repeat purchases by 9%."
RESUME = "\n".join([
    "Sam Okafor", "sam@example.com", "Summary",
    "Analyst who helps finance and planning teams read their numbers.",
    "Experience", "Analyst, Northgate, Mar 2021 \u2013 Present",
    f"\u2022 {EMAILS}",
    "\u2022 Worked on Tableau dashboards for regional managers.",
    "\u2022 Responsible for weekly sales reporting for 42 stores.",
    "\u2022 Cut about 40 late orders a month to under 10.",
    "\u2022 Volunteer tutor for a class of 12 pupils.",
    "\u2022 Did not use overtime to finish the audit.",
    "\u2022 Cleaned supplier files with Python.",
    "Skills", "SQL, Python, Tableau",
])


def problem(original, replacement, answers=""):
    return guard.check_suggestion(original, replacement, RESUME, answers).problem


# -- meaning and scope -----------------------------------------------------


@pytest.mark.parametrize("original,replacement", [
    (EMAILS, "Helped with A/B testing of loyalty emails that raised repeat purchases by 9%."),
    (EMAILS, "Assisted with A/B testing of loyalty emails, which increased repeat purchases by 9%."),
    ("Worked on Tableau dashboards for regional managers.", "Worked on dashboards in Tableau that regional managers use."),
    ("Responsible for weekly sales reporting for 42 stores.", "Produce weekly sales reports for 42 stores."),
    ("Cut about 40 late orders a month to under 10.", "Reduced late orders from about 40 a month to under 10."),
    ("Volunteer tutor for a class of 12 pupils.", "Volunteered as a tutor for a class of 12 pupils."),
])
def test_same_claim_in_better_words_is_kept(original, replacement):
    verdict = guard.check_suggestion(original, replacement, RESUME)
    assert verdict.exact and not verdict.problem, verdict


@pytest.mark.parametrize("original,replacement,expected", [
    # The designer's case: emails are not promotions.
    (EMAILS, "Helped with A/B testing of loyalty promotions by email, which raised repeat purchases by 9%.", "changes the meaning"),
    (EMAILS, "Helped with A/B testing of all loyalty campaigns, which raised repeat purchases by 9%.", "changes the meaning"),
    (EMAILS, "Ran A/B testing of the loyalty emails, which raised repeat purchases by 9%.", "drops a limit"),
    (EMAILS, "Helped with A/B testing of the loyalty emails, which raised repeat revenue by 9%.", "changes the meaning"),
    (EMAILS, "Helped with A/B testing of the loyalty emails, which raised repeat purchases to 9%.", "changes what a figure means"),
    (EMAILS, "Helped with A/B testing of the loyalty emails, which raised repeat purchases by over 9%.", "changes what a figure means"),
    ("Worked on Tableau dashboards for regional managers.", "Built Tableau dashboards for regional managers.", "drops a limit"),
    ("Worked on Tableau dashboards for regional managers.", "Worked on Tableau dashboards for senior managers.", "adds a credential"),
    ("Worked on Tableau dashboards for regional managers.", "Worked on Tableau dashboards for every regional manager.", "changes the meaning"),
    ("Worked on Tableau dashboards for regional managers.", "Worked on Tableau dashboards and SQL for regional managers.", "adds a skill"),
    ("Responsible for weekly sales reporting for 42 stores.", "Automated weekly sales reporting for 42 stores.", "changes the meaning"),
    ("Responsible for weekly sales reporting for 42 stores.", "Designed weekly sales reports for 42 stores.", "changes the meaning"),
    ("Responsible for weekly sales reporting for 42 stores.", "Produce weekly sales reports for 42+ stores.", "changes what a figure means"),
    ("Cut about 40 late orders a month to under 10.", "Cut 40 late orders a month to under 10.", "changes what a figure means"),
    ("Volunteer tutor for a class of 12 pupils.", "Tutor for a class of 12 pupils.", "drops a limit"),
    ("Did not use overtime to finish the audit.", "Used overtime to finish the audit.", "changes the meaning"),
    ("Analyst, Northgate, Mar 2021 \u2013 Present", "Data Analyst, Northgate, Mar 2021 \u2013 Present", "edits a fixed fact"),
    ("sam@example.com", "sam.okafor@example.com", "edits a fixed fact"),
])
def test_overstatement_is_refused(original, replacement, expected):
    assert problem(original, replacement) == expected


def test_a_skill_from_another_job_only_fits_the_summary():
    assert problem("Worked on Tableau dashboards for regional managers.", "Worked on Tableau and Python dashboards for regional managers.") == "adds a skill"
    assert not problem(
        "Analyst who helps finance and planning teams read their numbers.",
        "Analyst who helps finance and planning teams read their numbers with Python and Tableau.",
    )


def test_every_refusal_has_words_a_person_can_read(client, body):
    result = client.post("/api/stage/suggestions", json=body).get_json()
    assert [row["title"] for row in result["rejected"]] == [
        "It added a skill", "It changed the meaning", "It added a number", "It dropped a limit you wrote", "It quoted a line you don\u2019t have",
    ]
    assert result["rejected"][0]["detail"] == "Looker is not in your resume."
    assert "promotions" in result["rejected"][1]["detail"]
    assert set(guard.TITLES) >= {"changes the meaning", "drops a limit"}


# -- where words came from -------------------------------------------------


def test_origins_line_up_with_the_words():
    text = "Answered data questions from stakeholders in finance and compile reports for 40 managers"
    found = dict(zip(text.split(), wording.origins(
        text, "Answered data questions from finance", "Answered data questions from finance\nweekly reporting",
        "Work with stakeholders", "About 40 managers",
    )))
    assert found == {
        "Answered": "same", "data": "same", "questions": "same", "from": "same", "finance": "same", "stakeholders": "job",
        "in": "grammar", "and": "grammar", "compile": "grammar", "reports": "resume", "for": "grammar", "40": "answer", "managers": "answer",
    }


def test_suggestions_carry_origins_and_an_exact_job_quote(client, body):
    rows = client.post("/api/stage/suggestions", json=body).get_json()["suggestions"]
    for row in rows:
        assert len(row["origins"]) == len(row["replacement"].split())
        assert row["job_quote"] == "" or row["job_quote"] in body["job_description"]
    testing = next(row for row in rows if "A/B" in row["original"])
    assert testing["job_quote"] == "Design and analyse A/B testing for pricing and promotions"
    people = next(row for row in rows if "stakeholders" in row["replacement"])
    assert people["origins"][people["replacement"].split().index("stakeholders")] == "job"


def test_no_job_quote_when_nothing_clearly_matches():
    quotes = wording.JobQuotes("We bake bread every morning.\nYou like early starts and flour.")
    assert quotes.find("Wrote payroll software in Java for a bank") == ""


# -- placeholders ----------------------------------------------------------

BLANK = [
    "Cut costs by X%", "Cut costs by XX %", "Cut costs by x%", "Grew sales by X-Y%", "Served N+ users", "Saved $X a year", "Saved \u00a3XXk a year",
    "Trained XX staff", "Helped N customers", "Reached X users", "Saved ___ hours", "Budget: TBD", "Saved ?? hours", "Saved [X] hours",
    "Dear [Hiring Manager Name],", "Joined <company>", "Used {tool name here} [insert metric]", "Worked at XYZ Corp", "Saved #% of time", "Lorem ipsum dolor",
]
FINE = [
    "Fixed N+1 queries", "Wrote C++ and C#", "Analyst [Remote]", "Moved from OS X to Linux", "Ran ads for Twitter/X users", "Grew sales 5x",
    "Grew 10% to 12%", "Won the X Prize", "Shipped iPhone X support", "Elena <elena@example.com>", "Read snake_case and __init__ files", "Cut 9%",
    "Did it work? Yes", "Sold XXL shirts", "Team of 5+ people", "Paid $20k", "\u2022 Built a TODO app", "Plan B+", "Section [2]", "______________________",
]


@pytest.mark.parametrize("text", BLANK)
def test_blanks_are_found(text):
    assert placeholders.find(text), text


@pytest.mark.parametrize("text", FINE)
def test_real_text_is_not_a_blank(text):
    assert placeholders.find(text) == [], text


def test_blanks_report_the_line_and_do_not_repeat():
    found = placeholders.find("Fine line\nSaved [X%] for N+ users")
    assert [row["text"] for row in found] == ["X%", "N+"] or [row["text"] for row in found] == ["[X%]", "N+"]
    assert {row["line"] for row in found} == {"Saved [X%] for N+ users"}


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed; the browser test covers this")
def test_the_browser_agrees_with_the_server():
    script = (
        "const [patterns, texts] = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
        "console.log(JSON.stringify(texts.map(t => patterns.some(([s, f]) => new RegExp(s, f).test(t)))))"
    )
    out = subprocess.run(["node", "-e", script], input=json.dumps([placeholders.PATTERNS, BLANK + FINE]), capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == [True] * len(BLANK) + [False] * len(FINE)


@pytest.mark.parametrize("payload", [
    {"kind": "resume", "text": "Elena Marsh\n\u2022 Cut waste by X% across N+ stores"},
    {"kind": "cover-letter", "text": "Dear [Hiring Manager],\n\nI would like this job."},
])
@pytest.mark.parametrize("kind", ["docx", "pdf"])
def test_exports_refuse_blanks(client, payload, kind):
    response = client.post("/api/export", json={**payload, "format": kind})
    error = response.get_json()["error"]
    assert response.status_code == 422 and error["code"] == "blanks_left" and error["blanks"][0]["line"]


# -- strengthening a line --------------------------------------------------

LINE = "Worked on Tableau dashboards that are used by regional managers to look at stock levels and returns."


def ask(client, body, **extra):
    return client.post("/api/stage/questions", json={**body, "line": LINE, **extra})


def stronger(client, body, answers, **extra):
    return client.post("/api/stage/strengthen", json={**body, "line": LINE, "answers": answers, **extra})


def reply_with(network, content):
    network.rules.append(lambda *_: httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(content)}}]}))


def test_questions_are_short_open_and_not_leading(client, body):
    result = ask(client, body).get_json()
    assert result["written_by"] == "model" and 1 <= len(result["questions"]) <= 3
    assert not any("30%" in row["question"] for row in result["questions"]), "a question must not suggest a number"
    assert len({row["about"] for row in result["questions"]}) == len(result["questions"])


def test_questions_do_not_need_a_model(client, network, body):
    network.fail(500)
    result = ask(client, body).get_json()
    assert result["written_by"] == "code" and 1 <= len(result["questions"]) <= 3
    assert "scale" in {row["about"] for row in result["questions"]}


def test_a_line_is_rewritten_only_from_the_answers(client, network, body):
    result = stronger(client, body, ["About 40 managers use them every week."]).get_json()
    assert result["original"] == LINE and result["refused"] is None
    assert "about 40 managers" in result["replacement"] and "30%" not in result["replacement"] and "Led" not in result["replacement"]
    assert "answer" in result["origins"] and len(result["origins"]) == len(result["replacement"].split())
    sent = network.payloads[-1]["messages"][-1]["content"]
    assert "About 40 managers use them every week." in sent


@pytest.mark.parametrize("rewrite,title", [
    ("Worked on Tableau dashboards that 40 regional managers use to look at stock levels and returns.", "It changed what a number means"),
    ("Worked on Tableau dashboards that about 400 regional managers use to look at stock levels and returns.", "It added a number"),
    ("Worked on Tableau and Looker dashboards that about 40 regional managers use to look at stock levels.", "It added a skill"),
    ("Built Tableau dashboards that about 40 regional managers use to look at stock levels and returns.", "It dropped a limit you wrote"),
    ("Worked on Tableau dashboards that about 40 regional managers use to improve stock levels and returns.", "It changed the meaning"),
])
def test_a_rewrite_that_goes_past_the_answers_is_refused(client, network, body, rewrite, title):
    reply_with(network, {"rewrites": [rewrite]})
    result = stronger(client, body, ["About 40 managers."]).get_json()
    assert result["replacement"] == "" and result["refused"]["title"] == title


def test_the_person_can_claim_the_work_themselves(client, network, body):
    built = "Built Tableau dashboards that regional managers use to look at stock levels and returns."
    reply_with(network, {"rewrites": [built]})
    assert stronger(client, body, ["I built all of them on my own."]).get_json()["replacement"] == built


def test_guesses_and_denials_are_not_sources(client, network, body):
    assert stages.usable_answers(["Not sure, maybe 40?", "I didn't use Python.", "", "No, about 12 people."]) == "about 12 people."
    refused = stronger(client, body, ["maybe 40", "I don't know", ""])
    assert refused.status_code == 400 and refused.get_json()["error"]["code"] == "no_answers" and not network.calls


def test_the_line_must_be_in_the_resume(client, network, body):
    for path in ("questions", "strengthen"):
        response = client.post(f"/api/stage/{path}", json={**body, "line": "Ran the company", "answers": ["About 40 people."]})
        assert response.get_json()["error"]["code"] == "unknown_line"
    assert not network.calls


def test_strengthening_uses_a_session_key(client, network, body):
    mine = groq_key("m")
    assert client.post("/api/stage/questions", json={**body, "line": LINE}, headers={"X-Groq-Key": mine}).status_code == 200
    network.fail(401, key=mine)
    rejected = client.post("/api/stage/questions", json={**body, "line": LINE}, headers={"X-Groq-Key": mine})
    assert rejected.get_json()["error"]["code"] == "session_key_rejected", "a bad key is reported, not hidden by the fallback"


# -- what the person ruled out ---------------------------------------------


def test_terms_ruled_out_reach_the_letter_and_interview_prompts(client, network, body):
    for stage in ("cover-letter", "interview"):
        assert client.post(f"/api/stage/{stage}", json={**body, "not_known": ["Looker", "dbt", 5, " "]}).status_code == 200
        assert "have not used or done: Looker, dbt. Never imply otherwise." in network.payloads[-1]["messages"][-1]["content"]


def test_interview_points_with_blanks_are_dropped(client, network, body):
    answer = copy.deepcopy(ANSWERS["interviewoutput"])
    answer["questions"][0]["talking_points"] = ["You cut waste by X%.", "Regional managers use your dashboards."]
    reply_with(network, answer)
    points = client.post("/api/stage/interview", json=body).get_json()["questions"][0]["talking_points"]
    assert points == ["Regional managers use your dashboards."]


def test_patterns_avoid_syntax_only_python_has():
    for source, flags in placeholders.PATTERNS:
        assert not re.search(r"\(\?P|\(\?[aiLmsux]+[):]|\\Z|\\A", source) and set(flags) <= {"i"}
