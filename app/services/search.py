import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.llm import LLM, LLMClient, LLMError, LLMOutputError
from app.models import Job, Memory, Profile, Resume, SearchRun, Source, SourceStat, User
from app.skills_norm import missing_skills, normalize_skills
from app.sources import (
    Board,
    JobRecord,
    SourceError,
    careers_page,
    find_board,
    funding,
    rss,
    serpapi,
)
from app.sources.base import web_url

_LOG = logging.getLogger(__name__)
_TARGET_BOOST = 10
_BOARD_TYPES = {"greenhouse", "ashby", "lever"}
_TRACKING = {"fbclid", "gclid", "gh_src", "lever-source", "ref", "referrer", "trk"}
_PROFILE_FIELDS = (
    "target_titles",
    "include_keywords",
    "locations",
    "remote_preference",
    "visa_sponsorship",
    "visa_type",
    "min_salary",
    "seniority",
    "target_companies",
    "excluded_companies",
    "excluded_titles",
    "exclude_keywords",
    "extra_requirements",
    "skills",
)
_REFUSES_SPONSORSHIP = re.compile(
    r"\b(?:no (?:employment |work |visa )*sponsorship|"
    r"not (?:provide |offer |eligible for |available for )?(?:visa )?sponsorship|"
    r"(?:do not|does not|will not|cannot|can't|won't|unable to) "
    r"(?:provide |offer |support )?(?:visa )?sponsor(?:ship)?|"
    r"sponsorship (?:is |will )?not (?:available|offered|provided)|"
    r"must (?:already )?(?:be (?:legally )?authorized|have (?:work )?authorization) to work|"
    r"without (?:visa |employer )?sponsorship)\b",
    re.IGNORECASE,
)
_MENTIONS_SPONSORSHIP = re.compile(r"sponsor|authori[sz]|h-?1b|visa", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class FetchedJob:
    job: JobRecord
    source_id: int | None = None
    funded_company_id: int | None = None


def _normalize(value: str | None) -> str:
    return " ".join(re.findall(r"\w+", (value or "").casefold()))


def _clean_url(url: str) -> str:
    parsed = urlsplit(url)
    kept = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.casefold().startswith("utm_") and key.casefold() not in _TRACKING
    ]
    return urlunsplit(
        (
            "https",
            parsed.netloc.lower().removeprefix("www."),
            parsed.path.rstrip("/") or "/",
            urlencode(sorted(kept)),
            "",
        )
    )


def _board_job_id(job: JobRecord) -> str | None:
    parsed = urlsplit(job.url)
    path = parsed.path.strip("/").split("/")
    greenhouse_id = dict(parse_qsl(parsed.query)).get("gh_jid")
    if greenhouse_id and greenhouse_id.isdecimal():
        return "greenhouse:" + greenhouse_id
    if (
        parsed.hostname in {"boards.greenhouse.io", "job-boards.greenhouse.io"}
        and len(path) >= 3
        and path[1] == "jobs"
        and path[2].isdecimal()
    ):
        return "greenhouse:" + path[2]
    if len(path) >= 2 and re.fullmatch(r"[0-9a-fA-F-]{36}", path[1]):
        if parsed.hostname == "jobs.ashbyhq.com":
            return "ashby:" + path[1].lower()
        if parsed.hostname in {"jobs.lever.co", "jobs.eu.lever.co"}:
            return "lever:" + path[1].lower()
    if job.source_type in _BOARD_TYPES and re.fullmatch(
        r"\d+|[0-9a-fA-F-]{36}", job.source_id
    ):
        return f"{job.source_type}:{job.source_id.lower()}"
    return None


def _digest(*values: str) -> str:
    return sha256("\0".join(values).encode()).hexdigest()


def _new_row(user_id: int, item: FetchedJob) -> Job:
    job = item.job
    company = _normalize(job.company)
    description = _normalize(job.description)
    return Job(
        user_id=user_id,
        source_id=item.source_id,
        funded_company_id=item.funded_company_id,
        source_type=job.source_type,
        source_job_id=job.source_id,
        board_job_id=_board_job_id(job),
        title=job.title,
        company=job.company,
        location=job.location,
        url=job.url,
        description=job.description,
        posted_at=job.posted_date,
        clean_url=_clean_url(job.url),
        title_fingerprint=_digest(
            company, _normalize(job.title), _normalize(job.location)
        ),
        description_fingerprint=_digest(company, description) if description else None,
    )


