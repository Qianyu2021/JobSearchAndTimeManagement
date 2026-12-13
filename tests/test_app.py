from threading import Event

from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app import db, main


def test_app_serves_openapi(monkeypatch):
    engine = db.make_engine("sqlite:///:memory:")
    monkeypatch.setattr(db, "get_engine", lambda: engine)
    first_tick = Event()

    def record_tick(*, now):
        assert now.utcoffset() is not None
        assert inspect(engine).has_table("tasks")
        first_tick.set()

    monkeypatch.setattr(main, "run_planner_tick", record_tick)
    try:
        with TestClient(main.app) as client:
            response = client.get("/openapi.json")
            assert first_tick.wait(timeout=2)
    finally:
        engine.dispose()
    assert response.status_code == 200
    assert response.json()["info"]["title"] == "JobPilot"
