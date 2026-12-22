"""Finding a passage in text despite whitespace and typographic differences."""

from __future__ import annotations

import difflib
import re

_FOLD = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-", "\u2010": "-", "\u2011": "-", "\u2212": "-",
    "\u00a0": " ", "\u2009": " ", "\u202f": " ", "\t": " ", "\n": " ", "\r": " ", "\x0b": " ",
})
_IGNORED = "\u200b\u00ad\ufeff"


def fold(text: str) -> tuple[str, list[int]]:
    """Normalized text plus, for each of its characters, the source index."""
    out: list[str] = []
    index: list[int] = []
    for position, char in enumerate(text):
        if char in _IGNORED:
            continue
        char = char.translate(_FOLD)
        if char == " " and (not out or out[-1] == " "):
            continue
        out.append(char)
        index.append(position)
    return "".join(out), index


def find_span(haystack: str, needle: str) -> tuple[int, int] | None:
    """Start and end of ``needle`` in ``haystack``, on word boundaries."""
    folded, index = fold(haystack)
    target = fold(needle)[0].strip()
    if not target:
        return None
    start = folded.find(target)
    while start != -1:
        end = start + len(target)
        clean_start = start == 0 or not (folded[start - 1].isalnum() and target[0].isalnum())
        clean_end = end == len(folded) or not (folded[end].isalnum() and target[-1].isalnum())
        if clean_start and clean_end:
            return index[start], index[end - 1] + 1
        start = folded.find(target, start + 1)
    return None


def tokens(text: str) -> list[str]:
    return re.findall(r"\s+|\S+", text)


def word_changes(old: str, new: str) -> list[tuple[int, int, str]]:
    """Smallest word-level edits turning ``old`` into ``new``.

    Each item is (start, end, replacement) in ``old``. Unchanged words are left
    out, which is what lets the editors keep their original formatting.
    """
    before, after = tokens(old), tokens(new)
    offsets = [0]
    for token in before:
        offsets.append(offsets[-1] + len(token))
    matcher = difflib.SequenceMatcher(a=before, b=after, autojunk=False)
    return [
        (offsets[i1], offsets[i2], "".join(after[j1:j2]))
        for tag, i1, i2, j1, j2 in matcher.get_opcodes()
        if tag != "equal"
    ]
