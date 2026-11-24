"""Pool lifecycle, host portability, and host/container communication boundary."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest

import agentevo.sandbox as module
from agentevo.config import ConfigError, Settings
from agentevo.sandbox import DockerSandbox, SandboxError, _run_with_timeout, _scrub_env
from agentevo.scenario import build_scenario
from agentevo.tools import RunPythonTool, ToolContext
from agentevo.workspace import Workspace


@pytest.fixture
def fake_pool(monkeypatch):
    pool = DockerSandbox()
    controls, executions = [], []

    def control(args, **kwargs):
        controls.append(list(args))
        output = b"true\n" if args[0] == "inspect" else b"ok\n"
        return subprocess.CompletedProcess(args, 0, output, b"")

    def execute(argv, **kwargs):
        executions.append((list(argv), kwargs))
        return 0, b"42\n", b"", 0.01, False

    monkeypatch.setattr(pool, "available", lambda: True)
    monkeypatch.setattr(pool, "image_present", lambda: True)
    monkeypatch.setattr(pool, "_control", control)
    monkeypatch.setattr(module, "_run_with_timeout", execute)
    yield pool, controls, executions
    pool.close()


def test_reuse_is_private_to_each_workspace(tmp_path, fake_pool):
    pool, controls, executions = fake_pool
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(); b.mkdir()
    for root in (a, a, b):
        assert pool.run(["python", "-c", "print(42)"], workspace_root=root).ok
    launches = [c for c in controls if c[0] == "run"]
    assert len(launches) == 2
    assert executions[0][0][4] == executions[1][0][4]
    assert executions[0][0][4] != executions[2][0][4]
    for launch, root in zip(launches, (a, b)):
        assert launch.count("--volume") == 1
        assert launch[launch.index("--volume") + 1] == f"{root}:/workspace"
    pool.close()
    assert len([c for c in controls if c[0] == "rm"]) == 2
    pool.close()
    with pytest.raises(SandboxError, match="closed"):
        pool.run(["python"], workspace_root=a)


def test_project_subdirectory_reuses_workspace_container(tmp_path, fake_pool):
    pool, controls, executions = fake_pool
    (tmp_path / "project").mkdir()
    pool.run(["python", "-V"], workspace_root=tmp_path)
    pool.run(["python", "-V"], workspace_root=tmp_path, cwd="project")
    assert len([cmd for cmd in controls if cmd[0] == "run"]) == 1
    assert executions[-1][0][2:4] == ["--workdir", "/workspace/project"]
    with pytest.raises(SandboxError):
        pool.run(["python", "-V"], workspace_root=tmp_path, cwd="..")


def test_timeout_removes_only_affected_container_then_recreates(tmp_path, fake_pool, monkeypatch):
    pool, controls, _ = fake_pool
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(); b.mkdir()
    for root in (a, b):
        pool.run(["python"], workspace_root=root)
    old_a, old_b = pool._containers[a], pool._containers[b]

    def timeout(argv, **kwargs):
        kwargs["on_timeout"]()
        return -1, b"", b"", 0.1, True

    with monkeypatch.context() as patch:
        patch.setattr(module, "_run_with_timeout", timeout)
        result = pool.run(["python"], workspace_root=a, timeout=0.1)
    assert result.timed_out and not result.ok
    assert ["rm", "--force", old_a] in controls
    assert a not in pool._containers and pool._containers[b] == old_b
    pool.run(["python"], workspace_root=a)
    assert pool._containers[a] != old_a


def test_cleanup_failure_cannot_reuse_live_container(tmp_path, fake_pool, monkeypatch):
    pool, controls, executions = fake_pool
    pool.run(["python"], workspace_root=tmp_path)
    original = pool._control

    def failed_remove(args, **kwargs):
        if args[0] == "rm":
            return subprocess.CompletedProcess(args, 1, b"", b"daemon unreachable")
        return original(args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(pool, "_control", failed_remove)
        with pytest.raises(SandboxError, match="Cannot stop"):
            pool._remove(tmp_path)
        with pytest.raises(SandboxError, match="Cannot stop"):
            pool.run(["python"], workspace_root=tmp_path)
    assert len(executions) == 1
    pool.run(["python"], workspace_root=tmp_path)
    assert len(executions) == 2
    assert len([c for c in controls if c[0] == "run"]) == 2


def test_launch_failure_is_cleaned_up(tmp_path, fake_pool, monkeypatch):
    pool, controls, executions = fake_pool
    original = pool._control

    def fail_launch(args, **kwargs):
        if args[0] == "run":
            raise SandboxError("start timeout")
        return original(args, **kwargs)

    monkeypatch.setattr(pool, "_control", fail_launch)
    with pytest.raises(SandboxError, match="start timeout"):
        pool.run(["python"], workspace_root=tmp_path)
    assert not pool._containers and not executions
    assert any(c[0] == "rm" for c in controls)


def test_missing_engine_never_falls_back_to_host(tmp_path, fake_pool, monkeypatch):
    pool, _, executions = fake_pool
    monkeypatch.setattr(pool, "available", lambda: False)
    with pytest.raises(SandboxError, match="No host fallback"):
        pool.run(["python"], workspace_root=tmp_path)
    assert not executions
    for value in ("subprocess", "seatbelt"):
        with pytest.raises(ConfigError):
            Settings.from_env({"AGENTEVO_SANDBOX": value})


def test_agents_execute_concurrently_but_one_workspace_is_serial(tmp_path, fake_pool, monkeypatch):
    pool, _, _ = fake_pool
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(); b.mkdir()
    rendezvous = threading.Barrier(2)

    def overlap(argv, **kwargs):
        rendezvous.wait(timeout=5)
        return 0, b"", b"", 0.01, False

    monkeypatch.setattr(module, "_run_with_timeout", overlap)
    with ThreadPoolExecutor(2) as workers:
        results = [workers.submit(pool.run, ["python"], workspace_root=root) for root in (a, b)]
        assert all(f.result(timeout=10).ok for f in results)

    active = 0
    maximum = 0
    guard = threading.Lock()

    def serial(argv, **kwargs):
        nonlocal active, maximum
        with guard:
            active += 1
            maximum = max(maximum, active)
        time.sleep(0.05)
        with guard:
            active -= 1
        return 0, b"", b"", 0.05, False

    monkeypatch.setattr(module, "_run_with_timeout", serial)
    with ThreadPoolExecutor(2) as workers:
        results = [workers.submit(pool.run, ["python"], workspace_root=a) for _ in range(2)]
        assert all(f.result(timeout=10).ok for f in results)
    assert maximum == 1


def test_python_path_and_environment_do_not_leak_host_paths(tmp_path, fake_pool, monkeypatch):
    pool, controls, executions = fake_pool
    monkeypatch.setenv("DEEPSEEK_API_KEY", "not-for-container")
    monkeypatch.setenv("DOCKER_CONTEXT", "desktop-linux")
    ws = Workspace("a", tmp_path / "with spaces")
    ws.write("nested/run.py", "print(42)")
    ctx = ToolContext(agent_name="a", workspace=ws, sandbox=pool)
    assert RunPythonTool().run({"path": str(Path("nested") / "run.py")}, ctx).ok
    assert executions[0][0][-2:] == ["/usr/local/bin/python", "nested/run.py"]
    assert executions[0][1]["env"]["DOCKER_CONTEXT"] == "desktop-linux"
    assert "DEEPSEEK_API_KEY" not in executions[0][1]["env"]
    assert all("DOCKER_CONTEXT" not in str(c) for c in controls)


def test_coordination_works_without_engine_and_close_preserves_messages(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("coordination must not call Docker")

    monkeypatch.setattr(DockerSandbox, "_control", forbidden)
    with build_scenario(tmp_path / "scenario") as scenario:
        assert isinstance(scenario.sandbox, DockerSandbox)
        scenario.team.send("researcher", "writer", "private update")
        assert scenario.team.inbox("writer")[0].content == "private update"
        assert not scenario.sandbox._containers
    assert scenario.team.inbox("writer")[0].content == "private update"


def test_host_timeout_stops_child_process_and_calls_cleanup(tmp_path):
    marker = tmp_path / "survived.txt"
    child = f"import time; time.sleep(2); open({str(marker)!r}, 'w').write('bad')"
    parent = f"import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',{child!r}]); time.sleep(20)"
    called = []
    result = _run_with_timeout(
        [sys.executable, "-c", parent], cwd=tmp_path,
        env=_scrub_env(None, home=tmp_path), timeout=0.5,
        on_timeout=lambda: called.append(True),
    )
    assert result[-1] and called == [True]
    time.sleep(2)
    assert not marker.exists()


def test_real_reuse_git_and_sibling_isolation(tmp_path, docker_runtime):
    a, b = tmp_path / "agent a", tmp_path / "agent b"
    a.mkdir(); b.mkdir()
    (b / "secret.txt").write_text("private-b")
    first = docker_runtime.run(
        ["sh", "-c", "echo reused > /tmp/cache; git init -q; git config user.name Agent; git config user.email agent@example.test; echo ok > a.txt; git add a.txt; git commit -qm test"],
        workspace_root=a,
    )
    assert first.ok, first.combined
    same = docker_runtime.run(["cat", "/tmp/cache"], workspace_root=a)
    assert same.ok and same.stdout.strip() == "reused"
    other = docker_runtime.run(["cat", "/tmp/cache"], workspace_root=b)
    assert not other.ok
    escaped = docker_runtime.run(["cat", "../agent b/secret.txt"], workspace_root=a)
    assert not escaped.ok and "private-b" not in escaped.stdout
