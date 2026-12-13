from datetime import UTC, date, datetime, time
from typing import ClassVar

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator


class UTCDateTime(TypeDecorator):
    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Timestamp must include a timezone")
        return value.astimezone(UTC)

    def process_result_value(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        if value is None:
            return None
        # SQLite returns naive datetimes even with timezone=True.
        return (
            value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        )


class Base(DeclarativeBase):
    type_annotation_map: ClassVar = {datetime: UTCDateTime()}


class Entity:
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))


class UserOwned(Entity):
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )


class User(Entity, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    last_search_at: Mapped[datetime | None]


class Profile(UserOwned, Base):
    __tablename__ = "profiles"
    __table_args__ = (UniqueConstraint("user_id"),)

    target_titles: Mapped[list[str]] = mapped_column(JSON, default=list)
    include_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    locations: Mapped[list[str]] = mapped_column(JSON, default=list)
    remote_preference: Mapped[str | None]
    visa_sponsorship: Mapped[bool] = mapped_column(default=False)
    visa_type: Mapped[str | None]
    min_salary: Mapped[int | None]
    seniority: Mapped[str | None]
    target_companies: Mapped[list[str]] = mapped_column(JSON, default=list)
    excluded_companies: Mapped[list[str]] = mapped_column(JSON, default=list)
    excluded_titles: Mapped[list[str]] = mapped_column(JSON, default=list)
    exclude_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    extra_requirements: Mapped[str | None] = mapped_column(Text)
    search_frequency_hours: Mapped[int | None]
    skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    active_resume_id: Mapped[int | None] = mapped_column(
        ForeignKey("resumes.id", ondelete="SET NULL")
    )
    skill_suggestion_min_count: Mapped[int] = mapped_column(default=3)
    skill_suggestion_min_fraction: Mapped[float] = mapped_column(default=0.25)
    skill_suggestion_fraction_min_jobs: Mapped[int] = mapped_column(default=2)
    timezone: Mapped[str] = mapped_column(default="UTC")
    weekly_hours: Mapped[dict] = mapped_column(JSON, default=dict)
    study_blocks: Mapped[dict] = mapped_column(JSON, default=dict)
    commitments: Mapped[dict] = mapped_column(JSON, default=dict)
    job_onboarding_status: Mapped[str] = mapped_column(default="not_started")
    planner_onboarding_status: Mapped[str] = mapped_column(default="not_started")
    last_plan_date: Mapped[date | None]


class Source(UserOwned, Base):
    __tablename__ = "sources"

    type: Mapped[str]
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(default=True)


class Job(UserOwned, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_user_clean_url", "user_id", "clean_url"),
        Index("ix_jobs_user_source_job", "user_id", "source_type", "source_job_id"),
        Index("ix_jobs_user_board_job", "user_id", "board_job_id"),
        Index("ix_jobs_user_title_fingerprint", "user_id", "title_fingerprint"),
        Index(
            "ix_jobs_user_description_fingerprint", "user_id", "description_fingerprint"
        ),
        CheckConstraint("score BETWEEN 0 AND 100"),
        CheckConstraint(
            "status IN ('new', 'interested', 'applied', 'interview', 'offer', 'rejected', 'dismissed')"
        ),
        CheckConstraint("feedback IN ('like', 'dislike')"),
        CheckConstraint("sponsorship IN ('offered', 'not_offered', 'unknown')"),
    )

    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("sources.id", ondelete="SET NULL")
    )
    source_type: Mapped[str | None]
    source_job_id: Mapped[str | None]
    board_job_id: Mapped[str | None]
    title_fingerprint: Mapped[str | None]
    description_fingerprint: Mapped[str | None]
    title: Mapped[str]
    company: Mapped[str]
    location: Mapped[str | None]
    url: Mapped[str]
    clean_url: Mapped[str | None]
    description: Mapped[str] = mapped_column(Text, default="")
    posted_at: Mapped[datetime | None]
    years_required: Mapped[str | None]
    score: Mapped[int | None]
    meets_requirements: Mapped[bool | None]
    why_picked: Mapped[str | None] = mapped_column(Text)
    concerns: Mapped[list[str]] = mapped_column(JSON, default=list)
    salary: Mapped[str | None]
    remote: Mapped[str | None]
    sponsorship: Mapped[str] = mapped_column(default="unknown")
    is_target_company: Mapped[bool] = mapped_column(default=False)
    funded_company_id: Mapped[int | None] = mapped_column(
        ForeignKey("funded_companies.id", ondelete="SET NULL")
    )
    required_skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    nice_to_have_skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    missing_skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(default="new")
    feedback: Mapped[str | None]
    feedback_reason: Mapped[str | None] = mapped_column(Text)
    applied_resume_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "resumes.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_jobs_applied_resume_id",
        )
    )
    interview_at: Mapped[datetime | None]
    interview_type: Mapped[str | None]
    interview_notes: Mapped[str | None] = mapped_column(Text)


