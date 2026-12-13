import re
from io import BytesIO
from pathlib import PurePath
from zipfile import BadZipFile, ZipFile

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from lxml.etree import XMLSyntaxError
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db import get_engine
from app.llm import LLM
from app.models import Job, Profile, Resume, ResumeMatch, User

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_DOCX_EXPANDED = 25 * 1024 * 1024
MAX_TEXT_LENGTH = 50_000
MAX_PDF_PAGES = 20


class ResumeError(ValueError):
    pass


def extract_resume_text(filename: str, content: bytes) -> str:
    if not content or len(content) > MAX_UPLOAD_BYTES:
        raise ResumeError("Upload a nonempty resume of at most 5 MiB")
    suffix = PurePath(filename).suffix.lower()
    try:
        if suffix == ".pdf" and content.startswith(b"%PDF-"):
            pdf = PdfReader(BytesIO(content))
            if pdf.is_encrypted or len(pdf.pages) > MAX_PDF_PAGES:
                raise ResumeError("Use an unencrypted PDF of at most 20 pages")
            lines = []
            for page in pdf.pages:
                stream = page.get_contents()
                if stream is not None and len(stream.get_data()) > MAX_DOCX_EXPANDED:
                    raise ResumeError("PDF page content is too large")
                lines.append(page.extract_text() or "")
            text = "\n".join(lines)
        elif suffix == ".docx":
            with ZipFile(BytesIO(content)) as archive:
                if (
                    sum(info.file_size for info in archive.infolist())
                    > MAX_DOCX_EXPANDED
                ):
                    raise ResumeError("Word document expands beyond 25 MiB")
            document = Document(BytesIO(content))
            text_blocks = [paragraph.text for paragraph in document.paragraphs]
            for table in document.tables:
                for row in table.rows:
                    text_blocks.extend(cell.text for cell in row.cells)
            text = "\n".join(text_blocks)
        elif suffix == ".txt":
            text = content.decode("utf-8-sig")
        else:
            raise ResumeError("Use a PDF, DOCX or UTF-8 text file")
    except (
        PdfReadError,
        PackageNotFoundError,
        BadZipFile,
        UnicodeError,
        XMLSyntaxError,
        KeyError,
    ):
        raise ResumeError("Could not read this resume file") from None
    return _clean_text(text)


def _clean_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text or len(text) > MAX_TEXT_LENGTH or "\x00" in text:
        raise ResumeError(
            "Use a resume with readable text of at most 50,000 characters"
        )
    return text


def _profile(user_id: int, session: Session) -> Profile | None:
    return session.scalar(select(Profile).where(Profile.user_id == user_id))


def _owned(user_id: int, session: Session, model, row_id: int):
    row = session.scalar(
        select(model).where(model.user_id == user_id, model.id == row_id)
    )
    if row is None:
        raise ResumeError("Record not found")
    return row


def _active(user_id: int, session: Session) -> Resume | None:
    profile = _profile(user_id, session)
    if profile and profile.active_resume_id:
        selected = session.scalar(
            select(Resume).where(
                Resume.user_id == user_id, Resume.id == profile.active_resume_id
            )
        )
        if selected is not None:
            return selected
    return session.scalar(
        select(Resume)
        .where(Resume.user_id == user_id, Resume.is_main)
        .order_by(Resume.id.desc())
        .limit(1)
    )


def _resume_view(row: Resume, active_id: int | None, *, detail: bool = False) -> dict:
    value = {
        "id": row.id,
        "filename": row.original_filename,
        "job_id": row.job_id,
        "is_main": row.is_main,
        "is_active": row.id == active_id,
        "created_at": row.created_at.isoformat(),
        "years_experience": row.years_experience,
        "years_by_area": row.years_by_area,
    }
    if detail:
        value.update(text=row.extracted_text, structured_content=row.structured_content)
    return value


def list_resumes(user_id: int) -> list[dict]:
    with Session(get_engine()) as session:
        active = _active(user_id, session)
        rows = session.scalars(
            select(Resume).where(Resume.user_id == user_id).order_by(Resume.id.desc())
        )
        return [_resume_view(row, active.id if active else None) for row in rows]


def get_resume(user_id: int, resume_id: int | None = None) -> dict | None:
    with Session(get_engine()) as session:
        active = _active(user_id, session)
        row = (
            _owned(user_id, session, Resume, resume_id)
            if resume_id is not None
            else active
        )
        return (
            _resume_view(row, active.id if active else None, detail=True)
            if row
            else None
        )


def select_resume(user_id: int, resume_id: int | None) -> dict | None:
    with Session(get_engine()) as session, session.begin():
        if session.get(User, user_id) is None:
            raise ResumeError("User not found")
        if resume_id is not None:
            _owned(user_id, session, Resume, resume_id)
        profile = _profile(user_id, session)
        if profile is None:
            profile = Profile(user_id=user_id)
            session.add(profile)
        profile.active_resume_id = resume_id
        session.flush()
        active = _active(user_id, session)
        return _resume_view(active, active.id, detail=True) if active else None


