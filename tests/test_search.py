import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.db import init_db, make_engine
from app.llm import LLMProviderError
from app.models import (
    FundedCompany,
    Job,
    Memory,
    Profile,
    Resume,
    SearchRun,
    Source,
    SourceStat,
    User,
)
from app.services.search import (
    FetchedJob,
    deduplicate_jobs,
    rescore_unreviewed_jobs,
    run_due_searches,
    run_search,
)
from app.sources import JobRecord
from tests.fake_llm import FakeLLM

NOW = datetime(2026, 12, 13, 12, tzinfo=UTC)
BOARD = "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"


@pytest.fixture
def sessions():
    engine = make_engine("sqlite://")
    init_db(engine)
    factory = sessionmaker(engine)
    with factory.begin() as session:
        for number in range(1, 5):
            session.add(
                User(
                    id=number, email=f"user{number}@example.org", password_hash="unused"
                )
            )
        session.flush()
        session.add_all(
            Profile(user_id=number, skills=["JS"]) for number in range(1, 5)
        )
    yield factory
    engine.dispose()


@pytest.fixture
def db(sessions):
    with sessions() as session:
        yield session


def _profile(session: Session, user_id=1):
    return session.scalar(select(Profile).where(Profile.user_id == user_id))


def _source(session, slug="acme", **kwargs):
    source = Source(user_id=1, type="greenhouse", config={"slug": slug, **kwargs})
    session.add(source)
    session.flush()
    return source


def _posting(number, title=None, description=None, company="Acme"):
    return {
        "id": number,
        "title": title or f"Engineer {number}",
        "company_name": company,
        "absolute_url": f"https://example.org/jobs/{number}",
        "content": description or f"Build ML infrastructure for team {number}.",
        "location": {"name": "New York"},
    }


def _http(postings, extra=None):
    routes = {BOARD: httpx.Response(200, json={"jobs": postings}), **(extra or {})}
    return httpx.Client(
        transport=httpx.MockTransport(lambda request: routes[str(request.url)])
    )


def _score(**changes):
    return {
        "score": 82,
        "meets_requirements": True,
        "why_picked": "Matches your infrastructure experience.",
        "concerns": ["Scope not specified"],
        "years_required": "3+ years",
        "salary": "$120k",
        "remote": "Hybrid",
        "sponsorship": "unknown",
        "required_skills": ["JavaScript", "k8s", "Kubernetes"],
        "nice_to_have_skills": ["Postgres"],
        **changes,
    }


def _saved_job(user_id=1, **fields):
    return Job(
        **{
            "user_id": user_id,
            "company": "Acme",
            "title": "ML Engineer",
            "url": "https://example.org/jobs/1",
            "description": "Develop ML models.",
            "score": 72,
            "meets_requirements": True,
            **fields,
        }
    )


def test_rescore_uses_new_memory_and_does_not_commit(db):
    job = _saved_job()
    db.add(job)
    db.commit()
    db.add(Memory(user_id=1, agent="job", text="Prefers work on model deployment"))
    llm = FakeLLM({"score_job": [_score(score=90)]})
    assert rescore_unreviewed_jobs(db, 1, llm=llm) == 1
    assert json.loads(llm.calls[0].messages[-1]["content"])["memories"] == [
        "Prefers work on model deployment"
    ]
    assert job.score == 90
    db.rollback()
    assert job.score == 72
    assert not list(db.scalars(select(Memory)))


def test_rescore_hides_new_exclusions_without_scoring_and_reapplies_sponsorship(db):
    excluded = _saved_job(company="Acme")
    eligible = _saved_job(
        company="Other", description="We do not offer visa sponsorship."
    )
    db.add_all([excluded, eligible])
    profile = _profile(db)
    profile.excluded_companies = ["ACME"]
    profile.visa_sponsorship = True
    llm = FakeLLM({"score_job": [_score(sponsorship="offered")]})
    assert rescore_unreviewed_jobs(db, 1, llm=llm) == 1
    assert excluded.score is None and excluded.meets_requirements is False
    assert eligible.score == 82 and eligible.meets_requirements is False
    assert eligible.sponsorship == "not_offered"
    assert len(llm.calls) == 1


