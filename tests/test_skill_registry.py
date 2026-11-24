import json
from pathlib import Path

import pytest

from agentevo.skill_registry import (
    RegistryError,
    load_registry,
    read_registry_files,
)

ROOT = Path(__file__).resolve().parents[1]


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


def variant_files():
    value = manifest(variants=[{
        "id": "hkgai-native",
        "path": "variants/hkgai-native.md",
        "models": ["t2_hkgai-v3_fp8_1m_e7"],
        "tools": ["write_file"],
    }])
    rows = files(value)
    rows["skills/software/python-web-app/variants/hkgai-native.md"] = (
        "Use native function calls.\n"
    )
    return rows


def test_catalog_filters_family_tools_and_variant_model():
    snapshot = load_registry(variant_files(), commit="abc")
    catalog = snapshot.catalog(
        task_family="goal_task",
        tools={"write_file"},
        model="t2_hkgai-v3_fp8_1m_e7",
    )
    assert catalog[0]["id"] == "python-web-app"
    assert catalog[0]["variant_ids"] == ["hkgai-native"]
    assert snapshot.catalog(task_family="writing") == []
    assert snapshot.catalog(
        task_family="goal_task",
        tools={"write_file"},
        model="incompatible-model",
    ) == []


def test_retrieve_selects_compatible_variant():
    snapshot = load_registry(variant_files(), commit="abc")
    match = snapshot.retrieve(
        "Build a local Python web app",
        task_family="goal_task",
        tools={"write_file"},
        model="t2_hkgai-v3_fp8_1m_e7",
    )[0]
    assert match.skill_id == "python-web-app"
    assert match.variant == "hkgai-native"
    assert "Use native function calls" in match.body
    assert "Use the Python standard library" in match.body


def test_retrieve_drops_zero_similarity_skills():
    snapshot = load_registry(variant_files(), commit="abc")
    assert snapshot.retrieve(
        "water the office plants",
        task_family="goal_task",
        tools={"write_file"},
        model="t2_hkgai-v3_fp8_1m_e7",
    ) == []


def test_retrieve_drops_web_skill_from_source_report_task():
    """Common verbs such as "write" must not pull in an unrelated workflow."""
    snapshot = load_registry(read_registry_files(ROOT), commit="seed-sha")
    matches = snapshot.retrieve(
        "Research the latest developments and write a source-backed report "
        "with three URLs and uncertainty.",
        task_family="goal_task",
        tools={"write_file", "run_command", "submit_artifact", "web_search"},
        model="t2_hkgai-v3_fp8_1m_e7",
    )
    assert [match.skill_id for match in matches] == ["source-backed-report"]


def test_retrieve_keeps_near_tied_relevant_skills():
    """A relevance margin must not collapse a genuinely multi-skill task."""
    snapshot = load_registry(read_registry_files(ROOT), commit="seed-sha")
    matches = snapshot.retrieve(
        "Build a local Python web app, then research and write a "
        "source-backed report with uncertainty.",
        task_family="goal_task",
        tools={"write_file", "run_command", "submit_artifact", "web_search"},
        model="t2_hkgai-v3_fp8_1m_e7",
    )
    assert [match.skill_id for match in matches] == [
        "python-stdlib-web-app",
        "source-backed-report",
    ]


def test_retrieve_selects_deepseek_native_variant():
    snapshot = load_registry(read_registry_files(ROOT), commit="seed-sha")
    matches = snapshot.retrieve(
        "Build a local Python standard-library web app with a health endpoint",
        task_family="goal_task",
        tools={"write_file", "run_command", "submit_artifact"},
        model="deepseek-flash",
    )
    web = next(item for item in matches if item.skill_id == "python-stdlib-web-app")
    assert web.variant == "deepseek-native-tools"
    assert "one native tool call" in web.body
