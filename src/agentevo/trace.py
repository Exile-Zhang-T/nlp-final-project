"""Where the time went, without a profiler.

The project records *outcomes* -- completion rate, duration, tool calls -- and
those answer "did it work". They do not answer "why did this one take forty
seconds", which is the question that actually comes up when a run is slow. The
run log says the task took 41.2 seconds; nothing says whether that was the
model, a sandbox launch, or waiting for a human.

Spans are the smallest thing that answers it: a name, a duration, and the
parent that contains it. They are emitted through :mod:`agentevo.log`, so they
cost nothing until someone turns logging on, and they nest, so a slow
sub-task's parts add up to the whole.

A span is also kept in memory on the tracer, because a report should be able
to say "sandbox launch was 62% of total time" without parsing a log file.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

from .log import get_logger


@dataclass(frozen=True)
class Span:
    """One measured interval."""

    name: str
    duration_sec: float
    parent: str | None = None
    fields: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "duration_sec": round(self.duration_sec, 6),
            "parent": self.parent,
            **self.fields,
        }


class Tracer:
    """Collects spans. One per scenario, shared by its threads."""

    def __init__(
        self,
        *,
        logger_name: str = "agentevo.trace",
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.spans: list[Span] = []
        self._clock = clock
        self._logger = get_logger(logger_name)
        #: Per-thread span stack: two agents running at once each have their
        #: own notion of "what I am inside of", and a shared stack would make
        #: one agent the parent of the other's work.
        self._local = threading.local()
        self._lock = threading.Lock()

    def _stack(self) -> list[str]:
        stack = getattr(self._local, "stack", None)
        if stack is None:
            stack = []
            self._local.stack = stack
        return stack

    @contextmanager
    def span(self, name: str, **fields: Any) -> Iterator[Span]:
        stack = self._stack()
        parent = stack[-1] if stack else None
        started = self._clock()
        stack.append(name)
        try:
            yield Span(name=name, duration_sec=0.0, parent=parent, fields=fields)
        finally:
            stack.pop()
            elapsed = self._clock() - started
            span = Span(
                name=name, duration_sec=elapsed, parent=parent, fields=dict(fields)
            )
            with self._lock:
                self.spans.append(span)
            self._logger.debug(
                "span", span=name, duration_sec=round(elapsed, 6), parent=parent, **fields
            )

    # -- reporting ---------------------------------------------------------
    def total_of(self, name: str) -> float:
        """Everything recorded under one span name, summed."""
        return sum(span.duration_sec for span in self.spans if span.name == name)

    def attribution(self) -> dict[str, float]:
        """Duration per span name, largest first.

        The point of the whole module: a run's time split into named parts so a
        slow run can be explained instead of guessed at.
        """
        totals: dict[str, float] = {}
        with self._lock:
            spans = list(self.spans)
        for span in spans:
            totals[span.name] = totals.get(span.name, 0.0) + span.duration_sec
        return dict(
            sorted(totals.items(), key=lambda item: (-item[1], item[0]))
        )

    def as_dicts(self) -> list[dict]:
        with self._lock:
            return [span.as_dict() for span in self.spans]


__all__ = ["Span", "Tracer"]
