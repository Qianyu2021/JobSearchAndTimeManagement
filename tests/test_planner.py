from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import init_db, make_engine
from app.models import LearningPlan, Profile, StudySession, Task, User
from app.services import planner_store
from app.services.planner import (
    Availability,
    Block,
    Override,
    PlanError,
    PlanTask,
    SessionQueue,
    build_day,
    check_plan,
    free_time,
)

DAY = date(2026, 12, 14)


def at(hour, minute=0):
    return datetime(2026, 12, 14, hour, minute, tzinfo=UTC)


def task(title, minutes, **fields):
    return PlanTask(title, minutes, **{"day": DAY, **fields})


def test_override_commitments_and_work_study_split():
    availability = free_time(
        DAY,
        "UTC",
        {"mon": [["09:00", "16:00"]]},
        {"mon": [["12:00", "15:00"]]},
        {"mon": [["12:00", "12:30"]]},
        Override(hours=[["11:00", "15:00"]], commitments=[["13:00", "14:00"]]),
    )
    assert availability.work == (Block(at(11), at(12)),)
    assert availability.study == (Block(at(12, 30), at(13)), Block(at(14), at(15)))
    assert availability.commitments == (
        Block(at(12), at(12, 30)),
        Block(at(13), at(14)),
    )


def test_deadline_priority_carry_age_work_gap_and_overflow():
    availability = Availability((Block(at(9), at(11)),), (), ())
    day_before = DAY - timedelta(days=1)
    inputs = [
        task("newest", 15, created_at=at(8)),
        task("carried", 15, day=day_before),
        task("too big", 150, deadline=day_before),
        task("oldest", 15, created_at=at(7)),
        task("priority", 15, priority=4),
        task("deadline", 15, deadline=DAY),
    ]
    plan = build_day(DAY, "UTC", availability, inputs)
    assert [(t.title, t.slot.start) for t in plan.scheduled] == [
        ("deadline", at(9)),
        ("priority", at(9, 20)),
        ("carried", at(9, 40)),
        ("oldest", at(10)),
        ("newest", at(10, 20)),
    ]
    assert [t.title for t in plan.unscheduled] == ["too big"]
    assert plan.scheduled[2].carry_over_count == 1
    rebuilt = build_day(DAY, "UTC", availability, (*plan.scheduled, *plan.unscheduled))
    assert rebuilt == plan


def test_rebuild_keeps_done_slots_and_checker_detects_modified_plan():
    availability = Availability((Block(at(9), at(11)),), (), ())
    finished = task("done", 20, done=True, slot=Block(at(9, 30), at(9, 50)))
    plan = build_day(DAY, "UTC", availability, [finished, task("open", 35)])
    assert plan.scheduled == (
        finished,
        task("open", 35, slot=Block(at(9, 55), at(10, 30))),
    )
    for slot, error in [
        (Block(at(8), at(9)), "outside"),
        (Block(at(9, 40), at(10)), "overlap"),
        (Block(at(9, 54), at(10)), "gap"),
    ]:
        modified = replace(plan.scheduled[1], slot=slot)
        with pytest.raises(PlanError, match=error):
            check_plan(replace(plan, scheduled=(finished, modified)))
    with pytest.raises(PlanError, match="commitment"):
        check_plan(
            replace(
                plan, availability=replace(availability, commitments=(finished.slot,))
            )
        )


def test_study_tasks_first_then_urgent_interview_and_round_robin():
    availability = Availability((), (Block(at(9), at(12)),), ())
    own_study = task("reading", 20, kind="study")
    queues = [
        SessionQueue(
            1,
            (
                task("a1", 30, kind="study", study_session_id=1),
                task("a2", 30, kind="study", study_session_id=2),
            ),
        ),
        SessionQueue(2, (task("b1", 30, kind="study", study_session_id=3),), DAY, True),
        SessionQueue(
            3,
            (
                task("c1", 180, kind="study", study_session_id=4),
                task("c2", 20, kind="study", study_session_id=5),
            ),
        ),
        SessionQueue(4, (task("d1", 25, kind="study", study_session_id=6),)),
    ]
    plan = build_day(DAY, "UTC", availability, [own_study], queues)
    assert [t.title for t in plan.scheduled] == ["reading", "b1", "a1", "d1", "a2"]
    assert [t.title for t in plan.unscheduled] == ["c1"]


