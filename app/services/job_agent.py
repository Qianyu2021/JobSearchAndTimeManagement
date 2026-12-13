from collections.abc import Callable
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_engine
from app.llm import LLM
from app.models import (
    Adjustment,
    ChatMessage,
    Job,
    Memory,
    Profile,
    Resume,
    SearchRun,
    Source,
    User,
)
from app.prompts import JobOnboarding, check_job_changes

TOPICS = (
    (
        "How often should I search: every 12 hours, daily, every two days, weekly, or only when asked?",
        ("search_frequency_hours",),
    ),
    ("What job titles are you targeting?", ("target_titles",)),
    ("What keywords should the description contain?", ("include_keywords",)),
    (
        "Where do you want to work, and do you prefer remote, hybrid, or onsite?",
        ("locations", "remote_preference"),
    ),
    (
        "Do you need visa sponsorship? If so, which visa?",
        ("visa_sponsorship", "visa_type"),
    ),
    ("What's your salary floor and seniority level?", ("min_salary", "seniority")),
    ("Which companies are you especially interested in?", ("target_companies",)),
    ("Which companies should I never show you?", ("excluded_companies",)),
    (
        "What roles or keywords do you not want?",
        ("excluded_titles", "exclude_keywords"),
    ),
    ("Any other requirements?", ("extra_requirements",)),
)
_REQUIRED_FIELDS = tuple(field for _, fields in TOPICS for field in fields)
_RESUME_QUESTION = (
    "Upload a resume, choose an existing version, or skip this step for now."
)


class JobAgentError(ValueError):
    pass


class Board(Protocol):
    source_type: str
    slug: str


class Rescore(Protocol):
    def __call__(self, session: Session, user_id: int, *, llm: LLM) -> int: ...


BoardFinder = Callable[[str], Board | None]


def _find_board(company: str) -> Board | None:
    try:
        from app.sources import find_board
    except ImportError as error:
        raise JobAgentError("Board discovery is not installed yet") from error
    return find_board(company)


def _rescore(session: Session, user_id: int, *, llm: LLM) -> int:
    try:
        from app.services.search import rescore_unreviewed_jobs
    except ImportError as error:
        raise JobAgentError("Search rescoring is not installed yet") from error
    return rescore_unreviewed_jobs(session, user_id, llm=llm)


def _profile(user_id: int, session: Session, *, create: bool = False) -> Profile:
    row = session.scalar(select(Profile).where(Profile.user_id == user_id))
    if row is None:
        if not create or session.get(User, user_id) is None:
            raise JobAgentError("Profile not found")
        row = Profile(user_id=user_id)
        session.add(row)
        session.flush()
    return row


def _owned(user_id: int, session: Session, model, row_id: int, *filters):
    row = session.scalar(
        select(model).where(model.user_id == user_id, model.id == row_id, *filters)
    )
    if row is None:
        raise JobAgentError("Record not found")
    return row


def _message(user_id: int, session: Session, role: str, content: str) -> ChatMessage:
    row = ChatMessage(user_id=user_id, agent="job", role=role, content=content)
    session.add(row)
    return row


def _onboarding_view(profile: Profile) -> dict:
    status = profile.job_onboarding_status
    fields = ()
    if status.startswith("topic:"):
        question, fields = TOPICS[int(status.split(":")[1])]
    elif status == "resume":
        question = _RESUME_QUESTION
    elif status == "confirmation":
        question = "Review these job search settings. Confirm to save them."
    else:
        question = None
    return {
        "status": status,
        "question": question,
        "fields": list(fields),
        "draft": profile.job_onboarding_draft,
    }


def _save_question(user_id: int, session: Session, profile: Profile) -> dict:
    view = _onboarding_view(profile)
    if view["question"]:
        _message(user_id, session, "assistant", view["question"])
    return view


def start_onboarding(user_id: int) -> dict:
    with Session(get_engine()) as session, session.begin():
        profile = _profile(user_id, session, create=True)
        if profile.job_onboarding_status == "not_started":
            profile.job_onboarding_status = "topic:0"
            return _save_question(user_id, session, profile)
        return _onboarding_view(profile)


def answer_onboarding(user_id: int, answer: str, *, llm: LLM) -> dict:
    if not answer.strip():
        raise JobAgentError("Enter an onboarding answer")
    engine = get_engine()
    with Session(engine) as session:
        snapshot = _onboarding_view(_profile(user_id, session))
        if not snapshot["fields"]:
            raise JobAgentError("The interview is not waiting for this answer")
    result = llm.complete(
        "job_onboarding",
        answer=answer,
        fields=snapshot["fields"],
        question=snapshot["question"],
    )
    with Session(engine) as session, session.begin():
        profile = _profile(user_id, session)
        if profile.job_onboarding_status != snapshot["status"]:
            raise JobAgentError("The interview has already moved to another topic")
        index = int(snapshot["status"].split(":")[1])
        profile.job_onboarding_draft = {
            **profile.job_onboarding_draft,
            **result["changes"],
        }
        profile.job_onboarding_status = (
            f"topic:{index + 1}" if index + 1 < len(TOPICS) else "resume"
        )
        _message(user_id, session, "user", answer)
        return _save_question(user_id, session, profile)


