"""The placebo arm for the room: same size, no information.

Turning the chat off changes two things at once -- what the agent knows and how
many tokens it reads. Any difference is then unattributable. A sham transcript
holds the tokens and the shape fixed and removes only the meaning, which is the
only way to ask whether the room helped because of what it said.
"""

from __future__ import annotations

from pathlib import Path

from agentevo.agent import Agent, _sham_transcript, _stalled_transcript
from agentevo.llm import ScriptedLLM
from agentevo.room import Room
from agentevo.sandbox import SubprocessSandbox
from agentevo.workspace import Workspace


def _view() -> str:
    room = Room("r")
    room.join("lead")
    room.join("a1")
    room.post("lead", "delegating dev-extract-01 (data_extraction) to a1", kind="task")
    room.post("a1", "wrote fields.txt with 12 rows from the source table", kind="task")
    return room.render_for("a1")


def test_the_sham_keeps_the_shape() -> None:
    real = _view()
    sham = _sham_transcript(real)
    assert len(sham.splitlines()) == len(real.splitlines())
    # Every line keeps its "[seq] sender:" prefix, so it still looks like a
    # transcript rather than a blob of text the model would just ignore.
    for real_line, sham_line in zip(real.splitlines()[1:], sham.splitlines()[1:]):
        assert real_line.split(": ")[0] == sham_line.split(": ")[0]


def test_the_sham_is_the_same_length() -> None:
    real = _view()
    sham = _sham_transcript(real)
    assert abs(len(sham) - len(real)) <= len(real) * 0.05


def test_the_sham_carries_none_of_the_content() -> None:
    real = _view()
    sham = _sham_transcript(real)
    for word in ("delegating", "fields.txt", "12 rows", "source table"):
        assert word in real
        assert word not in sham


def test_the_stalled_transcript_keeps_the_frame_but_reports_no_progress() -> None:
    real = _view()
    stalled = _stalled_transcript(real)
    assert len(stalled.splitlines()) == len(real.splitlines())
    assert abs(len(stalled) - len(real)) <= len(real) * 0.05
    for real_line, stalled_line in zip(real.splitlines()[1:], stalled.splitlines()[1:]):
        assert real_line.split(": ")[0] == stalled_line.split(": ")[0]
    assert "blocked" in stalled
    assert "delegating" not in stalled


def test_an_agent_with_the_placebo_sees_filler_not_the_room(tmp_path: Path) -> None:
    room = Room("r")
    room.join("a1")
    room.post("a1", "the secret number is 12345", kind="task")
    agent = Agent(
        "a1",
        ScriptedLLM([]),
        Workspace("a1", tmp_path / "ws"),
        sandbox=SubprocessSandbox(),
        room=room,
        room_sham=True,
    )
    prompt = agent._initial_messages("f", "d", [], [], "")[0].content
    assert "12345" not in prompt
    assert "routine status line" in prompt


def test_the_default_agent_still_sees_the_real_room(tmp_path: Path) -> None:
    room = Room("r")
    room.join("a1")
    room.post("a1", "the secret number is 12345", kind="task")
    agent = Agent(
        "a1",
        ScriptedLLM([]),
        Workspace("a1", tmp_path / "ws"),
        sandbox=SubprocessSandbox(),
        room=room,
    )
    prompt = agent._initial_messages("f", "d", [], [], "")[0].content
    assert "12345" in prompt


def test_a_compact_view_keeps_the_structure_and_drops_the_text(tmp_path: Path) -> None:
    """The four-arm result turned into a setting.

    If the shape is what does the work, truncating each line should keep the
    benefit and cut the cost. This pins the mechanism: sequence, sender and kind
    survive; the body does not.
    """
    room = Room("r")
    room.join("a1")
    room.post("a1", "x" * 500, kind="task")

    full = room.render_for("a1")
    compact = room.render_for("a1", content_limit=40)
    assert len(compact) < len(full) / 3

    def heads(text: str) -> list[str]:
        return [line.split(": ")[0] for line in text.splitlines()[1:]]

    assert heads(compact) == heads(full)
    assert "x" * 40 in compact and "x" * 41 not in compact


def test_an_agent_can_be_configured_to_see_a_compact_room(tmp_path: Path) -> None:
    room = Room("r")
    room.join("a1")
    room.post("a1", "y" * 400, kind="task")
    agent = Agent(
        "a1",
        ScriptedLLM([]),
        Workspace("a1", tmp_path / "ws"),
        sandbox=SubprocessSandbox(),
        room=room,
        room_compact=40,
    )
    prompt = agent._initial_messages("f", "d", [], [], "")[0].content
    assert "y" * 40 in prompt
    assert "y" * 41 not in prompt
