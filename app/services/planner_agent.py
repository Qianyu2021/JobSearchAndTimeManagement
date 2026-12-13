from datetime import UTC, date, datetime, time

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db import get_engine
from app.llm import LLM
from app.models import ChatMessage, DayOverride, Job, Profile, Task, User
from app.services.planner import local_today
from app.services.planner_store import day_view, rebuild_in_session

INTERVIEW_QUESTIONS = (
    "What hours can you work on job search each weekday?",
    "Which of those hours are available for study?",
    "What recurring commitments should I plan around?",
    "What is your time zone?",
)

_PRIORITY = {"low": 0, "normal": 1, "high": 2, "urgent": 3}
_LABELS = {
    "availability": "Review this weekly availability before I apply it.",
    "override": "Review this one-day change before I apply it.",
    "intake": "Review these to-dos before I add them.",
    "edit": "Review this task change before I apply it.",
}


class PlannerActionError(ValueError):
    pass


def _profile(user_id: int, session: Session) -> Profile | None:
    return session.scalar(select(Profile).where(Profile.user_id == user_id))


def _require_user(user_id: int, session: Session) -> None:
    if session.scalar(select(User.id).where(User.id == user_id)) is None:
        raise PlannerActionError("User not found")


def _today(profile: Profile | None, now: datetime) -> date:
    return local_today(profile.timezone if profile else "UTC", now=now)


def _message_view(row: ChatMessage) -> dict:
    return {
        "id": row.id,
        "role": row.role,
        "content": row.content,
        "proposal": row.proposal,
        "status": row.proposal_status,
    }


def get_chat(user_id: int) -> list[dict]:
    with Session(get_engine()) as session:
        rows = session.scalars(
            select(ChatMessage)
            .where(ChatMessage.user_id == user_id, ChatMessage.agent == "planner")
            .order_by(ChatMessage.id)
        )
        return [_message_view(row) for row in rows]


def start_availability_interview(user_id: int) -> dict:
    with Session(get_engine()) as session, session.begin():
        _require_user(user_id, session)
        row = ChatMessage(
            user_id=user_id,
            agent="planner",
            role="assistant",
            content="\n".join(INTERVIEW_QUESTIONS),
        )
        session.add(row)
        session.flush()
        return _message_view(row)


def _save_proposal(user_id: int, message: str, kind: str, data: dict) -> dict:
    with Session(get_engine()) as session, session.begin():
        _require_user(user_id, session)
        session.add(
            ChatMessage(user_id=user_id, agent="planner", role="user", content=message)
        )
        session.flush()
        response = ChatMessage(
            user_id=user_id,
            agent="planner",
            role="assistant",
            content=_LABELS[kind],
            proposal={"kind": kind, "data": data},
            proposal_status="pending",
        )
        session.add(response)
        session.flush()
        return _message_view(response)


def propose_availability(user_id: int, answer: str, *, llm: LLM) -> dict:
    with Session(get_engine()) as session:
        _require_user(user_id, session)
        profile = _profile(user_id, session)
        current = {
            "timezone": profile.timezone if profile else "UTC",
            "weekly_hours": profile.weekly_hours if profile else {},
            "study_blocks": profile.study_blocks if profile else {},
            "commitments": profile.commitments if profile else {},
        }
    result = llm.complete("planner_availability", answer=answer, current=current)
    return _save_proposal(user_id, answer, "availability", result)


def propose_day_override(
    user_id: int, message: str, *, llm: LLM, now: datetime | None = None
) -> dict:
    with Session(get_engine()) as session:
        _require_user(user_id, session)
        today = _today(_profile(user_id, session), now or datetime.now(UTC))
    result = llm.complete("planner_override", message=message, today=today.isoformat())
    return _save_proposal(user_id, message, "override", result)


