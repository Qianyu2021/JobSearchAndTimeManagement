"""Sample records for the UI preview. No database writes or service calls."""

from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from html import escape
from io import BytesIO
from threading import RLock
from zoneinfo import ZoneInfo

from docx import Document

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
        "source_id": 1,
        "source_type": "ashby",
        "posted_at": datetime(2026, 5, 12, tzinfo=UTC),
        "years_required": "5+ years",
        "score": 94,
        "meets_requirements": True,
        "why_picked": "Fits your Python and model evaluation experience. The team is remote "
        "in the US and offers sponsorship.",
        "sponsorship": "offered",
        "salary": "$155,000–$185,000",
        "missing_skills": ["Kubernetes"],
        "required_skills": ["Python", "Kubernetes"],
        "feedback": "like",
        "is_target_company": True,
        "funded_company_id": 1,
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
        "source_id": 2,
        "source_type": "greenhouse",
        "posted_at": datetime(2026, 5, 11, tzinfo=UTC),
        "years_required": "3–5 years",
        "score": 86,
        "meets_requirements": True,
        "why_picked": "The role builds Python and Airflow data pipelines, close to your "
        "recent work. The hybrid schedule matches your New York preference.",
        "sponsorship": "unknown",
        "salary": None,
        "missing_skills": ["Go"],
        "required_skills": ["Python", "Go"],
        "is_target_company": False,
        "funded_company_id": None,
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
        "source_id": 4,
        "source_type": "lever",
        "posted_at": datetime(2026, 5, 9, tzinfo=UTC),
        "years_required": None,
        "score": 77,
        "meets_requirements": True,
        "why_picked": "You have the Python and retrieval experience the project calls for. "
        "The role is onsite, unlike your preferred remote setup.",
        "sponsorship": "not_offered",
        "salary": "$140,000–$165,000",
        "missing_skills": ["Kubernetes"],
        "required_skills": ["Python", "Kubernetes"],
        "feedback": "like",
        "is_target_company": False,
        "funded_company_id": None,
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
    {
        "id": 7,
        "user_id": 1,
        "agent": "planner",
        "role": "assistant",
        "content": "Review this task before scheduling it.",
        "status": "pending",
        "proposal": {
            "kind": "intake",
            "data": {
                "tasks": [
                    {
                        "title": "Review portfolio",
                        "kind": "work",
                        "minutes": 30,
                        "priority": 1,
                        "deadline": None,
                    }
                ]
            },
        },
    },
)

MEMORIES = (
    {
        "id": 1,
        "user_id": 1,
        "agent": "job",
        "text": "Prefers small teams building developer tools.",
        "origin": "chat",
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
        "changes": {"excluded_titles": ["Sales", "Agency recruiter"]},
        "reason": "You said that agency roles aren't a fit.",
        "status": "pending",
    },
)

PROFILES = (
    {
        "user_id": 1,
        "target_titles": ["Machine Learning Engineer", "Platform Engineer"],
        "include_keywords": ["Python"],
        "locations": ["United States", "New York"],
        "remote_preference": "Remote or hybrid",
        "visa_sponsorship": True,
        "visa_type": "H-1B",
        "min_salary": 140000,
        "seniority": "Mid-level",
        "target_companies": ["Northstar Labs"],
        "excluded_companies": [],
        "excluded_titles": ["Sales"],
        "exclude_keywords": ["Commission only"],
        "extra_requirements": "Prefer small developer-tools teams",
        "search_frequency_hours": 24,
        "skills": ["Python", "Airflow", "Model evaluation"],
        "active_resume_id": 1,
        "skill_suggestion_min_count": 3,
        "skill_suggestion_min_fraction": 0.25,
        "skill_suggestion_fraction_min_jobs": 2,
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


def _sample_day(user_id: int, day: date) -> dict:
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


def get_day_plan(user_id: int, day: date) -> dict:
    with _LOCK:
        plan = _sample_day(user_id, day)
        for row in [*plan["scheduled"], *plan["unscheduled"]]:
            row.update(_STATE.get((user_id, "task", row["id"]), {}))
        plan["unscheduled"].extend(
            deepcopy(row)
            for (uid, kind, _), row in _STATE.items()
            if uid == user_id and kind == "apply" and day == DEMO_DATE
        )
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
        "filename": "resume-v2.pdf",
        "is_main": True,
        "created_at": "2026-05-12T12:00:00+00:00",
        "years_experience": 4,
        "years_by_area": {"Python": 4, "ML": 2},
        "job_id": None,
        "text": "Machine learning engineer with 4 years of experience.",
        "structured_content": {
            "summary": "Machine learning engineer with 4 years of experience."
        },
    },
    {
        "id": 2,
        "user_id": 1,
        "filename": "signal-harbor-tailored.docx",
        "is_main": False,
        "created_at": "2026-05-13T12:00:00+00:00",
        "years_experience": 4,
        "years_by_area": {"Python": 4},
        "job_id": 2,
        "text": "Engineer focused on Python data pipelines.",
        "structured_content": {"summary": "Engineer focused on Python data pipelines."},
    },
)

