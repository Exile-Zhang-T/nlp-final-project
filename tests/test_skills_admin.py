import json

import pytest

from agentevo.skill_registry import RegistryError, load_registry
from harness.skills_admin import (
    find_duplicate_groups,
    render_merge_draft,
    validate_merge,
)


def manifest(**changes):
    value = {
        "schema_version": 1,
        "id": "python-web-app",
        "name": "Python web app",
        "version": "1.0.0",
        "status": "active",
        "summary": "Build a Python standard-library web application.",
        "owners": ["engineer"],
        "task_families": ["goal_task"],
        "tools": ["write_file"],
        "applies_when": ["A local browser app is requested."],
        "does_not_apply_when": ["A hosted product is required."],
        "variants": [],
        "provenance": {
            "source_skills": [],
            "experiments": [],
            "evidence": [],
        },
        "improvements": [],
    }
    value.update(changes)
    return value


def add_capability(rows, capability_id, summary, families=None):
    value = manifest(
        id=capability_id,
        summary=summary,
        task_families=families or ["goal_task"],
    )
    prefix = f"skills/software/{capability_id}"
    rows[f"{prefix}/manifest.json"] = json.dumps(value)
    rows[f"{prefix}/SKILL.md"] = (
        "# Local web app\n\n"
        "Build a dependency-free Python web application and verify it locally.\n"
    )
    rows[f"{prefix}/evals/cases.json"] = json.dumps({
        "schema_version": 1,
        "cases": [
            {
                "id": "local-start",
                "description": "The application starts locally.",
            }
        ],
    })


def load_two_web_skill_fixture():
    rows = {}
    add_capability(
        rows,
        "python-web-app",
        "Build a Python standard-library browser application.",
    )
    add_capability(
        rows,
        "stdlib-booking-app",
        "Build a dependency-free Python booking web app.",
    )
    return load_registry(rows, commit="fixture")


def load_merged_skill(
    *,
    source_skills,
    eval_cases,
    improvements,
):
    value = manifest(
        id="merged-web-app",
        status="draft",
        provenance={
            "source_skills": source_skills,
            "experiments": [],
            "evidence": [],
        },
        improvements=improvements,
    )
    rows = {}
    prefix = "skills/software/merged-web-app"
    rows[f"{prefix}/manifest.json"] = json.dumps(value)
    rows[f"{prefix}/SKILL.md"] = (
        "# Merged web app\n\nBuild and verify locally.\n"
    )
    rows[f"{prefix}/evals/cases.json"] = json.dumps({
        "schema_version": 1,
        "cases": [
            {"id": item, "description": "Preserved case."}
            for item in eval_cases
        ],
    })
    return load_registry(rows, commit="fixture").skills[0]


def test_similar_capabilities_are_grouped():
    snapshot = load_two_web_skill_fixture()
    groups = find_duplicate_groups(snapshot, threshold=0.40)
    assert {skill for group in groups for skill in group} == {
        "python-web-app",
        "stdlib-booking-app",
    }


def test_different_task_families_are_not_duplicate_candidates():
    rows = {}
    add_capability(
        rows,
        "python-web-app",
        "Build a Python browser application.",
        ["code_writing"],
    )
    add_capability(
        rows,
        "stdlib-booking-app",
        "Build a Python booking web app.",
        ["goal_task"],
    )
    assert find_duplicate_groups(
        load_registry(rows, commit="fixture"),
        threshold=0.0,
    ) == []


def test_merge_must_preserve_eval_cases():
    snapshot = load_two_web_skill_fixture()
    merged = load_merged_skill(
        source_skills=["python-web-app", "stdlib-booking-app"],
        eval_cases=["other-case"],
        improvements=[{
            "category": "context",
            "evidence": "evals/cases.json",
        }],
    )
    with pytest.raises(RegistryError, match="evaluation"):
        validate_merge(snapshot, merged)


def test_merge_must_declare_improvement():
    snapshot = load_two_web_skill_fixture()
    merged = load_merged_skill(
        source_skills=["python-web-app", "stdlib-booking-app"],
        eval_cases=["local-start"],
        improvements=[],
    )
    with pytest.raises(RegistryError, match="improvement"):
        validate_merge(snapshot, merged)


def test_valid_merge_passes_gate():
    snapshot = load_two_web_skill_fixture()
    merged = load_merged_skill(
        source_skills=["python-web-app", "stdlib-booking-app"],
        eval_cases=["local-start"],
        improvements=[{
            "category": "context",
            "evidence": "evals/cases.json",
        }],
    )
    assert validate_merge(snapshot, merged) == [
        "Prepared merge for human review"
    ]


def test_merge_draft_is_deterministic_and_does_not_modify_snapshot():
    snapshot = load_two_web_skill_fixture()
    before = snapshot.digest
    first = render_merge_draft(
        snapshot,
        ["python-web-app", "stdlib-booking-app"],
    )
    second = render_merge_draft(
        snapshot,
        ["stdlib-booking-app", "python-web-app"],
    )
    assert first == second
    assert any(path.endswith("SKILL.md") for path in first)
    assert snapshot.digest == before
