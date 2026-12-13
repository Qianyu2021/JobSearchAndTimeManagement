from typing import Any, Protocol

import httpx
from bs4 import BeautifulSoup

from .base import (
    JobRecord,
    SourceConfigError,
    SourceDataError,
    SourceError,
    checked_job,
    iso_date,
    records,
    text,
    web_url,
)
from .boards import board_from_url
from .public_web import fetch_page

_MAX_EXTRACT_TEXT = 30_000


class CareersLLM(Protocol):
    def complete(self, prompt_name: str, **inputs: Any) -> dict: ...


def _resolve(target: httpx.URL, candidate: str) -> str:
    if not candidate:
        return ""
    try:
        return web_url(str(target.join(candidate)))
    except httpx.InvalidURL:
        return ""


def fetch_jobs(
    url: str,
    *,
    company: str | None = None,
    llm: CareersLLM | None = None,
    client: httpx.Client | None = None,
) -> list[JobRecord]:
    if board := board_from_url(url):
        return board.fetch_jobs(company=company, client=client)

    response, target = fetch_page(url, "careers_page", client=client)
    if board := board_from_url(str(target)):
        return board.fetch_jobs(company=company, client=client)
    document = BeautifulSoup(response.text, "html.parser")
    for element in document.find_all(["iframe", "script", "a"]):
        link = _resolve(target, text(element.get("src") or element.get("href")))
        if board := board_from_url(link):
            return board.fetch_jobs(company=company, client=client)

    if llm is None:
        raise SourceConfigError(
            "careers_page", "no board found and no job extractor configured"
        )
    for element in document(
        ["script", "style", "noscript", "template", "nav", "footer", "header"]
    ):
        element.decompose()
    content = document.find("main") or document.body or document
    for element in content.find_all("a", href=True):
        if link := _resolve(target, text(element.get("href"))):
            element.append(f" ({link})")
    try:
        payload = llm.complete(
            "careers_jobs",
            page_text=content.get_text(" ", strip=True)[:_MAX_EXTRACT_TEXT],
            url=str(target),
        )
    except Exception as exc:
        raise SourceError("careers_page", "job extraction failed") from exc

    jobs = []
    for row in records(payload, "careers_page", "jobs"):
        job_url = _resolve(target, text(row.get("url")))
        location, description = row.get("location"), row.get("description")
        if any(
            value is not None and not isinstance(value, str)
            for value in (
                row.get("company"),
                location,
                description,
                row.get("posted_date"),
            )
        ):
            raise SourceDataError(
                "careers_page", "job extraction returned invalid field types"
            )
        date = iso_date(row.get("posted_date"))
        if row.get("posted_date") and date is None:
            raise SourceDataError(
                "careers_page", "job extraction returned an invalid posted date"
            )
        jobs.append(
            checked_job(
                "careers_page",
                title=text(row.get("title")),
                company=company or text(row.get("company")),
                location=text(location),
                url=job_url,
                description=text(description),
                posted_date=date,
                source_id=job_url,
            )
        )
    return jobs
