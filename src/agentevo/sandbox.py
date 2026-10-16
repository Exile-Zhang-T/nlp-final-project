"""Execution isolation for agent-issued commands.

`workspace.py` guards *paths*; this module guards *processes*. They answer
different questions:

* Workspace: "may this agent touch this file?"
* Sandbox:   "how is the command that agent asked for actually run?"

Two backends ship here, and the interface is deliberately narrow so a third
can be added later without touching callers.

``SubprocessSandbox``
    Runs the command on the host with the working directory pinned inside the
    agent's workspace, a scrubbed environment, a wall-clock timeout, and output
    caps. This is **confinement by convention**: it stops an agent from
    wandering the filesystem by accident, and it stops accidental secret
    leakage through inherited variables. It is *not* a security boundary --
    a determined command can still read anything the user can read.

``SeatbeltSandbox``
    Wraps the command in ``sandbox-exec`` with a profile that hides the
    directories the agent has no business reading -- the repository itself and
    the user's home -- while re-allowing the agent's own workspace. This is a
    **kernel-enforced denial**, so a shell cannot walk around it the way it
    walks around a path guard. It is a blacklist, not a whitelist: everything
    not named in the profile stays reachable. It exists because the subprocess
    backend demonstrably leaked the answer key (see the note below), and
    because the container is not always running.

``DockerSandbox``
    Runs the command inside a container with only the agent's workspace bind
    mounted, no network by default, a read-only root filesystem, and CPU,
    memory and PID limits. This **is** a real boundary, at the cost of needing
    a container runtime and paying container start-up latency.

.. warning::

   ``SubprocessSandbox`` is not a security boundary, and that is not a
   hypothetical. In the round-4 real-model evaluation an agent ran
   ``git rev-parse --show-toplevel``, read ``src/agentevo/tasks.py`` -- which
   contains the acceptance criteria for the task it was failing -- and also
   read artefacts left by earlier runs. The path guard in ``workspace.py``
   protects the file tools; it does not protect a shell. Use ``seatbelt`` or
   ``docker`` for anything whose numbers will be quoted.
"""

