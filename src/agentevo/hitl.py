"""Human-in-the-loop: the seam an agent pauses on.

Assignment requirement 2.1 asks that agents "proactively pause and query humans
for clarification or permission when they encounter ambiguity or before
executing critical actions". Two things have to exist for that to be real
rather than decorative:

1. a **channel** the agent can block on, and
2. a **policy** deciding when blocking is warranted.

This module provides both, and keeps them separate. The channel is an
interface with three implementations: a console prompt for interactive use, a
scripted channel for tests and deterministic runs, and a delegating channel
that refuses rather than hanging when nobody is attached.

The policy question -- "which actions are critical enough to ask about?" -- is
answered by :class:`ApprovalPolicy`, not hard-coded in the agent loop. That is
the same split the tool registry uses for its policy flags, so there is one
place to reason about what needs consent.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Protocol


@dataclass(frozen=True)
class Question:
    """One thing the agent wants a human to decide."""

    agent_name: str
    task_id: str
    text: str
    options: tuple[str, ...] = ()
    reason: str = ""
    critical: bool = False

    def render(self) -> str:
        lines = [f"[{self.agent_name}] {self.text}"]
        if self.reason:
            lines.append(f"  why: {self.reason}")
        for index, option in enumerate(self.options, start=1):
            lines.append(f"  {index}. {option}")
        return "\n".join(lines)


@dataclass(frozen=True)
class Answer:
    text: str
    answered_by: str = "human"
    at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class HumanChannel(Protocol):
    """Anything an agent can ask and get an answer from."""

    def ask(self, question: Question) -> Answer:  # pragma: no cover - protocol
        ...


class UnavailableChannel:
    """Nobody is attached. Refuse clearly instead of blocking forever."""

    name = "unavailable"
    #: Read by the tool registry and the agent loop. An "attached" channel that
    #: nobody is listening on is not a human in the loop, and must not be
    #: reported to the model as one: this channel used to answer
    #: ``ask_user`` successfully with the text "no human is available; proceed
    #: only if the action is reversible", so the model was told a person had
    #: answered and the run counted a consultation that never happened.
    available = False

    def ask(self, question: Question) -> Answer:
        return Answer(
            text="no human is available; proceed only if the action is reversible",
            answered_by="system-default",
        )


@dataclass
class ConsoleChannel:
    """Interactive prompt, used by the demo when run in a terminal."""

    name: str = "console"
    input_fn: Callable[[str], str] = input
    output_fn: Callable[[str], None] = print

    def ask(self, question: Question) -> Answer:
        self.output_fn(question.render())
        try:
            reply = self.input_fn("> ")
        except (EOFError, KeyboardInterrupt):  # pragma: no cover - interactive
            return Answer(text="(no answer)", answered_by="interrupted")
        return Answer(text=reply.strip() or "(empty)")


@dataclass
class ScriptedChannel:
    """Deterministic answers, so tests never hang waiting for a person."""

    replies: list[str] = field(default_factory=list)
    default: str = "yes"
    name: str = "scripted"
    asked: list[Question] = field(default_factory=list)

    def ask(self, question: Question) -> Answer:
        self.asked.append(question)
        if self.replies:
            return Answer(text=self.replies.pop(0), answered_by="scripted")
        return Answer(text=self.default, answered_by="scripted")


@dataclass
class RecordingChannel:
    """Wraps another channel and keeps an auditable log of every exchange."""

    inner: HumanChannel
    log_path: Path | None = None
    name: str = "recording"
    exchanges: list[tuple[Question, Answer]] = field(default_factory=list)

    @property
    def available(self) -> bool:
        """A wrapper is only as available as the channel it wraps."""
        return bool(getattr(self.inner, "available", True))

    def ask(self, question: Question) -> Answer:
        answer = self.inner.ask(question)
        self.exchanges.append((question, answer))
        if self.log_path is not None:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as handle:
                handle.write(
                    json.dumps(
                        {
                            "agent": question.agent_name,
                            "task_id": question.task_id,
                            "question": question.text,
                            "reason": question.reason,
                            "critical": question.critical,
                            "options": list(question.options),
                            "answer": answer.text,
                            "answered_by": answer.answered_by,
                            "at": answer.at,
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                    )
                    + "\n"
                )
        return answer


# ---------------------------------------------------------------------------
# when to ask
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ApprovalPolicy:
    """Decides whether an action needs a human before it runs.

    Deliberately conservative in one direction and permissive in the other: it
    asks before *irreversible or outward-facing* actions, and stays out of the
    way for everything that only touches the agent's own workspace. Asking too
    often is its own failure mode -- an agent that interrupts for every file
    write trains its operator to approve without reading.
    """

    critical_tools: frozenset[str] = frozenset({"git", "run_command"})
    critical_actions: frozenset[str] = frozenset({"push"})
    #: Shell fragments that make a ``run_command`` irreversible or
    #: outward-facing, so it is worth interrupting for.
    #:
    #: Until this existed the policy only ever fired on ``git push``: the
    #: ``critical_tools`` branch returned False unconditionally, so an agent
    #: could run ``rm -rf`` or ``sudo`` with no human in the loop at all. The
    #: list is deliberately short and about *consequences*, not about tools --
    #: plain `ls`, `cat` and `python3` are not interruptible, because a policy
    #: that asks constantly trains its operator to approve without reading.
    irreversible_commands: tuple[str, ...] = (
        r"\brm\b",
        r"\brmdir\b",
        r"\bdd\b",
        r"\btruncate\b",
        r"\bmkfs\b",
        r"\bsudo\b",
        r"\bsu\b",
        r"\bchown\b",
        r"\bchmod\b",
        r"\bkill(all)?\b",
        r"git\s+push",
        r"\bssh\b",
        r"\bscp\b",
        r"\bnc\b",
        r"\|\s*(sh|bash)\b",
    )
    ask_on_ambiguity: bool = True
    max_questions_per_task: int = 3

    def needs_approval(self, tool_name: str, args: dict) -> tuple[bool, str]:
        action = str(args.get("action", "")).lower()
        if action and action in self.critical_actions:
            return True, f"{tool_name} {action} is irreversible or outward-facing"
        if tool_name == "run_command":
            argv = args.get("argv") or ()
            command = " ".join(str(part) for part in argv)
            for pattern in self.irreversible_commands:
                if re.search(pattern, command):
                    return True, f"command matches {pattern!r}: {command[:80]}"
        return False, ""

    def exhausted(self, asked_so_far: int) -> bool:
        return asked_so_far >= self.max_questions_per_task


# ---------------------------------------------------------------------------
# convenience
# ---------------------------------------------------------------------------
def make_channel(kind: str, **kwargs) -> HumanChannel:
    """Build a channel by name: ``console``, ``scripted`` or ``none``."""
    if kind == "console":
        return ConsoleChannel(**kwargs)
    if kind == "scripted":
        return ScriptedChannel(**kwargs)
    if kind == "none":
        return UnavailableChannel()
    raise ValueError(f"unknown channel kind: {kind!r}")


def describe_channels() -> list[dict]:
    return [
        {"name": "console", "behaviour": "blocks on stdin; for interactive demos"},
        {"name": "scripted", "behaviour": "deterministic replies; for tests"},
        {"name": "unavailable", "behaviour": "refuses instead of hanging"},
    ]
