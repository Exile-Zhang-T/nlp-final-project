"""Metric collection for the evaluation harness.

Assignment requirement 3 asks the system to track two things automatically:

* **Task Completion Rate** -- share of tasks finished without a fatal failure
* **Execution Time** -- wall-clock seconds from assignment to output

Two extra counters are recorded because the project's core claim is about
evolution: ``num_tool_calls`` and ``num_retries`` should fall as memory
accumulates, and that is the most direct evidence the report can show.
"""

from __future__ import annotations

import json
import statistics
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Literal

Outcome = Literal["success", "partial", "failure"]


@dataclass
class RunRecord:
    """One harness execution of one task."""

    task_id: str
    task_family: str
    agent_id: str
    outcome: Outcome
    score: float
    duration_sec: float
    num_tool_calls: int
    num_retries: int
    attempt_index: int
    memory_enabled: bool
    run_label: str
    human_questions: int = 0
    episode_id: str = ""
    error: str | None = None
    recorded_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    @property
    def succeeded(self) -> bool:
        return self.outcome == "success"

    def as_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "task_family": self.task_family,
            "agent_id": self.agent_id,
            "outcome": self.outcome,
            "score": round(self.score, 6),
            "duration_sec": round(self.duration_sec, 6),
            "num_tool_calls": self.num_tool_calls,
            "num_retries": self.num_retries,
            "human_questions": self.human_questions,
            "attempt_index": self.attempt_index,
            "memory_enabled": self.memory_enabled,
            "run_label": self.run_label,
            "episode_id": self.episode_id,
            "error": self.error,
            "recorded_at": self.recorded_at,
        }


@dataclass
class Aggregate:
    """Summary statistics for a group of runs."""

    label: str
    runs: int
    successes: int
    completion_rate: float
    mean_duration_sec: float
    mean_tool_calls: float
    mean_retries: float
    mean_score: float
    human_questions: int = 0

    def as_dict(self) -> dict:
        return {
            "label": self.label,
            "runs": self.runs,
            "successes": self.successes,
            "completion_rate": round(self.completion_rate, 4),
            "mean_duration_sec": round(self.mean_duration_sec, 4),
            "mean_tool_calls": round(self.mean_tool_calls, 4),
            "mean_retries": round(self.mean_retries, 4),
            "mean_score": round(self.mean_score, 4),
            "human_questions": self.human_questions,
        }


class Metrics:
    """Append-only metric log plus derived aggregates."""

    def __init__(self, path: str | Path | None = None, *, reset: bool = False) -> None:
        self.path = Path(path) if path is not None else None
        self._pending_reset = False
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if reset:
                # Truncate lazily, on the first record, rather than here.
                #
                # The raw log is evidence for exactly one run, so it should not
                # accumulate across runs. But truncating at construction means an
                # interrupted run destroys the *previous* run's evidence without
                # producing its own -- which is strictly worse than either
                # keeping or replacing it. Deferring the truncation makes an
                # aborted run a no-op for the log.
                self._pending_reset = True
        self._records: list[RunRecord] = []

    # -- recording ---------------------------------------------------------
    def record(self, record: RunRecord) -> RunRecord:
        if self._pending_reset and self.path is not None:
            self.path.write_text("", encoding="utf-8")
            self._pending_reset = False
        self._records.append(record)
        if self.path is not None:
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(
                    json.dumps(record.as_dict(), ensure_ascii=False, sort_keys=True) + "\n"
                )
        return record

    def records(self) -> list[RunRecord]:
        return list(self._records)

    def __len__(self) -> int:
        return len(self._records)

    # -- aggregation -------------------------------------------------------
    @staticmethod
    def _aggregate(label: str, records: list[RunRecord]) -> Aggregate:
        if not records:
            return Aggregate(label, 0, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0)
        successes = sum(1 for r in records if r.succeeded)
        return Aggregate(
            label=label,
            runs=len(records),
            successes=successes,
            completion_rate=successes / len(records),
            mean_duration_sec=statistics.fmean(r.duration_sec for r in records),
            mean_tool_calls=statistics.fmean(r.num_tool_calls for r in records),
            mean_retries=statistics.fmean(r.num_retries for r in records),
            mean_score=statistics.fmean(r.score for r in records),
            human_questions=sum(r.human_questions for r in records),
        )

    def overall(self, *, label: str = "all") -> Aggregate:
        return self._aggregate(label, self._records)

    def by_label(self) -> dict[str, Aggregate]:
        groups: dict[str, list[RunRecord]] = {}
        for record in self._records:
            groups.setdefault(record.run_label, []).append(record)
        return {name: self._aggregate(name, rows) for name, rows in sorted(groups.items())}

    def by_family(self, *, run_label: str | None = None) -> dict[str, Aggregate]:
        groups: dict[str, list[RunRecord]] = {}
        for record in self._records:
            if run_label is not None and record.run_label != run_label:
                continue
            groups.setdefault(record.task_family, []).append(record)
        return {name: self._aggregate(name, rows) for name, rows in sorted(groups.items())}

    def by_agent(self) -> dict[str, Aggregate]:
        groups: dict[str, list[RunRecord]] = {}
        for record in self._records:
            groups.setdefault(record.agent_id, []).append(record)
        return {name: self._aggregate(name, rows) for name, rows in sorted(groups.items())}

    def by_attempt_index(self, *, run_label: str | None = None) -> list[Aggregate]:
        """Metrics grouped by how many times that family had been attempted.

        This is the evolution curve: if memory helps, later attempts should be
        faster and cheaper than the first.
        """
        groups: dict[int, list[RunRecord]] = {}
        for record in self._records:
            if run_label is not None and record.run_label != run_label:
                continue
            groups.setdefault(record.attempt_index, []).append(record)
        return [
            self._aggregate(f"attempt {index}", groups[index])
            for index in sorted(groups)
        ]

    def compare_labels(self, left: str, right: str) -> dict:
        """Side-by-side numbers for the ablation experiment."""
        groups = self.by_label()
        a = groups.get(left)
        b = groups.get(right)
        if a is None or b is None:
            missing = [name for name, agg in ((left, a), (right, b)) if agg is None]
            raise KeyError(f"no metrics recorded for label(s): {missing}")
        return {
            "left": a.as_dict(),
            "right": b.as_dict(),
            "delta_completion_rate": b.completion_rate - a.completion_rate,
            "delta_mean_duration_sec": b.mean_duration_sec - a.mean_duration_sec,
            "delta_mean_tool_calls": b.mean_tool_calls - a.mean_tool_calls,
            "delta_mean_retries": b.mean_retries - a.mean_retries,
        }

    def failures(self) -> list[RunRecord]:
        return [record for record in self._records if not record.succeeded]

    def to_dicts(self) -> list[dict]:
        return [record.as_dict() for record in self._records]

    def extend(self, records: Iterable[RunRecord]) -> None:
        for record in records:
            self.record(record)
