"""Deterministic file checks. The same input always scores the same.

Student mode is for people with little work history. Projects, coursework and
internships then count as experience, one short page is normal, and nobody loses
marks for not having had three jobs.
"""

from __future__ import annotations

import re
from datetime import date

from src.keywords import coverage

SECTIONS = {
    "Experience": r"(?:professional |work |relevant |career |technical )?(?:experience|employment(?: history)?|work history|career history)",
    "Education": r"(?:education|academic (?:background|qualifications)|qualifications|education (?:and|&) \w+)",
    "Skills": r"(?:(?:technical |core |key |professional )?(?:skills|competencies|proficiencies|technologies)(?: (?:and|&) \w+)?|tech stack)",
    "Summary": r"(?:(?:professional |career |executive )?(?:summary|profile|objective)|about(?: me)?)",
}
EARLY_SECTIONS = {
    "Projects": r"(?:(?:academic|personal|selected|key|course|university|technical|relevant) )?projects?(?: experience)?",
    "Internships": r"(?:internships?|placements?|work placements?|internship experience)",
    "Coursework": r"(?:relevant )?(?:coursework|course work|modules|courses)",
    "Volunteering": r"(?:volunteer(?:ing)?(?: experience| work)?|activities(?: (?:and|&) \w+)?|leadership(?: (?:and|&) \w+)?)",
}
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<![\w/.-])\+?\(?\d[\d\s().-]{7,17}\d(?!\w)")
_LINK = re.compile(r"(?:linkedin\.com|github\.com|gitlab\.com|behance\.net|dribbble\.com|https?://|www\.)", re.I)
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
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


def _check(name: str, points: int, earned: float, detail: str, fix: str = "", line: int = 0) -> dict:
    share = earned / points
    status = "pass" if share >= 0.99 else ("warn" if share > 0 else "fail")
    return {
        "name": name, "status": status, "points": points, "earned": round(earned, 1),
        "detail": detail, "fix": fix, "line": line,
    }


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _clean(line: str) -> str:
    return line.strip().rstrip(":").strip()


def section_lines(text: str) -> dict[str, int]:
    """Section name -> number of the line holding its heading."""
    found: dict[str, int] = {}
    for number, line in enumerate(text.split("\n")):
        for name, pattern in {**SECTIONS, **EARLY_SECTIONS}.items():
            if name not in found and re.fullmatch(pattern, _clean(line), re.I):
                found[name] = number
    return found


def email_in(text: str) -> str:
    match = _EMAIL.search(text)
    return match.group() if match else ""


def phone_in(text: str) -> str:
    return next((m.strip() for m in _PHONE.findall(text) if 9 <= len(re.sub(r"\D", "", m)) <= 15), "")


def link_in(text: str) -> str:
    match = _LINK.search(text)
    return match.group() if match else ""


def _first(lines: list[str], test) -> int:
    return next((number for number, line in enumerate(lines) if test(line)), 0)


def _sections(text: str, student: bool) -> dict:
    found = section_lines(text)
    weights = {"Experience": 8, "Education": 6, "Skills": 7, "Summary": 4}
    has = {name: name in found for name in weights}
    if student:
        weights = {"Experience": 8, "Education": 8, "Skills": 7, "Summary": 2}
        has["Experience"] = any(name in found for name in ("Experience", "Projects", "Internships"))
    missing = [name for name in weights if not has[name]]
    earned = 25 - sum(weights[name] for name in missing)
    line = min(found.values(), default=0)
    if not missing:
        seen = "Education, Skills, Summary and at least one of Projects, Internships or Experience" if student \
            else "Experience, Education, Skills and Summary"
        return _check("Section headings", 25, earned, f"{seen} use standard headings.", "", line)
    names = ["Projects, Internships or Experience" if student and name == "Experience" else name for name in missing]
    return _check(
        "Section headings", 25, earned, f"No standard heading found for {_join(names)}.",
        f"Give {'it' if len(names) == 1 else 'each'} a plain heading on its own line.", line,
    )


def _contact(text: str) -> dict:
    lines = text.split("\n")
    top = "\n".join(lines[:12])
    has = {"email address": bool(email_in(text)), "phone number": bool(phone_in(top)), "profile link": bool(link_in(text))}
    weights = {"email address": 9, "phone number": 7, "profile link": 4}
    missing = [name for name, found in has.items() if not found]
    line = _first(lines, lambda row: email_in(row) or phone_in(row))
    if not missing:
        return _check("Contact details", 20, 20, "Email, phone and a profile link are present as text.", "", line)
    return _check(
        "Contact details", 20, 20 - sum(weights[name] for name in missing), f"Missing: {_join(missing)}.",
        f"Type your {_join(missing)} near the top, as text and not as an icon.", line,
    )


def _dates(text: str, student: bool) -> dict:
    ranges = _RANGE.findall(text)
    line = _first(text.split("\n"), _RANGE.search)
    if not ranges:
        if student and re.search(_ONE_DATE, text, re.I):
            return _check("Dates", 15, 11, "Dates found, but no start and end together.",
                          "Give your degree and each project a start and an end, such as Sep 2025 \u2013 Jun 2028.",
                          _first(text.split("\n"), lambda row: re.search(_ONE_DATE, row, re.I)))
        return _check("Dates", 15, 0, "No date ranges found.",
                      "Give each entry a start and end, such as Mar 2021 \u2013 Present.", line)
    styles = {next(name for name, pattern in _DATE_STYLES.items() if re.fullmatch(pattern, start, re.I)) for start, _ in ranges}
    if len(styles) > 1:
        return _check("Dates", 15, 9, f"{len(ranges)} date ranges, in mixed formats ({_join(sorted(styles))}).",
                      "Write every date the same way.", line)
    return _check("Dates", 15, 15, f"{len(ranges)} date range{'s' if len(ranges) > 1 else ''}, all written as {styles.pop()}.", "", line)


def word_count(text: str) -> int:
    return len(re.findall(r"\b[\w'\u2019&/+-]+\b", text))


def _length(text: str, pages: int | None, student: bool) -> dict:
    words = word_count(text)
    line = max((number for number, row in enumerate(text.split("\n")) if row.strip()), default=0)
    size = f"{words} words" + (f" on {pages} page{'s' if pages > 1 else ''}" if pages else "")

    def result(earned: int, note: str, fix: str = "") -> dict:
        return _check("Length", 15, earned, f"{size}{note}", fix, line)

    if student:
        if words < 100:
            return result(5, ". This is very short.", "Add a project, a course or any work you did: what you made, with what, and for whom.")
        if words > 900 or (pages or 0) > 2:
            return result(6, ". Long for an early career.", "Aim for one page. Cut school detail before you cut projects.")
        if words < 150 or words > 650 or (pages or 0) > 1:
            return result(11, ". One page of 150 to 650 words is usual at this stage.",
                          "Add a line to your strongest project." if words < 150 else "Trim it to one page.")
        return result(15, ", which suits an early career.")
    if words < 200:
        return result(4, ". This is short.", "There is little for a search to match. Say more about your recent work.")
    if words > 1200 or (pages or 0) > 3:
        return result(6, ". This is long.", "Most readers expect one or two pages. Cut the oldest roles first.")
    if words < 300 or words > 950 or (pages or 0) > 2:
        return result(11, ". Slightly outside the usual 300 to 950.", "Add detail to recent roles." if words < 300 else "Trim older roles.")
    return result(15, ", within the usual range.")


def _results(text: str, student: bool) -> dict:
    lines = text.split("\n")
    bullets = [line.lstrip("\u2022 ") for line in lines if line.startswith("\u2022")]
    line = _first(lines, lambda row: row.startswith("\u2022"))
    if len(bullets) < (2 if student else 3):
        return _check("Measurable results", 10, 5, "Too few bullet points to judge.",
                      "List what you did as bullets under each " + ("project or role." if student else "role."), line)
    strong = sum(1 for bullet in bullets if _RESULT.search(re.sub(rf"\b{_YEAR}\b", "", bullet)))
    target = 0.25 if student else 0.4
    share = strong / len(bullets)
    detail = f"{strong} of {len(bullets)} bullets include a number."
    if share >= target:
        return _check("Measurable results", 10, 10, detail, "", line)
    fix = "Real sizes count: users, records, team size, marks." if student else "Add real figures where you have them."
    return _check("Measurable results", 10, 10 * share / target, detail, fix, line)


def _layout(text: str, layout: dict) -> dict:
    found = section_lines(text)
    line = found.get("Skills") or max(found.values(), default=0)
    if layout.get("scanned"):
        return _check("Layout", 15, 0, "The resume is an image, so there is no text to read.", "Export it from the original document instead.", 0)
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
        return _check("Layout", 15, 15, "A single text column with no tables, text boxes or images.", "", line)
    return _check("Layout", 15, 15 - sum(cost for _, cost in problems),
                  "Contains " + _join([name for name, _ in problems]) + ".", "Move that content into one plain column of text.", line)


# -- career stage ----------------------------------------------------------


def _month(text: str, today: date) -> int | None:
    if re.fullmatch(_END, text, re.I):
        return today.year * 12 + today.month
    year = re.search(_YEAR, text)
    if not year:
        return None
    number = re.match(r"(\d{1,2})[/.]", text)
    name = text[:3].lower()
    month = int(number.group(1)) if number else _MONTHS.index(name) + 1 if name in _MONTHS else 1
    return int(year.group()) * 12 + month


def months_worked(text: str, today: date | None = None) -> int:
    """Months covered by dated entries outside Education, Projects and Coursework."""
    today = today or date.today()
    headings = {number: name for name, number in section_lines(text).items()}
    section = ""
    covered: set[int] = set()
    for number, line in enumerate(text.split("\n")):
        section = headings.get(number, section)
        if section in ("Education", "Projects", "Coursework", "Volunteering"):
            continue
        for start, end in _RANGE.findall(line):
            first, last = _month(start, today), _month(end, today)
            if first and last and first <= last <= today.year * 12 + 12:
                covered.update(range(first, last + 1))
    return len(covered)


def looks_early(text: str, today: date | None = None) -> bool:
    """A hint, never a decision: education is listed and dated work is under two years."""
    return "Education" in section_lines(text) and months_worked(text, today) < 24


def section_advice(text: str, student: bool) -> list[dict]:
    """What to put where. Advice only ever asks for things the person has really done."""
    found = section_lines(text)
    advice = []

    def add(section: str, note: str) -> None:
        advice.append({"section": section, "advice": note})

    if not student:
        if "Experience" in found and "Education" in found and found["Education"] < found["Experience"] and months_worked(text) >= 24:
            add("Education", "Move it below Experience. Your recent work is what this reader looks for first.")
        return advice
    if "Projects" not in found:
        add("Projects", "If you have built, researched or organised something, give it its own section. Say what it was, what you did and what you used.")
    if "Coursework" not in found:
        add("Coursework", "Under your degree, name two to four modules that this job would recognise. Only list ones you have taken.")
    if "Internships" not in found and "Experience" not in found:
        add("Internships", "Internships, placements, part-time jobs and volunteering all count. A few weeks is worth a dated entry.")
    work = min((found[name] for name in ("Experience", "Internships") if name in found), default=None)
    if "Education" in found and work is not None and found["Education"] > work and months_worked(text) < 12:
        add("Education", "Move it above your work history while it is your strongest evidence.")
    if "Projects" in found and work is not None and found["Projects"] > work and months_worked(text) < 6:
        add("Projects", "Move them above jobs that have nothing to do with this one.")
    return advice


def run(
    resume: str, job_description: str, layout: dict | None = None, pages: int | None = None, student: bool = False,
) -> dict:
    checks = [
        _contact(resume), _sections(resume, student), _dates(resume, student),
        _results(resume, student), _layout(resume, layout or {}), _length(resume, pages, student),
    ]
    earned = sum(check["earned"] for check in checks)
    return {
        "score": round(100 * earned / sum(check["points"] for check in checks)),
        "checks": checks,
        "advice": section_advice(resume, student),
        "keywords": coverage(resume, job_description),
    }