def test_rescore_caps_evaluations_and_queue_is_consumed_by_next_search(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_evaluations_per_run", 1)
    jobs = [_saved_job(title=f"Job {index}") for index in range(2)]
    db.add_all(jobs)
    llm = FakeLLM({"score_job": [_score(score=92), _score(score=93)]})
    assert rescore_unreviewed_jobs(db, 1, llm=llm) == 1
    assert [(job.score, job.meets_requirements) for job in jobs] == [
        (92, True),
        (None, None),
    ]
    run = run_search(db, 1, llm=llm, now=NOW)
    assert run.counts["scored"] == 1 and run.counts["queued"] == 0
    assert [job.score for job in jobs] == [92, 93]


def test_rescore_only_changes_this_users_unreviewed_jobs(db):
    jobs = [
        _saved_job(),
        _saved_job(2),
        _saved_job(status="dismissed"),
        _saved_job(status="interested"),
        _saved_job(feedback="like"),
    ]
    db.add_all(jobs)
    llm = FakeLLM({"score_job": [_score(score=95)]})
    assert rescore_unreviewed_jobs(db, 1, llm=llm) == 1
    assert [job.score for job in jobs] == [95, 72, 72, 72, 72]


def test_search_saves_score_missing_skills_run_and_only_users_context(db):
    source = _source(db)
    db.add_all(
        [
            Memory(user_id=1, agent="job", text="Prefers small teams"),
            Memory(user_id=1, agent="planner", text="Private planner preference"),
            Memory(user_id=2, agent="job", text="Other account's private preference"),
            Resume(
                user_id=1,
                is_main=True,
                structured_content={
                    "experience": [{"title": "Platform Engineer"}],
                    "contact": {"email": "withheld@example.org"},
                },
                years_experience=4,
            ),
        ]
    )
    llm = FakeLLM({"score_job": [_score()]})
    with _http([_posting(1)]) as client:
        run = run_search(db, 1, llm=llm, now=NOW, client=client)
    db.commit()
    job = db.scalar(select(Job).where(Job.user_id == 1))
    assert (job.source_id, job.source_job_id, job.score, job.meets_requirements) == (
        source.id,
        "1",
        82,
        True,
    )
    assert job.required_skills == ["JavaScript", "Kubernetes"]
    assert job.nice_to_have_skills == ["PostgreSQL"]
    assert job.missing_skills == ["Kubernetes"]
    assert (job.years_required, job.salary, job.remote) == (
        "3+ years",
        "$120k",
        "Hybrid",
    )
    assert run.status == "completed" and run.counts["matched"] == 1
    assert db.get(User, 1).last_search_at == NOW
    payload = json.loads(llm.calls[0].messages[-1]["content"])
    assert payload["memories"] == ["Prefers small teams"]
    assert payload["resume"]["experience"] == [{"title": "Platform Engineer"}]
    assert "contact" not in payload["resume"]


@pytest.mark.parametrize("signal", ["url", "source", "board", "title", "description"])
def test_deduplicates_on_each_signal_without_merging_users(db, signal):
    first = {
        "title": "ML Engineer",
        "company": "Acme",
        "location": "NY",
        "description": "Build machine learning services",
        "source_type": "rss",
        "source_id": "first",
        "url": "https://www.example.org/jobs/1/?utm_campaign=social",
    }
    second = {
        "title": "Data Scientist",
        "company": "Acme",
        "location": "NY",
        "description": "Own model experiments",
        "source_type": "serpapi",
        "source_id": "second",
        "url": "https://example.org/jobs/2",
    }
    if signal == "url":
        second["url"] = "http://example.org/jobs/1#apply"
    elif signal == "source":
        second.update(source_type="rss", source_id="first")
    elif signal == "board":
        first["url"] = "https://example.org/jobs?gh_jid=42"
        second["url"] = "https://job-boards.greenhouse.io/acme/jobs/42"
    elif signal == "title":
        second["title"] = "ml engineer"
    else:
        second["description"] = "Build machine learning services!"
    a, b = (FetchedJob(JobRecord(posted_date=None, **item)) for item in (first, second))
    rows = deduplicate_jobs(db, 1, [a, b])
    assert len(rows) == 1
    db.add_all(rows)
    db.flush()
    assert deduplicate_jobs(db, 1, [b]) == []
    assert len(deduplicate_jobs(db, 2, [b])) == 1


def test_excludes_company_title_and_keywords_and_requires_target_title_and_keywords(db):
    _source(db)
    profile = _profile(db)
    profile.target_titles = ["Engineer"]
    profile.excluded_companies = ["Ads Inc"]
    profile.excluded_titles = ["Manager"]
    profile.exclude_keywords = ["crypto"]
    profile.include_keywords = ["Python"]
    llm = FakeLLM({"score_job": [_score()]})
    with _http(
        [
            _posting(1, "Engineer", "Python for the ads team", "Ads Inc"),
            _posting(2, "Engineering Manager", "Python team leadership"),
            _posting(3, "Engineer 3", "Python crypto project"),
            _posting(4, "Accountant", "Python accounting"),
            _posting(5, "Engineer 5", "Java data pipelines"),
            _posting(6, "Engineer 6", "Python model serving"),
        ]
    ) as client:
        run = run_search(db, 1, llm=llm, now=NOW, client=client)
    assert run.counts["filtered"] == 5
    assert list(db.scalars(select(Job.title))) == ["Engineer 6"]
    assert len(llm.calls) == 1


def test_sponsorship_refusal_overrides_llm_and_silent_postings_stay(db):
    _source(db)
    _profile(db).visa_sponsorship = True
    llm = FakeLLM(
        {
            "score_job": [
                _score(sponsorship="offered"),
                _score(sponsorship="not_offered"),
            ]
        }
    )
    with _http(
        [
            _posting(1, description="We do not offer visa sponsorship for this role."),
            _posting(2, description="Run a machine learning platform."),
        ]
    ) as client:
        run = run_search(db, 1, llm=llm, now=NOW, client=client)
    rows = list(db.scalars(select(Job).order_by(Job.id)))
    assert [(job.sponsorship, job.meets_requirements) for job in rows] == [
        ("not_offered", False),
        ("unknown", True),
    ]
    assert run.counts["matched"] == 1


def test_target_discovery_adds_boost_and_caps_the_score(db):
    _profile(db).target_companies = ["Acme"]
    llm = FakeLLM({"score_job": [_score(score=98)]})
    with _http([_posting(1)]) as client:
        run = run_search(db, 1, llm=llm, now=NOW, client=client)
    job = db.scalar(select(Job))
    assert run.counts["fetched"] == 1
    assert (job.company, job.is_target_company, job.score) == ("Acme", True, 100)


def test_cap_queues_overflow_and_next_run_drains_without_scoring_duplicates(db):
    _source(db)
    llm = FakeLLM({"score_job": [_score(), _score()]})
    with _http([_posting(1), _posting(2)]) as client:
        first = run_search(db, 1, llm=llm, now=NOW, max_evaluations=1, client=client)
        db.commit()
        assert first.counts["queued"] == 1
        assert list(db.scalars(select(Job.score).order_by(Job.id))) == [82, None]
        second = run_search(db, 1, llm=llm, now=NOW, max_evaluations=1, client=client)
    assert second.counts["duplicates"] == 2
    assert second.counts["scored"] == 1
    assert second.counts["queued"] == 0
    assert list(db.scalars(select(Job.score).order_by(Job.id))) == [82, 82]
    assert len(llm.calls) == 2


def test_fetch_failure_does_not_stop_other_sources_and_updates_stats(db):
    broken = _source(db, slug="unavailable")
    working = _source(db)
    bad = "https://boards-api.greenhouse.io/v1/boards/unavailable/jobs?content=true"
    llm = FakeLLM({"score_job": [_score()]})
    with _http([_posting(1)], {bad: httpx.Response(503)}) as client:
        run = run_search(db, 1, llm=llm, now=NOW, client=client)
    assert run.status == "partial" and run.counts["source_errors"] == 1
    assert [
        (row.source_id, row.errors, row.jobs_found, row.health_status)
        for row in db.scalars(select(SourceStat).order_by(SourceStat.source_id))
    ] == [(broken.id, 1, 0, "unhealthy"), (working.id, 0, 1, "healthy")]
    assert db.scalar(select(Job)).source_id == working.id


def test_provider_failure_keeps_an_unscored_job_for_later(db):
    _source(db)
    llm = FakeLLM({"score_job": [LLMProviderError("unavailable"), _score()]})
    with _http([_posting(1)]) as client:
        failed = run_search(db, 1, llm=llm, now=NOW, client=client)
        assert failed.status == "partial" and failed.counts["queued"] == 1
        rerun = run_search(db, 1, llm=llm, now=NOW, client=client)
    assert rerun.counts["matched"] == 1


def test_funding_and_direct_board_duplicates_keep_the_funding_link(db, monkeypatch):
    _source(db)
    feed = "https://news.example/funding"
    source = Source(user_id=1, type="funding", config={"feed_urls": [feed]})
    db.add(source)
    monkeypatch.setattr(
        "app.sources.public_web.socket.getaddrinfo",
        lambda *args, **kwargs: [(0, 0, 0, "", ("1.1.1.1", 0))],
    )
    response = httpx.Response(
        200,
        text=(
            "<rss version='2.0'><channel><item><title>Acme raises seed</title>"
            "</item></channel></rss>"
        ),
    )
    llm = FakeLLM(
        {
            "funding_news": [
                {
                    "items": [
                        {
                            "item_key": sha256(b"acme raises seed").hexdigest(),
                            "is_funding": True,
                            "company": "Acme",
                            "round": "Seed",
                            "amount": "$2M",
                            "industry": None,
                            "website": None,
                        }
                    ]
                }
            ],
            "score_job": [_score()],
        }
    )
    with _http([_posting(1)], {feed: response}) as client:
        run = run_search(db, 1, llm=llm, now=NOW, client=client)
    assert run.counts["fetched"] == 2 and run.counts["duplicates"] == 1
    job = db.scalar(select(Job))
    assert job.source_id == source.id
    assert db.get(FundedCompany, job.funded_company_id).company == "Acme"


def test_scheduled_search_runs_only_due_users_and_isolates_failure(sessions):
    with sessions.begin() as db:
        _profile(db, 1).search_frequency_hours = 24
        _profile(db, 2).search_frequency_hours = 12
        db.get(User, 2).last_search_at = NOW - timedelta(hours=12)
        _profile(db, 3).search_frequency_hours = 12
        db.get(User, 3).last_search_at = NOW - timedelta(hours=11)
    count = 0

    def llm_factory():
        nonlocal count
        count += 1
        if count == 1:
            raise LLMProviderError("unavailable")
        return FakeLLM({})

    assert run_due_searches(sessions, NOW, llm_factory=llm_factory) == [2]
    assert count == 2
    with sessions() as db:
        assert [
            (row.user_id, row.finished_at) for row in db.scalars(select(SearchRun))
        ] == [(2, NOW)]
        assert db.get(User, 2).last_search_at == NOW
        assert db.get(User, 4).last_search_at is None
