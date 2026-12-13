import json
from datetime import UTC, date, datetime

import pytest
from sqlalchemy.orm import Session

from app import main
from app.db import init_db, make_engine
from app.models import Job, Profile, Task, User
from app.services import planner_agent as agent
from app.services import planner_store as store
from app.services.planner import PlanError
from tests.fake_llm import FakeLLM

TODAY = date(2026, 12, 14)
NOW = datetime(2026, 12, 14, 7, tzinfo=UTC)
GRID = {
    "timezone": "America/New_York",
    "weekly_hours": {"mon": [["09:00", "17:00"]], "tue": [["09:00", "17:00"]]},
    "study_blocks": {"mon": [["11:00", "12:00"]]},
    "commitments": {"mon": [["12:00", "13:00"]]},
}
INTAKE = {
    "tasks": [
        {
            "title": "Apply to a role",
            "kind": "work",
            "minutes": 30,
            "priority": 2,
            "deadline": "2026-12-15",
        }
    ],
}


@pytest.fixture
def engine(monkeypatch):
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    for module in (agent, store, main):
        monkeypatch.setattr(module, "get_engine", lambda: engine)
    with Session(engine) as session, session.begin():
        session.add_all(
            [
                User(id=1, email="one@example.invalid", password_hash="unused"),
                User(id=2, email="two@example.invalid", password_hash="unused"),
            ]
        )
        session.flush()
        session.add(Profile(user_id=2, timezone="UTC"))
    yield engine
    engine.dispose()


def set_availability():
    llm = FakeLLM({"planner_availability": [GRID]})
    proposal = agent.propose_availability(1, "Weekdays, New York time", llm=llm)
    return agent.resolve_proposal(1, proposal["id"], approve=True, now=NOW)


def test_interview_preview_and_confirmation(engine):
    questions = agent.start_availability_interview(1)
    assert "time zone" in questions["content"]
    llm = FakeLLM({"planner_availability": [GRID]})
    preview = agent.propose_availability(1, "My weekly schedule", llm=llm)
    assert preview["proposal"] == {"kind": "availability", "data": GRID}
    assert preview["status"] == "pending"
    assert store.get_day_plan(1, TODAY)["timezone"] == "UTC"
    assert agent.get_chat(2) == []
    with pytest.raises(agent.PlannerActionError, match="not found"):
        agent.resolve_proposal(2, preview["id"], approve=True, now=NOW)

    result = agent.resolve_proposal(1, preview["id"], approve=True, now=NOW)
    assert result["status"] == "accepted"
    [day] = result["plans"]
    assert day["timezone"] == "America/New_York"
    assert day["commitments"] == [
        {
            "start": "2026-12-14T12:00:00-05:00",
            "end": "2026-12-14T13:00:00-05:00",
        }
    ]
    assert agent.get_chat(1)[-1]["status"] == "accepted"
    with pytest.raises(agent.PlannerActionError, match="not found"):
        agent.resolve_proposal(1, preview["id"], approve=True, now=NOW)


def test_override_uses_local_today_and_requires_confirmation(engine):
    set_availability()
    llm = FakeLLM(
        {
            "planner_override": [
                {
                    "date": "2026-12-15",
                    "weekly_hours": [["14:00", "17:00"]],
                    "study_blocks": None,
                    "commitments": [["15:30", "16:30"]],
                }
            ]
        }
    )
    draft = agent.propose_day_override(
        1,
        "Tomorrow only after 2, dentist at 3:30",
        llm=llm,
        now=NOW,
    )
    today_used = json.loads(llm.calls[0].messages[-1]["content"])["today"]
    assert today_used == "2026-12-14"
    assert store.get_day_plan(1, date(2026, 12, 15))["commitments"] == []
    result = agent.resolve_proposal(1, draft["id"], approve=True, now=NOW)
    assert result["plans"][0]["commitments"][0]["start"] == "2026-12-15T15:30:00-05:00"


