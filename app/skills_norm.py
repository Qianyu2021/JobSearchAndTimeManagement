import re

_ALIASES = {
    "js": "JavaScript",
    "javascript": "JavaScript",
    "ts": "TypeScript",
    "typescript": "TypeScript",
    "k8s": "Kubernetes",
    "kubernetes": "Kubernetes",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
}


def normalize_skills(skills: list[str]) -> list[str]:
    normalized = {}
    for skill in skills:
        value = re.sub(r"\s+", " ", skill.strip())
        if value:
            name = _ALIASES.get(value.casefold(), value)
            normalized.setdefault(name.casefold(), name)
    return list(normalized.values())


def missing_skills(required: list[str], known: list[str]) -> list[str]:
    available = {skill.casefold() for skill in normalize_skills(known)}
    return [
        skill
        for skill in normalize_skills(required)
        if skill.casefold() not in available
    ]
