"""Orchestration tests: planning, delegation, ordering, and accounting."""

from __future__ import annotations

import json
from pathlib import Path

from agentevo.agent import Agent
from agentevo.llm import RuleLLM, ScriptedLLM
from agentevo.memory import AgentMemory
from agentevo.metrics import Metrics
from agentevo.orchestrator import LEAD_NAME, Orchestrator
from agentevo.tasks import TaskSpec
from agentevo.team import Team
from agentevo.workspace import Workspace


def _spec(task_id: str, family: str, *, artifact: str = "out.md", lines: int = 1) -> TaskSpec:
    return TaskSpec(
        task_id=task_id,
        family=family,
        description=f"produce {artifact} for {family}",
        artifacts=(artifact,),
        must_contain=("#",),
        min_lines=lines,
    )


def _responder(messages) -> str:
    task = next((m.content for m in messages if m.content.startswith("Task family:")), "")
    if "Tool " in "".join(m.content[:5] for m in messages):
        return json.dumps({"final": "done"})
    return json.dumps(
        {"tool": "write_file", "args": {"path": "out.md", "content": "# Heading\n\nbody\n"}}
    )


def _build(tmp_path: Path, *, skills=("fam_a", "fam_b"), metrics=True):
    team = Team(tmp_path / "team.jsonl")
    team.add_member(LEAD_NAME, role="lead", skills=("planning",))
    agents: dict[str, Agent] = {}
    for index, skill in enumerate(skills):
        name = f"worker{index}"
        team.add_member(name, skills=(skill,))
        agents[name] = Agent(
            name,
            RuleLLM(_responder, name=name),
            Workspace(name, tmp_path / "ws" / name),
            memory=AgentMemory(name, tmp_path / "mem" / name),
        )
    store = Metrics(tmp_path / "runs.jsonl") if metrics else None
    return Orchestrator(team, agents, metrics=store), team, agents


# ---------------------------------------------------------------------------
# planning
# ---------------------------------------------------------------------------
def test_plan_without_a_model_is_a_single_step(tmp_path: Path) -> None:
    orchestrator, _, _ = _build(tmp_path)
    steps = orchestrator.plan("do the thing")
    assert len(steps) == 1
    assert steps[0].description == "do the thing"


def test_plan_uses_the_model_when_available(tmp_path: Path) -> None:
    orchestrator, _, _ = _build(tmp_path)
    orchestrator.lead_llm = ScriptedLLM(
        [
            json.dumps(
                {
                    "steps": [
                        {"title": "a", "family": "fam_a", "description": "first"},
                        {"title": "b", "family": "fam_b", "description": "second"},
                    ]
                }
            )
        ]
    )
    steps = orchestrator.plan("big goal")
    assert [step.title for step in steps] == ["a", "b"]


def test_unusable_plan_reply_falls_back(tmp_path: Path) -> None:
    orchestrator, _, _ = _build(tmp_path)
    orchestrator.lead_llm = ScriptedLLM(["not json"])
    steps = orchestrator.plan("goal")
    assert len(steps) == 1 and steps[0].description == "goal"


def test_plan_is_capped(tmp_path: Path) -> None:
    orchestrator, _, _ = _build(tmp_path)
    orchestrator.lead_llm = ScriptedLLM(
        [json.dumps({"steps": [{"title": str(i), "family": "f"} for i in range(20)]})]
    )
    assert len(orchestrator.plan("goal", max_steps=3)) == 3


# ---------------------------------------------------------------------------
# delegation
# ---------------------------------------------------------------------------
def test_tasks_are_delegated_by_capability(tmp_path: Path) -> None:
    orchestrator, team, _ = _build(tmp_path, skills=("fam_a", "fam_b"))
    goal = orchestrator.run_specs([_spec("t1", "fam_b")], run_label="x")
    assert goal.steps[0].step.owner == "worker1"


def _build_with_two_specialists(tmp_path: Path):
    """Two teammates that are equally capable of one family."""
    team = Team(tmp_path / "team.jsonl")
    team.add_member(LEAD_NAME, role="lead", skills=("planning",))
    agents: dict[str, Agent] = {}
    for name in ("worker0", "worker1"):
        team.add_member(name, skills=("fam_a",))
        agents[name] = Agent(
            name,
            RuleLLM(_responder, name=name),
            Workspace(name, tmp_path / "ws" / name),
            memory=AgentMemory(name, tmp_path / "mem" / name),
        )
    return Orchestrator(team, agents), team


