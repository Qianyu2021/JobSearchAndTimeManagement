from datetime import timedelta
from threading import Event

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import db
from app.main import app
from app.models import Profile, SearchRun, User
from app.services import search_background
from tests.fake_llm import FakeLLM


def test_startup_runs_due_search_only_for_opted_in_users(monkeypatch, tmp_path):
    engine = db.make_engine(f"sqlite:///{tmp_path / 'search.db'}")
    db.init_db(engine)
    monkeypatch.setattr(db, "get_engine", lambda: engine)
    monkeypatch.setattr(search_background, "get_engine", lambda: engine)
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
                Profile(user_id=1, search_frequency_hours=24),
                Profile(user_id=2, search_frequency_hours=None),
            ]
        )

    first_tick = Event()
    real_run = search_background.run_due_searches

    def fake_provider_run(session_factory, now):
        try:
            assert now.utcoffset() == timedelta(0)
            return real_run(session_factory, now, llm_factory=lambda: FakeLLM({}))
        finally:
            first_tick.set()

    monkeypatch.setattr(search_background, "run_due_searches", fake_provider_run)
    try:
        with TestClient(app) as client:
            assert client.get("/openapi.json").status_code == 200
            assert first_tick.wait(timeout=3)
        with Session(engine) as session:
            [run] = session.scalars(select(SearchRun)).all()
            assert (run.user_id, run.status) == (1, "completed")
            assert session.get(User, 1).last_search_at == run.finished_at
            assert session.get(User, 2).last_search_at is None
    finally:
        engine.dispose()