RESUME_SUGGESTIONS = (
    {
        "id": 1,
        "user_id": 1,
        "job_id": None,
        "resume_id": 1,
        "kind": "hidden_skill",
        "before": "Evaluated model outputs.",
        "after": "Evaluated model outputs and tracked experiments.",
        "evidence": "Experiment tracking in your project notes.",
        "status": "pending",
    },
)

SOURCES = (
    {
        "id": 1,
        "user_id": 1,
        "type": "ashby",
        "enabled": True,
        "config": {"slug": "northstar-labs", "company": "Northstar Labs"},
    },
    {
        "id": 2,
        "user_id": 1,
        "type": "greenhouse",
        "enabled": True,
        "config": {"slug": "signal-harbor", "company": "Signal Harbor"},
    },
    {
        "id": 3,
        "user_id": 1,
        "type": "rss",
        "enabled": False,
        "config": {"url": "https://datajobs.example/feed.xml"},
    },
    {
        "id": 4,
        "user_id": 1,
        "type": "lever",
        "enabled": True,
        "config": {"slug": "cedar-computing", "company": "Cedar Computing"},
    },
)

SEARCH_RUNS = (
    {
        "user_id": 1,
        "id": 1,
        "created_at": datetime(2026, 5, 13, 12, tzinfo=UTC),
        "finished_at": datetime(2026, 5, 13, 12, 1, tzinfo=UTC),
        "status": "completed",
        "counts": {
            "fetched": 19,
            "duplicates": 2,
            "filtered": 14,
            "scored": 3,
            "matched": 3,
            "queued": 0,
            "source_errors": 0,
            "scoring_errors": 0,
        },
    },
)

FUNDED_COMPANIES = (
    {
        "id": 1,
        "user_id": 1,
        "company": "Northstar Labs",
        "round": "Series B",
        "amount": "$40M",
        "industry": "Developer tools",
        "careers_url": "https://northstar.example/jobs",
        "board_type": "ashby",
        "board_slug": "northstar-labs",
    },
)

SOURCE_STATS = (
    {
        "user_id": 1,
        "source_id": 1,
        "jobs_found": 8,
        "liked": 3,
        "disliked": 1,
        "errors": 0,
        "health_status": "healthy",
    },
    {
        "user_id": 1,
        "source_id": 2,
        "jobs_found": 7,
        "liked": 1,
        "disliked": 2,
        "errors": 1,
        "health_status": "recovered",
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
        "created_at": datetime(2026, 5, 13, 12, tzinfo=UTC),
        "agent": "job",
        "event": "Source retry succeeded",
        "message": "Signal Harbor timed out once; results are available after retry.",
        "undo_data": None,
    },
    {
        "user_id": 1,
        "created_at": datetime(2026, 5, 13, 12, tzinfo=UTC),
        "agent": "planner",
        "event": "Moved application task",
        "message": "Moved the Northstar application to the morning at your request.",
        "undo_data": {"previous_start": "11:00"},
    },
)

