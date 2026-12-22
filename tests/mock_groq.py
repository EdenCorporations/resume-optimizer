"""A stand-in for Groq's API, used by the tests and for local UI work.

Run it, then point the app at it:

    python -m tests.mock_groq
    GROQ_BASE_URL=http://127.0.0.1:5099 GROQ_API_KEY=gsk_local python app.py

Answers fit the sample resume. MOCK_DELAY sets seconds per call and
MOCK_FAIL is a comma-separated list of stages that should fail.
"""

from __future__ import annotations

import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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
                "section": "Experience",
                "original_text": "Responsible for weekly sales reporting in SQL and Excel for 42 stores.",
                "replacement_text": "Produced weekly sales reporting in SQL and Excel for 42 stores.",
                "reason": "Starts with what you did, which the job asks for under building reports managers rely on.",
                "question": "Who used these reports, and what did they decide with them?",
            },
            {
                "section": "Experience",
                "original_text": "Worked on Tableau dashboards that are used by regional managers to look at stock levels and returns.",
                "replacement_text": "Built Tableau dashboards that regional managers use to track stock levels and returns.",
                "reason": "The job's first duty is building dashboards that managers rely on.",
                "question": "",
            },
            {
                "section": "Experience",
                "original_text": "Did data cleaning on supplier files using Python and pandas, cutting manual checks from 6 hours to 1 hour a week.",
                "replacement_text": "Automated supplier file cleaning in Python and pandas, cutting manual checks from 6 hours to 1 hour a week.",
                "reason": "Names the skill first and keeps your own figures.",
                "question": "",
            },
            {
                "section": "Experience",
                "original_text": "Made monthly delivery performance reports for the operations team.",
                "replacement_text": "Reported on monthly delivery performance for the operations team.",
                "reason": "The role sits in an operations team, so this experience deserves a stronger verb.",
                "question": "Did a report ever lead to a change in how deliveries were run?",
            },
            {
                "section": "Experience",
                "original_text": "Answered data questions from finance, planning and customer service.",
                "replacement_text": "Turned questions from finance, planning and customer service into clear analysis.",
                "reason": "Mirrors the job's wording about turning questions into analysis.",
                "question": "",
            },
            {
                "section": "Experience",
                "original_text": "Was involved in moving reports from spreadsheets to a PostgreSQL database.",
                "replacement_text": "Led the move of 120 reports from spreadsheets to Snowflake.",
                "reason": "Invented on purpose: the server must reject this.",
                "question": "",
            },
            {
                "section": "Experience",
                "original_text": "This sentence does not exist in the resume.",
                "replacement_text": "Neither does this one.",
                "reason": "The server must reject this too.",
                "question": "",
            },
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


def answer(payload: dict) -> str:
    """The canned message content for one chat completion request."""
    shape = payload.get("response_format", {}).get("json_schema", {}).get("name", "")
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
        time.sleep(float(os.getenv("MOCK_DELAY", "0.6")) * {"scoreoutput": 1, "gapoutput": 1.6, "suggestionoutput": 2.4}.get(shape, 1))
        if shape and shape in os.getenv("MOCK_FAIL", "").split(","):
            self._reply(500, {"error": {"message": "mock failure"}})
            return
        self._reply(200, completion(payload))

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print("Mock Groq on http://127.0.0.1:5099")
    ThreadingHTTPServer(("127.0.0.1", 5099), Handler).serve_forever()
