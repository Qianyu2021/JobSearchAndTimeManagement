from html import unescape

import httpx

from .base import (
    JobRecord,
    SourceConfigError,
    checked_job,
    get_json,
    identifier,
    iso_date,
    plain_html,
    records,
    text,
    valid_slug,
    web_url,
)


def fetch_jobs(
    slug: str, *, company: str | None = None, client: httpx.Client | None = None
) -> list[JobRecord]:
    if not valid_slug(slug):
        raise SourceConfigError("greenhouse", "invalid board slug")
    payload = get_json(
        "greenhouse",
        f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
        client=client,
        params={"content": "true"},
    )
    jobs = []
    for row in records(payload, "greenhouse", "jobs"):
        location = row.get("location")
        jobs.append(
            checked_job(
                "greenhouse",
                title=text(row.get("title")),
                company=company or text(row.get("company_name")) or slug,
                location=text(location.get("name"))
                if isinstance(location, dict)
                else "",
                url=web_url(row.get("absolute_url")),
                description=plain_html(unescape(text(row.get("content")))),
                posted_date=iso_date(row.get("first_published")),
                source_id=identifier(row.get("id")),
            )
        )
    return jobs
