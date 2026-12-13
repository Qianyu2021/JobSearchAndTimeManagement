"""Sample records for the UI preview. No database writes or service calls."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

DEMO_USER = {"id": 1, "display_name": "Demo user"}
DEMO_DATE = date(2026, 5, 13)
DEMO_TOMORROW = DEMO_DATE + timedelta(days=1)
DEMO_TIMEZONE = "America/New_York"

JOB_STATUSES = (
    "new",
    "interested",
    "applied",
    "interview",
    "offer",
    "rejected",
    "dismissed",
)

JOBS = (
    {
        "id": 1,
        "user_id": 1,
        "title": "Machine Learning Engineer",
        "company": "Northstar Labs",
        "url": "https://northstar.example/jobs/ml-engineer",
        "location": "United States",
        "remote": "Remote",
        "source_type": "Ashby",
        "posted_date": "2026-05-12",
        "years_required": "5+ years",
        "experience_gap": "Asks 5+ years; your resume shows 4.",
        "score": 94,
        "why_picked": "Fits your Python and model evaluation experience. The team is remote "
        "in the US and offers sponsorship.",
        "sponsorship": "Offered",
        "salary": "$155,000–$185,000",
        "missing_skills": ["Kubernetes"],
        "target_company": True,
        "funding_badge": "Recently funded · Series B, $40M",
        "status": "new",
    },
    {
        "id": 2,
        "user_id": 1,
        "title": "Data Platform Engineer",
        "company": "Signal Harbor",
        "url": "https://signalharbor.example/careers/data-platform",
        "location": "New York",
        "remote": "Hybrid",
        "source_type": "Greenhouse",
        "posted_date": "2026-05-11",
        "years_required": "3–5 years",
        "experience_gap": None,
        "score": 86,
        "why_picked": "The role builds Python and Airflow data pipelines, close to your "
        "recent work. The hybrid schedule matches your New York preference.",
        "sponsorship": "Unknown",
        "salary": "",
        "missing_skills": ["Go"],
        "target_company": False,
        "funding_badge": "",
        "status": "interested",
    },
    {
        "id": 3,
        "user_id": 1,
        "title": "Applied AI Engineer",
        "company": "Cedar Computing",
        "url": "https://cedar.example/jobs/applied-ai",
        "location": "Boston",
        "remote": "Onsite",
        "source_type": "Lever",
        "posted_date": "2026-05-09",
        "years_required": "Not stated",
        "experience_gap": None,
        "score": 77,
        "why_picked": "You have the Python and retrieval experience the project calls for. "
        "The role is onsite, unlike your preferred remote setup.",
        "sponsorship": "Not offered",
        "salary": "$140,000–$165,000",
        "missing_skills": [],
        "target_company": False,
        "funding_badge": "",
        "status": "new",
    },
)

RESUME_MATCHES = (
    {
        "user_id": 1,
        "job_id": 1,
        "resume_id": 1,
        "match_pct": 83,
        "covered": ["Python", "Model evaluation"],
        "hidden": ["Experiment tracking"],
        "missing": ["Kubernetes"],
    },
    {
        "user_id": 1,
        "job_id": 2,
        "resume_id": 1,
        "match_pct": 78,
        "covered": ["Python", "Airflow"],
        "hidden": ["Data quality checks"],
        "missing": ["Go"],
    },
    {
        "user_id": 1,
        "job_id": 3,
        "resume_id": 1,
        "match_pct": 92,
        "covered": ["Python", "Retrieval"],
        "hidden": ["Scoring rubrics"],
        "missing": [],
    },
)

CHAT_MESSAGES = (
    {
        "id": 1,
        "user_id": 1,
        "agent": "job",
        "role": "assistant",
        "content": "What job titles are you targeting?",
    },
    {
        "id": 2,
        "user_id": 1,
        "agent": "job",
        "role": "user",
        "content": "Machine learning or platform engineering on a small team.",
    },
    {
        "id": 3,
        "user_id": 1,
        "agent": "job",
        "role": "assistant",
        "content": "I found 3 sample roles. The strongest match is Northstar Labs.",
    },
    {
        "id": 4,
        "user_id": 1,
        "agent": "planner",
        "role": "assistant",
        "content": "Which hours can you set aside each week for job search and study?",
    },
    {
        "id": 5,
        "user_id": 1,
        "agent": "planner",
        "role": "user",
        "content": "Mornings for applications. Add 45 minutes of Kubernetes practice.",
    },
    {
        "id": 6,
        "user_id": 1,
        "agent": "planner",
        "role": "assistant",
        "content": "Tomorrow: review saved roles and practice Kubernetes services. "
        "Portfolio cleanup is still unscheduled.",
    },
)

MEMORIES = (
    {
        "id": 1,
        "user_id": 1,
        "agent": "job",
        "text": "Prefers small teams building developer tools.",
    },
    {
        "id": 2,
        "user_id": 1,
        "agent": "planner",
        "text": "Prefers hard tasks in the morning.",
    },
)

ADJUSTMENTS = (
    {
        "id": 1,
        "user_id": 1,
        "field": "excluded_titles",
        "proposed_value": "Agency recruiter",
        "reason": "You said that agency roles aren't a fit.",
        "status": "pending",
    },
)

PROFILES = (
    {
        "user_id": 1,
        "target_titles": "Machine Learning Engineer, Platform Engineer",
        "include_keywords": "Python",
        "locations": "United States, New York",
        "remote_preference": "Remote or hybrid",
        "visa_sponsorship": "Required",
        "visa_type": "H-1B",
        "min_salary": "$140,000",
        "seniority": "Mid-level",
        "target_companies": "Northstar Labs",
        "excluded_companies": "None",
        "excluded_titles": "Sales",
        "exclude_keywords": "Commission only",
        "extra_requirements": "Prefer small developer-tools teams",
        "search_frequency_hours": 24,
        "skills": ["Python", "Airflow", "Model evaluation"],
        "resume_id": 1,
        "skill_min_jobs": 3,
        "skill_min_percentage": 25,
        "timezone": DEMO_TIMEZONE,
        "weekly_hours": dict.fromkeys(
            ("Mon", "Tue", "Wed", "Thu", "Fri"), "09:00–12:00"
        ),
        "study_blocks": {"Wed": "14:00–15:00", "Thu": "14:00–15:00"},
        "commitments": {"Wed": "Team meetup (12:00–13:00)"},
    },
)


def _block(day: date, start: str, end: str) -> dict:
    zone = ZoneInfo(DEMO_TIMEZONE)
    return {
        key: datetime.fromisoformat(f"{day}T{time}").replace(tzinfo=zone).isoformat()
        for key, time in (("start", start), ("end", end))
    }


def _task(
    task_id: int, title: str, minutes: int, slot: dict | None = None, **fields
) -> dict:
    return {
        "id": task_id,
        "title": title,
        "kind": "work",
        "estimated_minutes": minutes,
        "actual_minutes": None,
        "priority": 0,
        "deadline": None,
        "done": False,
        "carry_over_count": 0,
        "study_session_id": None,
        "job_id": None,
        **(slot or {"start": None, "end": None}),
        **fields,
    }


def get_day_plan(user_id: int, day: date) -> dict:
    """Stand-in for the planner day read; the shape matches the service response."""
    plan = {
        "date": day.isoformat(),
        "timezone": DEMO_TIMEZONE if user_id == DEMO_USER["id"] else "UTC",
        "scheduled": [],
        "unscheduled": [],
        "commitments": [],
    }
    if user_id != DEMO_USER["id"]:
        return plan
    if day == DEMO_DATE:
        plan["scheduled"] = [
            _task(
                1,
                "Review new job matches",
                25,
                _block(day, "09:00", "09:25"),
                actual_minutes=22,
                done=True,
            ),
            _task(
                2,
                "Apply: Machine Learning Engineer @ Northstar Labs",
                45,
                _block(day, "09:30", "10:15"),
                job_id=1,
                carry_over_count=1,
            ),
            _task(
                3,
                "Deploy a sample app",
                45,
                _block(day, "14:00", "14:45"),
                kind="study",
                study_session_id=2,
            ),
        ]
        plan["unscheduled"] = [_task(4, "Portfolio cleanup", 60, carry_over_count=2)]
        plan["commitments"] = [_block(day, "12:00", "13:00")]
    elif day == DEMO_TOMORROW:
        plan["scheduled"] = [
            _task(6, "Review saved roles", 30, _block(day, "09:00", "09:30")),
            _task(
                5,
                "Practice Kubernetes services",
                45,
                _block(day, "14:00", "14:45"),
                kind="study",
                study_session_id=3,
            ),
        ]
    return plan


def get_week_study(user_id: int, start: date) -> list[dict]:
    result = []
    for offset in range(7):
        plan = get_day_plan(user_id, start + timedelta(days=offset))
        result.append(
            {
                "date": plan["date"],
                "study": [
                    task for task in plan["scheduled"] if task["kind"] == "study"
                ],
            }
        )
    return result


LEARNING_PLANS = (
    {
        "id": 1,
        "user_id": 1,
        "topic": "Kubernetes",
        "kind": "skill",
        "status": "active",
        "goal": "Deploy a small app and explain how Kubernetes routes traffic.",
        "deadline": "2026-05-22",
        "hours_per_week": 2,
    },
    {
        "id": 2,
        "user_id": 1,
        "topic": "Platform interview prep",
        "kind": "interview",
        "status": "draft",
        "job_id": 2,
        "deadline": "2026-05-20",
        "hours_per_week": 2,
        "goal": "Practice the data pipeline design portion of a technical interview.",
        "draft": [
            "Review the job description and prepare two project stories.",
            "Run a mock pipeline design interview.",
        ],
    },
)

STUDY_SESSIONS = (
    {
        "id": 1,
        "user_id": 1,
        "plan_id": 1,
        "position": 1,
        "title": "Pods and deployments",
        "minutes": 45,
        "status": "done",
    },
    {
        "id": 2,
        "user_id": 1,
        "plan_id": 1,
        "position": 2,
        "title": "Deploy a sample app",
        "minutes": 45,
        "status": "scheduled",
    },
    {
        "id": 3,
        "user_id": 1,
        "plan_id": 1,
        "position": 3,
        "title": "Practice Kubernetes services",
        "minutes": 45,
        "status": "scheduled",
    },
)

SKILL_COUNTS = (
    {
        "user_id": 1,
        "skill": "Kubernetes",
        "matching_jobs": 3,
        "weighted_count": 5.5,
        "market_count": 7,
        "suggested": True,
    },
    {
        "user_id": 1,
        "skill": "Go",
        "matching_jobs": 1,
        "weighted_count": 1.5,
        "market_count": 3,
        "suggested": False,
    },
)

RESUMES = (
    {
        "id": 1,
        "user_id": 1,
        "file_name": "resume-v2.pdf",
        "is_main": True,
        "job_id": None,
        "structured_content": {
            "summary": "Machine learning engineer with 4 years of experience."
        },
    },
    {
        "id": 2,
        "user_id": 1,
        "file_name": "signal-harbor-tailored.docx",
        "is_main": False,
        "job_id": 2,
        "structured_content": {"summary": "Engineer focused on Python data pipelines."},
    },
)

RESUME_SUGGESTIONS = (
    {
        "user_id": 1,
        "job_id": None,
        "kind": "Surface a hidden skill",
        "before_text": "Evaluated model outputs.",
        "after_text": "Evaluated model outputs and tracked experiments.",
        "basis": "Experiment tracking in your project notes.",
        "status": "pending",
    },
)

SOURCES = (
    {
        "id": 1,
        "user_id": 1,
        "name": "Northstar Labs",
        "type": "Ashby",
        "enabled": True,
        "config": {"slug": "northstar-labs"},
    },
    {
        "id": 2,
        "user_id": 1,
        "name": "Signal Harbor",
        "type": "Greenhouse",
        "enabled": True,
        "config": {"slug": "signal-harbor"},
    },
    {
        "id": 3,
        "user_id": 1,
        "name": "Data engineering feed",
        "type": "RSS",
        "enabled": False,
        "config": {"url": "https://datajobs.example/feed.xml"},
    },
    {
        "id": 4,
        "user_id": 1,
        "name": "Cedar Computing",
        "type": "Lever",
        "enabled": True,
        "config": {"slug": "cedar-computing"},
    },
)

SEARCH_RUNS = (
    {
        "user_id": 1,
        "date": DEMO_DATE,
        "status": "completed",
        "found_count": 19,
        "scored_count": 3,
    },
)

FUNDED_COMPANIES = (
    {
        "user_id": 1,
        "company": "Northstar Labs",
        "round": "Series B",
        "amount": "$40M",
        "industry": "Developer tools",
        "careers_url": "https://northstar.example/jobs",
        "source_id": 1,
    },
)

SOURCE_STATS = (
    {
        "user_id": 1,
        "source_id": 1,
        "jobs_found": 8,
        "jobs_liked": 3,
        "jobs_disliked": 1,
        "errors": 0,
        "health": "Healthy",
    },
    {
        "user_id": 1,
        "source_id": 2,
        "jobs_found": 7,
        "jobs_liked": 1,
        "jobs_disliked": 2,
        "errors": 1,
        "health": "Recovered",
    },
)

ESTIMATE_STATS = (
    {
        "user_id": 1,
        "kind": "Application",
        "estimated_minutes": 30,
        "actual_minutes": 45,
    },
)

COMPLETION_PATTERNS = (
    {"user_id": 1, "summary": "Finished 9 of the last 10 morning study sessions."},
)

ACTIVITY_LOG = (
    {
        "user_id": 1,
        "date": DEMO_DATE,
        "agent": "job",
        "action": "Source retry succeeded",
        "detail": "Signal Harbor timed out once; results are available after retry.",
        "undo_info": None,
    },
    {
        "user_id": 1,
        "date": DEMO_DATE,
        "agent": "planner",
        "action": "Moved application task",
        "detail": "Moved the Northstar application to the morning at your request.",
        "undo_info": {"previous_start": "11:00"},
    },
)
