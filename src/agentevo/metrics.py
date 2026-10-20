"""Metric collection for the evaluation harness.

Assignment requirement 3 asks the system to track two things automatically:

* **Task Completion Rate** -- share of tasks finished without a fatal failure
* **Execution Time** -- wall-clock seconds from assignment to output

Two extra counters are recorded because the project's core claim is about
evolution: ``num_tool_calls`` and ``num_retries`` should fall as memory
accumulates, and that is the most direct evidence the report can show.
"""

from __future__ import annotations

import statistics
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Literal

from .journal import append_line, read_records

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
    #: Truncated final artifact contents, keyed by path.  Keeping a sample in
    #: the run log makes external-benchmark answers rescoreable after the
    #: workspace has been reused for the next task; without it, strict and
    #: value-level scoring cannot be compared on the same run.
    artifact_samples: dict[str, str] = field(default_factory=dict)
    #: How many lessons / skills retrieval actually handed to the agent before
    #: it started this task. Without these two counters an ablation cannot tell
    #: "memory did not help" apart from "memory was never consulted" -- and the
    #: first real-model ablation made exactly that mistake.
    retrieved_lessons: int = 0
    retrieved_skills: int = 0
    #: Tool-call budget this run was allowed. Recorded because a family whose
    #: pass rate sits on the budget boundary makes the experiment measure the
    #: budget instead of whatever was being toggled -- which is exactly how the
    #: round-4 ablation produced a spurious -22.5 point result.
    max_steps: int = 0
    #: True when this run's outcome is the experiment's signal rather than
    #: baseline. Reported separately so a diluted family average cannot stand
    #: in for the effect being measured.
    probe: bool = False
    #: Which model produced this run, as the LLM object names itself (for
    #: example ``mock:engineer`` or ``deepseek:deepseek-flash``).
    #:
    #: Without it a log is not self-describing: pooling the mock ablation with
    #: the real-model ones produces a per-task pass rate that is an artefact of
    #: two different policies, and nothing in the record says so. That is how a
    #: first version of harness/calibrate.py reported 19 tasks as having
    #: "headroom" when most of them had never failed a real model.
    backend: str = ""
    #: Private messages this run read from its inbox. Evidence that the direct
    #: channel of requirement 2.1 is actually carrying traffic.
    unread_messages: int = 0
    #: Characters of recalled experience this run had injected into its prompt.
    #: ``retrieved_lessons`` says whether memory fired; this says what it cost.
    recall_chars: int = 0
    #: Tokens actually spent, from the backend's own accounting.
    #:
    #: A run log that records completion and time but not tokens cannot support
    #: a team-size comparison: the team gets N budgets unless the total is held
    #: equal, and then "the team won" and "the team spent more" are the same
    #: observation. Zero for the deterministic mock, which spends nothing.
    prompt_tokens: int = 0
    completion_tokens: int = 0
    llm_calls: int = 0
    recorded_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    @property
    def succeeded(self) -> bool:
        return self.outcome == "success"

    @property
    def recalled(self) -> int:
        return self.retrieved_lessons + self.retrieved_skills

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def exhausted_budget(self) -> bool:
        """True when this run ran out of steps rather than finishing."""
        return "step budget" in (self.error or "").lower()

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
            "retrieved_lessons": self.retrieved_lessons,
            "retrieved_skills": self.retrieved_skills,
            "max_steps": self.max_steps,
            "probe": self.probe,
            "backend": self.backend,
            "unread_messages": self.unread_messages,
            "recall_chars": self.recall_chars,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "llm_calls": self.llm_calls,
            "run_label": self.run_label,
            "episode_id": self.episode_id,
            "error": self.error,
            "artifact_samples": dict(self.artifact_samples),
            "recorded_at": self.recorded_at,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "RunRecord":
        """Rebuild a record from the JSONL log.

        Report *formatting* should not require re-running an experiment, so a
        stored log has to be loadable back into the same objects it came from.
        Unknown keys are ignored and missing ones fall back to their defaults,
        which keeps an older log readable after a field is added.
        """
        known = {field_name for field_name in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in payload.items() if k in known})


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
    #: Runs where retrieval handed the agent at least one lesson or skill.
    #: A near-zero value means the ablation compared two identical conditions.
    runs_with_recall: int = 0
    mean_recalled: float = 0.0
    mean_recall_chars: float = 0.0
    #: Mean tokens per run, and the mean only over runs that *succeeded*.
    #:
    #: The second number is the one a team-size comparison needs: an arm that
    #: fails a lot looks cheap per run and expensive per success, and mixing the
    #: two hides exactly the failure mode a bigger team is supposed to avoid.
    mean_tokens: float = 0.0
    mean_tokens_per_success: float = 0.0

    @property
    def recall_coverage(self) -> float:
        """Share of runs where memory actually delivered something."""
        return self.runs_with_recall / self.runs if self.runs else 0.0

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
            "runs_with_recall": self.runs_with_recall,
            "recall_coverage": round(self.recall_coverage, 4),
            "mean_recalled": round(self.mean_recalled, 4),
            "mean_recall_chars": round(self.mean_recall_chars, 4),
            "mean_tokens": round(self.mean_tokens, 4),
            "mean_tokens_per_success": round(self.mean_tokens_per_success, 4),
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
        #: Guards the lazily-applied reset against a concurrent first record.
        #: Two agents finishing at once could otherwise both decide to truncate
        #: the log, and the second truncation would delete the first one's
        #: evidence -- the exact loss the deferred reset exists to avoid.
        self._lock = threading.Lock()

    # -- recording ---------------------------------------------------------
    def record(self, record: RunRecord) -> RunRecord:
        with self._lock:
            if self._pending_reset and self.path is not None:
                self.path.write_text("", encoding="utf-8")
                self._pending_reset = False
            self._records.append(record)
            if self.path is not None:
                # Durable: the run log is the evidence a report is built from,
                # so a completed record is on disk rather than in page cache.
                append_line(self.path, record.as_dict())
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
        with_recall = sum(1 for r in records if r.recalled > 0)
        succeeded = [r for r in records if r.succeeded]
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
            runs_with_recall=with_recall,
            mean_recalled=statistics.fmean(r.recalled for r in records),
            mean_recall_chars=statistics.fmean(r.recall_chars for r in records),
            mean_tokens=statistics.fmean(r.total_tokens for r in records),
            # Zero when nothing succeeded: there is no cost per success to
            # report, and dividing by zero would produce an infinity that looks
            # like a very bad arm rather than an unmeasured one.
            mean_tokens_per_success=(
                statistics.fmean(r.total_tokens for r in succeeded) if succeeded else 0.0
            ),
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

    def probes(self) -> list[RunRecord]:
        """Runs on probe tasks: the subset the experiment is actually about."""
        return [record for record in self._records if record.probe]

    def by_probe(self) -> dict[str, Aggregate]:
        """Probe-only completion, per run label.

        Reported next to the overall figure rather than instead of it. The
        overall rate answers "does the system work"; this answers "did the
        thing under test move".
        """
        groups: dict[str, list[RunRecord]] = {}
        for record in self.probes():
            groups.setdefault(record.run_label, []).append(record)
        return {name: self._aggregate(name, rows) for name, rows in sorted(groups.items())}

    def to_dicts(self) -> list[dict]:
        return [record.as_dict() for record in self._records]

    def extend(self, records: Iterable[RunRecord]) -> None:
        for record in records:
            self.record(record)

    @classmethod
    def from_jsonl(cls, path: str | Path) -> "Metrics":
        """Load a previously written run log, without touching the file.

        Strict, and version-aware: see :func:`agentevo.journal.read_records`.
        A run log is the evidence a report is built from, so a line it cannot
        interpret has to stop the report rather than quietly shrink it -- and a
        record from a newer build counts as "cannot interpret", not as "skip".
        """
        metrics = cls()
        source = Path(path)
        for payload in read_records(source):
            metrics._records.append(RunRecord.from_dict(payload))
        return metrics
