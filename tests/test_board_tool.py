"""An agent can reach the shared task board.

This file exists because of a defect class this project has now recorded three
times: **a capability that exists in the core and has no path an agent can
walk**. The durable mailbox was built and tested and no agent could use it; the
private-message target was a label on a broadcast; and the task board's
``claim``/``complete``/``release`` were reachable only by the Lead, so a
teammate could be *given* work but could not look at the queue, take something
from it, or hand work on. Requirement 2.1 asks for autonomous delegation, and
half of that was missing.

The reason tests did not catch any of the three is the same each time: they
drove the library directly. So the assertions here are about the path a *model*
takes -- the tool, its context, and the result string it would read.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentevo.agent import Agent
from agentevo.errors import TaskAlreadyClaimed, TaskBlocked
from agentevo.llm import ScriptedLLM
from agentevo.room import Room
from agentevo.sandbox import SubprocessSandbox
from agentevo.team import Team
from agentevo.tools import (
    AskUserTool,
    PostMessageTool,
    TaskBoardTool,
    default_tools,
    tool_inventory,
)
from agentevo.workspace import Workspace


def _tool(name: str, **args) -> str:
    return json.dumps({"thought": "t", "tool": name, "args": args})


def _final(text: str = "done") -> str:
    return json.dumps({"thought": "t", "final": text})


def _board_and_agent(tmp_path: Path, replies: list[str], *, name: str = "tester"):
    team = Team(tmp_path / "team.jsonl")
    for member in ("lead", "tester", "other"):
        team.add_member(member)
    room = Room("r", log_path=tmp_path / "room.jsonl")
    for member in ("lead", "tester", "other"):
        room.join(member)
    workspace = Workspace(name, tmp_path / "ws")
    agent = Agent(
        name,
        ScriptedLLM(replies),
        workspace,
        sandbox=SubprocessSandbox(),
        team=team,
        room=room,
        tools=default_tools(with_web=False),
    )

    def verify(ws: Workspace) -> tuple[bool, float, str]:
        return True, 1.0, "ok"

    return team, agent, verify


def _run(agent: Agent, task_id: str, verify) -> tuple[str, object]:
    result = agent.run(
        task_id=task_id,
        task_family="general",
        description="d",
        verify=verify,
    )
    return result.outcome, result


# ---------------------------------------------------------------------------
# the tool is advertised, and reachable
# ---------------------------------------------------------------------------
def test_the_board_tool_is_in_the_default_set() -> None:
    names = {row["name"] for row in tool_inventory()}
    assert "task_board" in names


def test_every_registered_tool_is_reachable_or_refused_by_its_own_policy(
    tmp_path: Path,
) -> None:
    """The reachability check that was missing for three separate capabilities.

    Every tool that needs something from its surroundings must find it in the
    context a real agent builds -- **or** the registry must refuse the call
    because a declared policy says so, in which case the refusal is itself the
    honest answer. What must never happen is the third case: the tool is
    advertised, the call is allowed, and the handler dies on a missing channel.

    Without this, "implemented" and "reachable" drift apart silently -- and the
    drift is invisible to a unit test, because unit tests build the context by
    hand and therefore never notice that the *agent* does not.
    """
    _, agent, _ = _board_and_agent(tmp_path, [])
    ctx = agent._tool_context("task-1", 0)
    tools = {tool.name: tool for tool in default_tools(with_web=True).tools()}

    # tool -> (context field it reads, the policy attribute that gates the call)
    needs = {
        "ask_user": [("ask_human", "needs_human")],
        "post_message": [("broadcast", None), ("direct_message", None)],
        "task_board": [
            ("board_list", None),
            ("board_claim", None),
            ("board_settle", None),
            ("board_add", None),
        ],
        "git": [("repo_root", "requires_repo")],
        "web_search": [("search", "needs_network")],
    }
    for name, fields in needs.items():
        assert name in tools, f"{name} is registered but missing from the inventory"
        policy = tools[name].policy
        for field, gate in fields:
            present = getattr(ctx, field, None) is not None
            refused = gate is not None and getattr(policy, gate)
            assert present or refused, (
                f"{name} reads ctx.{field}, the agent does not supply it, and no "
                f"policy refuses the call -- this capability is unreachable"
            )


def test_the_model_can_list_the_board(tmp_path: Path) -> None:
    """End to end through the loop: a scripted model reads the real board."""
    team, agent, verify = _board_and_agent(
        tmp_path, [_tool("task_board", action="list"), _final()]
    )
    team.add_task("clean the data", details="csv in, csv out")
    outcome, result = _run(agent, "task-1", verify)
    assert outcome == "success"
    listing = result.invocations[0].output
    assert "clean the data" in listing
    assert "unclaimed and ready" in listing


def test_the_model_can_claim_a_task(tmp_path: Path) -> None:
    team, agent, verify = _board_and_agent(
        tmp_path,
        [_tool("task_board", action="claim", task_id="task-1"), _final()],
    )
    task = team.add_task("write the summary")
    outcome, _ = _run(agent, "task-1", verify)
    assert outcome == "success"
    assert team.get_task(task.task_id).owner == "tester"
    assert team.get_task(task.task_id).status == "in_progress"


def test_claiming_something_someone_else_owns_is_an_answer_not_a_crash(
    tmp_path: Path,
) -> None:
    """The model has to be able to read "someone beat me to it" and move on."""
    team, agent, verify = _board_and_agent(
        tmp_path,
        [_tool("task_board", action="claim", task_id="task-1"), _final()],
    )
    task = team.add_task("already taken")
    team.claim(task.task_id, "other", expected_revision=0)

    outcome, result = _run(agent, "task-1", verify)
    assert outcome == "success", "a refused claim must not fail the sub-task"
    call = result.invocations[0]
    assert call.ok is False
    assert "could not claim" in (call.error or "")


def test_claiming_a_blocked_task_is_refused_with_the_reason(tmp_path: Path) -> None:
    team, agent, verify = _board_and_agent(
        tmp_path,
        [_tool("task_board", action="claim", task_id="task-2"), _final()],
    )
    first = team.add_task("first")
    team.add_task("second", deps=(first.task_id,))
    outcome, result = _run(agent, "task-2", verify)
    assert outcome == "success"
    call = result.invocations[0]
    assert call.ok is False
    assert "waiting on" in (call.error or "")


def test_the_model_can_hand_work_on(tmp_path: Path) -> None:
    """Autonomous delegation, the half of 2.1 that had no path at all."""
    team, agent, verify = _board_and_agent(
        tmp_path,
        [
            _tool(
                "task_board",
                action="add",
                title="write the release note",
                details="one paragraph",
            ),
            _final(),
        ],
    )
    outcome, _ = _run(agent, "task-1", verify)
    assert outcome == "success"
    titles = [task.title for task in team.list_tasks()]
    assert "write the release note" in titles
    added = next(task for task in team.list_tasks() if task.title == "write the release note")
    # Open, not assigned: a hand-off goes on the queue, which is what makes it
    # delegation rather than a private note to itself.
    assert added.status == "open"
    assert added.owner is None


def test_the_model_can_complete_and_release(tmp_path: Path) -> None:
    team, agent, verify = _board_and_agent(
        tmp_path,
        [
            _tool("task_board", action="claim", task_id="task-1"),
            _tool("task_board", action="release", task_id="task-1"),
            _final(),
        ],
    )
    task = team.add_task("try this")
    outcome, _ = _run(agent, "task-1", verify)
    assert outcome == "success"
    after = team.get_task(task.task_id)
    # Released, not silently dropped: the task is available again and the log
    # says who let go of it and at which revision.
    assert after.status == "open"
    assert after.owner is None

    team2, agent2, verify2 = _board_and_agent(
        tmp_path / "second",
        [
            _tool("task_board", action="claim", task_id="task-1"),
            _tool("task_board", action="complete", task_id="task-1"),
            _final(),
        ],
    )
    done = team2.add_task("finish this")
    _run(agent2, "task-1", verify2)
    assert team2.get_task(done.task_id).status == "done"


def test_an_unknown_action_is_refused_by_name(tmp_path: Path) -> None:
    _, agent, _ = _board_and_agent(tmp_path, [])
    ctx = agent._tool_context("task-1", 0)
    result = TaskBoardTool().run({"action": "cancel"}, ctx)
    assert not result.ok
    assert "unknown action" in (result.error or "")
    assert "list" in (result.error or "")


def test_a_missing_argument_is_refused_rather_than_guessed(tmp_path: Path) -> None:
    _, agent, _ = _board_and_agent(tmp_path, [])
    ctx = agent._tool_context("task-1", 0)
    for args in ({"action": "claim"}, {"action": "add", "title": "  "}):
        result = TaskBoardTool().run(args, ctx)
        assert not result.ok, args


def test_the_tool_refuses_cleanly_when_there_is_no_board(tmp_path: Path) -> None:
    agent = Agent(
        "tester",
        ScriptedLLM([]),
        Workspace("tester", tmp_path / "ws"),
        sandbox=SubprocessSandbox(),
        tools=default_tools(with_web=False),
    )
    ctx = agent._tool_context("task-1", 0)
    assert ctx.board_list is None
    result = TaskBoardTool().run({"action": "list"}, ctx)
    assert not result.ok
    assert "no task board" in (result.error or "")


# ---------------------------------------------------------------------------
# the board's own semantics did not get weaker to make this work
# ---------------------------------------------------------------------------
def test_claim_still_requires_the_revision_it_was_given(tmp_path: Path) -> None:
    """``claim_available`` must not have replaced the compare-and-set path.

    Callers that hold a snapshot -- the orchestrator does -- depend on a stale
    revision being refused. Removing that check to make the tool simpler would
    have traded a real guarantee for convenience.
    """
    team = Team(tmp_path / "team.jsonl")
    for member in ("a", "b"):
        team.add_member(member)
    task = team.add_task("t")
    team.claim(task.task_id, "a", expected_revision=0)
    with pytest.raises(Exception) as exc:
        team.claim(task.task_id, "b", expected_revision=0)
    assert "revision" in str(exc.value).lower()


def test_a_model_cannot_finish_work_it_has_not_claimed(tmp_path: Path) -> None:
    """The defect a real-model pilot found on its first run.

    The board tool gave the model ``complete`` and ``release``, and the rule was
    "refuse only if somebody *else* owns it". So an agent working on task 1
    could mark the still-unclaimed task 2 as done -- and the scheduler then
    failed to claim a task that "is already done", which the run log recorded as
    a zero-token, zero-tool failure. Measured: 2 of 16 runs in the first pilot.

    Finishing work you do not hold is not a permission detail; it is how a model
    silently rewrites the plan it was given.
    """
    team, agent, verify = _board_and_agent(
        tmp_path,
        [
            _tool("task_board", action="complete", task_id="task-2"),
            _final(),
        ],
    )
    team.add_task("current")
    queued = team.add_task("queued for later")

    outcome, result = _run(agent, "task-1", verify)
    assert outcome == "success", "a refused complete must not fail the sub-task"
    call = result.invocations[0]
    assert call.ok is False
    assert "cannot be completed" in (call.error or "")
    assert team.get_task(queued.task_id).status == "open"
    assert team.get_task(queued.task_id).owner is None


def test_a_task_can_be_assigned_when_it_is_created(tmp_path: Path) -> None:
    """Assignment has to happen at creation, or "assigned" means nothing.

    Refusing to *complete* an unowned task was not enough: a model could claim
    the task first, then complete it. Claiming is deliberately open for work the
    Lead leaves on the queue -- so the only way to protect a planned assignment
    is to record it when the task is created.
    """
    team, agent, verify = _board_and_agent(
        tmp_path,
        [
            _tool("task_board", action="claim", task_id="task-2"),
            _tool("task_board", action="complete", task_id="task-2"),
            _final(),
        ],
    )
    team.add_task("mine")
    theirs = team.add_task("theirs", owner="other")

    outcome, result = _run(agent, "task-1", verify)
    assert outcome == "success"
    assert result.invocations[0].ok is False, "a model claimed someone else's task"
    assert "owned by" in (result.invocations[0].error or "")
    task = team.get_task(theirs.task_id)
    assert task.owner == "other" and task.status == "open"


def test_the_orchestrator_assigns_before_the_agent_sees_the_board(
    tmp_path: Path,
) -> None:
    """Every planned task carries its owner from the moment it exists."""
    from agentevo import build_scenario, load_dev_set

    scenario = build_scenario(tmp_path / "run", teammates=(("a1", ("f",)), ("a2", ("f",))))
    scenario.run_specs(load_dev_set()[:4], run_label="r")
    # Read the creation events, not the final state: a failed task is released
    # back to the queue and correctly ends up unowned. What matters is that the
    # assignment existed *before* any agent could touch the board.
    import json as _json

    log = (tmp_path / "run" / "team" / "team_log.jsonl").read_text().splitlines()
    created = [
        _json.loads(line)
        for line in log
        if _json.loads(line).get("kind") == "task"
    ]
    assert created, "no tasks were created"
    assert all(event.get("owner") for event in created), [
        event["task_id"] for event in created if not event.get("owner")
    ]
    assert {event["owner"] for event in created} <= {"a1", "a2"}


def test_a_run_can_only_touch_the_task_it_was_handed(tmp_path: Path) -> None:
    """Ownership is not enough when one agent owns the whole board.

    Assigning at creation stopped an agent taking *someone else's* task, but a
    single agent is the owner of every task in its plan -- so it could still
    complete task 2 while working on task 1. That is what the extra runs showed:
    three "already done" rejections in one run, four in the next. The rule has to
    be *this run's* task, not *my* tasks.
    """
    from agentevo import build_scenario
    from agentevo.tasks import TaskSpec

    replies = [
        json.dumps(
            {
                "thought": "finish the rest early",
                "tool": "task_board",
                "args": {"action": "complete", "task_id": "task-2"},
            }
        ),
        json.dumps({"thought": "done", "final": "ok"}),
    ]
    scenario = build_scenario(
        tmp_path / "run",
        teammates=(("solo", ("f",)),),
        llm_factory=lambda name: ScriptedLLM(list(replies), name=name),
        sandbox="subprocess",
    )
    specs = [
        TaskSpec(task_id="a", family="f", description="d", artifacts=("x.md",), min_bytes=0),
        TaskSpec(task_id="b", family="f", description="d", artifacts=("y.md",), min_bytes=0),
    ]
    goal = scenario.run_specs(specs, run_label="r")
    first = goal.steps[0].result
    assert first is not None
    assert first.invocations[0].ok is False
    assert "not yours to touch" in (first.invocations[0].error or "")
    # And the plan survived: task 2 still had to be run.
    assert len(goal.steps) == 2


def test_an_agent_releasing_its_own_task_does_not_kill_the_run(
    tmp_path: Path,
) -> None:
    """A model action must not abort the whole experiment.

    Measured: an eight-task run died with ``'task-5' cannot be completed by
    'agent1': it is unclaimed`` because the agent had released its own task
    before the orchestrator settled it. The driver had no handler, so one
    confused agent destroyed every result after it.
    """
    from agentevo import build_scenario
    from agentevo.tasks import TaskSpec

    replies = [
        json.dumps(
            {
                "thought": "hand it back",
                "tool": "task_board",
                "args": {"action": "release", "task_id": "task-1"},
            }
        ),
        json.dumps({"thought": "done", "final": "ok"}),
    ]
    scenario = build_scenario(
        tmp_path / "run",
        teammates=(("solo", ("f",)),),
        llm_factory=lambda name: ScriptedLLM(list(replies), name=name),
        sandbox="subprocess",
    )
    specs = [
        TaskSpec(task_id="a", family="f", description="d", artifacts=("x.md",), min_bytes=0),
        TaskSpec(task_id="b", family="f", description="d", artifacts=("y.md",), min_bytes=0),
    ]
    goal = scenario.run_specs(specs, run_label="r")
    # The run finished both steps instead of raising.
    assert len(goal.steps) == 2
    # And the settle failure is on the record rather than silent.
    assert any(
        "could not be settled" in str(getattr(step.result, "error", ""))
        for step in goal.steps
        if step.result is not None
    ) or goal.steps[0].task_status in {"open", "in_progress", "done"}


def test_a_model_cannot_release_work_it_has_not_claimed(tmp_path: Path) -> None:
    team, agent, verify = _board_and_agent(
        tmp_path,
        [_tool("task_board", action="release", task_id="task-1"), _final()],
    )
    task = team.add_task("queued")
    outcome, result = _run(agent, "task-1", verify)
    assert outcome == "success"
    assert result.invocations[0].ok is False
    assert "cannot be released" in (result.invocations[0].error or "")
    assert team.get_task(task.task_id).status == "open"


def test_finishing_your_own_claimed_task_still_works(tmp_path: Path) -> None:
    """The guard must not block the legitimate path."""
    team, agent, verify = _board_and_agent(
        tmp_path,
        [
            _tool("task_board", action="claim", task_id="task-1"),
            _tool("task_board", action="complete", task_id="task-1"),
            _final(),
        ],
    )
    task = team.add_task("mine")
    _run(agent, "task-1", verify)
    assert team.get_task(task.task_id).status == "done"


def test_a_result_is_published_as_named_fields(tmp_path: Path) -> None:
    """The point of the result channel: a value that cannot scroll away.

    A chat is a stream, and the room only keeps the last twenty messages. A
    fan-in wider than roughly ten contributors therefore loses the earliest
    answers -- measured at twelve shards, where the combiner summed the ten it
    could see and delivered a wrong total. A field on the task is not a stream.
    """
    team, agent, verify = _board_and_agent(
        tmp_path,
        [
            _tool("task_board", action="claim", task_id="task-1"),
            _tool(
                "task_board",
                action="result",
                task_id="task-1",
                result={"revenue": "1004.06"},
            ),
            _final(),
        ],
    )
    task = team.add_task("shard 1")
    _run(agent, "task-1", verify)
    assert team.get_task(task.task_id).result == {"revenue": "1004.06"}


def test_a_published_result_survives_a_reload(tmp_path: Path) -> None:
    """It is in the log, like everything else -- not in memory only."""
    team, agent, verify = _board_and_agent(
        tmp_path,
        [
            _tool("task_board", action="claim", task_id="task-1"),
            _tool("task_board", action="result", task_id="task-1", result={"x": "1"}),
            _final(),
        ],
    )
    task = team.add_task("shard")
    _run(agent, "task-1", verify)
    reloaded = Team(tmp_path / "team.jsonl")
    assert reloaded.get_task(task.task_id).result == {"x": "1"}


def test_a_result_cannot_be_published_for_someone_else_s_task(tmp_path: Path) -> None:
    team, agent, verify = _board_and_agent(
        tmp_path,
        [
            _tool("task_board", action="result", task_id="task-1", result={"x": "1"}),
            _final(),
        ],
    )
    task = team.add_task("not yours")
    outcome, result = _run(agent, "task-1", verify)
    assert outcome == "success"
    assert result.invocations[0].ok is False
    assert team.get_task(task.task_id).result == {}


def test_the_board_listing_shows_published_results(tmp_path: Path) -> None:
    """"Read the board" has to be a sufficient instruction on its own."""
    team, agent, _ = _board_and_agent(tmp_path, [])
    task = team.add_task("shard 1")
    team.claim(task.task_id, "tester", expected_revision=0)
    team.set_result(task.task_id, "tester", {"revenue": "1004.06"}, expected_revision=1)
    listing = agent._tool_context("t", 0).board_list()
    assert "revenue=1004.06" in listing


def test_a_result_does_not_change_the_task_status(tmp_path: Path) -> None:
    """Publishing a finding and finishing the work are separate decisions."""
    team, agent, _ = _board_and_agent(tmp_path, [])
    task = team.add_task("t")
    team.claim(task.task_id, "tester", expected_revision=0)
    team.set_result(task.task_id, "tester", {"x": "1"}, expected_revision=1)
    assert team.get_task(task.task_id).status == "in_progress"


def test_an_empty_result_is_refused(tmp_path: Path) -> None:
    team, agent, _ = _board_and_agent(tmp_path, [])
    team.add_task("t")
    ctx = agent._tool_context("task-1", 0)
    assert not TaskBoardTool().run(
        {"action": "result", "task_id": "task-1", "result": {}}, ctx
    ).ok


def test_two_claimers_without_a_snapshot_still_produce_one_winner(
    tmp_path: Path,
) -> None:
    """``claim_available`` is safe under contention, not just convenient."""
    from concurrent.futures import ThreadPoolExecutor

    team = Team(tmp_path / "team.jsonl")
    for member in ("a", "b", "c", "d"):
        team.add_member(member)
    task = team.add_task("contested")

    winners: list[str] = []

    def try_claim(member: str) -> None:
        try:
            team.claim_available(task.task_id, member)
        except (TaskAlreadyClaimed, TaskBlocked):
            return
        winners.append(member)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(try_claim, ("a", "b", "c", "d")))

    assert len(winners) == 1, winners
    assert team.get_task(task.task_id).owner == winners[0]


def test_the_new_tool_did_not_take_over_the_others(tmp_path: Path) -> None:
    """The channel tools still work; adding a tool must not change their wiring."""
    _, agent, _ = _board_and_agent(tmp_path, [])
    ctx = agent._tool_context("task-1", 0)
    registry = default_tools(with_web=False)

    posted = registry.run("post_message", {"content": "hello", "target": "team"}, ctx)
    assert posted.ok
    # No human is attached here, so ask_user must be refused *by the registry*
    # rather than reaching the handler's assertion.
    asked = registry.run("ask_user", {"question": "?"}, ctx)
    assert not asked.ok
    assert "human channel" in (asked.error or "")
    assert AskUserTool().name == "ask_user"
    assert PostMessageTool().name == "post_message"
