from datetime import date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, StrictBool

from app import ui_fixtures as job_agent_data
from app import ui_fixtures as job_reads
from app import ui_fixtures as planner_reads
from app import ui_fixtures as task_actions
from app.routes.common import CurrentUser, for_user, preview_call, render, require_csrf
from app.services import twenty_fifth as hour
from app.ui_fixtures import (
    DEMO_DATE,
    LEARNING_PLANS,
    STUDY_SESSIONS,
)

router = APIRouter()


def study_labels(user_id: int) -> dict[int, str]:
    plans = {row["id"]: row for row in for_user(LEARNING_PLANS, user_id)}
    sessions = for_user(STUDY_SESSIONS, user_id)
    return {
        row["id"]: (
            f"{plans[row['plan_id']]['topic']}, session {row['position']} of "
            f"{sum(item['plan_id'] == row['plan_id'] for item in sessions)}"
        )
        for row in sessions
        if row["plan_id"] in plans
    }


def timed_row(row: dict) -> dict:
    return {
        **row,
        "start_time": datetime.fromisoformat(row["start"]).strftime("%H:%M"),
        "end_time": datetime.fromisoformat(row["end"]).strftime("%H:%M"),
    }


def day_context(plan: dict):
    scheduled = [timed_row(row) for row in plan["scheduled"]]
    commitments = [
        {**timed_row(row), "kind": "commitment"} for row in plan["commitments"]
    ]
    return {
        "day_label": date.fromisoformat(plan["date"]).strftime("%A, %B %d, %Y"),
        "timezone": plan["timezone"],
        "timeline": sorted(
            scheduled + commitments,
            key=lambda row: datetime.fromisoformat(row["start"]),
        ),
        "unscheduled": plan["unscheduled"],
    }


@router.get("/", include_in_schema=False)
def home(request: Request, user: CurrentUser):
    return RedirectResponse(request.url_for("today"))


@router.get("/today", response_class=HTMLResponse)
def today(request: Request, user: CurrentUser):
    matches = [
        row for row in job_reads.list_results(user.id) if row["status"] == "new"
    ][:3]
    return render(
        request,
        user,
        "today.html",
        "Today",
        mission=hour.mission(DEMO_DATE),
        **day_context(planner_reads.get_day_plan(user.id, DEMO_DATE)),
        study_labels=study_labels(user.id),
        matches=matches,
        suggestions=[
            row
            for row in job_agent_data.get_job_agent_state(user.id)["adjustments"]
            if row["status"] == "pending"
        ],
    )


@router.get("/plan", response_class=HTMLResponse)
def plan(
    request: Request,
    user: CurrentUser,
    day: Annotated[date, Query(le=date.max - timedelta(days=6))] = DEMO_DATE,
):
    week = {
        date.fromisoformat(row["date"]): [timed_row(task) for task in row["study"]]
        for row in planner_reads.get_week_study(user.id, day)
    }
    return render(
        request,
        user,
        "plan.html",
        "Plan",
        **day_context(planner_reads.get_day_plan(user.id, day)),
        study_labels=study_labels(user.id),
        selected_day=day,
        week=week,
    )


class TaskCompletion(BaseModel):
    done: StrictBool


@router.patch("/api/tasks/{task_id}/completion", dependencies=[Depends(require_csrf)])
def task_completion(task_id: int, payload: TaskCompletion, user: CurrentUser):
    return preview_call(task_actions.set_task_done, user.id, task_id, done=payload.done)
