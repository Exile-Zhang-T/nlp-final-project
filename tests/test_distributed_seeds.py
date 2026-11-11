"""Inputs can be split across workspaces, and tasks can declare what they need.

These two fields exist for one reason: a lone agent that holds every input file
is strictly more capable than any team, so a "team vs single agent" experiment
on co-located data can only ever measure the team's overhead. Splitting the
inputs makes coordination *required*, and that is the only setting where the
question has a non-trivial answer.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentevo import build_scenario
from agentevo.llm import ScriptedLLM
from agentevo.tasks import TaskSpec


def _read_then_finish(path: str = "data.csv") -> list[str]:
    return [
        json.dumps({"thought": "look", "tool": "read_file", "args": {"path": path}}),
        json.dumps({"thought": "done", "final": "ok"}),
    ]


def _spec(**kwargs) -> TaskSpec:
    base = dict(
        task_id="t1",
        family="f",
        description="read data.csv",
        artifacts=("out.md",),
        min_bytes=0,
        min_lines=0,
    )
    base.update(kwargs)
    return TaskSpec(**base)


def _scenario(tmp_path: Path, replies_by_agent: dict[str, list[str]]):
    def factory(name: str):
        return ScriptedLLM(
            replies_by_agent.get(name, [json.dumps({"thought": "t", "final": "ok"})]),
            name=f"scripted:{name}",
        )

    return build_scenario(
        tmp_path / "run",
        teammates=(("a1", ("f",)), ("a2", ("f",))),
        llm_factory=factory,
        sandbox="docker",
    )


def test_a_seed_can_be_planted_in_someone_else_s_workspace(tmp_path: Path) -> None:
    """The runner does not have to be the holder.

    This is the whole point: agent ``a2`` runs the task but the file belongs to
    ``a1``, so ``a2`` cannot read it -- it has to ask. If the file quietly
    landed in the runner's workspace instead, the task would be solvable alone
    and the experiment would measure nothing.
    """
    scenario = _scenario(tmp_path, {"a2": _read_then_finish()})
    spec = _spec(
        assignee="a2",
        seed_files=(("data.csv", "x,y\n1,2\n"),),
        seed_owners=(("data.csv", "a1"),),
    )
    goal = scenario.run_specs([spec], run_label="r")
    invocation = goal.steps[0].result.invocations[0]
    # The read must have failed: the file is in a1's workspace, not a2's.
    assert invocation.ok is False
    assert "data.csv" in (invocation.error or "")


def test_the_default_owner_is_the_agent_running_the_task(tmp_path: Path) -> None:
    """Everything without a declared owner behaves exactly as before."""
    scenario = _scenario(tmp_path, {"a2": _read_then_finish()})
    spec = _spec(
        assignee="a2",
        seed_files=(("data.csv", "x,y\n1,2\n"),),
    )
    goal = scenario.run_specs([spec], run_label="r")
    invocation = goal.steps[0].result.invocations[0]
    assert invocation.ok is True, invocation.error


def test_seeds_are_cleaned_up_from_every_workspace(tmp_path: Path) -> None:
    """A seed is this task's input, not something the next task inherits."""
    scenario = _scenario(tmp_path, {})
    spec = _spec(
        assignee="a2",
        seed_files=(("data.csv", "x\n"),),
        seed_owners=(("data.csv", "a1"),),
    )
    scenario.run_specs([spec], run_label="r")
    assert not scenario.agents["a1"].workspace.exists("data.csv")


def test_seeds_for_splits_by_declared_owner() -> None:
    spec = _spec(
        seed_files=(("a.csv", "1"), ("b.csv", "2")),
        seed_owners=(("b.csv", "other"),),
    )
    assert spec.seeds_for("runner", "runner") == {"a.csv": "1"}
    assert spec.seeds_for("other", "runner") == {"b.csv": "2"}
    assert spec.seeds_for("nobody", "runner") == {}


def test_a_task_can_declare_the_tasks_it_waits_for(tmp_path: Path) -> None:
    """``depends_on`` becomes a real board edge, not a scheduling hint."""
    scenario = _scenario(tmp_path, {})
    first = _spec(task_id="first")
    second = _spec(task_id="second", depends_on=("first",))
    scenario.run_specs([first, second], run_label="r")
    board = {task.title: task for task in scenario.team.list_tasks()}
    assert board["second"].deps == (board["first"].task_id,)


def test_a_dependency_on_a_later_task_is_refused(tmp_path: Path) -> None:
    """Forward references would make the plan ambiguous; refuse them loudly."""
    scenario = _scenario(tmp_path, {})
    first = _spec(task_id="first", depends_on=("second",))
    second = _spec(task_id="second")
    with pytest.raises(ValueError, match="not an earlier task"):
        scenario.run_specs([first, second], run_label="r")


def test_the_two_fields_survive_a_round_trip_through_json(tmp_path: Path) -> None:
    """A task set is data; these have to be expressible in the file format."""
    from agentevo.tasks import load_task_specs

    path = tmp_path / "set.json"
    path.write_text(
        json.dumps(
            {
                "tasks": [
                    {
                        "task_id": "a",
                        "family": "f",
                        "description": "d",
                        "seed_files": ["data.csv"],
                        "seed_contents": {"data.csv": "x\n"},
                        "seed_owners": {"data.csv": "a1"},
                        "depends_on": ["b"],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (spec,) = load_task_specs(path)
    assert spec.seed_owners == (("data.csv", "a1"),)
    assert spec.depends_on == ("b",)
    assert spec.seed_map() == {"data.csv": "x\n"}


def test_exporting_a_task_spec_preserves_every_execution_field() -> None:
    original = _spec(
        task_id="child",
        depends_on=("parent",),
        seed_files=(("input.csv", "x,y\n1,2\n"),),
        seed_owners=(("input.csv", "owner"),),
        golden=(("out.md", "golden output\n"),),
        assignee="runner",
    )

    restored = TaskSpec.from_dict(original.as_dict())

    assert restored == original
    assert restored.depends_on == ("parent",)
    assert restored.seed_owners == (("input.csv", "owner"),)
    assert restored.golden == (("out.md", "golden output\n"),)
