from typing import Annotated

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, StringConstraints

from app.routes.common import CurrentUser, for_user, render
from app.ui_fixtures import (
    ADJUSTMENTS,
    CHAT_MESSAGES,
    JOBS,
    LEARNING_PLANS,
    MEMORIES,
    SKILL_COUNTS,
)

router = APIRouter()

JOB_REPLY = "This is a sample reply. Your message was not saved and no search was run."
PLANNER_REPLY = (
    "This is a sample reply. Your message was not saved and no plan was changed."
)


class ChatMessage(BaseModel):
    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]


class ChatReply(BaseModel):
    reply: str


@router.get("/job-agent", response_class=HTMLResponse, name="job_chat")
def job_chat(request: Request, user: CurrentUser):
    return render(
        request,
        user,
        "job_chat.html",
        "Job Agent chat",
        description="Talk through your search, give feedback, and review proposed changes.",
        endpoint="post_job_message",
        messages=[
            message
            for message in CHAT_MESSAGES
            if message["user_id"] == user.id and message["agent"] == "job"
        ],
        jobs=[job for job in JOBS if job["user_id"] == user.id],
        memories=[
            memory
            for memory in MEMORIES
            if memory["user_id"] == user.id and memory["agent"] == "job"
        ],
        adjustments=[
            adjustment for adjustment in ADJUSTMENTS if adjustment["user_id"] == user.id
        ],
    )


@router.post("/api/job-agent/chat")
def post_job_message(message: ChatMessage, user: CurrentUser) -> ChatReply:
    return ChatReply(reply=JOB_REPLY)


@router.get("/planner/chat", response_class=HTMLResponse)
def planner_chat(request: Request, user: CurrentUser):
    return render(
        request,
        user,
        "planner_chat.html",
        "Planner chat",
        description="Discuss your availability, to-dos, and study plans.",
        endpoint="post_planner_message",
        messages=[
            row for row in for_user(CHAT_MESSAGES, user.id) if row["agent"] == "planner"
        ],
        topics=[row for row in for_user(SKILL_COUNTS, user.id) if row["suggested"]],
        drafts=[
            row for row in for_user(LEARNING_PLANS, user.id) if row["status"] == "draft"
        ],
    )


@router.post("/api/planner/chat")
def post_planner_message(message: ChatMessage, user: CurrentUser) -> ChatReply:
    return ChatReply(reply=PLANNER_REPLY)