class Memory(UserOwned, Base):
    __tablename__ = "memories"
    __table_args__ = (CheckConstraint("agent IN ('job', 'planner')"),)

    agent: Mapped[str]
    text: Mapped[str] = mapped_column(Text)
    origin: Mapped[str | None]


class Adjustment(UserOwned, Base):
    __tablename__ = "adjustments"
    __table_args__ = (CheckConstraint("status IN ('pending', 'accepted', 'rejected')"),)

    changes: Mapped[dict] = mapped_column(JSON)
    reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(default="pending")


class ChatMessage(UserOwned, Base):
    __tablename__ = "chat_messages"
    __table_args__ = (CheckConstraint("agent IN ('job', 'planner')"),)

    agent: Mapped[str]
    role: Mapped[str]
    content: Mapped[str] = mapped_column(Text)
    proposal: Mapped[dict | None] = mapped_column(JSON)
    proposal_status: Mapped[str | None]


class FundedCompany(UserOwned, Base):
    __tablename__ = "funded_companies"

    company: Mapped[str]
    round: Mapped[str | None]
    amount: Mapped[str | None]
    industry: Mapped[str | None]
    website: Mapped[str | None]
    careers_url: Mapped[str | None]
    board_type: Mapped[str | None]
    board_slug: Mapped[str | None]
    announced_at: Mapped[datetime | None]


class SeenNews(UserOwned, Base):
    __tablename__ = "seen_news"
    __table_args__ = (UniqueConstraint("user_id", "item_key"),)

    item_key: Mapped[str]


class SearchRun(UserOwned, Base):
    __tablename__ = "search_runs"

    status: Mapped[str] = mapped_column(default="running")
    finished_at: Mapped[datetime | None]
    counts: Mapped[dict] = mapped_column(JSON, default=dict)


class Resume(UserOwned, Base):
    __tablename__ = "resumes"

    original_filename: Mapped[str | None]
    original_file: Mapped[bytes | None]
    extracted_text: Mapped[str] = mapped_column(Text, default="")
    structured_content: Mapped[dict] = mapped_column(JSON, default=dict)
    years_experience: Mapped[float | None]
    years_by_area: Mapped[dict] = mapped_column(JSON, default=dict)
    is_main: Mapped[bool] = mapped_column(default=False)
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL")
    )


class ResumeMatch(UserOwned, Base):
    __tablename__ = "resume_matches"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id", "resume_id"),
        CheckConstraint("match_pct BETWEEN 0 AND 100"),
    )

    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    resume_id: Mapped[int] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"))
    match_pct: Mapped[float]
    covered: Mapped[list[str]] = mapped_column(JSON, default=list)
    hidden: Mapped[list[str]] = mapped_column(JSON, default=list)
    missing: Mapped[list[str]] = mapped_column(JSON, default=list)


class ResumeSuggestion(UserOwned, Base):
    __tablename__ = "resume_suggestions"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'accepted', 'edited', 'rejected')"),
    )

    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE")
    )
    resume_id: Mapped[int | None] = mapped_column(
        ForeignKey("resumes.id", ondelete="CASCADE")
    )
    kind: Mapped[str]
    before_text: Mapped[str | None] = mapped_column(Text)
    after_text: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(default="pending")


