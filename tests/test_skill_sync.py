import json
import subprocess
from pathlib import Path

import pytest

from agentevo.skill_registry import RegistryError
from agentevo.skill_sync import SkillSyncManager


def manifest():
    return {
        "schema_version": 1,
        "id": "python-web-app",
        "name": "Python web app",
        "version": "1.0.0",
        "status": "active",
        "summary": "Build a local Python web application.",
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


def write_skill(root: Path, value: str = "one"):
    directory = root / "skills/software/python-web-app"
    (directory / "evals").mkdir(parents=True, exist_ok=True)
    (directory / "manifest.json").write_text(
        json.dumps(manifest()), encoding="utf-8"
    )
    (directory / "SKILL.md").write_text(
        f"# Python web app\n\nvalue={value}\n", encoding="utf-8"
    )
    (directory / "evals/cases.json").write_text(
        json.dumps({
            "schema_version": 1,
            "cases": [
                {
                    "id": "local-start",
                    "description": "The app starts locally.",
                }
            ],
        }),
        encoding="utf-8",
    )


def make_git_repo(root: Path):
    root.mkdir()

    def run(*args):
        return subprocess.run(
            ["git", "-C", str(root), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    run("init", "-q")
    run("config", "user.email", "test@example.com")
    run("config", "user.name", "Test")
    write_skill(root)
    run("add", "skills")
    run("commit", "-q", "-m", "one")
    return root


def manager(repo: Path, cache: Path):
    return SkillSyncManager(
        repo,
        cache,
        remote="",
        branch="HEAD",
        min_interval_seconds=60,
    )


def test_sync_reads_commit_without_modifying_worktree(tmp_path: Path):
    repo = make_git_repo(tmp_path / "repo")
    before = (repo / "skills/software/python-web-app/SKILL.md").read_text()
    sync = manager(repo, tmp_path / "cache")
    state = sync.sync(force=True)
    assert state["commit"]
    assert state["count"] == 1
    assert sync.current().skills[0].id == "python-web-app"
    assert (
        repo / "skills/software/python-web-app/SKILL.md"
    ).read_text() == before
    assert not (repo / "skills" / ".git").exists()


def test_cache_survives_new_manager(tmp_path: Path):
    repo = make_git_repo(tmp_path / "repo")
    first = manager(repo, tmp_path / "cache")
    commit = first.sync(force=True)["commit"]
    second = manager(repo, tmp_path / "cache")
    assert second.current().commit == commit
    state = second.sync(force=False)
    assert state["skipped"] is True


def test_failed_refresh_uses_last_known_good(tmp_path: Path, monkeypatch):
    repo = make_git_repo(tmp_path / "repo")
    sync = manager(repo, tmp_path / "cache")
    commit = sync.sync(force=True)["commit"]
    monkeypatch.setattr(
        sync,
        "_read_ref",
        lambda: (_ for _ in ()).throw(RuntimeError("offline")),
    )
    state = sync.sync(force=True)
    assert state["commit"] == commit
    assert state["error_type"] == "RuntimeError"
    assert sync.current().commit == commit


def test_invalid_new_commit_does_not_replace_last_known_good(
    tmp_path: Path, monkeypatch
):
    repo = make_git_repo(tmp_path / "repo")
    sync = manager(repo, tmp_path / "cache")
    commit = sync.sync(force=True)["commit"]
    monkeypatch.setattr(
        sync,
        "_read_ref",
        lambda: ("new", {"skills/bad.md": "not a registry"}, "HEAD"),
    )
    state = sync.sync(force=True)
    assert state["commit"] == commit
    assert state["error_type"] == "RegistryError"
    assert sync.current().commit == commit


def test_corrupt_cache_is_not_used(tmp_path: Path):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "current.json").write_text("{bad", encoding="utf-8")
    sync = SkillSyncManager(
        tmp_path,
        cache,
        remote="",
        branch="HEAD",
    )
    assert sync.current() is None
    assert sync.status()["cache_error_type"] == "RegistryError"