_LOCK = RLock()
_STATE = {}


class PreviewError(ValueError):
    pass


class PreviewConflict(PreviewError):
    pass


def _owned(rows, user_id, row_id):
    for row in rows:
        if row.get("user_id") == user_id and row["id"] == row_id:
            return row
    raise PreviewError("Record not found")


def _for_user(rows, user_id):
    return [row for row in rows if row["user_id"] == user_id]


def list_jobs(user_id: int) -> list[dict]:
    with _LOCK:
        return [
            {**row, **_STATE.get((user_id, "job", row["id"]), {})}
            for row in _for_user(JOBS, user_id)
        ]


def list_results(user_id: int) -> list[dict]:
    return sorted(
        (
            row
            for row in list_jobs(user_id)
            if row["meets_requirements"] is True
            and row["score"] is not None
            and row.get("feedback") != "dislike"
            and row["status"] != "dismissed"
        ),
        key=lambda row: row["score"],
        reverse=True,
    )


def list_sources(user_id: int) -> list[dict]:
    return _for_user(SOURCES, user_id)


def get_latest_search_run(user_id: int) -> dict | None:
    return max(
        _for_user(SEARCH_RUNS, user_id), key=lambda row: row["created_at"], default=None
    )


def list_funded_companies(user_id: int) -> list[dict]:
    return _for_user(FUNDED_COMPANIES, user_id)


def get_chat(user_id: int) -> list[dict]:
    with _LOCK:
        return [
            {
                "id": row["id"],
                "role": row["role"],
                "content": row["content"],
                "proposal": deepcopy(row.get("proposal")),
                "status": _STATE.get(
                    (user_id, "proposal", row["id"]), row.get("status")
                ),
            }
            for row in _for_user(CHAT_MESSAGES, user_id)
            if row["agent"] == "planner"
        ]


def _resume_rows(user_id):
    return [
        *_for_user(RESUMES, user_id),
        *(
            row
            for (uid, kind, _), row in _STATE.items()
            if uid == user_id and kind == "resume"
        ),
    ]


def _active_id(user_id):
    main_id = _STATE.get((user_id, "main_resume", 0))
    if main_id is None:
        main_id = next(
            (row["id"] for row in _resume_rows(user_id) if row["is_main"]), None
        )
    return _STATE.get((user_id, "active_resume", 0)) or main_id


def _resume_view(row, user_id, *, detail=False):
    main_id = _STATE.get((user_id, "main_resume", 0))
    summary = {
        key: row[key]
        for key in (
            "id",
            "filename",
            "job_id",
            "is_main",
            "created_at",
            "years_experience",
            "years_by_area",
        )
    }
    summary["is_main"] = (
        (row["id"] == main_id) if main_id is not None else row["is_main"]
    )
    summary["is_active"] = row["id"] == _active_id(user_id)
    if detail:
        summary.update(text=row["text"], structured_content=row["structured_content"])
    return deepcopy(summary)


def list_resumes(user_id: int) -> list[dict]:
    with _LOCK:
        return [
            _resume_view(row, user_id)
            for row in sorted(
                _resume_rows(user_id), key=lambda row: row["id"], reverse=True
            )
        ]


def get_resume(user_id: int, resume_id: int | None = None) -> dict | None:
    with _LOCK:
        resume_id = _active_id(user_id) if resume_id is None else resume_id
        if resume_id is None:
            return None
        return _resume_view(
            _owned(_resume_rows(user_id), user_id, resume_id), user_id, detail=True
        )


def select_resume(user_id: int, resume_id: int | None) -> dict | None:
    with _LOCK:
        if resume_id is not None:
            get_resume(user_id, resume_id)
        elif user_id != DEMO_USER["id"]:
            raise PreviewError("Record not found")
        _STATE[(user_id, "active_resume", 0)] = resume_id
        return get_resume(user_id)


