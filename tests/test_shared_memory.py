"""Shared team memory: what every agent keeps private and what they all share.

The design claim under test is narrow and deliberate. *Episodes* stay private --
your own history is the record of what you did. *Lessons and skills* are shared,
because a convention one teammate discovered is useful to everyone and a team
whose members cannot learn from each other is barely a team.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from agentevo.memory import AgentMemory, MemoryFederation, Recalled


@pytest.fixture()
def pair(tmp_path: Path) -> tuple[AgentMemory, AgentMemory]:
    return (
        AgentMemory("alice", tmp_path / "alice"),
        AgentMemory("team", tmp_path / "team"),
    )


def _lesson(memory: AgentMemory, text: str, family: str = "f"):
    return memory.add_lesson(text, task_family=family)


# ---------------------------------------------------------------------------
# retrieval
# ---------------------------------------------------------------------------
def test_retrieval_merges_both_stores(pair) -> None:
    own, shared = pair
    _lesson(own, "chunk documents before embedding them")
    _lesson(shared, "the house format requires a title line")
    federation = MemoryFederation(own, shared)

    recalled = federation.retrieve(
        "chunk documents before embedding them, and the house format requires a title line",
        k=5,
    )
    texts = {item.text for item in recalled}
    assert "chunk documents before embedding them" in texts
    assert "the house format requires a title line" in texts


def test_retrieved_items_record_which_store_they_came_from(pair) -> None:
    own, shared = pair
    _lesson(own, "mine about chunking documents")
    _lesson(shared, "theirs about chunking documents")
    federation = MemoryFederation(own, shared)

    stores = {
        item.text: item.store
        for item in federation.retrieve("chunking documents", k=5)
    }
    assert stores["mine about chunking documents"] == "own"
    assert stores["theirs about chunking documents"] == "shared"


def test_a_lesson_present_in_both_is_offered_once(pair) -> None:
    """The private copy wins, so feedback lands on the originating lesson."""
    own, shared = pair
    _lesson(own, "identical advice about outlines")
    _lesson(shared, "identical advice about outlines")
    federation = MemoryFederation(own, shared)

    recalled = federation.retrieve("identical advice about outlines", k=5)
    matching = [r for r in recalled if r.text == "identical advice about outlines"]
    assert len(matching) == 1
    assert matching[0].store == "own"


def test_without_a_shared_store_only_private_memory_is_used(pair) -> None:
    own, shared = pair
    _lesson(shared, "a team lesson about outlines")
    federation = MemoryFederation(own, shared=None)
    assert federation.retrieve("a team lesson about outlines") == []


def test_retrieval_respects_k_across_both_stores(pair) -> None:
    own, shared = pair
    for index in range(4):
        _lesson(own, f"own outline advice {index}")
    for index in range(4):
        _lesson(shared, f"shared outline advice {index}")
    federation = MemoryFederation(own, shared)
    assert len(federation.retrieve("outline advice", k=3)) == 3


# ---------------------------------------------------------------------------
# writes
# ---------------------------------------------------------------------------
def test_episodes_stay_private(pair) -> None:
    own, shared = pair
    from agentevo.memory import Episode

    federation = MemoryFederation(own, shared)
    federation.record_episode(
        Episode(
            episode_id="",
            agent_id="alice",
            task_id="t",
            task_family="f",
            task_description="d",
            outcome="success",
            score=1.0,
            duration_sec=0.1,
        )
    )
    assert len(own.episodes()) == 1
    assert shared.episodes() == [], "a teammate's history is not team property"


def test_contribution_copies_a_lesson_to_the_team(pair) -> None:
    own, shared = pair
    lesson = _lesson(own, "the format needs a title line")
    federation = MemoryFederation(own, shared)

    contributed = federation.contribute_lesson(lesson)
    assert contributed is not None
    assert [l.statement for l in shared.lessons()] == ["the format needs a title line"]


def test_contribution_is_idempotent(pair) -> None:
    own, shared = pair
    lesson = _lesson(own, "the format needs a title line")
    federation = MemoryFederation(own, shared)
    federation.contribute_lesson(lesson)
    assert federation.contribute_lesson(lesson) is None
    assert len(shared.lessons()) == 1


def test_contribution_can_be_turned_off(pair) -> None:
    """The ablation arm: keep private memory, stop teaching the team."""
    own, shared = pair
    lesson = _lesson(own, "the format needs a title line")
    federation = MemoryFederation(own, shared, contribute=False)
    assert federation.contribute_lesson(lesson) is None
    assert shared.lessons() == []


def test_contribution_copies_skills_too(pair) -> None:
    own, shared = pair
    skill = own.add_skill("outline-first", task_family="f", body="1. outline")
    federation = MemoryFederation(own, shared)
    federation.contribute_skill(skill)
    assert [s.name for s in shared.skills()] == ["outline-first"]


# ---------------------------------------------------------------------------
# feedback routing
# ---------------------------------------------------------------------------
def test_feedback_on_a_private_lesson_stays_private(pair) -> None:
    own, shared = pair
    lesson = _lesson(own, "private advice")
    federation = MemoryFederation(own, shared)
    federation.record_feedback(lesson.lesson_id, success=True, store="own")
    assert own.get_lesson(lesson.lesson_id).used_count == 1
    assert shared.lessons() == []


def test_feedback_on_a_shared_lesson_lands_in_the_team_store(pair) -> None:
    own, shared = pair
    team_lesson = _lesson(shared, "team advice")
    federation = MemoryFederation(own, shared)
    federation.record_feedback(team_lesson.lesson_id, success=False, store="shared")
    assert shared.get_lesson(team_lesson.lesson_id).used_count == 1
    assert shared.get_lesson(team_lesson.lesson_id).success_count == 0


def test_a_lone_store_accepts_the_store_argument(pair) -> None:
    """Callers should not have to know whether they hold one store or a federation."""
    own, _ = pair
    lesson = _lesson(own, "advice")
    assert own.record_feedback(lesson.lesson_id, success=True, store="own").used_count == 1


def test_stats_report_the_shared_store(pair) -> None:
    own, shared = pair
    _lesson(shared, "team advice")
    federation = MemoryFederation(own, shared)
    stats = federation.stats()
    assert stats["shared_lessons"] == 1
    assert stats["contributes"] is True


# ---------------------------------------------------------------------------
# the property that matters: one agent's discovery reaches another
# ---------------------------------------------------------------------------
def test_a_lesson_learned_by_one_agent_reaches_another(tmp_path: Path) -> None:
    """The whole point, stated as a test.

    Teacher and student have separate private stores and separate workspaces.
    The student has never seen the task the teacher did, so the only route for
    the knowledge is the shared store.
    """
    team = AgentMemory("team", tmp_path / "team")
    teacher = MemoryFederation(AgentMemory("teacher", tmp_path / "teacher"), team)
    student = MemoryFederation(AgentMemory("student", tmp_path / "student"), team)

    lesson = teacher.add_lesson(
        "For interface tasks, the output must contain a `contract:` line.",
        task_family="team_convention",
        kind="convention",
    )
    teacher.contribute_lesson(lesson)

    recalled = student.retrieve(
        "write interface.md for interface #2",
        task_family="team_convention",
    )
    assert recalled, "the student should inherit the teacher's convention"
    assert recalled[0].store == "shared"
    assert "contract:" in recalled[0].text
    # ...and the student's own history is untouched by the teacher's work.
    assert student.episodes() == []
