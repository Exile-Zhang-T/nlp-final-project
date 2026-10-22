"""Sandbox tests: what the execution backends actually guarantee."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from agentevo.errors import SandboxError
from agentevo.sandbox import (
    MAX_OUTPUT_BYTES,
    DockerSandbox,
    SeatbeltSandbox,
    SubprocessSandbox,
    choose_sandbox,
    describe_backends,
)


@pytest.fixture()
def ws(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    root.mkdir()
    return root


# ---------------------------------------------------------------------------
# subprocess backend
# ---------------------------------------------------------------------------
def test_runs_a_command_and_captures_output(ws: Path) -> None:
    result = SubprocessSandbox().run(
        [sys.executable, "-c", "print(6 * 7)"], workspace_root=ws, timeout=20
    )
    assert result.ok and result.exit_code == 0
    assert result.stdout.strip() == "42"
    assert result.backend == "subprocess"
    assert result.duration_sec > 0


def test_working_directory_is_the_workspace(ws: Path) -> None:
    (ws / "marker.txt").write_text("here")
    result = SubprocessSandbox().run(
        [sys.executable, "-c", "import pathlib;print(pathlib.Path('marker.txt').read_text())"],
        workspace_root=ws,
        timeout=20,
    )
    assert result.stdout.strip() == "here"


def test_writes_land_inside_the_workspace(ws: Path) -> None:
    SubprocessSandbox().run(
        [sys.executable, "-c", "open('made.txt','w').write('x')"],
        workspace_root=ws,
        timeout=20,
    )
    assert (ws / "made.txt").read_text() == "x"


def test_environment_is_scrubbed_of_unlisted_variables(
    ws: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A secret in the parent shell must not reach code the model wrote."""
    monkeypatch.setenv("SUPER_SECRET_TOKEN", "leak-me")
    result = SubprocessSandbox().run(
        [
            sys.executable,
            "-c",
            "import os;print(os.environ.get('SUPER_SECRET_TOKEN','<absent>'))",
        ],
        workspace_root=ws,
        timeout=20,
    )
    assert result.stdout.strip() == "<absent>"


def test_home_points_at_the_workspace(ws: Path) -> None:
    result = SubprocessSandbox().run(
        [sys.executable, "-c", "import os;print(os.environ['HOME'])"],
        workspace_root=ws,
        timeout=20,
    )
    assert Path(result.stdout.strip()).resolve() == ws.resolve()


def test_timeout_kills_a_runaway_command(ws: Path) -> None:
    result = SubprocessSandbox().run(
        [sys.executable, "-c", "import time;time.sleep(30)"],
        workspace_root=ws,
        timeout=1.0,
    )
    assert result.timed_out
    assert not result.ok
    assert result.duration_sec < 15, "the process group must actually be killed"


def test_output_is_capped(ws: Path) -> None:
    result = SubprocessSandbox().run(
        [sys.executable, "-c", f"print('x' * {MAX_OUTPUT_BYTES * 2})"],
        workspace_root=ws,
        timeout=30,
    )
    assert result.truncated
    assert len(result.stdout) <= MAX_OUTPUT_BYTES


def test_nonzero_exit_is_reported_not_raised(ws: Path) -> None:
    result = SubprocessSandbox().run(
        [sys.executable, "-c", "raise SystemExit(3)"], workspace_root=ws, timeout=20
    )
    assert not result.ok
    assert result.exit_code == 3


def test_program_not_on_the_allowlist_is_refused(ws: Path) -> None:
    with pytest.raises(SandboxError, match="allowlist"):
        SubprocessSandbox().run(["curl", "https://example.com"], workspace_root=ws)


def test_empty_argv_is_refused(ws: Path) -> None:
    with pytest.raises(SandboxError, match="empty argv"):
        SubprocessSandbox().run([], workspace_root=ws)


