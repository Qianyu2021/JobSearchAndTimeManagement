from pathlib import Path
from secrets import compare_digest
from typing import Annotated, Any, NamedTuple
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request
from fastapi.templating import Jinja2Templates

from app.ui_fixtures import DEMO_USER, PreviewConflict, PreviewError

templates = Jinja2Templates(directory=Path(__file__).resolve().parents[1] / "templates")


class DemoUser(NamedTuple):
    id: int
    display_name: str


def get_current_user() -> DemoUser:
    return DemoUser(DEMO_USER["id"], DEMO_USER["display_name"])


CurrentUser = Annotated[DemoUser, Depends(get_current_user)]
SOURCE_LABELS = {
    "ashby": "Ashby",
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "rss": "RSS",
    "serpapi": "Google Jobs",
    "careers_page": "Careers page",
    "funding": "Funding",
}
NAV = (
    ("Plan", (("today", "Today"), ("plan", "Plan"), ("planner_chat", "Planner chat"))),
    (
        "Search",
        (
            ("jobs", "Jobs"),
            ("job_chat", "Job Agent chat"),
            ("resume", "Resume"),
            ("skills", "Skills"),
            ("sources", "Sources"),
            ("funding", "Funding"),
        ),
    ),
    ("Workspace", (("settings", "Settings"), ("learned", "What I've learned"))),
)


def for_user(records: tuple[dict[str, Any], ...], user_id: int) -> list[dict[str, Any]]:
    return [record for record in records if record["user_id"] == user_id]


def posting_link(url: str | None) -> str | None:
    if not url or any(c.isspace() or ord(c) < 32 or c == "\\" for c in url):
        return None
    try:
        parts = urlsplit(url)
        if (
            parts.scheme in {"http", "https"}
            and parts.hostname
            and parts.username is None
        ):
            return url
    except ValueError:
        return None
    return None


templates.env.filters["external_link"] = posting_link
templates.env.filters["source_label"] = lambda source: SOURCE_LABELS.get(
    source, source or ""
)


def require_csrf(request: Request) -> None:
    origin = request.headers.get("origin")
    expected_origin = f"{request.url.scheme}://{request.url.netloc}"
    if request.headers.get("sec-fetch-site") == "cross-site" or (
        origin is not None and origin != expected_origin
    ):
        raise HTTPException(403, "Cross-origin write denied")
    # Step 10 sets this from the signed session and requires it for authenticated writes.
    expected_token = getattr(request.state, "csrf_token", None)
    token = request.headers.get("x-csrf-token", "")
    if expected_token is not None and not compare_digest(
        token.encode(), expected_token.encode()
    ):
        raise HTTPException(403, "Missing or invalid CSRF token")


def preview_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except PreviewConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except PreviewError as exc:
        raise HTTPException(404, str(exc)) from exc


def render(request: Request, user: DemoUser, template: str, title: str, **context: Any):
    shared = {
        "nav": NAV,
        "current_page": request.scope["route"].name,
        "title": title,
        "csrf_token": getattr(request.state, "csrf_token", ""),
        "user": user,
    }
    return templates.TemplateResponse(request, template, {**shared, **context})
