from calendar import timegm
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from itertools import batched
from urllib.parse import urlencode

import feedparser
import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm import LLM
from app.models import FundedCompany, SeenNews

from . import careers_page
from .base import JobRecord, SourceDataError, SourceHTTPError, plain_html, text, web_url
from .boards import Board, board_from_url, find_board
from .public_web import fetch_page

DEFAULT_FEEDS = (
    "https://techcrunch.com/category/venture/feed/",
    "https://news.crunchbase.com/feed/",
    "https://news.google.com/rss/search?"
    + urlencode({"q": 'startup raises "Series A" OR "Series B" OR "seed"'}),
)
_NEWS_BATCH_SIZE = 20
_CAREERS_WORDS = {
    "careers",
    "jobs",
    "openings",
    "open positions",
    "join us",
    "work with us",
}


@dataclass(frozen=True, slots=True)
class FundedJob:
    job: JobRecord
    funded_company_id: int
    label: str


@dataclass(frozen=True, slots=True)
class _News:
    key: str
    title: str
    summary: str
    url: str
    published_at: datetime | None

    def prompt_input(self) -> dict[str, str]:
        return {
            "item_key": self.key,
            "title": self.title,
            "summary": self.summary,
            "url": self.url,
        }


def _normalized(value: str | None) -> str:
    return " ".join((value or "").casefold().split())


def _read_news(
    feed_urls: Sequence[str], client: httpx.Client | None
) -> dict[str, _News]:
    news = {}
    for url in feed_urls:
        response, target = fetch_page(url, "rss", client=client)
        feed = feedparser.parse(
            response.content, response_headers={"content-location": str(target)}
        )
        if not feed.version or (feed.bozo and not feed.entries):
            raise SourceDataError("rss", "expected a funding RSS or Atom feed")
        for entry in feed.entries:
            title = plain_html(entry.get("title"))
            if not title:
                continue
            key = sha256(_normalized(title).encode()).hexdigest()
            published = entry.get("published_parsed") or entry.get("created_parsed")
            news.setdefault(
                key,
                _News(
                    key,
                    title,
                    plain_html(entry.get("summary"))[:1_500],
                    web_url(entry.get("link")),
                    datetime.fromtimestamp(timegm(published), UTC)
                    if published
                    else None,
                ),
            )
    return news


def _find_careers_url(website: str, client: httpx.Client | None) -> str | None:
    if board_from_url(website):
        return website
    try:
        response, target = fetch_page(website, "careers_page", client=client)
    except SourceHTTPError as exc:
        if exc.status_code in {404, 410}:
            return None
        raise
    if (
        board_from_url(str(target))
        or target.path.strip("/").split("/")[-1] in _CAREERS_WORDS
    ):
        return str(target)
    document = BeautifulSoup(response.text, "html.parser")
    for anchor in document.find_all("a", href=True):
        try:
            url = web_url(str(target.join(text(anchor.get("href")))))
        except httpx.InvalidURL:
            continue
        path = httpx.URL(url).path.strip("/").split("/") if url else []
        if url and (
            board_from_url(url)
            or _normalized(anchor.get_text(" ", strip=True)) in _CAREERS_WORDS
            or any(segment in _CAREERS_WORDS for segment in path)
        ):
            return url
    return None


def _company_jobs(
    company: FundedCompany, llm: LLM, client: httpx.Client | None
) -> list[JobRecord]:
    if company.board_type and company.board_slug:
        return Board(company.board_type, company.board_slug).fetch_jobs(
            company=company.company, client=client
        )

    if not company.careers_url:
        board = find_board(company.company, client=client)
        if board:
            jobs = board.fetch_jobs(company=company.company, client=client)
            if jobs:
                company.board_type, company.board_slug = board.source_type, board.slug
                return jobs
        if company.website:
            company.careers_url = _find_careers_url(company.website, client)
    if not company.careers_url:
        return []

    try:
        jobs = careers_page.fetch_jobs(
            company.careers_url, company=company.company, llm=llm, client=client
        )
    except SourceHTTPError as exc:
        if exc.status_code in {404, 410}:
            company.careers_url = None
            return []
        raise
    if jobs:
        board = board_from_url(company.careers_url)
        if board is None:
            boards = {board_from_url(job.url) for job in jobs}
            if len(boards) == 1:
                board = boards.pop()
        if board and all(job.source_type == board.source_type for job in jobs):
            company.board_type, company.board_slug = board.source_type, board.slug
    return jobs


def _label(company: FundedCompany) -> str:
    details = ", ".join(filter(None, (company.round, company.amount)))
    return f"Funded: {company.company}" + (f" ({details})" if details else "")


def fetch_jobs(
    session: Session,
    user_id: int,
    *,
    llm: LLM,
    feed_urls: Sequence[str] = DEFAULT_FEEDS,
    rounds: Collection[str] = (),
    industries: Collection[str] = (),
    client: httpx.Client | None = None,
) -> list[FundedJob]:
    """Classify new headlines and fetch selected companies' jobs; caller commits."""
    news = _read_news(feed_urls, client)
    allowed_rounds = {_normalized(value) for value in rounds}
    allowed_industries = {_normalized(value) for value in industries}

    def selected(round_name: str | None, industry: str | None) -> bool:
        return (not allowed_rounds or _normalized(round_name) in allowed_rounds) and (
            not allowed_industries or _normalized(industry) in allowed_industries
        )

    companies = {
        (_normalized(company.company), _normalized(company.round)): company
        for company in session.scalars(
            select(FundedCompany).where(FundedCompany.user_id == user_id)
        )
    }
    seen_rows = []
    new_companies = []
    for keys in batched(news, _NEWS_BATCH_SIZE):
        seen = set(
            session.scalars(
                select(SeenNews.item_key).where(
                    SeenNews.user_id == user_id, SeenNews.item_key.in_(keys)
                )
            )
        )
        items = [news[key].prompt_input() for key in keys if key not in seen]
        if not items:
            continue
        result = llm.complete("funding_news", items=items)
        for item in result["items"]:
            key = item["item_key"]
            seen_rows.append(SeenNews(user_id=user_id, item_key=key))
            if not item["is_funding"] or not selected(item["round"], item["industry"]):
                continue
            name = item["company"]
            identity = (_normalized(name), _normalized(item["round"]))
            if identity not in companies:
                company = FundedCompany(
                    user_id=user_id,
                    company=name,
                    round=item["round"],
                    amount=item["amount"],
                    industry=item["industry"],
                    website=web_url(item["website"]) or None,
                    announced_at=news[key].published_at,
                )
                companies[identity] = company
                new_companies.append(company)

    latest = {}
    for company in sorted(
        companies.values(),
        key=lambda row: (
            row.announced_at.replace(tzinfo=UTC).timestamp() if row.announced_at else 0
        ),
        reverse=True,
    ):
        if selected(company.round, company.industry):
            latest.setdefault(_normalized(company.company), company)
    results = [
        (company, _company_jobs(company, llm, client)) for company in latest.values()
    ]
    session.add_all([*new_companies, *seen_rows])
    session.flush()
    return [
        FundedJob(job, company.id, _label(company))
        for company, jobs in results
        for job in jobs
    ]
