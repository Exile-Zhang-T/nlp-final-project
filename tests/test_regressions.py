"""Regression tests for defects found during an adversarial self-review.

Each test names the defect it locks down, so a future change that reintroduces
it fails here with a readable reason rather than silently.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from agentevo import TASKS, build_scenario
from agentevo.agent import parse_action
from agentevo.errors import TaskAlreadyDone
from agentevo.llm import ScriptedLLM
from agentevo.memory import MIN_USES_FOR_PRUNE, AgentMemory
from agentevo.metrics import Metrics, RunRecord
from agentevo.orchestrator import Orchestrator
from agentevo.tasks import TaskSpec
from agentevo.team import Team
from agentevo.workspace import MAX_WRITE_BYTES, Workspace
from agentevo.scenario import SCENARIO_MARKER


# ---------------------------------------------------------------------------
# Defect 1: build_scenario wiped whatever directory it was pointed at.
# ---------------------------------------------------------------------------
def test_scenario_refuses_to_clean_a_foreign_directory(tmp_path: Path) -> None:
    victim = tmp_path / "important-user-data"
    victim.mkdir()
    precious = victim / "irreplaceable.txt"
    precious.write_text("do not delete me")

    with pytest.raises(ValueError, match="refusing to clean"):
        build_scenario(victim)

    assert precious.exists(), "a directory without our marker must be untouched"
    assert precious.read_text() == "do not delete me"


def test_scenario_cleans_its_own_directory(tmp_path: Path) -> None:
    base = tmp_path / "run"
    build_scenario(base)
    assert (base / SCENARIO_MARKER).exists()

    stale = base / "leftover.txt"
    stale.write_text("from a previous run")
    build_scenario(base)  # marker present -> safe to rebuild
    assert not stale.exists()
    assert (base / SCENARIO_MARKER).exists()


def test_scenario_refuses_a_file_as_the_target(tmp_path: Path) -> None:
    target = tmp_path / "a-file"
    target.write_text("x")
    with pytest.raises(ValueError, match="not a directory"):
        build_scenario(target)


def test_scenario_clean_false_keeps_existing_content(tmp_path: Path) -> None:
    base = tmp_path / "run"
    base.mkdir()
    keep = base / "notes.md"
    keep.write_text("mine")
    build_scenario(base, clean=False)
    assert keep.read_text() == "mine"


# ---------------------------------------------------------------------------
# Defect 2: orchestrator raised StopIteration when it had no agents.
# ---------------------------------------------------------------------------
def test_orchestrator_without_agents_raises_a_clear_error(tmp_path: Path) -> None:
    team = Team(tmp_path / "team.jsonl")
    team.add_member("lead", role="lead")
    orchestrator = Orchestrator(team, {}, metrics=Metrics())

    with pytest.raises(ValueError, match="no agents"):
        orchestrator.run_specs(TASKS[:1], run_label="x")


def test_orchestrator_with_no_specs_is_a_no_op(tmp_path: Path) -> None:
    team = Team(tmp_path / "team.jsonl")
    team.add_member("lead", role="lead")
    orchestrator = Orchestrator(team, {}, metrics=Metrics())
    goal = orchestrator.run_specs([], run_label="x")
    assert goal.steps == []
    assert goal.completion_rate == 0.0


# ---------------------------------------------------------------------------
# Defect 3: the verifier accepted an output left behind by an earlier task
# even when the current task made no tool call at all.
# ---------------------------------------------------------------------------
def test_a_task_cannot_pass_with_an_unmodified_artifact_from_an_earlier_task(
    tmp_path: Path,
) -> None:
    replies = [
        '{"tool":"write_file","args":{"path":"answer.txt","content":"old\\n"}}',
        '{"final":"first done"}',
        '{"final":"second done without doing work"}',
    ]
    scenario = build_scenario(
        tmp_path / "run",
        teammates=(("worker", ("f",)),),
        llm_factory=lambda name: ScriptedLLM(list(replies), name=name),
        sandbox="docker",
    )
    specs = [
        TaskSpec(
            task_id="first",
            family="f",
            description="write answer.txt",
            artifacts=("answer.txt",),
        ),
        TaskSpec(
            task_id="second",
            family="f",
            description="write a new answer.txt",
            artifacts=("answer.txt",),
        ),
    ]

    goal = scenario.run_specs(specs, run_label="stale-artifact")

    assert goal.steps[0].result is not None
    assert goal.steps[0].result.outcome == "success"
    assert goal.steps[1].result is not None
    assert goal.steps[1].result.outcome == "failure"
    assert goal.steps[1].result.artifacts == []
    assert "not modified by this task" in (goal.steps[1].result.error or "")


def test_a_board_settlement_failure_makes_the_task_outcome_fail(
    tmp_path: Path,
) -> None:
    replies = [
        '{"tool":"task_board","args":{"action":"release"}}',
        '{"tool":"write_file","args":{"path":"answer.txt","content":"valid\\n"}}',
        '{"final":"work finished after releasing the board item"}',
    ]
    scenario = build_scenario(
        tmp_path / "run",
        teammates=(("worker", ("f",)),),
        llm_factory=lambda name: ScriptedLLM(list(replies), name=name),
        sandbox="docker",
    )
    spec = TaskSpec(
        task_id="released",
        family="f",
        description="write answer.txt",
        artifacts=("answer.txt",),
    )

    goal = scenario.run_specs([spec], run_label="settlement")
    result = goal.steps[0].result
    task = scenario.team.list_tasks()[0]

    assert result is not None
    assert task.status == "open"
    assert result.outcome == "failure"
    assert goal.outcome == "failure"
    assert "board did not accept the outcome" in (result.error or "")


def test_an_agent_exception_releases_the_task_and_restores_runtime_state(
    tmp_path: Path,
) -> None:
    scenario = build_scenario(
        tmp_path / "run",
        teammates=(("worker", ("f",)),),
        sandbox="docker",
    )
    spec = TaskSpec(
        task_id="explodes",
        family="f",
        description="write answer.txt",
        artifacts=("answer.txt",),
        seed_files=(("input.txt", "temporary input"),),
    )

    def explode(**kwargs):
        raise RuntimeError("simulated store failure after claim")

    scenario.agents["worker"].run = explode  # type: ignore[method-assign]
    try:
        goal = scenario.run_specs([spec], run_label="exception")
    except RuntimeError as exc:
        pytest.fail(f"one agent exception escaped the scheduler: {exc}")

    result = goal.steps[0].result
    task = scenario.team.list_tasks()[0]
    records = scenario.metrics.records()

    assert result is not None
    assert result.outcome == "failure"
    assert "simulated store failure" in (result.error or "")
    assert task.status == "open"
    assert task.owner is None
    assert scenario.team.get_member("worker").status == "idle"
    assert not scenario.agents["worker"].workspace.exists("input.txt")
    assert len(records) == 1
    assert records[0].outcome == "failure"


# ---------------------------------------------------------------------------
# Defect 4: a cancelled task could still be claimed.
# ---------------------------------------------------------------------------
def test_cancelled_task_cannot_be_claimed(tmp_path: Path) -> None:
    team = Team(tmp_path / "team.jsonl")
    team.add_member("a")
    task = team.add_task("cancelled work")
    team.cancel(task.task_id, expected_revision=0)

    with pytest.raises(TaskAlreadyDone, match="cancelled"):
        team.claim(task.task_id, "a", expected_revision=1)
    assert team.get_task(task.task_id).status == "cancelled"


# ---------------------------------------------------------------------------
# Defect 5: append() skipped the size limit and the post-mkdir re-check.
# ---------------------------------------------------------------------------
def test_append_enforces_the_size_limit(tmp_path: Path) -> None:
    ws = Workspace("a", tmp_path / "a")
    with pytest.raises(ValueError):
        ws.append("big.txt", "x" * (MAX_WRITE_BYTES + 1))
    assert ws.list() == []


@pytest.mark.skipif(os.name == "nt", reason="symlink semantics differ on Windows")
def test_append_refuses_a_symlinked_parent(tmp_path: Path) -> None:
    ws = Workspace("a", tmp_path / "a")
    outside = tmp_path / "outside"
    outside.mkdir()
    (ws.root / "link").symlink_to(outside, target_is_directory=True)

    with pytest.raises(Exception):
        ws.append("link/escaped.txt", "nope")
    assert not (outside / "escaped.txt").exists()


# ---------------------------------------------------------------------------
# Defect 6: listing exposed files reachable only through an escaping symlink.
# ---------------------------------------------------------------------------
@pytest.mark.skipif(os.name == "nt", reason="symlink semantics differ on Windows")
def test_listing_hides_escaping_symlinks(tmp_path: Path) -> None:
    ws = Workspace("a", tmp_path / "a")
    ws.write("real.txt", "mine")
    secret = tmp_path / "secret.txt"
    secret.write_text("not yours")
    (ws.root / "peek.txt").symlink_to(secret)

    listing = ws.list()
    assert "real.txt" in listing
    assert "peek.txt" not in listing, "a link pointing outside must not be listed"
    assert all(p.name != "peek.txt" for p in ws.walk())


# ---------------------------------------------------------------------------
# Defect 7: deprecate() silently gave up on a lesson with a strong history.
# ---------------------------------------------------------------------------
def test_deprecate_works_on_a_heavily_used_lesson(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    lesson = memory.add_lesson("looks great but fails in practice", task_family="f")
    for _ in range(100):
        memory.record_feedback(lesson.lesson_id, success=True)
    assert lesson.status == "active"

    memory.deprecate(lesson.lesson_id)
    assert lesson.status == "deprecated", (
        "a long successful history must still be retirable when the operator says so"
    )
    assert lesson.weight < 0.4


def test_deprecate_respects_the_minimum_evidence_bar(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    lesson = memory.add_lesson("brand new", task_family="f")
    memory.deprecate(lesson.lesson_id)
    assert lesson.used_count >= MIN_USES_FOR_PRUNE
    assert lesson.status == "deprecated"


def test_deprecate_is_a_no_op_on_an_already_deprecated_lesson(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    lesson = memory.add_lesson("already retired", task_family="f")
    memory.deprecate(lesson.lesson_id)
    used_before = lesson.used_count
    memory.deprecate(lesson.lesson_id)
    assert lesson.used_count == used_before


# ---------------------------------------------------------------------------
# Defect 8: reset=True destroyed the previous run's evidence at construction,
# so an interrupted run left the log empty rather than intact.
# ---------------------------------------------------------------------------
def test_metrics_reset_is_deferred_until_the_first_record(tmp_path: Path) -> None:
    path = tmp_path / "runs.jsonl"
    path.write_text("previous run\n", encoding="utf-8")

    Metrics(path, reset=True)  # constructed but nothing recorded
    assert path.read_text() == "previous run\n", (
        "an aborted run must leave the earlier evidence alone"
    )

    metrics = Metrics(path, reset=True)
    metrics.record(
        RunRecord(
            task_id="t",
            task_family="f",
            agent_id="a",
            outcome="success",
            score=1.0,
            duration_sec=0.1,
            num_tool_calls=1,
            num_retries=0,
            attempt_index=1,
            memory_enabled=True,
            run_label="r",
        )
    )
    body = path.read_text()
    assert "previous run" not in body
    assert "success" in body


# ---------------------------------------------------------------------------
# Defect 9: the metric log could not be read back, so a report could only be
# regenerated by re-running the whole experiment -- and a report that cannot be
# regenerated is a report nobody dares to reformat.
# ---------------------------------------------------------------------------
def test_a_run_log_round_trips_back_into_records(tmp_path: Path) -> None:
    path = tmp_path / "runs.jsonl"
    metrics = Metrics(path, reset=True)
    original = RunRecord(
        task_id="t",
        task_family="f",
        agent_id="a",
        outcome="success",
        score=1.0,
        duration_sec=0.25,
        num_tool_calls=3,
        num_retries=1,
        attempt_index=2,
        memory_enabled=True,
        run_label="memory-on",
        retrieved_lessons=2,
        retrieved_skills=1,
    )
    metrics.record(original)

    loaded = Metrics.from_jsonl(path)
    assert len(loaded) == 1
    restored = loaded.records()[0]
    assert restored == original
    assert restored.recalled == 3
    assert loaded.overall().runs_with_recall == 1

    # A field added after the log was written must not make the old log
    # unreadable: it falls back to its default.
    path.write_text(
        '{"task_id": "t", "task_family": "f", "agent_id": "a", '
        '"outcome": "failure", "score": 0.0, "duration_sec": 0.0, '
        '"num_tool_calls": 0, "num_retries": 0, "attempt_index": 1, '
        '"memory_enabled": false, "run_label": "old"}\n',
        encoding="utf-8",
    )
    legacy = Metrics.from_jsonl(path)
    assert legacy.records()[0].retrieved_lessons == 0
    assert Metrics.from_jsonl(tmp_path / "absent.jsonl").records() == []


# ---------------------------------------------------------------------------
# Defect 10: the group-chat transcript was an uncontrolled transfer channel.
# The team_convention family exists to prove that a convention can only travel
# through distilled memory, but on the real model the agents broadcast the
# convention itself ("service / endpoint / contract") into the room, and the
# room is injected into every agent's prompt. The isolation test passed anyway
# because the deterministic mock happens not to broadcast. A control is needed.
# ---------------------------------------------------------------------------
def test_the_room_can_be_held_still_for_an_isolation_experiment(
    tmp_path: Path,
) -> None:
    for room_in_prompt, expected in ((True, True), (False, False)):
        scenario = build_scenario(
            tmp_path / f"room-{room_in_prompt}", room_in_prompt=room_in_prompt
        )
        scenario.room.post("researcher", "the format is service / endpoint / contract")
        agent = scenario.agents["engineer"]
        system = agent._initial_messages("team_convention", "write interface.md", [])[0]
        assert ("service / endpoint / contract" in system.content) is expected

        # The room still records the traffic either way: this controls what the
        # model *sees*, not whether the topology exists (requirement 2.1).
        assert scenario.room.stats()["messages"] == 1


def test_the_room_leak_is_real_not_hypothetical(tmp_path: Path) -> None:
    """Guard the reason the control exists, so it cannot be quietly removed."""
    scenario = build_scenario(tmp_path / "run")
    scenario.agents["researcher"]._execute(
        parse_action(
            '{"tool": "post_message", "args": {"content": "contract: what callers may assume"}}'
        ),
        task_id="t",
        questions_asked=0,
    )
    engineer = scenario.agents["engineer"]
    system = engineer._initial_messages("team_convention", "write interface.md", [])[0]
    assert "contract: what callers may assume" in system.content, (
        "a broadcast must be visible to the other agents; that is the topology"
    )
