"""A letter may not raise the candidate's part in something."""

from __future__ import annotations

import pytest

from src import guard, stages

RESUME = """Elena Marsh
Experience
\u2022 Worked on Tableau dashboards that are used by regional managers to look at stock levels and returns.
\u2022 Was involved in moving reports from spreadsheets to a PostgreSQL database.
\u2022 Made monthly delivery performance reports for the operations team.
\u2022 Built a stock tracker in Python for the warehouse team.
\u2022 Helped with A/B testing of the loyalty emails, which raised repeat purchases by 9%.
"""


@pytest.mark.parametrize("sentence", [
    "At Northgate I built Tableau dashboards that regional managers use to review stock levels.",
    "I created the Tableau dashboards regional managers rely on for stock levels and returns.",
    "I migrated reports from spreadsheets to a PostgreSQL database.",
    "I led a team of analysts.",
    "In my last role I ran A/B testing of loyalty emails.",
])
def test_refused(sentence):
    assert guard.overclaim(sentence, RESUME)


@pytest.mark.parametrize("sentence", [
    "I worked on Tableau dashboards that regional managers use to review stock levels.",
    "I helped move reports from spreadsheets to a PostgreSQL database.",
    "I built a stock tracker in Python for the warehouse team.",
    "I created monthly delivery performance reports for the operations team.",
    "I would enjoy building Tableau dashboards for your regional managers.",
    "Your team builds dashboards that managers use for stock levels.",
    "I look forward to hearing from you.",
])
def test_allowed(sentence):
    assert not guard.overclaim(sentence, RESUME)


class Drafts:
    def __init__(self, *bodies):
        self.bodies, self.prompts = list(bodies), []

    def structured(self, shape, system, user, **_):
        self.prompts.append(user)
        return shape(body=self.bodies.pop(0) if len(self.bodies) > 1 else self.bodies[0])


GOOD = "Dear Hiring Team,\n\nI worked on Tableau dashboards that regional managers use to review stock levels. " + ("I enjoy careful reporting. " * 10).strip() + "\n\nKind regards,\nElena Marsh"
BAD = GOOD.replace("I worked on Tableau", "I built Tableau")


def letter(llm):
    return stages.cover_letter(llm, RESUME, "Data Analyst", "We need Tableau.")


def test_an_overclaim_is_sent_back_once_and_corrected():
    llm = Drafts(BAD, GOOD)
    out = letter(llm)
    assert len(llm.prompts) == 2 and "worked on" in llm.prompts[1].lower()
    assert "I worked on Tableau" in out["body"] and out["removed"] == 0


def test_a_stubborn_overclaim_is_cut():
    out = letter(Drafts(BAD, BAD))
    assert "built" not in out["body"] and out["removed"] == 1 and out["body"].startswith("Dear Hiring Team,\n\nI enjoy")


def test_a_good_letter_costs_one_call():
    llm = Drafts(GOOD)
    assert letter(llm)["body"] == GOOD and len(llm.prompts) == 1
