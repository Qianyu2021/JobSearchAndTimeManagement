import re
from datetime import UTC, datetime, timedelta

import httpx

from .base import (
    JobRecord,
    SourceConfigError,
    SourceDataError,
    checked_job,
    get_json,
    records,
    text,
    web_url,
)

_AGGREGATORS = {
    "careerbuilder.com",
    "dice.com",
    "glassdoor.com",
    "indeed.com",
    "linkedin.com",
    "monster.com",
    "simplyhired.com",
    "talent.com",
    "ziprecruiter.com",
}
_HOSTED_ATS = {
    "ashbyhq.com",
    "greenhouse.io",
    "lever.co",
    "myworkdayjobs.com",
    "smartrecruiters.com",
}


def _host_matches(host: str, domains: set[str]) -> bool:
    return any(host == domain or host.endswith(f".{domain}") for domain in domains)


def _apply_url(row: dict, company: str) -> str:
    options = row.get("apply_options")
    company_key = re.sub(r"[^a-z0-9]", "", company.casefold())
    candidates: list[tuple[int, str]] = []
    for option in options if isinstance(options, list) else []:
        if not isinstance(option, dict) or not (url := web_url(option.get("link"))):
            continue
        host = httpx.URL(url).host.lower()
        label_key = re.sub(r"[^a-z0-9]", "", text(option.get("title")).casefold())
        if _host_matches(host, _AGGREGATORS):
            priority = 3
        elif company_key and (
            company_key == label_key or company_key in host.split(".")
        ):
            priority = 0
        elif _host_matches(host, _HOSTED_ATS):
            priority = 1
        else:
            priority = 2
        candidates.append((priority, url))
    if candidates:
        return min(candidates, key=lambda candidate: candidate[0])[1]
    return web_url(row.get("share_link"))


def _posted_date(value: str, now: datetime) -> datetime | None:
    match = re.fullmatch(r"(\d{1,3}) (hour|day|week|month)s? ago", value.casefold())
    if not match:
        return None
    count, unit = match.groups()
    if unit == "hour":
        return now - timedelta(hours=int(count))
    days = {"day": 1, "week": 7, "month": 30}
    return now - timedelta(days=int(count) * days[unit])


def fetch_jobs(
    query: str,
    *,
    api_key: str,
    location: str | None = None,
    client: httpx.Client | None = None,
) -> list[JobRecord]:
    if not text(api_key) or not text(query):
        raise SourceConfigError("serpapi", "a search query and API key are required")
    params = {"engine": "google_jobs", "q": query, "api_key": api_key}
    if location:
        params["location"] = location
    payload = get_json(
        "serpapi", "https://serpapi.com/search.json", client=client, params=params
    )
    if not isinstance(payload, dict):
        raise SourceDataError("serpapi", "expected a search response object")
    if error := text(payload.get("error")):
        if "hasn't returned any results" in error.casefold() and not payload.get(
            "jobs_results"
        ):
            return []
        raise SourceDataError("serpapi", "the search API rejected the request")
    now = datetime.now(UTC)
    jobs = []
    for row in records(payload, "serpapi", "jobs_results"):
        company = text(row.get("company_name"))
        url = _apply_url(row, company)
        detected = row.get("detected_extensions")
        posted = text(detected.get("posted_at")) if isinstance(detected, dict) else ""
        jobs.append(
            checked_job(
                "serpapi",
                title=text(row.get("title")),
                company=company,
                location=text(row.get("location")),
                url=url,
                description=text(row.get("description")),
                posted_date=_posted_date(posted, now),
                source_id=text(row.get("job_id")) or url,
            )
        )
    return jobs