def set_onboarding_resume(user_id: int, resume_id: int | None) -> dict:
    with Session(get_engine()) as session, session.begin():
        profile = _profile(user_id, session)
        if profile.job_onboarding_status != "resume":
            raise JobAgentError("The interview is not waiting for a resume")
        if resume_id is not None:
            _owned(user_id, session, Resume, resume_id)
        profile.job_onboarding_draft = {
            **profile.job_onboarding_draft,
            "resume_id": resume_id,
        }
        profile.job_onboarding_status = "confirmation"
        _message(
            user_id,
            session,
            "user",
            "Selected a resume." if resume_id else "Skipped resume for now.",
        )
        return _save_question(user_id, session, profile)


def _add_boards(
    user_id: int, session: Session, companies: list[str], finder: BoardFinder
) -> None:
    existing = {
        (row.type, row.config.get("slug"))
        for row in session.scalars(select(Source).where(Source.user_id == user_id))
    }
    known_companies = {
        row.config.get("company", "").casefold()
        for row in session.scalars(select(Source).where(Source.user_id == user_id))
        if isinstance(row.config.get("company", ""), str)
    }
    for company in dict.fromkeys(companies):
        if company.casefold() in known_companies:
            continue
        board = finder(company)
        if board is not None and (board.source_type, board.slug) not in existing:
            session.add(
                Source(
                    user_id=user_id,
                    type=board.source_type,
                    config={"slug": board.slug, "company": company},
                )
            )
            existing.add((board.source_type, board.slug))
            known_companies.add(company.casefold())


def confirm_onboarding(
    user_id: int, *, approve: bool, find_board: BoardFinder = _find_board
) -> dict:
    with Session(get_engine()) as session, session.begin():
        profile = _profile(user_id, session)
        if profile.job_onboarding_status != "confirmation":
            raise JobAgentError("There is no onboarding draft to confirm")
        if not approve:
            profile.job_onboarding_status = "topic:0"
            profile.job_onboarding_draft = {}
            return _save_question(user_id, session, profile)
        draft = profile.job_onboarding_draft
        for field in _REQUIRED_FIELDS:
            if field in draft:
                setattr(profile, field, draft[field])
        if (resume_id := draft.get("resume_id")) is not None:
            resume = _owned(user_id, session, Resume, resume_id)
            profile.active_resume_id = resume.id
            profile.skills = list(
                dict.fromkeys(
                    [*profile.skills, *resume.structured_content.get("skills", [])]
                )
            )
        _add_boards(user_id, session, profile.target_companies, find_board)
        profile.job_onboarding_draft = {}
        profile.job_onboarding_status = "complete"
        note = "Saved your job search settings."
        if resume_id is None:
            note += " Upload a resume later to improve matches."
        _message(user_id, session, "assistant", note)
        return {**_onboarding_view(profile), "message": note}


def _memory_view(row: Memory) -> dict:
    return {"id": row.id, "text": row.text, "origin": row.origin}


def _adjustment_view(row: Adjustment) -> dict:
    return {
        "id": row.id,
        "changes": row.changes,
        "reason": row.reason,
        "status": row.status,
    }


def get_job_agent_state(user_id: int) -> dict:
    with Session(get_engine()) as session:
        profile = session.scalar(select(Profile).where(Profile.user_id == user_id))
        messages = session.scalars(
            select(ChatMessage)
            .where(ChatMessage.user_id == user_id, ChatMessage.agent == "job")
            .order_by(ChatMessage.id)
        )
        memories = session.scalars(
            select(Memory)
            .where(Memory.user_id == user_id, Memory.agent == "job")
            .order_by(Memory.id)
        )
        adjustments = session.scalars(
            select(Adjustment)
            .where(Adjustment.user_id == user_id)
            .order_by(Adjustment.id.desc())
        )
        return {
            "onboarding": _onboarding_view(profile) if profile else None,
            "messages": [
                {"id": row.id, "role": row.role, "content": row.content}
                for row in messages
            ],
            "memories": [_memory_view(row) for row in memories],
            "adjustments": [_adjustment_view(row) for row in adjustments],
        }