def parse_task_lines(message: str) -> list[dict]:
    tasks = []
    for line in message.splitlines():
        if not line.strip():
            continue
        columns = [column.strip() for column in line.split("|")]
        if not 3 <= len(columns) <= 4:
            raise PlannerActionError("Use title | minutes | priority | study")
        title, raw_minutes, raw_priority, *kind = columns
        kind = kind[0].lower() if kind else "work"
        priority = _PRIORITY.get(raw_priority.lower(), raw_priority)
        try:
            minutes = int(raw_minutes)
            priority = int(priority)
        except ValueError:
            raise PlannerActionError(
                "Minutes and priority must be numbers or a named priority"
            ) from None
        if (
            not title
            or minutes <= 0
            or not 0 <= priority <= 3
            or kind not in {"work", "study"}
        ):
            raise PlannerActionError(
                "Use a title, positive minutes, priority 0–3, and work or study"
            )
        tasks.append(
            {
                "title": title,
                "kind": kind,
                "minutes": minutes,
                "priority": priority,
                "deadline": None,
            }
        )
    if not tasks:
        raise PlannerActionError("Enter at least one to-do")
    return tasks


def propose_task_intake(
    user_id: int, message: str, *, llm: LLM | None = None, now: datetime | None = None
) -> dict:
    if "|" in message:
        result = {"tasks": parse_task_lines(message)}
    else:
        if llm is None:
            raise PlannerActionError("An LLM is needed for plain-language to-dos")
        with Session(get_engine()) as session:
            _require_user(user_id, session)
            today = _today(_profile(user_id, session), now or datetime.now(UTC))
        result = llm.complete(
            "planner_intake", message=message, today=today.isoformat()
        )
    return _save_proposal(user_id, message, "intake", result)


def propose_task_edit(
    user_id: int, message: str, *, llm: LLM, now: datetime | None = None
) -> dict:
    with Session(get_engine()) as session:
        _require_user(user_id, session)
        today = _today(_profile(user_id, session), now or datetime.now(UTC))
        tasks = [
            {
                "id": row.id,
                "title": row.title,
                "minutes": row.estimated_minutes,
                "date": row.date.isoformat() if row.date else None,
            }
            for row in session.scalars(
                select(Task)
                .where(
                    Task.user_id == user_id, ~Task.done, Task.study_session_id.is_(None)
                )
                .order_by(Task.id)
            )
        ]
    if not tasks:
        raise PlannerActionError("There are no open tasks to edit")
    result = llm.complete(
        "planner_edit",
        message=message,
        today=today.isoformat(),
        tasks=tasks,
    )
    return _save_proposal(user_id, message, "edit", result)


def _apply_override(user_id: int, session: Session, data: dict, today: date) -> date:
    day = date.fromisoformat(data["date"])
    if day < today:
        raise PlannerActionError("The proposed day has already passed")
    row = session.scalar(
        select(DayOverride).where(
            DayOverride.user_id == user_id, DayOverride.date == day
        )
    )
    if row is None:
        row = DayOverride(user_id=user_id, date=day)
        session.add(row)
    for field in ("weekly_hours", "study_blocks", "commitments"):
        if data[field] is not None:
            setattr(row, field, data[field])
    return day


def _apply_edit(user_id: int, session: Session, data: dict, today: date) -> set[date]:
    task = session.scalar(
        select(Task).where(
            Task.user_id == user_id,
            Task.id == data["task_id"],
            ~Task.done,
            Task.study_session_id.is_(None),
        )
    )
    if task is None:
        raise PlannerActionError("Open task not found")
    old_day = max(task.date or today, today)
    action = data["action"]
    if action == "drop":
        session.delete(task)
        return {old_day}
    if action == "shorten":
        if data["minutes"] >= task.estimated_minutes:
            raise PlannerActionError("Task duration changed; propose a new duration")
        task.estimated_minutes = data["minutes"]
        return {old_day}
    day = date.fromisoformat(data["date"]) if data["date"] else old_day
    if day < today:
        raise PlannerActionError("The proposed day has already passed")
    task.date = day
    task.preferred_start = time.fromisoformat(data["start"])
    return {day, old_day}


