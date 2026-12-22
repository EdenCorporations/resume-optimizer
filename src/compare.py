"""One resume against several job descriptions, by keyword coverage. No model calls."""

from __future__ import annotations

from src.keywords import coverage

MAX_JOBS = 3


def run(resume: str, jobs: list[dict]) -> dict:
    """Coverage and gaps per job, plus one table of terms across all of them.

    There is no overall winner here on purpose. Coverage counts words, and only
    the person knows which job they want.
    """
    results = [{**job, "keywords": coverage(resume, job["job_description"])} for job in jobs]
    terms: dict[str, dict] = {}
    for index, result in enumerate(results):
        for row in [*result["keywords"]["matched"], *result["keywords"]["missing"]]:
            entry = terms.setdefault(row["term"].lower(), {
                "term": row["term"], "in_resume": row["in_resume"] > 0, "jobs": [None] * len(results),
            })
            entry["jobs"][index] = "required" if row["required"] else "wanted"
    rows = sorted(terms.values(), key=lambda row: (
        row["in_resume"], -sum(1 for use in row["jobs"] if use), -row["jobs"].count("required"), row["term"].lower(),
    ))
    return {
        "jobs": [
            {
                "job_title": result["job_title"], "company": result["company"], "score": result["keywords"]["score"],
                "found": len(result["keywords"]["matched"]),
                "total": len(result["keywords"]["matched"]) + len(result["keywords"]["missing"]),
                "missing_required": [row["term"] for row in result["keywords"]["missing"] if row["required"]],
                "missing_other": [row["term"] for row in result["keywords"]["missing"] if not row["required"]],
            }
            for result in results
        ],
        "terms": rows,
        "missing_everywhere": [
            row["term"] for row in rows if not row["in_resume"] and len(jobs) > 1 and all(row["jobs"])
        ],
    }
