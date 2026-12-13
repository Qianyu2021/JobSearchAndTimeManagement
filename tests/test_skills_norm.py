import pytest

from app.skills_norm import missing_skills, normalize_skill, normalize_skills


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (" JS ", "JavaScript"),
        ("jAVAscript", "JavaScript"),
        ("K8S", "Kubernetes"),
        (" ts", "TypeScript"),
        ("Postgres", "PostgreSQL"),
        (" Model\tServing ", "Model Serving"),
        ("  ", ""),
    ],
)
def test_normalize_skill(value, expected):
    assert normalize_skill(value) == expected


def test_normalize_skills_drops_blanks_and_preserves_order():
    assert normalize_skills([" ", "K8s", "Python", "kubernetes", "JS", "python"]) == [
        "Kubernetes",
        "Python",
        "JavaScript",
    ]


def test_missing_skills_compares_aliases_and_casing():
    assert missing_skills(
        ["JavaScript", "k8s", "Kubernetes", "Python"], ["js", "PYTHON"]
    ) == ["Kubernetes"]
