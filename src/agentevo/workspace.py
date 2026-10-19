"""Per-agent filesystem isolation.

Assignment requirement 2.2: "Each agent must operate within its own private
execution sandbox and maintain its own dedicated file system to prevent data
leakage and ensure independent task execution."

This module implements that requirement as a *path guard* rather than kernel
level isolation: every agent gets its own root directory, and every file
operation is resolved and checked before it touches the disk. Absolute paths,
``..`` escapes, and symlink escapes are all rejected with ``WorkspaceEscape``.

The guard is deliberately conservative: it rejects first and asks nothing.
Upgrading to a container backend later means replacing ``_resolve`` while the
public surface (``read``/``write``/``list``) stays identical.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Iterator

from .errors import WorkspaceEscape

# Refuse to write anything larger than this, so a runaway agent cannot fill the
# disk. 8 MiB is far above anything the assignment asks a single agent to write.
MAX_WRITE_BYTES = 8 * 1024 * 1024


def _has_a_second_name(path: Path) -> bool:
    """True when ``path`` shares its inode with another name on disk."""
    try:
        return path.stat().st_nlink > 1
    except OSError:  # pragma: no cover - raced away mid-listing
        return False


class Workspace:
    """A single agent's private directory with an enforced boundary."""

    def __init__(self, agent_id: str, root: str | os.PathLike[str]) -> None:
        self.agent_id = agent_id
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        #: Number of operations this workspace rejected. Reported by the eval
        #: harness so the final report can show the guard actually fired.
        self.escape_count = 0

    # -- internals ---------------------------------------------------------
    def _is_within(self, target: Path) -> bool:
        try:
            target.relative_to(self.root)
        except ValueError:
            return False
        return True

    def _resolve(self, relpath: str | os.PathLike[str]) -> Path:
        """Turn a caller-supplied relative path into a safe absolute path.

        ``Path.resolve`` follows symlinks, so a link that points outside the
        workspace is caught here rather than at write time.
        """
        raw = str(relpath)
        if not raw or raw in {".", ".."}:
            self.escape_count += 1
            raise WorkspaceEscape(
                f"agent {self.agent_id!r}: empty or dot path {raw!r} is not addressable"
            )

        candidate = Path(raw)
        if candidate.is_absolute():
            self.escape_count += 1
            raise WorkspaceEscape(
                f"agent {self.agent_id!r}: absolute path {raw!r} is outside the workspace"
            )

        target = (self.root / candidate).resolve()
        if not self._is_within(target):
            self.escape_count += 1
            raise WorkspaceEscape(
                f"agent {self.agent_id!r}: {raw!r} resolves outside the workspace"
            )
        return target

    def _refuse_a_second_name(self, target: Path, relpath: str) -> None:
        """Reject a file that has more than one name on disk.

        The guard above checks *names*; a hard link is a second name for the
        same inode, and creating one needs no access to the target, so a
        sandboxed command can plant it inside the workspace. Reading or writing
        such a file reaches content that lives outside, which the path check
        cannot see. A file that belongs to a workspace is expected to have
        exactly one name, so anything with ``st_nlink > 1`` is refused.

        Measured before this existed: ``run_command python3 -c
        "os.link('/…/tasks.py', 'leak.txt')"`` followed by ``read_file
        'leak.txt'`` returned the complete acceptance criteria, and the link
        even appeared in ``list()``.
        """
        try:
            links = target.stat().st_nlink
        except OSError:  # does not exist yet, or raced away
            return
        if links > 1:
            self.escape_count += 1
            raise WorkspaceEscape(
                f"agent {self.agent_id!r}: {relpath!r} has {links} names on disk "
                "(a hard link), so it is not a file of this workspace"
            )

    # -- reads -------------------------------------------------------------
    def path_of(self, relpath: str) -> Path:
        """Absolute path for ``relpath``, or raise ``WorkspaceEscape``."""
        return self._resolve(relpath)

    def exists(self, relpath: str) -> bool:
        return self._resolve(relpath).exists()

    def read(self, relpath: str, *, encoding: str = "utf-8") -> str:
        target = self._resolve(relpath)
        self._refuse_a_second_name(target, relpath)
        if not target.is_file():
            raise FileNotFoundError(
                f"agent {self.agent_id!r}: no such file in workspace: {relpath!r}"
            )
        return target.read_text(encoding=encoding)

    def size(self, relpath: str) -> int:
        """Bytes on disk. Goes through the same guard as :meth:`read`.

        Exists so a caller can decide *whether* to read without reading: the
        file tools need the size to refuse an oversized read, and getting it by
        opening the file first would defeat the point.
        """
        target = self._resolve(relpath)
        self._refuse_a_second_name(target, relpath)
        if not target.is_file():
            raise FileNotFoundError(
                f"agent {self.agent_id!r}: no such file in workspace: {relpath!r}"
            )
        return target.stat().st_size

    def list(self, relpath: str = ".") -> list[str]:
        """Relative paths of every file under ``relpath``, sorted."""
        base = self.root if relpath == "." else self._resolve(relpath)
        if not base.exists():
            return []
        out: list[str] = []
        for path in sorted(base.rglob("*")):
            # Skip anything that resolves outside the workspace: a symlink
            # planted inside the root must not even appear in a listing.
            if (
                path.is_file()
                and self._is_within(path.resolve())
                and not _has_a_second_name(path)
            ):
                out.append(str(path.relative_to(self.root)))
        return sorted(out)

    def walk(self) -> Iterator[Path]:
        """Absolute paths of every file in this workspace."""
        yield from sorted(
            p
            for p in self.root.rglob("*")
            if p.is_file()
            and self._is_within(p.resolve())
            and not _has_a_second_name(p)
        )

    # -- writes ------------------------------------------------------------
    def write(self, relpath: str, content: str, *, encoding: str = "utf-8") -> Path:
        payload = content.encode(encoding)
        if len(payload) > MAX_WRITE_BYTES:
            raise ValueError(
                f"agent {self.agent_id!r}: refusing to write "
                f"{len(payload)} bytes (limit {MAX_WRITE_BYTES})"
            )
        target = self._resolve(relpath)
        self._refuse_a_second_name(target, relpath)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Re-check after mkdir: creating parents could have raced with a
        # symlink swap. Cheap, and it closes the window.
        if not self._is_within(target.resolve()):
            self.escape_count += 1
            raise WorkspaceEscape(
                f"agent {self.agent_id!r}: {relpath!r} escapes after parent creation"
            )
        target.write_text(content, encoding=encoding)
        return target

    def append(self, relpath: str, content: str, *, encoding: str = "utf-8") -> Path:
        # Mirrors write(): same size ceiling and the same post-mkdir re-check,
        # so a symlink swap between resolve and open cannot redirect it.
        payload_size = len(content.encode(encoding))
        if payload_size > MAX_WRITE_BYTES:
            raise ValueError(
                f"agent {self.agent_id!r}: refusing to append "
                f"{payload_size} bytes (limit {MAX_WRITE_BYTES})"
            )
        target = self._resolve(relpath)
        self._refuse_a_second_name(target, relpath)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not self._is_within(target.resolve()):
            self.escape_count += 1
            raise WorkspaceEscape(
                f"agent {self.agent_id!r}: {relpath!r} escapes after parent creation"
            )
        with target.open("a", encoding=encoding) as handle:
            handle.write(content)
        return target

    def delete(self, relpath: str) -> bool:
        target = self._resolve(relpath)
        if target.is_dir():
            shutil.rmtree(target)
            return True
        if target.is_file():
            target.unlink()
            return True
        return False

    def clear(self) -> int:
        """Remove everything inside the workspace root, keeping the root.

        Exists for one experiment: a single agent's workspace accumulates every
        earlier task's output, and a bigger team does not -- so if a team looks
        cheaper, the cause might be *less clutter*, not collaboration. Clearing
        between tasks turns that hypothesis into something testable instead of
        something to argue about.

        The root itself is kept, because the guard resolves paths against it.
        Returns how many top-level entries were removed.
        """
        removed = 0
        for entry in self.root.iterdir():
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry)
            else:
                entry.unlink()
            removed += 1
        return removed

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"Workspace(agent_id={self.agent_id!r}, root={str(self.root)!r})"


class WorkspaceRegistry:
    """Owns one ``Workspace`` per agent under a shared parent directory."""

    def __init__(self, base_dir: str | os.PathLike[str]) -> None:
        self.base = Path(base_dir).expanduser().resolve()
        self.base.mkdir(parents=True, exist_ok=True)
        self._by_agent: dict[str, Workspace] = {}

    def for_agent(self, agent_id: str) -> Workspace:
        if agent_id not in self._by_agent:
            self._by_agent[agent_id] = Workspace(agent_id, self.base / agent_id)
        return self._by_agent[agent_id]

    def all(self) -> dict[str, Workspace]:
        return dict(self._by_agent)

    def total_escapes(self) -> int:
        return sum(w.escape_count for w in self._by_agent.values())
