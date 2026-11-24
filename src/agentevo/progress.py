"""Detect tool loops that inspect activity without advancing the task."""

from __future__ import annotations

import json
import re

_ARTIFACT_TOOLS = frozenset({
    "append_file",
    "delete_file",
    "submit_artifact",
    "write_file",
})
_SUCCESS_MARKERS = (
    " passed",
    "tests passed",
    "ran ",
    "success",
    "created",
    "wrote ",
)


class NoProgressController:
    """Return a nudge at the soft limit and stop at the hard limit."""

    def __init__(self, *, soft_limit: int = 4, hard_limit: int = 8) -> None:
        if soft_limit < 1 or hard_limit <= soft_limit:
            raise ValueError("progress limits must satisfy 1 <= soft < hard")
        self.soft_limit = soft_limit
        self.hard_limit = hard_limit
        self.streak = 0
        self._nudged = False
        self._seen: set[str] = set()

    def observe(
        self,
        tool: str,
        args: dict,
        *,
        ok: bool,
        output: str,
        artifact_changed: bool,
    ) -> str:
        signature = self._signature(tool, args)
        novel = signature not in self._seen
        self._seen.add(signature)
        meaningful = (
            artifact_changed
            or (ok and tool in _ARTIFACT_TOOLS)
            or self._meaningful_output(tool, output, novel=novel)
        )
        if meaningful:
            self.streak = 0
            self._nudged = False
            return "continue"
        self.streak += 1
        if self.streak >= self.hard_limit:
            return "stop"
        if self.streak >= self.soft_limit and not self._nudged:
            self._nudged = True
            return "nudge"
        return "continue"

    @staticmethod
    def _signature(tool: str, args: dict) -> str:
        raw = json.dumps(
            {"tool": tool, "args": args},
            sort_keys=True,
            default=str,
        ).casefold()
        if tool in {"run_command", "run_python"}:
            return re.sub(r"\b\d+\b", "<n>", raw)
        return raw

    @staticmethod
    def _meaningful_output(tool: str, output: str, *, novel: bool) -> bool:
        text = output.strip()
        if not text:
            return False
        lower = text.casefold()
        if tool == "web_search":
            return not lower.startswith("no results for")
        if tool in {"run_command", "run_python"}:
            return len(text) >= 300 or any(marker in lower for marker in _SUCCESS_MARKERS)
        if tool in {"read_file", "list_files", "search_files"}:
            return novel and text not in {"(no matches)", "no files"}
        return novel

