import json
from io import BytesIO

import pytest
from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sqlalchemy.orm import Session

from app.db import init_db, make_engine
from app.models import Job, Profile, User
from app.services import resume
from tests.fake_llm import FakeLLM

TEXT = "Experience\nBuilt Python pipelines for 2M events.\nUsed JS on a dashboard.\n<script>x</script>"
PARSED = {
    "contact": {
        "name": None,
        "email": None,
        "phone": None,
        "location": None,
        "links": [],
    },
    "summary": None,
    "experience": [
        {
            "title": "Engineer",
            "organization": None,
            "dates": "2020\u20132022",
            "bullets": ["Built Python pipelines for 2M events."],
        }
    ],
    "projects": [],
    "education": [],
    "skills": ["Python"],
    "certifications": [],
    "years_experience": 2,
    "years_by_area": {"Python": 2},
}


@pytest.fixture
def engine(monkeypatch):
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    monkeypatch.setattr(resume, "get_engine", lambda: engine)
    with Session(engine) as session, session.begin():
        session.add_all(
            [
                User(id=1, email="one@example.invalid", password_hash="unused"),
                User(id=2, email="two@example.invalid", password_hash="unused"),
            ]
        )
        session.flush()
        session.add(Profile(user_id=1, skills=["Kubernetes"]))
        session.add(
            Job(
                id=1,
                user_id=1,
                title="Engineer",
                company="Example",
                url="https://example.invalid",
                required_skills=["Python", "Kubernetes", "Go", "JavaScript"],
                feedback="like",
            )
        )
    yield engine
    engine.dispose()


def _word_file():
    output = BytesIO()
    document = Document()
    document.add_heading("Experience", 1)
    document.add_paragraph("Built Python pipelines for 2M events.")
    document.save(output)
    return output.getvalue()


def _pdf_file():
    writer = PdfWriter()
    page = writer.add_blank_page(600, 800)
    name = NameObject
    page[name("/Resources")] = DictionaryObject(
        {
            name("/Font"): DictionaryObject(
                {
                    name("/F1"): DictionaryObject(
                        {
                            name("/Type"): name("/Font"),
                            name("/Subtype"): name("/Type1"),
                            name("/BaseFont"): name("/Helvetica"),
                        }
                    ),
                }
            ),
        }
    )
    stream = DecodedStreamObject()
    stream.set_data(
        b"BT /F1 12 Tf 20 700 Td (Experience) Tj 0 -20 Td "
        b"(Built Python pipelines for 2M events.) Tj ET"
    )
    page.replace_contents(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.mark.parametrize(
    ("filename", "fixture"), [("sample.pdf", _pdf_file), ("sample.docx", _word_file)]
)
def test_binary_resume_upload_extracts_real_text_and_calls_structured_parser(
    engine, filename, fixture
):
    llm = FakeLLM({"extract_resume": [PARSED]})
    uploaded = resume.upload_resume(1, filename=filename, content=fixture(), llm=llm)
    extracted = json.loads(llm.calls[0].messages[-1]["content"])["text"]
    assert extracted.splitlines() == [
        "Experience",
        "Built Python pipelines for 2M events.",
    ]
    assert uploaded["structured_content"]["experience"][0]["title"] == "Engineer"
    assert uploaded["years_by_area"] == {"Python": 2}
    assert uploaded["filename"] == filename


def _upload():
    return resume.upload_resume(
        1, pasted_text=TEXT, llm=FakeLLM({"extract_resume": [PARSED]})
    )


def test_versions_matches_and_apply_are_scoped(engine):
    first = _upload()
    second = resume.upload_resume(
        1,
        filename="alt.txt",
        content=b"Nothing relevant",
        llm=FakeLLM({"extract_resume": [PARSED]}),
    )
    assert [item["id"] for item in resume.list_resumes(1)] == [
        second["id"],
        first["id"],
    ]
    assert resume.get_resume(1)["id"] == second["id"]
    assert resume.list_resumes(2) == []
    with pytest.raises(resume.ResumeError):
        resume.select_resume(2, first["id"])
    resume.select_resume(1, first["id"])
    with Session(engine) as session, session.begin():
        match = resume.compute_resume_match(1, session, 1, keywords=("JS",))
        assert match == {
            "job_id": 1,
            "resume_id": first["id"],
            "match_pct": 50.0,
            "covered": ["Python", "JavaScript"],
            "hidden": ["Kubernetes"],
            "missing": ["Go"],
        }
        assert resume.compute_resume_match(1, session, 1) == match
    assert resume.get_resume_match(1, 1) == match
    assert resume.record_resume_application(1, 1)["resume_id"] == first["id"]
    with pytest.raises(resume.ResumeError):
        resume.get_resume_match(2, 1)


def test_rejects_invalid_uploads_without_calling_llm(engine):
    llm = FakeLLM({})
    for file, content in [
        ("bad.exe", b"TEXT"),
        ("bad.docx", b"not zip"),
        ("bad.txt", b"\xff"),
    ]:
        with pytest.raises(resume.ResumeError):
            resume.upload_resume(1, filename=file, content=content, llm=llm)
    assert not llm.calls
