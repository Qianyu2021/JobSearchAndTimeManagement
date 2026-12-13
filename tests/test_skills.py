import pytest
from sqlalchemy.orm import Session

from app.db import init_db, make_engine
from app.models import Job, Profile, User
from app.services import skills


@pytest.fixture
def engine(monkeypatch):
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    monkeypatch.setattr(skills, "get_engine", lambda: engine)
    with Session(engine) as session, session.begin():
        session.add_all(
            [
                User(id=1, email="one@example.invalid", password_hash="unused"),
                User(id=2, email="two@example.invalid", password_hash="unused"),
            ]
        )
        session.flush()
        session.add(Profile(user_id=1))
    yield engine
    engine.dispose()


def _job(job_id, required=(), **fields):
    return Job(
        id=job_id,
        title=f"Role {job_id}",
        company="Example",
        url=f"https://example.invalid/{job_id}",
        required_skills=list(required),
        **{"user_id": 1, "status": "interested", "meets_requirements": True, **fields},
    )


def _add(engine, *jobs):
    with Session(engine) as session, session.begin():
        session.add_all(jobs)


def _by_name(rows):
    return {row["skill"]: row for row in rows}


def test_count_threshold_is_inclusive_even_when_fraction_is_low(engine):
    _add(
        engine,
        *(_job(i, ["Python"] if i <= 3 else []) for i in range(1, 14)),
        _job(14, ["Rust"]),
        _job(15, ["Rust"]),
    )
    rows = _by_name(skills.get_skills(1)["skills"])
    assert rows["Python"]["missing_count"] == 3
    assert rows["Python"]["fraction"] == pytest.approx(3 / 15)
    assert rows["Python"]["suggested"]
    assert rows["Rust"]["missing_count"] == 2
    assert not rows["Rust"]["suggested"]


def test_fraction_is_inclusive_and_uses_minimum_occurrences(engine):
    _add(
        engine,
        *(
            _job(i, ["Docker"] if i <= 2 else ["Rust"] if i == 3 else [])
            for i in range(1, 9)
        ),
    )
    rows = _by_name(skills.get_skills(1)["skills"])
    assert rows["Docker"]["fraction"] == 0.25
    assert rows["Docker"]["suggested"]
    _add(engine, _job(9))
    assert skills.get_suggestions(1) == []

    with Session(engine) as session, session.begin():
        profile = session.query(Profile).filter_by(user_id=1).one()
        profile.skill_suggestion_min_fraction = 1 / 9
        profile.skill_suggestion_min_count = 4
    rows = _by_name(skills.get_skills(1)["skills"])
    assert rows["Rust"]["fraction"] == pytest.approx(1 / 9)
    assert not rows["Rust"]["suggested"]


def test_best_signal_counts_once_and_disliked_dismissed_and_other_users_do_not_count(
    engine,
):
    _add(
        engine,
        _job(1, ["K8s", "kubernetes"], status="interview", feedback="like"),
        _job(2, ["Kubernetes"], status="offer"),
        _job(3, ["k8s"], status="applied", feedback="like"),
        _job(4, ["K8s"]),
        _job(5, ["kubernetes"], status="new", feedback="like"),
        _job(6, ["k8s"], status="dismissed", feedback="like"),
        _job(7, ["k8s"], status="interview", feedback="dislike"),
        _job(8, ["K8s"], user_id=2, status="offer"),
        _job(9, [], status="new", nice_to_have_skills=["Kubernetes"]),
        _job(10, ["K8s"], status="new", meets_requirements=False),
    )
    report = skills.get_skills(1)
    assert (report["cared_job_count"], report["matching_job_count"]) == (5, 6)
    assert skills.get_suggestions(1) == [
        {
            "skill": "Kubernetes",
            "job_ids": [1, 2, 3, 4, 5],
            "missing_count": 5,
            "weighted_count": 11.0,
            "fraction": 1.0,
            "market_count": 6,
            "known": False,
            "suggested": True,
        }
    ]
    assert skills.get_job_missing_skills(2, 1) is None


def test_known_and_ignored_skills_update_both_reads_without_mutating_jobs(engine):
    _add(engine, _job(1, ["K8s", "JS", "Go"]), _job(2, ["Kubernetes", "js"]))
    with Session(engine) as session, session.begin():
        session.query(Profile).filter_by(user_id=1).one().skills = ["Go"]
    assert skills.get_job_missing_skills(1, 1) == ["Kubernetes", "JavaScript"]

    assert skills.set_skill_preference(1, "  k8s  ", "have") == {
        "skill": "Kubernetes",
        "preference": "have",
    }
    skills.set_skill_preference(1, "js", "ignore")
    assert skills.get_job_missing_skills(1, 1) == []
    report = _by_name(skills.get_skills(1)["skills"])
    assert "JavaScript" not in report
    assert report["Kubernetes"]["known"] and report["Kubernetes"]["market_count"] == 2
    assert report["Kubernetes"]["missing_count"] == 0
    assert skills.get_suggestions(1) == []

    skills.set_skill_preference(1, "Kubernetes", None)
    assert skills.get_job_missing_skills(1, 1) == ["Kubernetes"]
    assert [row["skill"] for row in skills.get_suggestions(1)] == ["Kubernetes"]
    with pytest.raises(skills.SkillPreferenceError):
        skills.set_skill_preference(1, "  ", "ignore")