def test_equally_capable_teammates_take_turns(tmp_path: Path) -> None:
    """Otherwise the roster is decorative.

    Picking ``matches[0]`` every time means an agent added to the team is never
    used, so the team size knob changes nothing -- and the scaling experiment
    that varies it measures an idle roster.
    """
    orchestrator, _ = _build_with_two_specialists(tmp_path)
    specs = [_spec(f"t{index}", "fam_a") for index in range(4)]
    goal = orchestrator.run_specs(specs, run_label="x")

    owners = [step.step.owner for step in goal.steps]
    assert owners == ["worker0", "worker1", "worker0", "worker1"], owners


def test_a_named_assignee_is_not_rotated(tmp_path: Path) -> None:
    """An explicit assignee is a decision, not a preference."""
    orchestrator, _ = _build_with_two_specialists(tmp_path)
    named = _spec("t0", "fam_a")
    named = TaskSpec(**{**named.__dict__, "assignee": "worker1"})
    goal = orchestrator.run_specs([named, _spec("t1", "fam_a")], run_label="x")
    assert [step.step.owner for step in goal.steps] == ["worker1", "worker0"]


def _record(memory: AgentMemory, family: str, outcomes: list[bool]) -> None:
    from agentevo.memory import Episode

    for index, ok in enumerate(outcomes):
        memory.record_episode(
            Episode(
                episode_id="",
                agent_id=memory.agent_id,
                task_id=f"{memory.agent_id}-{family}-{index}",
                task_family=family,
                task_description="d",
                outcome="success" if ok else "failure",
                score=1.0 if ok else 0.0,
                duration_sec=0.1,
            )
        )


def test_routing_prefers_the_teammate_with_a_record(tmp_path: Path) -> None:
    """Memory should inform *who* does the work, not only *how* it is done."""
    orchestrator, _ = _build_with_two_specialists(tmp_path)
    _record(orchestrator.agents["worker1"].memory, "fam_a", [True, True])

    goal = orchestrator.run_specs([_spec("t0", "fam_a")], run_label="x")
    assert goal.steps[0].step.owner == "worker1"


def test_the_better_record_wins(tmp_path: Path) -> None:
    orchestrator, _ = _build_with_two_specialists(tmp_path)
    _record(orchestrator.agents["worker0"].memory, "fam_a", [True, False])
    _record(orchestrator.agents["worker1"].memory, "fam_a", [True, True, True])

    goal = orchestrator.run_specs([_spec("t0", "fam_a")], run_label="x")
    assert goal.steps[0].step.owner == "worker1"


def test_one_attempt_is_not_a_record(tmp_path: Path) -> None:
    """A single lucky try must not decide anything.

    Preferring whoever succeeded once would make routing jumpy exactly at the
    start of a run, when every record is one sample long.
    """
    orchestrator, _ = _build_with_two_specialists(tmp_path)
    _record(orchestrator.agents["worker1"].memory, "fam_a", [True])

    goal = orchestrator.run_specs([_spec("t0", "fam_a")], run_label="x")
    assert goal.steps[0].step.owner == "worker0", "rotation still decides"


def test_a_poor_record_hands_the_family_to_someone_else(tmp_path: Path) -> None:
    """The point of the whole exercise: repeated failure gets noticed."""
    orchestrator, _ = _build_with_two_specialists(tmp_path)
    _record(orchestrator.agents["worker0"].memory, "fam_a", [True, True])
    _record(orchestrator.agents["worker1"].memory, "fam_a", [False, False, False])

    goal = orchestrator.run_specs([_spec("t0", "fam_a")], run_label="x")
    assert goal.steps[0].step.owner == "worker0"


def test_unknown_capability_falls_back_to_a_teammate(tmp_path: Path) -> None:
    orchestrator, _, _ = _build(tmp_path, skills=("fam_a",))
    goal = orchestrator.run_specs([_spec("t1", "unlisted_family")], run_label="x")
    assert goal.steps[0].step.owner in {"worker0"}


def test_board_tasks_are_created_and_completed(tmp_path: Path) -> None:
    orchestrator, team, _ = _build(tmp_path)
    goal = orchestrator.run_specs([_spec("t1", "fam_a")], run_label="x")
    board_tasks = team.list_tasks()
    assert len(board_tasks) == 1
    assert board_tasks[0].status == "done"
    assert goal.steps[0].task_status == "done"


