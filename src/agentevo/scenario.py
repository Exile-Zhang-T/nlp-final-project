"""Wiring: turn the individual modules into a runnable system.

The demo, the evaluation harness, and the tests all need the same object graph
(team + agents + workspaces + memory + orchestrator + metrics). Building it in
one place keeps those three callers honest: if a test passes, the harness is
running the same configuration.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterable

from .agent import Agent
from .errors import DuplicateMember
from .evolution import DEFAULT_TRIGGER_REPEATS, Evolver
from .hitl import HumanChannel, RecordingChannel, UnavailableChannel
from .llm import LLM, RuleLLM
from .memory import AgentMemory, MemoryFederation
from .metrics import Metrics
from .mock import make_responder
from .orchestrator import LEAD_NAME, Orchestrator
from .room import Room
from .sandbox import Sandbox, choose_sandbox
from .tasks import TaskSpec
from .team import Team
from .tools import SearchBackend, ToolRegistry, default_tools
from .trace import Tracer
from .workspace import WorkspaceRegistry

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .handover import Handover

SCENARIO_MARKER = ".agentevo-scenario"
"""Sentinel written into every scenario directory.

``build_scenario(..., clean=True)`` wipes its target before building. Without a
marker that is a destructive default: pointing it at an unrelated directory
would delete the contents. The marker makes "this directory is ours" an
explicit, checkable fact, and a non-marker directory is refused instead of
erased.
"""

_OWNED_ENTRIES = frozenset({"team", "memory", "workspaces", "metrics", SCENARIO_MARKER})
"""Directory names this module creates.

