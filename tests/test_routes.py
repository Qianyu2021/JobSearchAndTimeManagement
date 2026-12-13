import pytest
from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

from app.main import app
from app.routes.common import DemoUser, get_current_user
from app.ui_fixtures import CHAT_MESSAGES, DEMO_DATE, JOBS, get_day_plan, get_week_study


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
        (
            "/today",
            (
                "Review new job matches",
                "Carried 1×",
                "Commitment",
                "45 min",
                "Kubernetes, session 2 of 3",
                "Portfolio cleanup",
                "Top new job matches",
                "94/100",
                "Open suggestions",
                "Agency recruiter",
            ),
        ),
        (
            "/plan",
            (
                "Week view",
                "View date",
                "Deploy a sample app",
                "Practice Kubernetes services",
                "Rebuild plan",
                "Add to-dos",
            ),
        ),
        (
            "/planner/chat",
            (
                "Which hours can you set aside",
                "Add 45 minutes",
                "Tomorrow: review saved roles",
                "Proposed topics",
                "Platform interview prep",
                "Approve",
                "Request changes",
            ),
        ),
        (
            "/resume",
            (
                "resume-v2.pdf",
                "Main resume",
                "Upload resume",
                "General suggestions",
                "signal-harbor-tailored.docx",
                "Tailored version",
                "Download Word",
                "Print to PDF",
            ),
        ),
        (
            "/skills",
            ("Kubernetes", "5.5", "Market demand", "Suggested", "1 of 3 sessions done"),
        ),
        (
            "/sources",
            (
                "Data engineering feed",
                "Turn on",
                "Add source",
                "Run search now",
                "Last search log",
                "19 jobs found",
            ),
        ),
        (
            "/funding",
            (
                "Northstar Labs",
                "Series B",
                "$40M",
                "https://northstar.example/jobs",
                "Detected board: Ashby",
                "Machine Learning Engineer",
            ),
        ),
        (
            "/settings",
            (
                "Job requirements",
                "Required · H-1B",
                "Every 24 hours",
                "Weekly availability",
                "Activity log",
                "Source retry succeeded",
                "Undo",
            ),
        ),
        (
            "/learned",
            (
                "Prefers small teams building developer tools.",
                "Prefers hard tasks in the morning.",
                "estimated 30 min, took 45 min",
                "Source rankings",
                "Finished 9 of the last 10",
                "Undo",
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


def test_navigation_links_all_sample_pages(route_client):
    response = route_client.get("/")
    assert response.url.path == "/today"
    soup = BeautifulSoup(response.text, "html.parser")
    assert {
        link["href"].removeprefix("http://testserver") for link in soup.select("nav a")
    } == {
        "/today",
        "/plan",
        "/planner/chat",
        "/resume",
        "/jobs",
        "/job-agent",
        "/skills",
        "/sources",
        "/funding",
        "/settings",
        "/learned",
    }


def test_planner_fixtures_follow_read_service_contract():
    plan = get_day_plan(1, DEMO_DATE)
    assert set(plan) == {"date", "timezone", "scheduled", "unscheduled", "commitments"}
    assert (plan["date"], plan["timezone"]) == ("2026-05-13", "America/New_York")
    assert plan["commitments"] == [
        {"start": "2026-05-13T12:00:00-04:00", "end": "2026-05-13T13:00:00-04:00"}
    ]
    for task in [*plan["scheduled"], *plan["unscheduled"]]:
        assert set(task) == {
            "id",
            "title",
            "kind",
            "estimated_minutes",
            "actual_minutes",
            "priority",
            "deadline",
            "done",
            "carry_over_count",
            "study_session_id",
            "job_id",
            "start",
            "end",
        }
    assert plan["scheduled"][0]["start"] == "2026-05-13T09:00:00-04:00"
    assert plan["unscheduled"][0]["start"] is plan["unscheduled"][0]["end"] is None
    week = get_week_study(1, DEMO_DATE)
    assert len(week) == 7
    assert week[0] == {"date": "2026-05-13", "study": [plan["scheduled"][2]]}
    assert week[-1] == {"date": "2026-05-19", "study": []}
    assert get_day_plan(2, DEMO_DATE)["scheduled"] == []


def test_plan_date_selection_and_empty_day(route_client):
    response = route_client.get("/plan", params={"day": "2026-05-14"})
    assert response.status_code == 200
    soup = BeautifulSoup(response.text, "html.parser")
    assert soup.select_one("input[type=date]")["value"] == "2026-05-14"
    assert "Review saved roles" in soup.select_one(".timeline").text
    assert "Kubernetes, session 3 of 3" in soup.select_one(".timeline").text
    assert [cell.text for cell in soup.select("tbody th")] == [
        "Thu, May 14",
        "Fri, May 15",
        "Sat, May 16",
        "Sun, May 17",
        "Mon, May 18",
        "Tue, May 19",
        "Wed, May 20",
    ]
    html = route_client.get("/plan?day=2026-05-15").text
    assert "No sample blocks for this date." in html
    assert "No unscheduled tasks." in html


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


def test_planner_chat_is_separate_and_returns_canned_json(route_client):
    response = route_client.post(
        "/api/planner/chat", json={"message": "Move this task"}
    )
    assert response.status_code == 200
    assert response.json() == {
        "reply": "This is a sample reply. Your message was not saved and no plan was changed."
    }
    html = route_client.get("/planner/chat").text
    assert "Move this task" not in html
    assert "What job titles are you targeting?" not in html
    assert (
        route_client.post("/api/planner/chat", json={"message": " "}).status_code == 422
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