def get_resume_match(
    user_id: int, job_id: int, *, resume_id: int | None = None
) -> dict | None:
    with _LOCK:
        resume = get_resume(user_id, resume_id)
        return next(
            (
                {key: deepcopy(value) for key, value in row.items() if key != "user_id"}
                for row in _for_user(RESUME_MATCHES, user_id)
                if row["job_id"] == job_id
                and resume
                and row["resume_id"] == resume["id"]
            ),
            None,
        )


def upload_resume(
    user_id: int, *, llm, filename=None, content=None, pasted_text=None
) -> dict:
    if user_id != DEMO_USER["id"]:
        raise PreviewError("Record not found")
    # Never store or echo real resume data in the shared demo account.
    return {
        "id": None,
        "filename": None,
        "job_id": None,
        "is_main": False,
        "is_active": False,
        "created_at": datetime.now(UTC).isoformat(),
        "years_experience": None,
        "years_by_area": {},
        "text": "",
        "structured_content": {},
    }


def record_resume_application(
    user_id: int, job_id: int, *, resume_id: int | None = None
) -> dict:
    with _LOCK:
        resume = get_resume(user_id, resume_id)
        resume_id = resume["id"] if resume else None
        _update_job(user_id, job_id, status="applied", applied_resume_id=resume_id)
        return {"job_id": job_id, "status": "applied", "resume_id": resume_id}


def _update_job(user_id, job_id, **fields):
    with _LOCK:
        _owned(JOBS, user_id, job_id)
        _STATE.setdefault((user_id, "job", job_id), {}).update(fields)
        return {"job_id": job_id, **fields}


def record_feedback(user_id, job_id, feedback, *, llm, reason=None):
    with _LOCK:
        job = _owned(JOBS, user_id, job_id)
        _update_job(user_id, job_id, feedback=feedback, feedback_reason=reason)
        memory = {
            "id": 100 + job_id,
            "text": (
                f"{'Likes' if feedback == 'like' else 'Dislikes'}: {reason or job['title']}"
            ),
            "origin": f"job:{job_id}",
        }
        _STATE[(user_id, "memory", memory["id"])] = memory
        return {
            "job_id": job_id,
            "feedback": feedback,
            "hidden": feedback == "dislike",
            "memory": memory.copy(),
            "adjustment": None,
            "rescored": 0,
        }


def update_job_status(user_id, job_id, *, status):
    return _update_job(user_id, job_id, status=status)


def add_apply_task(user_id: int, job_id: int, *, now=None) -> dict:
    with _LOCK:
        job = _owned(JOBS, user_id, job_id)
        plan = get_day_plan(user_id, DEMO_DATE)
        for row in [*plan["scheduled"], *plan["unscheduled"]]:
            if row["job_id"] == job_id and not row["done"]:
                return {"task_id": row["id"], "plan": plan}
        task_id = (
            max((key[2] for key in _STATE if key[:2] == (user_id, "apply")), default=6)
            + 1
        )
        _STATE[(user_id, "apply", task_id)] = _task(
            task_id,
            f"Apply: {job['title']} @ {job['company']}",
            30,
            job_id=job_id,
        )
        return {"task_id": task_id, "plan": get_day_plan(user_id, DEMO_DATE)}


def set_task_done(user_id, task_id, *, done):
    with _LOCK:
        for day in (DEMO_DATE, DEMO_TOMORROW):
            plan = get_day_plan(user_id, day)
            for row in [*plan["scheduled"], *plan["unscheduled"]]:
                if row["id"] == task_id:
                    row["done"] = done
                    created = _STATE.get((user_id, "apply", task_id))
                    if created is None:
                        _STATE[(user_id, "task", task_id)] = {"done": done}
                    else:
                        created["done"] = done
                    return row
        raise PreviewError("Record not found")


def list_adjustments(user_id):
    with _LOCK:
        rows = [
            *_for_user(ADJUSTMENTS, user_id),
            *(
                row
                for key, row in _STATE.items()
                if key[:2] == (user_id, "new_adjustment")
            ),
        ]
        return [
            {
                key: deepcopy(value)
                for key, value in {
                    **row,
                    "status": _STATE.get(
                        (user_id, "adjustment", row["id"]), row["status"]
                    ),
                }.items()
                if key != "user_id"
            }
            for row in sorted(rows, key=lambda row: row["id"], reverse=True)
        ]


