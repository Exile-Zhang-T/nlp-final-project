"""Distillation tests: what gets learned, merged, promoted or skipped."""

from __future__ import annotations

from pathlib import Path

import pytest

from agentevo.evolution import (
    DEFAULT_DEDUP_THRESHOLD,
    DEFAULT_TRIGGER_REPEATS,
    Evolver,
)
from agentevo.memory import AgentMemory, Episode


def _episode(
    index: int,
    family: str,
    *,
    outcome: str = "success",
    tools: tuple[str, ...] = ("write_file",),
) -> Episode:
    return Episode(
        episode_id=f"ep-{index:04d}",
        agent_id="a",
        task_id=f"t{index}",
        task_family=family,
        task_description=f"task {index} in {family}",
        outcome=outcome,  # type: ignore[arg-type]
        score=1.0 if outcome == "success" else 0.0,
        duration_sec=0.1,
        num_tool_calls=len(tools),
        tool_calls=[{"tool": name, "args": {}, "ok": True} for name in tools],
    )


@pytest.fixture()
def memory(tmp_path: Path) -> AgentMemory:
    return AgentMemory("a", tmp_path / "mem")


# ---------------------------------------------------------------------------
# skip conditions
# ---------------------------------------------------------------------------
def test_too_few_attempts_is_skipped(memory: AgentMemory) -> None:
    memory.record_episode(_episode(1, "writing"))
    outcome = Evolver(memory).distill("writing")
    assert outcome.skipped and "attempt" in outcome.skipped
    assert memory.lessons() == []


def test_family_with_no_success_is_skipped(memory: AgentMemory) -> None:
    for index in range(1, DEFAULT_TRIGGER_REPEATS + 1):
        memory.record_episode(_episode(index, "writing", outcome="failure"))
    outcome = Evolver(memory).distill("writing")
    assert outcome.skipped == "no successful attempt to learn from yet"
    assert memory.lessons() == []


def test_unknown_family_is_skipped(memory: AgentMemory) -> None:
    outcome = Evolver(memory).distill("never-seen")
    assert outcome.skipped is not None
    assert outcome.episodes_considered == 0


# ---------------------------------------------------------------------------
# lesson creation
# ---------------------------------------------------------------------------
def test_lesson_is_created_from_successes(memory: AgentMemory) -> None:
    for index in range(1, 4):
        memory.record_episode(_episode(index, "writing", outcome="failure"))
    memory.record_episode(_episode(4, "writing", outcome="success"))

    outcome = Evolver(memory).distill("writing")
    assert len(outcome.created_lessons) == 1
    lesson = outcome.created_lessons[0]
    assert lesson.task_family == "writing"
    assert "write_file" in lesson.statement
    assert lesson.derived_from == ["ep-0004"]
    assert memory.lessons() == [lesson]


def test_lesson_mentions_the_failing_alternative_when_it_differs(
    memory: AgentMemory,
) -> None:
    memory.record_episode(_episode(1, "f", outcome="failure", tools=("guess",)))
    memory.record_episode(_episode(2, "f", outcome="failure", tools=("guess",)))
    memory.record_episode(_episode(3, "f", outcome="success", tools=("read_file", "write_file")))
    outcome = Evolver(memory).distill("f")
    statement = outcome.created_lessons[0].statement
    assert "read_file -> write_file" in statement
    assert "guess" in statement


# ---------------------------------------------------------------------------
# merging
# ---------------------------------------------------------------------------
def test_a_near_duplicate_is_merged_not_added(memory: AgentMemory) -> None:
    memory.add_lesson(
        "For writing tasks, the sequence write_file succeeded in 1 of 4 attempts.",
        task_family="writing",
    )
    for index in range(1, 5):
        memory.record_episode(_episode(index, "writing", outcome="failure"))
    memory.record_episode(_episode(9, "writing", outcome="success"))

    outcome = Evolver(memory).distill("writing")
    assert outcome.created_lessons == []
    assert outcome.merged_into == ["ls-0001"]
    assert len(memory.lessons()) == 1
    assert memory.lessons()[0].merge_count == 1


