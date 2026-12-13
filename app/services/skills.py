from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db import get_engine
from app.models import Job, Profile, SkillPref, User
from app.skills_norm import missing_skills, normalize_skills

_WEIGHTS = {"interview": 3.0, "offer": 3.0, "applied": 2.0, "interested": 1.5}


class SkillPreferenceError(ValueError):
    pass


@dataclass
class _Skill:
    name: str
    job_ids: list[int] = field(default_factory=list)
    weight: float = 0
    market_count: int = 0


def _preferences(user_id: int, session: Session) -> dict[str, SkillPref]:
    rows = session.scalars(
        select(SkillPref).where(SkillPref.user_id == user_id).order_by(SkillPref.id)
    )
    return {
        names[0].casefold(): row
        for row in rows
        if (names := normalize_skills([row.skill]))
    }


def _known(profile: Profile | None, preferences: dict[str, SkillPref]) -> list[str]:
    return [
        *(profile.skills if profile else []),
        *(name for name, row in preferences.items() if row.preference == "have"),
    ]


def _missing_for_job(job: Job, known: list[str], ignored: set[str]) -> list[str]:
    return [
        skill
        for skill in missing_skills(job.required_skills, known)
        if skill.casefold() not in ignored
    ]


def get_skills(user_id: int) -> dict:
    with Session(get_engine()) as session:
        profile = session.scalar(select(Profile).where(Profile.user_id == user_id))
        preferences = _preferences(user_id, session)
        known = _known(profile, preferences)
        ignored = {
            key for key, row in preferences.items() if row.preference == "ignore"
        }
        jobs = session.scalars(
            select(Job)
            .where(
                Job.user_id == user_id,
                Job.status != "dismissed",
                or_(Job.feedback.is_(None), Job.feedback != "dislike"),
            )
            .order_by(Job.id)
        )
        aggregates: dict[str, _Skill] = {}
        cared_count = matching_count = 0
        for job in jobs:
            if job.meets_requirements:
                matching_count += 1
                for skill in normalize_skills(
                    [*job.required_skills, *job.nice_to_have_skills]
                ):
                    if skill.casefold() not in ignored:
                        summary = aggregates.setdefault(skill.casefold(), _Skill(skill))
                        summary.market_count += 1
            weight = _WEIGHTS.get(job.status, 1.5 if job.feedback == "like" else 0)
            if not weight:
                continue
            cared_count += 1
            for skill in _missing_for_job(job, known, ignored):
                summary = aggregates.setdefault(skill.casefold(), _Skill(skill))
                summary.job_ids.append(job.id)
                summary.weight += weight

        thresholds = {
            "min_count": profile.skill_suggestion_min_count if profile else 3,
            "min_fraction": profile.skill_suggestion_min_fraction if profile else 0.25,
            "fraction_min_jobs": profile.skill_suggestion_fraction_min_jobs
            if profile
            else 2,
        }
        known_keys = {key.casefold() for key in normalize_skills(known)}
        rows = []
        for key, skill in aggregates.items():
            count = len(skill.job_ids)
            fraction = count / cared_count if cared_count else 0
            suggested = bool(count) and (
                count >= thresholds["min_count"]
                or (
                    count >= thresholds["fraction_min_jobs"]
                    and fraction >= thresholds["min_fraction"]
                )
            )
            rows.append(
                {
                    "skill": skill.name,
                    "job_ids": skill.job_ids,
                    "missing_count": count,
                    "weighted_count": skill.weight,
                    "fraction": fraction,
                    "market_count": skill.market_count,
                    "known": key in known_keys,
                    "suggested": suggested,
                }
            )
        rows.sort(
            key=lambda row: (
                not row["suggested"],
                -row["weighted_count"],
                -row["market_count"],
                row["skill"].casefold(),
            )
        )
        return {
            "skills": rows,
            "cared_job_count": cared_count,
            "matching_job_count": matching_count,
            "thresholds": thresholds,
            "preferences": [
                {
                    "skill": normalize_skills([row.skill])[0],
                    "preference": row.preference,
                }
                for row in preferences.values()
            ],
        }


def get_suggestions(user_id: int) -> list[dict]:
    return [row for row in get_skills(user_id)["skills"] if row["suggested"]]


def get_job_missing_skills(user_id: int, job_id: int) -> list[str] | None:
    with Session(get_engine()) as session:
        job = session.scalar(
            select(Job).where(Job.user_id == user_id, Job.id == job_id)
        )
        if job is None:
            return None
        profile = session.scalar(select(Profile).where(Profile.user_id == user_id))
        preferences = _preferences(user_id, session)
        return _missing_for_job(
            job,
            _known(profile, preferences),
            {key for key, row in preferences.items() if row.preference == "ignore"},
        )


def set_skill_preference(
    user_id: int, skill: str, preference: Literal["have", "ignore"] | None
) -> dict:
    normalized = normalize_skills([skill])
    if not normalized or preference not in {"have", "ignore", None}:
        raise SkillPreferenceError("Provide a skill and choose have, ignore, or clear")
    canonical = normalized[0]
    key = canonical.casefold()
    with Session(get_engine()) as session, session.begin():
        if session.get(User, user_id) is None:
            raise SkillPreferenceError("User not found")
        row = _preferences(user_id, session).get(key)
        if preference is None:
            if row is not None:
                session.delete(row)
        elif row is not None:
            row.preference = preference
        else:
            session.add(SkillPref(user_id=user_id, skill=key, preference=preference))
    return {"skill": canonical, "preference": preference}
