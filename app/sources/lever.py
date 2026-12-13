from datetime import UTC, datetime

import httpx

from .base import (
    JobRecord,
    SourceConfigError,
    checked_job,
    get_json,
    identifier,
    plain_html,
    records,
    text,
    valid_slug,
    web_url,
)


def _posted_date(value: object) -> datetime | None:
    if type(value) not in (int, float):
        return None
    try:
        return datetime.fromtimestamp(value / 1000, UTC)
    except (ValueError, OverflowError, OSError):
        return None


def fetch_jobs(
    slug: str, *, company: str | None = None, client: httpx.Client | None = None
) -> list[JobRecord]:
    if not valid_slug(slug):
        raise SourceConfigError("lever", "invalid board slug")
    payload = get_json(
        "lever",
        f"https://api.lever.co/v0/postings/{slug}",
        client=client,
        params={"mode": "json"},
    )
    jobs = []
    for row in records(payload, "lever"):
        categories = row.get("categories")
        sections = [
            text(row.get("descriptionPlain")) or plain_html(row.get("description"))
        ]
        if isinstance(row.get("lists"), list):
            for section in row["lists"]:
                if isinstance(section, dict):
                    sections.extend(
                        [text(section.get("text")), plain_html(section.get("content"))]
                    )
        sections.append(
            text(row.get("additionalPlain")) or plain_html(row.get("additional"))
        )
        jobs.append(
            checked_job(
                "lever",
                title=text(row.get("text")),
                company=company or slug,
                location=text(categories.get("location"))
                if isinstance(categories, dict)
                else "",
                url=web_url(row.get("hostedUrl")) or web_url(row.get("applyUrl")),
                description="\n\n".join(filter(None, sections)),
                posted_date=_posted_date(row.get("createdAt")),
                source_id=identifier(row.get("id")),
            )
        )
    return jobs