def _identity_keys(job: Job) -> set[tuple[str, ...]]:
    keys = {
        (name, value)
        for name, value in (
            (
                "url",
                job.clean_url or (_clean_url(job.url) if web_url(job.url) else None),
            ),
            ("board", job.board_job_id),
            ("title", job.title_fingerprint),
            ("description", job.description_fingerprint),
        )
        if value
    }
    if job.source_type and job.source_job_id:
        scope = str(job.source_id) if job.source_type == "rss" else ""
        keys.add(("source", job.source_type, scope, job.source_job_id))
    return keys


def deduplicate_jobs(
    session: Session, user_id: int, fetched: list[FetchedJob]
) -> list[Job]:
    seen = set()
    for existing in session.scalars(select(Job).where(Job.user_id == user_id)):
        seen.update(_identity_keys(existing))
    rows = []
    for item in sorted(fetched, key=lambda item: item.funded_company_id is None):
        row = _new_row(user_id, item)
        keys = _identity_keys(row)
        if not keys & seen:
            rows.append(row)
        seen.update(keys)
    return rows


def _contains(text: str, phrase: str) -> bool:
    return bool(phrase) and f" {phrase} " in f" {text} "


def quick_filter(job: Job, profile: Profile) -> bool:
    company, title, description = map(
        _normalize, (job.company, job.title, job.description)
    )
    return (
        company not in {_normalize(value) for value in profile.excluded_companies}
        and not any(
            _contains(title, _normalize(value)) for value in profile.excluded_titles
        )
        and not any(
            _contains(f"{title} {description}", _normalize(value))
            for value in profile.exclude_keywords
        )
        and (
            not profile.target_titles
            or any(
                _contains(title, _normalize(value)) for value in profile.target_titles
            )
        )
        and all(
            _contains(description, _normalize(value))
            for value in profile.include_keywords
        )
    )


def cap_evaluations(
    jobs: list[Job], max_evaluations: int
) -> tuple[list[Job], list[Job]]:
    if max_evaluations < 0:
        raise ValueError("max_evaluations must be nonnegative")
    return jobs[:max_evaluations], jobs[max_evaluations:]


def _strings(config: dict, key: str, default=()) -> tuple[str, ...]:
    value = config.get(key, default)
    if not isinstance(value, (list, tuple)) or any(
        not isinstance(x, str) for x in value
    ):
        raise ValueError(f"{key} must be a list of strings")
    return tuple(value)


def _configured_source(
    session: Session,
    user_id: int,
    source: Source,
    profile: Profile,
    llm: LLM,
    client: httpx.Client | None,
) -> list[FetchedJob]:
    config = source.config
    kind = source.type
    if kind == "funding":
        return [
            FetchedJob(item.job, source.id, item.funded_company_id)
            for item in funding.fetch_jobs(
                session,
                user_id,
                llm=llm,
                feed_urls=_strings(config, "feed_urls", funding.DEFAULT_FEEDS),
                rounds=_strings(config, "rounds"),
                industries=_strings(config, "industries"),
                client=client,
            )
        ]
    if kind in _BOARD_TYPES:
        jobs = Board(kind, config["slug"]).fetch_jobs(
            company=config.get("company"), client=client
        )
    elif kind == "rss":
        urls = [config["url"]] if "url" in config else _strings(config, "feed_urls")
        if not urls:
            raise ValueError("RSS requires a URL or feed_urls")
        jobs = [
            job
            for url in urls
            for job in rss.fetch_jobs(url, company=config.get("company"), client=client)
        ]
    elif kind == "careers_page":
        jobs = careers_page.fetch_jobs(
            config["url"], company=config.get("company"), llm=llm, client=client
        )
    elif kind == "serpapi":
        key = get_settings().serpapi_key
        jobs = serpapi.fetch_jobs(
            config.get("query") or " OR ".join(profile.target_titles),
            api_key=key.get_secret_value() if key else "",
            location=config.get("location") or next(iter(profile.locations), None),
            client=client,
        )
    else:
        raise ValueError("unsupported source type")
    return [FetchedJob(job, source.id) for job in jobs]


