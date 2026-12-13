import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, StringConstraints

from app import ui_fixtures as job_agent
from app import ui_fixtures as planner_agent
from app import ui_fixtures as resume_reads
from app import ui_fixtures as search_reads
from app import ui_fixtures as skill_reads
from app.routes.common import CurrentUser, preview_call, render, require_csrf
from app.ui_fixtures import JOB_STATUSES

router = APIRouter()
actions = APIRouter(dependencies=[Depends(require_csrf)])
JobStatus = Literal[
    "new", "interested", "applied", "interview", "offer", "rejected", "dismissed"
]


class Feedback(BaseModel):
    feedback: Literal["like", "dislike"]
    reason: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None
    ) = None


class StatusChange(BaseModel):
    status: JobStatus


def experience_gap(requirement, experience):
    number = re.match(r"^\s*(\d+(?:\.\d+)?)", requirement or "")
    if number and experience is not None and float(number[1]) > experience:
        return f"Asks {requirement}; your resume shows {experience:g}."
    return None


@router.get("/jobs", response_class=HTMLResponse)
def jobs(
    request: Request,
    user: CurrentUser,
    min_score: int = Query(0, ge=0, le=100),
    status: str = "",
    source: str = "",
):
    new_matches = search_reads.list_results(user.id)
    matches = [
        job
        for job in new_matches
        if job["score"] >= min_score
        and (not status or job["status"] == status)
        and (not source or job["source_type"] == source.lower())
    ]
    active_resume = resume_reads.get_resume(user.id)
    experience = active_resume["years_experience"] if active_resume else None
    return render(
        request,
        user,
        "jobs.html",
        "Jobs",
        jobs=[
            {
                **job,
                "experience_gap": experience_gap(job["years_required"], experience),
                "missing_skills": skill_reads.get_job_missing_skills(user.id, job["id"])
                or [],
            }
            for job in matches
        ],
        funding={row["id"]: row for row in search_reads.list_funded_companies(user.id)},
        resume_matches={
            job["id"]: resume_reads.get_resume_match(user.id, job["id"])
            for job in matches
        },
        statuses=JOB_STATUSES,
        sources=sorted(
            {job["source_type"] for job in new_matches if job["source_type"]}
        ),
        min_score=min_score,
        status=status,
        source=source.lower(),
    )


@actions.post("/api/jobs/{job_id}/feedback")
def job_feedback(job_id: int, payload: Feedback, user: CurrentUser):
    return preview_call(
        job_agent.record_feedback,
        user.id,
        job_id,
        payload.feedback,
        llm=None,
        reason=payload.reason or None,
    )


@actions.patch("/api/jobs/{job_id}/status")
def job_status(job_id: int, payload: StatusChange, user: CurrentUser):
    if payload.status == "applied":
        return preview_call(resume_reads.record_resume_application, user.id, job_id)
    return preview_call(
        search_reads.update_job_status, user.id, job_id, status=payload.status
    )


@actions.post("/api/jobs/{job_id}/apply-task")
def create_apply_task(job_id: int, user: CurrentUser):
    return preview_call(planner_agent.add_apply_task, user.id, job_id)


router.include_router(actions)
