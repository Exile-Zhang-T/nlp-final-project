"""The Lead: decompose a high-level goal, delegate it, then summarise.

This is the piece assignment requirement 2.1 calls *autonomous delegation*:
a human hands over one goal, and the Lead turns it into a task board entry per
sub-goal, orders them with dependencies, assigns each to the teammate whose
capability tags fit, and reports back.

Two planning paths exist, mirroring the rest of the project:

* :meth:`Orchestrator.plan` -- asks the model to decompose free text. Used when
  a human types a goal with no explicit sub-tasks.
* :meth:`Orchestrator.run_specs` -- takes sub-tasks that already carry
  machine-checkable criteria. This is what the evaluation harness drives, so a
  run's pass/fail never depends on a model's opinion of another model.

Everything the Lead does is written to the team's log and to the metrics store,
so the final report can reconstruct exactly who did what and when.
"""

from __future__ import annotations

import json
import contextlib
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Callable

from .agent import Agent, AgentResult
from .errors import TeamError
from .evolution import Evolver
from .llm import LLM, Message
from .memory import AgentMemory
from .metrics import Metrics, RunRecord
from .room import Room
from .tasks import TaskSpec
from .team import Team
from .trace import Tracer

LEAD_NAME = "lead"

MIN_EVIDENCE_FOR_ROUTING = 2
"""Attempts a teammate needs before a routing decision trusts its record.

One attempt is a coin flip. Preferring whoever happened to succeed once would
make routing noisy in exactly the situation where stability matters most --
the start of a run, when every record is one sample long.
"""


@dataclass
class PlanStep:
    """One sub-task proposed by the Lead."""

    title: str
    family: str
    description: str
    required_skill: str = ""
    #: Route to this teammate by name, overriding capability matching.
    assignee: str = ""
    depends_on: list[str] = field(default_factory=list)
    task_id: str = ""
    owner: str = ""

    def as_dict(self) -> dict:
        return {
            "title": self.title,
            "family": self.family,
            "description": self.description,
            "required_skill": self.required_skill,
            "assignee": self.assignee,
            "depends_on": list(self.depends_on),
            "task_id": self.task_id,
            "owner": self.owner,
        }


@dataclass
class StepResult:
    step: PlanStep
    result: AgentResult | None
    task_status: str

    @property
    def succeeded(self) -> bool:
        return self.result is not None and self.result.outcome == "success"


@dataclass
class GoalResult:
    goal: str
    steps: list[StepResult]
    duration_sec: float
    summary: str

    @property
    def completion_rate(self) -> float:
        if not self.steps:
            return 0.0
        return sum(1 for step in self.steps if step.succeeded) / len(self.steps)

    @property
    def outcome(self) -> str:
        if self.completion_rate >= 1.0:
            return "success"
        if self.completion_rate > 0.0:
            return "partial"
        return "failure"

    def as_dict(self) -> dict:
        return {
            "goal": self.goal,
            "outcome": self.outcome,
            "completion_rate": round(self.completion_rate, 4),
            "duration_sec": round(self.duration_sec, 4),
            "summary": self.summary,
            "steps": [
                {
                    **step.step.as_dict(),
                    "status": step.task_status,
                    "outcome": step.result.outcome if step.result else None,
                }
                for step in self.steps
            ],
        }


