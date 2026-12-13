from pathlib import Path
from typing import Annotated, Any, NamedTuple
from urllib.parse import urlsplit

from fastapi import Depends, Request
from fastapi.templating import Jinja2Templates

from app.ui_fixtures import DEMO_USER

templates = Jinja2Templates(directory=Path(__file__).resolve().parents[1] / "templates")


class DemoUser(NamedTuple):
    id: int
    display_name: str


def get_current_user() -> DemoUser:
    return DemoUser(DEMO_USER["id"], DEMO_USER["display_name"])


CurrentUser = Annotated[DemoUser, Depends(get_current_user)]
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


def render(request: Request, user: DemoUser, template: str, title: str, **context: Any):
    shared = {
        "nav": NAV,
        "current_page": request.scope["route"].name,
        "title": title,
        "user": user,
    }
    return templates.TemplateResponse(request, template, {**shared, **context})