def test_intake_proposes_both_formats_rejects_and_schedules_only_approved(engine):
    set_availability()
    llm = FakeLLM({"planner_intake": [INTAKE, INTAKE]})
    draft = agent.propose_task_intake(1, "Apply to a role tomorrow", llm=llm, now=NOW)
    assert draft["proposal"]["data"] == INTAKE
    assert store.get_day_plan(1, TODAY)["scheduled"] == []
    assert (
        agent.resolve_proposal(1, draft["id"], approve=False, now=NOW)["status"]
        == "rejected"
    )
    with pytest.raises(agent.PlannerActionError):
        agent.propose_task_intake(1, "Bad | -5 | 9")
    plain = agent.propose_task_intake(1, "Practice SQL | 45 | urgent | study")
    accepted = agent.resolve_proposal(1, plain["id"], approve=True, now=NOW)
    [row] = accepted["plans"][0]["scheduled"]
    assert (row["title"], row["priority"], row["start"]) == (
        "Practice SQL",
        3,
        "2026-12-14T11:00:00-05:00",
    )
    natural = agent.propose_task_intake(1, "Apply to a role tomorrow", llm=llm, now=NOW)
    accepted = agent.resolve_proposal(1, natural["id"], approve=True, now=NOW)
    work, study = accepted["plans"][0]["scheduled"]
    assert (work["title"], work["deadline"], study["id"]) == (
        "Apply to a role", "2026-12-15", row["id"],
    )


def test_apply_task_and_chat_edits_rebuild_atomically(engine):
    set_availability()
    with Session(engine) as session, session.begin():
        session.add(
            Job(
                id=1,
                user_id=1,
                title="Engineer",
                company="Example",
                url="https://example.invalid",
            )
        )
    with pytest.raises(agent.PlannerActionError, match="Job not found"):
        agent.add_apply_task(2, 1, now=NOW)
    added = agent.add_apply_task(1, 1, now=NOW)
    assert agent.add_apply_task(1, 1, now=NOW) == added
    task_id = added["task_id"]
    assert added["plan"]["scheduled"][0]["title"] == "Apply: Engineer @ Example"

    def propose(action, *, day=None, start=None, minutes=None):
        llm = FakeLLM(
            {
                "planner_edit": [
                    {
                        "task_id": task_id,
                        "action": action,
                        "date": day,
                        "start": start,
                        "minutes": minutes,
                    }
                ]
            }
        )
        return agent.propose_task_edit(1, action, llm=llm, now=NOW)

    impossible = propose("move", start="12:30")
    with pytest.raises(PlanError, match="does not fit"):
        agent.resolve_proposal(1, impossible["id"], approve=True, now=NOW)
    assert agent.get_chat(1)[-1]["status"] == "pending"
    assert store.get_day_plan(1, TODAY) == added["plan"]

    move = propose("move", day="2026-12-15", start="15:00")
    result = agent.resolve_proposal(1, move["id"], approve=True, now=NOW)
    assert not result["plans"][0]["scheduled"]
    assert result["plans"][1]["scheduled"][0]["start"] == "2026-12-15T15:00:00-05:00"
    shorten = propose("shorten", minutes=10)
    result = agent.resolve_proposal(1, shorten["id"], approve=True, now=NOW)
    assert result["plans"][0]["scheduled"][0]["end"] == "2026-12-15T15:10:00-05:00"
    drop = propose("drop")
    result = agent.resolve_proposal(1, drop["id"], approve=True, now=NOW)
    assert not result["plans"][0]["scheduled"]


def test_day_start_uses_each_timezone_and_persists_run_marker(engine):
    set_availability()
    with Session(engine) as session, session.begin():
        profile = session.query(Profile).filter_by(user_id=2).one()
        profile.planner_onboarding_status = "complete"
        session.add(
            Task(
                user_id=1, title="Carry", estimated_minutes=60, date=date(2026, 12, 13)
            )
        )
    before = datetime(2026, 12, 14, 4, 59, tzinfo=UTC)
    main.run_planner_tick(now=before)
    with Session(engine) as session:
        assert {p.user_id: p.last_plan_date for p in session.query(Profile)} == {
            1: date(2026, 12, 13),
            2: TODAY,
        }
    main.run_planner_tick(now=NOW)
    assert agent.build_user_day_start(1, now=NOW) is False
    assert store.get_day_plan(1, TODAY)["scheduled"][0]["carry_over_count"] == 1