class Orchestrator:
    """Schedules sub-tasks across a team of agents."""

    def __init__(
        self,
        team: Team,
        agents: dict[str, Agent],
        *,
        lead_llm: LLM | None = None,
        evolver: Evolver | None = None,
        metrics: Metrics | None = None,
        room: Room | None = None,
        tracer: Tracer | None = None,
        fresh_workspace: bool = False,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.team = team
        self.agents = agents
        self.lead_llm = lead_llm
        self.evolver = evolver
        self.metrics = metrics
        self.room = room
        self.tracer = tracer
        #: Clear the agent's workspace before each sub-task.
        #:
        #: Off by default: some families depend on the workspace persisting
        #: (``house_style`` learns a convention from earlier outputs). It exists
        #: to separate two explanations that look identical from the outside --
        #: "the team collaborated better" and "each teammate had less clutter to
        #: search through".
        self.fresh_workspace = fresh_workspace
        self._clock = clock
        #: How many times each capability has been handed out, so equally
        #: capable teammates take turns instead of the first one taking all of
        #: it. Without this the roster size is decorative: an agent added to the
        #: team is never picked, and an experiment that varies team size
        #: measures nothing.
        self._assignments: dict[str, int] = {}

    def _say(self, sender: str, content: str, *, kind: str = "chat") -> None:
        """Post to the shared room, if one is attached.

        The group chat is where the human can see what the team is doing while
        it happens. Delegation and completion are exactly the moments that
        matter, so they are broadcast rather than left implicit in the log.
        """
        if self.room is None:
            return
        try:
            self.room.post(sender, content, kind=kind)  # type: ignore[arg-type]
        except Exception:
            # A room failure must never abort the work it is describing.
            pass

    # -- planning ----------------------------------------------------------
    def plan(self, goal: str, *, max_steps: int = 5) -> list[PlanStep]:
        """Decompose a free-text goal into steps.

        Falls back to a single-step plan when no model is configured or the
        reply cannot be parsed, so an outage never blocks execution.
        """
        if self.lead_llm is None:
            return [
                PlanStep(
                    title=goal[:60],
                    family="general",
                    description=goal,
                )
            ]
        prompt = (
            "Split the goal below into at most "
            f"{max_steps} sequential sub-tasks. Reply with JSON only:\n"
            '{"steps": [{"title": "...", "family": "...", '
            '"description": "...", "required_skill": "..."}]}\n\n'
            f"Goal: {goal}"
        )
        try:
            raw = self.lead_llm.complete([Message(role="user", content=prompt)])
            start, end = raw.find("{"), raw.rfind("}")
            payload = json.loads(raw[start : end + 1])
            steps = [
                PlanStep(
                    title=str(item.get("title", "")).strip() or f"step {index}",
                    family=str(item.get("family", "general")).strip() or "general",
                    description=str(item.get("description", "")).strip(),
                    required_skill=str(item.get("required_skill", "")).strip(),
                )
                for index, item in enumerate(payload.get("steps", []), start=1)
            ]
            if steps:
                return steps[:max_steps]
        except Exception:
            pass
        return [PlanStep(title=goal[:60], family="general", description=goal)]

    # -- delegation --------------------------------------------------------
    def _pick_owner(self, step: PlanStep) -> str:
        """Choose a teammate by capability, then by evidence, then by rotation.

        Three tiers, in this order:

        1. **A named assignee wins outright** -- that is a decision, not a
           preference.
        2. **Capability tags** narrow the field (requirement 2.1's role model).
        3. Among equally capable teammates, **whoever has the better record on
           this family** is preferred, and the rest are rotated over.

        The third tier is what stops memory from being only about *how*: an
        agent that keeps failing a family should stop being handed it. Rotation
        remains the tie-break, so two untested teammates still take turns
        instead of the first one taking everything.
        """
        if step.assignee and step.assignee in self.agents:
            return step.assignee
        if step.required_skill:
            matches = [
                member
                for member in self.team.roster()
                if not member.is_lead and step.required_skill in member.skills
            ]
            if matches:
                best = self._best_record(matches, step.required_skill)
                if best is not None:
                    return best
                taken = self._assignments.get(step.required_skill, 0)
                self._assignments[step.required_skill] = taken + 1
                return matches[taken % len(matches)].name
        teammates = [m for m in self.team.roster() if not m.is_lead]
        if teammates:
            return teammates[0].name
        return LEAD_NAME

    def _best_record(self, matches, task_family: str) -> str | None:
        """The candidate with the strongest record on this family, if any.

        Returns ``None`` when nobody has evidence, which is the normal state
        early in a run -- and the reason rotation still matters. A candidate
        needs at least ``MIN_EVIDENCE_FOR_ROUTING`` attempts before their rate
        is trusted: one lucky try is not a reason to prefer anyone.
        """
        scored: list[tuple[float, int, str]] = []
        for member in matches:
            agent = self.agents.get(member.name)
            memory = getattr(agent, "memory", None)
            if memory is None:
                continue
            try:
                episodes = memory.episodes_for_family(task_family)
            except Exception:  # a memory problem must not break delegation
                continue
            if len(episodes) < MIN_EVIDENCE_FOR_ROUTING:
                continue
            successes = sum(1 for episode in episodes if episode.succeeded)
            scored.append((successes / len(episodes), len(episodes), member.name))
        if not scored:
            return None
        scored.sort(key=lambda item: (-item[0], -item[1], item[2]))
        return scored[0][2]

    # -- execution ---------------------------------------------------------
    def run_specs(
        self,
        specs: list[TaskSpec],
        *,
        goal: str = "",
        use_memory: bool = True,
        run_label: str = "default",
        distill_every: int = 0,
        chain_dependencies: bool = False,
        parallel: int = 0,
    ) -> GoalResult:
        """Turn specs into board tasks, delegate them, and execute in order.

        ``chain_dependencies`` decides whether the board reflects a strict
        pipeline (step *n* waits for step *n-1*) or independent work. The
        evaluation harness leaves it off: one failed sub-task must not block
        the measurement of every later one. Ordered execution is demonstrated
        by the ``multi_step`` family and by the dedicated DAG tests.

        ``parallel`` is how many sub-tasks may run at once (``0`` or ``1``
        keeps the sequential path, which is what the evaluation harness uses so
        that a run's wall-clock time is attributable to one task). Above 1, steps
        are scheduled as a DAG and a sub-task starts as soon as its dependencies
        are done *and* its owner is free -- one agent never runs two sub-tasks at
        once, because an agent's workspace and its working memory are single
        threaded things and interleaving two tasks in one of them produces
        results that belong to neither.
        """
        started = self._clock()
        goal = goal or (specs[0].description if specs else "")

        if specs and not self.agents:
            raise ValueError(
                "orchestrator has no agents to delegate to; build the scenario "
                "with at least one teammate"
            )

        steps: list[PlanStep] = []
        previous_task_id: str | None = None
        board_ids: dict[str, str] = {}
        self._say(LEAD_NAME, f"goal received: {goal}", kind="system")
        for spec in specs:
            step = PlanStep(
                title=spec.task_id,
                family=spec.family,
                description=spec.description,
                assignee=spec.assignee,
                # The family doubles as the capability tag when no explicit
                # assignee is named.
                required_skill=spec.family,
            )
            # Explicit dependencies first (a task set can say "I need those
            # two"), then the implicit pipeline if the caller asked for one.
            deps: list[str] = []
            for needed in spec.depends_on:
                if needed not in board_ids:
                    raise ValueError(
                        f"{spec.task_id!r} depends on {needed!r}, which is not an "
                        "earlier task in this run"
                    )
                deps.append(board_ids[needed])
            if chain_dependencies and previous_task_id:
                deps.append(previous_task_id)
            # Decide the owner *before* creating the task: an unowned task is
            # claimable by anyone, and a model that wanders onto the board would
            # then be able to take work the Lead has already planned.
            step.owner = self._pick_owner(step)
            assigned = step.owner if step.owner in self.agents else None
            board_task = self.team.add_task(
                title=spec.task_id,
                details=spec.description,
                deps=deps,
                write_scopes=list(spec.artifacts),
                owner=assigned,
            )
            step.task_id = board_task.task_id
            step.depends_on = deps
            board_ids[spec.task_id] = board_task.task_id
            previous_task_id = board_task.task_id
            steps.append(step)
            self._say(
                LEAD_NAME,
                f"delegating {spec.task_id} ({spec.family}) to {step.owner}",
                kind="task",
            )

        if parallel and parallel > 1:
            results = self._run_parallel(
                steps,
                specs,
                parallel=parallel,
                use_memory=use_memory,
                run_label=run_label,
                distill_every=distill_every,
            )
        else:
            results = self._run_sequential(
                steps,
                specs,
                use_memory=use_memory,
                run_label=run_label,
                distill_every=distill_every,
            )

        summary = self._summarise(goal, results)
        return GoalResult(
            goal=goal,
            steps=results,
            duration_sec=self._clock() - started,
            summary=summary,
        )

    # -- the two execution drivers ----------------------------------------
    def _run_sequential(
        self,
        steps: list[PlanStep],
        specs: list[TaskSpec],
        *,
        use_memory: bool,
        run_label: str,
        distill_every: int,
    ) -> list[StepResult]:
        """One sub-task at a time, in plan order."""
        results: list[StepResult] = []
        attempts: dict[str, int] = {}
        for step, spec in zip(steps, specs):
            attempts[spec.family] = attempts.get(spec.family, 0) + 1
            results.append(
                self._execute_step(
                    step,
                    spec,
                    attempt_index=attempts[spec.family],
                    use_memory=use_memory,
                    run_label=run_label,
                )
            )
            if (
                distill_every
                and len(results) % distill_every == 0
                and self.evolver is not None
            ):
                self.evolver.distill_all()
        return results

    def _run_parallel(
        self,
        steps: list[PlanStep],
        specs: list[TaskSpec],
        *,
        parallel: int,
        use_memory: bool,
        run_label: str,
        distill_every: int,
    ) -> list[StepResult]:
        """Several sub-tasks at once, as many as the DAG and the roster allow.

        Two constraints decide what is runnable, and both are real rather than
        stylistic:

        * **Dependencies.** A step whose ``depends_on`` is unmet has not been
          given its input yet; starting it would make the DAG decorative.
        * **One task per agent.** An ``Agent`` holds one workspace and one
          conversation. Two threads driving it would write the two tasks'
          artifacts into the same files and each would tell the model the other
          one's history.

        Ordering is preserved in the result: the steps are sorted back into
        plan order, so two runs of the same task set produce comparable
        reports even though completion order varies.
        """
        spec_of = {step.task_id: spec for step, spec in zip(steps, specs)}
        order = {step.task_id: index for index, step in enumerate(steps)}
        pending = {step.task_id: step for step in steps}
        done: set[str] = set()
        results: dict[str, StepResult] = {}
        attempts: dict[str, int] = {}
        agent_locks = {name: threading.Lock() for name in self.agents}
        completed = 0

        def execute(
            step: PlanStep,
            spec: TaskSpec,
            lock: threading.Lock,
            attempt_index: int,
        ) -> StepResult:
            try:
                return self._execute_step(
                    step,
                    spec,
                    attempt_index=attempt_index,
                    use_memory=use_memory,
                    run_label=run_label,
                )
            finally:
                lock.release()

        with ThreadPoolExecutor(max_workers=parallel) as pool:
            running: dict[Future, str] = {}
            while pending or running:
                started_any = False
                for task_id in list(pending):
                    step = pending[task_id]
                    if any(dep not in done for dep in step.depends_on):
                        continue
                    agent = self._agent_for(step)
                    lock = agent_locks.setdefault(agent.name, threading.Lock())
                    if not lock.acquire(blocking=False):
                        # The owner is busy; leave it pending and try again
                        # after the next completion.
                        continue
                    del pending[task_id]
                    spec = spec_of[task_id]
                    attempts[spec.family] = attempts.get(spec.family, 0) + 1
                    # The index is read *here*, at submission, and carried into
                    # the worker. Reading ``attempts[spec.family]`` inside the
                    # worker instead makes the recorded value depend on what the
                    # scheduler submitted meanwhile: with four tasks of one
                    # family in flight, every one of them can end up claiming to
                    # be attempt 4. That number is not decoration -- the
                    # report's evolution curve groups by it.
                    running[
                        pool.submit(execute, step, spec, lock, attempts[spec.family])
                    ] = task_id
                    started_any = True
                if not running:
                    if not started_any:
                        # Nothing runnable and nothing running: the remaining
                        # steps depend on tasks that will never finish. Report
                        # them rather than spinning.
                        break
                    continue
                finished, _ = wait(running, return_when=FIRST_COMPLETED)
                for future in finished:
                    task_id = running.pop(future)
                    results[task_id] = future.result()
                    done.add(task_id)
                    completed += 1
                    if (
                        distill_every
                        and completed % distill_every == 0
                        and self.evolver is not None
                    ):
                        self.evolver.distill_all()

        ordered = [results[step.task_id] for step in steps if step.task_id in results]
        # Anything still pending never became runnable. It is reported as an
        # unfinished step instead of vanishing from the summary, because "the
        # plan had four parts and three ran" is a fact about the run.
        for step in steps:
            if step.task_id in results:
                continue
            ordered.insert(
                min(order[step.task_id], len(ordered)),
                StepResult(
                    step=step,
                    result=None,
                    task_status=self.team.get_task(step.task_id).status,
                ),
            )
        return ordered

    def _agent_for(self, step: PlanStep) -> Agent:
        """The agent that will run ``step``, or a deterministic fallback."""
        agent = self.agents.get(step.owner)
        if agent is None:
            # The planned owner does not exist (for example the Lead was chosen
            # but has no Agent instance). Falling back keeps an incomplete
            # roster from turning into a crash.
            agent = next(iter(self.agents.values()))
        return agent

    def _execute_step(
        self,
        step: PlanStep,
        spec: TaskSpec,
        *,
        attempt_index: int,
        use_memory: bool,
        run_label: str,
    ) -> StepResult:
        """Claim one board task, run it, settle it, and record the metrics.

        Split out of the driver so the sequential and parallel paths cannot
        drift: both of them are this function, and the only difference is who
        calls it and when.
        """
        agent = self._agent_for(step)
        self.team.set_status(agent.name, "running")

        # Everything that happens between the claim and the settle is one
        # span, so a slow sub-task can be attributed to the model, a tool, or
        # the human without a profiler.
        with self._span(
            "task", task_id=spec.task_id, family=spec.family, agent=agent.name
        ):
            return self._execute_claimed(
                step, spec, agent, attempt_index=attempt_index,
                use_memory=use_memory, run_label=run_label,
            )

    def _span(self, name: str, **fields):
        if self.tracer is None:
            return contextlib.nullcontext()
        return self.tracer.span(name, **fields)

    def _execute_claimed(
        self,
        step: PlanStep,
        spec: TaskSpec,
        agent: Agent,
        *,
        attempt_index: int,
        use_memory: bool,
        run_label: str,
    ) -> StepResult:
        board_task = self.team.get_task(step.task_id)
        try:
            self.team.claim(
                step.task_id, agent.name, expected_revision=board_task.revision
            )
        except TeamError as exc:
            # A blocked or contended claim is recorded, not raised: one stuck
            # sub-task must not abort the whole goal.
            self.team.set_status(agent.name, "idle")
            if self.metrics is not None:
                self.metrics.record(
                    RunRecord(
                        task_id=spec.task_id,
                        task_family=spec.family,
                        agent_id=agent.name,
                        outcome="failure",
                        score=0.0,
                        duration_sec=0.0,
                        num_tool_calls=0,
                        num_retries=0,
                        attempt_index=attempt_index,
                        memory_enabled=use_memory,
                        run_label=run_label,
                        error=f"claim rejected: {exc}",
                    )
                )
            return StepResult(
                step=step,
                result=None,
                task_status=self.team.get_task(step.task_id).status,
            )

        started = self._clock()
        planted: list[tuple[str, str]] = []
        try:
            # Claim before mutating any workspace: a rejected claim must not
            # erase or seed the agent's files.
            if self.fresh_workspace:
                agent.workspace.clear()

            # A file may belong to a *different* agent's workspace: that is how
            # a task set makes coordination necessary instead of optional.
            for name, teammate in self.agents.items():
                for path, content in spec.seeds_for(name, agent.name).items():
                    teammate.workspace.write(path, content)
                    planted.append((name, path))

            result = agent.run(
                task_id=spec.task_id,
                task_family=spec.family,
                description=spec.description,
                verify=spec.verify,
                use_memory=use_memory,
                board_task_id=step.task_id,
                required_artifacts=spec.artifacts,
            )
        except Exception as exc:
            # Memory persistence and other post-loop failures can escape
            # Agent.run. Convert them into a recorded task failure so one task
            # cannot leave the board "in progress" forever or abort the goal.
            result = AgentResult(
                task_id=spec.task_id,
                agent_id=agent.name,
                outcome="failure",
                score=0.0,
                answer="",
                duration_sec=max(0.0, self._clock() - started),
                num_tool_calls=0,
                num_retries=0,
                error=f"{type(exc).__name__}: {exc}",
                sandbox_backend=getattr(agent.sandbox, "name", "unknown"),
                backend=getattr(agent.llm, "name", "unknown"),
                step_budget=agent.max_steps,
            )
        finally:
            # Seeds are this task's input, not part of the agent's workspace.
            # Cleanup runs on success, failure and unexpected exceptions.
            for owner, path in planted:
                try:
                    self.agents[owner].workspace.delete(path)
                except Exception:  # pragma: no cover - cleanup must never fail a run
                    pass

        board_task = self.team.get_task(step.task_id)
        # Settling can fail for a reason the orchestrator does not control: the
        # agent may have released its own task, or completed it, before the
        # orchestrator got here. That used to raise straight out of the driver
        # and kill a whole multi-task run -- measured: an eight-task experiment
        # died because a model tidied up its own board entry. One confused agent
        # must not destroy the experiment; record it and carry on.
        try:
            if result.outcome == "success":
                self.team.complete(
                    step.task_id, agent.name, expected_revision=board_task.revision
                )
                self._say(
                    agent.name,
                    f"{spec.task_id} done in {result.duration_sec:.2f}s, "
                    f"{result.num_tool_calls} tool call(s)",
                    kind="task",
                )
            else:
                self.team.release(
                    step.task_id, agent.name, expected_revision=board_task.revision
                )
                self._say(
                    agent.name,
                    f"{spec.task_id} not completed: {result.error or 'unknown reason'}",
                    kind="task",
                )
        except TeamError as exc:
            self._say(
                agent.name,
                f"{spec.task_id} could not be settled on the board: {exc}",
                kind="system",
            )
            board_error = f"board did not accept the outcome: {exc}"
            result.error = (
                f"{result.error}; {board_error}" if result.error else board_error
            )
            # The task is not complete unless its board lifecycle also settles.
            # Keeping the agent's verifier outcome here produced 100% goals
            # with an open task on the board.
            result.outcome = "failure"
        finally:
            self.team.set_status(agent.name, "idle")

        if self.metrics is not None:
            self.metrics.record(
                RunRecord(
                    task_id=spec.task_id,
                    task_family=spec.family,
                    agent_id=agent.name,
                    outcome=result.outcome,
                    score=result.score,
                    duration_sec=result.duration_sec,
                    num_tool_calls=result.num_tool_calls,
                    num_retries=result.num_retries,
                    human_questions=result.human_questions,
                    attempt_index=attempt_index,
                    memory_enabled=use_memory,
                    run_label=run_label,
                    error=result.error,
                    artifact_samples=dict(result.artifact_samples),
                    retrieved_lessons=sum(
                        1 for item in result.recalled if item.kind == "lesson"
                    ),
                    retrieved_skills=sum(
                        1 for item in result.recalled if item.kind == "skill"
                    ),
                    max_steps=result.step_budget,
                    probe=spec.probe,
                    backend=result.backend,
                    recall_chars=result.recall_chars,
                    unread_messages=result.unread_messages,
                    prompt_tokens=result.prompt_tokens,
                    completion_tokens=result.completion_tokens,
                    llm_calls=result.llm_calls,
                )
            )

        return StepResult(
            step=step,
            result=result,
            task_status=self.team.get_task(step.task_id).status,
        )

    def _summarise(self, goal: str, results: list[StepResult]) -> str:
        done = [r for r in results if r.succeeded]
        artefacts: list[str] = []
        for step in done:
            if step.result is not None:
                artefacts.extend(step.result.artifacts)
        unique = sorted(set(artefacts))
        lines = [
            f"Goal: {goal}",
            f"Completed {len(done)}/{len(results)} sub-task(s).",
        ]
        if unique:
            lines.append("Produced: " + ", ".join(unique))
        failed = [r.step.title for r in results if not r.succeeded]
        if failed:
            lines.append("Not completed: " + ", ".join(failed))
        return "\n".join(lines)

    # -- reporting ---------------------------------------------------------
    def memory_stats(self) -> dict:
        return {
            name: agent.memory.stats()
            for name, agent in self.agents.items()
            if agent.memory is not None
        }

    @staticmethod
    def memory_of(agent: Agent) -> AgentMemory | None:
        return agent.memory
