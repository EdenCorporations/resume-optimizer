"""Finding blanks such as "X%" or "[number]" that must not reach an employer.

The same patterns run in the browser (they are printed into the page), so the
warning someone sees and the check that stops an export cannot disagree. Keep
them to syntax that Python and JavaScript share, and keep them narrow: an export
is refused on any match, so "N+1 queries", "C++" and "[Remote]" must pass.
"""

from __future__ import annotations

import re

_EDGE = r"(?<![A-Za-z0-9/])"
_END = r"(?![A-Za-z0-9])"
_COUNTED = (
    "percent|users|customers|clients|people|years|months|weeks|days|hours|projects|stores|employees|members|"
    "students|teams|countries|accounts|orders|tickets"
)
_ASKS = (
    "insert|your|company|employer|number|amount|percent|percentage|metric|figure|name|date|title|role|skill|"
    "result|manager|address|placeholder|fill"
)

# (pattern, flags). Flags are the letters JavaScript uses.
PATTERNS: list[tuple[str, str]] = [
    (_EDGE + r"[XxN#]{1,3}(?:\.[Xx])?\s?(?:%|percent\b)", ""),                 # X%, xx %, N%
    (_EDGE + r"[XN]\s?[-\u2013]\s?[YXNM]\s?%", ""),                             # X-Y%
    (_EDGE + r"[XN]{1,3}\+(?![A-Za-z0-9])(?!\s?\d)", ""),                       # N+ users, not N+1
    (r"[$\u00a3\u20ac\u20b9]\s?[XN#]{1,3}(?:[.,][XN#]{1,3})*(?:[kKmMbB]|bn)?" + _END, ""),  # $X, £XXk
    (_EDGE + r"X{2,}(?:\.X+)?[kKmM]?" + _END, ""),                              # XX, XXXk
    (_EDGE + r"[XN] (?=(?:" + _COUNTED + r")\b)", ""),                          # X customers
    (r"(?:^|\s)_{2,9}(?=[%+]|\s[a-z])", ""),                                   # ___ customers
    (_EDGE + r"(?:TBD|TBC)" + _END, ""),
    (r"\?{2,}", ""),
    (r"[\[<{]\s*[XNxn#?_.\u2026-]{1,9}\s*[\]>}]", ""),                           # [X], [...], <n>
    (r"[\[<{](?:[^\]>}\n@]{0,30}\b)?(?:" + _ASKS + r")\b[^\]>}\n@]{0,30}[\]>}]", "i"),  # [company name]
    (r"\bXYZ (?:company|corp|inc|ltd|corporation)\b", "i"),
    (r"\blorem ipsum\b", "i"),
]
_COMPILED = [re.compile(source, re.I if "i" in flags else 0) for source, flags in PATTERNS]


def find(text: str) -> list[dict]:
    """Every blank in ``text``: what it says, and the line it is on."""
    out = []
    for line in text.split("\n"):
        taken: list[tuple[int, int]] = []
        for pattern in _COMPILED:
            for match in pattern.finditer(line):
                start, end = match.span()
                if match.group().strip() and not any(start < right and end > left for left, right in taken):
                    taken.append((start, end))
        out.extend({"text": line[start:end].strip(), "line": line.strip()[:300]} for start, end in sorted(taken))
    return out
