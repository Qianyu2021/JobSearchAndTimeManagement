from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, StringConstraints

from app import ui_fixtures as search_reads
from app import ui_fixtures as settings_data
from app import ui_fixtures as skills_data
from app.routes.common import CurrentUser, for_user, preview_call, render, require_csrf
from app.ui_fixtures import (
    ACTIVITY_LOG,
    COMPLETION_PATTERNS,
    ESTIMATE_STATS,
    LEARNING_PLANS,
    MEMORIES,
    SOURCE_STATS,
    STUDY_SESSIONS,
)

router = APIRouter()


@router.get("/skills", response_class=HTMLResponse)
def skills(request: Request, user: CurrentUser):
    sessions = for_user(STUDY_SESSIONS, user.id)
    progress = []
    for row in for_user(LEARNING_PLANS, user.id):
        if row["status"] in {"approved", "active", "done"}:
            plan_sessions = [item for item in sessions if item["plan_id"] == row["id"]]
            progress.append(
                {
                    **row,
                    "completed": sum(
                        item["status"] == "done" for item in plan_sessions
                    ),
                    "total": len(plan_sessions),
                }
            )
    return render(
        request,
        user,
        "skills.html",
        "Skills",
        **skills_data.get_skills(user.id),
        progress=progress,
    )


class SkillPreference(BaseModel):
    skill: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    preference: Literal["have", "ignore"] | None


@router.patch("/api/skills/preferences", dependencies=[Depends(require_csrf)])
def skill_preference(payload: SkillPreference, user: CurrentUser):
    return preview_call(
        skills_data.set_skill_preference, user.id, payload.skill, payload.preference
    )


@router.get("/sources", response_class=HTMLResponse)
def sources(request: Request, user: CurrentUser):
    return render(
        request,
        user,
        "sources.html",
        "Sources",
        sources=search_reads.list_sources(user.id),
        last_run=search_reads.get_latest_search_run(user.id),
    )


@router.get("/funding", response_class=HTMLResponse)
def funding(request: Request, user: CurrentUser):
    jobs = search_reads.list_results(user.id)
    companies = [
        {
            **row,
            "jobs": [job for job in jobs if job["funded_company_id"] == row["id"]],
        }
        for row in search_reads.list_funded_companies(user.id)
    ]
    return render(request, user, "funding.html", "Funding", companies=companies)


@router.get("/settings", response_class=HTMLResponse)
def settings(request: Request, user: CurrentUser):
    return render(
        request,
        user,
        "settings.html",
        "Settings",
        profile=settings_data.get_profile(user.id),
        days=("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
        entries=for_user(ACTIVITY_LOG, user.id),
    )


@router.get("/learned", response_class=HTMLResponse)
def learned(request: Request, user: CurrentUser):
    sources = {row["id"]: row for row in search_reads.list_sources(user.id)}
    stats = [
        {**row, "source": sources[row["source_id"]]}
        for row in for_user(SOURCE_STATS, user.id)
        if row["source_id"] in sources
    ]
    return render(
        request,
        user,
        "learned.html",
        "What I've learned",
        memories=for_user(MEMORIES, user.id),
        estimates=for_user(ESTIMATE_STATS, user.id),
        source_ranking=sorted(stats, key=lambda row: row["liked"], reverse=True),
        patterns=for_user(COMPLETION_PATTERNS, user.id),
        undoable=[row for row in for_user(ACTIVITY_LOG, user.id) if row["undo_data"]],
    )
