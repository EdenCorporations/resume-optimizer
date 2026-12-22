"""A stand-in for Groq's API, used by the tests and for local UI work.

Run it, then point the app at it:

    python -m tests.mock_groq
    GROQ_BASE_URL=http://127.0.0.1:5099 GROQ_API_KEY=gsk_local python app.py

Answers fit the sample resume. MOCK_DELAY sets seconds per call, MOCK_FAIL is a
comma-separated list of stages that should fail, and MOCK_BUSY is a list of
stages that are rate limited unless the visitor sends a key of their own.
Tests give each server its own settings instead, so that one never affects another.
"""

from __future__ import annotations

import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# A right answer to the fixed test new models are given (src/maintain.py).
TEST_ANSWER = {"suggestions": [
    {"section": "Experience", "original_text": "Responsible for weekly stock reports in Excel for 3 shops.", "replacement_text": "Produced weekly stock reports in Excel for 3 shops.", "reason": "Shorter.", "question": ""},
    {"section": "Experience", "original_text": "Helped with moving 1,200 book records to a new system.", "replacement_text": "Helped move 1,200 book records to a new system.", "reason": "Shorter.", "question": ""},
]}
MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"]

ANSWERS: dict[str, dict] = {
    "scoreoutput": {
        "skills": {
            "score": 68,
            "reason": "SQL, Python, pandas and Tableau are all shown in use. Snowflake and forecasting are not mentioned.",
            "evidence": ["Responsible for weekly sales reporting in SQL and Excel for 42 stores", "a quote that is not in the resume"],
        },
        "experience": {
            "score": 72,
            "reason": "Six years across retail and logistics fits the domain. There is no mentoring or senior role yet.",
            "evidence": ["Data analyst with six years of experience in retail and logistics"],
        },
        "impact": {
            "score": 49,
            "reason": "Two bullets show a result. Most of the others describe duties.",
            "evidence": ["raised repeat purchases by 9%"],
        },
    },
    "gapoutput": {
        "summary": "A close match on SQL, Python and dashboards, with the right industry background. The main gaps are forecasting and working with a cloud warehouse.",
        "strengths": [
            {"point": "Direct retail and logistics background", "evidence": "six years of experience in retail and logistics"},
            {"point": "Has run A/B tests with a measured outcome", "evidence": "Helped with A/B testing of the loyalty emails"},
            {"point": "Invented strength", "evidence": "Managed a team of forty people"},
        ],
        "gaps": [
            {"requirement": "Experience with forecasting and statistics", "importance": "required", "advice": "If your mathematics degree included statistics modules, name them under Education."},
            {"requirement": "SQL against a Snowflake data warehouse", "importance": "required", "advice": "Say plainly that your experience is with PostgreSQL. The SQL carries over."},
            {"requirement": "dbt or Airflow", "importance": "preferred", "advice": "Leave this out unless you have used one. A short course project would count."},
        ],
    },
    "suggestionoutput": {
        "suggestions": [
            {
                "section": "Summary",
                "original_text": "Responsible for reporting, dashboards and helping teams make sense of their numbers.",
                "replacement_text": "Produces reports and dashboards, and helps finance, planning and operations teams make sense of their numbers.",
                "reason": "Names the teams the job names. All three come from your own lines at Calder Freight.",
                "question": "",
            },
            {
                "section": "Experience",
                "original_text": "Responsible for weekly sales reporting in SQL and Excel for 42 stores.",
                "replacement_text": "Produce weekly sales reports in SQL and Excel for 42 stores.",
                "reason": "Says what you do. Nothing new was added.",
                "question": "",
            },
            {
                "section": "Experience",
                "original_text": "Worked on Tableau dashboards that are used by regional managers to look at stock levels and returns.",
                "replacement_text": "Worked on Tableau dashboards that regional managers use to track stock levels and returns.",
                "reason": "Shorter, and the managers who use it come first.",
                "question": "Which of these dashboards did you make yourself?",
            },
            {
                "section": "Experience",
                "original_text": "Helped with A/B testing of the loyalty emails, which raised repeat purchases by 9%.",
                "replacement_text": "Helped with A/B testing of loyalty emails that raised repeat purchases by 9%.",
                "reason": "Brings the test and its result together.",
                "question": "Did you do the design, the analysis or both?",
            },
            {
                "section": "Experience",
                "original_text": "Did data cleaning on supplier files using Python and pandas, cutting manual checks from 6 hours to 1 hour a week.",
                "replacement_text": "Cleaned supplier files with Python and pandas, cutting manual checks from 6 hours to 1 hour a week.",
                "reason": "Python and pandas come sooner. Both figures are yours.",
                "question": "",
            },
            {
                "section": "Experience",
                "original_text": "Was involved in moving reports from spreadsheets to a PostgreSQL database.",
                "replacement_text": "Helped move reports from spreadsheets to a PostgreSQL database.",
                "reason": "\u201cWas involved in\u201d hides that you did some of the work.",
                "question": "Which part did you move?",
            },
            {
                "section": "Experience",
                "original_text": "Answered data questions from finance, planning and customer service.",
                "replacement_text": "Answered data questions from stakeholders in finance, planning and customer service.",
                "reason": "\u201cStakeholders\u201d is the job\u2019s word. The three teams are yours.",
                "question": "",
            },
            # Everything below must be refused by the server.
            {
                "section": "Experience",
                "original_text": "Made monthly delivery performance reports for the operations team.",
                "replacement_text": "Made monthly delivery performance reports in Looker for the operations team.",
                "reason": "Adds a tool the job names.",
                "question": "",
            },
            {
                "section": "Experience",
                "original_text": "Helped with A/B testing of the loyalty emails, which raised repeat purchases by 9%.",
                "replacement_text": "Helped with A/B testing of loyalty promotions by email, which raised repeat purchases by 9%.",
                "reason": "The job mentions promotions.",
                "question": "",
            },
            {
                "section": "Experience",
                "original_text": "Was involved in moving reports from spreadsheets to a PostgreSQL database.",
                "replacement_text": "Led the move of 120 reports from spreadsheets to Snowflake.",
                "reason": "Sounds more senior.",
                "question": "",
            },
            {
                "section": "Experience",
                "original_text": "Worked on Tableau dashboards that are used by regional managers to look at stock levels and returns.",
                "replacement_text": "Built Tableau dashboards that regional managers use to track stock levels and returns.",
                "reason": "A stronger verb.",
                "question": "",
            },
            {
                "section": "Experience",
                "original_text": "This sentence does not exist in the resume.",
                "replacement_text": "Neither does this one.",
                "reason": "Not in the file.",
                "question": "",
            },
        ]
    },
    "askoutput": {
        "questions": [
            {"about": "scale", "question": "How many people used this, and how often?"},
            {"about": "result", "question": "Did it save 30% of their time?"},
            {"about": "result", "question": "What could they do with it that they could not do before?"},
        ]
    },
    "letteroutput": {
        "body": (
            "Dear Hiring Team,\n\n"
            "I am applying for the Senior Data Analyst role. I have six years of experience in retail and logistics, most recently at Northgate Retail Group, where I report on weekly sales for 42 stores.\n\n"
            "Two pieces of work seem closest to what you need. I work on the Tableau dashboards regional managers use to follow stock levels and returns. I also cleaned up our supplier files with Python and pandas, which cut manual checks from 6 hours to 1 hour a week. I saved the company 3 million pounds.\n\n"
            "My warehouse experience is with PostgreSQL rather than Snowflake, so I would expect to spend my first weeks learning your setup.\n\n"
            "I would welcome the chance to talk.\n\nKind regards,\nElena Marsh"
        )
    },
    "interviewoutput": {
        "questions": [
            {
                "question": "Tell us about a dashboard you built that changed how managers worked.",
                "kind": "behavioural",
                "why": "Dashboards for store managers are the first duty in the job description.",
                "talking_points": ["Regional managers use your Tableau dashboards for stock levels and returns.", "It raised profit by 80%."],
            },
            {
                "question": "How would you design an A/B test for a new delivery fee?",
                "kind": "technical",
                "why": "Pricing tests are named in the role.",
                "talking_points": ["Start from the loyalty email test, which raised repeat purchases by 9%.", "Explain how you chose the measure and how long the test ran."],
            },
            {
                "question": "You have not listed Snowflake. How would you get up to speed?",
                "kind": "situational",
                "why": "It is the team's warehouse and does not appear in your resume.",
                "talking_points": ["You have already helped move reports into PostgreSQL.", "Prepare a real example of learning a tool quickly."],
            },
        ]
    },
}
TRANSCRIPT = (
    "Elena Marsh\nelena.marsh@example.com\nSummary\nData analyst with six years of experience in retail and logistics.\n"
    "Skills\nSQL, Python, Tableau"
)


