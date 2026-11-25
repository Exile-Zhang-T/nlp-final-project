"""A single agent: model call, tool use, memory retrieval, workspace writes.

The agent loop is deliberately small and fully observable:

1. Assemble the system prompt from three sources -- the fixed contract, the
   tool registry's own description, and whatever memory and room history are
   relevant. Deriving the tool section from the registry means a new tool is
   described to the model automatically and can never drift out of sync.
2. Ask the model for one :class:`~agentevo.llm.Action`.
3. Run the requested tool through the registry, which enforces policy
   (network, human approval, external writes, sandbox allow-list) before the
   tool body executes.
4. Verify the workspace, record an episode, and write feedback for whatever
   memory was offered.

Malformed model output is retried a bounded number of times and counted as a
retry, so a flaky model degrades the metrics rather than crashing the run.
"""

from __future__ import annotations

import json
import contextlib
import time
from dataclasses import dataclass, field, asdict
from typing import Callable, Literal

from . import diagnostics as diag
from .errors import MalformedResponse, WorkspaceEscape
from .evolution import SAMPLE_LIMIT
from .hitl import ApprovalPolicy, HumanChannel, Question
from .llm import Action, LLM, Message, parse_action
from .memory import AgentMemory, Episode, Recalled
from .progress import NoProgressController
from .room import Room
from .sandbox import Sandbox, DockerSandbox
from .team import Team
from .tools import ToolContext, ToolRegistry, default_tools
from .trace import Tracer
from .workspace import Workspace

Outcome = Literal["success", "partial", "failure"]

MAX_IDENTICAL_FAILURES = 2
"""How many times the same failing call is allowed before the loop says so.

The round-4 traces are the reason this exists. One agent spent its entire
12-step budget reading files one at a time out of a cluttered workspace and
never wrote anything: every individual call succeeded, the *approach* did not.
A local step repeated identically is the signal that the plan is wrong, and
nothing in the loop was looking for it.
"""

STUCK_NUDGE = (
    "You have now made the same call {count} times and it keeps failing. "
    "Repeating it will not work. Change approach: use a different tool, or the "
    "same tool with different arguments."
)

MAX_EMPTY_SEARCHES = 3
MAX_TASK_SEARCHES = 12
MAX_TASK_FETCHES = 8
EXPLORATION_CHECK_INTERVAL = 5
EXPLORATION_TOOLS = frozenset({"read_file", "list_files", "search_files", "web_search"})
ARTIFACT_TOOLS = frozenset({"append_file", "delete_file", "submit_artifact", "write_file"})

EMPTY_SEARCH_NUDGE = (
    "The last {count} web searches produced no new results. Stop looking for "
    "optional material or unavailable quotes. Use the sources already found, "
    "state any uncertainty explicitly, and write and register the deliverable now."
)

SEARCH_BUDGET_NUDGE = (
    "The per-task web-search budget ({count}) is exhausted. Further web_search "
    "calls will be refused. Stop researching and write/register the deliverable "
    "using the evidence already collected."
)

FETCH_BUDGET_NUDGE = (
    "The per-task URL-fetch budget ({count}) is exhausted. Further fetch_url "
    "calls will be refused. Use the evidence already saved in the workspace "
    "and submit the verification result now."
)

SYSTEM_PROMPT_TEMPLATE = """You are one agent inside a multi-agent team.

You work ONLY inside your own private workspace. Every path you pass to a tool
must be relative to that workspace (for example `notes.md`). Absolute paths and
`..` are rejected by the sandbox.

Plain text only: `.md` and `.txt`. Never produce PDF, DOCX or PPT content.
For file writes, put at most 6000 characters in one `write_file` or
`append_file` action; use `append_file` for subsequent chunks.

If the task is ambiguous, or you are about to do something irreversible, use
`ask_user` to check with the human instead of guessing.

Reply with exactly one JSON object and nothing else:
  {"thought": "<why>", "tool": "<tool name>", "args": {...}}
or, when the task is finished:
  {"thought": "<why>", "final": "<short summary of what you produced>"}

__TOOLS__
"""

#: Substituted with :meth:`ToolRegistry.describe`. A plain string replace is
#: used rather than ``str.format`` because the prompt legitimately contains JSON
#: examples, and escaping every brace would make it unreadable.
TOOLS_PLACEHOLDER = "__TOOLS__"


def build_system_prompt(tools: ToolRegistry) -> str:
    """The fixed contract plus the registry's own description of its tools."""
    return SYSTEM_PROMPT_TEMPLATE.replace(TOOLS_PLACEHOLDER, tools.describe())