from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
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
    {"PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TERM", "PYTHONHASHSEED"}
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
    see :meth:`DockerSandbox._kill_container`.
    """
    started = time.monotonic()
    process = subprocess.Popen(  # noqa: S603 - argv is validated by the caller
        list(argv),
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        start_new_session=True,  # own process group, so we can kill children too
    )
    timed_out = False
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):  # pragma: no cover
            process.kill()
        if on_timeout is not None:
            on_timeout()
        stdout, stderr = process.communicate()
    return process.returncode, stdout, stderr, time.monotonic() - started, timed_out


# ---------------------------------------------------------------------------
# backend 1: subprocess on the host
# ---------------------------------------------------------------------------
@dataclass
class SubprocessSandbox:
    """Confinement by convention: pinned cwd, scrubbed env, hard timeout."""

    name: str = "subprocess"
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
    ) -> ExecResult:
        if not argv:
            raise SandboxError("empty argv")
        root = _require_workspace_root(workspace_root)
        timeout = _clamp_timeout(timeout)

        program = Path(argv[0]).name
        if self.executable_allowlist and program not in self.executable_allowlist:
            raise SandboxError(
                f"{program!r} is not on this sandbox's executable allowlist: "
                f"{sorted(self.executable_allowlist)}"
            )

        exit_code, out, err, duration, timed_out = _run_with_timeout(
            argv, cwd=root, env=_scrub_env(env, home=root), timeout=timeout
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
            full, cwd=root, env=_scrub_env(env, home=root), timeout=timeout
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
DEFAULT_DOCKER_IMAGE = "python:3.12-alpine"


@dataclass
class DockerSandbox:
    """A real boundary: workspace-only mount, no network, resource caps."""

    image: str = DEFAULT_DOCKER_IMAGE
    name: str = "docker"
    network_enabled: bool = False
    memory_limit: str = "256m"
    cpu_limit: str = "1.0"
    pids_limit: int = 128
    read_only_root: bool = True
    #: Seconds added to the caller's timeout before the *client* is killed, to
    #: leave room for container start-up. Exposed so the timeout behaviour can
    #: be tested without waiting twenty seconds for it.
    startup_grace_sec: float = 20.0

    def available(self) -> bool:
        return shutil.which("docker") is not None and self._daemon_reachable()

    def image_present(self) -> bool:
        if shutil.which("docker") is None:
            return False
        probe = subprocess.run(  # noqa: S603
            ["docker", "image", "inspect", self.image],
            capture_output=True,
        )
        return probe.returncode == 0

    def _daemon_reachable(self) -> bool:
        try:
            probe = subprocess.run(  # noqa: S603
                ["docker", "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):  # pragma: no cover - env dependent
            return False
        return probe.returncode == 0

    def build_argv(
        self,
        argv: Sequence[str],
        *,
        workspace_root: Path,
        env: dict[str, str] | None = None,
        name: str | None = None,
    ) -> list[str]:
        """Assemble the ``docker run`` invocation. Pure, so it is testable.

        ``name`` is supplied by :meth:`run` so a timed-out container can be
        stopped by name; it is left out when not asked for, keeping this
        function deterministic for the argv tests.
        """
        root = _require_workspace_root(workspace_root)
        command = ["docker", "run", "--rm"]
        if name is not None:
            command += ["--name", name]
        command += [
            "--interactive",
            "--network",
            "bridge" if self.network_enabled else "none",
            "--memory",
            self.memory_limit,
            "--cpus",
            self.cpu_limit,
            "--pids-limit",
            str(self.pids_limit),
            "--workdir",
            "/workspace",
            "--volume",
            f"{root}:/workspace",
            "--tmpfs",
            "/tmp:rw,size=64m",
        ]
        if self.read_only_root:
            command += ["--read-only"]
        command += ["--env", "HOME=/workspace"]
        for key, value in (env or {}).items():
            command += ["--env", f"{key}={value}"]
        command += [self.image, *[str(part) for part in argv]]
        return command

    def run(
        self,
        argv: Sequence[str],
        *,
        workspace_root: Path,
        timeout: float = DEFAULT_TIMEOUT_SEC,
        env: dict[str, str] | None = None,
    ) -> ExecResult:
        if not argv:
            raise SandboxError("empty argv")
        if not self.available():
            raise SandboxError("docker is not available on this host")
        if not self.image_present():
            raise SandboxError(
                f"image {self.image!r} is not present; pull it before using the "
                f"container backend"
            )

        # A name is what makes the timeout enforceable: the process we start is
        # the docker *client*, so killing it does not stop the container.
        name = f"agentevo-{uuid.uuid4().hex[:12]}"
        full = self.build_argv(
            argv, workspace_root=workspace_root, env=env, name=name
        )
        # The container is given a generous timeout; the inner command's own
        # timeout is the caller's business for now.
        exit_code, out, err, duration, timed_out = _run_with_timeout(
            full,
            cwd=_require_workspace_root(workspace_root),
            env=_scrub_env(None, home=_require_workspace_root(workspace_root)),
            timeout=_clamp_timeout(timeout) + self.startup_grace_sec,
            on_timeout=lambda: self._kill_container(name),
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

    def _kill_container(self, name: str) -> None:
        """Stop the container that a timed-out ``docker run`` left behind.

        ``_run_with_timeout`` kills the process group of the command it started,
        and what it starts here is the docker *client*. Sending it SIGKILL
        detaches the client; the container keeps running until its own command
        finishes. Measured: after a call reported ``timed_out=True`` the
        container was still up, and the file it was about to write appeared in
        the mounted workspace 35 seconds later -- so the harness reported a
        command dead while it was still mutating the workspace underneath the
        next agent step.
        """
        for action in (["docker", "kill", name], ["docker", "rm", "--force", name]):
            try:
                subprocess.run(  # noqa: S603
                    action, capture_output=True, timeout=20
                )
            except (OSError, subprocess.TimeoutExpired):  # pragma: no cover - env
                continue


# ---------------------------------------------------------------------------
# selection
# ---------------------------------------------------------------------------
def choose_sandbox(prefer: str = "auto") -> Sandbox:
    """Pick a backend.

    ``auto`` takes the strongest backend that is ready: the container when the
    runtime and image are both present, then the Seatbelt profile when the host
    offers one, and only then the convention-only subprocess backend. Callers
    that care about the guarantee should name a backend explicitly and handle
    the error rather than rely on the ordering.
    """
    if prefer == "docker":
        return DockerSandbox()
    if prefer == "subprocess":
        return SubprocessSandbox()
    if prefer == "seatbelt":
        return SeatbeltSandbox()
    if prefer == "guarded":
        # The default for anything that runs real work: take the kernel-enforced
        # blacklist when the host offers one, and fall back to the convention
        # backend rather than refuse to start. Named separately from "auto"
        # because "auto" prefers the container, and a container per command is
        # too slow for the evaluation harness.
        seatbelt = SeatbeltSandbox()
        return seatbelt if seatbelt.available() else SubprocessSandbox()
    if prefer != "auto":
        raise SandboxError(f"unknown sandbox preference: {prefer!r}")

    docker = DockerSandbox()
    if docker.available() and docker.image_present():
        return docker
    seatbelt = SeatbeltSandbox()
    if seatbelt.available():
        return seatbelt
    return SubprocessSandbox()


def describe_backends() -> list[dict]:
    """A small inventory, used by the report and the diagnostics command."""
    docker = DockerSandbox()
    seatbelt = SeatbeltSandbox()
    return [
        {
            "name": "subprocess",
            "available": True,
            "isolation": "convention only (cwd + scrubbed env + timeout) -- no "
            "filesystem boundary; an agent can read the repository and its own "
            "answer key",
        },
        {
            "name": "seatbelt",
            "available": seatbelt.available(),
            "isolation": "kernel-enforced path blacklist (sandbox-exec); hides "
            "the home tree, re-allows the workspace",
        },
        {
            "name": "docker",
            "available": docker.available(),
            "image_present": docker.image_present(),
            "image": docker.image,
            "isolation": "container (mount, no network, resource caps)",
        },
    ]


def quote(argv: Iterable[str]) -> str:
    """Render an argv for a log line."""
    return " ".join(shlex.quote(str(part)) for part in argv)