def resolve_proposal(user_id, proposal_id, *, approve, now=None):
    with _LOCK:
        proposal = next(
            (
                row
                for row in get_chat(user_id)
                if row["id"] == proposal_id and row["proposal"]
            ),
            None,
        )
        if proposal is None:
            raise PreviewError("Record not found")
        if proposal["status"] != "pending":
            raise PreviewConflict("Proposal already reviewed")
        status = "accepted" if approve else "rejected"
        _STATE[(user_id, "proposal", proposal_id)] = status
        if approve:
            for row in proposal["proposal"]["data"]["tasks"]:
                task_id = (
                    max(
                        (key[2] for key in _STATE if key[:2] == (user_id, "apply")),
                        default=6,
                    )
                    + 1
                )
                _STATE[(user_id, "apply", task_id)] = _task(
                    task_id,
                    row["title"],
                    row["minutes"],
                    kind=row["kind"],
                    priority=row["priority"],
                    deadline=row["deadline"],
                )
        return {
            "id": proposal_id,
            "status": status,
            "plans": [get_day_plan(user_id, DEMO_DATE)] if approve else [],
        }


def resolve_adjustment(user_id, adjustment_id, *, approve, llm):
    with _LOCK:
        row = next(
            (item for item in list_adjustments(user_id) if item["id"] == adjustment_id),
            None,
        )
        if row is None:
            raise PreviewError("Record not found")
        if row["status"] != "pending":
            raise PreviewConflict("Suggestion already reviewed")
        status = "accepted" if approve else "rejected"
        _STATE[(user_id, "adjustment", adjustment_id)] = status
        if approve:
            _STATE.setdefault((user_id, "profile", 0), {}).update(row["changes"])
        return {**row, "status": status, "rescored": 0}


def get_profile(user_id):
    with _LOCK:
        profile = next(iter(_for_user(PROFILES, user_id)), None)
        return (
            {**profile, **deepcopy(_STATE.get((user_id, "profile", 0), {}))}
            if profile
            else None
        )


_ONBOARDING = {
    "not_started": (None, []),
    "topic:0": ("What job titles are you targeting?", ["target_titles"]),
    "resume": ("Choose a sample resume or skip.", []),
    "confirmation": ("Review these job search settings. Confirm to save them.", []),
    "complete": (None, []),
}


def _onboarding(user_id):
    if user_id != DEMO_USER["id"]:
        raise PreviewError("Record not found")
    status, draft = _STATE.get((user_id, "onboarding", 0), ("not_started", {}))
    question, fields = _ONBOARDING[status]
    return {
        "status": status,
        "question": question,
        "fields": fields.copy(),
        "draft": deepcopy(draft),
    }


def _advance_onboarding(user_id, status, draft):
    _STATE[(user_id, "onboarding", 0)] = status, draft
    return _onboarding(user_id)


def start_onboarding(user_id):
    with _LOCK:
        state = _onboarding(user_id)
        return (
            _advance_onboarding(user_id, "topic:0", {})
            if state["status"] == "not_started"
            else state
        )


def answer_onboarding(user_id, answer, *, llm):
    with _LOCK:
        if _onboarding(user_id)["status"] != "topic:0":
            raise PreviewConflict("The interview is not waiting for an answer")
        return _advance_onboarding(
            user_id,
            "resume",
            {
                "target_titles": [
                    value.strip() for value in answer.split(",") if value.strip()
                ],
            },
        )


def set_onboarding_resume(user_id, resume_id):
    with _LOCK:
        state = _onboarding(user_id)
        if state["status"] != "resume":
            raise PreviewConflict("The interview is not waiting for a resume")
        if resume_id is not None:
            get_resume(user_id, resume_id)
        return _advance_onboarding(
            user_id, "confirmation", {**state["draft"], "resume_id": resume_id}
        )


