import json
from pathlib import Path

import pytest

from agentevo.skill_registry import (
    RegistryError,
    load_registry,
    read_registry_files,
)


def manifest(**changes):
    value = {
        "schema_version": 1,
        "id": "python-web-app",
        "name": "Python web app",
        "version": "1.0.0",
        "status": "active",
        "summary": "Build a local Python web application without dependencies.",
        "owners": ["engineer"],
        "task_families": ["goal_task"],
        "tools": ["write_file"],
        "applies_when": ["A local Python web app is requested."],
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


def files(value=None):
    value = value or manifest()
    return {
        "skills/software/python-web-app/manifest.json": json.dumps(value),
        "skills/software/python-web-app/SKILL.md": (
            "# Python web app\n\nUse the Python standard library.\n"
        ),
        "skills/software/python-web-app/evals/cases.json": json.dumps({
            "schema_version": 1,
            "cases": [
                {
                    "id": "local-start",
                    "description": "The app starts from the project root.",
                }
            ],
        }),
    }


def test_load_registry_creates_stable_checksum_and_metadata():
    first = load_registry(files(), commit="abc", source="origin/main")
    second = load_registry(
        dict(reversed(list(files().items()))),
        commit="abc",
        source="origin/main",
    )
    assert first.digest == second.digest
    assert first.commit == "abc"
    assert first.source == "origin/main"
    assert first.skills[0].id == "python-web-app"
    assert first.skills[0].owners == ("engineer",)
    assert first.skills[0].task_families == ("goal_task",)
    assert first.skills[0].body.startswith("# Python web app")
    assert first.skills[0].eval_cases[0]["id"] == "local-start"


@pytest.mark.parametrize(
    "change",
    [
        {"id": "Upper_Case"},
        {"version": "one"},
        {"status": "enabled"},
        {"owners": []},
        {"task_families": []},
        {"unknown": True},
        {"schema_version": 2},
    ],
)
def test_invalid_manifest_is_rejected(change):
    with pytest.raises(RegistryError):
        load_registry(files(manifest(**change)), commit="abc")


def test_directory_id_mismatch_is_rejected():
    value = files()
    value["skills/software/other/manifest.json"] = value.pop(
        "skills/software/python-web-app/manifest.json"
    )
    with pytest.raises(RegistryError, match="directory"):
        load_registry(value, commit="abc")


def test_duplicate_capability_id_is_rejected():
    value = files()
    value["skills/other/python-web-app/manifest.json"] = json.dumps(manifest())
    value["skills/other/python-web-app/SKILL.md"] = "# duplicate\n"
    value["skills/other/python-web-app/evals/cases.json"] = json.dumps({
        "schema_version": 1,
        "cases": [{"id": "duplicate", "description": "Duplicate."}],
    })
    with pytest.raises(RegistryError, match="duplicate"):
        load_registry(value, commit="abc")


def test_active_skill_requires_evaluation_cases():
    value = files()
    del value["skills/software/python-web-app/evals/cases.json"]
    with pytest.raises(RegistryError, match="evaluation"):
        load_registry(value, commit="abc")


def test_missing_variant_file_is_rejected():
    value = manifest(variants=[{
        "id": "native",
        "path": "variants/native.md",
        "models": [],
        "tools": ["write_file"],
    }])
    with pytest.raises(RegistryError, match="variant"):
        load_registry(files(value), commit="abc")


def test_read_registry_files_rejects_symlinks(tmp_path: Path):
    skill_dir = tmp_path / "skills/software/python-web-app"
    skill_dir.mkdir(parents=True)
    outside = tmp_path / "outside.md"
    outside.write_text("outside", encoding="utf-8")
    (skill_dir / "manifest.json").symlink_to(outside)
    with pytest.raises(RegistryError, match="symlink"):
        read_registry_files(tmp_path)
