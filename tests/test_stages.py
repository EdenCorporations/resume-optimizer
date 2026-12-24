"""Stage endpoints, honesty checks and deterministic scoring."""

from __future__ import annotations

import logging
from dataclasses import replace

import httpx
import pytest

from app import create_app
from src import ats, guard, keywords, research
from src.ratelimit import LIMITS
from tests.conftest import OWNER, groq_key


def post(client, stage, body, **extra):
    return client.post(f"/api/stage/{stage}", json={**body, **extra})


# -- endpoints -------------------------------------------------------------


def test_ats_stage_is_deterministic_and_uses_no_model(client, network, body):
    first, second = post(client, "ats", body).get_json(), post(client, "ats", body).get_json()
    assert first == second and not network.calls
    assert {check["name"] for check in first["checks"]} == {
        "Section headings", "Contact details", "Dates", "Length", "Layout", "Measurable results",
    }
    assert "SQL" in [row["term"] for row in first["keywords"]["matched"]]
    assert "Snowflake" in [row["term"] for row in first["keywords"]["missing"]]


def test_score_stage_returns_reasons_and_only_real_quotes(client, body):
    result = post(client, "score", body).get_json()["dimensions"]
    assert result["skills"]["score"] == 68 and result["skills"]["reason"]
    assert result["skills"]["evidence"] == ["Responsible for weekly sales reporting in SQL and Excel for 42 stores"]


def test_failed_scoring_is_an_error_not_a_number(client, network, body):
    network.rules.append(lambda *_: httpx.Response(200, json={"choices": [{"message": {"content": "I would say 50"}}]}))
    response = post(client, "score", body)
    assert response.status_code == 502
    assert response.get_json() == {"error": {"code": "unavailable", "message": "The model did not return a usable answer.", "retry_after": None}}


@pytest.mark.parametrize("value", [-1, 101, "high", None])
def test_out_of_range_scores_are_rejected(client, network, body, value):
    from tests.mock_groq import ANSWERS
    import copy, json

    broken = copy.deepcopy(ANSWERS["scoreoutput"])
    broken["impact"]["score"] = value
    network.rules.append(lambda *_: httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(broken)}}]}))
    assert post(client, "score", body).status_code == 502


def test_gaps_stage_drops_strengths_without_evidence(client, body):
    result = post(client, "gaps", body).get_json()
    assert [row["point"] for row in result["strengths"]] == [
        "Direct retail and logistics background", "Has run A/B tests with a measured outcome",
    ]
    assert len(result["gaps"]) == 3


def test_suggestions_must_come_from_the_resume(client, body, resume_text):
    result = post(client, "suggestions", body).get_json()
    assert len(result["suggestions"]) == 7 and len(result["rejected"]) == 5
    for row in result["suggestions"]:
        assert row["original"] in resume_text
        assert "Snowflake" not in row["replacement"] and "120" not in row["replacement"]


def test_cover_letter_loses_invented_figures(client, body, network):
    result = post(client, "cover-letter", body, tone="warm", company="Acme").get_json()
    assert "3 million" not in result["body"] and result["removed"] == 1
    assert "6 hours to 1 hour" in result["body"] and result["body"].startswith("Dear Hiring Team,")
    assert "Kind regards,\nElena Marsh" in result["body"], "line breaks inside a paragraph survive"
    assert result["check"] == ["Snowflake"]
    assert "Warm" in network.payloads[-1]["messages"][0]["content"]
    assert post(client, "cover-letter", body, tone="sarcastic").status_code == 400


def test_interview_drops_unsupported_talking_points(client, body):
    questions = post(client, "interview", body).get_json()["questions"]
    assert len(questions) == 3
    assert not any("80%" in point for row in questions for point in row["talking_points"])


