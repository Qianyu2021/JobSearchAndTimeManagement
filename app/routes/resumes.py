from io import BytesIO
from pathlib import PurePosixPath
from typing import Annotated, Literal
from zipfile import BadZipFile, ZipFile

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, StringConstraints, model_validator
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from python_multipart.exceptions import MultipartParseError
from starlette.datastructures import UploadFile

from app import ui_fixtures as resume_data
from app import ui_fixtures as search_reads
from app import ui_fixtures as tailoring
from app.routes.common import CurrentUser, preview_call, render, require_csrf

router = APIRouter()
actions = APIRouter(dependencies=[Depends(require_csrf)])
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_TEXT_LENGTH = 50_000
MAX_MULTIPART_BYTES = MAX_UPLOAD_BYTES + MAX_TEXT_LENGTH * 4 + 8192


class Selection(BaseModel):
    resume_id: int | None


class TailoringRequest(BaseModel):
    job_id: int | None = None
    resume_id: int | None = None


class Review(BaseModel):
    action: Literal["accept", "edit", "reject"]
    edited_text: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
        ]
        | None
    ) = None

    @model_validator(mode="after")
    def check_edit(self):
        if (self.action == "edit") != (self.edited_text is not None):
            raise ValueError("Provide revised text only when editing")
        return self


@router.get("/resume", response_class=HTMLResponse)
def resume(request: Request, user: CurrentUser, job_id: int | None = None):
    jobs = {row["id"]: row for row in search_reads.list_jobs(user.id)}
    if job_id is not None and job_id not in jobs:
        raise HTTPException(404, "Job not found")
    return render(
        request,
        user,
        "resume.html",
        "Resume",
        versions=resume_data.list_resumes(user.id),
        active_resume=resume_data.get_resume(user.id),
        suggestions=preview_call(tailoring.list_suggestions, user.id, job_id=job_id),
        job=jobs.get(job_id),
        jobs=jobs,
    )


async def bounded_form_request(request: Request) -> Request:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_MULTIPART_BYTES:
            raise HTTPException(413, "Resume exceeds the 5 MiB upload limit")
        body.extend(chunk)

    async def receive():
        return {"type": "http.request", "body": bytes(body), "more_body": False}

    return Request(request.scope, receive=receive)


def validate_resume_file(filename: str, content: bytes) -> None:
    if not content:
        raise HTTPException(422, "The resume file is empty")
    suffix = PurePosixPath(filename).suffix.lower()
    unsupported = HTTPException(415, "Use a valid PDF, DOCX, or UTF-8 TXT file")
    try:
        if suffix == ".txt":
            if not content.decode("utf-8-sig").strip() or b"\x00" in content:
                raise unsupported
        elif suffix == ".pdf" and content.startswith(b"%PDF-"):
            pdf = PdfReader(BytesIO(content))
            if pdf.is_encrypted or not 1 <= len(pdf.pages) <= 20:
                raise HTTPException(422, "Use an unencrypted PDF with 1 to 20 pages")
        elif suffix == ".docx" and content.startswith(b"PK\x03\x04"):
            with ZipFile(BytesIO(content)) as docx:
                entries = docx.infolist()
                if sum(item.file_size for item in entries) > 25 * 1024 * 1024:
                    raise HTTPException(413, "Expanded Word document exceeds 25 MiB")
                if not {"[Content_Types].xml", "word/document.xml"} <= set(
                    docx.namelist()
                ):
                    raise unsupported
        else:
            raise unsupported
    except (UnicodeDecodeError, BadZipFile, PdfReadError, ValueError, RecursionError):
        raise unsupported from None


@actions.post("/api/resumes/upload")
async def resume_upload(request: Request, user: CurrentUser):
    if (
        request.headers.get("content-type", "").split(";", 1)[0].lower()
        != "multipart/form-data"
    ):
        raise HTTPException(415, "Send the resume as multipart form data")
    bounded = await bounded_form_request(request)
    try:
        async with bounded.form(
            max_files=1, max_fields=2, max_part_size=MAX_TEXT_LENGTH * 4
        ) as form:
            if (
                set(form) - {"file", "pasted_text"}
                or len(form.getlist("pasted_text")) > 1
            ):
                raise HTTPException(422, "Provide one resume file or pasted text")
            uploaded = form.get("file")
            text = form.get("pasted_text", "")
            if not isinstance(text, str) or (
                uploaded is not None and not isinstance(uploaded, UploadFile)
            ):
                raise HTTPException(422, "Provide one resume file or pasted text")
            text = text.strip()
            if uploaded is not None and uploaded.filename:
                if text:
                    raise HTTPException(422, "Provide a file or pasted text, not both")
                filename = PurePosixPath(uploaded.filename.replace("\\", "/")).name
                content = await uploaded.read(MAX_UPLOAD_BYTES + 1)
                if len(content) > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "Resume exceeds the 5 MiB upload limit")
                await run_in_threadpool(validate_resume_file, filename, content)
                payload = {"filename": filename, "content": content}
            else:
                if not text or len(text) > MAX_TEXT_LENGTH or "\x00" in text:
                    raise HTTPException(
                        422, "Paste 1 to 50,000 characters of plain text"
                    )
                payload = {"pasted_text": text}
            return await run_in_threadpool(
                preview_call, resume_data.upload_resume, user.id, llm=None, **payload
            )
    except MultipartParseError:
        raise HTTPException(400, "Invalid multipart form") from None


@actions.patch("/api/resumes/selection")
def resume_selection(payload: Selection, user: CurrentUser):
    return preview_call(resume_data.select_resume, user.id, payload.resume_id)


@actions.post("/api/resumes/tailoring")
def create_tailoring(payload: TailoringRequest, user: CurrentUser):
    return preview_call(
        tailoring.suggest_tailoring,
        user.id,
        llm=None,
        job_id=payload.job_id,
        resume_id=payload.resume_id,
    )


@actions.post("/api/resumes/suggestions/{suggestion_id}/review")
def review_suggestion(suggestion_id: int, payload: Review, user: CurrentUser):
    return preview_call(
        tailoring.resolve_suggestion,
        user.id,
        suggestion_id,
        action=payload.action,
        edited_text=payload.edited_text,
    )


@actions.post("/api/resumes/{resume_id}/apply-to-main")
def apply_to_main(resume_id: int, user: CurrentUser):
    return preview_call(tailoring.apply_to_main_resume, user.id, resume_id, llm=None)


@router.get("/resumes/{resume_id}/download")
def download_resume(resume_id: int, user: CurrentUser):
    return Response(
        preview_call(tailoring.download_resume_docx, user.id, resume_id),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f'attachment; filename="resume-{resume_id}.docx"'
        },
    )


@router.get("/resumes/{resume_id}/print", response_class=HTMLResponse)
def print_resume(resume_id: int, user: CurrentUser):
    return HTMLResponse(
        preview_call(tailoring.render_resume_print_html, user.id, resume_id)
    )


router.include_router(actions)
