"""Checks that keep model output honest.

The model is told not to invent anything. This module does not take its word for
it: each claim is compared with the resume, and unsupported ones are discarded.
"""

from __future__ import annotations

import re

from src.keywords import _count, find_terms
from src.textmatch import find_span, fold

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_NUMBER_WORDS = re.compile(
    r"\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|fifty|hundreds?|thousands?|"
    r"millions?|billions?|dozens?|doubl(?:ed|ing)|tripl(?:ed|ing)|quadrupl(?:ed|ing)|halv(?:ed|ing)|half|twice)\b", re.I,
)
_PLACEHOLDER = re.compile(r"\[[^\]]*\]|<[^>]*>|\b[XN]{1,3}(?:%|\+|\b(?= (?:percent|users|customers|people|years)))|_{2,}|\bTBD\b")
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


def check_suggestion(original: str, replacement: str, resume: str) -> tuple[str, str]:
    """Validate one edit. Returns (exact original text, problem or "")."""
    span = find_span(resume, original.strip().lstrip("\u2022 "))
    if not span:
        return "", "original text is not in the resume"
    exact = resume[span[0]:span[1]]
    if "\n" in exact:
        return "", "original text spans several lines"
    if len(exact) < 4 or not replacement.strip():
        return "", "empty edit"
    if fold(exact)[0].strip() == fold(replacement)[0].strip():
        return "", "no change"
    if _PLACEHOLDER.search(replacement) and not _PLACEHOLDER.search(exact):
        return "", "contains a placeholder"
    if unsupported_numbers(replacement, exact):
        return "", "adds a number"
    if new_skills(replacement, resume):
        return "", "adds a skill"
    for pattern in _OWNERSHIP.values():
        if re.search(pattern, replacement, re.I) and not re.search(pattern, exact, re.I):
            return "", "claims more responsibility"
    if _words(_CREDENTIAL, replacement) - _words(_CREDENTIAL, exact):
        return "", "adds a credential"
    return exact, ""


def _sentences(paragraph: str) -> list[str]:
    return re.split(r"(?<=[.!?])\s+(?=[A-Z\"'\u201c])", paragraph)


def drop_invented_numbers(text: str, *sources: str) -> tuple[str, int]:
    """Remove sentences whose figures appear in none of the sources."""
    removed = 0
    paragraphs = []
    for paragraph in re.split(r"\n\s*\n", text.strip()):
        kept = []
        for sentence in _sentences(paragraph.strip()):
            if unsupported_numbers(sentence, *sources) or _PLACEHOLDER.search(sentence):
                removed += 1
            else:
                kept.append(sentence)
        if kept:
            paragraphs.append(" ".join(kept))
    return "\n\n".join(paragraphs), removed