def test_missing_workspace_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SandboxError, match="not a directory"):
        SubprocessSandbox().run(
            [sys.executable, "-c", "pass"], workspace_root=tmp_path / "nope"
        )


def test_non_positive_timeout_is_refused(ws: Path) -> None:
    with pytest.raises(SandboxError, match="positive"):
        SubprocessSandbox().run([sys.executable, "-c", "pass"], workspace_root=ws, timeout=0)


# ---------------------------------------------------------------------------
# container backend
# ---------------------------------------------------------------------------
def test_docker_argv_is_assembled_correctly(tmp_path: Path) -> None:
    """Pure construction, so the flags can be checked without a daemon."""
    ws = tmp_path / "ws"
    ws.mkdir()
    argv = DockerSandbox().build_argv(
        ["python3", "-c", "print(1)"], workspace_root=ws
    )
    joined = " ".join(argv)
    assert argv[0] == "docker" and argv[1] == "run"
    assert "--detach" in argv and "--init" in argv
    assert "--pull=never" in argv
    assert "--cap-drop" in argv and "no-new-privileges" in argv
    assert f"{ws.resolve()}:/workspace" in argv
    assert "--network none" in joined, "container must not have network by default"
    assert "--read-only" in argv
    assert "--memory" in argv and "--cpus" in argv and "--pids-limit" in argv
    assert argv[-3:] == ["python3", "-c", "print(1)"]
    assert "agentevo-sandbox:latest" in argv