def rewrites(payload: dict) -> dict:
    """Two versions of the line: one that overstates, and one built from the answers."""
    text = payload["messages"][-1]["content"]
    line = text.split("<line>\n")[1].split("\n</line>")[0].rstrip(".")
    said = text.split("<answers>\n")[1].split("\n</answers>")[0].split("\n")
    said = " and ".join(part.rstrip(".")[:1].lower() + part.rstrip(".")[1:] for part in said)
    return {"rewrites": [f"Led work that saved 30%: {line}.", f"{line}; {said}."]}


def answer(payload: dict) -> str:
    """The canned message content for one chat completion request."""
    shape = payload.get("response_format", {}).get("json_schema", {}).get("name", "")
    if "Robin Vale" in str(payload["messages"][-1]["content"]):
        return json.dumps(TEST_ANSWER)
    if shape == "rewriteoutput":
        return json.dumps(rewrites(payload))
    if shape in ANSWERS:
        return json.dumps(ANSWERS[shape])
    if "response_format" in payload:  # JSON object mode: identify the stage by its schema
        text = payload["messages"][0]["content"]
        for name, marker in (
            ("scoreoutput", '"impact"'), ("gapoutput", '"gaps"'), ("suggestionoutput", '"suggestions"'),
            ("letteroutput", '"body"'), ("interviewoutput", '"questions"'),
        ):
            if marker in text:
                return json.dumps(ANSWERS[name])
    return TRANSCRIPT


