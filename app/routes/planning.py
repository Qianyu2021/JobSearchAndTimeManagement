from datetime import date, timedelta

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.routes.common import CurrentUser, for_user, render
from app.ui_fixtures import (
    ADJUSTMENTS,
    DAY_OVERRIDES,
    DEMO_DATE,
    JOBS,
    LEARNING_PLANS,
    PROFILES,
    STUDY_SESSIONS,
    TASKS,
)

router = APIRouter()


def tasks_for_user(user_id: int):
    plans = {row["id"]: row for row in for_user(LEARNING_PLANS, user_id)}
    sessions = for_user(STUDY_SESSIONS, user_id)
    labels = {
        row["id"]: (
            f"{plans[row['plan_id']]['topic']}, session {row['position']} of "
            f"{sum(item['plan_id'] == row['plan_id'] for item in sessions)}"
        )
        for row in sessions
        if row["plan_id"] in plans
    }
    return [
        {**row, "session_label": labels.get(row.get("study_session_id"))}
        for row in for_user(TASKS, user_id)
    ]


def day_context(user_id: int, day: date, tasks: list):
    day_tasks = [row for row in tasks if row["date"] == day]
    commitments = [
        {**item, "kind": "commitment"}
        for row in for_user(DAY_OVERRIDES, user_id)
        if row["date"] == day
        for item in row["commitments"]
    ]
    profiles = for_user(PROFILES, user_id)
    return {
        "day_label": day.strftime("%A, %B %d, %Y"),
        "timezone": profiles[0]["timezone"] if profiles else None,
        "timeline": sorted(
            [row for row in day_tasks if row["start_time"]] + commitments,
            key=lambda row: row["start_time"],
        ),
        "unscheduled": [row for row in day_tasks if not row["start_time"]],
    }


@router.get("/", include_in_schema=False)
def home(request: Request, user: CurrentUser):
    return RedirectResponse(request.url_for("today"))


@router.get("/today", response_class=HTMLResponse)
def today(request: Request, user: CurrentUser):
    matches = sorted(
        (row for row in for_user(JOBS, user.id) if row["status"] == "new"),
        key=lambda row: row["score"],
        reverse=True,
    )[:3]
    return render(
        request,
        user,
        "today.html",
        "Today",
        **day_context(user.id, DEMO_DATE, tasks_for_user(user.id)),
        matches=matches,
        suggestions=[
            row for row in for_user(ADJUSTMENTS, user.id) if row["status"] == "pending"
        ],
    )


@router.get("/plan", response_class=HTMLResponse)
def plan(request: Request, user: CurrentUser, day: date = DEMO_DATE):
    tasks = tasks_for_user(user.id)
    week = {}
    for offset in range(min(7, (date.max - day).days + 1)):
        date_in_week = day + timedelta(days=offset)
        week[date_in_week] = sorted(
            (
                row
                for row in tasks
                if row["date"] == date_in_week
                and row["session_label"]
                and row["start_time"]
            ),
            key=lambda row: row["start_time"],
        )
    return render(
        request,
        user,
        "plan.html",
        "Plan",
        **day_context(user.id, day, tasks),
        selected_day=day,
        week=week,
    )
