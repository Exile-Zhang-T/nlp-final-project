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

from .log import LEVELS
from .llm import (
    DEFAULT_DEEPSEEK_BASE_URL,
    DEFAULT_DEEPSEEK_LEAD_MODEL,
    DEFAULT_DEEPSEEK_MODEL,
    DEFAULT_HKGAI_BASE_URL,
    DEFAULT_HKGAI_MODEL,
    resolve_deepseek_api_key,
    resolve_hkgai_api_key,
)

TRUTHY = frozenset({"1", "true", "yes", "on"})
FALSY = frozenset({"", "0", "false", "no", "off"})

#: Kept in step with :func:`agentevo.sandbox.choose_sandbox`, and with the
#: harness's ``--sandbox`` choices. A configuration layer that accepts a value
#: the runtime rejects is worse than one that accepts nothing.
SANDBOX_BACKENDS = ("docker", "auto", "guarded")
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


def _level(env: Mapping[str, str]) -> str:
    """Validate the log level here, not at the point it is first used.

    ``log.configure`` already refuses an unknown level, but it is called from
    inside the command that is trying to start -- so the refusal arrived as a
    traceback with exit code 1, not as the documented "configuration is
    unreadable" code 3. A setting that is *present and wrong* belongs to the
    configuration layer, which is the only place that can report it in the
    vocabulary the exit codes are written in.
    """
    raw = env.get("AGENTEVO_LOG_LEVEL", "warning").strip().lower() or "warning"
    if raw not in LEVELS:
        raise ConfigError(
            f"AGENTEVO_LOG_LEVEL={raw!r} is not one of {sorted(LEVELS)}"
        )
    return raw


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

    sandbox: str = "docker"
    """Docker Linux containers on both macOS and Windows."""

    max_parallel: int = DEFAULT_MAX_PARALLEL
    """Widest scheduler the orchestrator may use when parallelism is asked for."""

    deepseek_api_key: str = field(default="", repr=False)
    """Held so it is read once. Never rendered; see :meth:`describe`."""
    deepseek_base_url: str = DEFAULT_DEEPSEEK_BASE_URL
    deepseek_model: str = DEFAULT_DEEPSEEK_MODEL
    deepseek_lead_model: str = DEFAULT_DEEPSEEK_LEAD_MODEL
    hkgai_api_key: str = field(default="", repr=False)
    hkgai_base_url: str = DEFAULT_HKGAI_BASE_URL
    hkgai_model: str = DEFAULT_HKGAI_MODEL

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env
        root = env.get("AGENTEVO_ROOT", "").strip()
        sandbox = env.get("AGENTEVO_SANDBOX", "docker").strip() or "docker"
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
            log_level=_level(env),
            log_path=env.get("AGENTEVO_LOG_FILE", "").strip(),
            sandbox=sandbox,
            max_parallel=_positive_int(
                env, "AGENTEVO_MAX_PARALLEL", default=DEFAULT_MAX_PARALLEL
            ),
            deepseek_api_key=resolve_deepseek_api_key(env),
            deepseek_base_url=(
                env.get("DEEPSEEK_BASE_URL", "").strip()
                or DEFAULT_DEEPSEEK_BASE_URL
            ),
            deepseek_model=(
                env.get("DEEPSEEK_MODEL", "").strip()
                or DEFAULT_DEEPSEEK_MODEL
            ),
            deepseek_lead_model=(
                env.get("DEEPSEEK_LEAD_MODEL", "").strip()
                or DEFAULT_DEEPSEEK_LEAD_MODEL
            ),
            hkgai_api_key=resolve_hkgai_api_key(env),
            hkgai_base_url=env.get("HKGAI_BASE_URL", "").strip() or DEFAULT_HKGAI_BASE_URL,
            hkgai_model=env.get("HKGAI_MODEL", "").strip() or DEFAULT_HKGAI_MODEL,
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
            "deepseek_base_url": self.deepseek_base_url,
            "deepseek_model": self.deepseek_model,
            "deepseek_lead_model": self.deepseek_lead_model,
            "hkgai_api_key": "set" if self.hkgai_api_key else "not set",
            "hkgai_base_url": self.hkgai_base_url,
            "hkgai_model": self.hkgai_model,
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
