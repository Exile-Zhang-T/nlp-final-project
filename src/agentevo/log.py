"""Structured logs, so a run can be explained after it happened.

Until now the only way to find out what a run did was to read the memory and
team JSONL files afterwards and reconstruct it. Those are the *record*; they
are deliberately not a log, because every field in them exists to be replayed
rather than to be watched. Diagnosing a slow or failing run meant reading the
code and guessing which store would have noticed.

What this adds is one line per event, as JSON, with a level and a fixed set of
fields, written to standard error or to ``AGENTEVO_LOG_FILE``. It is *not* in
the default path of anything: the level starts at ``warning``, so an
unconfigured process writes nothing except problems. Observability that
changes behaviour when it is switched on is not observability.

Format is JSON rather than prose because the reader is a machine first -- a
sentence is still available via the ``message`` field for a human.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import IO, Any

LEVELS = {"debug": 10, "info": 20, "warning": 30, "error": 40, "critical": 50}


class UnknownLevel(ValueError):
    """A level name was misspelled. Loud, because silence hides problems."""


@dataclass
class Logger:
    """Writes one JSON object per event."""

    name: str
    level: int = LEVELS["warning"]
    stream: IO[str] | None = None
    path: Path | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def enabled(self, level: str) -> bool:
        return LEVELS[level] >= self.level

    def log(self, level: str, event: str, **fields: Any) -> None:
        if not self.enabled(level):
            return
        payload = {
            "at": datetime.now(timezone.utc).isoformat(),
            "level": level,
            "logger": self.name,
            "event": event,
            **fields,
        }
        line = json.dumps(payload, ensure_ascii=False, default=str)
        # One write per line, under a lock: two threads interleaving inside a
        # JSON object produce a log nobody can parse, which is worse than no
        # log because it looks like one.
        with self._lock:
            if self.path is not None:
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
            else:
                stream = self.stream if self.stream is not None else sys.stderr
                stream.write(line + "\n")

    def debug(self, event: str, **fields: Any) -> None:
        self.log("debug", event, **fields)

    def info(self, event: str, **fields: Any) -> None:
        self.log("info", event, **fields)

    def warning(self, event: str, **fields: Any) -> None:
        self.log("warning", event, **fields)

    def error(self, event: str, **fields: Any) -> None:
        self.log("error", event, **fields)


_LOGGERS: dict[str, Logger] = {}
_CONFIG_LOCK = threading.Lock()

#: The configuration in force, kept so a logger created *after* ``configure``
#: is not silently back to the defaults. Only updating the loggers that already
#: exist was a real bug: it made the outcome depend on import order, so the same
#: ``configure`` call worked in one process and not another.
_LEVEL = LEVELS["warning"]
_PATH: Path | None = None
_STREAM: IO[str] | None = None


def configure(
    *,
    level: str | None = None,
    path: str | os.PathLike[str] | None = None,
    stream: IO[str] | None = None,
) -> None:
    """Point every existing logger at a new level and destination.

    Only the destination and level change -- the ``Logger`` objects are shared
    with callers that already hold one, so a module that captured its logger at
    import time still follows the later configuration. Replacing the objects
    instead would leave those callers writing to nowhere.
    """
    resolved: int | None = None
    if level is not None:
        name = level.strip().lower()
        if name not in LEVELS:
            raise UnknownLevel(
                f"unknown log level {level!r}; use one of {sorted(LEVELS)}"
            )
        resolved = LEVELS[name]
    target = Path(path).expanduser() if path else None
    if target is not None:
        target.parent.mkdir(parents=True, exist_ok=True)
    with _CONFIG_LOCK:
        global _LEVEL, _PATH, _STREAM
        if resolved is not None:
            _LEVEL = resolved
        _PATH = target
        _STREAM = stream
        for logger in _LOGGERS.values():
            logger.level = _LEVEL
            logger.path = _PATH
            logger.stream = _STREAM


def get_logger(name: str) -> Logger:
    """The logger for one component, created once and shared afterwards."""
    with _CONFIG_LOCK:
        logger = _LOGGERS.get(name)
        if logger is None:
            logger = Logger(name=name, level=_LEVEL, path=_PATH, stream=_STREAM)
            _LOGGERS[name] = logger
        return logger


def configure_from_settings(settings) -> None:
    """Apply the log settings a process was started with.

    Takes the settings object by duck typing rather than importing it, so the
    logging layer has no dependency on the configuration layer -- a logger that
    cannot be constructed without a Settings is a logger that cannot be used in
    the one place it is most useful, which is a process that failed to read its
    settings.
    """
    configure(
        level=getattr(settings, "log_level", None),
        path=getattr(settings, "log_path", "") or None,
    )


def reset() -> None:
    """Forget every configured logger. For tests, and for a fresh process."""
    global _LEVEL, _PATH, _STREAM
    with _CONFIG_LOCK:
        _LOGGERS.clear()
        _LEVEL = LEVELS["warning"]
        _PATH = None
        _STREAM = None


__all__ = [
    "LEVELS",
    "Logger",
    "UnknownLevel",
    "configure",
    "configure_from_settings",
    "get_logger",
    "reset",
]
