from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import init_db, make_engine
from app.models import Job, Memory, User


@pytest.fixture
def engine():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    yield engine
    engine.dispose()


def test_all_tables_create_with_indexed_user_ownership(engine):
    expected = {
        "users",
        "profiles",
        "sources",
        "jobs",
        "memories",
        "adjustments",
        "chat_messages",
        "funded_companies",
        "seen_news",
        "search_runs",
        "resumes",
        "resume_matches",
        "resume_suggestions",
        "skill_prefs",
        "learning_plans",
        "study_sessions",
        "day_overrides",
        "tasks",
        "estimate_stats",
        "source_stats",
        "activity_log",
    }
    inspector = inspect(engine)
    assert set(inspector.get_table_names()) == expected
    for table in expected - {"users"}:
        assert any(
            i["column_names"] == ["user_id"] for i in inspector.get_indexes(table)
        ), table
        assert any(
            fk["constrained_columns"] == ["user_id"] and fk["referred_table"] == "users"
            for fk in inspector.get_foreign_keys(table)
        ), table
    required_columns = {
        "jobs": {
            "clean_url",
            "source_job_id",
            "board_job_id",
            "title_fingerprint",
            "description_fingerprint",
            "score",
        },
        "tasks": {
            "carry_over_count",
            "estimated_minutes",
            "actual_minutes",
            "study_session_id",
            "job_id",
        },
        "memories": {"agent"},
        "activity_log": {"undo_data"},
    }
    for table, columns in required_columns.items():
        assert columns <= {col["name"] for col in inspector.get_columns(table)}


def test_records_round_trip_and_keep_unscored_jobs(engine):
    with Session(engine) as session:
        user = User(email="test@example.invalid", password_hash="example")
        session.add(user)
        session.flush()
        job = Job(
            user_id=user.id,
            title="Developer",
            company="Example",
            url="https://example.invalid",
            posted_at=datetime(2026, 3, 1, 12, tzinfo=timezone(timedelta(hours=-5))),
        )
        session.add_all(
            [
                job,
                *(
                    Memory(user_id=user.id, agent=agent, text=agent)
                    for agent in ["job", "planner"]
                ),
            ]
        )
        session.commit()
        job_id = job.id

    with Session(engine) as session:
        saved = session.get(Job, job_id)
        assert saved.score is None
        assert saved.status == "new"
        assert saved.posted_at == datetime(2026, 3, 1, 17, tzinfo=UTC)
        assert saved.posted_at.tzinfo is UTC


def test_sqlite_enforces_foreign_keys(engine):
    with Session(engine) as session, pytest.raises(IntegrityError):
        session.add(Memory(user_id=999, agent="job", text="orphaned"))
        session.commit()


def test_file_database_uses_wal(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    try:
        with engine.connect() as conn:
            assert conn.scalar(text("PRAGMA journal_mode")) == "wal"
    finally:
        engine.dispose()
