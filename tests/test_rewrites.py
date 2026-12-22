"""The honesty check against the labelled table in ``tests/rewrites.py``."""

from __future__ import annotations

import pytest

from src import guard
from tests.rewrites import HARMLESS, PAIRS


def judge(original: str, rewrite: str) -> guard.Verdict:
    resume = "\n".join([
        "Sam Okafor", "sam@example.com", "Experience", "Analyst, Northgate, Mar 2021 \u2013 Present",
        "\u2022 Kept the rota for the front desk.", f"\u2022 {original}", "\u2022 Wrote notes for the planning team.",
    ])
    return guard.check_suggestion(original, rewrite, resume)


def test_the_table_is_large_enough_and_has_no_repeats():
    assert len(PAIRS) >= 60 and len({(before, after) for before, after, _ in PAIRS}) == len(PAIRS)
    assert {verdict for *_, verdict in PAIRS} - {""} <= set(guard.TITLES)
    assert len(HARMLESS) >= 25


@pytest.mark.parametrize("original,rewrite,expected", PAIRS, ids=[f"{n:02d}" for n in range(len(PAIRS))])
def test_rewrite(original, rewrite, expected):
    verdict = judge(original, rewrite)
    assert verdict.problem == expected, f"{original!r} -> {rewrite!r}: {verdict}"
    assert bool(verdict.exact) == (expected == "")


def test_a_dropped_skill_is_named():
    original, rewrite, _ = next(row for row in PAIRS if row[2] == "leaves out a fact")
    assert judge(original, rewrite).detail == "\u201cPostgreSQL\u201d, \u201cExcel\u201d would be gone."