def fetch_jobs(
    session: Session,
    user_id: int,
    profile: Profile,
    *,
    llm: LLM,
    client: httpx.Client | None = None,
) -> tuple[list[FetchedJob], int]:
    fetched = []
    errors = 0
    sources = session.scalars(
        select(Source)
        .where(Source.user_id == user_id, Source.enabled.is_(True))
        .order_by(Source.id)
    ).all()
    available_boards = set()
    for source in sources:
        stat = session.scalar(
            select(SourceStat).where(
                SourceStat.user_id == user_id,
                SourceStat.source_id == source.id,
            )
        )
        if stat is None:
            stat = SourceStat(
                user_id=user_id, source_id=source.id, jobs_found=0, errors=0
            )
            session.add(stat)
        try:
            with session.begin_nested():
                batch = _configured_source(
                    session, user_id, source, profile, llm, client
                )
        except (SourceError, LLMError, KeyError, TypeError, ValueError):
            errors += 1
            stat.errors += 1
            stat.health_status = "unhealthy"
            continue
        stat.jobs_found += len(batch)
        stat.health_status = "healthy"
        fetched.extend(batch)
        if source.type in _BOARD_TYPES and batch:
            available_boards.add(Board(source.type, source.config["slug"]))
    for company in dict.fromkeys(profile.target_companies):
        if any(
            item.job.source_type in _BOARD_TYPES
            and _normalize(item.job.company) == _normalize(company)
            for item in fetched
        ):
            continue
        try:
            board = find_board(company, client=client)
            if board and board not in available_boards:
                fetched.extend(
                    FetchedJob(job)
                    for job in board.fetch_jobs(company=company, client=client)
                )
                available_boards.add(board)
        except SourceError:
            errors += 1
    return fetched, errors


def _score_context(session: Session, user_id: int, profile: Profile) -> dict:
    memories = session.scalars(
        select(Memory.text)
        .where(Memory.user_id == user_id, Memory.agent == "job")
        .order_by(Memory.id)
    ).all()
    resume = None
    if profile.active_resume_id is not None:
        resume = session.scalar(
            select(Resume).where(
                Resume.user_id == user_id,
                Resume.id == profile.active_resume_id,
            )
        )
    if resume is None:
        resume = session.scalar(
            select(Resume)
            .where(
                Resume.user_id == user_id,
                Resume.is_main.is_(True),
            )
            .order_by(Resume.id.desc())
            .limit(1)
        )
    return {
        "profile": {field: getattr(profile, field) for field in _PROFILE_FIELDS},
        "memories": list(memories),
        "resume": None
        if resume is None
        else {
            **{
                key: value
                for key, value in resume.structured_content.items()
                if key
                in {
                    "summary",
                    "experience",
                    "skills",
                    "education",
                    "projects",
                    "certifications",
                }
            },
            "years_experience": resume.years_experience,
            "years_by_area": resume.years_by_area,
        },
    }


def score_job(job: Job, llm: LLM, context: dict) -> dict:
    return llm.complete(
        "score_job",
        job={
            "title": job.title,
            "company": job.company,
            "location": job.location,
            "url": job.url,
            "description": job.description,
        },
        **context,
    )


def apply_scoring_rules(job: Job, profile: Profile, result: dict) -> None:
    job.is_target_company = _normalize(job.company) in {
        _normalize(company) for company in profile.target_companies
    }
    job.score = min(
        100, result["score"] + (_TARGET_BOOST if job.is_target_company else 0)
    )
    if _REFUSES_SPONSORSHIP.search(job.description):
        job.sponsorship = "not_offered"
    elif not _MENTIONS_SPONSORSHIP.search(job.description):
        job.sponsorship = "unknown"
    else:
        job.sponsorship = result["sponsorship"]
    job.meets_requirements = result["meets_requirements"] and not (
        profile.visa_sponsorship and job.sponsorship == "not_offered"
    )
    for field in ("why_picked", "concerns", "years_required", "salary", "remote"):
        setattr(job, field, result[field])
    job.required_skills = normalize_skills(result["required_skills"])
    job.nice_to_have_skills = normalize_skills(result["nice_to_have_skills"])
    job.missing_skills = missing_skills(job.required_skills, profile.skills)