@pytest.mark.parametrize(
    ("day", "expected_start", "expected_end", "minutes"),
    [
        (
            date(2026, 3, 8),
            datetime(2026, 3, 8, 6, tzinfo=UTC),
            datetime(2026, 3, 8, 8, tzinfo=UTC),
            120,
        ),
        (
            date(2026, 11, 1),
            datetime(2026, 11, 1, 5, tzinfo=UTC),
            datetime(2026, 11, 1, 9, tzinfo=UTC),
            240,
        ),
    ],
)
def test_dst_uses_real_elapsed_time(day, expected_start, expected_end, minutes):
    hours = {"sun": [["01:00", "04:00"]]}
    availability = free_time(day, "America/New_York", hours, {}, {})
    assert availability.work == (Block(expected_start, expected_end),)
    plan = build_day(
        day,
        "America/New_York",
        availability,
        [task("too long", minutes + 1, day=day), task("fits", minutes, day=day)],
    )
    assert [t.title for t in plan.unscheduled] == ["too long"]
    assert [t.slot for t in plan.scheduled] == [Block(expected_start, expected_end)]


def test_spring_gap_boundaries_clamp_to_next_valid_instant():
    day = date(2026, 3, 8)
    windows = free_time(day, "America/New_York", {"sun": [["02:10", "04:00"]]}, {}, {})
    assert windows.work[0].start == datetime(2026, 3, 8, 7, tzinfo=UTC)


@pytest.fixture
def engine(monkeypatch):
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    monkeypatch.setattr(planner_store, "get_engine", lambda: engine)
    with Session(engine) as session, session.begin():
        session.add_all(
            [
                User(id=1, email="one@example.invalid", password_hash="unused"),
                User(id=2, email="two@example.invalid", password_hash="unused"),
            ]
        )
        session.flush()
        session.add_all(
            [
                Profile(
                    user_id=user_id,
                    timezone="America/New_York",
                    weekly_hours={
                        "sun": [["20:00", "24:00"]],
                        "mon": [["09:00", "16:00"]],
                    },
                    study_blocks={"mon": [["12:00", "16:00"]]},
                )
                for user_id in [1, 2]
            ]
        )
    yield engine
    engine.dispose()


def test_rebuild_at_local_midnight_carries_only_once_and_only_current_users_tasks(
    engine,
):
    prior = DAY - timedelta(days=1)
    with Session(engine) as session, session.begin():
        session.add_all(
            [
                Task(user_id=1, title="open", estimated_minutes=15, date=prior),
                Task(
                    user_id=1,
                    title="finished",
                    estimated_minutes=15,
                    date=prior,
                    done=True,
                ),
                Task(user_id=2, title="private", estimated_minutes=15, date=prior),
            ]
        )
    before = datetime(2026, 12, 14, 4, 59, tzinfo=UTC)
    after = before + timedelta(minutes=1)
    old = planner_store.rebuild_day(1, now=before)
    assert old["date"] == prior.isoformat()
    assert old["scheduled"][0]["carry_over_count"] == 0
    assert old["scheduled"][0]["start"] == "2026-12-13T20:00:00-05:00"

    new = planner_store.rebuild_day(1, now=after)
    assert new["date"] == DAY.isoformat()
    assert [(t["title"], t["carry_over_count"]) for t in new["scheduled"]] == [
        ("open", 1)
    ]
    assert planner_store.rebuild_day(1, now=after) == new
    assert planner_store.get_day_plan(1, DAY) == new
    assert not planner_store.get_day_plan(2, DAY)["scheduled"]

    with Session(engine) as session:
        work = session.scalar(
            select(Task).where(Task.user_id == 1, Task.title == "open")
        )
        assert work.starts_at == at(14)
        assert work.date == DAY
        others = session.scalars(
            select(Task).where(Task.title.in_(["private", "finished"]))
        ).all()
        assert {r.date for r in others} == {prior}


def test_persist_only_approved_sessions_and_never_duplicate_on_rebuild(engine):
    with Session(engine) as session, session.begin():
        for key, status, name in [
            (1, "approved", "visible"),
            (2, "draft", "draft"),
            (3, "approved", "private"),
        ]:
            user_id = 2 if key == 3 else 1
            session.add(
                LearningPlan(
                    id=key, user_id=user_id, topic=name, kind="skill", status=status
                )
            )
            session.flush()
            session.add(
                StudySession(
                    user_id=user_id,
                    learning_plan_id=key,
                    position=1,
                    title=name,
                    duration_minutes=60,
                    instructions="Practice",
                )
            )
    now = at(6)
    first = planner_store.rebuild_day(1, now=now)
    assert [task["title"] for task in first["scheduled"]] == ["visible"]
    assert planner_store.rebuild_day(1, now=now) == first
    week = planner_store.get_week_study(1, DAY)
    assert len(week) == 7
    assert week[0] == {"date": DAY.isoformat(), "study": first["scheduled"]}
    assert all(not day["study"] for day in week[1:])