def confirm_onboarding(user_id, *, approve):
    with _LOCK:
        state = _onboarding(user_id)
        if state["status"] != "confirmation":
            raise PreviewConflict("No settings draft to confirm")
        if not approve:
            return _advance_onboarding(user_id, "topic:0", {})
        draft = state["draft"]
        select_resume(user_id, draft["resume_id"])
        _STATE.setdefault((user_id, "profile", 0), {})["target_titles"] = draft[
            "target_titles"
        ]
        return {
            **_advance_onboarding(user_id, "complete", {}),
            "message": "Saved sample settings.",
        }


def _job_memories(user_id):
    rows = {
        row["id"]: {key: row.get(key) for key in ("id", "text", "origin")}
        for row in _for_user(MEMORIES, user_id)
        if row["agent"] == "job"
    }
    rows.update(
        {key[2]: row for key, row in _STATE.items() if key[:2] == (user_id, "memory")}
    )
    return rows


def get_job_agent_state(user_id):
    with _LOCK:
        return {
            "onboarding": _onboarding(user_id) if user_id == DEMO_USER["id"] else None,
            "messages": [
                {key: row[key] for key in ("id", "role", "content")}
                for row in _for_user(CHAT_MESSAGES, user_id)
                if row["agent"] == "job"
            ]
            + deepcopy(_STATE.get((user_id, "job_chat", 0), [])),
            "memories": [
                row.copy() for row in _job_memories(user_id).values() if row is not None
            ],
            "adjustments": list_adjustments(user_id),
        }


def update_memory(user_id, memory_id, text, *, llm):
    with _LOCK:
        row = _job_memories(user_id).get(memory_id)
        if row is None:
            raise PreviewError("Record not found")
        updated = {**row, "text": text} if text is not None else None
        _STATE[(user_id, "memory", memory_id)] = updated
        return {**(updated or {"id": memory_id, "deleted": True}), "rescored": 0}


def send_job_message(user_id, message, *, llm):
    with _LOCK:
        onboarding = start_onboarding(user_id)
        stage = onboarding["status"]
        command = message.casefold().rstrip(".! ")
        if stage == "topic:0":
            onboarding = answer_onboarding(user_id, message, llm=llm)
        elif stage == "resume" and command in {"skip", "skip resume", "not now"}:
            onboarding = set_onboarding_resume(user_id, None)
        elif stage == "confirmation" and command in {
            "yes",
            "confirm",
            "approve",
            "no",
            "restart",
        }:
            onboarding = confirm_onboarding(
                user_id, approve=command in {"yes", "confirm", "approve"}
            )
        if stage != "complete":
            return {"intent": "onboarding", "onboarding": onboarding}

        result = {"intent": "question"}
        reply = "This is a sample reply. No live search was run."
        if command in {"search", "search now", "run a search", "find jobs"}:
            rows = list_results(user_id)
            result = {
                "intent": "search",
                "search": {
                    "status": "completed",
                    "counts": {"matched": len(rows)},
                    "new_matches": len(rows),
                    "top_matches": [
                        {
                            key: row[key]
                            for key in (
                                "id",
                                "title",
                                "company",
                                "url",
                                "years_required",
                                "why_picked",
                                "score",
                            )
                        }
                        for row in rows[:3]
                    ],
                },
            }
            reply = f"I found {len(rows)} sample matches. No live search was run."
        elif command in {"like job 1", "dislike job 1"}:
            result = {
                "intent": "feedback",
                "feedback": record_feedback(
                    user_id,
                    1,
                    command.split()[0],
                    llm=llm,
                ),
            }
            reply = "Saved your feedback in the preview."
        elif command == "search weekly":
            rows = list_adjustments(user_id)
            adjustment = next(
                (
                    row
                    for row in rows
                    if row["changes"] == {"search_frequency_hours": 168}
                    and row["status"] == "pending"
                ),
                None,
            )
            if (
                adjustment is None
                and get_profile(user_id)["search_frequency_hours"] != 168
            ):
                adjustment = {
                    "id": max((row["id"] for row in rows), default=0) + 1,
                    "changes": {"search_frequency_hours": 168},
                    "reason": "Requested weekly searches.",
                    "status": "pending",
                }
                _STATE[(user_id, "new_adjustment", adjustment["id"])] = adjustment
            result = {"intent": "settings", "adjustment": adjustment}
            reply = (
                "Review the proposed search change before applying it."
                if adjustment
                else "Search is already weekly."
            )
        history = _STATE.setdefault((user_id, "job_chat", 0), [])
        next_id = (history[-1]["id"] if history else 10) + 1
        assistant = {"id": next_id + 1, "role": "assistant", "content": reply}
        history.extend([{"id": next_id, "role": "user", "content": message}, assistant])
        del history[:-40]
        return {**result, "message": assistant.copy()}


