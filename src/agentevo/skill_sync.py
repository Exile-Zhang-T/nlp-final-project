"""Read canonical skills from immutable Git objects and cache the last good tree."""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

from .skill_registry import RegistryError, SkillSnapshot, load_registry


class SkillSyncManager:
    def __init__(
        self,
        repo_root: str | Path,
        cache_dir: str | Path,
        *,
        remote: str = "origin",
        branch: str = "main",
        min_interval_seconds: float = 60.0,
        clock=time.time,
    ) -> None:
        if (
            isinstance(min_interval_seconds, bool)
            or not isinstance(min_interval_seconds, (int, float))
            or min_interval_seconds < 0
        ):
            raise ValueError("min_interval_seconds must be nonnegative")
        self.repo_root = Path(repo_root).resolve()
        self.cache_dir = Path(cache_dir).resolve()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_path = self.cache_dir / "current.json"
        self.remote = remote
        self.branch = branch
        self.min_interval_seconds = float(min_interval_seconds)
        self._clock = clock
        self._lock = threading.RLock()
        self._snapshot: SkillSnapshot | None = None
        self._last_success_at: float | None = None
        self._last_error: str | None = None
        self._last_error_type: str | None = None
        self._cache_error_type: str | None = None
        self._load_cache()

    def _git(self, *args: str) -> str:
        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"
        completed = subprocess.run(
            ["git", "-C", str(self.repo_root), *args],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
        )
        return completed.stdout

    def _read_ref(self) -> tuple[str, dict[str, str], str]:
        if self.remote:
            self._git("fetch", "--quiet", self.remote, self.branch)
            ref = f"refs/remotes/{self.remote}/{self.branch}"
        else:
            ref = self.branch
        commit = self._git("rev-parse", ref).strip()
        listing = self._git(
            "ls-tree", "-r", "-z", "--name-only", commit, "skills"
        )
        paths = [path for path in listing.split("\0") if path]
        files = {
            path: self._git("show", f"{commit}:{path}")
            for path in paths
        }
        return commit, files, ref

    def _load_cache(self) -> None:
        if not self.cache_path.exists():
            return
        try:
            try:
                payload = json.loads(
                    self.cache_path.read_text(encoding="utf-8")
                )
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise RegistryError(f"invalid snapshot cache JSON: {exc}") from exc
            if not isinstance(payload, dict):
                raise RegistryError("invalid snapshot cache")
            snapshot = SkillSnapshot.from_dict(payload.get("snapshot"))
            loaded_at = payload.get("loaded_at")
            if (
                isinstance(loaded_at, bool)
                or not isinstance(loaded_at, (int, float))
            ):
                raise RegistryError("invalid snapshot cache time")
            self._snapshot = snapshot
            self._last_success_at = float(loaded_at)
        except Exception as exc:
            self._snapshot = None
            self._last_success_at = None
            self._cache_error_type = type(exc).__name__

    def _write_cache(self, snapshot: SkillSnapshot) -> float:
        loaded_at = float(self._clock())
        payload = {
            "schema_version": 1,
            "loaded_at": loaded_at,
            "snapshot": snapshot.to_dict(),
        }
        temporary = self.cache_dir / f".current-{uuid.uuid4().hex}.tmp"
        try:
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(temporary, self.cache_path)
        finally:
            temporary.unlink(missing_ok=True)
        return loaded_at

    def current(self) -> SkillSnapshot | None:
        with self._lock:
            return self._snapshot

    def status(self) -> dict:
        with self._lock:
            snapshot = self._snapshot
            return {
                "commit": snapshot.commit if snapshot is not None else None,
                "digest": snapshot.digest if snapshot is not None else None,
                "source": snapshot.source if snapshot is not None else None,
                "count": (
                    sum(skill.status == "active" for skill in snapshot.skills)
                    if snapshot is not None
                    else 0
                ),
                "loaded_at": self._last_success_at,
                "error": self._last_error,
                "error_type": self._last_error_type,
                "cache_error_type": self._cache_error_type,
            }

    def sync(self, *, force: bool = False) -> dict:
        if type(force) is not bool:
            raise ValueError("force must be boolean")
        with self._lock:
            if (
                not force
                and self._snapshot is not None
                and self._last_success_at is not None
                and self._clock() - self._last_success_at
                < self.min_interval_seconds
            ):
                return {**self.status(), "skipped": True}
            try:
                commit, files, ref = self._read_ref()
                snapshot = load_registry(
                    files,
                    commit=commit,
                    source=ref,
                )
                self._last_success_at = self._write_cache(snapshot)
                self._snapshot = snapshot
                self._last_error = None
                self._last_error_type = None
                self._cache_error_type = None
                return {**self.status(), "skipped": False}
            except Exception as exc:
                self._last_error = str(exc)
                self._last_error_type = type(exc).__name__
                return {**self.status(), "skipped": False}