# Kept for callers that import the constant; reflects the default tool set.
SYSTEM_PROMPT = build_system_prompt(default_tools(with_web=False))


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
    human_questions: int = 0
    sandbox_backend: str = ""
    backend: str = ""
    step_budget: int = 0
    steps_used: int = 0
    unread_messages: int = 0
    #: Characters of recalled experience injected into this run's prompt. The
    #: item count says whether memory fired; this says what it cost. Memory is
    #: not free in a real model -- it occupies context and the model has to read
    #: it -- so the ablation needs a number for it rather than treating the
    #: effect as pure gain.
    recall_chars: int = 0
    #: Tokens this run actually spent, when the backend reports them.
    #:
    #: Without these three numbers a team-size comparison is not a comparison:
    #: a team of four gets four budgets unless the total is held equal, so the
    #: usual "more agents are better" result cannot be told apart from "more
    #: tokens are better". The deterministic mock reports nothing, so these stay
    #: zero there -- which is itself informative: a mock run's cost is not a
    #: measurement of anything.
    prompt_tokens: int = 0
    completion_tokens: int = 0
    llm_calls: int = 0
    artifact_samples: dict[str, str] = field(default_factory=dict)
    registry_skills: list[dict] = field(default_factory=list)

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
            human_questions=self.human_questions,
            tool_calls=[
                {"tool": inv.tool, "args": inv.args, "ok": inv.ok, "error": inv.error}
                for inv in self.invocations
            ],
            artifacts=list(self.artifacts),
            artifact_samples=dict(self.artifact_samples),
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
        tools: ToolRegistry | None = None,
        sandbox: Sandbox | None = None,
        human: HumanChannel | None = None,
        room: Room | None = None,
        approval: ApprovalPolicy | None = None,
        allow_network: bool = False,
        allow_git_push: bool = False,
        repo_root=None,
        search=None,
        fetch=None,
        max_steps: int = 12,
        max_retries: int = 2,
        include_room: bool = True,
        include_inbox: bool = True,
        team: Team | None = None,
        tracer: Tracer | None = None,
        room_sham: bool = False,
        room_blank: bool = False,
        room_stalled: bool = False,
        room_compact: int = 0,
        system_note: str = "",
        system_notes: dict[str, str] | None = None,
        memory_top_k: int = 3,
        skill_snapshot=None,
        skill_feedback=None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.name = name
        self.llm = llm
        self.workspace = workspace
        self.memory = memory
        self.tools = tools if tools is not None else default_tools()
        self.sandbox = sandbox if sandbox is not None else DockerSandbox()
        self.human = human
        self.room = room
        self.approval = approval if approval is not None else ApprovalPolicy()
        self.allow_network = allow_network
        self.allow_git_push = allow_git_push
        self.repo_root = repo_root
        self.search = search
        self.fetch = fetch
        self.max_steps = max_steps
        self.max_retries = max_retries
        # Group chat is a live transfer channel: anything an agent broadcasts is
        # read by every other agent on their next turn. That is the topology
        # requirement 2.1 asks for, but it also means an experiment that wants
        # to attribute an effect to *distilled* memory has to be able to hold
        # this channel still. ``include_room=False`` is that control.
        self.include_room = include_room
        # The mailbox is the private half of requirement 2.1. It is drained at
        # the start of each sub-task and acknowledged as it is read, so a
        # message is delivered exactly once and an agent that was offline when
        # it was sent still receives it when it next wakes.
        self.include_inbox = include_inbox
        self.team = team
        self.tracer = tracer
        #: Replace the group-chat transcript with one of the same shape and
        #: length but no content.
        #:
        #: The placebo arm for the room ablation. "Turning the room off" changes
        #: two things at once -- the information and the number of tokens -- so
        #: a drop in either direction cannot be attributed. A sham transcript
        #: holds the tokens and the shape fixed and removes only the meaning.
        self.room_sham = room_sham
        #: Even less than the sham: a block of the same length with no
        #: structure at all -- no participant list, no ``[seq] sender:``
        #: prefixes. If completion survives this, then whatever the room was
        #: providing was not information and not structure, only "there is a
        #: block of text here", and calling it coordination would be wrong.
        self.room_blank = room_blank
        #: A structured transcript of the same length in which every line says
        #: "blocked; no change; waiting". If this still helps, the effect is the
        #: frame (participants/sequence), not a progress signal.
        self.room_stalled = room_stalled
        #: Truncate each transcript line to this many characters, keeping the
        #: structure. The four-arm result said the shape is what does the work
        #: and the content is not; this is that claim turned into a setting.
        self.room_compact = room_compact
        #: Appended to the system prompt. Used to test whether an instruction
        #: can substitute for a hard tool constraint -- prompts are cheap to add
        #: and easy to ignore, which is exactly the question.
        self.system_note = system_note
        #: Per-family overrides. A note-taking task and a data-extraction task
        #: can need opposite procedures under the same step budget; one global
        #: note cannot give both.
        self.system_notes = dict(system_notes or {})
        #: How many recalled lessons/skills may enter one prompt. Retrieval
        #: ranks by similarity * weight, but three paraphrases of the same
        #: lesson can crowd out the one instruction that matters.
        self.memory_top_k = max(0, int(memory_top_k))
        self.skill_snapshot = skill_snapshot
        self.skill_feedback = skill_feedback
        self._clock = clock
        self._last_action_error = ""

    # -- public API --------------------------------------------------------
    def run(
        self,
        *,
        task_id: str,
        task_family: str,
        description: str,
        verify: Callable[[Workspace], tuple[bool, float, str]],
        use_memory: bool = True,
        board_task_id: str = "",
        max_steps: int | None = None,
        deadline_sec: float | None = None,
        room_compact: int | None = None,
        memory_top_k: int | None = None,
    ) -> AgentResult:
        """Execute one task and judge the result with ``verify``."""
        started = self._clock()
        usage_before = _usage_of(self.llm)
        step_budget = self.max_steps if max_steps is None else int(max_steps)
        if step_budget < 1:
            raise ValueError("max_steps must be positive")
        if deadline_sec is not None:
            if isinstance(deadline_sec, bool) or not isinstance(deadline_sec, (int, float)):
                raise ValueError("deadline_sec must be a positive number")
            deadline_sec = float(deadline_sec)
            if deadline_sec <= 0:
                raise ValueError("deadline_sec must be a positive number")
        deadline_at = None if deadline_sec is None else started + deadline_sec
        context_limit = (
            self.room_compact if room_compact is None else int(room_compact)
        )
        recall_k = self.memory_top_k if memory_top_k is None else int(memory_top_k)
        recalled: list[Recalled] = []
        if use_memory and self.memory is not None:
            recalled = self.memory.retrieve(
                description, task_family=task_family, k=recall_k
            )

        # Private messages that arrived while this agent was busy or offline.
        # Reading them is what acknowledges them, so delivery happens exactly
        # once even though the mailbox is durable across restarts.
        inbox: list[Message] = []
        if self.include_inbox and self.team is not None:
            try:
                inbox = self.team.inbox(self.name)
                for message in inbox:
                    self.team.acknowledge(self.name, message.message_id)
            except Exception:  # a mailbox problem must not abort the sub-task
                inbox = []

        # What each file looked like before the run, so `artifacts` can mean
        # "what this run wrote" rather than "everything in the workspace".
        # Comparing modification times rather than mere presence matters
        # because a family whose tasks all write the same filename would
        # otherwise register only the first one.
        before = _fingerprint(self.workspace)

        recalled_block = (
            self.memory.render_for_prompt(recalled)
            if self.memory is not None and recalled
            else ""
        )
        registry_matches = (
            self.skill_snapshot.retrieve(
                description,
                task_family=task_family,
                tools=set(self.tools.names()),
                model=getattr(self.llm, "model", None) or None,
                k=recall_k,
            )
            if self.skill_snapshot is not None
            else []
        )
        registry_block = (
            self.skill_snapshot.render_for_prompt(registry_matches)
            if self.skill_snapshot is not None
            else ""
        )
        messages = self._initial_messages(
            task_family,
            description,
            recalled,
            inbox,
            recalled_block,
            registry_block,
            room_compact=context_limit,
        )
        invocations: list[ToolInvocation] = []
        failure_counts: dict[str, int] = {}
        empty_searches = 0
        search_calls = 0
        fetch_calls = 0
        exploration_streak = 0
        progress_guard = NoProgressController()
        native_fallback_used = False
        retries = 0
        questions_asked = 0
        steps_used = 0
        answer = ""
        error: str | None = None
        outcome: Outcome = "failure"
        score = 0.0

        try:
            for step in range(step_budget):
                if deadline_at is not None and self._clock() >= deadline_at:
                    error = f"deadline exceeded after {deadline_sec:g}s"
                    break
                steps_used = step + 1
                with self._span("model", task_id=task_id, family=task_family):
                    remaining = step_budget - step
                    reminders = []
                    if exploration_streak and exploration_streak % EXPLORATION_CHECK_INTERVAL == 0:
                        notice = (
                            f"Progress check: your last {exploration_streak} tool calls only "
                            "inspected files or searched for information. Use the evidence "
                            "collected to advance the next acceptance criterion. If further "
                            "inspection is necessary, target a specific missing fact."
                        )
                        reminders.append(notice)
                        diag.record("member_progress_check", agent=self.name, task_id=task_id,
                                    step=step + 1, exploration_calls=exploration_streak, message=notice)
                    if remaining * 2 < step_budget:
                        reminders.append(
                            f"Remaining action budget: {remaining} of {step_budget} "
                            "model turns, including this one. Allow time for "
                            "verification, artifact submission and finishing."
                        )
                    request = messages
                    if reminders:
                        request = [
                            Message(role="system", content="\n".join([messages[0].content, *reminders])),
                            *messages[1:],
                        ]
                    action = self._ask(request)
                if action is None:
                    exploration_streak = 0
                    retries += 1
                    if retries > self.max_retries:
                        error = "model kept returning malformed output"
                        break
                    if (
                        not native_fallback_used
                        and getattr(self.llm, "native_tools", False)
                        and _disable_native_tools(self.llm)
                    ):
                        native_fallback_used = True
                        diag.record(
                            "native_tool_fallback",
                            agent=self.name,
                            task_id=task_id,
                        )
                    truncated = "truncat" in self._last_action_error.casefold()
                    repair_text = (
                        "Your previous reply was truncated at the completion limit. "
                        "Do not emit a whole long document in one action. Reply with "
                        "exactly ONE JSON object containing a write_file or "
                        "append_file chunk of at most 6000 characters; use "
                        "append_file for the remaining chunks."
                        if truncated
                        else (
                            "Your previous reply was invalid. Return exactly ONE native "
                            "function call with schema-valid arguments, or finish_task "
                            "when done; no text JSON or DSML."
                            if getattr(self.llm, "native_tools", False)
                            else "Your previous reply could not be parsed. Reply with "
                            "exactly one JSON object containing either tool and args or "
                            "final."
                        )
                    )
                    messages.append(
                        Message(
                            role="user",
                            content=repair_text,
                        )
                    )
                    continue

                if action.is_final:
                    answer = action.final or ""
                    break
                if deadline_at is not None and self._clock() >= deadline_at:
                    error = f"deadline exceeded after {deadline_sec:g}s"
                    break

                with self._span(
                    f"tool:{action.tool or 'final'}",
                    task_id=task_id,
                    agent=self.name,
                ):
                    diag.record("tool_started", agent=self.name, task_id=task_id, action=action)
                    if (
                        action.tool == "web_search"
                        and search_calls >= MAX_TASK_SEARCHES
                    ):
                        invocation = ToolInvocation(
                            tool="web_search",
                            args=action.args,
                            ok=False,
                            error=(
                                f"per-task search budget exhausted "
                                f"({MAX_TASK_SEARCHES}); write the deliverable now"
                            ),
                        )
                        asked = False
                    elif (
                        action.tool == "fetch_url"
                        and fetch_calls >= MAX_TASK_FETCHES
                    ):
                        invocation = ToolInvocation(
                            tool="fetch_url",
                            args=action.args,
                            ok=False,
                            error=(
                                f"per-task fetch budget exhausted "
                                f"({MAX_TASK_FETCHES}); use saved evidence and submit now"
                            ),
                        )
                        asked = False
                    else:
                        invocation, asked = self._execute(
                            action,
                            task_id=task_id,
                            questions_asked=questions_asked,
                            board_task_id=board_task_id,
                        )
                        if action.tool == "web_search":
                            search_calls += 1
                        elif action.tool == "fetch_url":
                            fetch_calls += 1
                if asked:
                    questions_asked += 1
                diag.record("tool_result", agent=self.name, task_id=task_id, invocation=invocation)
                invocations.append(invocation)
                if invocation.ok and invocation.tool in EXPLORATION_TOOLS:
                    exploration_streak += 1
                else:
                    exploration_streak = 0
                messages.append(
                    Message(
                        role="assistant",
                        content=_render_action(action),
                        reasoning_content=(
                            getattr(self.llm, "last_reasoning_content", "") or ""
                        ),
                    )
                )
                messages.append(
                    Message(role="user", content=_render_tool_result(invocation))
                )
                if invocation.ok and action.tool == "submit_artifact":
                    messages.append(
                        Message(
                            role="user",
                            content=(
                                "Artifact registered. Register the remaining "
                                "deliverables as soon as each is complete. If you "
                                "edit this path again, call submit_artifact after "
                                "the final edit; do not keep polishing a snapshot "
                                "that the host has already accepted."
                            ),
                        )
                    )
                progress = progress_guard.observe(
                    invocation.tool,
                    invocation.args,
                    ok=invocation.ok,
                    output=invocation.output,
                    artifact_changed=(
                        invocation.ok and invocation.tool in ARTIFACT_TOOLS
                    ),
                )
                if progress == "nudge":
                    messages.append(
                        Message(
                            role="user",
                            content=(
                                "No measurable progress is accumulating. Stop repeating "
                                "small inspection commands. Write one verification script "
                                "or deliverable, run it once, and submit the result. If the "
                                "required evidence or network access is unavailable, report "
                                "the exact blocker."
                            ),
                        )
                    )
                    diag.record(
                        "no_progress_nudge",
                        agent=self.name,
                        task_id=task_id,
                        streak=progress_guard.streak,
                    )
                elif progress == "stop":
                    error = (
                        "no measurable progress after "
                        f"{progress_guard.streak} consecutive tool calls"
                    )
                    diag.record(
                        "no_progress_stop",
                        agent=self.name,
                        task_id=task_id,
                        streak=progress_guard.streak,
                    )
                    break
                stuck = _repeat_failure(failure_counts, action, invocation)
                if stuck is not None:
                    # Say it once per threshold crossing, not on every repeat:
                    # a nagging loop wastes the same budget it is trying to save.
                    messages.append(
                        Message(
                            role="user", content=STUCK_NUDGE.format(count=stuck)
                        )
                    )
                if action.tool == "web_search":
                    if _search_had_no_results(invocation):
                        empty_searches += 1
                    else:
                        empty_searches = 0
                    if (
                        empty_searches
                        and empty_searches % MAX_EMPTY_SEARCHES == 0
                    ):
                        messages.append(
                            Message(
                                role="user",
                                content=EMPTY_SEARCH_NUDGE.format(
                                    count=empty_searches
                                ),
                            )
                        )
                else:
                    empty_searches = 0
                if action.tool == "web_search" and search_calls == MAX_TASK_SEARCHES:
                    messages.append(
                        Message(
                            role="user",
                            content=SEARCH_BUDGET_NUDGE.format(
                                count=MAX_TASK_SEARCHES
                            ),
                        )
                    )
                if action.tool == "fetch_url" and fetch_calls == MAX_TASK_FETCHES:
                    messages.append(
                        Message(
                            role="user",
                            content=FETCH_BUDGET_NUDGE.format(
                                count=MAX_TASK_FETCHES
                            ),
                        )
                    )
            else:
                error = f"hit the {step_budget}-step budget without finishing"
        except WorkspaceEscape as exc:  # defensive: the tool layer already guards
            diag.failure("agent_execution", exc, agent=self.name, task_id=task_id)
            error = f"workspace escape: {exc}"
        except Exception as exc:  # a tool or model failure must not kill the run
            diag.failure("agent_execution", exc, agent=self.name, task_id=task_id)
            error = f"{type(exc).__name__}: {exc}"

        ok, score, detail = False, 0.0, ""
        try:
            if getattr(verify, "capture_execution", False):
                verify.execution_evidence = [asdict(item) for item in invocations]
            ok, score, detail = verify(self.workspace)
        except Exception as exc:
            diag.failure("agent_verification", exc, agent=self.name, task_id=task_id)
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
            artifacts=_touched(self.workspace, before),
            recalled=recalled,
            invocations=invocations,
            error=error,
            escape_attempts=self.workspace.escape_count,
            human_questions=questions_asked,
            sandbox_backend=getattr(self.sandbox, "name", "unknown"),
            backend=getattr(self.llm, "name", "unknown"),
            step_budget=step_budget,
            steps_used=steps_used,
            unread_messages=len(inbox),
            recall_chars=len(recalled_block),
            prompt_tokens=max(0, _usage_of(self.llm)[0] - usage_before[0]),
            completion_tokens=max(0, _usage_of(self.llm)[1] - usage_before[1]),
            llm_calls=max(0, _usage_of(self.llm)[2] - usage_before[2]),
            registry_skills=[
                {
                    "skill_id": item.skill_id,
                    "variant": item.variant,
                }
                for item in registry_matches
            ],
        )

        # Keep a truncated copy of what was produced. Distillation needs to
        # compare successes with failures on *content*, not only on which tools
        # ran, and the workspace may be overwritten by a later task.
        samples: dict[str, str] = {}
        for relative in result.artifacts:
            try:
                samples[relative] = self.workspace.read(relative)[:SAMPLE_LIMIT]
            except Exception:
                continue
        result.artifact_samples = samples

        if self.skill_feedback is not None and self.skill_snapshot is not None:
            for item in registry_matches:
                try:
                    self.skill_feedback.record(
                        item.skill_id,
                        variant=item.variant,
                        registry_commit=self.skill_snapshot.commit,
                        task_family=task_family,
                        task_id=task_id,
                        used=True,
                        success=result.outcome == "success",
                        failure_class=(
                            None
                            if result.outcome == "success"
                            else "task_failed"
                        ),
                    )
                except Exception as exc:
                    diag.failure(
                        "skill_feedback",
                        exc,
                        agent=self.name,
                        task_id=task_id,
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
                store = getattr(item, "store", "own")
                if item.kind == "lesson":
                    self.memory.record_feedback(  # type: ignore[call-arg]
                        item.ref_id, success=success, store=store
                    )
                else:
                    self.memory.record_skill_outcome(  # type: ignore[call-arg]
                        item.ref_id, success=success, store=store
                    )
            except Exception:
                # Feedback is bookkeeping; it must never fail a task.
                continue

    # -- internals ---------------------------------------------------------
    def _initial_messages(
        self,
        task_family: str,
        description: str,
        recalled: list[Recalled],
        inbox: list[Message] | None = None,
        recalled_block: str = "",
        registry_block: str = "",
        room_compact: int | None = None,
    ) -> list[Message]:
        system = build_system_prompt(self.tools)
        note = self.system_notes.get(task_family, self.system_note)
        if note:
            system = f"{system}\n{note.strip()}\n"
        if self.room is not None and self.include_room:
            room_limit = self.room_compact if room_compact is None else room_compact
            view = self.room.render_for(
                self.name, content_limit=room_limit or None
            )
            if self.room_blank:
                view = _blank_block(len(view))
            elif self.room_sham:
                view = _sham_transcript(view)
            elif self.room_stalled:
                view = _stalled_transcript(view)
            if view:
                system = f"{system}\n{view}\n"
        if inbox:
            # Private traffic is deliberately rendered *after* the room and
            # labelled, so an agent can tell what the whole team saw apart from
            # what was said to it alone.
            lines = ["Private messages addressed to you:"]
            lines += [f"- [{m.message_id}] from {m.sender}: {m.content}" for m in inbox]
            system = f"{system}\n" + "\n".join(lines) + "\n"
        if not recalled_block and self.memory is not None and recalled:
            # Direct callers (tests, tooling) may pass `recalled` without the
            # pre-rendered block; render it here so the prompt is the same.
            recalled_block = self.memory.render_for_prompt(recalled)
        if recalled_block:
            system = f"{system}\n{recalled_block}\n"
        if registry_block:
            system = f"{system}\n{registry_block}\n"
        return [
            Message(role="system", content=system),
            Message(role="user", content=f"Task family: {task_family}\n{description}"),
        ]

    def _ask(self, messages: list[Message]) -> Action | None:
        """Call the model; return ``None`` when the reply cannot be parsed."""
        raw = None
        self._last_action_error = ""
        try:
            raw = diag.complete(self.llm, messages, phase="worker", agent=self.name, action_registry=self.tools)
            return parse_action(raw)
        except MalformedResponse as exc:
            self._last_action_error = str(exc)
            diag.failure("action_parsing", exc, agent=self.name, raw=raw)
            return None

    def _span(self, name: str, **fields):
        """Time this step, when the scenario is tracing.

        A no-op context manager when there is no tracer, so the default path
        stays exactly what it was: observability that changes the run it is
        observing is not observability.
        """
        if self.tracer is None:
            return contextlib.nullcontext()
        # The agent's own name is the default label, and a call site that has
        # something more specific to say wins. Passing both was a TypeError the
        # mock runs surfaced as "40/40 tasks failed" -- which is exactly the
        # kind of thing a silent except would have hidden, and the reason the
        # error string is recorded on every run record.
        fields.setdefault("agent", self.name)
        return self.tracer.span(name, **fields)

    def _tool_context(
        self, task_id: str, questions_asked: int, board_task_id: str = ""
    ) -> ToolContext:
        """Build the per-call context, binding the human and team channels."""

        def ask_human(question_text: str) -> str:
            channel = self.human
            if channel is None:
                return "no human is available; proceed only if the action is reversible"
            question = Question(
                agent_name=self.name,
                task_id=task_id,
                text=question_text,
                reason="agent asked before acting",
                critical=True,
            )
            return channel.ask(question).text

        def broadcast(text: str) -> None:
            if self.room is not None:
                self.room.post(self.name, text, kind="chat")

        def direct_message(target: str, content: str) -> str:
            if self.team is None:
                raise RuntimeError("no mailbox attached to this run")
            return self.team.send(self.name, target, content).status

        # -- the shared board, as an agent sees it -------------------------
        #
        # These four are the requirement-2.1 path that did not exist: before
        # them the board was reachable only by the Lead, so a teammate could be
        # handed work but could not look at the queue, take something from it,
        # or pass work on. Everything here is deliberately narrow -- the agent
        # gets the board, not the team.
        def board_list() -> str:
            if self.team is None:
                raise RuntimeError("no task board attached to this run")
            tasks = self.team.list_tasks()
            if not tasks:
                return "the board is empty"
            lines = []
            for task in tasks:
                blocked = [
                    dep
                    for dep in task.deps
                    if self.team.get_task(dep).status != "done"
                ]
                mark = "blocked on " + ", ".join(blocked) if blocked else "ready"
                owner = task.owner or "unclaimed"
                produced = (
                    " | " + ", ".join(f"{k}={v}" for k, v in sorted(task.result.items()))
                    if task.result
                    else ""
                )
                lines.append(
                    f"{task.task_id} [{task.status}] {task.title} "
                    f"- {owner} - {mark}{produced}"
                )
            ready = [
                task.task_id
                for task in tasks
                if task.status == "open" and self.team.dependencies_met(task.task_id)
            ]
            if ready:
                lines.append("unclaimed and ready: " + ", ".join(ready))
            return "\n".join(lines)

        def board_claim(task_id: str) -> str:
            if self.team is None:
                raise RuntimeError("no task board attached to this run")
            task = self.team.claim_available(task_id, self.name)
            return f"claimed {task.task_id} ({task.title}); it is now {task.status}"

        def board_settle(task_id: str, complete: bool) -> str:
            if self.team is None:
                raise RuntimeError("no task board attached to this run")
            board_task = self.team.get_task(task_id)
            if complete:
                task = self.team.complete(
                    task_id, self.name, expected_revision=board_task.revision
                )
                return f"marked {task.task_id} done"
            task = self.team.release(
                task_id, self.name, expected_revision=board_task.revision
            )
            return f"released {task.task_id} back to the board ({task.status})"

        def board_add(title: str, details: str, deps: list[str]) -> str:
            if self.team is None:
                raise RuntimeError("no task board attached to this run")
            task = self.team.add_task(title, details=details, deps=tuple(deps))
            return (
                f"added {task.task_id} ({task.title}); it is open for anyone to claim"
            )

        def board_result(task_id: str, result: dict[str, str]) -> str:
            if self.team is None:
                raise RuntimeError("no task board attached to this run")
            if not task_id:
                # The agent usually does not know its own board id: the
                # orchestrator created it, and the spec id it was given is a
                # different string. "The task I am holding right now" is the
                # unambiguous answer, and asking a model to look it up first
                # would waste a step on bookkeeping.
                held = [
                    task
                    for task in self.team.list_tasks()
                    if task.owner == self.name and task.status == "in_progress"
                ]
                if len(held) != 1:
                    raise RuntimeError(
                        f"cannot tell which task you mean: you hold {len(held)}"
                    )
                task_id = held[0].task_id
            board_task = self.team.get_task(task_id)
            task = self.team.set_result(
                task_id,
                self.name,
                {str(k): str(v) for k, v in result.items()},
                expected_revision=board_task.revision,
            )
            fields = ", ".join(f"{k}={v}" for k, v in sorted(task.result.items()))
            return f"published {task.task_id}: {fields}"

        return ToolContext(
            agent_name=self.name,
            workspace=self.workspace,
            sandbox=self.sandbox,
            allow_network=self.allow_network,
            allow_git_push=self.allow_git_push,
            ask_human=ask_human if self.human is not None else None,
            human_available=bool(getattr(self.human, "available", True)),
            broadcast=broadcast if self.room is not None else None,
            direct_message=direct_message if self.team is not None else None,
            board_list=board_list if self.team is not None else None,
            board_claim=board_claim if self.team is not None else None,
            board_settle=board_settle if self.team is not None else None,
            board_add=board_add if self.team is not None else None,
            board_result=board_result if self.team is not None else None,
            repo_root=self.repo_root,
            search=self.search,
            fetch=self.fetch,
            extra={
                "submit_artifact": getattr(self, "submit_artifact", None),
                "read_human_message": getattr(self, "read_human_message", None),
                "read_message": lambda channel, mid, offset, limit: (self.room if channel == "room" else self.team).read_message(self.name, mid, offset, limit),
                "task_id": task_id,
                "questions_asked": questions_asked,
                # The board's id for the work item this run was handed. Unlike
                # ``task_id`` (the spec id), this is what lets the board tools
                # refuse work that is not this run's.
                "board_task_id": board_task_id,
            },
        )

    def _execute(
        self,
        action: Action,
        *,
        task_id: str,
        questions_asked: int,
        board_task_id: str = "",
    ) -> tuple[ToolInvocation, bool]:
        """Run one tool call. Returns the invocation and whether a human was asked."""
        tool = action.tool or ""
        args = action.args
        asked = False
        ctx = self._tool_context(task_id, questions_asked, board_task_id)

        needs_approval, reason = self.approval.needs_approval(tool, args)
        if needs_approval:
            # The gate fails *closed*. It used to fall through and run the
            # action whenever it could not ask: once the sub-task's question
            # budget was spent, and whenever no channel was attached at all.
            # Nobody being there, or a human saying "no" until the budget ran
            # out, must not be read as consent for the next `rm`.
            if self.approval.exhausted(questions_asked):
                return (
                    ToolInvocation(
                        tool,
                        args,
                        False,
                        error=(
                            "refused without running: this action needs human "
                            "approval, but the "
                            f"{self.approval.max_questions_per_task}-question "
                            "budget for this sub-task is already spent"
                        ),
                    ),
                    asked,
                )
            if ctx.ask_human is None:
                return (
                    ToolInvocation(
                        tool,
                        args,
                        False,
                        error=(
                            "refused without running: this action needs human "
                            "approval and no human channel is attached"
                        ),
                    ),
                    asked,
                )
            if not ctx.human_available:
                return (
                    ToolInvocation(
                        tool,
                        args,
                        False,
                        error=(
                            "refused without running: this action needs human "
                            "approval, but the attached channel reports that "
                            "nobody is listening"
                        ),
                    ),
                    asked,
                )
            verdict = ctx.ask_human(
                f"approve one-shot action: {tool} {args.get('action', '')}? ({reason})"
            )
            asked = True
            if str(verdict).strip().lower() not in {"y", "yes", "ok", "approve", "1"}:
                return (
                    ToolInvocation(
                        tool,
                        args,
                        False,
                        error=f"human declined the action: {verdict!r}",
                    ),
                    asked,
                )

        try:
            # No second build. There used to be one here, and it dropped the
            # board task id the first build had -- which is how a scoping rule
            # that looked correct became a no-op at run time while its unit test
            # passed. One context per call means the two cannot drift.
            result = self.tools.run(tool, args, ctx)
            # Only a question that actually reached a human counts. A refused
            # call (no channel attached) must not inflate the metric, or the
            # report would claim the agent consulted someone it never reached.
            if tool == "ask_user" and result.ok:
                asked = True
            return (
                ToolInvocation(
                    tool, args, result.ok, output=result.output, error=result.error
                ),
                asked,
            )
        except WorkspaceEscape as exc:
            return ToolInvocation(tool, args, False, error=str(exc)), asked
        except FileNotFoundError as exc:
            return ToolInvocation(tool, args, False, error=str(exc)), asked
        except Exception as exc:
            return (
                ToolInvocation(tool, args, False, error=f"{type(exc).__name__}: {exc}"),
                asked,
            )


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _render_action(action: Action) -> str:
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


_SHAM_SENTENCE = (
    "routine status line; no new information for this task; continuing. "
)
_STALLED_SENTENCE = (
    "blocked; no change; waiting for input; no new result. "
)


def _sham_transcript(view: str) -> str:
    """Same shape, same length, no information.

    Each line keeps its ``[seq] sender:`` prefix -- so the model still sees a
    transcript of the same size and structure -- and has its content replaced by
    filler of the same length. The point is to hold the *tokens* constant while
    removing the *meaning*, which is the only way to tell "the room helped"
    apart from "having more text helped".
    """
    lines = view.splitlines()
    if not lines:
        return view
    out = [lines[0]]
    for line in lines[1:]:
        prefix, separator, content = line.partition(": ")
        if not separator:
            out.append(line)
            continue
        repeats = (len(content) // len(_SHAM_SENTENCE)) + 1
        filler = (_SHAM_SENTENCE * repeats)[: len(content)]
        out.append(f"{prefix}: {filler}")
    return "\n".join(out)


def _blank_block(length: int) -> str:
    """A block of exactly ``length`` characters with no structure at all.

    The strongest placebo: no header, no speaker names, no line breaks that
    could imply turns. It answers the question the sham cannot -- whether even
    the *shape* of a transcript is doing the work.
    """
    if length <= 0:
        return ""
    sentence = "background text with no bearing on the task. "
    repeats = (length // len(sentence)) + 1
    return (sentence * repeats)[:length]


def _stalled_transcript(view: str) -> str:
    """Same structure and length, but every line explicitly reports no progress."""
    lines = view.splitlines()
    if not lines:
        return view
    out = [lines[0]]
    for line in lines[1:]:
        prefix, separator, content = line.partition(": ")
        if not separator:
            out.append(line)
            continue
        repeats = (len(content) // len(_STALLED_SENTENCE)) + 1
        filler = (_STALLED_SENTENCE * repeats)[: len(content)]
        out.append(f"{prefix}: {filler}")
    return "\n".join(out)


def _usage_of(llm) -> tuple[int, int, int]:
    """(prompt, completion, calls) for a backend that counts tokens.

    ``RuleLLM`` and ``ScriptedLLM`` have no ``usage`` attribute, so a mock run
    reports zeros. That is deliberate rather than a gap: a deterministic mock
    does not spend tokens, and pretending it does would put a fabricated cost
    next to a real one in the same table.
    """
    usage = getattr(llm, "usage", None)
    if usage is None:
        return (0, 0, 0)
    return (
        int(getattr(usage, "prompt_tokens", 0)),
        int(getattr(usage, "completion_tokens", 0)),
        int(getattr(usage, "calls", 0)),
    )


def _outcome(ok: bool, score: float, error: str | None) -> Outcome:
    if ok:
        return "success"
    if score > 0.0:
        return "partial"
    return "failure"


def _repeat_failure(
    counts: dict[str, int], action: Action, invocation: ToolInvocation
) -> int | None:
    """Track identical failing calls; return the count at each threshold.

    The signature is the tool plus its arguments, so "read the same file again"
    and "read a different file" are different approaches. A call that succeeds
    resets nothing -- the counter is per signature, so a later failure of the
    same call still counts.
    """
    signature = json.dumps(
        {"tool": invocation.tool, "args": invocation.args}, sort_keys=True, default=str
    )
    if invocation.ok:
        return None
    counts[signature] = counts.get(signature, 0) + 1
    # Only on exact multiples, so the nudge is a signal rather than noise.
    if counts[signature] % MAX_IDENTICAL_FAILURES == 0:
        return counts[signature]
    return None


def _search_had_no_results(invocation: ToolInvocation) -> bool:
    if invocation.tool != "web_search" or not invocation.ok:
        return False
    return "no results" in str(invocation.output).casefold()


def _fingerprint(workspace: Workspace) -> dict[str, int]:
    """Modification time of every file, in nanoseconds."""
    stamps: dict[str, int] = {}
    for relative in workspace.list():
        try:
            stamps[relative] = workspace.path_of(relative).stat().st_mtime_ns
        except OSError:  # pragma: no cover - racing deletion
            continue
    return stamps


def _touched(workspace: Workspace, before: dict[str, int]) -> list[str]:
    """Files the run created or rewrote."""
    touched: list[str] = []
    for relative in workspace.list():
        try:
            stamp = workspace.path_of(relative).stat().st_mtime_ns
        except OSError:  # pragma: no cover
            continue
        if (
            before.get(relative) != stamp
            and not relative.startswith(".agentevo-research/")
        ):
            touched.append(relative)
    return sorted(touched)


def _disable_native_tools(model) -> bool:
    """Disable native tool calls through Agent/Recovering/Role wrappers."""
    current = model
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if "native_tools" in vars(current) or any(
            "native_tools" in cls.__dict__ for cls in type(current).__mro__
        ):
            current.native_tools = False
            return True
        current = getattr(current, "inner", None)
    return False
