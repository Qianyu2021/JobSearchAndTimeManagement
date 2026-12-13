from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app.routes.common import CurrentUser, for_user, render
from app.ui_fixtures import (
    ACTIVITY_LOG,
    COMPLETION_PATTERNS,
    ESTIMATE_STATS,
    FUNDED_COMPANIES,
    JOBS,
    LEARNING_PLANS,
    MEMORIES,
    PROFILES,
    RESUME_SUGGESTIONS,
    RESUMES,
    SEARCH_RUNS,
    SKILL_COUNTS,
    SOURCE_STATS,
    SOURCES,
    STUDY_SESSIONS,
)

router = APIRouter()


@router.get("/resume", response_class=HTMLResponse)
def resume(request: Request, user: CurrentUser):
    return render(
        request,
        user,
        "resume.html",
        "Resume",
        versions=for_user(RESUMES, user.id),
        suggestions=for_user(RESUME_SUGGESTIONS, user.id),
        jobs={row["id"]: row for row in for_user(JOBS, user.id)},
    )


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
        skills=for_user(SKILL_COUNTS, user.id),
        progress=progress,
    )


@router.get("/sources", response_class=HTMLResponse)
def sources(request: Request, user: CurrentUser):
    runs = for_user(SEARCH_RUNS, user.id)
    return render(
        request,
        user,
        "sources.html",
        "Sources",
        sources=for_user(SOURCES, user.id),
        last_run=max(runs, key=lambda run: run["date"], default=None),
    )


@router.get("/funding", response_class=HTMLResponse)
def funding(request: Request, user: CurrentUser):
    jobs = for_user(JOBS, user.id)
    sources = {row["id"]: row for row in for_user(SOURCES, user.id)}
    companies = [
        {
            **row,
            "source": sources.get(row["source_id"]),
            "jobs": [job for job in jobs if job["company"] == row["company"]],
        }
        for row in for_user(FUNDED_COMPANIES, user.id)
    ]
    return render(request, user, "funding.html", "Funding", companies=companies)


@router.get("/settings", response_class=HTMLResponse)
def settings(request: Request, user: CurrentUser):
    profiles = for_user(PROFILES, user.id)
    return render(
        request,
        user,
        "settings.html",
        "Settings",
        profile=profiles[0] if profiles else None,
        days=("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
        entries=for_user(ACTIVITY_LOG, user.id),
    )


@router.get("/learned", response_class=HTMLResponse)
def learned(request: Request, user: CurrentUser):
    sources = {row["id"]: row for row in for_user(SOURCES, user.id)}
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
        source_ranking=sorted(stats, key=lambda row: row["jobs_liked"], reverse=True),
        patterns=for_user(COMPLETION_PATTERNS, user.id),
        undoable=[row for row in for_user(ACTIVITY_LOG, user.id) if row["undo_info"]],
    )