def _suggestions(user_id):
    rows = {row["id"]: row for row in _for_user(RESUME_SUGGESTIONS, user_id)}
    rows.update(
        {
            key[2]: row
            for key, row in _STATE.items()
            if key[:2] == (user_id, "suggestion")
        }
    )
    return rows


def _suggestion_view(row):
    return {key: value for key, value in row.items() if key != "user_id"}


def list_suggestions(user_id: int, *, job_id: int | None = None) -> list[dict]:
    with _LOCK:
        if job_id is not None:
            _owned(JOBS, user_id, job_id)
        return [
            _suggestion_view(row)
            for _, row in sorted(_suggestions(user_id).items(), reverse=True)
            if row["job_id"] == job_id
        ]


def suggest_tailoring(user_id: int, *, llm, job_id=None, resume_id=None) -> dict:
    with _LOCK:
        resume = get_resume(user_id, resume_id)
        if resume is None:
            raise PreviewError("Record not found")
        existing = list_suggestions(user_id, job_id=job_id)
        if not existing:
            sid = max(_suggestions(user_id), default=0) + 1
            row = {
                **RESUME_SUGGESTIONS[0],
                "id": sid,
                "job_id": job_id,
                "resume_id": resume["id"],
            }
            _STATE[(user_id, "suggestion", sid)] = row
            existing = [_suggestion_view(row)]
        return {
            "suggestions": existing,
            "rejected_count": 0,
            "formatting_tips": ["Use a standalone Skills heading."]
            if job_id is None
            else [],
        }


def _create_version(user_id, base, *, job_id, text, is_main):
    version_id = max(row["id"] for row in _resume_rows(user_id)) + 1
    row = {
        **base,
        "id": version_id,
        "user_id": user_id,
        "filename": None,
        "job_id": job_id,
        "created_at": datetime.now(UTC).isoformat(),
        "is_main": is_main,
        "text": text,
    }
    _STATE[(user_id, "resume", version_id)] = row
    return row


def resolve_suggestion(user_id, suggestion_id, *, action, edited_text=None):
    with _LOCK:
        old = _owned(_suggestions(user_id).values(), user_id, suggestion_id)
        if old["status"] != "pending":
            raise PreviewConflict("Suggestion already reviewed")
        row = {
            **old,
            "status": {"accept": "accepted", "edit": "edited", "reject": "rejected"}[
                action
            ],
        }
        if edited_text is not None:
            row["after"] = edited_text
        version = None
        if action != "reject":
            base = get_resume(user_id, row["resume_id"])
            text = base["text"]
            if row["before"] in text:
                text = text.replace(row["before"], row["after"], 1)
            else:
                text = f"{text}\n{row['after']}"
            created = _create_version(
                user_id, base, job_id=row["job_id"], text=text, is_main=False
            )
            version = _resume_view(created, user_id, detail=True)
        _STATE[(user_id, "suggestion", suggestion_id)] = row
        return {"suggestion": _suggestion_view(row), "version": version}


def apply_to_main_resume(user_id: int, resume_id: int, *, llm) -> dict:
    with _LOCK:
        base = get_resume(user_id, resume_id)
        if base["is_main"]:
            raise PreviewConflict("This version is already the main resume")
        row = _create_version(
            user_id, base, job_id=None, text=base["text"], is_main=True
        )
        _STATE[(user_id, "main_resume", 0)] = row["id"]
        _STATE.pop((user_id, "active_resume", 0), None)
        return _resume_view(row, user_id, detail=True)


