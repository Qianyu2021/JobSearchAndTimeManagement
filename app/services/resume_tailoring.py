import re
from collections import Counter
from html import escape
from io import BytesIO
from typing import Literal

from docx import Document
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db import get_engine
from app.llm import LLM
from app.models import ChatMessage, Job, Resume, ResumeSuggestion
from app.services.resume import (
    ResumeError,
    _active,
    _clean_text,
    _contains_term,
    _normalized,
    _owned,
    _profile,
    _resume_view,
)

_WORD = re.compile(r"(?<![\w+#.-])[^\W\d_][\w+#-]*", re.IGNORECASE)
_EQUIVALENT = {
    "js": "javascript",
    "k8s": "kubernetes",
    "ts": "typescript",
    "built": "developed",
    "developed": "developed",
}


def _equivalent_line(text: str) -> str:
    text = re.sub(r"^[-*•]\s+", "", text).casefold().removesuffix(".")
    return _WORD.sub(lambda word: _EQUIVALENT.get(word[0], word[0]), text)


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def _line_span(text: str, excerpt: str) -> re.Match | None:
    matches = list(re.finditer(r"(?m)^" + re.escape(excerpt) + r"$", text))
    return matches[0] if len(matches) == 1 else None


def _terms(user_id: int, session: Session, job_id: int | None) -> list[str]:
    if job_id is not None:
        return _owned(user_id, session, Job, job_id).required_skills
    rows = session.scalars(
        select(Job).where(Job.user_id == user_id, Job.feedback == "like")
    )
    counts = Counter(skill for job in rows for skill in set(job.required_skills))
    return [skill for skill, _ in counts.most_common(20)]


def _evidence(user_id: int, session: Session) -> tuple[list[str], list[str]]:
    profile = _profile(user_id, session)
    rows = session.scalars(
        select(ChatMessage.content)
        .where(ChatMessage.user_id == user_id, ChatMessage.role == "user")
        .order_by(ChatMessage.id.desc())
        .limit(30)
    )
    statements = [
        line
        for row in rows
        for line in _lines(row)
        if re.match(
            r"^I (used|built|developed|worked with|have experience with)\s",
            line,
            re.IGNORECASE,
        )
    ]
    return profile.skills if profile else [], statements


def _check(
    text: str,
    skills: list[str],
    statements: list[str],
    terms: list[str],
    suggestion: dict,
) -> None:
    kind, before, after, evidence = (
        suggestion[key] for key in ("kind", "before", "after", "evidence")
    )
    if kind == "missing":
        known = {_normalized(value) for value in skills}
        term = _normalized(before or "")
        if (
            after is not None
            or not term
            or before not in terms
            or term in known
            or _contains_term(
                " ".join((text + " " + " ".join(statements)).casefold().split()), term
            )
        ):
            raise ResumeError(
                "Missing requirements cannot add text or repeat a known skill"
            )
        return
    if before is not None and _line_span(text, before) is None:
        raise ResumeError("Select unique, complete source lines to edit")
    if before == after:
        raise ResumeError("No resume change was proposed")
    if kind in {"rewrite", "wording", "reorder", "trim"}:
        if before is None or evidence != before:
            raise ResumeError(
                "Edits to existing claims must cite the exact source lines"
            )
        prior = _lines(before)
        later = _lines(after or "")
        if kind in {"rewrite", "wording"}:
            valid = bool(later) and [_equivalent_line(line) for line in prior] == [
                _equivalent_line(line) for line in later
            ]
        elif kind == "reorder":
            valid = Counter(prior) == Counter(later)
        else:
            valid = Counter(later) <= Counter(prior)
        if not valid:
            raise ResumeError("The edit would add or change unsupported resume facts")
        return
    if kind == "surface_skill":
        if before is not None or _normalized(evidence) not in {
            _normalized(skill) for skill in skills
        }:
            raise ResumeError(
                "Surface only a skill explicitly listed in the user's profile"
            )
        if after != f"Skills: {evidence}":
            raise ResumeError(
                "A confirmed skill may be added only as a standalone Skills line"
            )
        return
    if kind == "summary":
        quoted = _lines(evidence)
        if not quoted or not set(quoted) <= (set(_lines(text)) | set(statements)):
            raise ResumeError("Summary evidence must quote complete source lines")
        if after is None or not Counter(_lines(after)) <= Counter(quoted):
            raise ResumeError(
                "The summary must reuse the supported statements verbatim"
            )
        return
    raise ResumeError("Unknown suggestion kind")


