from calendar import timegm
from datetime import UTC, datetime

import feedparser
import httpx

from .base import JobRecord, SourceDataError, checked_job, plain_html, text, web_url
from .public_web import fetch_page


def fetch_jobs(
    url: str, *, company: str | None = None, client: httpx.Client | None = None
) -> list[JobRecord]:
    response, target = fetch_page(url, "rss", client=client)
    feed = feedparser.parse(
        response.content, response_headers={"content-location": str(target)}
    )
    if not feed.version or (feed.bozo and not feed.entries):
        raise SourceDataError("rss", "expected an RSS or Atom feed")

    jobs = []
    for row in feed.entries:
        title = text(row.get("title"))
        parsed_company = text(row.get("company"))
        if not parsed_company and target.host in {
            "weworkremotely.com",
            "www.weworkremotely.com",
        }:
            prefix, separator, role = title.partition(":")
            if separator and role.strip():
                parsed_company, title = prefix.strip(), role.strip()
        link = web_url(row.get("link")) or web_url(row.get("id"))
        published = row.get("published_parsed") or row.get("created_parsed")
        content = row.get("content") or []
        description = " ".join(plain_html(part.get("value")) for part in content)
        jobs.append(
            checked_job(
                "rss",
                title=title,
                company=company or parsed_company or text(row.get("author")),
                location=text(row.get("location")) or text(row.get("region")),
                url=link,
                description=description.strip() or plain_html(row.get("summary")),
                posted_date=datetime.fromtimestamp(timegm(published), UTC)
                if published
                else None,
                source_id=text(row.get("id")) or link,
            )
        )
    return jobs
