from fastapi.testclient import TestClient

from app import db, main


def test_app_serves_openapi(monkeypatch):
    engine = db.make_engine("sqlite:///:memory:")
    monkeypatch.setattr(db, "get_engine", lambda: engine)
    monkeypatch.setattr(main, "get_engine", lambda: engine)
    try:
        with TestClient(main.app) as client:
            response = client.get("/openapi.json")
    finally:
        engine.dispose()
    assert response.status_code == 200
    assert response.json()["info"]["title"] == "JobPilot"
