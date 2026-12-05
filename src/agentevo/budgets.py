"""Host-owned budgets for one goal and one worker invocation."""

from __future__ import annotations

from collections.abc import Sized
from dataclasses import dataclass
from enum import Enum, auto
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .agent import ToolInvocation


@dataclass
class ReplanBudget:
    """The live worker roster excludes the Lead. Only the scheduler spends credits."""

    workers: Sized
    decisions: int = 0
    automatic_revisions: int = 0

    @property
    def limit(self) -> int:
        return 1 + len(self.workers)

    @property
    def used(self) -> int:
        return self.decisions + self.automatic_revisions

    def snapshot(self) -> dict[str, int]:
        return {"used": self.used, "limit": self.limit}


class BudgetState(Enum):
    WITHIN = auto()
    STEPS_ONLY = auto()
    TIME_ONLY = auto()
    EXHAUSTED = auto()


@dataclass(frozen=True)
class TurnBudget:
    steps: int
    deadline_at: float | None

    def state(self, turns: int, now: float) -> BudgetState:
        steps_spent = turns >= self.steps
        if self.deadline_at is None:
            return BudgetState.EXHAUSTED if steps_spent else BudgetState.WITHIN
        time_spent = now >= self.deadline_at
        if steps_spent and time_spent:
            return BudgetState.EXHAUSTED
        if steps_spent:
            return BudgetState.STEPS_ONLY
        if time_spent:
            return BudgetState.TIME_ONLY
        return BudgetState.WITHIN


class OvertimeWatch:
    """Warn on a repeated sequence. Stop only if it recurs after the warning."""

    def __init__(self) -> None:
        self.cycle: list[ToolInvocation] = []
        self.warned_at = 0

    def check(self, history: list[ToolInvocation], repeatable: frozenset[str]) -> str | None:
        if self.cycle:
            since_warning = history[self.warned_at:]
            if since_warning == self.cycle:
                return "stalled"
            if since_warning == self.cycle[:len(since_warning)]:
                return None
            self.cycle = []

        # Compare arguments AND observations. A new file, changed evidence or
        # successful side effect can represent progress even with the same tool.
        for width in range(1, min(4, len(history) // 2) + 1):
            tail = history[-width:]
            if (tail == history[-2 * width:-width]
                    and all(not call.ok or call.tool in repeatable for call in tail)):
                self.cycle = tail
                self.warned_at = len(history)
                return "warn"
        return None
