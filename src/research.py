"""Optional background on the role and company from web search.

Snippets are context for the cover letter only. They are never treated as facts
about the candidate or as job requirements.
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor, wait

import httpx

from config import Settings

logger = logging.getLogger(__name__)

BUDGET_SECONDS = 12.0
PER_QUERY = 4


def _clean(text: str, limit: int) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _row(title: str, url: str, snippet: str) -> dict | None:
    if not re.match(r"https?://", url or "") or not title:
        return None
    return {"title": _clean(title, 140), "url": url[:500], "snippet": _clean(snippet, 320)}


def _brave(query: str, settings: Settings, http: httpx.Client) -> list[dict | None]:
    response = http.get(
        "https://api.search.brave.com/res/v1/web/search",
        params={"q": query, "count": PER_QUERY},
        headers={"X-Subscription-Token": settings.brave_api_key, "Accept": "application/json"},
        timeout=8.0,
    )
    response.raise_for_status()
    rows = (response.json().get("web") or {}).get("results") or []
    return [_row(r.get("title"), r.get("url"), r.get("description")) for r in rows]


def _firecrawl(query: str, settings: Settings, http: httpx.Client) -> list[dict | None]:
    response = http.post(
        "https://api.firecrawl.dev/v2/search",
        json={"query": query, "limit": PER_QUERY},
        headers={"Authorization": f"Bearer {settings.firecrawl_api_key}"},
        timeout=10.0,
    )
    response.raise_for_status()
    rows = (response.json().get("data") or {}).get("web") or []
    return [_row(r.get("title"), r.get("url"), r.get("description")) for r in rows]


def _duckduckgo(query: str, settings: Settings, http: httpx.Client) -> list[dict | None]:
    from ddgs import DDGS

    rows = DDGS(timeout=8).text(query, max_results=PER_QUERY) or []
    return [_row(r.get("title"), r.get("href"), r.get("body")) for r in rows]


def _search(query: str, settings: Settings, http: httpx.Client) -> list[dict]:
    providers = []
    if settings.brave_api_key:
        providers.append(_brave)
    if settings.firecrawl_api_key:
        providers.append(_firecrawl)
    providers.append(_duckduckgo)
    for provider in providers:
        try:
            rows = [row for row in provider(query, settings, http) if row]
        except Exception as exc:  # search is optional and its libraries raise many types
            logger.info("Search provider %s failed: %s", provider.__name__.strip("_"), type(exc).__name__)
            continue
        if rows:
            return rows
    return []


def run(job_title: str, company: str, settings: Settings, http: httpx.Client) -> dict:
    queries = {"role": f"{job_title} role responsibilities and skills"}
    if company:
        queries = {
            "company": f"{company} company mission values about",
            "news": f"{company} news announcement",
        }
    pool = ThreadPoolExecutor(max_workers=len(queries))
    futures = {pool.submit(_search, query, settings, http): name for name, query in queries.items()}
    done, _ = wait(futures, timeout=BUDGET_SECONDS)
    pool.shutdown(wait=False, cancel_futures=True)
    findings, seen = [], set()
    for future, topic in futures.items():
        for row in future.result() if future in done else []:
            if row["url"] not in seen:
                seen.add(row["url"])
                findings.append({"topic": topic, **row})
    return {"findings": findings}