@pytest.mark.parametrize("change", [
    {"resume_text": ""}, {"resume_text": "too short"}, {"job_title": ""}, {"job_description": " "}, {"job_title": ["x"]},
    {"job_description": "x" * 15_001}, {"resume_text": "x" * 30_001}, {"job_title": "x" * 151},
])
def test_stage_input_validation(client, network, body, change):
    assert post(client, "score", {**body, **change}).status_code == 400
    assert not network.calls


def test_non_json_bodies(client):
    assert client.post("/api/stage/ats", data="nope").status_code == 400
    assert client.post("/api/stage/ats", json=[1]).status_code == 400
    assert client.post("/api/stage/ats", data=b"{" + b" " * 500_000, content_type="application/json").status_code == 413


def test_busy_pool_tells_the_browser_when_to_retry(client, network, body):
    network.fail(429, headers={"retry-after": "40"})
    response = post(client, "gaps", body)
    assert response.status_code == 503
    assert response.get_json()["error"]["code"] == "busy" and 30 <= int(response.headers["Retry-After"]) <= 40


def test_session_key_header(client, network, body):
    mine = groq_key("m")
    assert client.post("/api/stage/score", json=body, headers={"X-Groq-Key": mine}).status_code == 200
    assert network.calls == [(mine, "openai/gpt-oss-120b")]
    bad = client.post("/api/stage/score", json=body, headers={"X-Groq-Key": "nonsense"})
    assert bad.get_json()["error"]["code"] == "session_key_rejected" and len(network.calls) == 1


def test_analysis_is_rate_limited(client, body, monkeypatch):
    # Hold the clock still: a run that crosses into the next ten-minute window would get fresh allowance.
    limiter = client.application.extensions["resume_optimizer"].limiter
    monkeypatch.setattr(limiter, "_clock", lambda: 1_000_000.0)
    monkeypatch.setitem(LIMITS, "count", (5, 600))
    codes = [post(client, "ats", body).status_code for _ in range(6)]
    assert codes.count(200) == 5 and codes[-1] == 429
    assert post(client, "suggestions", body).status_code == 200, "marks counted by code do not use up the model's allowance"
    limited = post(client, "ats", body).get_json()["error"]
    assert limited["code"] == "rate_limited" and limited["retry_after"] > 0