def test_similar_lessons_from_different_families_are_not_merged(
    memory: AgentMemory,
) -> None:
    """The generated statements share a template, so cross-family merging
    would silently swallow one family's experience."""
    memory.add_lesson(
        "For note_taking tasks, the sequence write_file succeeded in 1 of 3 attempts.",
        task_family="note_taking",
    )
    for index in range(1, 4):
        memory.record_episode(_episode(index, "data_extraction", outcome="failure"))
    memory.record_episode(_episode(4, "data_extraction", outcome="success"))

    outcome = Evolver(memory).distill("data_extraction")
    assert len(outcome.created_lessons) == 1
    assert outcome.merged_into == []
    assert {lesson.task_family for lesson in memory.lessons()} == {
        "note_taking",
        "data_extraction",
    }


def test_dedup_threshold_is_configurable(memory: AgentMemory) -> None:
    memory.add_lesson("completely unrelated guidance about tea", task_family="f")
    for index in range(1, 4):
        memory.record_episode(_episode(index, "f"))
    strict = Evolver(memory, dedup_threshold=0.999).distill("f")
    assert len(strict.created_lessons) == 1, "a stricter threshold must keep the lesson"


def test_default_threshold_is_sane() -> None:
    assert 0.5 <= DEFAULT_DEDUP_THRESHOLD <= 0.95


# ---------------------------------------------------------------------------
# skill promotion
# ---------------------------------------------------------------------------
def test_skill_is_promoted_after_repeated_success(memory: AgentMemory) -> None:
    for index in range(1, 4):
        memory.record_episode(
            _episode(index, "multi_step", tools=("write_file", "write_file"))
        )
    outcome = Evolver(memory).distill("multi_step")
    assert len(outcome.created_skills) == 1
    skill = outcome.created_skills[0]
    assert skill.task_family == "multi_step"
    assert "write_file" in skill.body
    assert (memory.root / "skills").glob("*.md")


def test_skill_is_not_promoted_from_a_single_success(memory: AgentMemory) -> None:
    for index in range(1, 4):
        memory.record_episode(_episode(index, "f", outcome="failure"))
    memory.record_episode(_episode(4, "f", outcome="success"))
    outcome = Evolver(memory).distill("f")
    assert outcome.created_skills == []


def test_skill_is_not_duplicated_on_a_later_pass(memory: AgentMemory) -> None:
    for index in range(1, 4):
        memory.record_episode(_episode(index, "f"))
    evolver = Evolver(memory)
    evolver.distill("f")
    memory.record_episode(_episode(5, "f"))
    second = evolver.distill("f")
    assert second.created_skills == []
    assert len(memory.skills()) == 1


# ---------------------------------------------------------------------------
# triggers and fan-out
# ---------------------------------------------------------------------------
def test_should_distill_waits_for_the_repeat_threshold(memory: AgentMemory) -> None:
    evolver = Evolver(memory)
    memory.record_episode(_episode(1, "f"))
    assert evolver.should_distill("f") is False
    for index in range(2, DEFAULT_TRIGGER_REPEATS + 1):
        memory.record_episode(_episode(index, "f"))
    assert evolver.should_distill("f") is True


def test_distill_all_covers_every_family(memory: AgentMemory) -> None:
    for index in range(1, 4):
        memory.record_episode(_episode(index, "alpha"))
        memory.record_episode(_episode(index + 10, "beta"))
    outcomes = Evolver(memory).distill_all()
    assert {outcome.task_family for outcome in outcomes} == {"alpha", "beta"}
    assert all(outcome.created_lessons for outcome in outcomes)


def test_llm_candidates_fall_back_when_the_model_fails(memory: AgentMemory) -> None:
    from agentevo.errors import LLMError

    class BrokenLLM:
        def complete(self, messages):  # noqa: D102
            raise LLMError("no network")

    for index in range(1, 4):
        memory.record_episode(_episode(index, "f"))
    outcome = Evolver(memory, llm=BrokenLLM()).distill("f")
    assert outcome.created_lessons, "a model outage must not lose the pass"


def test_llm_candidates_parse_a_json_reply(memory: AgentMemory) -> None:
    class StubLLM:
        def complete(self, messages):
            return '{"lessons": ["Always write the outline before the report."]}'

    for index in range(1, 4):
        memory.record_episode(_episode(index, "f"))
    outcome = Evolver(memory, llm=StubLLM()).distill("f")
    assert outcome.created_lessons[0].statement.startswith("Always write the outline")


def test_outcome_summary_is_readable(memory: AgentMemory) -> None:
    for index in range(1, 4):
        memory.record_episode(_episode(index, "f"))
    outcome = Evolver(memory).distill("f")
    assert outcome.did_something
    assert "f:" in outcome.summary()