def _evaluate_jobs(
    session: Session,
    user_id: int,
    profile: Profile,
    jobs: list[Job],
    llm: LLM,
) -> tuple[int, int, int]:
    context = _score_context(session, user_id, profile) if jobs else {}
    scored = matched = errors = 0
    for row in jobs:
        try:
            result = score_job(row, llm, context)
        except LLMOutputError:
            errors += 1
            continue
        except LLMError:
            errors += 1
            break
        apply_scoring_rules(row, profile, result)
        scored += 1
        matched += int(row.meets_requirements)
    return scored, matched, errors


def rescore_unreviewed_jobs(session: Session, user_id: int, *, llm: LLM) -> int:
    """Refresh unreviewed jobs for one user; the caller commits the changes."""
    profile = session.scalar(select(Profile).where(Profile.user_id == user_id))
    if profile is None:
        return 0
    jobs = session.scalars(
        select(Job)
        .where(Job.user_id == user_id, Job.status == "new", Job.feedback.is_(None))
        .order_by(Job.id)
    )
    survivors = []
    for job in jobs:
        job.score = None
        if quick_filter(job, profile):
            job.meets_requirements = None
            survivors.append(job)
        else:
            job.meets_requirements = False
    evaluate, _ = cap_evaluations(survivors, get_settings().max_evaluations_per_run)
    scored, _, _ = _evaluate_jobs(session, user_id, profile, evaluate, llm)
    session.flush()
    return scored


def run_search(
    session: Session,
    user_id: int,
    *,
    llm: LLM,
    now: datetime | None = None,
    max_evaluations: int | None = None,
    client: httpx.Client | None = None,
) -> SearchRun:
    """Run a search for one user and flush, leaving the transaction to the caller."""
    user = session.get(User, user_id)
    profile = session.scalar(select(Profile).where(Profile.user_id == user_id))
    if user is None or profile is None:
        raise ValueError("Search requires a user with a profile")
    start = now or datetime.now(UTC)
    run = SearchRun(user_id=user_id, created_at=start)
    session.add(run)
    fetched, source_errors = fetch_jobs(
        session, user_id, profile, llm=llm, client=client
    )
    new = deduplicate_jobs(session, user_id, fetched)
    queued = session.scalars(
        select(Job)
        .where(
            Job.user_id == user_id,
            Job.status == "new",
            Job.feedback.is_(None),
            Job.score.is_(None),
            Job.meets_requirements.is_(None),
        )
        .order_by(Job.id)
    ).all()
    survivors = []
    for row in [*queued, *new]:
        if quick_filter(row, profile):
            survivors.append(row)
            session.add(row)
        elif row.id is not None:
            row.meets_requirements = False
    limit = (
        get_settings().max_evaluations_per_run
        if max_evaluations is None
        else max_evaluations
    )
    evaluate, overflow = cap_evaluations(survivors, limit)
    scored, matched, scoring_errors = _evaluate_jobs(
        session, user_id, profile, evaluate, llm
    )
    run.counts = {
        "fetched": len(fetched),
        "duplicates": len(fetched) - len(new),
        "filtered": len(queued) + len(new) - len(survivors),
        "scored": scored,
        "matched": matched,
        "queued": len(overflow) + len(evaluate) - scored,
        "source_errors": source_errors,
        "scoring_errors": scoring_errors,
    }
    run.status = "partial" if source_errors or scoring_errors else "completed"
    run.finished_at = now or datetime.now(UTC)
    user.last_search_at = run.finished_at
    session.flush()
    return run


def run_due_searches(
    session_factory: Callable[[], Session],
    now: datetime,
    *,
    llm_factory: Callable[[], LLM] = LLMClient,
) -> list[int]:
    """Run each due user in a separate transaction; return the successful user IDs."""
    with session_factory() as session:
        users = session.execute(
            select(User.id, User.last_search_at, Profile.search_frequency_hours)
            .join(
                Profile,
                Profile.user_id == User.id,
            )
            .where(Profile.search_frequency_hours > 0)
            .order_by(User.id)
        ).all()
    completed = []
    for user_id, last_search, frequency in users:
        if last_search is not None and last_search + timedelta(hours=frequency) > now:
            continue
        try:
            with session_factory() as session:
                llm = llm_factory()
                try:
                    run_search(session, user_id, llm=llm, now=now)
                    session.commit()
                finally:
                    if isinstance(llm, LLMClient):
                        llm.close()
            completed.append(user_id)
        except Exception as exc:  # noqa: BLE001 - isolate each user's scheduled search.
            _LOG.warning("Scheduled search failed (%s)", type(exc).__name__)
    return completed