def upload_resume(
    user_id: int,
    *,
    llm: LLM,
    filename: str | None = None,
    content: bytes | None = None,
    pasted_text: str | None = None,
) -> dict:
    if pasted_text is not None and (filename is not None or content is not None):
        raise ResumeError("Provide a file or pasted text, not both")
    if pasted_text is not None:
        text = _clean_text(pasted_text)
    elif filename is not None and content is not None:
        filename = PurePath(filename.replace("\\", "/")).name
        text = extract_resume_text(filename, content)
    else:
        raise ResumeError("Provide a file or pasted text")
    engine = get_engine()
    with Session(engine) as session:
        if session.get(User, user_id) is None:
            raise ResumeError("User not found")
    result = dict(llm.complete("extract_resume", text=text))
    years = result.pop("years_experience")
    by_area = result.pop("years_by_area")
    with Session(engine) as session, session.begin():
        session.execute(
            update(Resume)
            .where(Resume.user_id == user_id, Resume.is_main)
            .values(is_main=False)
        )
        row = Resume(
            user_id=user_id,
            original_filename=filename,
            original_file=content,
            extracted_text=text,
            structured_content=result,
            years_experience=years,
            years_by_area=by_area,
            is_main=True,
        )
        session.add(row)
        session.flush()
        active = _active(user_id, session)
        return _resume_view(row, active.id if active else None, detail=True)


_ALIASES = {"js": "javascript", "k8s": "kubernetes", "ts": "typescript"}
_VARIANTS = {
    canonical: [term for term, value in _ALIASES.items() if value == canonical]
    for canonical in _ALIASES.values()
}


def _normalized(value: str) -> str:
    value = " ".join(value.casefold().split())
    return _ALIASES.get(value, value)


def _contains_term(text: str, term: str) -> bool:
    for variant in [term, *_VARIANTS.get(term, ())]:
        if re.search(r"(?<!\w)" + re.escape(variant) + r"(?![\w+#])", text):
            return True
    return False


def compute_resume_match(
    user_id: int,
    session: Session,
    job_id: int,
    *,
    resume_id: int | None = None,
    keywords: tuple[str, ...] = (),
    known_skills: tuple[str, ...] = (),
) -> dict | None:
    """Save the selected version's match in the caller's scoring transaction."""
    job = _owned(user_id, session, Job, job_id)
    row = (
        _owned(user_id, session, Resume, resume_id)
        if resume_id is not None
        else _active(user_id, session)
    )
    if row is None:
        return None
    profile = _profile(user_id, session)
    explicitly_known = {
        _normalized(skill)
        for skill in [*(profile.skills if profile else []), *known_skills]
    }
    terms = {}
    for value in (*job.required_skills, *keywords):
        if key := _normalized(value):
            terms.setdefault(key, value)
    source = " ".join(row.extracted_text.casefold().split())
    covered, hidden, missing = [], [], []
    for key, value in terms.items():
        target = (
            covered
            if _contains_term(source, key)
            else hidden
            if key in explicitly_known
            else missing
        )
        target.append(value)
    match = session.scalar(
        select(ResumeMatch).where(
            ResumeMatch.user_id == user_id,
            ResumeMatch.job_id == job.id,
            ResumeMatch.resume_id == row.id,
        )
    )
    if match is None:
        match = ResumeMatch(user_id=user_id, job_id=job.id, resume_id=row.id)
        session.add(match)
    match.covered, match.hidden, match.missing = covered, hidden, missing
    match.match_pct = round(100 * len(covered) / len(terms), 1) if terms else 0
    session.flush()
    return _match_view(match)


def _match_view(row: ResumeMatch) -> dict:
    return {
        key: getattr(row, key)
        for key in ("job_id", "resume_id", "match_pct", "covered", "hidden", "missing")
    }


def get_resume_match(
    user_id: int, job_id: int, *, resume_id: int | None = None
) -> dict | None:
    with Session(get_engine()) as session:
        _owned(user_id, session, Job, job_id)
        resume = (
            _owned(user_id, session, Resume, resume_id)
            if resume_id is not None
            else _active(user_id, session)
        )
        if resume is None:
            return None
        match = session.scalar(
            select(ResumeMatch).where(
                ResumeMatch.user_id == user_id,
                ResumeMatch.job_id == job_id,
                ResumeMatch.resume_id == resume.id,
            )
        )
        return _match_view(match) if match else None


def record_resume_application(
    user_id: int, job_id: int, *, resume_id: int | None = None
) -> dict:
    with Session(get_engine()) as session, session.begin():
        job = _owned(user_id, session, Job, job_id)
        resume = (
            _owned(user_id, session, Resume, resume_id)
            if resume_id is not None
            else _active(user_id, session)
        )
        job.status = "applied"
        job.applied_resume_id = resume.id if resume else None
        return {
            "job_id": job.id,
            "status": job.status,
            "resume_id": job.applied_resume_id,
        }
