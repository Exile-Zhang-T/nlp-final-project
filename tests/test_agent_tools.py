"""Integration: the new capability layers working inside the agent loop.

Unit tests cover each module alone. These check the wiring -- that a human
channel, a room, a sandbox and the tool registry are actually reachable from
the point where a model decision becomes an action.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentevo.agent import Agent
from agentevo.hitl import ApprovalPolicy, ScriptedChannel
from agentevo.llm import ScriptedLLM
from agentevo.memory import AgentMemory
from agentevo.room import Room
from agentevo.sandbox import DockerSandbox, SubprocessSandbox
from agentevo.team import Team
from agentevo.tools import FixtureSearchBackend, SearchHit, default_tools
from agentevo.workspace import Workspace


def _tool(name: str, **args) -> str:
    return json.dumps({"thought": "t", "tool": name, "args": args})


def _final(text: str = "done") -> str:
    return json.dumps({"thought": "t", "final": text})


def _verify_present(name: str):
    def verify(workspace: Workspace) -> tuple[bool, float, str]:
        if not workspace.exists(name):
            return False, 0.0, f"missing {name}"
        return True, 1.0, "ok"

    return verify


def _agent(tmp_path: Path, replies: list[str], **kwargs) -> Agent:
    memory = kwargs.pop("memory", None)
    return Agent(
        "tester",
        ScriptedLLM(replies),
        Workspace("tester", tmp_path / "ws"),
        memory=memory,
        sandbox=SubprocessSandbox(),
        **kwargs,
    )


# ---------------------------------------------------------------------------
# code execution from the loop
# ---------------------------------------------------------------------------
def test_agent_can_execute_code_and_use_the_result(tmp_path: Path) -> None:
    replies = [
        _tool("write_file", path="s.py", content="print(6*7)\n"),
        _tool("run_python", path="s.py"),
        _tool("write_file", path="out.txt", content="42\n"),
        _final(),
    ]
    agent = _agent(tmp_path, replies)
    result = agent.run(
        task_id="t",
        task_family="code_execution",
        description="run the program",
        verify=_verify_present("out.txt"),
    )
    assert result.outcome == "success"
    tools_used = [inv.tool for inv in result.invocations]
    assert tools_used == ["write_file", "run_python", "write_file"]
    assert "42" in result.invocations[1].output
    assert result.sandbox_backend == "subprocess"


def test_execution_is_recorded_in_the_episode(tmp_path: Path) -> None:
    memory = AgentMemory("tester", tmp_path / "mem")
    agent = _agent(
        tmp_path,
        [_tool("run_python", code="print(1)"), _final()],
        memory=memory,
    )
    agent.run(
        task_id="t", task_family="f", description="run", verify=_verify_present("nothing")
    )
    episode = memory.episodes()[0]
    assert episode.num_tool_calls == 1
    assert episode.tool_calls[0]["tool"] == "run_python"


# ---------------------------------------------------------------------------
# tool policy inside the loop
# ---------------------------------------------------------------------------
def test_network_tool_is_refused_inside_the_loop(tmp_path: Path) -> None:
    agent = _agent(
        tmp_path,
        [_tool("web_search", query="x"), _final()],
        tools=default_tools(with_web=True),
        allow_network=False,
    )
    result = agent.run(
        task_id="t", task_family="f", description="search", verify=_verify_present("nothing")
    )
    assert result.invocations[0].ok is False
    assert "network" in (result.invocations[0].error or "")


def test_network_tool_works_when_the_run_opts_in(tmp_path: Path) -> None:
    agent = _agent(
        tmp_path,
        [_tool("web_search", query="rrf"), _final()],
        tools=default_tools(with_web=True),
        allow_network=True,
        search=FixtureSearchBackend(
            results={"rrf": [SearchHit("A paper", "https://example.org/a", "snippet")]}
        ),
    )
    result = agent.run(
        task_id="t", task_family="f", description="search", verify=_verify_present("nothing")
    )
    assert result.invocations[0].ok
    assert "example.org" in result.invocations[0].output


# ---------------------------------------------------------------------------
# human in the loop
# ---------------------------------------------------------------------------
def test_agent_can_ask_the_human_and_sees_the_answer(tmp_path: Path) -> None:
    channel = ScriptedChannel(replies=["use source B"])
    agent = _agent(tmp_path, [_tool("ask_user", question="which source?"), _final()], human=channel)

    result = agent.run(
        task_id="t1",
        task_family="f",
        description="ambiguous request",
        verify=_verify_present("nothing"),
    )
    assert result.human_questions == 1
    assert "use source B" in result.invocations[0].output
    assert channel.asked[0].task_id == "t1"


def test_ask_user_fails_cleanly_without_a_channel(tmp_path: Path) -> None:
    agent = _agent(tmp_path, [_tool("ask_user", question="hello?"), _final()])
    result = agent.run(
        task_id="t", task_family="f", description="d", verify=_verify_present("nothing")
    )
    assert result.invocations[0].ok is False
    assert "human channel" in (result.invocations[0].error or "")
    assert result.human_questions == 0


def test_human_questions_are_counted_in_the_episode(tmp_path: Path) -> None:
    memory = AgentMemory("tester", tmp_path / "mem")
    agent = _agent(
        tmp_path,
        [_tool("ask_user", question="q?"), _final()],
        human=ScriptedChannel(replies=["yes"]),
        memory=memory,
    )
    agent.run(task_id="t", task_family="f", description="d", verify=_verify_present("nothing"))
    assert memory.episodes()[0].human_questions == 1


def test_critical_action_is_blocked_when_the_human_declines(tmp_path: Path) -> None:
    channel = ScriptedChannel(replies=["no"])
    agent = _agent(
        tmp_path,
        [_tool("git", action="push"), _final()],
        human=channel,
        allow_git_push=True,
        repo_root=tmp_path / "ws",
        approval=ApprovalPolicy(),
    )
    result = agent.run(
        task_id="t", task_family="f", description="push", verify=_verify_present("nothing")
    )
    assert result.invocations[0].ok is False
    assert "declined" in (result.invocations[0].error or "")
    assert result.human_questions == 1


def test_critical_action_proceeds_when_the_human_approves(tmp_path: Path) -> None:
    channel = ScriptedChannel(replies=["yes"])
    agent = _agent(
        tmp_path,
        [_tool("git", action="push"), _final()],
        human=channel,
        allow_git_push=True,
        # A workspace that is not a repo, so the push fails for its own reason
        # and we can tell the approval gate was passed rather than the call.
        repo_root=tmp_path / "ws",
        approval=ApprovalPolicy(),
    )
    result = agent.run(
        task_id="t", task_family="f", description="push", verify=_verify_present("nothing")
    )
    assert result.human_questions == 1
    assert "declined" not in (result.invocations[0].error or "")


# ---------------------------------------------------------------------------
# group chat
# ---------------------------------------------------------------------------
def test_agent_sees_the_room_history_in_its_prompt(tmp_path: Path) -> None:
    room = Room("main")
    room.join("human", kind="human")
    room.join("tester")
    room.post("human", "please keep it under 200 words", kind="decision")

    llm = ScriptedLLM([_final()])
    agent = Agent(
        "tester",
        llm,
        Workspace("tester", tmp_path / "ws"),
        sandbox=SubprocessSandbox(),
        room=room,
    )
    agent.run(task_id="t", task_family="f", description="d", verify=_verify_present("nothing"))
    system_prompt = llm.calls[0][0].content
    assert "please keep it under 200 words" in system_prompt
    assert "participants:" in system_prompt


def test_agent_can_post_to_the_room(tmp_path: Path) -> None:
    room = Room("main")
    room.join("human", kind="human")
    room.join("tester")

    agent = _agent(tmp_path, [_tool("post_message", content="starting the draft"), _final()], room=room)
    result = agent.run(
        task_id="t", task_family="f", description="d", verify=_verify_present("nothing")
    )
    assert result.invocations[0].ok
    # The broadcast wrapper prefixes the sender and target so the room shows
    # who addressed whom, which is the point of a shared transcript.
    assert "starting the draft" in room.transcript()[0].content
    assert room.transcript()[0].content.startswith("[tester -> team]")
    assert room.transcript()[0].sender == "tester"


def test_room_messages_persist_across_agents(tmp_path: Path) -> None:
    room = Room("main", log_path=tmp_path / "room.jsonl")
    room.join("human", kind="human")
    room.join("alpha")
    room.join("beta")
    room.post("alpha", "handing over")

    llm = ScriptedLLM([_final()])
    beta = Agent(
        "beta", llm, Workspace("beta", tmp_path / "beta"), sandbox=SubprocessSandbox(), room=room
    )
    beta.run(task_id="t", task_family="f", description="d", verify=_verify_present("nothing"))
    assert "handing over" in llm.calls[0][0].content


# ---------------------------------------------------------------------------
# container backend end to end
# ---------------------------------------------------------------------------
@pytest.mark.skipif(
    not (DockerSandbox().available() and DockerSandbox().image_present()),
    reason="docker daemon or image unavailable",
)
def test_agent_runs_code_inside_a_container(tmp_path: Path) -> None:
    """The same loop, with a real isolation boundary behind the sandbox."""
    agent = Agent(
        "tester",
        ScriptedLLM(
            [
                _tool("run_python", code="print('inside container')"),
                _tool("write_file", path="out.txt", content="done\n"),
                _final(),
            ]
        ),
        Workspace("tester", tmp_path / "ws"),
        sandbox=DockerSandbox(),
    )
    result = agent.run(
        task_id="t", task_family="f", description="d", verify=_verify_present("out.txt")
    )
    assert result.outcome == "success"
    assert result.sandbox_backend == "docker"
    assert "inside container" in result.invocations[0].output


# ---------------------------------------------------------------------------
# private chat -- the other half of requirement 2.1
# ---------------------------------------------------------------------------
def _team_with(tmp_path: Path, *names: str) -> Team:
    team = Team(tmp_path / "team" / "log.jsonl")
    for name in names:
        team.add_member(name, role="teammate")
    return team


def test_a_private_message_reaches_the_recipient_on_its_next_turn(
    tmp_path: Path,
) -> None:
    """The mailbox was implemented and tested, but never wired into the loop.

    A capability that no agent can reach is not a capability: requirement 2.1
    asks for private chat, and before this the only reachable channel was the
    public room.
    """
    team = _team_with(tmp_path, "sender", "tester")
    team.send("sender", "tester", "the three keys are service, endpoint, contract")

    llm = ScriptedLLM([_final("done")])
    agent = Agent(
        "tester",
        llm,
        Workspace("tester", tmp_path / "ws"),
        team=team,
        sandbox=SubprocessSandbox(),
    )
    agent.run(
        task_id="t", task_family="f", description="d", verify=_verify_present("out.txt")
    )

    system = llm.calls[0][0].content
    assert "Private messages addressed to you:" in system
    assert "service, endpoint, contract" in system
    assert team.inbox("tester") == [], "reading a message must acknowledge it"


def test_a_private_message_is_delivered_exactly_once(tmp_path: Path) -> None:
    team = _team_with(tmp_path, "sender", "tester")
    team.send("sender", "tester", "only once")

    llm = ScriptedLLM([_final("first"), _final("second")])
    agent = Agent(
        "tester",
        llm,
        Workspace("tester", tmp_path / "ws"),
        team=team,
        sandbox=SubprocessSandbox(),
    )
    for _ in range(2):
        agent.run(
            task_id="t",
            task_family="f",
            description="d",
            verify=_verify_present("out.txt"),
        )

    assert "only once" in llm.calls[0][0].content
    assert "only once" not in llm.calls[1][0].content


def test_an_unread_message_stays_queued_when_the_inbox_is_turned_off(
    tmp_path: Path,
) -> None:
    """The control has to be a real control: off means still queued, not lost."""
    team = _team_with(tmp_path, "sender", "tester")
    team.send("sender", "tester", "still waiting")

    llm = ScriptedLLM([_final("done")])
    agent = Agent(
        "tester",
        llm,
        Workspace("tester", tmp_path / "ws"),
        team=team,
        include_inbox=False,
        sandbox=SubprocessSandbox(),
    )
    agent.run(
        task_id="t", task_family="f", description="d", verify=_verify_present("out.txt")
    )

    assert "still waiting" not in llm.calls[0][0].content
    assert [m.content for m in team.inbox("tester")] == ["still waiting"]


def test_an_agent_can_send_a_private_message_from_the_loop(tmp_path: Path) -> None:
    team = _team_with(tmp_path, "tester", "engineer")
    replies = [
        _tool(
            "post_message",
            content="the format is service/endpoint/contract",
            target="engineer",
        ),
        _final("done"),
    ]
    agent = Agent(
        "tester",
        ScriptedLLM(replies),
        Workspace("tester", tmp_path / "ws"),
        team=team,
        sandbox=SubprocessSandbox(),
    )
    result = agent.run(
        task_id="t", task_family="f", description="d", verify=_verify_present("out.txt")
    )

    assert result.invocations[0].ok
    assert [m.content for m in team.inbox("engineer")] == [
        "the format is service/endpoint/contract"
    ]


# ---------------------------------------------------------------------------
# getting stuck: the round-4 failure mode
# ---------------------------------------------------------------------------
def _nudges(llm) -> list[str]:
    """Nudges *added* to the conversation, not every later sighting.

    An injected message stays in the history, so it appears in every subsequent
    call. Counting sightings would report one nudge as many, which is exactly
    what the first version of this test did.
    """
    return [
        call[-1].content
        for call in llm.calls
        if call and "keeps failing" in call[-1].content
    ]


def test_a_repeatedly_failing_call_is_called_out(tmp_path: Path) -> None:
    """Every step can succeed while the *approach* fails.

    The round-4 traces show an agent spending its whole budget reading files one
    at a time. Each call was fine; the plan was wrong. Nothing was watching for
    a local step repeated identically, so the loop never noticed.
    """
    replies = [
        _tool("read_file", path="missing.md"),
        _tool("read_file", path="missing.md"),
        _tool("read_file", path="missing.md"),
        _final("done"),
    ]
    llm = ScriptedLLM(replies)
    agent = Agent(
        "tester",
        llm,
        Workspace("tester", tmp_path / "ws"),
        sandbox=SubprocessSandbox(),
    )
    agent.run(
        task_id="t", task_family="f", description="d", verify=_verify_present("x.md")
    )

    nudges = _nudges(llm)
    assert len(nudges) == 1, f"exactly one nudge, got {nudges}"
    assert "2 times" in nudges[0]


def test_different_arguments_are_a_different_approach(tmp_path: Path) -> None:
    """Failing on three different files is not the same as failing on one."""
    replies = [
        _tool("read_file", path="a.md"),
        _tool("read_file", path="b.md"),
        _tool("read_file", path="c.md"),
        _final("done"),
    ]
    llm = ScriptedLLM(replies)
    agent = Agent(
        "tester",
        llm,
        Workspace("tester", tmp_path / "ws"),
        sandbox=SubprocessSandbox(),
    )
    agent.run(
        task_id="t", task_family="f", description="d", verify=_verify_present("x.md")
    )

    assert _nudges(llm) == [], "exploring the workspace is not being stuck"


def test_a_successful_step_does_not_reset_an_unrelated_failure(
    tmp_path: Path,
) -> None:
    """The counter is per call signature, not per loop position."""
    replies = [
        _tool("read_file", path="missing.md"),
        _tool("write_file", path="ok.md", content="# Heading\n\nbody\n"),
        _tool("read_file", path="missing.md"),
        _final("done"),
    ]
    llm = ScriptedLLM(replies)
    agent = Agent(
        "tester",
        llm,
        Workspace("tester", tmp_path / "ws"),
        sandbox=SubprocessSandbox(),
    )
    agent.run(
        task_id="t", task_family="f", description="d", verify=_verify_present("ok.md")
    )

    nudges = _nudges(llm)
    assert len(nudges) == 1
    assert "2 times" in nudges[0]
