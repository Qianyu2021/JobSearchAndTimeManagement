from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse

from app.routes.common import CurrentUser, render
from app.ui_fixtures import JOB_STATUSES, JOBS, RESUME_MATCHES

router = APIRouter()


@router.get("/jobs", response_class=HTMLResponse)
def jobs(
    request: Request,
    user: CurrentUser,
    min_score: int = Query(0, ge=0, le=100),
    status: str = "",
    source: str = "",
):
    new_matches = [job for job in JOBS if job["user_id"] == user.id]
    matches = [
        job
        for job in new_matches
        if job["score"] >= min_score
        and (not status or job["status"] == status)
        and (not source or job["source_type"] == source)
    ]
    return render(
        request,
        user,
        "jobs.html",
        "Jobs",
        jobs=sorted(matches, key=lambda job: job["score"], reverse=True),
        resume_matches={
            match["job_id"]: match
            for match in RESUME_MATCHES
            if match["user_id"] == user.id
        },
        statuses=JOB_STATUSES,
        sources=sorted({job["source_type"] for job in new_matches}),
        min_score=min_score,
        status=status,
        source=source,
    )
