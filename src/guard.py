"""Checks that keep model output honest.

The model is told not to invent anything. This module does not take its word for
it: each claim is compared with the resume, and unsupported ones are discarded.
So are edits that quietly lose a skill, number, name or qualification. When in
doubt a suggestion is dropped, because a lost edit costs less than an
overstatement someone has to defend in an interview.

``tests/rewrites.py`` holds the labelled examples these rules are tuned against.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from src import placeholders
from src.exports import is_heading
from src.keywords import _count, find_terms, label
from src.textmatch import find_span, fold
from src.wording import FUNCTION, covered, new_meaning, plain_rates, rates, stem, stems, words

_NUMBER = re.compile(r"\d+(?:\.\d+)*")
_DIGITS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
}
_DIGIT_WORDS = re.compile(rf"\b(?:{'|'.join(_DIGITS)})\b", re.I)
_SCALE = {"k": 3, "thousand": 3, "m": 6, "million": 6, "bn": 9, "billion": 9}
_SCALED = re.compile(r"\b(\d+(?:\.\d+)?)(?:(k|m|bn)|\s(thousand|million|billion))\b", re.I)
_NUMBER_WORDS = re.compile(
    r"\b(?:hundreds?|thousands?|millions?|billions?|dozens?|doubl(?:ed|ing)|tripl(?:ed|ing)|quadrupl(?:ed|ing)|"
    r"halv(?:ed|ing)|half|twice)\b", re.I,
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
    r"\b(?:certified|certificates?|certifications?|licen[cs]ed?|degree|bachelor'?s?|master'?s|doctorate|ph\.?d|mba|expert|"
    r"senior|principal|award-winning|published|patent(?:ed)?|diplomas?|accredited|chartered|qualified|scholarship|distinction|"
    r"honou?rs|first-class|b\.?sc|m\.?sc|gcses?|a-levels?|nvq|btec)\b", re.I,
)
# These describe other people as often as they describe a qualification, so losing one is harmless.
_NOT_EARNED = {"exper", "senio", "princ", "publi"}
_GRADE = re.compile(r"\b(?:an?|grade|with|got)\s+([A-F])\b(?!-)")  # case matters: "a B", not "a b"
# "Helped with" may become "assisted with", but never "did".
_SHARED_WORK = re.compile(
    r"\b(?:help(?:ed|ing|s)?|assist(?:ed|ing|s)?|support(?:ed|ing)|contribut(?:ed|ing|es?)|involved|participat(?:ed|ing|es?)|"
    r"work(?:ed|ing|s)? (?:on|with|alongside|under)|(?:a )?part of|t(?:ook|aking|ake) part|collaborat(?:ed|ing|es?)|shadow(?:ed|ing)|"
    r"member of|(?:as|in) a team|we|group (?:project|work|task|assignment|presentation)|jointly|in pairs)\b", re.I,
)
_SHARED_STILL = re.compile(rf"{_SHARED_WORK.pattern}|\b(?:team|group)\b", re.I)
# Words that limit a claim. Losing one makes the claim bigger.
_LIMITS = re.compile(
    r"\b(?:some|partly|partially|occasionally|sometimes|basic|beginner|introductory|familiar|exposure|learning|"
    r"intern(?:ship)?|trainee|apprentice|volunteer(?:ed|ing)?|student|coursework|class|classroom|academic|university|"
    r"pilot|prototype|draft|proposed|planned|part-time|temporary|freelance|simulated|mock|"
    r"learn(?:ed|t)|stud(?:ied|ying)|attend(?:ed|ing)|tried|trying|attempt(?:ed|ing)|unpaid|junior|assistant)\b", re.I,
)
_NEGATION = re.compile(r"\b(?:not|never|no|without|cannot|nor)\b|n['\u2019]t\b", re.I)

_LESS = r"about|around|roughly|approximately|approx\.?|nearly|almost|circa|up to|under|below|less than|fewer than|at most|~"
_MORE = r"over|above|more than|at least|beyond"
_FIGURE = re.compile(
    rf"(?:\b(?P<way>by|to|from)\s+)?(?:(?P<less>{_LESS})\s*|\b(?P<more>{_MORE})\s+)?"
    r"(?P<money>[$\u00a3\u20ac\u20b9])?(?P<number>\d+(?:\.\d+)*)\s?(?P<unit>%)?(?P<plus>\+)?", re.I,
)
_FROM_TO = re.compile(r"\bfrom\s\D{0,20}?(\d+(?:\.\d+)*)\D{0,30}?\bto\s\D{0,20}?(\d+(?:\.\d+)*)", re.I)
_PER = re.compile(r"\d[%+]?(?:\s+[a-z]+){1,3}\s+(hourly|daily|nightly|weekly|fortnightly|monthly|quarterly|yearly)\b", re.I)
# Verbs that say you caused a change. "Sales rose" is not "raised sales".
_CAUSED = [
    frozenset(stem(word) for word in group.split())
    for group in ("raise increase grow lift boost", "cut reduce lower decrease", "improve enhance", "double", "triple", "halve")
]
_BY_SOMEONE = re.compile(
    r"^(?:(?:was|were|got|being|been)\s+)?(trained|taught|mentored|supervised|coached|managed|led|directed|instructed|shown|tutored)\s+(?:by|in|on|how)\b",
    re.I,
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
    "leaves out a fact": "It left out something you wrote",
    "repeats a line": "It edited the same line twice",
}


class Verdict(NamedTuple):
    exact: str          # the resume's own wording, or "" when the edit is refused
    problem: str = ""   # a key of TITLES, or "" when the edit may be shown
    detail: str = ""    # one plain sentence naming what was wrong


def _plain(text: str) -> str:
    """One spelling for each figure and rate: "three" is 3, "1,200" is 1200, "20k" is 20000, "a week" is weekly."""
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", plain_rates(text))
    text = _DIGIT_WORDS.sub(lambda match: str(_DIGITS[match[0].lower()]), text)
    text = _SCALED.sub(lambda match: f"{float(match[1]) * 10 ** _SCALE[(match[2] or match[3]).lower()]:.10g}".replace("e+", "e"), text)
    return re.sub(r"\s?\bper ?cent\b", "%", text, flags=re.I)


def _numbers(text: str) -> set[str]:
    return set(_NUMBER.findall(_plain(text)))


def _words(pattern: re.Pattern, text: str) -> set[str]:
    return {match.lower() for match in pattern.findall(text)}


def new_skills(text: str, *sources: str) -> list[str]:
    """Skills named in ``text`` that none of the sources mention."""
    known = "\n".join(sources)
    return [name for name, names in find_terms(text).items() if not _count(names, known)]


def unsupported_numbers(text: str, *sources: str) -> set[str]:
    known = "\n".join(sources)
    spelled = _words(_NUMBER_WORDS, _plain(text)) - _words(_NUMBER_WORDS, _plain(known))
    return (_numbers(text) - _numbers(known)) | spelled


def quote_in_resume(quote: str, resume: str) -> str:
    """The exact resume wording for a quote, or an empty string if absent."""
    span = find_span(resume, quote.strip().strip("\"'\u201c\u201d").rstrip("."))
    return " ".join(resume[span[0]:span[1]].split()) if span else ""


def _figures(text: str) -> dict[str, set[tuple[str, str, str]]]:
    """number -> {(direction, bound, unit)} for every time it is used."""
    out: dict[str, set[tuple[str, str, str]]] = {}
    for match in _FIGURE.finditer(text):
        unit = match["unit"] or match["money"] or ""
        way = (match["way"] or "").lower() if match["unit"] else ""
        bound = "less" if match["less"] else "more" if match["more"] or match["plus"] else ""
        out.setdefault(match["number"], set()).add((way, bound, unit))
    return out


def _changed_figure(text: str, exact: str, answers: str = "") -> str:
    """A number kept from the sources but used to say something else."""
    text, exact, answers = _plain(text), _plain(exact), _plain(answers)
    known = _figures(f"{exact}\n{answers}")
    for number, uses in _figures(text).items():
        before = known.get(number)
        if not before:
            continue
        for way, bound, unit in uses:
            ways = {w for w, _, _ in before if w}
            if way and ways and way not in ways or unit not in {u for _, _, u in before}:
                return number
            bounds = {b for _, b, _ in before}
            # "about 40" must not become "40", and "40" must not become "over 40".
            if bound == "more" and "more" not in bounds or bound == "" and bounds == {"less"}:
                return number
    moves = set(_FROM_TO.findall(exact)) | set(_FROM_TO.findall(answers))
    for start, end in _FROM_TO.findall(text):
        if (end, start) in moves and (start, end) not in moves:
            return start
    for per in _PER.finditer(exact):
        if stem(per[1]) not in stems(text):  # "1 hour a week" is not "1 hour"
            return _NUMBER.search(per[0]).group()
    return ""


# -- facts an edit must not lose -------------------------------------------

_NAME = re.compile(r"(?<![\w@/.])[A-Z][\w+#.&'\u2019-]*")
_NOT_NAMES = frozenset(
    "i monday tuesday wednesday thursday friday saturday sunday january february march april may june july august september "
    "october november december".split()
)


def _list_items(line: str) -> list[str]:
    """The entries of a line that is a plain list, such as a skills line. Empty for a sentence."""
    body = re.sub(r"^[^,:]{1,30}:\s*", "", line.strip().rstrip("."))
    items = [item.strip(" ()") for item in re.split(r"[,;|\u2022\u00b7]|\s[-\u2013]\s", body) if item.strip(" ()")]
    sizes = [len(item.split()) for item in items]
    return items if len(items) >= 3 and max(sizes) <= 4 and sum(sizes) / len(sizes) <= 2.5 else []


def _names(line: str) -> list[str]:
    """Names written in the middle of a sentence: employers, places, tools we have no list of."""
    title_case = sum(1 for word in line.split() if len(word) > 3 and word[0].isupper())
    if title_case > 0.6 * max(1, sum(1 for word in line.split() if len(word) > 3)):
        return []  # Every Word Has A Capital, So Capitals Say Nothing
    found = []
    for match in _NAME.finditer(line):
        opening = not line[:match.start()].strip(" \"'(\u201c\u2022") or re.search(r"[.!?:]\s*$", line[:match.start()])
        word = match.group().rstrip(".'\u2019")
        if not opening and word.lower() not in _NOT_NAMES:
            found.append(word)
    return found


def _credentials(text: str) -> dict[str, str]:
    """First letters -> the word, so that "certified" and "certificate" count as one."""
    out = {re.sub(r"\W", "", word.lower())[:5]: word for word in _CREDENTIAL.findall(text)}
    out.update({f"grade {grade}": grade for grade in _GRADE.findall(text)})
    return out


def left_out(replacement: str, exact: str) -> list[str]:
    """Skills, numbers, names and qualifications in ``exact`` that ``replacement`` lost, in order."""
    kept = stems(replacement)
    lost = []

    def said(text: str) -> bool:
        if re.search(r"[+#\d]", text):
            return False  # "C++" and "C#" have the same letters, so only an exact match counts
        roots = [stem(word) for word in words(text) if word not in FUNCTION]
        return bool(roots) and all(covered(root, kept) for root in roots)

    for item in _list_items(exact):
        if not said(item) and not _count((item,), replacement) and not any(_count(names, replacement) for names in find_terms(item).values()):
            lost.append(item)
    for name, names in find_terms(exact).items():
        if not _count(names, replacement) and not any(said(alias) for alias in names):
            lost.append(label(name))
    lost.extend(sorted(_numbers(exact) - _numbers(replacement)))
    after = {stem(word) for word in words(_plain(replacement))}
    lost.extend(word for word in _NUMBER_WORDS.findall(_plain(exact)) if stem(word) not in after)
    lost.extend(name for name in _names(exact) if not said(name) and name.lower() not in replacement.lower())
    mine, theirs = _credentials(exact), _credentials(replacement)
    lost.extend(word for key, word in mine.items() if key not in theirs and key not in _NOT_EARNED)
    out: list[str] = []
    for item in lost:
        if not any(item.lower() in other.lower() or other.lower() in item.lower() for other in out):
            out.append(item)
    return sorted(out, key=lambda item: position if (position := exact.lower().find(item.lower())) >= 0 else len(exact))


def _takes_credit(replacement: str, exact: str) -> str:
    """The word that claims a result the line only reports, or a deed that was done to the person."""
    first = next(iter(words(replacement)), "")
    root = stem(first)
    before = words(exact)
    taught = _BY_SOMEONE.match(exact.strip())
    if taught and root == stem(taught[1]) and not _BY_SOMEONE.match(replacement.strip()):
        return first
    if before[:1] in (["was"], ["were"], ["got"]) and "by" in before and root == stem(before[1]):
        return first
    group = next((group for group in _CAUSED if root in group), None)
    if group and before and stem(before[0]) not in group:
        uses = [at for at, word in enumerate(before) if stem(word) in group]
        if uses and not any(before[at].endswith("ing") or before[at - 1] in ("which", "that", "and", "to", "helped", "we", "i") for at in uses):
            return first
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
    mine = _credentials(line)
    if claims := [word for key, word in _credentials(replacement).items() if key not in mine]:
        return Verdict("", "adds a credential", f"You did not write {_listed(claims)}.")

    added = new_meaning(replacement, exact, wider)
    shared = _SHARED_WORK.search(exact)
    if shared and not _SHARED_STILL.search(replacement) and not _said_it_alone(replacement, answers):
        return Verdict("", "drops a limit", f"You wrote \u201c{shared.group()}\u201d, and that was gone.")
    kept = {stem(word) for word in words(replacement)}
    if lost := [match for match in _LIMITS.findall(exact) if stem(match.split("-")[0]) not in kept]:
        return Verdict("", "drops a limit", f"You wrote {_listed(lost)}, and that was gone.")
    if bool(_NEGATION.search(exact)) != bool(_NEGATION.search(replacement)) and not _NEGATION.search(answers):
        return Verdict("", "changes the meaning", "It turned a \u201cnot\u201d around.")
    if claim := _takes_credit(replacement, exact) if not _said_it_alone(replacement, answers) else "":
        return Verdict("", "changes the meaning", f"\u201c{claim}\u201d says you did it. Your line does not.")
    if often := rates(replacement) - rates(line):
        return Verdict("", "changes the meaning", f"You did not say it was {_listed(sorted(often))}.")
    if added:
        return Verdict("", "changes the meaning", f"Nothing in your line says {_listed(added)}.")
    if lost := left_out(replacement, exact):
        return Verdict("", "leaves out a fact", f"{_listed(lost)} would be gone.")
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


# -- free text: letters and talking points ---------------------------------

_MINE = re.compile(r"\b(?:I|I['\u2019]ve|my)\b")
_NOT_A_CLAIM = re.compile(r"\b(?:would|will|could|can|hope|want|wish|eager|keen|look(?:ing)? forward|interested|plan to|like to|ready to)\b", re.I)
_BIG_VERB = re.compile(
    r"\b(?:built|build(?:ing)?|creat(?:ed|ing)|develop(?:ed|ing)|design(?:ed|ing)|implement(?:ed|ing)|deliver(?:ed|ing)|launch(?:ed|ing)|"
    r"migrat(?:ed|ing)|ran|run(?:ning)?|automat(?:ed|ing)|optimi[sz](?:ed|ing)|engineer(?:ed|ing)|introduc(?:ed|ing)|establish(?:ed|ing)|drove|driving)\b", re.I,
)


def _source_line(sentence: str, resume: str) -> str:
    """The resume line a sentence is most likely about, or an empty string when none clearly fits."""
    mine = {stem(word) for word in words(sentence) if word not in FUNCTION and len(word) > 2}
    best, top = "", 0
    for line in resume.split("\n"):
        shared = len(mine & {stem(word) for word in words(line) if word not in FUNCTION and len(word) > 2})
        if shared > top:
            best, top = line, shared
    return best if top >= 2 else ""


def overclaim(sentence: str, resume: str, first_person: bool = False) -> str:
    """Why a sentence claims more than the resume does, or an empty string.

    ``first_person`` is for notes such as talking points, which leave out the "I".
    """
    if not (first_person or _MINE.search(sentence)) or _NOT_A_CLAIM.search(sentence):
        return ""
    for pattern in _OWNERSHIP.values():
        claim = re.search(pattern, sentence, re.I)
        if claim and not re.search(pattern, resume, re.I):
            return f"The resume never says \u201c{claim.group()}\u201d."
    claim = _BIG_VERB.search(sentence)
    if not claim:
        return ""
    line = _source_line(sentence, resume)
    shared = _SHARED_WORK.search(line)
    if shared and not _SHARED_STILL.search(sentence) and stem(claim.group()) not in stems(line):
        return f"The resume says \u201c{shared.group()}\u201d, not \u201c{claim.group()}\u201d."
    return ""


def overclaims(text: str, resume: str) -> list[tuple[str, str]]:
    """Every sentence that claims too much, with the reason."""
    found = []
    for paragraph in re.split(r"\n\s*\n", text.strip()):
        for sentence in _sentences(paragraph.strip()):
            if reason := overclaim(sentence, resume):
                found.append((sentence, reason))
    return found