def resolve_proposal(
    user_id: int, proposal_id: int, *, approve: bool, now: datetime | None = None
) -> dict:
    timestamp = now or datetime.now(UTC)
    with Session(get_engine()) as session, session.begin():
        status = "accepted" if approve else "rejected"
        result = session.execute(
            update(ChatMessage)
            .where(
                ChatMessage.user_id == user_id,
                ChatMessage.id == proposal_id,
                ChatMessage.agent == "planner",
                ChatMessage.proposal_status == "pending",
            )
            .values(proposal_status=status)
            .returning(ChatMessage.proposal)
        ).first()
        if result is None:
            raise PlannerActionError("Pending planner proposal not found")
        if not approve:
            return {"id": proposal_id, "status": status, "plans": []}

        profile = _profile(user_id, session)
        today = _today(profile, timestamp)
        kind, data = result[0]["kind"], result[0]["data"]
        days = {today}
        if kind == "availability":
            if profile is None:
                profile = Profile(user_id=user_id)
                session.add(profile)
            for field in ("timezone", "weekly_hours", "study_blocks", "commitments"):
                setattr(profile, field, data[field])
            profile.planner_onboarding_status = "complete"
            profile.last_plan_date = None
            days = {_today(profile, timestamp)}
        elif kind == "override":
            days = {_apply_override(user_id, session, data, today)}
        elif kind == "intake":
            for entry in data["tasks"]:
                session.add(
                    Task(
                        user_id=user_id,
                        title=entry["title"],
                        estimated_minutes=entry["minutes"],
                        kind=entry["kind"],
                        priority=entry["priority"],
                        date=today,
                        deadline=date.fromisoformat(entry["deadline"])
                        if entry["deadline"]
                        else None,
                    )
                )
        elif kind == "edit":
            days = _apply_edit(user_id, session, data, today)
        else:
            raise PlannerActionError("Unknown planner proposal")
        session.flush()
        plans = [
            day_view(rebuild_in_session(user_id, session, day, now=timestamp))
            for day in sorted(days)
        ]
        return {"id": proposal_id, "status": status, "plans": plans}


def add_apply_task(user_id: int, job_id: int, *, now: datetime | None = None) -> dict:
    timestamp = now or datetime.now(UTC)
    with Session(get_engine()) as session, session.begin():
        job = session.scalar(
            select(Job).where(Job.user_id == user_id, Job.id == job_id)
        )
        if job is None:
            raise PlannerActionError("Job not found")
        title = f"Apply: {job.title} @ {job.company}"
        today = _today(_profile(user_id, session), timestamp)
        task = session.scalar(
            select(Task)
            .where(
                Task.user_id == user_id,
                Task.job_id == job.id,
                Task.title == title,
                ~Task.done,
            )
            .order_by(Task.id)
            .limit(1)
        )
        if task is None:
            task = Task(
                user_id=user_id,
                job_id=job.id,
                title=title,
                estimated_minutes=30,
                date=today,
            )
            session.add(task)
            session.flush()
        plan = rebuild_in_session(
            user_id, session, max(task.date or today, today), now=timestamp
        )
        return {"task_id": task.id, "plan": day_view(plan)}


def build_user_day_start(user_id: int, *, now: datetime) -> bool:
    with Session(get_engine()) as session, session.begin():
        profile = _profile(user_id, session)
        if profile is None or profile.planner_onboarding_status != "complete":
            return False
        today = _today(profile, now)
        claimed = session.execute(
            update(Profile)
            .where(
                Profile.user_id == user_id,
                (Profile.last_plan_date.is_(None) | (Profile.last_plan_date < today)),
            )
            .values(last_plan_date=today)
        )
        if not claimed.rowcount:
            return False
        rebuild_in_session(user_id, session, today, now=now)
        return True