class SkillPref(UserOwned, Base):
    __tablename__ = "skill_prefs"
    __table_args__ = (
        UniqueConstraint("user_id", "skill"),
        CheckConstraint("preference IN ('have', 'ignore')"),
    )

    skill: Mapped[str]
    preference: Mapped[str]


class LearningPlan(UserOwned, Base):
    __tablename__ = "learning_plans"
    __table_args__ = (
        CheckConstraint("kind IN ('skill', 'interview', 'custom')"),
        CheckConstraint(
            "status IN ('proposed', 'discussing', 'draft', 'approved', 'active', 'done', 'declined')"
        ),
    )

    topic: Mapped[str]
    kind: Mapped[str]
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL")
    )
    goal: Mapped[str | None] = mapped_column(Text)
    current_level: Mapped[str | None]
    deadline: Mapped[date | None]
    hours_per_week: Mapped[float | None]
    draft: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(default="proposed")


class StudySession(UserOwned, Base):
    __tablename__ = "study_sessions"
    __table_args__ = (
        UniqueConstraint("learning_plan_id", "position"),
        CheckConstraint("duration_minutes > 0"),
        CheckConstraint("status IN ('pending', 'scheduled', 'done')"),
    )

    learning_plan_id: Mapped[int] = mapped_column(
        ForeignKey("learning_plans.id", ondelete="CASCADE")
    )
    position: Mapped[int]
    title: Mapped[str]
    duration_minutes: Mapped[int]
    instructions: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(default="pending")


class DayOverride(UserOwned, Base):
    __tablename__ = "day_overrides"
    __table_args__ = (UniqueConstraint("user_id", "date"),)

    date: Mapped[date]
    weekly_hours: Mapped[list | None] = mapped_column(JSON)
    study_blocks: Mapped[list | None] = mapped_column(JSON)
    commitments: Mapped[list] = mapped_column(JSON, default=list)


class Task(UserOwned, Base):
    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_user_date", "user_id", "date"),
        CheckConstraint("kind IN ('work', 'study')"),
        CheckConstraint(
            "estimated_minutes > 0 AND (actual_minutes >= 0 OR actual_minutes IS NULL)"
        ),
        CheckConstraint("(starts_at IS NULL) = (ends_at IS NULL)"),
        UniqueConstraint("study_session_id"),
    )

    title: Mapped[str]
    kind: Mapped[str] = mapped_column(default="work")
    estimated_minutes: Mapped[int]
    actual_minutes: Mapped[int | None]
    priority: Mapped[int] = mapped_column(default=0)
    deadline: Mapped[date | None]
    date: Mapped[date | None]
    starts_at: Mapped[datetime | None]
    ends_at: Mapped[datetime | None]
    preferred_start: Mapped[time | None]
    done: Mapped[bool] = mapped_column(default=False)
    completed_at: Mapped[datetime | None]
    carry_over_count: Mapped[int] = mapped_column(default=0)
    study_session_id: Mapped[int | None] = mapped_column(
        ForeignKey("study_sessions.id", ondelete="SET NULL")
    )
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL")
    )


class EstimateStat(UserOwned, Base):
    __tablename__ = "estimate_stats"
    __table_args__ = (UniqueConstraint("user_id", "task_kind"),)

    task_kind: Mapped[str]
    sample_count: Mapped[int] = mapped_column(default=0)
    total_actual_minutes: Mapped[int] = mapped_column(default=0)


class SourceStat(UserOwned, Base):
    __tablename__ = "source_stats"
    __table_args__ = (UniqueConstraint("user_id", "source_id"),)

    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    jobs_found: Mapped[int] = mapped_column(default=0)
    liked: Mapped[int] = mapped_column(default=0)
    disliked: Mapped[int] = mapped_column(default=0)
    errors: Mapped[int] = mapped_column(default=0)
    health_status: Mapped[str] = mapped_column(default="unknown")


class ActivityLog(UserOwned, Base):
    __tablename__ = "activity_log"

    agent: Mapped[str | None]
    event: Mapped[str]
    message: Mapped[str] = mapped_column(Text)
    action: Mapped[str | None]
    undo_data: Mapped[dict | None] = mapped_column(JSON)
    undone_at: Mapped[datetime | None]
