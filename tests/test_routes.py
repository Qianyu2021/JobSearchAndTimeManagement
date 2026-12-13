from io import BytesIO

import pytest
from bs4 import BeautifulSoup
from docx import Document
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app import ui_fixtures
from app.main import app
from app.routes.common import DemoUser, get_current_user
from app.ui_fixtures import CHAT_MESSAGES, DEMO_DATE, JOBS, get_day_plan, get_week_study


@pytest.fixture
def route_client(monkeypatch):
    monkeypatch.setattr(ui_fixtures, "_STATE", {})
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
            ("Kubernetes", "3.0", "Market demand", "Suggested", "1 of 3 sessions done"),
        ),
        (
            "/sources",
            (
                "https://datajobs.example/feed.xml",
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


def test_job_chat_send_contract(route_client):
    endpoint = "/api/job-agent/chat"

    def send(message):
        response = route_client.post(endpoint, json={"message": message})
        assert response.status_code == 200, response.text
        return response.json()

    assert send("Data engineer")["onboarding"]["status"] == "resume"
    assert send("skip resume")["onboarding"]["status"] == "confirmation"
    assert send("yes")["onboarding"]["status"] == "complete"
    result = send("Which roles fit <sample>?")
    assert result["intent"] == "question"
    assert set(result["message"]) == {"id", "role", "content"}
    assert result["message"]["role"] == "assistant"
    assert "Which roles fit &lt;sample&gt;?" in route_client.get("/job-agent").text
    result = send("search now")
    assert result["intent"] == "search"
    assert result["search"]["new_matches"] == 3
    assert set(result["search"]["top_matches"][0]) == {
        "id",
        "title",
        "company",
        "url",
        "years_required",
        "why_picked",
        "score",
    }
    result = send("search weekly")
    assert result["intent"] == "settings"
    assert result["adjustment"]["status"] == "pending"
    assert "Every 24 hours" in route_client.get("/settings").text
    assert send("dislike job 1")["feedback"]["hidden"] is True
    assert "Northstar Labs" not in route_client.get("/jobs").text
    assert route_client.post(endpoint, json={"message": "  "}).status_code == 422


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


@pytest.mark.parametrize("asset", ["style.css", "chat.js", "actions.js"])
def test_static_assets(route_client, asset):
    assert route_client.get(f"/static/{asset}").status_code == 200


def test_jobs_hide_rejected_queued_and_disliked_results(route_client, monkeypatch):
    monkeypatch.setitem(JOBS[1], "meets_requirements", False)
    monkeypatch.setitem(JOBS[2], "score", None)
    html = route_client.get("/jobs").text
    assert "Signal Harbor" not in html and "Cedar Computing" not in html
    feedback = route_client.post(
        "/api/jobs/1/feedback", json={"feedback": "dislike", "reason": "Sample reason"}
    )
    assert feedback.status_code == 200
    assert feedback.json() == {
        "job_id": 1,
        "feedback": "dislike",
        "hidden": True,
        "memory": {"id": 101, "origin": "job:1", "text": "Dislikes: Sample reason"},
        "adjustment": None,
        "rescored": 0,
    }
    assert "Northstar Labs" not in route_client.get("/jobs").text
    assert "Sample reason" in route_client.get("/job-agent").text
    route_client.post("/api/jobs/1/feedback", json={"feedback": "like"})
    assert "Northstar Labs" in route_client.get("/jobs").text


def test_job_status_application_and_task_lifecycle(route_client):
    response = route_client.patch("/api/jobs/2/status", json={"status": "applied"})
    assert response.json() == {"job_id": 2, "status": "applied", "resume_id": 1}
    assert "Signal Harbor" in route_client.get("/jobs?status=applied").text
    endpoint = "/api/jobs/2/apply-task"
    created = route_client.post(endpoint).json()
    task_id = created["task_id"]
    assert route_client.post(endpoint).json()["task_id"] == task_id
    assert any(
        item["id"] == task_id and item["job_id"] == 2
        for item in created["plan"]["unscheduled"]
    )
    assert (
        "Apply: Data Platform Engineer @ Signal Harbor"
        in route_client.get("/today").text
    )
    endpoint = f"/api/tasks/{task_id}/completion"
    assert route_client.patch(endpoint, json={"done": True}).json()["done"] is True
    html = BeautifulSoup(route_client.get("/today").text, "html.parser")
    assert html.select_one(f'[data-task-action$="{endpoint}"]').has_attr("checked")
    assert route_client.patch(endpoint, json={"done": False}).json()["done"] is False
    assert route_client.patch(endpoint, json={"done": "false"}).status_code == 422


def test_planner_proposal_only_adds_tasks_after_approval(route_client):
    rows = ui_fixtures.get_chat(1)
    assert set(rows[0]) == {"id", "role", "content", "proposal", "status"}
    assert "Review portfolio" not in route_client.get("/today").text
    endpoint = "/api/planner/proposals/7/review"
    result = route_client.post(endpoint, json={"approve": True}).json()
    assert result["status"] == "accepted" and len(result["plans"]) == 1
    assert "Review portfolio" in route_client.get("/today").text
    assert route_client.post(endpoint, json={"approve": True}).status_code == 409


def test_job_agent_onboarding_memories_and_adjustments(route_client):
    state = ui_fixtures.get_job_agent_state(1)
    assert set(state) == {"onboarding", "messages", "memories", "adjustments"}
    base = "/api/job-agent/onboarding"
    assert route_client.post(f"{base}/start").json()["status"] == "topic:0"
    assert (
        route_client.post(f"{base}/answer", json={"message": "Data Engineer"}).json()[
            "status"
        ]
        == "resume"
    )
    assert (
        route_client.post(f"{base}/resume", json={"resume_id": 1}).json()["status"]
        == "confirmation"
    )
    assert "Data Engineer" not in route_client.get("/settings").text
    assert (
        route_client.post(f"{base}/confirm", json={"approve": True}).json()["status"]
        == "complete"
    )
    assert "Data Engineer" in route_client.get("/settings").text
    memory = "/api/job-agent/memories/1"
    assert (
        route_client.patch(memory, json={"text": "Prefer sample <roles>"}).status_code
        == 200
    )
    assert "Prefer sample &lt;roles&gt;" in route_client.get("/job-agent").text
    assert route_client.delete(memory).json()["deleted"] is True
    assert "Prefer sample" not in route_client.get("/job-agent").text
    assert route_client.delete("/api/job-agent/memories/2").status_code == 404
    adjustment = "/api/job-agent/adjustments/1/review"
    assert (
        route_client.post(adjustment, json={"approve": True}).json()["status"]
        == "accepted"
    )
    assert "Agency recruiter" in route_client.get("/settings").text
    assert route_client.post(adjustment, json={"approve": False}).status_code == 409


def test_skill_preferences_flow_into_jobs_and_planner(route_client):
    row = ui_fixtures.get_suggestions(1)[0]
    assert row == {
        "skill": "Kubernetes",
        "job_ids": [1, 3],
        "missing_count": 2,
        "weighted_count": 3.0,
        "fraction": 2 / 3,
        "market_count": 2,
        "known": False,
        "suggested": True,
    }
    endpoint = "/api/skills/preferences"
    assert route_client.patch(
        endpoint, json={"skill": "k8s", "preference": "have"}
    ).json() == {
        "skill": "Kubernetes",
        "preference": "have",
    }
    assert ui_fixtures.get_job_missing_skills(1, 1) == []
    assert "Missing in 2 jobs" not in route_client.get("/planner/chat").text
    soup = BeautifulSoup(route_client.get("/jobs").text, "html.parser")
    assert "Missing skills</dt><dd>None" in str(soup.select_one("#job-1"))
    assert (
        route_client.patch(
            endpoint, json={"skill": "Kubernetes", "preference": "ignore"}
        ).status_code
        == 200
    )
    assert "Clear preference" in route_client.get("/skills").text
    assert (
        route_client.patch(
            endpoint, json={"skill": "Kubernetes", "preference": None}
        ).status_code
        == 200
    )
    assert ui_fixtures.get_job_missing_skills(1, 1) == ["Kubernetes"]


@pytest.mark.parametrize("action", ["accept", "edit", "reject"])
def test_tailoring_version_review_and_explicit_apply_to_main(route_client, action):
    response = route_client.post("/api/resumes/tailoring", json={"job_id": 1})
    assert response.status_code == 200
    result = response.json()
    assert set(result) == {"suggestions", "rejected_count", "formatting_tips"}
    suggestion = result["suggestions"][0]
    assert suggestion["job_id"] == 1
    html = route_client.get("/resume?job_id=1").text
    assert "Based on" in html and suggestion["evidence"] in html
    payload = {"action": action}
    if action == "edit":
        payload["edited_text"] = "Evaluated <sample> model outputs."
    endpoint = f"/api/resumes/suggestions/{suggestion['id']}/review"
    result = route_client.post(endpoint, json=payload).json()
    assert (
        result["suggestion"]["status"]
        == {"accept": "accepted", "edit": "edited", "reject": "rejected"}[action]
    )
    assert ui_fixtures.get_resume(1)["id"] == 1
    assert route_client.post(endpoint, json=payload).status_code == 409
    if action == "reject":
        assert result["version"] is None
    else:
        version = result["version"]
        assert version["job_id"] == 1 and not version["is_main"]
        resume_id = version["id"]
        data = route_client.get(f"/resumes/{resume_id}/download")
        assert data.status_code == 200
        assert version["text"].splitlines() == [
            p.text for p in Document(BytesIO(data.content)).paragraphs
        ]
        print_html = route_client.get(f"/resumes/{resume_id}/print").text
        assert "<sample>" not in print_html
        if action == "edit":
            assert "&lt;sample&gt;" in print_html
        assert route_client.patch(
            "/api/resumes/selection", json={"resume_id": resume_id}
        ).json()["is_active"]
        main = route_client.post(f"/api/resumes/{resume_id}/apply-to-main").json()
        assert main["is_main"] and main["is_active"] and main["id"] != resume_id


def test_upload_accepts_supported_formats_without_retaining_private_content(
    route_client,
):
    pdf, word = BytesIO(), BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    writer.write(pdf)
    document = Document()
    document.add_paragraph("Sample resume")
    document.save(word)
    endpoint = "/api/resumes/upload"
    for filename, content in [
        ("sample.pdf", pdf.getvalue()),
        ("sample.docx", word.getvalue()),
        ("sample.txt", b"Sample resume"),
    ]:
        result = route_client.post(endpoint, files={"file": (filename, content)})
        assert result.status_code == 200, result.text
        assert result.json()["text"] == "" and result.json()["filename"] is None
    result = route_client.post(
        endpoint, files={"pasted_text": (None, "private preview text")}
    )
    assert result.status_code == 200 and "private preview text" not in result.text
    assert len(ui_fixtures.list_resumes(1)) == 2


@pytest.mark.parametrize(
    ("filename", "content", "status"),
    [
        ("sample.exe", b"Sample resume", 415),
        ("sample.pdf", b"%PDF-not-a-pdf", 415),
        ("sample.docx", b"PK\x03\x04invalid", 415),
        ("sample.txt", b"\xff", 415),
        ("sample.txt", b"", 422),
        ("sample.txt", b"x" * (5 * 1024 * 1024 + 1), 413),
    ],
)
def test_upload_rejects_invalid_files(route_client, filename, content, status):
    assert (
        route_client.post(
            "/api/resumes/upload", files={"file": (filename, content)}
        ).status_code
        == status
    )


def test_upload_rejects_large_stream_and_mixed_input(route_client):
    endpoint = "/api/resumes/upload"
    assert (
        route_client.post(
            endpoint,
            files={"file": ("sample.txt", b"text"), "pasted_text": (None, "text")},
        ).status_code
        == 422
    )
    body = (b"x" * 1024 * 1024 for _ in range(6))
    assert (
        route_client.post(
            endpoint,
            content=body,
            headers={"Content-Type": "multipart/form-data; boundary=sample"},
        ).status_code
        == 413
    )


def test_mutations_share_csrf_and_user_guards(route_client, monkeypatch):
    cases = [
        ("POST", "/api/jobs/1/feedback", {"feedback": "like"}),
        ("PATCH", "/api/jobs/1/status", {"status": "applied"}),
        ("POST", "/api/jobs/1/apply-task", None),
        ("PATCH", "/api/tasks/1/completion", {"done": True}),
        ("POST", "/api/resumes/suggestions/1/review", {"action": "reject"}),
        ("DELETE", "/api/job-agent/memories/1", None),
        ("PATCH", "/api/skills/preferences", {"skill": "Go", "preference": "have"}),
        ("POST", "/api/resumes/upload", None),
    ]
    for method, path, payload in cases:
        assert (
            route_client.request(
                method, path, json=payload, headers={"Origin": "https://other.example"}
            ).status_code
            == 403
        )
    monkeypatch.setitem(
        app.dependency_overrides, get_current_user, lambda: DemoUser(2, "Other user")
    )
    for method, path, payload in cases[:-1]:
        assert route_client.request(method, path, json=payload).status_code == 404
