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
        raise SourceConfigError("ashby", "invalid board slug")
    payload = get_json(
        "ashby", f"https://api.ashbyhq.com/posting-api/job-board/{slug}", client=client
    )
    jobs = []
    for row in records(payload, "ashby", "jobs"):
        if row.get("isListed") is False:
            continue
        url = web_url(row.get("jobUrl")) or web_url(row.get("applyUrl"))
        jobs.append(
            checked_job(
                "ashby",
                title=text(row.get("title")),
                company=company or slug,
                location=text(row.get("location")),
                url=url,
                description=text(row.get("descriptionPlain"))
                or plain_html(row.get("descriptionHtml")),
                posted_date=iso_date(row.get("publishedAt")),
                source_id=identifier(row.get("id")) or url,
            )
        )
    return jobs
