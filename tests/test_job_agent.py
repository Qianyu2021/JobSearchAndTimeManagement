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


def _intent(kind, **fields):
    return {
        "intent": kind,
        "job_id": None,
        "feedback": None,
        "reason": None,
        "changes": {},
        "reply": "A chat response.",
        **fields,
    }


def test_chat_routes_settings_question_feedback_and_search(engine):
    from app.models import SearchRun

    with Session(engine) as session, session.begin():
        profile = session.scalar(select(Profile).where(Profile.user_id == 1))
        profile.job_onboarding_status = "complete"
        job = session.get(Job, 1)
        job.score = 60
        job.meets_requirements = True
        session.add(
            Job(
                id=2,
                user_id=2,
                title="Private",
                company="Another",
                url="https://private.invalid",
                score=100,
                meets_requirements=True,
            )
        )
    llm = FakeLLM(
        {
            "job_chat": [
                _intent("settings", changes={"search_frequency_hours": 168}),
                _intent("question"),
                _intent("feedback", job_id=1, feedback="like", reason="remote work"),
                _intent("search"),
            ],
            "job_feedback": [{"memory": "Likes remote", "changes": {}, "reason": None}],
        }
    )
    setting = agent.send_job_message(1, "Search weekly instead", llm=llm)
    assert setting["adjustment"]["changes"] == {"search_frequency_hours": 168}
    assert setting["adjustment"]["status"] == "pending"
    with Session(engine) as session:
        assert (
            session.scalar(
                select(Profile).where(Profile.user_id == 1)
            ).search_frequency_hours
            is None
        )

    answer = agent.send_job_message(1, "Why?", llm=llm)
    assert answer["message"]["content"] == "A chat response."
    feedback = agent.send_job_message(
        1,
        "I like the Engineer job for remote work",
        llm=llm,
        rescore=lambda *_args, **_kwargs: 0,
    )
    assert feedback["feedback"]["memory"]["text"] == "Likes: remote work"

    def search(session, user_id, *, llm):
        assert user_id == 1
        session.add(
            Job(
                id=3,
                user_id=1,
                title="New role",
                company="Example",
                url="https://example.invalid/new",
                years_required="3–5 years",
                why_picked="Matches Python.",
                score=90,
                meets_requirements=True,
            )
        )
        run = SearchRun(user_id=user_id, status="completed", counts={"matched": 1})
        session.add(run)
        return run

    found = agent.send_job_message(1, "Run search now", llm=llm, search=search)
    assert found["search"]["new_matches"] == 1
    assert [job["id"] for job in found["search"]["top_matches"]] == [3]
    text = found["message"]["content"]
    assert (
        "https://example.invalid/new" in text
        and "3–5 years" in text
        and "Matches Python." in text
    )
    assert "Private" not in text
    assert len(agent.get_job_agent_state(1)["messages"]) == 8
    assert agent.get_job_agent_state(2)["messages"] == []
    starting_context = json.loads(llm.calls[0].messages[-1]["content"])
    assert [job["id"] for job in starting_context["jobs"]] == [1]


def test_chat_starts_onboarding_without_classifying_an_interview_answer(engine):
    llm = FakeLLM({"job_onboarding": [{"changes": {"search_frequency_hours": None}}]})
    response = agent.send_job_message(1, "Only when I ask", llm=llm)
    assert response["onboarding"]["fields"] == ["target_titles"]
    assert response["onboarding"]["draft"] == {"search_frequency_hours": None}
