import json
from copy import deepcopy

import pytest

from app.prompts import PROMPTS, PromptOutputError

EXAMPLES = {
    "job_chat": (
        {"message": "Run my search", "jobs": [], "profile": {}, "history": []},
        {
            "intent": "search",
            "job_id": None,
            "feedback": None,
            "reason": None,
            "changes": {},
            "reply": "I'll search now.",
        },
        {
            "intent": "search",
            "job_id": 5,
            "feedback": None,
            "reason": None,
            "changes": {},
            "reply": "I'll search now.",
        },
    ),
    "job_onboarding": (
        {
            "answer": "weekly",
            "fields": ["search_frequency_hours"],
            "question": "How often?",
        },
        {"changes": {"search_frequency_hours": 168}},
        {"changes": {"target_titles": []}},
    ),
    "job_feedback": (
        {"job": {}, "feedback": "dislike", "reason": None, "profile": {}},
        {"memory": "May dislike agency roles", "changes": {}, "reason": None},
        {"memory": " ", "changes": {}, "reason": None},
    ),
    "careers_jobs": (
        {"page_text": "A new role", "url": "https://example.invalid"},
        {
            "jobs": [
                {
                    "title": "Engineer",
                    "company": "Example",
                    "location": None,
                    "url": "https://example.invalid/jobs/1",
                    "description": "Build software.",
                    "posted_date": "2026-11-30",
                }
            ]
        },
        {"jobs": [{"title": "Engineer"}]},
    ),
    "funding_news": (
        {"items": [{"item_key": "headline-1", "title": "Example raises seed round"}]},
        {
            "items": [
                {
                    "item_key": "headline-1",
                    "is_funding": True,
                    "company": "Example",
                    "round": "seed",
                    "amount": None,
                    "industry": None,
                    "website": None,
                }
            ]
        },
        {"items": []},
    ),
    "score_job": (
        {
            "job": {"title": "Engineer"},
            "profile": {},
            "resume": None,
            "memories": ["Prefers small teams"],
        },
        {
            "score": 85,
            "meets_requirements": True,
            "why_picked": "Matches your experience.",
            "concerns": [],
            "years_required": "3–5 years",
            "required_skills": ["Python"],
            "nice_to_have_skills": [],
            "salary": None,
            "remote": None,
            "sponsorship": "unknown",
        },
        {"score": 101},
    ),
}


@pytest.mark.parametrize("name", sorted(PROMPTS))
def test_each_prompt_accepts_good_output_and_rejects_bad_output(name):
    inputs, good, bad = EXAMPLES[name]
    prompt = PROMPTS[name]

    assert json.loads(prompt.messages(inputs)[1]["content"]) == inputs
    assert prompt.check(good, inputs) == good
    with pytest.raises(PromptOutputError):
        prompt.check(bad, inputs)


@pytest.mark.parametrize("missing", ["resume", "memories"])
def test_score_requires_explicit_resume_and_memories(missing):
    inputs = {"job": {}, "profile": {}, "resume": None, "memories": []}
    prompt = PROMPTS["score_job"]
    assert json.loads(prompt.messages(inputs)[1]["content"]) == inputs
    del inputs[missing]
    with pytest.raises(ValueError, match=f"Missing prompt inputs: {missing}"):
        prompt.messages(inputs)


@pytest.mark.parametrize(
    ("prompt_name", "field", "invalid"),
    [
        ("careers_jobs", "url", "javascript:alert(1)"),
        ("careers_jobs", "posted_date", "2026-11-31"),
        ("careers_jobs", "title", " "),
        ("funding_news", "item_key", "other-headline"),
        ("funding_news", "company", None),
        ("funding_news", "is_funding", "true"),
        ("score_job", "score", 101),
        ("score_job", "score", True),
        ("score_job", "sponsorship", "maybe"),
    ],
)
def test_checks_reject_wrong_types_and_invalid_values(prompt_name, field, invalid):
    inputs, good, _ = EXAMPLES[prompt_name]
    output = deepcopy(good)
    row = output if prompt_name == "score_job" else next(iter(output.values()))[0]
    row[field] = invalid

    with pytest.raises(PromptOutputError):
        PROMPTS[prompt_name].check(output, inputs)
