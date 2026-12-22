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
    "got": "get", "gotten": "get", "learnt": "learn", "drew": "draw", "won": "win", "rose": "rise", "fell": "fall",
    "sent": "send", "spoke": "speak", "spoken": "speak", "began": "begin", "chose": "choose", "found": "find", "told": "tell",
    "analysis": "analys", "analyses": "analys", "analyse": "analys", "analyze": "analys", "analysed": "analys",
    "analyzed": "analys", "analysing": "analys", "analyzing": "analys", "people": "person", "daily": "day", "yearly": "year", "annual": "year",
    "annually": "year", "nightly": "night", "maths": "math", "enquiry": "query", "enquiries": "query", "inquiry": "query",
    "inquiries": "query",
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
    word = re.sub(r"isation(s?)$", r"ization\1", word)
    word = re.sub(r"^(hour|week|fortnight|month|quarter)ly$", r"\1", word)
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
    "cut reduce lower decrease shorten trim",
    "raise increase grow lift",
    "improve enhance",
    "look track monitor view check watch follow review examine",
    "check review verify inspect",
    "move migrate transfer",
    "answer respond reply",
    "question query",
    "problem issue",
    "error mistake",
    "show present display",
    "teach train coach tutor",
    "speak talk discuss communicate",
    "fix repair correct resolve",
    "find identify spot detect",
    "buy purchase",
    "collect gather",
    "sort organise organize arrange",
    "organise organize arrange coordinate",
    "clean tidy",
    "client customer",
    "staff employee colleague coworker",
    "pupil student",
    "child children kid",
    "serve help assist",
    "send distribute share",
    "get receive obtain gain earn achieve",
    "keep maintain",
    "give provide deliver",
    "put enter input",
    "use utilise utilize",
    "begin start",
    "several multiple various different",
    "website site",
    "photo photograph picture",
)]
_MAKERS = _roots("make create build develop produce generate")
# One way only: "made" may become "prepared", but "assembled furniture" may not become
# "developed furniture".
_ONE_WAY = [
    (_MAKERS | _roots("write"), _MAKERS | _roots("prepare compile write")),
    (_roots("prepare compile assemble"), _roots("prepare compile")),
    (_roots("make"), _roots("complete")),
]
# Being responsible for a report means making it. Being responsible for a website does not.
_OUTPUTS = _roots("report post summary newsletter minute invoice statement note schedule rota spreadsheet")
_ISSUED = _roots("make create produce generate prepare compile write")
# Plain verbs that may replace an equally vague opening, such as "Responsible for".
_LIGHT = _roots("handle complete carry provide perform conduct do")
_GIVING = _roots("provide perform conduct")
_VAGUE = _LIGHT | _roots("responsible duty task charge")
# Adding these never makes a line claim more. "To support ..." is a purpose, and is checked on its own.
_HARMLESS = _roots("use help assist support work include contribute")
_PURPOSE = re.compile(r"\bto (help|assist|support|contribute|include|work|use)\b", re.I)
_DEPARTMENTS = _roots(
    "finance planning marketing sales operations engineering product design support service legal accounting logistics "
    "procurement purchasing warehouse delivery security payroll research data it hr management"
)
_AFTER_TEAM = frozenset("and or in at on to for with by from who that which during across about".split())
_JOINT = re.compile(r"\b(?:work\w* with|together|team|group|we)\b", re.I)

# "1 hour a week" and "1 hour weekly" say the same. "A week of training" is not a rate.
_RATE_PHRASE = re.compile(
    r"(?<!\bin )(?<!\bwithin )(?<!\bfor )(?<!\bspent )\b(?:a|an|per|each|every)\s+(hour|day|night|week|fortnight|month|quarter|year)\b"
    r"(?!\s+(?:of|long|learning|working)\b)", re.I,
)
_RATE = re.compile(r"\b(?:hourly|daily|nightly|weekly|fortnightly|monthly|quarterly|yearly|annual(?:ly)?)\b", re.I)


def plain_rates(text: str) -> str:
    """The text with "a week" and "each week" written as "weekly"."""
    return _RATE_PHRASE.sub(lambda match: "daily" if match[1].lower() == "day" else match[1].lower() + "ly", text)


def rates(text: str) -> set[str]:
    return {"yearly" if rate.lower().startswith("annual") else rate.lower() for rate in _RATE.findall(plain_rates(text))}


def stems(text: str) -> set[str]:
    return {stem(word) for word in words(text)}


def covered(root: str, known: set[str]) -> bool:
    """True when ``known`` has this stem, or another word for the same thing."""
    return root in known or any(root in group and group & known for group in _GROUPS)


def _says_the_same(root: str, line: set[str], known: set[str]) -> bool:
    if covered(root, known) or any(root in into and out_of & known for out_of, into in _ONE_WAY):
        return True
    vague = bool(line & _VAGUE)
    if vague and root in _LIGHT:
        return True
    return root in _ISSUED and bool(line & _OUTPUTS) and (vague or bool(line & _roots("prepare compile")))


def new_meaning(replacement: str, exact: str, wider: str = "") -> list[str]:
    """Words in ``replacement`` that say something the sources do not.

    ``exact`` is the line being edited. ``wider`` is any further text the line may
    draw on, such as the person's own answers.
    """
    line = stems(plain_rates(exact))
    known = line | stems(wider)
    tokens = words(re.sub(r"\bas part of\b", "for", plain_rates(replacement), flags=re.I))
    roots = [stem(word) for word in tokens]
    out = []
    for at, (word, root) in enumerate(zip(tokens, roots)):
        after = tokens[at + 1] if at + 1 < len(tokens) else ""
        if word in FUNCTION or len(word) < 2 or word in out or root in _HARMLESS or _says_the_same(root, line, known):
            continue
        if root == "team" and at and roots[at - 1] in known & _DEPARTMENTS and (not after or after in _AFTER_TEAM):
            continue  # "customer service teams" are the same people as "customer service"
        if root in _GIVING and stem(after) in line:
            continue  # "provided care" is "cared"
        if root == "stakeholder" and after in ("in", "from", "across") and at + 2 < len(roots) and roots[at + 2] in known:
            continue  # "stakeholders in finance" names nobody new
        if root == "collaborat" and _JOINT.search(exact):
            continue
        out.append(word)
    said = {verb.lower() for verb in _PURPOSE.findall(f"{exact}\n{wider}")}
    out.extend(f"to {verb}" for verb in dict.fromkeys(_PURPOSE.findall(replacement)) if verb.lower() not in said and stem(verb) not in line)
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