def _changed_settings(profile: Profile, changes: dict) -> dict:
    normalized = check_job_changes({"changes": changes}, JobOnboarding)["changes"]
    return {
        key: value
        for key, value in normalized.items()
        if getattr(profile, key) != value
    }


def _create_adjustment(
    user_id: int, session: Session, changes: dict, reason: str | None
) -> Adjustment | None:
    changes = _changed_settings(_profile(user_id, session), changes)
    if not changes:
        return None
    row = Adjustment(user_id=user_id, changes=changes, reason=reason)
    session.add(row)
    session.flush()
    return row


def record_feedback(
    user_id: int,
    job_id: int,
    feedback: str,
    *,
    llm: LLM,
    reason: str | None = None,
    rescore: Rescore = _rescore,
) -> dict:
    if feedback not in {"like", "dislike"}:
        raise JobAgentError("Choose like or dislike")
    reason = reason.strip() if reason and reason.strip() else None
    engine = get_engine()
    with Session(engine) as session:
        job = _owned(user_id, session, Job, job_id)
        profile = _profile(user_id, session)
        details = {
            "title": job.title,
            "company": job.company,
            "description": job.description[:6000],
        }
        current = {field: getattr(profile, field) for field in _REQUIRED_FIELDS}
    result = llm.complete(
        "job_feedback", job=details, feedback=feedback, reason=reason, profile=current
    )
    with Session(engine) as session, session.begin():
        job = _owned(user_id, session, Job, job_id)
        job.feedback = feedback
        job.feedback_reason = reason
        origin = f"feedback:{job_id}"
        memory = session.scalar(
            select(Memory)
            .where(
                Memory.user_id == user_id,
                Memory.agent == "job",
                Memory.origin == origin,
            )
            .order_by(Memory.id)
            .limit(1)
        )
        note = (
            f"{'Likes' if feedback == 'like' else 'Dislikes'}: {reason}"
            if reason
            else result["memory"]
        )
        if memory is None:
            memory = Memory(user_id=user_id, agent="job", origin=origin, text=note)
            session.add(memory)
        else:
            memory.text = note
        adjustment = _create_adjustment(
            user_id, session, result["changes"], result["reason"]
        )
        session.flush()
        return {
            "job_id": job.id,
            "feedback": feedback,
            "hidden": feedback == "dislike",
            "memory": _memory_view(memory),
            "adjustment": _adjustment_view(adjustment) if adjustment else None,
            "rescored": rescore(session, user_id, llm=llm),
        }


def resolve_adjustment(
    user_id: int,
    adjustment_id: int,
    *,
    approve: bool,
    llm: LLM,
    rescore: Rescore = _rescore,
    find_board: BoardFinder = _find_board,
) -> dict:
    with Session(get_engine()) as session, session.begin():
        row = _owned(user_id, session, Adjustment, adjustment_id)
        if row.status != "pending":
            raise JobAgentError("Adjustment is no longer pending")
        rescored = 0
        if approve:
            profile = _profile(user_id, session)
            settings = _changed_settings(profile, row.changes)
            for key, value in settings.items():
                setattr(profile, key, value)
            if "target_companies" in settings:
                _add_boards(user_id, session, settings["target_companies"], find_board)
            row.status = "accepted"
            session.flush()
            if settings:
                rescored = rescore(session, user_id, llm=llm)
        else:
            row.status = "rejected"
        return {**_adjustment_view(row), "rescored": rescored}


def update_memory(
    user_id: int,
    memory_id: int,
    text: str | None,
    *,
    llm: LLM,
    rescore: Rescore = _rescore,
) -> dict:
    if text is not None and not text.strip():
        raise JobAgentError("Enter a preference note or delete the memory")
    with Session(get_engine()) as session, session.begin():
        row = _owned(user_id, session, Memory, memory_id, Memory.agent == "job")
        if text is None:
            session.delete(row)
            response = {"id": memory_id, "deleted": True}
        else:
            row.text = text.strip()
            response = _memory_view(row)
        session.flush()
        return {**response, "rescored": rescore(session, user_id, llm=llm)}


class Search(Protocol):
    def __call__(self, session: Session, user_id: int, *, llm: LLM) -> SearchRun: ...


def _search(session: Session, user_id: int, *, llm: LLM) -> SearchRun:
    try:
        from app.services.search import run_search
    except ImportError as error:
        raise JobAgentError("Job search is not installed yet") from error
    return run_search(session, user_id, llm=llm)


def _message_view(row: ChatMessage) -> dict:
    return {"id": row.id, "role": row.role, "content": row.content}


def _respond(user_id: int, session: Session, message: str, reply: str) -> dict:
    _message(user_id, session, "user", message)
    response = _message(user_id, session, "assistant", reply)
    session.flush()
    return _message_view(response)


