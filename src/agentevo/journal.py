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
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator


def corrupt_path(path: Path) -> Path:
    """Where unreadable lines from ``path`` are preserved."""
    return path.with_name(path.name + ".corrupt")


def append_line(
    path: Path,
    payload: dict,
    *,
    fsync: bool = True,
    sort_keys: bool = True,
) -> int:
    """Append one JSON object as a line; return the bytes written.

    ``fsync`` can be turned off for bulk writes where a lost tail is
    acceptable, but it is on by default: this is a store of record, and the
     cost is one syscall per append rather than per byte.
    """
    line = json.dumps(payload, ensure_ascii=False, sort_keys=sort_keys) + "\n"
    data = line.encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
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
                on_line(payload)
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
        )

    def reset(self) -> None:
        self.offset = 0
        self.replaced = False
        self._identity = None


@dataclass
class CorruptLine:
    """One unreadable line, as reported by the doctor."""

    source: str
    offset: int
    error: str
    raw: str = ""


def scan(path: Path) -> tuple[list[dict], list[CorruptLine]]:
    """Read a whole file, separating good records from unreadable lines.

    Used by the doctor, which reports rather than repairs unless asked: an
    operator should see what would be dropped before it is dropped.
    """
    good: list[dict] = []
    bad: list[CorruptLine] = []
    if not path.exists():
        return good, bad
    with path.open("rb") as handle:
        position = 0
        for raw in handle:
            complete = raw.endswith(b"\n")
            text = raw.decode("utf-8", errors="replace").strip()
            if text:
                try:
                    good.append(json.loads(text))
                except json.JSONDecodeError as exc:
                    bad.append(
                        CorruptLine(
                            source=path.name,
                            offset=position,
                            error=f"{type(exc).__name__}: {exc}",
                            raw=text[:200],
                        )
                    )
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
    return good, bad


def iter_logs(root: Path) -> Iterator[Path]:
    """Every appended log under a store root, in a stable order."""
    for path in sorted(root.rglob("*.jsonl")):
        if path.name.endswith(".corrupt"):
            continue
        yield path
