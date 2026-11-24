"""Docker execution boundary shared by macOS and Windows.

Only the requested workspace is mounted. Coordination, memory, approval and
LLM calls stay on the host. Legacy host backends remain for trusted unit tests
but cannot be selected by application configuration.
"""

from __future__ import annotations

import atexit
import os
import shlex
import signal
import subprocess
import sys
import time
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Protocol, Sequence

from .errors import SandboxError

DEFAULT_TIMEOUT_SEC = 30.0
MAX_TIMEOUT_SEC = 300.0
MAX_OUTPUT_BYTES = 64 * 1024

#: Variables a child process may inherit. Everything else is dropped, so a
#: stray DEEPSEEK_API_KEY or cloud credential in the parent shell never reaches
#: code the model wrote.
ENV_ALLOWLIST: frozenset[str] = frozenset(
    {"PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TERM", "PYTHONHASHSEED",
     "SystemRoot", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP"}
)


@dataclass(frozen=True)
class ExecResult:
    """What happened when a command ran."""

    ok: bool
    exit_code: int
    stdout: str
    stderr: str
    duration_sec: float
    backend: str
    timed_out: bool = False
    truncated: bool = False
    argv: tuple[str, ...] = ()

    @property
    def combined(self) -> str:
        parts = [self.stdout]
        if self.stderr:
            parts.append(f"[stderr]\n{self.stderr}")
        if self.timed_out:
            parts.append(f"[killed after {self.duration_sec:.1f}s: timeout]")
        return "\n".join(part for part in parts if part)


class Sandbox(Protocol):
    """Runs a command for one agent."""

    name: str

    def available(self) -> bool:  # pragma: no cover - trivial
        ...

    def run(  # pragma: no cover - protocol
        self,
        argv: Sequence[str],
        *,
        workspace_root: Path,
        timeout: float = DEFAULT_TIMEOUT_SEC,
        env: dict[str, str] | None = None,
        cwd: str = ".",
    ) -> ExecResult:
        ...


# ---------------------------------------------------------------------------
# shared helpers
# ---------------------------------------------------------------------------
def _clamp_timeout(timeout: float) -> float:
    if timeout <= 0:
        raise SandboxError("timeout must be positive")
    return min(float(timeout), MAX_TIMEOUT_SEC)


def _require_workspace_root(root: Path) -> Path:
    resolved = Path(root).expanduser().resolve()
    if not resolved.is_dir():
        raise SandboxError(f"workspace root is not a directory: {resolved}")
    return resolved


def _working_directory(root: Path, cwd: str) -> Path:
    if Path(cwd).is_absolute() or Path(cwd).drive:
        raise SandboxError("cwd must be workspace-relative")
    directory = (root / cwd).resolve()
    if not directory.is_relative_to(root) or not directory.is_dir():
        raise SandboxError("cwd must be a directory inside the workspace")
    return directory


def _scrub_env(extra: dict[str, str] | None, *, home: Path) -> dict[str, str]:
    env = {key: os.environ[key] for key in ENV_ALLOWLIST if key in os.environ}
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    # Point HOME at the agent's own workspace so tools that cache into $HOME
    # (pip, npm, git) write inside the sandbox rather than the real home.
    env["HOME"] = str(home)
    if extra:
        env.update({str(k): str(v) for k, v in extra.items()})
    return env


def _decode(raw: bytes, limit: int = MAX_OUTPUT_BYTES) -> tuple[str, bool]:
    truncated = len(raw) > limit
    return raw[:limit].decode("utf-8", errors="replace"), truncated


def _run_with_timeout(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout: float,
    on_timeout: Callable[[], None] | None = None,
) -> tuple[int, bytes, bytes, float, bool]:
    """Run ``argv``, killing the whole process group if it overruns.

    ``on_timeout`` runs after the process group is killed. It exists for
    backends whose real work happens *behind* the process that was started:
    see :meth:`DockerSandbox._remove`.
    """
    started = time.monotonic()
    process = subprocess.Popen(  # noqa: S603 - argv is validated by the caller
        list(argv),
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        start_new_session=os.name != "nt",
    )
    timed_out = False
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            if os.name == "nt":
                # Kill the client tree; Docker work is stopped separately by
                # on_timeout because it is owned by the daemon, not this PID.
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                        capture_output=True, timeout=10,
                    )
                finally:
                    if process.poll() is None:
                        process.kill()
            else:
                try:
                    os.killpg(os.getpgid(process.pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass
                except PermissionError:
                    process.kill()
        finally:
            # Cleanup must run even if the host's termination API fails.
            try:
                if on_timeout is not None:
                    on_timeout()
            finally:
                try:
                    stdout, stderr = process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.stdout.close()
                    process.stderr.close()
                    process.wait(timeout=5)
                    stdout, stderr = b"", b"client pipes did not close after timeout"
    return process.returncode, stdout, stderr, time.monotonic() - started, timed_out


# ---------------------------------------------------------------------------
# backend 1: subprocess on the host
# ---------------------------------------------------------------------------
@dataclass
class SubprocessSandbox:
    """Legacy trusted-test helper; never selected by application configuration."""

    name: str = "subprocess"
    python_executable: str = sys.executable
    executable_allowlist: frozenset[str] = field(
        default_factory=lambda: frozenset(
            {
                "python",
                "python3",
                # Requirement 2.3 names version control explicitly, so git has
                # to be runnable through the sandbox rather than beside it.
                "git",
                "pytest",
                "bash",
                "sh",
                "ls",
                "cat",
                "wc",
                "head",
                "tail",
            }
        )
    )

    def available(self) -> bool:
        return True

    def run(
        self,
        argv: Sequence[str],
        *,
        workspace_root: Path,
        timeout: float = DEFAULT_TIMEOUT_SEC,
        env: dict[str, str] | None = None,
        cwd: str = ".",
    ) -> ExecResult:
        if not argv:
            raise SandboxError("empty argv")
        root = _require_workspace_root(workspace_root)
        timeout = _clamp_timeout(timeout)

        program = Path(argv[0]).stem if os.name == "nt" else Path(argv[0]).name
        if self.executable_allowlist and program not in self.executable_allowlist:
            raise SandboxError(
                f"{program!r} is not on this sandbox's executable allowlist: "
                f"{sorted(self.executable_allowlist)}"
            )

        exit_code, out, err, duration, timed_out = _run_with_timeout(
            argv, cwd=_working_directory(root, cwd), env=_scrub_env(env, home=root), timeout=timeout
        )
        stdout, cut_a = _decode(out)
        stderr, cut_b = _decode(err)
        return ExecResult(
            ok=(exit_code == 0 and not timed_out),
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            duration_sec=duration,
            backend=self.name,
            timed_out=timed_out,
            truncated=cut_a or cut_b,
            argv=tuple(str(part) for part in argv),
        )


# ---------------------------------------------------------------------------
# backend 2: a kernel-enforced path blacklist (macOS)
# ---------------------------------------------------------------------------
SEATBELT_EXECUTABLE = "/usr/bin/sandbox-exec"


def _seatbelt_quote(path: Path) -> str:
    """Escape a path for a sandbox profile string literal."""
    text = str(path).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


@dataclass
class SeatbeltSandbox:
    """macOS ``sandbox-exec``: the shell can no longer read around the guard.

    The profile is a *blacklist* applied after ``(allow default)``: every
    directory in ``deny_roots`` is made unreadable and unwritable, then the
    agent's own workspace is re-allowed on top. Order matters -- in a Seatbelt
    profile the last matching rule wins -- so re-allowing the workspace after
    denying the tree that contains it is what makes this usable.

    A blacklist is weaker than a container: anything not named stays reachable.
    It is, however, strong enough to block the escape that actually happened
    (reading the repository and other runs' artefacts), it needs no runtime,
    and it costs one extra process instead of one extra container.
    """

    name: str = "seatbelt"
    #: Directories to hide. The defaults are the two trees that matter in
    #: practice: the user's home (where the repository and its scratch space
    #: normally live) and the working directory the scenario was launched from.
    #: Both are denied whether or not the workspace happens to sit inside them;
    #: the workspace is re-allowed on top, so the rules compose.
    deny_roots: tuple[Path, ...] = field(
        default_factory=lambda: (Path.home(), Path.cwd())
    )
    executable_allowlist: frozenset[str] = field(
        default_factory=lambda: SubprocessSandbox().executable_allowlist
    )

    def available(self) -> bool:
        return sys.platform == "darwin" and Path(SEATBELT_EXECUTABLE).exists()

    def profile(self, workspace_root: Path) -> str:
        root = _require_workspace_root(workspace_root)
        rules = ["(version 1)", "(allow default)"]
        for denied in self.deny_roots:
            # Resolve before comparing: on macOS a temp dir is reported as
            # /var/... but resolves to /private/var/..., and a string compare
            # would silently skip the rule and leave the tree readable.
            resolved = Path(denied).expanduser().resolve()
            if not resolved.exists() or resolved == root or resolved == Path(resolved.anchor):
                # Never emit a rule for "/" -- that silently turns this
                # blacklist into a whitelist and breaks the interpreter.
                continue
            # Emit the rule whether or not the workspace sits inside this tree.
            # Emitting it only when the workspace was *under* the denied root
            # was a silent hole, not an optimisation: for a workspace in a temp
            # directory -- the demo, every pytest run -- neither default root is
            # an ancestor, so the profile contained no `deny` rule at all and
            # the "kernel-enforced blacklist" was empty. The workspace re-allow
            # below is additive, so denying an ancestor costs nothing even when
            # the workspace lives elsewhere.
            rules.append(
                f"(deny file-read* file-write* (subpath {_seatbelt_quote(resolved)}))"
            )
        rules.append(
            f"(allow file-read* file-write* (subpath {_seatbelt_quote(root)}))"
        )
        return "\n".join(rules)

    def build_argv(
        self, argv: Sequence[str], *, workspace_root: Path
    ) -> list[str]:
        return [
            SEATBELT_EXECUTABLE,
            "-p",
            self.profile(workspace_root),
            *[str(part) for part in argv],
        ]

    def run(
        self,
        argv: Sequence[str],
        *,
        workspace_root: Path,
        timeout: float = DEFAULT_TIMEOUT_SEC,
        env: dict[str, str] | None = None,
        cwd: str = ".",
    ) -> ExecResult:
        if not argv:
            raise SandboxError("empty argv")
        if not self.available():
            raise SandboxError("sandbox-exec is not available on this host")
        root = _require_workspace_root(workspace_root)
        timeout = _clamp_timeout(timeout)

        program = Path(argv[0]).name
        if self.executable_allowlist and program not in self.executable_allowlist:
            raise SandboxError(
                f"{program!r} is not on this sandbox's executable allowlist: "
                f"{sorted(self.executable_allowlist)}"
            )

        full = self.build_argv(argv, workspace_root=root)
        exit_code, out, err, duration, timed_out = _run_with_timeout(
            full, cwd=_working_directory(root, cwd), env=_scrub_env(env, home=root), timeout=timeout
        )
        stdout, cut_a = _decode(out)
        stderr, cut_b = _decode(err)
        return ExecResult(
            ok=(exit_code == 0 and not timed_out),
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            duration_sec=duration,
            backend=self.name,
            timed_out=timed_out,
            truncated=cut_a or cut_b,
            argv=tuple(str(part) for part in argv),
        )


# ---------------------------------------------------------------------------
# backend 3: a container
# ---------------------------------------------------------------------------
DEFAULT_DOCKER_IMAGE = "agentevo-sandbox:latest"


def _docker_env() -> dict[str, str]:
    """Preserve Docker Desktop context discovery, without forwarding it inside."""
    keys = ENV_ALLOWLIST | {
        "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "DOCKER_HOST",
        "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH",
    }
    return {key: value for key, value in os.environ.items() if key in keys}


@dataclass
class DockerSandbox:
    """One reusable Linux container per resolved workspace, owned by this pool.

    Calls to the same workspace are serialised; different agents run in
    parallel. A timeout destroys the whole container (including detached child
    processes), preserving only workspace files. close() releases all owned
    containers and waits for in-flight calls. Use a context manager or close
    explicitly; atexit is a best-effort fallback for ordinary interpreter exit.
    """

    image: str = DEFAULT_DOCKER_IMAGE
    name: str = "docker"
    python_executable: str = "/usr/local/bin/python"
    network_enabled: bool = False
    memory_limit: str = "256m"
    cpu_limit: str = "1.0"
    pids_limit: int = 128
    read_only_root: bool = True
    startup_grace_sec: float = 20.0
    _containers: dict[Path, str] = field(default_factory=dict, init=False, repr=False)
    _locks: dict[Path, threading.RLock] = field(default_factory=dict, init=False, repr=False)
    _guard: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)
    _poisoned: set[Path] = field(default_factory=set, init=False, repr=False)
    _closed: bool = field(default=False, init=False, repr=False)
    _registered: bool = field(default=False, init=False, repr=False)

    def _control(self, args: Sequence[str], *, timeout: float = 10) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(
                ["docker", *args], capture_output=True, timeout=timeout,
                env=_docker_env(),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SandboxError(f"Docker control command failed ({args[0]}): {exc}") from exc

    def available(self) -> bool:
        try:
            probe = self._control(["info", "--format", "{{.OSType}}"])
            return probe.returncode == 0 and probe.stdout.strip() == b"linux"
        except SandboxError:
            return False

    def image_present(self) -> bool:
        try:
            return self._control(["image", "inspect", self.image]).returncode == 0
        except SandboxError:
            return False

    def build_argv(
        self, argv: Sequence[str], *, workspace_root: Path,
        env: dict[str, str] | None = None, name: str | None = None,
    ) -> list[str]:
        """Build a persistent container launch. Only this root crosses the boundary."""
        root = _require_workspace_root(workspace_root)
        command = ["docker", "run", "--detach", "--init", "--pull=never"]
        if name is not None:
            command += ["--name", name, "--label", "agentevo.sandbox=true"]
        command += [
            "--network", "bridge" if self.network_enabled else "none",
            "--memory", self.memory_limit, "--cpus", self.cpu_limit,
            "--pids-limit", str(self.pids_limit),
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--workdir", "/workspace",
            "--volume", f"{root}:/workspace",
            "--tmpfs", "/tmp:rw,nosuid,nodev,size=64m",
        ]
        if self.read_only_root:
            command += ["--read-only"]
        command += ["--env", "HOME=/workspace", "--env", "PYTHONDONTWRITEBYTECODE=1"]
        for key, value in (env or {}).items():
            command += ["--env", f"{key}={value}"]
        return [*command, self.image, *map(str, argv)]

    def _lock_for(self, root: Path) -> threading.RLock:
        with self._guard:
            if self._closed:
                raise SandboxError("Docker sandbox is closed")
            return self._locks.setdefault(root, threading.RLock())

    def _remove(self, root: Path) -> None:
        name = self._containers.get(root)
        if name is None:
            return
        # A failed removal must never allow this possibly still-running
        # container to be reused. The next call retries cleanup first.
        self._poisoned.add(root)
        result = self._control(["rm", "--force", name], timeout=20)
        if result.returncode and b"No such container" not in result.stderr:
            raise SandboxError(f"Cannot stop container {name}: {_decode(result.stderr)[0]}")
        del self._containers[root]
        self._poisoned.discard(root)

    def _ensure_container(self, root: Path) -> str:
        if root in self._poisoned:
            self._remove(root)
        if root in self._containers:
            name = self._containers[root]
            probe = self._control(["inspect", "--format", "{{.State.Running}}", name])
            if probe.returncode == 0 and probe.stdout.strip() == b"true":
                return name
            self._remove(root)
        if not self.available():
            raise SandboxError("Docker Linux engine is unavailable; start Docker Desktop. No host fallback is permitted.")
        if not self.image_present():
            raise SandboxError(
                f"Sandbox image {self.image!r} is missing. Build it with: "
                "docker build -t agentevo-sandbox:latest sandbox"
            )
        name = f"agentevo-{uuid.uuid4().hex}"
        self._containers[root] = name
        with self._guard:
            if not self._registered:
                atexit.register(self.close)
                self._registered = True
        command = self.build_argv(
            [self.python_executable, "-c", "import time; time.sleep(10**9)"],
            workspace_root=root, name=name,
        )
        try:
            launch = self._control(command[1:], timeout=max(1, self.startup_grace_sec))
            if launch.returncode:
                raise SandboxError(f"Cannot create sandbox: {_decode(launch.stderr)[0]}")
        except BaseException:
            self._remove(root)
            raise
        return name

    def run(
        self, argv: Sequence[str], *, workspace_root: Path,
        timeout: float = DEFAULT_TIMEOUT_SEC, env: dict[str, str] | None = None,
        cwd: str = ".",
    ) -> ExecResult:
        if not argv:
            raise SandboxError("empty argv")
        timeout = _clamp_timeout(timeout)
        root = _require_workspace_root(workspace_root)
        relative = _working_directory(root, cwd).relative_to(root)
        with self._lock_for(root):
            with self._guard:
                if self._closed:
                    raise SandboxError("Docker sandbox is closed")
            name = self._ensure_container(root)
            workdir = "/workspace" if not relative.parts else "/workspace/" + relative.as_posix()
            command = ["docker", "exec", "--workdir", workdir]
            for key, value in (env or {}).items():
                command += ["--env", f"{key}={value}"]
            # argv is container-native: never use a host interpreter path here.
            command += [name, *map(str, argv)]
            try:
                code, out, err, duration, timed_out = _run_with_timeout(
                    command, cwd=root, env=_docker_env(), timeout=timeout,
                    on_timeout=lambda: self._remove(root),
                )
            except BaseException:
                self._remove(root)
                raise
            stdout, cut_a = _decode(out)
            stderr, cut_b = _decode(err)
            return ExecResult(
                ok=(code == 0 and not timed_out), exit_code=code,
                stdout=stdout, stderr=stderr, duration_sec=duration,
                backend=self.name, timed_out=timed_out, truncated=cut_a or cut_b,
                argv=tuple(map(str, argv)),
            )

    def close(self) -> None:
        with self._guard:
            self._closed = True
            locks = list(self._locks.items())
        errors = []
        for root, lock in locks:
            with lock:
                try:
                    self._remove(root)
                except SandboxError as exc:
                    errors.append(str(exc))
        if errors:
            raise SandboxError("; ".join(errors))
        if self._registered:
            atexit.unregister(self.close)
            self._registered = False

    def __enter__(self) -> "DockerSandbox":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def choose_sandbox(prefer: str = "docker") -> Sandbox:
    """Docker on every host; old automatic preferences are safe aliases."""
    if prefer in {"docker", "auto", "guarded"}:
        return DockerSandbox()
    raise SandboxError(
        f"unsupported sandbox {prefer!r}; use 'docker' (Linux containers on all hosts)"
    )


def describe_backends() -> list[dict]:
    docker = DockerSandbox()
    return [{
        "name": "docker", "available": docker.available(),
        "image_present": docker.image_present(), "image": docker.image,
        "isolation": "one reusable Linux container per workspace; no network by default",
    }]


def quote(argv: Iterable[str]) -> str:
    """Render an argv for a log line."""
    return " ".join(shlex.quote(str(part)) for part in argv)
