import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

import httpx
from bs4 import BeautifulSoup

SourceType = Literal["greenhouse", "ashby", "lever", "rss", "serpapi", "careers_page"]
TIMEOUT = httpx.Timeout(15.0)
USER_AGENT = "JobPilot/0.1"


@dataclass(frozen=True, slots=True)
class JobRecord:
    title: str
    company: str
    location: str
    url: str
    description: str
    posted_date: datetime | None
    source_type: SourceType
    source_id: str


class SourceError(Exception):
    def __init__(self, source_type: SourceType, message: str):
        self.source_type = source_type
        super().__init__(f"{source_type}: {message}")


class SourceTimeout(SourceError):
    pass


class SourceRequestError(SourceError):
    pass


class SourceHTTPError(SourceRequestError):
    def __init__(self, source_type: SourceType, status_code: int):
        self.status_code = status_code
        super().__init__(source_type, f"HTTP {status_code}")


class SourceDataError(SourceError):
    pass


class SourceConfigError(SourceError):
    pass


@contextmanager
def source_client(client: httpx.Client | None):
    if client is not None:
        yield client
    else:
        with httpx.Client(trust_env=False) as owned:
            yield owned


def request(
    client: httpx.Client,
    source_type: SourceType,
    url: str | httpx.URL,
    **kwargs: Any,
) -> httpx.Response:
    headers = {"User-Agent": USER_AGENT, **kwargs.pop("headers", {})}
    try:
        response = client.get(
            url, timeout=TIMEOUT, headers=headers, follow_redirects=False, **kwargs
        )
    except httpx.TimeoutException:
        raise SourceTimeout(source_type, "request timed out") from None
    except httpx.RequestError:
        raise SourceRequestError(source_type, "request failed") from None
    return response


def require_success(
    response: httpx.Response, source_type: SourceType
) -> httpx.Response:
    if not response.is_success:
        raise SourceHTTPError(source_type, response.status_code)
    return response


def get_json(
    source_type: SourceType,
    url: str,
    *,
    client: httpx.Client | None,
    params: dict[str, str] | None = None,
) -> Any:
    with source_client(client) as http:
        response = require_success(
            request(http, source_type, url, params=params), source_type
        )
    try:
        return response.json()
    except ValueError:
        raise SourceDataError(source_type, "invalid JSON response") from None


def records(
    payload: Any, source_type: SourceType, key: str | None = None
) -> list[dict]:
    value = payload
    if key is not None:
        value = payload.get(key) if isinstance(payload, dict) else None
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise SourceDataError(source_type, "expected a list of job objects")
    return value


def valid_slug(slug: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_-]+", slug))


def text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def identifier(value: Any) -> str:
    if type(value) is int:
        return str(value)
    return text(value)


def web_url(value: Any) -> str:
    url = text(value)
    try:
        parsed = httpx.URL(url)
        if parsed.scheme in {"http", "https"} and parsed.host and not parsed.userinfo:
            return str(parsed)
    except httpx.InvalidURL:
        pass
    return ""


def plain_html(value: Any) -> str:
    document = BeautifulSoup(text(value), "html.parser")
    for tag in document(["script", "style", "noscript", "template"]):
        tag.decompose()
    return document.get_text(" ", strip=True)


def iso_date(value: Any) -> datetime | None:
    try:
        date = datetime.fromisoformat(text(value))
    except ValueError:
        return None
    return date.astimezone(UTC) if date.tzinfo else date.replace(tzinfo=UTC)


def checked_job(
    source_type: SourceType,
    *,
    title: str,
    company: str,
    location: str,
    url: str,
    description: str,
    posted_date: datetime | None,
    source_id: str,
) -> JobRecord:
    if not title or not url or not source_id:
        raise SourceDataError(
            source_type, "job is missing a title, web URL, or source ID"
        )
    return JobRecord(
        title, company, location, url, description, posted_date, source_type, source_id
    )
