from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db import get_engine
from app.models import DayOverride, LearningPlan, Profile, StudySession, Task
from app.services.planner import (
    Block,
    DayPlan,
    Override,
    PlanTask,
    SessionQueue,
    build_day,
    free_time,
    local_today,
)


def _profile(user_id: int, session: Session) -> Profile | None:
    return session.scalar(select(Profile).where(Profile.user_id == user_id))


def _availability(user_id: int, session: Session, profile: Profile | None, day: date):
    override = session.scalar(
        select(DayOverride).where(
            DayOverride.user_id == user_id, DayOverride.date == day
        )
    )
    tz = profile.timezone if profile else "UTC"
    return free_time(
        day,
        tz,
        profile.weekly_hours if profile else {},
        profile.study_blocks if profile else {},
        profile.commitments if profile else {},
        Override(override.weekly_hours, override.study_blocks, override.commitments)
        if override
        else Override(),
    )


def _plan_task(task: Task) -> PlanTask:
    return PlanTask(
        id=task.id,
        title=task.title,
        kind=task.kind,
        minutes=task.estimated_minutes,
        actual_minutes=task.actual_minutes,
        priority=task.priority,
        deadline=task.deadline,
        day=task.date,
        created_at=task.created_at,
        done=task.done,
        carry_over_count=task.carry_over_count,
        slot=Block(task.starts_at, task.ends_at)
        if task.starts_at is not None
        else None,
        preferred_start=task.preferred_start,
        study_session_id=task.study_session_id,
        job_id=task.job_id,
    )


def _queues(
    user_id: int, session: Session, current_tasks: dict[int, PlanTask]
) -> list[SessionQueue]:
    stmt = (
        select(StudySession, LearningPlan, Task.id)
        .join(LearningPlan, StudySession.learning_plan_id == LearningPlan.id)
        .outerjoin(
            Task, (Task.study_session_id == StudySession.id) & (Task.user_id == user_id)
        )
        .where(
            StudySession.user_id == user_id,
            LearningPlan.user_id == user_id,
            LearningPlan.status.in_(("approved", "active")),
            StudySession.status.in_(("pending", "scheduled")),
        )
        .order_by(LearningPlan.id, StudySession.position)
    )
    groups: dict[int, tuple[LearningPlan, list[PlanTask]]] = {}
    for study, plan, task_id in session.execute(stmt):
        if task_id is not None and study.id not in current_tasks:
            continue
        group = groups.setdefault(plan.id, (plan, []))[1]
        group.append(
            current_tasks.get(study.id)
            or PlanTask(
                title=study.title,
                minutes=study.duration_minutes,
                kind="study",
                study_session_id=study.id,
                job_id=plan.job_id,
                deadline=plan.deadline,
                created_at=study.created_at,
            )
        )
    return [
        SessionQueue(plan.id, tuple(tasks), plan.deadline, plan.kind == "interview")
        for plan, tasks in groups.values()
    ]


def rebuild_in_session(
    user_id: int,
    session: Session,
    day: date | None = None,
    *,
    now: datetime | None = None,
) -> DayPlan:
    profile = _profile(user_id, session)
    tz = profile.timezone if profile else "UTC"
    today = local_today(tz, now=now if now is not None else datetime.now(UTC))
    day = day if day is not None else today
    availability = _availability(user_id, session, profile, day)
    day_filter = Task.date == day
    if day == today:
        day_filter = or_(
            day_filter, (~Task.done & or_(Task.date < day, Task.date.is_(None)))
        )
    rows = {
        row.id: row
        for row in session.scalars(
            select(Task).where(Task.user_id == user_id, day_filter)
        )
    }
    tasks = [_plan_task(row) for row in rows.values()]
    current = {
        task.study_session_id: task
        for task in tasks
        if task.study_session_id is not None
    }
    plan = build_day(
        day,
        tz,
        availability,
        tasks,
        _queues(user_id, session, current) if day >= today else (),
        carry=(day == today),
    )
    pending: list[tuple[PlanTask, Task]] = []
    for task in (*plan.scheduled, *plan.unscheduled):
        if task.done:
            continue
        row = rows.get(task.id)
        if row is None:
            row = Task(
                user_id=user_id,
                title=task.title,
                kind=task.kind,
                estimated_minutes=task.minutes,
                priority=task.priority,
                deadline=task.deadline,
                study_session_id=task.study_session_id,
                job_id=task.job_id,
            )
            session.add(row)
        row.date = day
        row.carry_over_count = task.carry_over_count
        row.starts_at = task.slot.start if task.slot is not None else None
        row.ends_at = task.slot.end if task.slot is not None else None
        row.preferred_start = task.preferred_start
        pending.append((task, row))

    study_ids = {
        task.study_session_id
        for task, _ in pending
        if task.study_session_id is not None
    }
    statuses = (
        {
            study.id: study
            for study in session.scalars(
                select(StudySession).where(
                    StudySession.user_id == user_id, StudySession.id.in_(study_ids)
                )
            )
        }
        if study_ids
        else {}
    )
    for task, _row in pending:
        if (study := statuses.get(task.study_session_id)) is not None:
            study.status = "scheduled" if task.slot is not None else "pending"
    session.flush()
    return _read_day(user_id, session, day, profile)


