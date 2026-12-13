from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.services import search_background


def test_app_serves_openapi(monkeypatch):
    engine = db.make_engine("sqlite:///:memory:")
    monkeypatch.setattr(db, "get_engine", lambda: engine)
    monkeypatch.setattr(search_background, "get_engine", lambda: engine)
    try:
        with TestClient(app) as client:
            response = client.get("/openapi.json")
    finally:
        engine.dispose()
    assert response.status_code == 200
    assert response.json()["info"]["title"] == "JobPilot"