def _view(row: ResumeSuggestion) -> dict:
    return {
        "id": row.id,
        "job_id": row.job_id,
        "resume_id": row.resume_id,
        "kind": row.kind,
        "before": row.before_text,
        "after": row.after_text,
        "evidence": row.evidence,
        "status": row.status,
    }


def list_suggestions(user_id: int, *, job_id: int | None = None) -> list[dict]:
    with Session(get_engine()) as session:
        if job_id is not None:
            _owned(user_id, session, Job, job_id)
        return [
            _view(row)
            for row in session.scalars(
                select(ResumeSuggestion)
                .where(
                    ResumeSuggestion.user_id == user_id,
                    ResumeSuggestion.job_id == job_id,
                )
                .order_by(ResumeSuggestion.id.desc())
            )
        ]


def _formatting_tips(resume: Resume) -> list[str]:
    lines = [line.casefold().rstrip(":") for line in _lines(resume.extracted_text)]
    tips = []
    if "skills" not in lines:
        tips.append("Use a standalone Skills heading.")
    if not {"experience", "work experience", "professional experience"} & set(lines):
        tips.append("Use a standard Experience heading to help job-board parsers.")
    if not re.search(r"\b(?:19|20)\d{2}\b", resume.extracted_text):
        tips.append("Include accurate dates where applicable.")
    if resume.original_file and (resume.original_filename or "").lower().endswith(
        ".docx"
    ):
        doc = Document(BytesIO(resume.original_file))
        columns = doc.element.xpath(".//w:cols[@w:num > 1]")
        if doc.tables or columns:
            tips.append("Use a single column and avoid tables for resume text.")
    return tips


def suggest_tailoring(
    user_id: int, *, llm: LLM, job_id: int | None = None, resume_id: int | None = None
) -> dict:
    engine = get_engine()
    with Session(engine) as session:
        resume = (
            _owned(user_id, session, Resume, resume_id)
            if resume_id is not None
            else _active(user_id, session)
        )
        if resume is None:
            raise ResumeError("Upload a resume before requesting suggestions")
        text, resume_id = resume.extracted_text, resume.id
        skills, statements = _evidence(user_id, session)
        terms = _terms(user_id, session, job_id)
        tips = _formatting_tips(resume) if job_id is None else []
    output = llm.complete(
        "tailor_resume", text=text, skills=skills, statements=statements, terms=terms
    )
    suggestions = []
    rejected = 0
    with Session(engine) as session, session.begin():
        _owned(user_id, session, Resume, resume_id)
        if job_id is not None:
            _owned(user_id, session, Job, job_id)
        for suggestion in output["suggestions"]:
            try:
                _check(text, skills, statements, terms, suggestion)
            except ResumeError:
                rejected += 1
                continue
            row = ResumeSuggestion(
                user_id=user_id,
                resume_id=resume_id,
                job_id=job_id,
                kind=suggestion["kind"],
                before_text=suggestion["before"],
                after_text=suggestion["after"],
                evidence=suggestion["before"]
                if suggestion["kind"] == "missing"
                else suggestion["evidence"],
            )
            session.add(row)
            session.flush()
            suggestions.append(_view(row))
    return {
        "suggestions": suggestions,
        "rejected_count": rejected,
        "formatting_tips": tips,
    }


def _apply(text: str, suggestion: ResumeSuggestion) -> str:
    if suggestion.kind == "missing":
        return text
    before, after = suggestion.before_text, suggestion.after_text or ""
    if before is None:
        return (
            f"{after}\n\n{text}"
            if suggestion.kind == "summary"
            else f"{text}\n\n{after}"
        )
    span = _line_span(text, before)
    if span is None:
        raise ResumeError("This edit overlaps another accepted suggestion")
    return text[: span.start()] + after + text[span.end() :]


