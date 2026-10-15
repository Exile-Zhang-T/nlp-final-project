"""A single agent: model call, tool use, memory retrieval, workspace writes.

The agent loop is deliberately small and fully observable:

1. Retrieve memory relevant to the task and inject it into the system prompt.
2. Ask the model for one :class:`~agentevo.llm.Action`.
3. Either run the requested tool against the agent's own workspace, or finish.
4. Record the run as an episode so the next distillation has fresh evidence.

Malformed model output is retried a bounded number of times and counted as a
retry, so a flaky model degrades the metrics rather than crashing the run.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Literal

from .errors import MalformedResponse, WorkspaceEscape
from .llm import Action, LLM, Message, parse_action
from .memory import AgentMemory, Episode, Recalled
from .workspace import Workspace

Outcome = Literal["success", "partial", "failure"]

SYSTEM_PROMPT = """You are one agent inside a multi-agent team.

You work ONLY inside your own private workspace. Every path you pass to a tool
must be relative to that workspace (for example `notes.md`). Absolute paths and
`..` are rejected by the sandbox.

Plain text only: `.md` and `.txt`. Never produce PDF, DOCX or PPT content.

Reply with exactly one JSON object and nothing else:
  {"thought": "<why>", "tool": "<tool name>", "args": {...}}
or, when the task is finished:
  {"thought": "<why>", "final": "<short summary of what you produced>"}

Available tools:
  write_file  args: {"path": "...", "content": "..."}
  read_file   args: {"path": "..."}
  list_files  args: {"path": "."}
  delete_file args: {"path": "..."}
