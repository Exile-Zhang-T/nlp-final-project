"""Append-only JSONL logs that survive a crash and a bad byte.

Two properties this project needs and did not have:

**Durability.** ``open(path, "a")`` + ``write()`` leaves the line in the OS
page cache. A machine crash loses it, and -- worse for a reader -- a partial
flush can leave a line with no newline, which the next reader then tries to
parse. Appends here write the whole line in one call, flush, and ``fsync``
before returning, so a completed append is on disk.

**Tolerance.** A store that cannot be read is worse than one missing a line.
The previous reader called ``json.loads`` on every line and let it raise, so a
single torn write made the entire store unreadable: measured on this
codebase, a truncated last line, a garbage line, and a half-written team log
each raised ``JSONDecodeError`` and the agent could not start at all.

Corruption is not swallowed here. It is moved to a sidecar ``.corrupt`` file
with its offset and the error, and counted, because "one line was unreadable"
is a fact an operator needs rather than noise to filter.

The reader also only ever consumes **complete lines**: a trailing partial line
is left for the next read. That is what makes tail-following safe when another
process is mid-append.

Every record carries the format version it was written in (see
``schema.py``). The reader upgrades older records on the way in and refuses
records from a newer build instead of guessing at them -- a payload with an
unknown field used to raise ``TypeError`` from inside the read callback, which
put it out of reach of the quarantine below and took the whole store down.
"""

from __future__ import annotations

import json
import os
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

from .schema import (
    SCHEMA_KEY,
    SCHEMA_VERSION,
    UnsupportedSchema,
    declared_version,
    normalize,
    stamp,
)


def corrupt_path(path: Path) -> Path:
    """Where unreadable lines from ``path`` are preserved."""
    return path.with_name(path.name + ".corrupt")


_APPEND_LOCKS: dict[str, threading.RLock] = {}
_APPEND_LOCKS_GUARD = threading.Lock()
"""One lock object per log path, so threads in this process queue up.

Keyed by path and never reclaimed: a store has a handful of logs, and a lock
registry that silently replaces a live lock is worse than a dictionary that
grows by a few entries per test.
"""


def _thread_lock(path: Path) -> threading.RLock:
    key = str(path)
    with _APPEND_LOCKS_GUARD:
        lock = _APPEND_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _APPEND_LOCKS[key] = lock
        return lock