def test_failed_task_is_released_not_completed(tmp_path: Path) -> None:
    orchestrator, team, _ = _build(tmp_path)
    orchestrator.agents["worker0"].llm = RuleLLM(
        lambda messages: json.dumps({"final": "nothing produced"})
    )
    goal = orchestrator.run_specs([_spec("t1", "fam_a")], run_label="x")
    assert goal.outcome == "failure"
    assert team.list_tasks()[0].status == "open"


def test_chained_dependencies_block_until_the_predecessor_finishes(
    tmp_path: Path,
) -> None:
    orchestrator, team, _ = _build(tmp_path)
    goal = orchestrator.run_specs(
        [_spec("t1", "fam_a"), _spec("t2", "fam_a", artifact="second.md")],
        run_label="x",
        chain_dependencies=True,
    )
    tasks = team.list_tasks()
    assert tasks[1].deps == (tasks[0].task_id,)
    assert len(goal.steps) == 2


# ---------------------------------------------------------------------------
# accounting
# ---------------------------------------------------------------------------
def test_every_step_is_recorded_in_metrics(tmp_path: Path) -> None:
    orchestrator, _, _ = _build(tmp_path)
    orchestrator.run_specs([_spec("t1", "fam_a"), _spec("t2", "fam_b")], run_label="run-1")
    records = orchestrator.metrics.records()
    assert [r.task_id for r in records] == ["t1", "t2"]
    assert all(r.run_label == "run-1" for r in records)
    assert all(r.memory_enabled for r in records)


def test_attempt_index_counts_within_a_family(tmp_path: Path) -> None:
    orchestrator, _, _ = _build(tmp_path)
    orchestrator.run_specs(
        [_spec("a1", "fam_a"), _spec("a2", "fam_a"), _spec("b1", "fam_b")],
        run_label="r",
    )
    index = {r.task_id: r.attempt_index for r in orchestrator.metrics.records()}
    assert index == {"a1": 1, "a2": 2, "b1": 1}


def test_metrics_capture_failure_reasons(tmp_path: Path) -> None:
    orchestrator, _, _ = _build(tmp_path)
    orchestrator.agents["worker0"].llm = RuleLLM(
        lambda messages: json.dumps({"final": "empty"})
    )
    orchestrator.run_specs([_spec("t1", "fam_a")], run_label="r")
    record = orchestrator.metrics.records()[0]
    assert record.outcome == "failure"
    assert record.error


def test_summary_lists_artifacts_and_gaps(tmp_path: Path) -> None:
    orchestrator, _, _ = _build(tmp_path)
    goal = orchestrator.run_specs([_spec("t1", "fam_a")], run_label="r", goal="Big goal")
    assert "Big goal" in goal.summary
    assert "Produced" in goal.summary


def test_seed_files_are_written_before_the_agent_runs(tmp_path: Path) -> None:
    """Seeds are the task's input: present while it runs, gone afterwards.

    Leaving them behind would let a later task of the same family re-read
    material it is supposed to have learned instead.
    """
    orchestrator, _, agents = _build(tmp_path)
    worker = agents["worker0"]

    # A responder that proves the seed was readable during the run.
    seen: list[str] = []

    def responder(messages):
        if len(messages) == 2:
            return json.dumps(
                {"tool": "read_file", "args": {"path": "source.md"}}
            )
        body = "".join(m.content for m in messages if m.role == "user")
        if "Tool read_file succeeded" in body and "out.md" not in body:
            seen.append("read-ok")
            return json.dumps(
                {
                    "tool": "write_file",
                    "args": {"path": "out.md", "content": "# Heading\n\nbody\n"},
                }
            )
        return json.dumps({"final": "done"})

    worker.llm = RuleLLM(responder)
    spec = TaskSpec(
        task_id="seeded",
        family="fam_a",
        description="read the source",
        artifacts=("out.md",),
        must_contain=("#",),
        seed_files=(("source.md", "# Source\n\ncontent\n"),),
    )
    orchestrator.run_specs([spec], run_label="r")
    assert seen == ["read-ok"], "the seed must be readable while the task runs"
    assert not worker.workspace.exists("source.md"), "the seed is not left behind"


def test_distillation_runs_when_asked(tmp_path: Path) -> None:
    orchestrator, _, _ = _build(tmp_path)
    calls: list[str] = []

    class SpyEvolver:
        def distill_all(self):
            calls.append("distill")
            return []

    orchestrator.evolver = SpyEvolver()  # type: ignore[assignment]
    orchestrator.run_specs(
        [_spec("t1", "fam_a"), _spec("t2", "fam_a")],
        run_label="r",
        distill_every=1,
    )
    assert calls == ["distill", "distill"]
