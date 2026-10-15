"""Group-chat topology tests.

The point of a room, versus the addressed mailbox in ``team.py``, is that
everyone reads the same ordered transcript. These tests pin that down, plus the
durability and membership rules.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentevo.errors import TeamError
from agentevo.room import Room, render_transcript


@pytest.fixture()
def room(tmp_path: Path) -> Room:
    r = Room("main", log_path=tmp_path / "room.jsonl")
    r.join("human", kind="human", role="operator")
    r.join("lead", role="lead")
    r.join("writer", role="teammate")
    return r


# ---------------------------------------------------------------------------
# membership
# ---------------------------------------------------------------------------
def test_join_is_idempotent(room: Room) -> None:
    before = len(room.participants())
    room.join("writer", role="teammate")
    assert len(room.participants()) == before


def test_participants_list_humans_first(room: Room) -> None:
    names = [p.name for p in room.participants()]
    assert names[0] == "human"
    assert set(names) == {"human", "lead", "writer"}


def test_agents_and_humans_are_separable(room: Room) -> None:
    assert room.agents() == ["lead", "writer"]
    assert room.humans() == ["human"]


def test_non_member_cannot_post(room: Room) -> None:
    with pytest.raises(TeamError, match="not in room"):
        room.post("stranger", "hello")


def test_empty_message_is_refused(room: Room) -> None:
    with pytest.raises(TeamError, match="empty"):
        room.post("lead", "   ")


# ---------------------------------------------------------------------------
# broadcast semantics
# ---------------------------------------------------------------------------
def test_every_participant_sees_the_same_transcript(room: Room) -> None:
    room.post("lead", "starting")
    room.post("writer", "on it")
    room.post("human", "please prioritise the intro")

    transcript = [m.content for m in room.transcript()]
    assert transcript == ["starting", "on it", "please prioritise the intro"]
    # Unlike Team.send, nothing is addressed: all three see all three.
    for member in ("lead", "writer", "human"):
        view = room.render_for(member)
        for content in transcript:
            assert content in view


def test_messages_are_numbered_in_order(room: Room) -> None:
    first = room.post("lead", "one")
    second = room.post("writer", "two")
    assert first.sequence == 1 and second.sequence == 2
    assert [m.sequence for m in room.transcript()] == [1, 2]


def test_history_can_be_read_incrementally(room: Room) -> None:
    room.post("lead", "one")
    room.post("writer", "two")
    room.post("lead", "three")
    assert [m.content for m in room.history(since=1)] == ["two", "three"]
    assert [m.content for m in room.history(limit=2)] == ["two", "three"]


def test_view_can_exclude_your_own_messages(room: Room) -> None:
    room.post("lead", "mine")
    room.post("writer", "theirs")
    view = room.render_for("lead", include_own=False)
    assert "theirs" in view and "mine" not in view


def test_view_names_the_participants(room: Room) -> None:
    room.post("lead", "hello")
    view = room.render_for("writer")
    assert "participants:" in view
    assert "human" in view and "lead" in view


def test_empty_room_renders_empty(room: Room) -> None:
    assert room.render_for("lead") == ""


def test_message_kinds_are_recorded(room: Room) -> None:
    room.post("lead", "delegating", kind="task")
    room.post("human", "approved", kind="decision")
    kinds = {m.kind for m in room.transcript()}
    assert kinds == {"task", "decision"}
    assert "task" in room.render_for("writer")


def test_last_from_returns_the_most_recent(room: Room) -> None:
    room.post("lead", "first")
    room.post("writer", "other")
    room.post("lead", "second")
    assert room.last_from("lead").content == "second"  # type: ignore[union-attr]
    assert room.last_from("nobody") is None


# ---------------------------------------------------------------------------
# limits and durability
# ---------------------------------------------------------------------------
def test_message_limit_is_enforced(tmp_path: Path) -> None:
    room = Room("small", max_messages=2)
    room.join("lead")
    room.post("lead", "1")
    room.post("lead", "2")
    with pytest.raises(TeamError, match="limit"):
        room.post("lead", "3")


def test_transcript_survives_a_reload(tmp_path: Path) -> None:
    log = tmp_path / "room.jsonl"
    first = Room("main", log_path=log)
    first.join("human", kind="human")
    first.join("lead")
    first.post("lead", "persisted")
    first.post("human", "acknowledged")

    second = Room("main", log_path=log)
    assert {p.name for p in second.participants()} == {"human", "lead"}
    assert [m.content for m in second.transcript()] == ["persisted", "acknowledged"]
    assert second.transcript()[0].sequence == 1


def test_stats_describe_the_room(room: Room) -> None:
    room.post("lead", "a")
    room.post("lead", "b")
    room.post("writer", "c")
    stats = room.stats()
    assert stats["messages"] == 3
    assert stats["by_sender"] == {"lead": 2, "writer": 1}
    assert stats["participants"] == 3


def test_render_transcript_is_readable(room: Room) -> None:
    room.post("lead", "hello team")
    text = render_transcript(room)
    assert "[001] lead: hello team" in text


# ---------------------------------------------------------------------------
# property
# ---------------------------------------------------------------------------
@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(count=st.integers(min_value=1, max_value=25))
def test_no_broadcast_is_lost_or_reordered(tmp_path: Path, count: int) -> None:
    import uuid

    room = Room("prop", log_path=tmp_path / f"room-{uuid.uuid4().hex}.jsonl")
    room.join("lead")
    room.join("writer")
    senders = ["lead", "writer"]
    expected = [f"m{index}" for index in range(count)]
    for index, content in enumerate(expected):
        room.post(senders[index % 2], content)

    assert [m.content for m in room.transcript()] == expected
    assert [m.sequence for m in room.transcript()] == list(range(1, count + 1))
