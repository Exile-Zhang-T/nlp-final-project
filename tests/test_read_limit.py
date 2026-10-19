"""A tool that looks free and is not.

``read_file`` appends to the message history, and the history is re-sent on
every later call in the same task. Reading a 176 KB CSV once therefore costs
far more than 176 KB: measured in a three-agent map-reduce run, the agent that
read the file spent 168,711 tokens while its peer, which wrote code instead,
spent 8,860 -- both correct. That is a 19x spread caused by one tool choice.

These tests pin the ceiling, the message that explains it, and the fact that a
deployment can move it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from agentevo.tools import MAX_READ_BYTES, ReadFileTool, ToolContext, max_read_bytes
from agentevo.workspace import Workspace
from agentevo.sandbox import SubprocessSandbox


def _context(tmp_path: Path, **kwargs) -> ToolContext:
    workspace = Workspace("tester", tmp_path / "ws")
    return ToolContext(
        agent_name="tester", workspace=workspace, sandbox=SubprocessSandbox(), **kwargs
    )


def test_a_small_file_is_read_as_before(tmp_path: Path) -> None:
    ctx = _context(tmp_path)
    ctx.workspace.write("note.md", "hello\n")
    result = ReadFileTool().run({"path": "note.md"}, ctx)
    assert result.ok and result.output == "hello\n"


def test_a_large_file_is_refused_with_the_reason_and_the_alternative(
    tmp_path: Path,
) -> None:
    ctx = _context(tmp_path)
    ctx.workspace.write("big.csv", "x" * (MAX_READ_BYTES + 1))
    result = ReadFileTool().run({"path": "big.csv"}, ctx)
    assert not result.ok
    error = result.error or ""
    assert "read_file limit" in error
    # The number, so the model can decide what to do rather than guess.
    assert str(MAX_READ_BYTES + 1) in error
    # And what to do instead.
    assert "run_python" in error and "search_files" in error


def test_the_boundary_is_inclusive(tmp_path: Path) -> None:
    """Exactly at the limit is allowed; one byte over is not."""
    ctx = _context(tmp_path)
    ctx.workspace.write("exact.txt", "x" * MAX_READ_BYTES)
    assert ReadFileTool().run({"path": "exact.txt"}, ctx).ok


def test_the_limit_is_visible_to_the_model_before_it_tries() -> None:
    """The tool's own description has to mention it.

    A refusal the model only meets after choosing the wrong tool wastes a step;
    a description that says "small files only" prevents the choice.
    """
    assert "small files only" in ReadFileTool.summary
    assert "run_python" in ReadFileTool.summary


def test_a_deployment_can_move_the_ceiling(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AGENTEVO_MAX_READ_BYTES", "1024")
    assert max_read_bytes() == 1024
    ctx = _context(tmp_path)
    ctx.workspace.write("mid.csv", "x" * 2048)
    assert not ReadFileTool().run({"path": "mid.csv"}, ctx).ok


def test_a_nonsense_override_falls_back_to_the_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for raw in ("", "lots", "-5", "0"):
        monkeypatch.setenv("AGENTEVO_MAX_READ_BYTES", raw)
        assert max_read_bytes() == MAX_READ_BYTES


def test_a_missing_file_is_a_clean_refusal(tmp_path: Path) -> None:
    ctx = _context(tmp_path)
    result = ReadFileTool().run({"path": "nope.csv"}, ctx)
    assert not result.ok
    assert "no such file" in (result.error or "")


def test_the_guard_does_not_weaken_the_workspace_escape_check(
    tmp_path: Path,
) -> None:
    """Sizing a path must go through the same guard as reading it."""
    ctx = _context(tmp_path)
    with pytest.raises(Exception) as exc:
        ctx.workspace.size("../outside.txt")
    assert "outside the workspace" in str(exc.value)
