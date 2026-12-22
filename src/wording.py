"""Word-level comparisons shared by the honesty checks and the interface.

Everything here is plain code: rough stems, small groups of words that mean the
same thing in a resume, where an added word came from, and which sentence of the
job description an edit answers.
"""

from __future__ import annotations

import re

from src.keywords import _SOFT, _count, find_terms, job_sentences

_WORD = re.compile(r"[^\W\d_]+(?:['\u2019][^\W\d_]+)?")
_IRREGULAR = {
    "made": "make", "did": "do", "done": "do", "doing": "do", "does": "do", "ran": "run", "wrote": "write", "written": "write",
    "built": "build", "led": "lead", "grew": "grow", "grown": "grow", "sold": "sell", "taught": "teach", "bought": "buy",
    "kept": "keep", "held": "hold", "gave": "give", "given": "give", "took": "take", "taken": "take", "met": "meet",
    "sent": "send", "spoke": "speak", "spoken": "speak", "began": "begin", "chose": "choose", "found": "find", "told": "tell",
    "analysis": "analys", "analyses": "analys", "analyse": "analys", "analyze": "analys", "analysed": "analys",
    "analyzed": "analys", "analysing": "analys", "analyzing": "analys", "people": "person",
}
FUNCTION = frozenset(
    "a an the and or of in on at to for with by from as that which who whom whose this these those it its their his her our my "
    "your is are was were be been being has have had having do does did doing so than then when while where how what into onto "
    "between within during through via per across both also there they them we us i you he she him me such up out off".split()
)

def words(text: str) -> list[str]:
    return [match.lower().replace("\u2019", "'") for match in _WORD.findall(text)]


def stem(word: str) -> str:
    """A rough stem: good enough to see that "reporting" and "reports" are one word."""
    word = word.lower().replace("\u2019", "'")
    word = re.sub(r"'s?$", "", word)
    if word in _IRREGULAR:
        word = _IRREGULAR[word]
    elif word.endswith(("ies", "ied")) and len(word) > 4:
        word = word[:-3] + "y"
    elif word.endswith("ing") and (len(word) > 5 or word == "using"):
        word = word[:-3]
    elif word.endswith("ed") and len(word) > 3:
        word = word[:-2]
    elif word.endswith("s") and not word.endswith(("ss", "us", "is")) and len(word) > 3:
        word = word[:-1]
    word = word[:-1] if word.endswith("e") and len(word) > 2 else word
    if len(word) > 3 and word[-1] == word[-2]:
        word = word[:-1]
    return word


def _roots(plain: str) -> frozenset[str]:
    return frozenset(stem(word) for word in plain.split())


# Swapping one of these for another keeps the claim the same size.
_GROUPS = [_roots(group) for group in (
    "make create build develop produce assemble compile prepare write",
    "cut reduce lower decrease shorten trim",
    "raise increase grow lift",
    "look track monitor view check watch follow",
    "move migrate transfer",
    "answer respond reply",
    "show present display",
    "teach train coach",
    "speak talk discuss",
    "fix repair correct",
    "buy purchase",
    "collect gather",
    "sort organise organize arrange",
    "clean tidy",
    "client customer",
    "serve help assist",
)]
# Plain verbs that may replace an equally vague opening, such as "Responsible for".
_LIGHT = _roots("produce prepare run handle complete carry make provide perform conduct")
_VAGUE = _LIGHT | _roots("responsible duty task do create charge")
# Adding these never makes a line claim more.
_HARMLESS = _roots("use help assist support work stakeholder include contribute")


def stems(text: str) -> set[str]:
    return {stem(word) for word in words(text)}


def new_meaning(replacement: str, exact: str, wider: str = "") -> list[str]:
    """Words in ``replacement`` that say something the sources do not.

    ``exact`` is the line being edited. ``wider`` is any further text the line may
    draw on, such as the person's own answers.
    """
    line = stems(exact)
    known = line | stems(wider)
    vague = bool(line & _VAGUE)
    out = []
    for word in dict.fromkeys(words(replacement)):
        root = stem(word)
        if word in FUNCTION or len(word) < 2 or root in known or root in _HARMLESS:
            continue
        if vague and root in _LIGHT:
            continue
        if any(root in group and group & known for group in _GROUPS):
            continue
        out.append(word)
    return out


def origins(replacement: str, exact: str, resume: str, job: str, answers: str = "") -> list[str]:
    """Where each space-separated word of ``replacement`` came from.

    One of ``same``, ``resume``, ``answer``, ``job`` or ``grammar`` per word, in order.
    """
    kept = {token.lower().strip(".,;:()") for token in exact.split()}
    mine, theirs, said = stems(resume), stems(job), stems(answers)
    out = []
    for token in replacement.split():
        bare = token.lower().strip(".,;:()")
        parts = words(token)
        roots = {stem(word) for word in parts if word not in FUNCTION}
        if bare in kept:
            out.append("same")
        elif not roots:
            out.append("grammar" if parts or not re.search(r"\d", token) else ("answer" if bare in answers.lower() else "resume"))
        elif roots <= mine:
            out.append("resume")
        elif roots <= mine | said:
            out.append("answer")
        elif roots <= mine | theirs:
            out.append("job")
        else:
            out.append("grammar")
    return out


class JobQuotes:
    """Finds the sentence of one job description that a resume line answers."""

    def __init__(self, job: str):
        terms = find_terms(job)
        self._rows = [
            (sentence, {name for name, names in terms.items() if _count(names, sentence)},
             {stem(word) for word in words(sentence) if word not in FUNCTION and len(word) > 3})
            for sentence in job_sentences(job) if len(sentence) >= 12 and " " in sentence
        ]
        self._terms = terms

    def find(self, line: str) -> str:
        """The exact sentence, or an empty string when nothing clearly matches."""
        mine = stems(line)
        best, top = "", 0.0
        for sentence, terms, roots in self._rows:
            shared = [name for name in terms if _count(self._terms[name], line)]
            score = sum(1.0 if name in _SOFT else 3.0 for name in shared) + len(roots & mine)
            if score > top:
                best, top = sentence, score
        return best if top >= 3 else ""