A directory is recognised as ours when it carries the marker, or when every
entry it contains is one of these names. That second rule lets scenarios
created before the marker existed be rebuilt, without ever treating an
unrelated directory as disposable.
"""


def _reset_directory(base: Path) -> None:
    """Prepare ``base`` for a fresh scenario, refusing to destroy foreign data."""
    if base.exists():
        if not base.is_dir():
            raise ValueError(f"scenario path exists and is not a directory: {base}")
        entries = list(base.iterdir())
        names = {entry.name for entry in entries}
        looks_like_ours = (base / SCENARIO_MARKER).exists() or names <= _OWNED_ENTRIES
        if entries and not looks_like_ours:
            raise ValueError(
                f"refusing to clean {base}: it is not empty and carries no "
                f"{SCENARIO_MARKER} marker, so it does not look like an agentevo "
                f"scenario directory. Pass clean=False or choose another path."
            )
        if entries:
            import shutil

            shutil.rmtree(base)
    base.mkdir(parents=True, exist_ok=True)
    (base / SCENARIO_MARKER).write_text(
        "This directory is owned by agentevo's build_scenario() and may be "
        "deleted when a scenario is rebuilt.\n",
        encoding="utf-8",
    )


# Capability tags decide delegation. The Lead matches a task's family against
# these, so adding a teammate with a new tag is enough to take over that family.
DEFAULT_TEAMMATES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "researcher",
        ("source_harvesting", "data_extraction", "note_taking"),
    ),
    (
        "engineer",
        ("code_writing", "file_editing"),
    ),
    (
        "writer",
        ("multi_step", "note_taking"),
    ),
)

#: Every capability any task family asks for.
ALL_SKILLS: tuple[str, ...] = (
    "source_harvesting",
    "data_extraction",
    "note_taking",
    "code_writing",
    "file_editing",
    "multi_step",
)


def roster_for_size(size: int) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """A roster of ``size`` agents that are **all equally capable**.

    This exists for one experiment: does a team beat a single agent when the
    only thing that changes is *how many* agents there are? Giving every agent
    every skill holds the capability set constant and varies the topology
    alone. The alternative -- splitting skills across specialists -- changes two
    things at once, and then a difference could be either "more agents" or
    "somebody could suddenly do a job nobody could do before".

    ``size=1`` is therefore not a crippled agent: it can do everything. That is
    the whole point of a baseline.

    The default roster (``DEFAULT_TEAMMATES``) is deliberately *not* this: it
    has overlapping-but-different skills, which is right for a demo and wrong
    for a controlled comparison.
    """
    if size < 1:
        raise ValueError("a team has at least one agent")
    return tuple((f"agent{index + 1}", ALL_SKILLS) for index in range(size))


@dataclass
class Scenario:
    """A fully wired system rooted at one directory."""

    base_dir: Path
    team: Team
    registry: WorkspaceRegistry
    agents: dict[str, Agent]
    memories: dict[str, AgentMemory]
    shared_memory: AgentMemory
    metrics: Metrics
    orchestrator: Orchestrator
    evolver: Evolver
    tools: ToolRegistry
    sandbox: Sandbox
    room: Room
    human: HumanChannel
    tracer: Tracer
    use_memory: bool = True
    skill_snapshot: object | None = None
    skill_feedback: object | None = None
    teammates: tuple[tuple[str, tuple[str, ...]], ...] = DEFAULT_TEAMMATES
    create_member: Callable | None = field(default=None, repr=False)
    available_friends: Callable = field(default=list, repr=False)
    invite_friend: Callable | None = field(default=None, repr=False)
    _created_at: float = field(default=0.0, repr=False)

    def close(self) -> None:
        """Release execution containers without deleting artefacts or messages."""
        close = getattr(self.sandbox, "close", None)
        if close is not None:
            close()

    def __enter__(self) -> "Scenario":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def run_specs(
        self,
        specs: Iterable[TaskSpec],
        *,
        run_label: str = "default",
        goal: str = "",
        distill_every: int = 0,
        parallel: int = 0,
        chain_dependencies: bool = False,
    ):
        return self.orchestrator.run_specs(
            list(specs),
            goal=goal,
            use_memory=self.use_memory,
            run_label=run_label,
            distill_every=distill_every,
            parallel=parallel,
            chain_dependencies=chain_dependencies,
        )

    def memory_stats(self) -> dict:
        return {name: memory.stats() for name, memory in self.memories.items()}

    def run_goal(self, goal: str, **kwargs):
        from .goals import run_goal
        return run_goal(self, goal, **kwargs)

    def room_stats(self) -> dict:
        return self.room.stats()

    def collect_outputs(
        self, destination: str | os.PathLike[str], *, include_failed: bool = False
    ) -> "Handover":
        """Gather every produced artefact into one directory, with a manifest.

        The other half of per-agent isolation: separate filesystems are useless
        as a deliverable if nothing can assemble them. Artefacts are namespaced
        by task id because a family deliberately reuses filenames.
        """
        from .handover import collect

        return collect(
            destination=destination,
            workspace_for=lambda name: self.registry.for_agent(name)
            if name in self.memories
            else None,
            episodes_for={
                name: memory.episodes() for name, memory in self.memories.items()
            },
            include_failed=include_failed,
        )


def build_scenario(
    base_dir: str | os.PathLike[str],
    *,
    use_memory: bool = True,
    teammates: Iterable[tuple[str, Iterable[str]]] = DEFAULT_TEAMMATES,
    llm_factory: Callable[[str], LLM] | None = None,
    lead_llm: LLM | None = None,
    evolver_llm: LLM | None = None,
    max_steps: int = 12,
    clean: bool = True,
    sandbox: str | Sandbox = "docker",
    human: HumanChannel | None = None,
    search: SearchBackend | None = None,
    allow_network: bool = False,
    allow_git_push: bool = False,
    repo_root: Path | None = None,
    with_execution_tools: bool = True,
    with_web_tools: bool = False,
    fresh_workspace: bool = False,
    max_members: int | None = None,
    room_sham: bool = False,
    room_blank: bool = False,
    room_stalled: bool = False,
    room_compact: int = 0,
    system_note: str = "",
    system_notes: dict[str, str] | None = None,
    evolver_trigger_repeats: int = DEFAULT_TRIGGER_REPEATS,
    consolidate_lessons: bool = False,
    memory_top_k: int = 3,
    skill_snapshot=None,
    skill_feedback=None,
    record_human_log: bool = False,
    share_learning: bool = True,
    room_in_prompt: bool = True,
    inbox_in_prompt: bool = True,
) -> Scenario:
    """Create a ready-to-run system.

    ``use_memory=False`` is the ablation configuration: agents still record
    episodes (so nothing else changes) but never retrieve from them.

    Docker is the execution boundary on all hosts. Only private workspaces
    are mounted; messages, memory and the LLM remain on the host. Use this
    scenario as a context manager, or call close() after the final run_specs.
    """
    base = Path(base_dir).expanduser().resolve()
    if clean:
        _reset_directory(base)
    else:
        base.mkdir(parents=True, exist_ok=True)
        marker = base / SCENARIO_MARKER
        if not marker.exists():
            marker.write_text(
                "This directory is owned by agentevo's build_scenario().\n",
                encoding="utf-8",
            )

    # The roster cap is a safety default, not a law of nature: an experiment that
    # deliberately asks for a wide team has to be able to say so, or "how does a
    # team scale?" is unanswerable above seven teammates.
    team = Team(
        base / "team" / "team_log.jsonl",
        **({} if max_members is None else {"max_members": max_members}),
    )
    try:
        team.add_member(LEAD_NAME, role="lead", skills=("planning", "delegation"))
    except DuplicateMember:
        if clean:
            raise

    teammate_specs = tuple((name, tuple(skills)) for name, skills in teammates)
    registry = WorkspaceRegistry(base / "workspaces")
    agents: dict[str, Agent] = {}
    memories: dict[str, AgentMemory] = {}
    federations: dict[str, MemoryFederation] = {}

    # One store the whole team writes proven lessons into and reads from.
    # Episodes deliberately stay private: a teammate's raw history is not
    # evidence about your own competence, but a convention they discovered is
    # useful to everyone.
    shared = AgentMemory("team", base / "memory" / "_shared")

    # A shared room so several agents and the human see one conversation, which
    # requirement 2.1 asks for alongside the addressed mailbox in Team.
    room = Room("main", log_path=base / "room" / "room_log.jsonl")
    room.join("human", kind="human", role="operator")
    room.join(LEAD_NAME, role="lead")

    resolved_sandbox = (
        sandbox if not isinstance(sandbox, str) else choose_sandbox(sandbox)
    )
    tools = default_tools(
        with_execution=with_execution_tools, with_web=with_web_tools
    )

    channel: HumanChannel
    if human is not None:
        channel = human
    else:
        channel = UnavailableChannel()
    if record_human_log:
        channel = RecordingChannel(channel, log_path=base / "human" / "exchanges.jsonl")

    # One tracer for the whole scenario. Spans are cheap and go nowhere unless
    # logging is switched on, but having the hook in place from the start is
    # what makes "why was this run slow" answerable without editing code first.
    tracer = Tracer()

    def create_member(name, skills):
        factory = llm_factory or (lambda _name: RuleLLM(make_responder(), name="mock"))
        model = factory(name)
        try:
            team.add_member(name, role="teammate", skills=skills)
        except DuplicateMember:
            if clean:
                raise
        room.join(name, role="teammate")
        workspace = registry.for_agent(name)
        memory = AgentMemory(name, base / "memory" / name)
        memories[name] = memory
        # The agent and its evolver share one federation, so a lesson created by
        # distillation is the same object the agent will later retrieve -- and,
        # with sharing on, is contributed to the team store at the same time.
        federation = MemoryFederation(memory, shared, contribute=share_learning)
        federations[name] = federation
        factory = llm_factory or (lambda _name: RuleLLM(make_responder(), name="mock"))
        agents[name] = Agent(
            name,
            model,
            workspace,
            memory=federation,
            tools=tools,
            sandbox=resolved_sandbox,
            human=channel,
            room=room,
            allow_network=allow_network,
            allow_git_push=allow_git_push,
            repo_root=repo_root,
            search=search,
            max_steps=max_steps,
            include_room=room_in_prompt,
            include_inbox=inbox_in_prompt,
            team=team,
            tracer=tracer,
            room_sham=room_sham,
            room_blank=room_blank,
            room_stalled=room_stalled,
            room_compact=room_compact,
            system_note=system_note,
            system_notes=system_notes,
            memory_top_k=memory_top_k,
            skill_snapshot=skill_snapshot,
            skill_feedback=skill_feedback,
        )

    for name, skills in teammate_specs:
        create_member(name, skills)

    metrics = Metrics(base / "metrics" / "runs.jsonl")
    # Distillation is per-agent: each teammate's episodes become that
    # teammate's own lessons, which is what requirement 2.2 asks for.
    evolvers = {
        name: Evolver(
            federation,
            llm=evolver_llm,
            trigger_repeats=evolver_trigger_repeats,
            consolidate=consolidate_lessons,
        )
        for name, federation in federations.items()
    }
    evolver = EvolverFanout(evolvers)

    orchestrator = Orchestrator(
        team,
        agents,
        lead_llm=lead_llm,
        evolver=evolver,
        metrics=metrics,
        room=room,
        tracer=tracer,
        fresh_workspace=fresh_workspace,
    )

    return Scenario(
        base_dir=base,
        team=team,
        registry=registry,
        agents=agents,
        memories=memories,
        shared_memory=shared,
        metrics=metrics,
        orchestrator=orchestrator,
        evolver=evolver,
        tools=tools,
        sandbox=resolved_sandbox,
        room=room,
        human=channel,
        tracer=tracer,
        use_memory=use_memory,
        skill_snapshot=skill_snapshot,
        skill_feedback=skill_feedback,
        teammates=teammate_specs,
        create_member=create_member,
    )


class EvolverFanout:
    """Runs distillation for every teammate and merges the outcomes.

    The orchestrator only ever calls ``distill_all``; this object exists so one
    call covers the whole team. Each teammate's lessons still land in that
    teammate's own memory directory.
    """

    def __init__(self, evolvers: dict[str, Evolver]) -> None:
        self._evolvers = dict(evolvers)

    @property
    def evolvers(self) -> dict[str, Evolver]:
        return dict(self._evolvers)

    def distill_all(self) -> list:
        outcomes: list = []
        for evolver in self._evolvers.values():
            outcomes.extend(evolver.distill_all())
        return outcomes

    def distill(self, task_family: str) -> list:
        outcomes: list = []
        for evolver in self._evolvers.values():
            outcomes.append(evolver.distill(task_family))
        return outcomes
