import logging
import os
import re
import time

import httpx
from langchain_core.tools import tool

log = logging.getLogger(__name__)

ADZUNA_URL = "https://api.adzuna.com/v1/api/jobs/{country}/search/{page}"
ADZUNA_COUNTRIES = {
    "at", "au", "be", "br", "ca", "ch", "de", "es", "fr", "gb",
    "in", "it", "mx", "nl", "nz", "pl", "sg", "us", "za",
}
PAGE_SIZE = 50
MAX_PAGES = 4


class AdzunaError(Exception):
    pass


def _get(client: httpx.Client, url: str, params: dict) -> dict:
    # Adzuna's free tier returns 429 when bursting; a short exponential backoff
    # is enough to get through a few pages per query.
    delay = 1.0
    for attempt in range(4):
        try:
            resp = client.get(url, params=params)
        except httpx.TimeoutException:
            log.warning("adzuna timeout (attempt %d)", attempt + 1)
        else:
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code != 429 and resp.status_code < 500:
                raise AdzunaError(f"adzuna returned {resp.status_code}: {resp.text[:200]}")
            log.warning("adzuna %d (attempt %d)", resp.status_code, attempt + 1)
        time.sleep(delay)
        delay *= 2
    raise AdzunaError("adzuna unavailable after 4 attempts (timeouts or rate limiting)")


def _slim(job: dict, query: str) -> dict:
    return {
        "id": str(job.get("id")),
        "title": job.get("title", "").strip(),
        "company": (job.get("company") or {}).get("display_name", "").strip(),
        "location": (job.get("location") or {}).get("display_name", ""),
        "created": job.get("created", ""),
        "description": job.get("description", ""),
        "salary_min": job.get("salary_min"),
        "salary_max": job.get("salary_max"),
        # "1" means Adzuna estimated the salary itself; it was not in the ad.
        "salary_predicted": str(job.get("salary_is_predicted", "0")) == "1",
        "contract_time": job.get("contract_time"),
        # redirect_url carries our app_id as utm_source; keep only the path.
        "url": job.get("redirect_url", "").split("?")[0],
        "query": query,
    }


def fetch_jobs(what: str, country: str, where: str = "", max_days_old: int = 30, pages: int = 2) -> dict:
    """Fetch up to pages * 50 postings from Adzuna for one title/location query."""
    country = country.lower()
    if country not in ADZUNA_COUNTRIES:
        raise AdzunaError(f"adzuna does not cover country '{country}'")
    app_id, app_key = os.getenv("ADZUNA_APP_ID"), os.getenv("ADZUNA_APP_KEY")
    if not app_id or not app_key:
        raise AdzunaError("ADZUNA_APP_ID / ADZUNA_APP_KEY are not set")

    params = {
        "app_id": app_id,
        "app_key": app_key,
        "results_per_page": PAGE_SIZE,
        "what": what,
        "max_days_old": max_days_old,
        "content-type": "application/json",
    }
    if where:
        params["where"] = where

    postings, total = [], 0
    with httpx.Client(timeout=20) as client:
        for page in range(1, min(pages, MAX_PAGES) + 1):
            data = _get(client, ADZUNA_URL.format(country=country, page=page), params)
            total = data.get("count", 0)
            results = data.get("results", [])
            postings.extend(_slim(j, what) for j in results)
            if len(results) < PAGE_SIZE:
                break
    log.info("adzuna '%s' in '%s' (%s): %d returned, %d available", what, where or "*", country, len(postings), total)
    return {"total_available": total, "postings": postings}


@tool
def search_jobs(what: str, country: str, where: str = "", max_days_old: int = 30, pages: int = 2) -> dict:
    """Search live job postings on Adzuna.

    Args:
        what: job title or keywords, e.g. "data analyst".
        country: two-letter Adzuna country code (in, us, gb, ca, au, de, ...).
        where: city or region; empty string searches the whole country.
        max_days_old: only postings created in the last N days.
        pages: pages of 50 results to fetch, 1-4.
    """
    try:
        return fetch_jobs(what, country, where, max_days_old, pages)
    except AdzunaError as e:
        return {"error": str(e), "total_available": 0, "postings": []}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def dedupe_postings(postings: list[dict]) -> list[dict]:
    # The same ad is often syndicated under several Adzuna ids with only
    # punctuation or casing differences ("Sr. Data Analyst" / "Sr Data Analyst"),
    # so a second pass keys on normalized title + company + location.
    seen_ids, seen_keys, out = set(), set(), []
    for p in postings:
        key = (_norm(p["title"]), _norm(p["company"]), _norm(p["location"]))
        if p["id"] in seen_ids or key in seen_keys:
            continue
        seen_ids.add(p["id"])
        seen_keys.add(key)
        out.append(p)
    return out