"""


@dataclass
class ToolSpec:
    name: str
    description: str


@dataclass
class ToolInvocation:
    tool: str
    args: dict
    ok: bool
    output: str = ""
    error: str | None = None


@dataclass
class AgentResult:
    task_id: str
    agent_id: str
    outcome: Outcome
    score: float
    answer: str
    duration_sec: float
    num_tool_calls: int
    num_retries: int
    artifacts: list[str] = field(default_factory=list)
    recalled: list[Recalled] = field(default_factory=list)
    invocations: list[ToolInvocation] = field(default_factory=list)
    error: str | None = None
    escape_attempts: int = 0

    def as_episode(self, *, task_family: str, description: str) -> Episode:
        return Episode(
            episode_id="",
            agent_id=self.agent_id,
            task_id=self.task_id,
            task_family=task_family,
            task_description=description,
            outcome=self.outcome,
            score=self.score,
            duration_sec=self.duration_sec,
            retrieved_lessons=[r.ref_id for r in self.recalled if r.kind == "lesson"],
            retrieved_skills=[r.ref_id for r in self.recalled if r.kind == "skill"],
            num_tool_calls=self.num_tool_calls,
            num_retries=self.num_retries,
            tool_calls=[
                {"tool": inv.tool, "args": inv.args, "ok": inv.ok, "error": inv.error}
                for inv in self.invocations
            ],
            artifacts=list(self.artifacts),
            error=self.error,
        )


class Agent:
    """Runs tasks, one at a time, inside its own workspace."""

    def __init__(
        self,
        name: str,
        llm: LLM,
        workspace: Workspace,
        *,
        memory: AgentMemory | None = None,
        max_steps: int = 12,
        max_retries: int = 2,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.name = name
        self.llm = llm
        self.workspace = workspace
        self.memory = memory
        self.max_steps = max_steps
        self.max_retries = max_retries
        self._clock = clock

    # -- public API --------------------------------------------------------
    def run(
        self,
        *,
        task_id: str,
        task_family: str,
        description: str,
        verify: Callable[[Workspace], tuple[bool, float, str]],
        use_memory: bool = True,
    ) -> AgentResult:
        """Execute one task and judge the result with ``verify``."""
        started = self._clock()
        recalled: list[Recalled] = []
        if use_memory and self.memory is not None:
            recalled = self.memory.retrieve(description, task_family=task_family)

        messages = self._initial_messages(task_family, description, recalled)
        invocations: list[ToolInvocation] = []
        retries = 0
        answer = ""
        error: str | None = None
        outcome: Outcome = "failure"
        score = 0.0

        try:
            for _ in range(self.max_steps):
                action = self._ask(messages, invocations)
                if action is None:
                    retries += 1
                    if retries > self.max_retries:
                        error = "model kept returning malformed output"
                        break
                    messages.append(
                        Message(
                            role="user",
                            content=(
                                "Your previous reply could not be parsed. Reply with "
                                "exactly one JSON object containing either 'tool' or "
                                "'final'."
                            ),
                        )
                    )
                    continue

                if action.is_final:
                    answer = action.final or ""
                    break

                invocation = self._execute(action)
                invocations.append(invocation)
                messages.append(
                    Message(role="assistant", content=_render_action(action))
                )
                messages.append(
                    Message(role="user", content=_render_tool_result(invocation))
                )
            else:
                error = f"hit the {self.max_steps}-step budget without finishing"
        except WorkspaceEscape as exc:  # defensive: the tool layer already guards
            error = f"workspace escape: {exc}"
        except Exception as exc:  # a tool or model failure must not kill the run
            error = f"{type(exc).__name__}: {exc}"

        ok, score, detail = False, 0.0, ""
        try:
            ok, score, detail = verify(self.workspace)
        except Exception as exc:
            detail = f"verification error: {exc}"

        outcome = _outcome(ok, score, error)
        if error is None and not ok:
            error = detail or "verification failed"

        result = AgentResult(
            task_id=task_id,
            agent_id=self.name,
            outcome=outcome,
            score=score,
            answer=answer or detail,
            duration_sec=self._clock() - started,
            num_tool_calls=len(invocations),
            num_retries=retries,
            artifacts=self.workspace.list(),
            recalled=recalled,
            invocations=invocations,
            error=error,
            escape_attempts=self.workspace.escape_count,
        )

        if self.memory is not None:
            self.memory.record_episode(
                result.as_episode(task_family=task_family, description=description)
            )
            # Close the feedback loop. Without this, weights never move and the
            # pruning rule could never fire -- the memory would only ever grow.
            self._record_feedback(recalled, result.outcome == "success")
        return result

    def _record_feedback(self, recalled: list[Recalled], success: bool) -> None:
        """Credit or blame the memory items that were offered for this task."""
        if self.memory is None:
            return
        for item in recalled:
            try:
                if item.kind == "lesson":
                    self.memory.record_feedback(item.ref_id, success=success)
                else:
                    self.memory.record_skill_outcome(item.ref_id, success=success)
            except Exception:
                # Feedback is bookkeeping; it must never fail a task.
                continue

    # -- internals ---------------------------------------------------------
    def _initial_messages(
        self,
        task_family: str,
        description: str,
        recalled: list[Recalled],
    ) -> list[Message]:
        system = SYSTEM_PROMPT
        if self.memory is not None and recalled:
            rendered = self.memory.render_for_prompt(recalled)
            if rendered:
                system = f"{system}\n{rendered}\n"
        return [
            Message(role="system", content=system),
            Message(role="user", content=f"Task family: {task_family}\n{description}"),
        ]

    def _ask(self, messages: list[Message], invocations: list[ToolInvocation]) -> Action | None:
        """Call the model; return ``None`` when the reply cannot be parsed."""
        raw = self.llm.complete(messages)
        try:
            return parse_action(raw)
        except MalformedResponse:
            return None

    def _execute(self, action: Action) -> ToolInvocation:
        tool = action.tool or ""
        args = action.args
        try:
            if tool == "write_file":
                path = str(args.get("path", "")).strip()
                content = str(args.get("content", ""))
                if not path:
                    return ToolInvocation(tool, args, False, error="write_file needs 'path'")
                self.workspace.write(path, content)
                return ToolInvocation(tool, args, True, output=f"wrote {len(content)} bytes to {path}")

            if tool == "read_file":
                path = str(args.get("path", "")).strip()
                return ToolInvocation(tool, args, True, output=self.workspace.read(path))

            if tool == "list_files":
                path = str(args.get("path", ".")).strip() or "."
                listing = self.workspace.list(path)
                return ToolInvocation(
                    tool, args, True, output="\n".join(listing) or "(empty)"
                )

            if tool == "delete_file":
                path = str(args.get("path", "")).strip()
                removed = self.workspace.delete(path)
                return ToolInvocation(
                    tool, args, True, output=f"deleted {path}" if removed else "nothing to delete"
                )

            return ToolInvocation(tool, args, False, error=f"unknown tool {tool!r}")
        except WorkspaceEscape as exc:
            return ToolInvocation(tool, args, False, error=str(exc))
        except FileNotFoundError as exc:
            return ToolInvocation(tool, args, False, error=str(exc))
        except Exception as exc:
            return ToolInvocation(tool, args, False, error=f"{type(exc).__name__}: {exc}")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _render_action(action: Action) -> str:
    import json

    payload = {"thought": action.thought}
    if action.is_final:
        payload["final"] = action.final
    else:
        payload["tool"] = action.tool
        payload["args"] = action.args
    return json.dumps(payload, ensure_ascii=False)


def _render_tool_result(invocation: ToolInvocation) -> str:
    if invocation.ok:
        return f"Tool {invocation.tool} succeeded:\n{invocation.output}"
    return f"Tool {invocation.tool} failed: {invocation.error}"


def _outcome(ok: bool, score: float, error: str | None) -> Outcome:
    if ok:
        return "success"
    if score > 0.0:
        return "partial"
    return "failure"