def test_docker_network_can_be_opted_in(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    argv = DockerSandbox(network_enabled=True).build_argv(["sh", "-c", "true"], workspace_root=ws)
    joined = " ".join(argv)
    assert "--network bridge" in joined
    assert "--network none" not in joined


def test_docker_reports_availability_honestly() -> None:
    sandbox = DockerSandbox()
    assert isinstance(sandbox.available(), bool)
    assert isinstance(sandbox.image_present(), bool)


def test_the_subprocess_backend_confines_by_convention_not_by_kernel(
    ws: Path,
) -> None:
    """A documented limitation, pinned so the docs cannot drift away from it.

    The subprocess backend pins the working directory and scrubs the
    environment. It does *not* restrict what the process may read. That is not
    a theoretical gap: a real-model evaluation run escaped its workspace with
    ``git rev-parse --show-toplevel``, read ``src/agentevo/tasks.py``, and
    recovered the answer key for the task it was failing. Any experiment that
    claims the workspace is a boundary has to run on the container backend.
    """
    (ws.parent / "answer-key.txt").write_text("EXPECTED-VALUE", encoding="utf-8")
    escaped = SubprocessSandbox().run(
        [sys.executable, "-c", "from pathlib import Path; print(Path('../answer-key.txt').read_text())"], workspace_root=ws, timeout=20
    )
    assert "EXPECTED-VALUE" in escaped.stdout, (
        "if this ever fails, the subprocess backend has grown real confinement "
        "and the caveats in docs/ should be relaxed"
    )


def test_the_container_backend_refuses_the_same_escape(ws: Path, docker_runtime: DockerSandbox) -> None:
    """The counterpart to the test above: the boundary the container provides."""
    (ws.parent / "answer-key.txt").write_text("EXPECTED-VALUE", encoding="utf-8")
    escaped = docker_runtime.run(
        ["sh", "-c", "cat ../answer-key.txt 2>&1 || echo NO-ESCAPE"],
        workspace_root=ws,
        timeout=120,
    )
    assert "EXPECTED-VALUE" not in escaped.stdout


# ---------------------------------------------------------------------------
# legacy seatbelt helper (not selectable in application configuration)
# ---------------------------------------------------------------------------
def test_seatbelt_profile_denies_the_tree_then_reallows_the_workspace(
    ws: Path,
) -> None:
    """Order matters: the last matching rule wins, so the re-allow comes last."""
    sandbox = SeatbeltSandbox(deny_roots=(ws.parent,))
    profile = sandbox.profile(ws)
    assert "(allow default)" in profile
    deny_at = profile.index("(deny file-read*")
    allow_at = profile.index("(allow file-read* file-write* (subpath")
    assert deny_at < allow_at, "the workspace re-allow must come after the deny"
    assert str(ws.parent.resolve()).replace("\\", "\\\\") in profile
    assert str(ws.resolve()).replace("\\", "\\\\") in profile


def test_seatbelt_denies_a_root_that_does_not_contain_the_workspace(
    ws: Path, tmp_path: Path
) -> None:
    """This assertion is the **reverse** of the one that used to be here.

    The old test required the rule to be *dropped* when the workspace was not
    underneath the denied tree, on the theory that such a rule "hides nothing
    the agent could reach anyway". That reasoning is wrong for a blacklist --
    everything not named stays reachable -- and it made the default profile
    contain zero deny rules for any workspace in a temp directory, which is the
    demo and every pytest run. The rule is now emitted unconditionally, and the
    workspace re-allow below it is what keeps the profile usable.
    """
    unrelated = tmp_path / "elsewhere"
    unrelated.mkdir()
    profile = SeatbeltSandbox(deny_roots=(unrelated,)).profile(ws)
    assert str(unrelated.resolve()).replace("\\", "\\\\") in profile
    assert "(deny file-read*" in profile
    assert profile.index("(deny file-read*") < profile.index(
        "(allow file-read* file-write* (subpath"
    )


def test_the_default_seatbelt_profile_is_never_empty(tmp_path: Path) -> None:
    """The bug that mattered: the default profile, in the default layout.

    A workspace under a temp directory is outside both default deny roots, so
    the profile used to come out as ``allow default`` plus a workspace
    re-allow -- no isolation whatsoever, while the docs called this backend a
    kernel-enforced blacklist. The demo ships exactly this layout.
    """
    workspace = tmp_path / "outside-home-and-cwd"
    workspace.mkdir()
    profile = SeatbeltSandbox().profile(workspace)
    assert "(deny file-read*" in profile, (
        "a temp-dir workspace must still be protected; an empty blacklist is "
        "not a boundary"
    )
    assert "(allow default)" in profile, "the blacklist shape must not change"


@pytest.mark.skipif(
    not SeatbeltSandbox().available(), reason="sandbox-exec is not available"
)
def test_seatbelt_blocks_the_escape_that_actually_happened(ws: Path) -> None:
    """The round-4 escape, replayed against the backend that now stops it.

    A real-model agent ran ``git rev-parse --show-toplevel``, read
    ``src/agentevo/tasks.py`` and recovered the answer key. The subprocess
    backend still allows all of that; this one does not.
    """
    (ws.parent / "answer-key.txt").write_text("EXPECTED-VALUE", encoding="utf-8")
    sandbox = SeatbeltSandbox(deny_roots=(ws.parent,))

    blocked = sandbox.run(
        ["cat", "../answer-key.txt"], workspace_root=ws, timeout=30
    )
    assert "EXPECTED-VALUE" not in blocked.stdout
    assert blocked.exit_code != 0

    root_probe = sandbox.run(
        ["sh", "-c", "git rev-parse --show-toplevel"], workspace_root=ws, timeout=30
    )
    assert root_probe.exit_code != 0, "the repo root must not be discoverable"


@pytest.mark.skipif(
    not SeatbeltSandbox().available(), reason="sandbox-exec is not available"
)
def test_seatbelt_leaves_normal_work_alone(ws: Path) -> None:
    """A sandbox that breaks the tools is not a sandbox anyone will keep."""
    (ws / "seed.txt").write_text("SEED", encoding="utf-8")
    sandbox = SeatbeltSandbox(deny_roots=(ws.parent,))

    read = sandbox.run(["cat", "seed.txt"], workspace_root=ws, timeout=30)
    assert read.stdout.strip() == "SEED"

    write = sandbox.run(
        ["sh", "-c", "python3 -c 'print(6*7)' > out.txt; cat out.txt"],
        workspace_root=ws,
        timeout=60,
    )
    assert write.exit_code == 0
    assert (ws / "out.txt").read_text().strip() == "42"


def test_docker_isolates_the_host_filesystem(ws: Path, docker_runtime: DockerSandbox) -> None:
    """The property the path guard cannot provide: the host is not visible."""
    result = docker_runtime.run(
        ["sh", "-c", "ls /Users 2>&1 || echo NOT-VISIBLE"], workspace_root=ws, timeout=120
    )
    assert "NOT-VISIBLE" in result.stdout or "No such file" in result.stdout
    assert os.path.expanduser("~") not in result.stdout


def test_a_timed_out_container_really_stops(ws: Path, docker_runtime: DockerSandbox) -> None:
    """A timeout must stop the *work*, not just the client that started it.

    Regression: ``_run_with_timeout`` killed the process group of ``docker
    run``, which is a client attached to a container. SIGKILLing it detaches
    the client and leaves the container running until its own command exits, so
    the harness reported ``timed_out=True`` while the command kept mutating the
    mounted workspace. Measured before the fix: the process was still up after
    the call returned, and its file appeared in the workspace 35 seconds later.
    """
    import time

    sandbox = docker_runtime
    marker = ws / "survived-the-timeout.txt"
    result = sandbox.run(
        ["sh", "-c", f"sleep 5 && echo SURVIVED > /workspace/{marker.name}"],
        workspace_root=ws,
        timeout=1,
    )
    assert result.timed_out is True
    time.sleep(7)  # comfortably past the inner `sleep 5`
    assert not marker.exists(), (
        "a command the harness declared dead kept writing to the workspace"
    )


def test_docker_shares_only_the_workspace(ws: Path, docker_runtime: DockerSandbox) -> None:
    (ws / "shared.txt").write_text("from-host")
    read = docker_runtime.run(["cat", "shared.txt"], workspace_root=ws, timeout=120)
    assert read.stdout.strip() == "from-host"

    write = docker_runtime.run(
        ["sh", "-c", "echo from-container > written.txt"], workspace_root=ws, timeout=120
    )
    assert write.exit_code == 0
    assert (ws / "written.txt").read_text().strip() == "from-container"


def test_docker_has_no_network_by_default(ws: Path, docker_runtime: DockerSandbox) -> None:
    result = docker_runtime.run(
        [
            "python3",
            "-c",
            "import socket\n"
            "try:\n"
            "    socket.create_connection(('1.1.1.1', 53), timeout=3)\n"
            "    print('NETWORK-OPEN')\n"
            "except Exception as exc:\n"
            "    print('NETWORK-BLOCKED')\n",
        ],
        workspace_root=ws,
        timeout=120,
    )
    assert "NETWORK-BLOCKED" in result.stdout
    assert "NETWORK-OPEN" not in result.stdout


# ---------------------------------------------------------------------------
# selection
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("preference", ["docker", "auto", "guarded"])
def test_all_supported_preferences_use_docker(preference: str) -> None:
    assert isinstance(choose_sandbox(preference), DockerSandbox)


@pytest.mark.parametrize("preference", ["seatbelt", "subprocess", "firecracker"])
def test_choose_sandbox_rejects_other_backends(preference: str) -> None:
    with pytest.raises(SandboxError):
        choose_sandbox(preference)


def test_backend_inventory_is_descriptive(monkeypatch) -> None:
    monkeypatch.setattr(DockerSandbox, "available", lambda self: False)
    monkeypatch.setattr(DockerSandbox, "image_present", lambda self: False)
    rows = describe_backends()
    assert len(rows) == 1 and rows[0]["name"] == "docker"
    assert rows[0]["available"] is False
    assert "container" in rows[0]["isolation"]