def download_resume_docx(user_id: int, resume_id: int) -> bytes:
    doc = Document()
    for line in get_resume(user_id, resume_id)["text"].splitlines():
        doc.add_paragraph(line)
    output = BytesIO()
    doc.save(output)
    return output.getvalue()


def render_resume_print_html(user_id: int, resume_id: int) -> str:
    paragraphs = "".join(
        f"<p>{escape(line)}</p>"
        for line in get_resume(user_id, resume_id)["text"].splitlines()
    )
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Resume</title>'
        "<style>@page{margin:18mm}body{font:11pt system-ui}p{white-space:pre-wrap}</style>"
        f"<body>{paragraphs}</body></html>"
    )


def get_job_missing_skills(user_id, job_id):
    job = next((row for row in list_jobs(user_id) if row["id"] == job_id), None)
    if job is None:
        return None
    profile = next(iter(_for_user(PROFILES, user_id)), {})
    with _LOCK:
        return [
            skill
            for skill in dict.fromkeys(job["required_skills"])
            if skill not in profile.get("skills", [])
            and (user_id, "skill", skill.casefold()) not in _STATE
        ]


def get_skills(user_id):
    thresholds = {"min_count": 3, "min_fraction": 0.25, "fraction_min_jobs": 2}
    with _LOCK:
        jobs = list_results(user_id)
        weights = {"interview": 3, "offer": 3, "applied": 2, "interested": 1.5}
        cared = [
            (
                job,
                weights.get(job["status"], 1.5 if job.get("feedback") == "like" else 0),
            )
            for job in jobs
        ]
        cared_count = sum(bool(weight) for _, weight in cared)
        preferences = [
            row.copy() for key, row in _STATE.items() if key[:2] == (user_id, "skill")
        ]
        prefs = {row["skill"]: row["preference"] for row in preferences}
        profile = next(iter(_for_user(PROFILES, user_id)), {})
        rows = []
        for skill in {
            s
            for job in jobs
            for s in job["required_skills"] + job.get("nice_to_have_skills", [])
        }:
            if prefs.get(skill) == "ignore":
                continue
            missing = [
                (job, weight)
                for job, weight in cared
                if weight and skill in get_job_missing_skills(user_id, job["id"])
            ]
            count = len(missing)
            fraction = count / cared_count if cared_count else 0
            rows.append(
                {
                    "skill": skill,
                    "job_ids": [job["id"] for job, _ in missing],
                    "missing_count": count,
                    "weighted_count": sum(weight for _, weight in missing),
                    "fraction": fraction,
                    "market_count": sum(
                        skill in job["required_skills"]
                        or skill in job.get("nice_to_have_skills", [])
                        for job in jobs
                    ),
                    "known": skill in profile.get("skills", [])
                    or prefs.get(skill) == "have",
                    "suggested": count >= thresholds["min_count"]
                    or (
                        count >= thresholds["fraction_min_jobs"]
                        and fraction >= thresholds["min_fraction"]
                    ),
                }
            )
        rows.sort(
            key=lambda row: (
                -row["weighted_count"],
                -row["market_count"],
                row["skill"].casefold(),
            )
        )
        return {
            "skills": rows,
            "cared_job_count": cared_count,
            "matching_job_count": len(jobs),
            "thresholds": thresholds,
            "preferences": preferences,
        }


def get_suggestions(user_id):
    return [row for row in get_skills(user_id)["skills"] if row["suggested"]]


def set_skill_preference(user_id, skill, preference):
    if user_id != DEMO_USER["id"]:
        raise PreviewError("Record not found")
    with _LOCK:
        skill = {
            "k8s": "Kubernetes",
            "kubernetes": "Kubernetes",
            "go": "Go",
            "python": "Python",
        }.get(skill.casefold(), skill)
        result = {"skill": skill, "preference": preference}
        key = (user_id, "skill", skill.casefold())
        if preference is None:
            _STATE.pop(key, None)
        else:
            _STATE[key] = result
        return result
