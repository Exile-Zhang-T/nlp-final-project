"""Every setting that comes from the environment, in one place.

The settings were previously read wherever they were needed: the store root in
two modules, the model key in a third, three more flags in the browser plugin.
That is survivable while there are six of them and becomes unmanageable the
moment a deployment has to pin them, because "what configuration is this
process actually running with" has no answer.

Two design decisions are deliberate:

**A typo is an error, not a default.** ``AGENTEVO_LIVE_SEARCH=tes`` used to
mean "off" -- and "off" is exactly how a real network check went unrun for
several rounds while the fixture-based tests around it stayed green. A value
that is neither a recognised truth nor a recognised falsehood raises here, so
the failure is at startup and in the message rather than in a missing result.

**Secrets are never rendered.** :meth:`Settings.describe` reports *whether* a
key is set, never what it is. A diagnostics command is exactly the kind of
thing that ends up pasted into a chat.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

TRUTHY = frozenset({"1", "true", "yes", "on"})
FALSY = frozenset({"", "0", "false", "no", "off"})

#: Kept in step with :func:`agentevo.sandbox.choose_sandbox`, and with the
#: harness's ``--sandbox`` choices. A configuration layer that accepts a value
#: the runtime rejects is worse than one that accepts nothing.
SANDBOX_BACKENDS = ("auto", "guarded", "seatbelt", "docker", "subprocess")
DEFAULT_MAX_PARALLEL = 4


class ConfigError(ValueError):
    """A setting is present but unusable. Raised at startup, on purpose."""


def _flag(env: Mapping[str, str], name: str, *, default: bool) -> bool:
    raw = env.get(name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in TRUTHY:
        return True
    if value in FALSY:
        return False
    raise ConfigError(
        f"{name}={raw!r} is not a yes/no value. Use one of "
        f"{sorted(TRUTHY)} or {sorted(FALSY)} -- a typo must not silently "
        "select the default, which is how a live check came to never run."
    )


def _positive_int(env: Mapping[str, str], name: str, *, default: int) -> int:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name}={raw!r} is not an integer") from exc
    if value < 0:
        raise ConfigError(f"{name}={raw!r} must not be negative")
    return value


@dataclass(frozen=True)
class Settings:
    """The configuration one process is running with."""

    root: Path
    """Where the memory and team stores live. ``~/.agentevo`` by default."""

    python: str = ""
    """Interpreter the browser plugin should launch. Empty means "find one"."""

    checkout: str = ""
    """Repository the plugin should run from. Empty means "the installed one"."""

    live_search: bool = False
    """Whether the network-backed search test may run against a real site."""

    debug: bool = False
    """Verbose recall diagnostics in the plugin."""

    log_level: str = "warning"
    log_path: str = ""
    """Where structured logs go. Empty means standard error."""

    sandbox: str = "guarded"
    """Default sandbox backend: ``guarded`` (macOS Seatbelt) or ``docker``."""

    max_parallel: int = DEFAULT_MAX_PARALLEL
    """Widest scheduler the orchestrator may use when parallelism is asked for."""

    deepseek_api_key: str = field(default="", repr=False)
    """Held so it is read once. Never rendered; see :meth:`describe`."""

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env
        root = env.get("AGENTEVO_ROOT", "").strip()
        sandbox = env.get("AGENTEVO_SANDBOX", "guarded").strip() or "guarded"
        if sandbox not in SANDBOX_BACKENDS:
            raise ConfigError(
                f"AGENTEVO_SANDBOX={sandbox!r} is not one of {SANDBOX_BACKENDS}"
            )
        return cls(
            root=Path(root).expanduser() if root else Path.home() / ".agentevo",
            python=env.get("AGENTEVO_PYTHON", "").strip(),
            checkout=env.get("AGENTEVO_ROOT_CHECKOUT", "").strip(),
            live_search=_flag(env, "AGENTEVO_LIVE_SEARCH", default=False),
            debug=_flag(env, "AGENTEVO_DEBUG", default=False),
            log_level=(env.get("AGENTEVO_LOG_LEVEL", "warning").strip().lower()
                       or "warning"),
            log_path=env.get("AGENTEVO_LOG_FILE", "").strip(),
            sandbox=sandbox,
            max_parallel=_positive_int(
                env, "AGENTEVO_MAX_PARALLEL", default=DEFAULT_MAX_PARALLEL
            ),
            deepseek_api_key=env.get("DEEPSEEK_API_KEY", "").strip(),
        )

    def describe(self) -> dict:
        """A printable summary. The API key becomes a boolean, never a value."""
        return {
            "root": str(self.root),
            "python": self.python or "(discovered)",
            "checkout": self.checkout or "(this checkout)",
            "live_search": self.live_search,
            "debug": self.debug,
            "log_level": self.log_level,
            "log_file": self.log_path or "(stderr)",
            "sandbox": self.sandbox,
            "max_parallel": self.max_parallel,
            "deepseek_api_key": "set" if self.deepseek_api_key else "not set",
        }

    def memory_root(self) -> Path:
        """Where the per-agent stores live, the way the bridge finds them."""
        return self.root / "memory"


__all__ = [
    "ConfigError",
    "DEFAULT_MAX_PARALLEL",
    "FALSY",
    "SANDBOX_BACKENDS",
    "Settings",
    "TRUTHY",
]
