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
from typing import Callable, Iterable

from .agent import Agent
from .evolution import Evolver
from .llm import LLM, RuleLLM
from .memory import AgentMemory
from .metrics import Metrics
from .mock import make_responder
from .orchestrator import LEAD_NAME, Orchestrator
from .tasks import TaskSpec
from .team import Team
from .workspace import WorkspaceRegistry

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


@dataclass
class Scenario:
    """A fully wired system rooted at one directory."""

    base_dir: Path
    team: Team
    registry: WorkspaceRegistry
    agents: dict[str, Agent]
    memories: dict[str, AgentMemory]
    metrics: Metrics
    orchestrator: Orchestrator
    evolver: Evolver
    use_memory: bool = True
    teammates: tuple[tuple[str, tuple[str, ...]], ...] = DEFAULT_TEAMMATES
    _created_at: float = field(default=0.0, repr=False)

    def run_specs(
        self,
        specs: Iterable[TaskSpec],
        *,
        run_label: str = "default",
        goal: str = "",
        distill_every: int = 0,
    ):
        return self.orchestrator.run_specs(
            list(specs),
            goal=goal,
            use_memory=self.use_memory,
            run_label=run_label,
            distill_every=distill_every,
        )

    def memory_stats(self) -> dict:
        return {name: memory.stats() for name, memory in self.memories.items()}


def build_scenario(
    base_dir: str | os.PathLike[str],
    *,
    use_memory: bool = True,
    teammates: Iterable[tuple[str, Iterable[str]]] = DEFAULT_TEAMMATES,
    llm_factory: Callable[[str], LLM] | None = None,
    evolver_llm: LLM | None = None,
    max_steps: int = 12,
    clean: bool = True,
) -> Scenario:
    """Create a ready-to-run system.

    ``use_memory=False`` is the ablation configuration: agents still record
    episodes (so nothing else changes) but never retrieve from them.
    """
    base = Path(base_dir).expanduser().resolve()
    if clean and base.exists():
        import shutil

        shutil.rmtree(base)
    base.mkdir(parents=True, exist_ok=True)

    team = Team(base / "team" / "team_log.jsonl")
    team.add_member(LEAD_NAME, role="lead", skills=("planning", "delegation"))

    teammate_specs = tuple((name, tuple(skills)) for name, skills in teammates)
    registry = WorkspaceRegistry(base / "workspaces")
    agents: dict[str, Agent] = {}
    memories: dict[str, AgentMemory] = {}

    for name, skills in teammate_specs:
        team.add_member(name, role="teammate", skills=skills)
        workspace = registry.for_agent(name)
        memory = AgentMemory(name, base / "memory" / name)
        memories[name] = memory
        factory = llm_factory or (lambda _name: RuleLLM(make_responder(), name="mock"))
        agents[name] = Agent(
            name,
            factory(name),
            workspace,
            memory=memory,
            max_steps=max_steps,
        )

    metrics = Metrics(base / "metrics" / "runs.jsonl")
    # Distillation is per-agent: each teammate's episodes become that
    # teammate's own lessons, which is what requirement 2.2 asks for.
    evolvers = {
        name: Evolver(memory, llm=evolver_llm) for name, memory in memories.items()
    }
    evolver = EvolverFanout(evolvers)

    orchestrator = Orchestrator(
        team,
        agents,
        lead_llm=None,
        evolver=evolver,
        metrics=metrics,
    )

    return Scenario(
        base_dir=base,
        team=team,
        registry=registry,
        agents=agents,
        memories=memories,
        metrics=metrics,
        orchestrator=orchestrator,
        evolver=evolver,
        use_memory=use_memory,
        teammates=teammate_specs,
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