@contextmanager
def _append_exclusive(path: Path) -> Iterator[None]:
    """Serialise one append against every other writer of the same file.

    Two layers, because there are two kinds of writer:

    * **Threads** in this process share the ``RLock`` from :func:`_thread_lock`.
      Reentrant, because repairing a torn tail appends to the sidecar while the
      original lock is held.
    * **Processes** take an ``flock`` on a sidecar. ``O_APPEND`` makes the
      *offset* update atomic, but not the data write -- and a fifth of the
      records in this project's own run logs are larger than 4 KB, which is
      exactly the size where two concurrent appends can interleave into one
      unreadable line.

    The sidecar is deliberately **not** the store-level lock that ``Team``
    holds across its read-modify-write: taking the same file twice from one
    process would deadlock, and the ordering everywhere else is store-lock
    outer, append-lock inner.
    """
    lock_path = path.with_name(path.name + ".append.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _thread_lock(path):
        try:
            import fcntl
        except ImportError:  # pragma: no cover - Windows
            yield
            return
        with lock_path.open("a+") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def append_line(
    path: Path,
    payload: dict,
    *,
    fsync: bool = True,
    sort_keys: bool = True,
    mark_version: bool = True,
) -> int:
    """Append one JSON object as a line; return the bytes written.

    ``fsync`` can be turned off for bulk writes where a lost tail is
    acceptable, but it is on by default: this is a store of record, and the
    cost is one syscall per append rather than per byte.

    ``mark_version`` adds the format envelope. It is off only for the
    ``.corrupt`` sidecar, which is a diagnostic dump rather than a record: it
    is read by a human or by the doctor, never replayed as data.
    """
    body = stamp(payload) if mark_version else payload
    line = json.dumps(body, ensure_ascii=False, sort_keys=sort_keys) + "\n"
    data = line.encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    with _append_exclusive(path):
        # Healing has to be inside the lock: it decides where the record goes.
        heal_torn_tail(path)
        with path.open("ab") as handle:
            handle.write(data)  # one call: the whole line or nothing
            handle.flush()
            if fsync:
                os.fsync(handle.fileno())
    return len(data)


_TAIL_WINDOW = 1 << 16
"""Bytes scanned backwards when looking for the end of the last record.

One record is at most a few KB (``SAMPLE_LIMIT`` caps the artefact copies), so
the window is generous. It exists so that healing a torn tail does not mean
reading the whole file on every append -- which would undo the point of
tailing.
"""


def heal_torn_tail(path: Path) -> int:
    """Move a half-written last line aside before appending after it.

    Without this, appending to a file whose last line is incomplete does not
    repair anything: the new record is concatenated onto the fragment and both
    become one unreadable line. Measured here -- a store with a torn tail
    accepted a new episode and then reported the same number of episodes as
    before, because the new line had been swallowed by the fragment.

    Returns the number of bytes moved aside.
    """
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        return 0
    if size == 0:
        return 0
    with path.open("rb") as handle:
        handle.seek(-1, os.SEEK_END)
        if handle.read(1) == b"\n":
            return 0
        window = min(size, _TAIL_WINDOW)
        handle.seek(size - window)
        tail = handle.read(window)
    cut = tail.rfind(b"\n")
    if cut < 0:
        # No complete line in the window: fall back to the whole file rather
        # than guess. Rare, and correctness beats speed on the repair path.
        with path.open("rb") as handle:
            data = handle.read()
        cut = data.rfind(b"\n")
        fragment = data[cut + 1 :]
        keep = data[: cut + 1] if cut >= 0 else b""
    else:
        fragment = tail[cut + 1 :]
        keep_len = size - window + cut + 1
        with path.open("rb") as handle:
            keep = handle.read(keep_len)
    if not fragment.strip():
        # Whitespace-only tail: nothing worth keeping, just drop it.
        with path.open("wb") as handle:
            handle.write(keep)
        return len(fragment)
    append_line(
        corrupt_path(path),
        {
            "source": path.name,
            "offset": len(keep),
            "error": "partial line: no trailing newline; moved aside before append",
            "raw": fragment.decode("utf-8", errors="replace")[:2000],
        },
        fsync=False,
        sort_keys=False,
        mark_version=False,
    )
    with path.open("wb") as handle:
        handle.write(keep)
    return len(fragment)


@dataclass
class TailReader:
    """Reads a JSONL file from where it last stopped.

    The first read starts at zero, so the same object serves both "load the
    store" and "pick up what other writers appended since", which is what
    keeps the two paths from drifting apart.
    """

    path: Path
    offset: int = 0
    corrupt: int = 0
    """Unreadable lines seen *in the current view of the file*.

    Cleared by :meth:`reset`, because a full reload re-reads every line: leaving
    it to accumulate would report two unreadable lines for a file that contains
    one. The incremental path never re-reads, so it never double-counts.
    """

    unsupported: int = 0
    """Records skipped because they were written by a newer build.

    Counted separately from ``corrupt``: these lines are perfectly well formed,
    and what they mean is that this build is too old for the store. The doctor
    turns that into a non-zero exit rather than letting it look like data loss.
    """

    replaced: bool = False
    """Set when the file is shorter than the offset, i.e. it was rewritten.

    A caller that keeps an in-memory projection cannot patch its way through
    that; it has to rebuild. Reported rather than hidden so the caller can.
    """

    _identity: tuple[int, int] | None = None
    """``(device, inode)`` of the file as last read.

    Size alone cannot notice a replacement: rewriting a log with different
    content of the *same* length leaves the size identical and the offset
    pointing into unrelated bytes. The inode changes whenever a file is
    replaced rather than edited -- which is how ``doctor --repair`` writes, and
    how any careful writer would.
    """

    def read(self, on_line: Callable[[dict], None]) -> int:
        """Apply every complete new line. Returns how many were applied."""
        if not self.path.exists():
            return 0
        stat = self.path.stat()
        size = stat.st_size
        identity = (stat.st_dev, stat.st_ino)
        if self._identity is not None and identity != self._identity:
            # A different file is here now.
            self.offset = 0
            self.replaced = True
        elif size < self.offset:
            # Rewritten or truncated by someone else: start over.
            self.offset = 0
            self.replaced = True
        self._identity = identity
        if size == self.offset:
            return 0

        applied = 0
        position = self.offset
        with self.path.open("rb") as handle:
            handle.seek(position)
            for raw in handle:
                if not raw.endswith(b"\n"):
                    # A torn tail: another writer is mid-append, or the process
                    # died here. Leave it; it may complete on the next read.
                    break
                position += len(raw)
                text = raw.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                try:
                    payload = json.loads(text)
                except json.JSONDecodeError as exc:
                    self._quarantine(position - len(raw), text, exc)
                    continue
                version = declared_version(payload)
                if version > SCHEMA_VERSION:
                    # Well formed, but in a format this build cannot interpret.
                    # Skipping keeps the agent usable; the count is what stops
                    # it being silent.
                    self.unsupported += 1
                    continue
                upgraded = normalize(payload)
                if upgraded is None:  # pragma: no cover - guarded by the check above
                    self.unsupported += 1
                    continue
                on_line(upgraded)
                applied += 1
        self.offset = position
        return applied

    def _quarantine(self, offset: int, text: str, error: Exception) -> None:
        self.corrupt += 1
        append_line(
            corrupt_path(self.path),
            {
                "source": self.path.name,
                "offset": offset,
                "error": f"{type(error).__name__}: {error}",
                "raw": text[:2000],
            },
            sort_keys=False,
            mark_version=False,
        )

    def reset(self) -> None:
        self.offset = 0
        self.replaced = False
        self._identity = None
        self.corrupt = 0
        self.unsupported = 0


@dataclass
class CorruptLine:
    """One unreadable line, as reported by the doctor."""

    source: str
    offset: int
    error: str
    raw: str = ""


@dataclass
class UnsupportedLine:
    """One record from a newer build, as reported by the doctor."""

    source: str
    offset: int
    version: int


def scan(path: Path) -> tuple[list[dict], list[CorruptLine], list[UnsupportedLine]]:
    """Read a whole file, separating good records from unreadable lines.

    Used by the doctor, which reports rather than repairs unless asked: an
    operator should see what would be dropped before it is dropped.

    Returns ``(good, unreadable, unsupported)``. ``good`` holds records already
    upgraded to the current version, so the doctor can rewrite them without
    knowing anything about the migration chain itself.
    """
    good: list[dict] = []
    bad: list[CorruptLine] = []
    unsupported: list[UnsupportedLine] = []
    if not path.exists():
        return good, bad, unsupported
    with path.open("rb") as handle:
        position = 0
        for raw in handle:
            complete = raw.endswith(b"\n")
            text = raw.decode("utf-8", errors="replace").strip()
            if text:
                try:
                    payload = json.loads(text)
                except json.JSONDecodeError as exc:
                    bad.append(
                        CorruptLine(
                            source=path.name,
                            offset=position,
                            error=f"{type(exc).__name__}: {exc}",
                            raw=text[:200],
                        )
                    )
                else:
                    version = declared_version(payload)
                    upgraded = normalize(payload)
                    if upgraded is None:
                        unsupported.append(
                            UnsupportedLine(
                                source=path.name, offset=position, version=version
                            )
                        )
                    else:
                        good.append(upgraded)
            elif not complete:
                bad.append(
                    CorruptLine(
                        source=path.name,
                        offset=position,
                        error="partial line: no trailing newline",
                        raw="",
                    )
                )
            position += len(raw)
    return good, bad, unsupported


def format_version_of(path: Path) -> int:
    """The highest format version any record in ``path`` declares.

    Reported by the doctor so an operator can see "this store is at v2" without
    reading the files. An empty or missing log reports the current version:
    there is nothing in it to migrate, and reporting the legacy version would
    make ``--migrate`` claim work it did not do, on every run, forever.
    """
    if not path.exists():
        return SCHEMA_VERSION
    newest: int | None = None
    with path.open("rb") as handle:
        for raw in handle:
            text = raw.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                version = declared_version(payload)
                newest = version if newest is None else max(newest, version)
    return SCHEMA_VERSION if newest is None else newest


def read_records(path: Path) -> list[dict]:
    """Read a log strictly, for reporting rather than for replay.

    The opposite of :class:`TailReader` on purpose. Replay must survive
    damage, because an agent that cannot start is worse than an agent with a
    short memory. A *report* must not: a quietly shortened table of results is
    worse than no table, because it looks like an answer. So an unreadable
    line raises here, with the line number and the command that explains it.

    Records from a newer build raise for the same reason rather than being
    skipped -- a report that silently omits the newest runs would understate
    exactly the runs someone just made.
    """
    records: list[dict] = []
    if not path.exists():
        return records
    for number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), 1
    ):
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"{path.name} line {number} is not readable JSON ({exc}). "
                f"Run `python -m agentevo.doctor --root {path.parent}` to "
                "inspect it."
            ) from exc
        if not isinstance(payload, dict):
            raise ValueError(f"{path.name} line {number} is not a JSON object")
        upgraded = normalize(payload)
        if upgraded is None:
            raise UnsupportedSchema(declared_version(payload))
        records.append(upgraded)
    return records


def rewrite(path: Path, records: list[dict]) -> None:
    """Replace a log with already-upgraded records, atomically.

    Lives here rather than in the doctor because the writer has to know the
    envelope: the records came back from :func:`scan` with it stripped, and a
    rewrite that forgot to put it back would silently downgrade the store to
    v1 on every repair.
    """
    tmp = path.with_name(path.name + ".rewriting")
    with tmp.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(
                json.dumps(stamp(record), ensure_ascii=False, sort_keys=True) + "\n"
            )
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def iter_logs(root: Path) -> Iterator[Path]:
    """Every appended log under a store root, in a stable order."""
    for path in sorted(root.rglob("*.jsonl")):
        if path.name.endswith(".corrupt"):
            continue
        yield path


__all__ = [
    "CorruptLine",
    "SCHEMA_KEY",
    "SCHEMA_VERSION",
    "TailReader",
    "UnsupportedLine",
    "append_line",
    "corrupt_path",
    "format_version_of",
    "heal_torn_tail",
    "iter_logs",
    "read_records",
    "rewrite",
    "scan",
]