def completion(payload: dict) -> dict:
    return {
        "id": "mock", "object": "chat.completion", "model": payload.get("model"),
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": answer(payload)}}],
    }


def from_environment() -> dict:
    return {"delay": os.getenv("MOCK_DELAY", "0.6"), "fail": os.getenv("MOCK_FAIL", ""), "busy": os.getenv("MOCK_BUSY", ""), "retry": "40", "answers": {}}


class Handler(BaseHTTPRequestHandler):
    def _reply(self, status: int, body: dict, headers: dict | None = None) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        self._reply(200, {"data": [{"id": model} for model in MODELS]})

    def do_POST(self):  # noqa: N802
        payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        shape = payload.get("response_format", {}).get("json_schema", {}).get("name", "")
        mock = getattr(self.server, "mock", None) or from_environment()
        time.sleep(float(mock["delay"]) * {"scoreoutput": 1, "gapoutput": 1.6, "suggestionoutput": 2.4}.get(shape, 1))
        if shape and shape in mock["fail"].split(","):
            self._reply(500, {"error": {"message": "mock failure"}})
            return
        if shape in mock["busy"].split(",") and self.headers.get("Authorization") == "Bearer gsk_local":
            self._reply(429, {"error": {"message": "mock limit"}}, {"retry-after": mock["retry"]})
            return
        reply = completion(payload)
        if shape in mock["answers"]:
            reply["choices"][0]["message"]["content"] = json.dumps(mock["answers"][shape])
        self._reply(200, reply)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print("Mock Groq on http://127.0.0.1:5099")
    ThreadingHTTPServer(("127.0.0.1", 5099), Handler).serve_forever()