def test_resume_text_is_never_logged(client, network, body, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    for stage in ("ats", "score", "gaps", "suggestions", "cover-letter", "interview"):
        post(client, stage, body)
    monkeypatch.setattr("src.ats.run", lambda *a, **k: (_ for _ in ()).throw(ValueError(body["resume_text"])))
    response = post(client, "ats", body)
    assert response.status_code == 500 and "Elena" not in response.get_data(as_text=True)
    for private in ("Elena", "elena.marsh", "Northgate", "grocery"):
        assert private not in caplog.text


def test_headers_and_removed_endpoints(client):
    page = client.get("/")
    assert "script-src" not in page.headers["Content-Security-Policy"] and "default-src 'self'" in page.headers["Content-Security-Policy"]
    assert page.headers["X-Content-Type-Options"] == "nosniff"
    assert client.get("/api/pool/health").headers["Cache-Control"] == "no-store"
    for old in ("/api/llm-status", "/api/proxy-download", "/analyze", "/download/x.pdf"):
        assert client.get(old).status_code == 404


def test_attribution_is_kept(client):
    page = client.get("/").get_data(as_text=True)
    assert "Fredrick Xavier" in page and "linkedin.com/in/fredrickxavier" in page and "EdenCORP" in page


# -- research --------------------------------------------------------------


def test_research_uses_brave_and_cleans_results(settings, monkeypatch):
    def reply(request):
        assert request.headers["x-subscription-token"] == "brave"
        return httpx.Response(200, json={"web": {"results": [
            {"title": "About <b>Acme</b>", "url": "https://acme.test/about", "description": "We   deliver"},
            {"title": "Bad", "url": "javascript:alert(1)", "description": "x"},
        ]}})

    http = httpx.Client(transport=httpx.MockTransport(reply))
    result = research.run("Analyst", "Acme", replace(settings, brave_api_key="brave"), http)
    assert result["findings"] == [{"topic": "company", "title": "About Acme", "url": "https://acme.test/about", "snippet": "We deliver"}]


def test_research_failure_is_empty_not_an_error(client, monkeypatch):
    monkeypatch.setattr(research, "_duckduckgo", lambda *a: (_ for _ in ()).throw(RuntimeError("blocked")))
    response = client.post("/api/stage/research", json={"job_title": "Analyst", "company": "Acme"})
    assert response.status_code == 200 and response.get_json() == {"findings": []}


# -- honesty checks --------------------------------------------------------

LINE = "Made reports for 42 stores using Excel."


@pytest.mark.parametrize("replacement,problem", [
    ("Produced reports for 42 stores using Excel.", ""),
    ("Produced reports for 42 stores, saving 30%, using Excel.", "adds a number"),
    ("Produced reports for dozens of stores using Excel.", "adds a number"),
    ("Produced reports for 42 stores using Excel and Kubernetes.", "adds a skill"),
    ("Produced reports for 42 stores using Excel, saving X% of time.", "contains a placeholder"),
    ("Led reports for 42 stores using Excel.", "claims more responsibility"),
    ("Produced certified reports for 42 stores using Excel.", "adds a credential"),
    (LINE, "no change"),
    ("", "empty edit"),
])
def test_guard(replacement, problem):
    assert guard.check_suggestion(LINE, replacement, f"Name\n\u2022 {LINE}\nSkills")[1] == problem


def test_guard_rejects_text_that_is_absent_or_crosses_lines():
    resume = f"Name\n\u2022 {LINE}\nSkills"
    assert "not in the resume" in guard.check_suggestion("Managed people", "Coached people", resume)[1]
    assert "several lines" in guard.check_suggestion("using Excel. Skills", "using Excel", resume)[1]
    assert guard.quote_in_resume("reports for 42 stores", resume) == "reports for 42 stores"
    assert guard.quote_in_resume("reports for 42 stor", resume) == ""


# -- deterministic checks --------------------------------------------------


def named(result, name):
    return next(check for check in result["checks"] if check["name"] == name)


def test_ats_checks_notice_problems():
    poor = ats.run("Someone\nI did things at places", "SQL Python Excel", {"columns": True, "tables": True})
    assert named(poor, "Contact details")["status"] == "fail" and named(poor, "Dates")["status"] == "fail"
    assert "columns" in named(poor, "Layout")["detail"] and poor["score"] < 40
    mixed = ats.run("Experience\nA 03/2019 - 04/2020\nB Mar 2021 - Present", "x")
    assert "mixed formats" in named(mixed, "Dates")["detail"]
    assert named(ats.run("x", "x", {"scanned": True}), "Layout")["earned"] == 0


@pytest.mark.parametrize("resume,term,found", [
    ("Built services in Go and k8s", "Kubernetes", True), ("I like to go outside", "Golang", False),
    ("JavaScript only", "Java", False), ("C++ and C#", "C#", True), ("Postgres admin", "PostgreSQL", True),
    ("REST APIs", "REST", True), ("Node JS", "Python", False),
])
def test_keyword_matching(resume, term, found):
    rows = keywords.coverage(resume, f"We need {term}")
    assert [row["term"].lower() for row in rows["matched"]] == ([term.lower()] if found else [])


def test_coverage_is_not_scored_on_too_little():
    assert keywords.coverage("anything", "We want a nice person")["score"] is None
    result = keywords.coverage("SQL and Python", "SQL, Python and Tableau. Written communication.")
    assert 0 < result["score"] < 100
    assert "Communication" not in [row["term"] for row in result["missing"]]


def test_own_app_instance_without_any_key(http):
    from config import Settings

    client = create_app(Settings(), http=http).test_client()
    assert client.get("/api/pool/health").get_json()["status"] == "empty"
    assert OWNER not in client.get("/").get_data(as_text=True)