def _results(user_id: int):
    return select(Job).where(
        Job.user_id == user_id,
        Job.score.is_not(None),
        Job.meets_requirements.is_(True),
        Job.status != "dismissed",
        Job.feedback.is_distinct_from("dislike"),
    )


def _search_and_summarize(
    user_id: int,
    session: Session,
    *,
    llm: LLM,
    search: Search,
) -> dict:
    query = _results(user_id)
    existing = set(session.scalars(query.with_only_columns(Job.id)))
    run = search(session, user_id, llm=llm)
    session.flush()
    rows = [
        row
        for row in session.scalars(query.order_by(Job.score.desc(), Job.id))
        if row.id not in existing
    ]
    results = [
        {
            "id": row.id,
            "title": row.title,
            "company": row.company,
            "url": row.url,
            "years_required": row.years_required,
            "why_picked": row.why_picked,
            "score": row.score,
        }
        for row in rows[:3]
    ]
    return {
        "status": run.status,
        "counts": run.counts,
        "new_matches": len(rows),
        "top_matches": results,
    }


def _summary_text(summary: dict) -> str:
    count = summary["new_matches"]
    headline = f"Found {count} new matching {'role' if count == 1 else 'roles'}."
    if summary["status"] == "partial":
        headline += " Some sources or scores could not be processed."
    lines = [headline]
    for row in summary["top_matches"]:
        lines.append(
            f"{row['title']} @ {row['company']} \u2014 {row['url']}\n"
            f"Years required: {row['years_required'] or 'Not stated'}.\n"
            f"{row['why_picked'] or 'No matching explanation is available.'}"
        )
    return "\n\n".join(lines)


def send_job_message(
    user_id: int,
    message: str,
    *,
    llm: LLM,
    search: Search = _search,
    rescore: Rescore = _rescore,
    find_board: BoardFinder = _find_board,
) -> dict:
    message = message.strip()
    if not message:
        raise JobAgentError("Enter a message")
    onboarding = start_onboarding(user_id)
    stage = onboarding["status"]
    if stage.startswith("topic:"):
        return {
            "intent": "onboarding",
            "onboarding": answer_onboarding(user_id, message, llm=llm),
        }
    response = message.casefold().rstrip(".! ")
    if stage == "resume":
        if response in {"skip", "skip resume", "not now"}:
            return {
                "intent": "onboarding",
                "onboarding": set_onboarding_resume(user_id, None),
            }
        return {"intent": "onboarding", "onboarding": onboarding}
    if stage == "confirmation":
        if response in {"yes", "confirm", "approve", "no", "restart"}:
            return {
                "intent": "onboarding",
                "onboarding": confirm_onboarding(
                    user_id,
                    approve=response in {"yes", "confirm", "approve"},
                    find_board=find_board,
                ),
            }
        return {"intent": "onboarding", "onboarding": onboarding}

    engine = get_engine()
    with Session(engine) as session:
        profile = _profile(user_id, session)
        fields = {field: getattr(profile, field) for field in _REQUIRED_FIELDS}
        recent = [
            {"id": row.id, "title": row.title, "company": row.company}
            for row in session.scalars(
                _results(user_id).order_by(Job.score.desc(), Job.id).limit(30)
            )
        ]
        history = [
            {"role": row.role, "content": row.content}
            for row in session.scalars(
                select(ChatMessage)
                .where(
                    ChatMessage.user_id == user_id,
                    ChatMessage.agent == "job",
                )
                .order_by(ChatMessage.id.desc())
                .limit(12)
            )
        ][::-1]
    result = llm.complete(
        "job_chat", message=message, jobs=recent, profile=fields, history=history
    )
    intent = result["intent"]
    reply = result["reply"]
    payload = {"intent": intent}
    if intent == "feedback":
        payload["feedback"] = record_feedback(
            user_id,
            result["job_id"],
            result["feedback"],
            reason=result["reason"],
            llm=llm,
            rescore=rescore,
        )
        reply = "Saved your feedback."
        if payload["feedback"]["adjustment"]:
            reply += " Review the proposed search change before applying it."
    with Session(engine) as session, session.begin():
        if intent == "settings":
            adjustment = _create_adjustment(
                user_id, session, result["changes"], result["reason"]
            )
            payload["adjustment"] = _adjustment_view(adjustment) if adjustment else None
            reply = (
                "Review the proposed search change before applying it."
                if adjustment
                else "Your search settings already match what you requested."
            )
        elif intent == "search":
            payload["search"] = _search_and_summarize(
                user_id, session, llm=llm, search=search
            )
            reply = _summary_text(payload["search"])
        payload["message"] = _respond(user_id, session, message, reply)
    return payload
