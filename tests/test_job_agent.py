import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import init_db, make_engine
from app.models import Job, Memory, Profile, Resume, Source, User
from app.services import job_agent as agent
from tests.fake_llm import FakeLLM


@pytest.fixture
def engine(monkeypatch):
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    monkeypatch.setattr(agent, "get_engine", lambda: engine)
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
                Profile(user_id=1),
                Resume(id=1, user_id=1, structured_content={"skills": ["Python"]}),
                Job(
                    id=1,
                    user_id=1,
                    title="Engineer",
                    company="Example",
                    url="https://example.invalid",
                ),
                Memory(user_id=1, agent="planner", text="No Sunday study"),
                Memory(user_id=2, agent="job", text="Another user's preference"),
            ]
        )
    yield engine
    engine.dispose()


ANSWERS = [
    {"search_frequency_hours": 168},
    {"target_titles": ["ML Engineer"]},
    {"include_keywords": ["Python"]},
    {"locations": ["US"], "remote_preference": "remote"},
    {"visa_sponsorship": True, "visa_type": "H-1B"},
    {"min_salary": 120000, "seniority": "mid"},
    {"target_companies": ["Example"]},
    {"excluded_companies": ["Avoid"]},
    {"excluded_titles": ["sales"], "exclude_keywords": ["contract"]},
    {"extra_requirements": "Small teams"},
]


def test_onboarding_moves_one_topic_at_a_time_and_writes_on_confirmation(engine):
    llm = FakeLLM({"job_onboarding": [{"changes": fields} for fields in ANSWERS]})
    preview = agent.start_onboarding(1)
    assert preview["fields"] == ["search_frequency_hours"]
    assert agent.start_onboarding(1) == preview

    for i, answer in enumerate(ANSWERS):
        assert set(preview["fields"]) == set(answer)
        preview = agent.answer_onboarding(1, f"Answer {i}", llm=llm)
    assert preview["status"] == "resume"
    with pytest.raises(agent.JobAgentError, match="not found"):
        agent.set_onboarding_resume(1, 500)

    draft = agent.set_onboarding_resume(1, 1)
    assert draft["status"] == "confirmation"
    assert draft["draft"]["target_titles"] == ["ML Engineer"]
    with Session(engine) as session:
        assert session.query(Profile).filter_by(user_id=1).one().target_titles == []
        assert session.scalars(select(Source)).all() == []

    companies = []

    def find(company):
        companies.append(company)
        return SimpleNamespace(source_type="greenhouse", slug="example")

    assert (
        agent.confirm_onboarding(1, approve=True, find_board=find)["status"]
        == "complete"
    )
    assert companies == ["Example"]
    with Session(engine) as session:
        profile = session.query(Profile).filter_by(user_id=1).one()
        assert (profile.search_frequency_hours, profile.visa_type, profile.skills) == (
            168,
            "H-1B",
            ["Python"],
        )
        source = session.scalar(select(Source).where(Source.user_id == 1))
        assert source.config == {"slug": "example", "company": "Example"}


SCORE = {
    "score": 85,
    "meets_requirements": True,
    "why_picked": "Matches experience.",
    "concerns": [],
    "years_required": None,
    "required_skills": ["Python"],
    "nice_to_have_skills": [],
    "salary": None,
    "remote": None,
    "sponsorship": "unknown",
}


def test_feedback_is_visible_in_the_next_scoring_prompt_and_adjustment_is_gated(engine):
    llm = FakeLLM(
        {
            "job_feedback": [
                {
                    "memory": "Avoid agencies",
                    "reason": "User dislikes agency roles",
                    "changes": {"excluded_companies": ["Example"]},
                }
            ],
            "score_job": [SCORE, SCORE],
        }
    )

    def rescore(session, user_id, *, llm):
        profile = session.scalar(select(Profile).where(Profile.user_id == user_id))
        memories = session.scalars(
            select(Memory.text).where(Memory.user_id == user_id, Memory.agent == "job")
        )
        llm.complete(
            "score_job",
            job={},
            profile={"excluded_companies": profile.excluded_companies},
            resume=None,
            memories=list(memories),
        )
        return 1

    result = agent.record_feedback(
        1, 1, "dislike", reason="agency roles", llm=llm, rescore=rescore
    )
    assert result["hidden"]
    assert result["adjustment"]["status"] == "pending"
    score_input = json.loads(llm.calls[1].messages[-1]["content"])
    assert (
        score_input["memories"]
        == [result["memory"]["text"]]
        == ["Dislikes: agency roles"]
    )
    assert score_input["profile"]["excluded_companies"] == []

    adjustment_id = result["adjustment"]["id"]
    with pytest.raises(agent.JobAgentError, match="not found"):
        agent.resolve_adjustment(
            2, adjustment_id, approve=True, llm=llm, rescore=rescore
        )
    accepted = agent.resolve_adjustment(
        1, adjustment_id, approve=True, llm=llm, rescore=rescore
    )
    assert accepted["status"] == "accepted"
    next_input = json.loads(llm.calls[-1].messages[-1]["content"])
    assert next_input["profile"]["excluded_companies"] == ["Example"]


def test_no_reason_creates_inferred_memory_and_rejection_does_not_rescore(engine):
    llm = FakeLLM(
        {
            "job_feedback": [
                {
                    "memory": "May prefer small teams",
                    "reason": None,
                    "changes": {"extra_requirements": "Small teams"},
                }
            ]
        }
    )
    result = agent.record_feedback(
        1, 1, "like", llm=llm, rescore=lambda *args, **kwargs: 0
    )
    assert result["memory"]["text"] == "May prefer small teams"
    rejected = agent.resolve_adjustment(
        1, result["adjustment"]["id"], approve=False, llm=llm
    )
    assert rejected["status"] == "rejected" and rejected["rescored"] == 0
    with Session(engine) as session:
        assert (
            session.query(Profile).filter_by(user_id=1).one().extra_requirements is None
        )
    assert [row["text"] for row in agent.get_job_agent_state(1)["memories"]] == [
        "May prefer small teams"
    ]
