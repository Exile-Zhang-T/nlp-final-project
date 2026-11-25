"""Shared step-budget accounting for one goal."""

from __future__ import annotations

import threading


DEFAULT_GOAL_STEPS = 200
DEFAULT_TASK_STEPS = 60
MAX_TASK_STEPS = 80
MAX_GOAL_STEPS = 2_000


class StepBudgetPool:
    """Allocate task grants from one goal-wide safety ceiling.

    Unused grants return to the pool, so a short task does not prevent a later
    repair or dependent task from using the remaining capacity.
    """

    def __init__(self, total: int):
        if type(total) is not int or not 1 <= total <= MAX_GOAL_STEPS:
            raise ValueError(
                f"goal step budget must be an integer in 1..{MAX_GOAL_STEPS}"
            )
        self.total = total
        self._remaining = total
        self._used = 0
        self._lock = threading.RLock()

    @property
    def remaining(self) -> int:
        with self._lock:
            return self._remaining

    @property
    def used(self) -> int:
        with self._lock:
            return self._used

    def allocate(self, requested: int = DEFAULT_TASK_STEPS) -> int:
        """Reserve up to ``requested`` steps, returning zero when exhausted."""
        if type(requested) is not int or requested < 1:
            raise ValueError("requested steps must be a positive integer")
        with self._lock:
            granted = min(requested, self._remaining)
            self._remaining -= granted
            return granted

    def refund(self, allocation: int, *, used: int) -> None:
        """Return the unused part of a completed task allocation."""
        if type(allocation) is not int or allocation < 0:
            raise ValueError("allocation must be a nonnegative integer")
        if type(used) is not int or not 0 <= used <= allocation:
            raise ValueError("used steps must be between zero and the allocation")
        with self._lock:
            returned = allocation - used
            self._remaining = min(self.total, self._remaining + returned)
            self._used += used

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "goal_limit": self.total,
                "steps_used": self._used,
                "remaining": self._remaining,
            }
