import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routes.common import DemoUser, get_current_user
from app.ui_fixtures import CHAT_MESSAGES, JOBS


@pytest.fixture
def route_client():
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize(
    ("path", "content"),
    [
        (
            "/jobs",
            (
                "Northstar Labs",
                "https://northstar.example/jobs/ml-engineer",
                "Asks 5+ years; your resume shows 4.",
                "Fits your Python",
                "94",
                "United States · Remote",
                "Offered",
                "$155,000–$185,000",
                "Kubernetes",
                "83%",
                "Covered",
                "Experiment tracking",
                "Missing",
                "Tailor resume",
                "Target company",
                "Recently funded",
                "2026-05-12",
                "Like",
                "Dislike",
                "Feedback reason",
                "Add apply task",
            ),
        ),
        (
            "/job-agent",
            (
                "What job titles are you targeting?",
                "3 sample roles",
                "Prefers small teams building developer tools.",
                "Agency recruiter",
                "Send message",
                "5+ years",
                "Fits your Python",
            ),
        ),
    ],
)
def test_sample_page(route_client, path, content):
    response = route_client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    for text in content:
        assert text in response.text
    assert 'aria-current="page"' in response.text


def test_sample_jobs_are_ranked_and_filterable(route_client):
    html = route_client.get("/jobs").text
    assert (
        html.index("Northstar Labs")
        < html.index("Signal Harbor")
        < html.index("Cedar Computing")
    )
    html = route_client.get(
        "/jobs",
        params={"min_score": 80, "status": "interested", "source": "Greenhouse"},
    ).text
    assert "Signal Harbor" in html
    assert "Northstar Labs" not in html
    assert "Cedar Computing" not in html
    assert "No sample jobs match" in route_client.get("/jobs?min_score=100").text


def test_job_chat_returns_canned_json_without_persisting(route_client):
    response = route_client.post(
        "/api/job-agent/chat", json={"message": "Rate this job"}
    )
    assert response.status_code == 200
    assert response.json() == {
        "reply": "This is a sample reply. Your message was not saved and no search was run."
    }
    assert "Rate this job" not in route_client.get("/job-agent").text
    assert (
        route_client.post("/api/job-agent/chat", json={"message": "  "}).status_code
        == 422
    )


def test_preview_escapes_job_and_agent_text_and_omits_unsafe_links(
    route_client, monkeypatch
):
    text = "<preview-marker>"
    monkeypatch.setitem(JOBS[0], "title", text)
    monkeypatch.setitem(JOBS[0], "url", "file:///example")
    monkeypatch.setitem(CHAT_MESSAGES[0], "content", text)
    for path in ("/jobs", "/job-agent"):
        html = route_client.get(path).text
        assert text not in html
        assert "&lt;preview-marker&gt;" in html
        assert 'href="file:///example"' not in html


def test_demo_records_respect_current_user_dependency(route_client, monkeypatch):
    monkeypatch.setitem(
        app.dependency_overrides, get_current_user, lambda: DemoUser(2, "Other user")
    )
    assert "Northstar Labs" not in route_client.get("/jobs").text
    assert "Prefers small teams" not in route_client.get("/job-agent").text


@pytest.mark.parametrize("asset", ["style.css", "chat.js"])
def test_static_assets(route_client, asset):
    assert route_client.get(f"/static/{asset}").status_code == 200
