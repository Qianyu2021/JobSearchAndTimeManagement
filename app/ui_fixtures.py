"""Sample records for the UI preview. No database writes or service calls."""

DEMO_USER = {"id": 1, "display_name": "Demo user"}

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
)

MEMORIES = (
    {
        "id": 1,
        "user_id": 1,
        "agent": "job",
        "text": "Prefers small teams building developer tools.",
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