def _read_day(
    user_id: int, session: Session, day: date, profile: Profile | None
) -> DayPlan:
    tasks = [
        _plan_task(row)
        for row in session.scalars(
            select(Task)
            .where(Task.user_id == user_id, Task.date == day)
            .order_by(Task.id)
        )
    ]
    return DayPlan(
        day,
        profile.timezone if profile else "UTC",
        _availability(user_id, session, profile, day),
        tuple(
            sorted(
                (task for task in tasks if task.slot), key=lambda task: task.slot.start
            )
        ),
        tuple(task for task in tasks if task.slot is None),
    )


def _block_view(block: Block, zone: ZoneInfo) -> dict:
    return {
        "start": block.start.astimezone(zone).isoformat(),
        "end": block.end.astimezone(zone).isoformat(),
    }


def _task_view(task: PlanTask, zone: ZoneInfo) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "kind": task.kind,
        "estimated_minutes": task.minutes,
        "actual_minutes": task.actual_minutes,
        "priority": task.priority,
        "deadline": task.deadline.isoformat() if task.deadline else None,
        "done": task.done,
        "carry_over_count": task.carry_over_count,
        "study_session_id": task.study_session_id,
        "job_id": task.job_id,
        **(_block_view(task.slot, zone) if task.slot else {"start": None, "end": None}),
    }


def day_view(plan: DayPlan) -> dict:
    zone = ZoneInfo(plan.timezone)
    return {
        "date": plan.day.isoformat(),
        "timezone": plan.timezone,
        "scheduled": [_task_view(task, zone) for task in plan.scheduled],
        "unscheduled": [_task_view(task, zone) for task in plan.unscheduled],
        "commitments": [
            _block_view(block, zone) for block in plan.availability.commitments
        ],
    }


def rebuild_day(
    user_id: int, day: date | None = None, *, now: datetime | None = None
) -> dict:
    with Session(get_engine()) as session, session.begin():
        return day_view(rebuild_in_session(user_id, session, day, now=now))


def get_day_plan(user_id: int, day: date) -> dict:
    with Session(get_engine()) as session:
        return day_view(_read_day(user_id, session, day, _profile(user_id, session)))


def get_week_study(user_id: int, start: date) -> list[dict]:
    with Session(get_engine()) as session:
        profile = _profile(user_id, session)
        zone = ZoneInfo(profile.timezone if profile else "UTC")
        days = {start + timedelta(days=delta): [] for delta in range(7)}
        stmt = (
            select(Task)
            .where(
                Task.user_id == user_id,
                Task.kind == "study",
                Task.starts_at.is_not(None),
                Task.date >= start,
                Task.date <= start + timedelta(days=6),
            )
            .order_by(Task.starts_at, Task.id)
        )
        for row in session.scalars(stmt):
            days[row.date].append(_task_view(_plan_task(row), zone))
        return [
            {"date": day.isoformat(), "study": tasks} for day, tasks in days.items()
        ]
