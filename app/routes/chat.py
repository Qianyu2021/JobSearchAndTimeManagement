from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, StrictBool, StringConstraints

from app import ui_fixtures as job_chat_data
from app import ui_fixtures as planner_chat_data
from app import ui_fixtures as resume_data
from app import ui_fixtures as search_data
from app import ui_fixtures as skill_reads
from app.routes.common import CurrentUser, for_user, preview_call, render, require_csrf
from app.ui_fixtures import (
    LEARNING_PLANS,
)

router = APIRouter()

PLANNER_REPLY = (
    "This is a sample reply. Your message was not saved and no plan was changed."
)


class ChatMessage(BaseModel):
    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]


class ChatReply(BaseModel):
    reply: str


class Approval(BaseModel):
    approve: StrictBool


class ResumeChoice(BaseModel):
    resume_id: int | None


class MemoryEdit(BaseModel):
    text: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
        ]
        | None
    )


@router.get("/job-agent", response_class=HTMLResponse, name="job_chat")
def job_chat(request: Request, user: CurrentUser):
    return render(
        request,
        user,
        "job_chat.html",
        "Job Agent chat",
        description="Talk through your search, give feedback, and review proposed changes.",
        endpoint="post_job_message",
        shared_history=True,
        **job_chat_data.get_job_agent_state(user.id),
        jobs=search_data.list_results(user.id),
        resumes=resume_data.list_resumes(user.id),
    )


@router.post("/api/job-agent/chat", dependencies=[Depends(require_csrf)])
def post_job_message(message: ChatMessage, user: CurrentUser):
    return preview_call(
        job_chat_data.send_job_message, user.id, message.message, llm=None
    )


@router.get("/planner/chat", response_class=HTMLResponse)
def planner_chat(request: Request, user: CurrentUser):
    return render(
        request,
        user,
        "planner_chat.html",
        "Planner chat",
        description="Discuss your availability, to-dos, and study plans.",
        endpoint="post_planner_message",
        messages=planner_chat_data.get_chat(user.id),
        topics=skill_reads.get_suggestions(user.id),
        drafts=[
            row for row in for_user(LEARNING_PLANS, user.id) if row["status"] == "draft"
        ],
    )


@router.post("/api/planner/chat", dependencies=[Depends(require_csrf)])
def post_planner_message(message: ChatMessage, user: CurrentUser) -> ChatReply:
    return ChatReply(reply=PLANNER_REPLY)


@router.post(
    "/api/planner/proposals/{proposal_id}/review", dependencies=[Depends(require_csrf)]
)
def review_planner_proposal(proposal_id: int, payload: Approval, user: CurrentUser):
    return preview_call(
        planner_chat_data.resolve_proposal,
        user.id,
        proposal_id,
        approve=payload.approve,
    )


@router.post(
    "/api/job-agent/adjustments/{adjustment_id}/review",
    dependencies=[Depends(require_csrf)],
)
def review_job_adjustment(adjustment_id: int, payload: Approval, user: CurrentUser):
    return preview_call(
        job_chat_data.resolve_adjustment,
        user.id,
        adjustment_id,
        approve=payload.approve,
        llm=None,
    )


@router.post("/api/job-agent/onboarding/start", dependencies=[Depends(require_csrf)])
def start_job_onboarding(user: CurrentUser):
    return preview_call(job_chat_data.start_onboarding, user.id)


@router.post("/api/job-agent/onboarding/answer", dependencies=[Depends(require_csrf)])
def answer_job_onboarding(payload: ChatMessage, user: CurrentUser):
    return preview_call(
        job_chat_data.answer_onboarding, user.id, payload.message, llm=None
    )


@router.post("/api/job-agent/onboarding/resume", dependencies=[Depends(require_csrf)])
def choose_onboarding_resume(payload: ResumeChoice, user: CurrentUser):
    return preview_call(job_chat_data.set_onboarding_resume, user.id, payload.resume_id)


@router.post("/api/job-agent/onboarding/confirm", dependencies=[Depends(require_csrf)])
def confirm_job_onboarding(payload: Approval, user: CurrentUser):
    return preview_call(
        job_chat_data.confirm_onboarding, user.id, approve=payload.approve
    )


@router.patch(
    "/api/job-agent/memories/{memory_id}", dependencies=[Depends(require_csrf)]
)
def edit_job_memory(memory_id: int, payload: MemoryEdit, user: CurrentUser):
    return preview_call(
        job_chat_data.update_memory, user.id, memory_id, payload.text, llm=None
    )


@router.delete(
    "/api/job-agent/memories/{memory_id}", dependencies=[Depends(require_csrf)]
)
def delete_job_memory(memory_id: int, user: CurrentUser):
    return preview_call(job_chat_data.update_memory, user.id, memory_id, None, llm=None)
