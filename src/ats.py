"""Deterministic tracking-system checks. The same input always scores the same."""

from __future__ import annotations

import re

from src.keywords import coverage

SECTIONS = {
    "Experience": r"(?:professional |work |relevant |career |technical )?(?:experience|employment(?: history)?|work history|career history)",
    "Education": r"(?:education|academic (?:background|qualifications)|qualifications|education (?:and|&) \w+)",
    "Skills": r"(?:(?:technical |core |key |professional )?(?:skills|competencies|proficiencies|technologies)(?: (?:and|&) \w+)?|tech stack)",
    "Summary": r"(?:(?:professional |career |executive )?(?:summary|profile|objective)|about(?: me)?)",
}
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<![\w/.-])\+?\(?\d[\d\s().-]{7,17}\d(?!\w)")
_LINK = re.compile(r"(?:linkedin\.com|github\.com|gitlab\.com|behance\.net|dribbble\.com|https?://|www\.)", re.I)
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_YEAR = r"(?:19|20)\d{2}"
_END = r"(?:present|current|now|ongoing|today)"
_DATE_STYLES = {
    "Month YYYY": rf"{_MONTH},? {_YEAR}",
    "MM/YYYY": rf"(?:0?[1-9]|1[0-2])[/.]{_YEAR}",
    "YYYY": _YEAR,
}
_ONE_DATE = "|".join(f"(?:{style})" for style in _DATE_STYLES.values())
_RANGE = re.compile(rf"({_ONE_DATE})\s*(?:-|\u2013|\u2014|to|until)\s*({_ONE_DATE}|{_END})", re.I)
_RESULT = re.compile(r"\d|\b(?:doubled|tripled|halved|quadrupled)\b", re.I)


def _check(name: str, points: int, earned: float, detail: str) -> dict:
    share = earned / points
    status = "pass" if share >= 0.99 else ("warn" if share > 0 else "fail")
    return {"name": name, "status": status, "points": points, "earned": round(earned, 1), "detail": detail}


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _sections(text: str) -> dict:
    lines = [line.strip().rstrip(":").strip() for line in text.split("\n")]
    missing = [
        name for name, pattern in SECTIONS.items()
        if not any(re.fullmatch(pattern, line, re.I) for line in lines)
    ]
    weights = {"Experience": 8, "Education": 6, "Skills": 7, "Summary": 4}
    earned = 25 - sum(weights[name] for name in missing)
    detail = (
        f"No standard heading found for {_join(missing)}." if missing
        else "Experience, Education, Skills and Summary all use standard headings."
    )
    return _check("Section headings", 25, earned, detail)


def _contact(text: str) -> dict:
    top = "\n".join(text.split("\n")[:12])
    has = {
        "email address": bool(_EMAIL.search(text)),
        "phone number": any(9 <= len(re.sub(r"\D", "", m)) <= 15 for m in _PHONE.findall(top)),
        "profile link": bool(_LINK.search(text)),
    }
    weights = {"email address": 9, "phone number": 7, "profile link": 4}
    missing = [name for name, found in has.items() if not found]
    detail = f"Missing: {_join(missing)}." if missing else "Email, phone and a profile link are present as text."
    return _check("Contact details", 20, 20 - sum(weights[name] for name in missing), detail)


def _dates(text: str) -> dict:
    ranges = _RANGE.findall(text)
    if not ranges:
        return _check("Dates", 15, 0, "No date ranges found. Give each role a start and end, such as Mar 2021 \u2013 Present.")
    styles = set()
    for start, _ in ranges:
        styles.add(next(name for name, pattern in _DATE_STYLES.items() if re.fullmatch(pattern, start, re.I)))
    if len(styles) > 1:
        return _check("Dates", 15, 9, f"{len(ranges)} date ranges found, but in mixed formats ({_join(sorted(styles))}). Use one.")
    return _check("Dates", 15, 15, f"{len(ranges)} date range{'s' if len(ranges) > 1 else ''}, all written as {styles.pop()}.")


def _length(text: str, pages: int | None) -> dict:
    words = len(re.findall(r"\b[\w'\u2019&/+-]+\b", text))
    size = f"{words} words" + (f" on {pages} page{'s' if pages > 1 else ''}" if pages else "")
    if words < 200:
        return _check("Length", 15, 4, f"{size}. This is short: there may be little for a search to match.")
    if words > 1200 or (pages or 0) > 3:
        return _check("Length", 15, 6, f"{size}. Most readers expect one or two pages.")
    if words < 300 or words > 950 or (pages or 0) > 2:
        return _check("Length", 15, 11, f"{size}. Slightly outside the usual 300 to 950 words.")
    return _check("Length", 15, 15, f"{size}, within the usual range.")


def _results(text: str) -> dict:
    bullets = [line.lstrip("\u2022 ") for line in text.split("\n") if line.startswith("\u2022")]
    if len(bullets) < 3:
        return _check("Measurable results", 10, 5, "Too few bullet points to judge. List achievements as bullets under each role.")
    strong = sum(1 for bullet in bullets if _RESULT.search(re.sub(rf"\b{_YEAR}\b", "", bullet)))
    share = strong / len(bullets)
    detail = f"{strong} of {len(bullets)} bullet points include a number."
    if share >= 0.4:
        return _check("Measurable results", 10, 10, detail)
    return _check("Measurable results", 10, 10 * share / 0.4, detail + " Add real figures where you have them.")


def _layout(layout: dict) -> dict:
    if layout.get("scanned"):
        return _check("Layout", 15, 0, "The resume is an image. Most tracking systems will see a blank page.")
    problems = []
    if layout.get("columns"):
        problems.append(("side-by-side columns, which can be read out of order", 6))
    if layout.get("text_boxes"):
        problems.append(("text boxes, which some systems skip", 5))
    if layout.get("tables"):
        problems.append(("tables, which some systems flatten", 3))
    if layout.get("images"):
        problems.append(("images, whose text cannot be read", 2))
    if not problems:
        return _check("Layout", 15, 15, "A single text column with no tables, text boxes or images.")
    return _check("Layout", 15, 15 - sum(cost for _, cost in problems), "Contains " + _join([name for name, _ in problems]) + ".")


def run(resume: str, job_description: str, layout: dict | None = None, pages: int | None = None) -> dict:
    checks = [
        _sections(resume), _contact(resume), _dates(resume),
        _length(resume, pages), _layout(layout or {}), _results(resume),
    ]
    earned = sum(check["earned"] for check in checks)
    return {
        "score": round(100 * earned / sum(check["points"] for check in checks)),
        "checks": checks,
        "keywords": coverage(resume, job_description),
    }
