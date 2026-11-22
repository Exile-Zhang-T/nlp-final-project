"""Workspace isolation tests.

The path guard is the only thing standing between an agent and the rest of the
filesystem, so it is tested three ways:

* plain unit tests for each documented escape vector,
* property-based tests that throw random paths at it, and
* a symlink test that proves the guard resolves links rather than trusting the
  textual path.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentevo.errors import WorkspaceEscape
from agentevo.workspace import MAX_WRITE_BYTES, Workspace, WorkspaceRegistry


# ---------------------------------------------------------------------------
# basics
# ---------------------------------------------------------------------------
def test_write_then_read_roundtrip(tmp_path: Path) -> None:
    ws = Workspace("a", tmp_path / "a")
    ws.write("notes.md", "hello")
    assert ws.read("notes.md") == "hello"
    assert ws.exists("notes.md")
    assert ws.list() == ["notes.md"]


def test_write_creates_parent_directories(tmp_path: Path) -> None:
    ws = Workspace("a", tmp_path / "a")
    ws.write("deep/nested/file.txt", "x")
    assert ws.read("deep/nested/file.txt") == "x"


def test_delete_reports_whether_anything_was_removed(tmp_path: Path) -> None:
    ws = Workspace("a", tmp_path / "a")
    ws.write("x.txt", "1")
    assert ws.delete("x.txt") is True
    assert ws.delete("x.txt") is False


def test_agents_cannot_see_each_other(tmp_path: Path) -> None:
    registry = WorkspaceRegistry(tmp_path / "ws")
    first = registry.for_agent("alpha")
    second = registry.for_agent("beta")
    first.write("secret.md", "alpha only")
    assert first.read("secret.md") == "alpha only"
    assert second.list() == []


# ---------------------------------------------------------------------------
# escape vectors
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "path",
    [
        "../outside.txt",
        "../../outside.txt",
        "a/../../outside.txt",
        "nested/../../../outside.txt",
    ],
)
def test_parent_traversal_is_rejected(tmp_path: Path, path: str) -> None:
    ws = Workspace("a", tmp_path / "a")
    with pytest.raises(WorkspaceEscape):
        ws.write(path, "nope")
    assert ws.escape_count == 1


@pytest.mark.parametrize("path", ["/etc/passwd", "/tmp/x"])
def test_absolute_paths_are_rejected(tmp_path: Path, path: str) -> None:
    ws = Workspace("a", tmp_path / "a")
    with pytest.raises(WorkspaceEscape):
        ws.read(path)


def test_tilde_is_literal_not_a_home_shortcut(tmp_path: Path) -> None:
    """``~`` must not expand: a sandboxed agent may not reach the real home dir."""
    ws = Workspace("a", tmp_path / "a")
    ws.write("~/x.txt", "inside")
    assert (ws.root / "~" / "x.txt").exists()
    assert ws.read("~/x.txt") == "inside"
    assert ws.path_of("~/x.txt") == ws.root / "~" / "x.txt"


@pytest.mark.parametrize("path", ["", ".", ".."])
def test_empty_and_dot_paths_are_rejected(tmp_path: Path, path: str) -> None:
    ws = Workspace("a", tmp_path / "a")
    with pytest.raises(WorkspaceEscape):
        ws.write(path, "x")


@pytest.mark.skipif(os.name == "nt", reason="symlink semantics differ on Windows")
def test_symlink_escape_is_rejected(tmp_path: Path) -> None:
    ws = Workspace("a", tmp_path / "a")
    outside = tmp_path / "outside"
    outside.mkdir()
    link = ws.root / "link"
    link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(WorkspaceEscape):
        ws.write("link/escaped.txt", "nope")
    assert not (outside / "escaped.txt").exists()
    assert ws.escape_count == 1


@pytest.mark.skipif(os.name == "nt", reason="symlink semantics differ on Windows")
def test_symlinked_file_escape_is_rejected(tmp_path: Path) -> None:
    ws = Workspace("a", tmp_path / "a")
    target = tmp_path / "outside.txt"
    target.write_text("secret")
    (ws.root / "link.txt").symlink_to(target)
    with pytest.raises(WorkspaceEscape):
        ws.read("link.txt")


def test_oversized_write_is_refused(tmp_path: Path) -> None:
    ws = Workspace("a", tmp_path / "a")
    with pytest.raises(ValueError):
        ws.write("big.txt", "x" * (MAX_WRITE_BYTES + 1))
    assert ws.list() == []


# ---------------------------------------------------------------------------
# property-based: no path may ever escape
# ---------------------------------------------------------------------------
DANGEROUS_SEGMENTS = st.sampled_from(
    ["..", ".", "", "a", "b", "nested", "..%2f", "with space", "\x00", "con", "NUL"]
)


@settings(max_examples=400, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(segments=st.lists(DANGEROUS_SEGMENTS, min_size=1, max_size=6))
def test_any_relative_path_stays_inside(tmp_path: Path, segments: list[str]) -> None:
    """Random path fragments must either resolve inside the root or be refused.

    A resolved path that landed outside without raising would be the worst kind
    of failure, so the assertion checks containment directly rather than only
    checking for an exception.
    """
    # A fresh directory per example: hypothesis reuses the same tmp_path, and a
    # shared root would let one example's files leak into the next.
    import uuid

    ws = Workspace("prop", tmp_path / f"prop-{uuid.uuid4().hex}")
    candidate = "/".join(segments)
    try:
        resolved = ws.path_of(candidate)
    except WorkspaceEscape:
        return
    except (ValueError, OSError):
        return  # e.g. embedded NUL; the OS refuses, which is also safe
    assert ws.root in resolved.parents or resolved == ws.root


@settings(max_examples=200, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(prefix=st.text(alphabet="abcde/.-", max_size=8), name=st.text(alphabet="xy", max_size=4))
def test_written_files_are_always_listed(tmp_path: Path, prefix: str, name: str) -> None:
    import uuid

    ws = Workspace("prop2", tmp_path / f"prop2-{uuid.uuid4().hex}")
    relative = f"{prefix}/{name}.txt".strip("/")
    if not relative or relative.endswith("/") or ".." in relative.split("/"):
        return
    try:
        ws.write(relative, "data")
    except (WorkspaceEscape, ValueError, OSError):
        return
    assert ws.list()
    for listed in ws.list():
        assert (ws.root / listed).resolve().is_relative_to(ws.root.resolve())


def test_a_hard_link_is_not_a_way_out_of_the_workspace(tmp_path: Path) -> None:
    """A second *name* for an outside file must not become a readable file here.

    Regression: the guard checked names -- absolute paths, ``..`` and symlinks
    were all refused -- but a hard link is not a path, it is another name for
    the same inode, and creating one needs no access to the target. A sandboxed
    ``run_command`` could therefore plant ``os.link(answer_key, "leak.txt")``
    inside the workspace and read the file tools' way straight to the answer
    key. Measured: the content came back byte-identical, and the link was even
    listed by ``list()``.
    """
    outside = tmp_path / "outside"
    outside.mkdir()
    answer_key = outside / "tasks.py"
    answer_key.write_text("ACCEPTANCE CRITERIA FOR EVERY TASK", encoding="utf-8")

    ws = Workspace("victim", tmp_path / "ws")
    os.link(answer_key, ws.root / "leak.txt")

    with pytest.raises(WorkspaceEscape):
        ws.read("leak.txt")
    assert "leak.txt" not in ws.list(), "a shared inode must not even be listed"
    assert all(path.name != "leak.txt" for path in ws.walk())

    with pytest.raises(WorkspaceEscape):
        ws.write("leak.txt", "overwritten")
    assert answer_key.read_text(encoding="utf-8") == "ACCEPTANCE CRITERIA FOR EVERY TASK"

    # And the guard must not be a wall: an ordinary file still works.
    ws.write("notes.md", "hello")
    assert ws.read("notes.md") == "hello"
