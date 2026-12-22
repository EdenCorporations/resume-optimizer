"""Checks that keep model output honest.

The model is told not to invent anything. This module does not take its word for
it: each claim is compared with the resume, and unsupported ones are discarded.
When in doubt a suggestion is dropped, because a lost edit costs less than an
overstatement someone has to defend in an interview.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from src import placeholders
from src.exports import is_heading
from src.keywords import _count, find_terms, label
from src.textmatch import find_span, fold
from src.wording import new_meaning, stem, words

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_NUMBER_WORDS = re.compile(
    r"\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|fifty|hundreds?|thousands?|"
    r"millions?|billions?|dozens?|doubl(?:ed|ing)|tripl(?:ed|ing)|quadrupl(?:ed|ing)|halv(?:ed|ing)|half|twice)\b", re.I,
)
# Model text may not contain any bracketed gap, even ones an author might mean.
_BRACKETS = re.compile(r"\[[^\]]*\]|<[^>]*>|_{2,}")
# Verbs that claim more responsibility than "helped" or "worked on".
_OWNERSHIP = {
    "lead": r"\b(?:led|lead(?:s|ing)?)\b", "manage": r"\bmanag(?:ed?|es|ing)\b", "direct": r"\bdirect(?:ed|ing)\b",
    "head": r"\bhead(?:ed|ing)\b", "own": r"\bown(?:ed|ing|s)\b", "oversee": r"\bover(?:saw|see(?:s|ing)?)\b",
    "found": r"\b(?:co-)?found(?:ed|er)\b", "supervise": r"\bsupervis(?:ed?|ing)\b", "spearhead": r"\bspearhead(?:ed|ing)\b",
    "mentor": r"\bmentor(?:ed|ing|s)?\b", "architect": r"\barchitect(?:ed|ing)\b", "win": r"\bwon\b|\baward",
}
_CREDENTIAL = re.compile(
    r"\b(?:certified|certification|licensed|degree|bachelor'?s?|master'?s|doctorate|ph\.?d|mba|expert|"
    r"senior|principal|award-winning|published|patent(?:ed)?)\b", re.I,
)
# "Helped with" may become "assisted with", but never "did".
_SHARED_WORK = re.compile(
    r"\b(?:help(?:ed|ing|s)?|assist(?:ed|ing|s)?|support(?:ed|ing)|contribut(?:ed|ing|es?)|involved|participat(?:ed|ing|es?)|"
    r"work(?:ed|ing|s)? (?:on|with|alongside|under)|(?:a )?part of|took part|collaborat(?:ed|ing|es?)|shadow(?:ed|ing)|"
    r"member of)\b", re.I,
)
# Words that limit a claim. Losing one makes the claim bigger.
_LIMITS = re.compile(
    r"\b(?:some|partly|partially|occasionally|sometimes|basic|beginner|introductory|familiar|exposure|learning|"
    r"intern(?:ship)?|trainee|apprentice|volunteer(?:ed|ing)?|student|coursework|class|classroom|academic|university|"
    r"pilot|prototype|draft|proposed|planned|part-time|temporary|freelance|simulated|mock)\b", re.I,
)
_NEGATION = re.compile(r"\b(?:not|never|no|without|cannot|nor)\b|n['\u2019]t\b", re.I)

_LESS = r"about|around|roughly|approximately|approx\.?|nearly|almost|circa|up to|under|below|less than|fewer than|at most|~"
_MORE = r"over|above|more than|at least|beyond"
_FIGURE = re.compile(
    rf"(?:\b(?P<way>by|to|from)\s+)?(?:(?P<less>{_LESS})\s*|\b(?P<more>{_MORE})\s+)?"
    r"[$\u00a3\u20ac\u20b9]?(?P<number>\d+(?:[.,]\d+)*)\s?(?P<unit>%|percent\b)?(?P<plus>\+)?", re.I,
)

TITLES = {
    "original text is not in the resume": "It quoted a line you don\u2019t have",
    "original text spans several lines": "It ran two lines together",
    "edits a fixed fact": "It changed a name, title or date",
    "contains a placeholder": "It left a blank to fill in",
    "adds a number": "It added a number",
    "changes what a figure means": "It changed what a number means",
    "adds a skill": "It added a skill",
    "claims more responsibility": "It claimed more responsibility",
    "adds a credential": "It added a credential",
    "drops a limit": "It dropped a limit you wrote",
    "changes the meaning": "It changed the meaning",
    "repeats a line": "It edited the same line twice",
}


class Verdict(NamedTuple):
    exact: str          # the resume's own wording, or "" when the edit is refused
    problem: str = ""   # a key of TITLES, or "" when the edit may be shown
    detail: str = ""    # one plain sentence naming what was wrong


def _numbers(text: str) -> set[str]:
    return {match.replace(",", "") for match in _NUMBER.findall(text)}


def _words(pattern: re.Pattern, text: str) -> set[str]:
    return {match.lower() for match in pattern.findall(text)}


def new_skills(text: str, *sources: str) -> list[str]:
    """Skills named in ``text`` that none of the sources mention."""
    known = "\n".join(sources)
    return [name for name, names in find_terms(text).items() if not _count(names, known)]


def unsupported_numbers(text: str, *sources: str) -> set[str]:
    known = "\n".join(sources)
    spelled = _words(_NUMBER_WORDS, text) - _words(_NUMBER_WORDS, known)
    return (_numbers(text) - _numbers(known)) | spelled


def quote_in_resume(quote: str, resume: str) -> str:
    """The exact resume wording for a quote, or an empty string if absent."""
    span = find_span(resume, quote.strip().strip("\"'\u201c\u201d").rstrip("."))
    return " ".join(resume[span[0]:span[1]].split()) if span else ""


def _figures(text: str) -> dict[str, set[tuple[str, str]]]:
    """number -> {(direction, bound)} for every time it is used."""
    out: dict[str, set[tuple[str, str]]] = {}
    for match in _FIGURE.finditer(text):
        way = (match["way"] or "").lower() if match["unit"] else ""
        bound = "less" if match["less"] else "more" if match["more"] or match["plus"] else ""
        out.setdefault(match["number"].replace(",", ""), set()).add((way, bound))
    return out


def _changed_figure(text: str, *sources: str) -> str:
    """A number kept from the sources but used to say something else."""
    known = _figures("\n".join(sources))
    for number, uses in _figures(text).items():
        before = known.get(number)
        if not before:
            continue
        for way, bound in uses:
            ways = {w for w, _ in before if w}
            if way and ways and way not in ways:
                return number
            bounds = {b for _, b in before}
            # "about 40" must not become "40", and "40" must not become "over 40".
            if bound == "more" and "more" not in bounds or bound == "" and bounds == {"less"}:
                return number
    return ""


_SUMMARY = re.compile(r"^(?:(?:professional |career |executive |personal )?(?:summary|profile|objective|statement)|about(?: me)?)$", re.I)
_SKILL_LIST = re.compile(r"^.{0,20}\b(?:skills|competencies|technologies|tech stack)\b.{0,15}$", re.I)
_HISTORY = re.compile(r"\b(?:experience|employment|work history|projects?|internships?|education)\b", re.I)
_DATED = re.compile(r"(?:19|20)\d{2}\s*(?:-|\u2013|\u2014|to|until)\s*(?:[A-Za-z]{3,9}\.?\s*)?(?:(?:19|20)\d{2}|present|current|now)", re.I)


def draws_on_whole_resume(resume: str, start: int) -> bool:
    """True for summary and skills lines, which describe the resume as a whole.

    A bullet under one job may only use facts from that bullet: moving a skill or
    a result from another job would say it happened here.
    """
    current = ""
    history = False
    position = 0
    for line in resume.split("\n"):
        heading = line.strip().rstrip(":")
        if is_heading(line):
            history = history or bool(_HISTORY.search(heading))
            if position <= start:
                current = heading
        position += len(line) + 1
    if not history:
        return False  # no headings to go by, so assume the stricter case
    return not current or bool(_SUMMARY.match(current) or _SKILL_LIST.match(current))


def _is_fixed(resume: str, start: int) -> bool:
    """Names, headings, contact lines and job titles are facts, not wording."""
    left = resume.rfind("\n", 0, start) + 1
    right = resume.find("\n", start)
    line = resume[left:right if right != -1 else len(resume)]
    if line.lstrip().startswith("\u2022"):
        return False
    return left == 0 or is_heading(line) or "@" in line or (len(line) < 120 and bool(_DATED.search(line)))


def _listed(items: list[str]) -> str:
    return ", ".join(f"\u201c{item}\u201d" for item in items[:3])


def check_suggestion(original: str, replacement: str, resume: str, answers: str = "") -> Verdict:
    """Validate one edit against the line it changes.

    ``answers`` is anything the person told us about this line. It counts as a
    source; the questions we asked do not.
    """
    span = find_span(resume, original.strip().lstrip("\u2022 "))
    if not span:
        return Verdict("", "original text is not in the resume", "The line it wanted to change is not in your file.")
    exact = resume[span[0]:span[1]]
    if "\n" in exact:
        return Verdict("", "original text spans several lines", "An edit may only touch one line.")
    if len(exact) < 4 or not replacement.strip():
        return Verdict("", "empty edit")
    if fold(exact)[0].strip() == fold(replacement)[0].strip():
        return Verdict("", "no change")
    if _is_fixed(resume, span[0]):
        return Verdict("", "edits a fixed fact", "Names, headings, job titles and dates are left alone.")
    blanks = [row["text"] for row in placeholders.find(replacement)] or _BRACKETS.findall(replacement)
    if blanks and not (placeholders.find(exact) or _BRACKETS.search(exact)):
        return Verdict("", "contains a placeholder", f"It wrote {_listed(blanks)} instead of a fact.")

    line = f"{exact}\n{answers}"
    if extra := unsupported_numbers(replacement, line):
        return Verdict("", "adds a number", f"{_listed(sorted(extra))} is not in your line.")
    if number := _changed_figure(replacement, exact, answers):
        return Verdict("", "changes what a figure means", f"You used \u201c{number}\u201d differently.")
    wider = f"{resume}\n{answers}" if draws_on_whole_resume(resume, span[0]) else answers
    if skills := new_skills(replacement, exact, wider):
        named = label(skills[0])
        where = "this line" if _count((skills[0],), resume) else "your resume"
        return Verdict("", "adds a skill", f"{named} is not in {where}.")
    for pattern in _OWNERSHIP.values():
        claim = re.search(pattern, replacement, re.I)
        if claim and not re.search(pattern, line, re.I):
            return Verdict("", "claims more responsibility", f"You did not write \u201c{claim.group()}\u201d.")
    if claims := _words(_CREDENTIAL, replacement) - _words(_CREDENTIAL, line):
        return Verdict("", "adds a credential", f"You did not write {_listed(sorted(claims))}.")

    added = new_meaning(replacement, exact, wider)
    shared = _SHARED_WORK.search(exact)
    if shared and not _SHARED_WORK.search(replacement) and not _said_it_alone(replacement, answers):
        return Verdict("", "drops a limit", f"You wrote \u201c{shared.group()}\u201d, and that was gone.")
    kept = {stem(word) for word in words(replacement)}
    if lost := [match for match in _LIMITS.findall(exact) if stem(match.split("-")[0]) not in kept]:
        return Verdict("", "drops a limit", f"You wrote {_listed(lost)}, and that was gone.")
    if bool(_NEGATION.search(exact)) != bool(_NEGATION.search(replacement)) and not _NEGATION.search(answers):
        return Verdict("", "changes the meaning", "It turned a \u201cnot\u201d around.")
    if added:
        return Verdict("", "changes the meaning", f"Nothing in your line says {_listed(added)}.")
    return Verdict(exact)


def _said_it_alone(replacement: str, answers: str) -> bool:
    """True when the person used the rewrite's opening verb themselves."""
    first = next(iter(words(replacement)), "")
    return bool(first) and stem(first) in {stem(word) for word in words(answers)}


def _sentences(paragraph: str) -> list[str]:
    return re.split(r"(?<=[.!?])\s+(?=[A-Z\"'\u201c])", paragraph)


def has_blank(text: str) -> bool:
    return bool(placeholders.find(text) or _BRACKETS.search(text))


def drop_invented_numbers(text: str, *sources: str) -> tuple[str, int]:
    """Remove sentences whose figures appear in none of the sources."""
    removed = 0
    paragraphs = []
    for paragraph in re.split(r"\n\s*\n", text.strip()):
        kept = []
        for sentence in _sentences(paragraph.strip()):
            if unsupported_numbers(sentence, *sources) or has_blank(sentence):
                removed += 1
            else:
                kept.append(sentence)
        if kept:
            paragraphs.append(" ".join(kept))
    return "\n\n".join(paragraphs), removed