def resolve_suggestion(
    user_id: int,
    suggestion_id: int,
    *,
    action: Literal["accept", "edit", "reject"],
    edited_text: str | None = None,
) -> dict:
    with Session(get_engine()) as session, session.begin():
        row = _owned(user_id, session, ResumeSuggestion, suggestion_id)
        if action not in {"accept", "edit", "reject"} or (action == "edit") != (
            edited_text is not None
        ):
            raise ResumeError("Choose accept, edit with revised text, or reject")
        status = {"accept": "accepted", "edit": "edited", "reject": "rejected"}[action]
        claimed = session.execute(
            update(ResumeSuggestion)
            .where(
                ResumeSuggestion.user_id == user_id,
                ResumeSuggestion.id == row.id,
                ResumeSuggestion.status == "pending",
            )
            .values(status=status)
        )
        if not claimed.rowcount:
            raise ResumeError("Suggestion is no longer pending")
        if action == "reject":
            return {"suggestion": _view(row), "version": None}
        base = _owned(user_id, session, Resume, row.resume_id)
        check = _view(row)
        if edited_text is not None:
            check["after"] = edited_text.strip() or None
        skills, statements = _evidence(user_id, session)
        _check(
            base.extracted_text,
            skills,
            statements,
            _terms(user_id, session, row.job_id),
            check,
        )
        row.after_text = check["after"]
        if row.kind == "missing":
            return {"suggestion": _view(row), "version": None}

        accepted = session.scalars(
            select(ResumeSuggestion)
            .where(
                ResumeSuggestion.user_id == user_id,
                ResumeSuggestion.resume_id == base.id,
                ResumeSuggestion.job_id == row.job_id,
                ResumeSuggestion.status.in_(("edited", "accepted")),
            )
            .order_by(ResumeSuggestion.id)
        )
        text = base.extracted_text
        for suggestion in accepted:
            text = _apply(text, suggestion)
        version = Resume(
            user_id=user_id,
            job_id=row.job_id,
            extracted_text=_clean_text(text),
            original_filename="tailored-resume.docx",
            is_main=False,
            years_experience=base.years_experience,
            years_by_area=base.years_by_area,
        )
        session.add(version)
        session.flush()
        return {
            "suggestion": _view(row),
            "version": _resume_view(version, None, detail=True),
        }


def apply_to_main_resume(user_id: int, resume_id: int, *, llm: LLM) -> dict:
    with Session(get_engine()) as session:
        row = _owned(user_id, session, Resume, resume_id)
        text = row.extracted_text
    result = dict(llm.complete("extract_resume", text=text))
    years, by_area = result.pop("years_experience"), result.pop("years_by_area")
    with Session(get_engine()) as session, session.begin():
        session.execute(
            update(Resume)
            .where(Resume.user_id == user_id, Resume.is_main)
            .values(is_main=False)
        )
        profile = _profile(user_id, session)
        if profile:
            profile.active_resume_id = None
        row = Resume(
            user_id=user_id,
            extracted_text=text,
            structured_content=result,
            original_filename="resume.docx",
            years_experience=years,
            years_by_area=by_area,
            is_main=True,
        )
        session.add(row)
        session.flush()
        return _resume_view(row, row.id, detail=True)


def download_resume_docx(user_id: int, resume_id: int) -> bytes:
    with Session(get_engine()) as session:
        text = _owned(user_id, session, Resume, resume_id).extracted_text
    document = Document()
    for line in text.splitlines():
        document.add_paragraph(line)
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


def render_resume_print_html(user_id: int, resume_id: int) -> str:
    with Session(get_engine()) as session:
        text = _owned(user_id, session, Resume, resume_id).extracted_text
    html = "".join(f"<p>{escape(line)}</p>" for line in text.splitlines())
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Resume</title>'
        "<style>@page{margin:18mm}body{font:11pt system-ui;max-width:44rem;margin:auto}"
        "p{margin:.4em 0;white-space:pre-wrap;break-inside:avoid}</style>"
        f"<body>{html}</body></html>"
    )
