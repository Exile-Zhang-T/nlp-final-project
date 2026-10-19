"""Memory tests: the weight rule, the append-only stores, and retrieval."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentevo.errors import UnknownLesson
from agentevo.memory import (
    MIN_USES_FOR_PRUNE,
    PRUNE_WEIGHT_THRESHOLD,
    AgentMemory,
    Episode,
    lesson_weight,
)


def _episode(task_id: str, family: str, outcome: str = "success") -> Episode:
    return Episode(
        episode_id="",
        agent_id="a",
        task_id=task_id,
        task_family=family,
        task_description=f"do {task_id}",
        outcome=outcome,  # type: ignore[arg-type]
        score=1.0 if outcome == "success" else 0.0,
        duration_sec=0.5,
    )


# ---------------------------------------------------------------------------
# weight rule
# ---------------------------------------------------------------------------
def test_untried_lesson_is_neutral() -> None:
    assert lesson_weight(0, 0) == pytest.approx(0.5)


def test_weight_rewards_success_and_punishes_failure() -> None:
    assert lesson_weight(9, 12) > lesson_weight(2, 10)
    assert lesson_weight(10, 10) == pytest.approx(11 / 12)
    assert lesson_weight(0, 10) == pytest.approx(1 / 12)


@pytest.mark.parametrize(
    "success,used", [(-1, 0), (0, -1), (5, 4)]
)
def test_impossible_counts_are_rejected(success: int, used: int) -> None:
    with pytest.raises(ValueError):
        lesson_weight(success, used)


@settings(max_examples=300, deadline=None)
@given(
    used=st.integers(min_value=0, max_value=500),
    success=st.integers(min_value=0, max_value=500),
)
def test_weight_is_always_a_probability(used: int, success: int) -> None:
    if success > used:
        success = used
    value = lesson_weight(success, used)
    assert 0.0 < value < 1.0


# ---------------------------------------------------------------------------
# episodes
# ---------------------------------------------------------------------------
def test_episodes_are_written_and_reloaded(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    memory.record_episode(_episode("t1", "writing"))
    memory.record_episode(_episode("t2", "writing", outcome="failure"))

    reopened = AgentMemory("a", tmp_path / "a")
    assert [e.task_id for e in reopened.episodes()] == ["t1", "t2"]
    assert reopened.families() == ["writing"]
    assert len(reopened.episodes_for_family("writing")) == 2


def test_episode_ids_are_allocated_when_blank(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    first = memory.record_episode(_episode("t", "f"))
    second = memory.record_episode(_episode("t", "f"))
    assert first.episode_id != second.episode_id


# ---------------------------------------------------------------------------
# lessons and feedback
# ---------------------------------------------------------------------------
def test_feedback_moves_the_weight(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    lesson = memory.add_lesson("prefer outlines first", task_family="writing")
    assert lesson.weight == pytest.approx(0.5)

    for _ in range(4):
        memory.record_feedback(lesson.lesson_id, success=True)
    assert lesson.weight > 0.5
    assert lesson.used_count == 4 and lesson.success_count == 4

    for _ in range(8):
        memory.record_feedback(lesson.lesson_id, success=False)
    assert lesson.weight < 0.5


def test_feedback_on_unknown_lesson_is_refused(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    with pytest.raises(UnknownLesson):
        memory.record_feedback("ls-9999", success=True)


def test_lesson_status_is_derived_from_usage(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    lesson = memory.add_lesson("bad advice", task_family="writing")
    assert lesson.status == "active"

    # Enough uses to qualify, all failures, so the weight crosses the bar.
    for _ in range(MIN_USES_FOR_PRUNE):
        memory.record_feedback(lesson.lesson_id, success=False)
    assert lesson.weight < PRUNE_WEIGHT_THRESHOLD
    assert lesson.status == "deprecated"
    assert [item.lesson_id for item in memory.prune()] == [lesson.lesson_id]


def test_a_few_failures_are_not_enough_to_retire_a_lesson(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    lesson = memory.add_lesson("needs more evidence", task_family="writing")
    for _ in range(MIN_USES_FOR_PRUNE - 1):
        memory.record_feedback(lesson.lesson_id, success=False)
    assert lesson.status == "active", "must not retire on too little evidence"


def test_deprecate_forces_retirement(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    lesson = memory.add_lesson("proven useless", task_family="writing")
    memory.deprecate(lesson.lesson_id)
    assert lesson.status == "deprecated"


def test_derived_state_survives_reload(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    lesson = memory.add_lesson("keep me", task_family="writing")
    for _ in range(MIN_USES_FOR_PRUNE):
        memory.record_feedback(lesson.lesson_id, success=False)

    reopened = AgentMemory("a", tmp_path / "a")
    restored = reopened.get_lesson(lesson.lesson_id)
    assert restored.used_count == MIN_USES_FOR_PRUNE
    assert restored.success_count == 0
    assert restored.status == "deprecated"


def test_merge_records_extra_evidence(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    lesson = memory.add_lesson("a rule", task_family="writing", derived_from=["ep-1"])
    memory.record_merge(lesson.lesson_id, ["ep-2", "ep-3"])
    assert lesson.merge_count == 2
    assert lesson.view()["evidence_count"] == 3

    reopened = AgentMemory("a", tmp_path / "a")
    assert reopened.get_lesson(lesson.lesson_id).merge_count == 2


# ---------------------------------------------------------------------------
# skills
# ---------------------------------------------------------------------------
def test_skill_round_trips_through_markdown(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    memory.add_skill(
        "outline-first",
        task_family="multi_step",
        body="## Steps\n1. Write the outline\n2. Expand it",
        agent_roles=["writer"],
    )
    files = list((memory.root / "skills").glob("*.md"))
    assert len(files) == 1
    text = files[0].read_text()
    assert "outline-first" in text and "skill_id:" in text

    reopened = AgentMemory("a", tmp_path / "a")
    skills = reopened.skills()
    assert len(skills) == 1
    assert skills[0].name == "outline-first"
    assert skills[0].agent_roles == ["writer"]


def test_skill_health_uses_the_same_rule(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    skill = memory.add_skill("dud", task_family="x", body="steps")
    for _ in range(MIN_USES_FOR_PRUNE):
        memory.record_skill_outcome(skill.skill_id, success=False)
    assert skill.status == "deprecated"

    reopened = AgentMemory("a", tmp_path / "a")
    assert reopened.skills()[0].use_count == MIN_USES_FOR_PRUNE


# ---------------------------------------------------------------------------
# retrieval
# ---------------------------------------------------------------------------
def test_retrieval_ranks_by_similarity_times_weight(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    memory.add_lesson("chunk documents before embedding them", task_family="chunking")
    memory.add_lesson("always water the office plants", task_family="chunking")

    recalled = memory.retrieve("chunk documents then embed", task_family="chunking")
    assert recalled, "a matching lesson must be returned"
    assert recalled[0].text.startswith("chunk documents")


def test_retrieval_returns_nothing_when_nothing_matches(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    memory.add_lesson("chunk documents before embedding", task_family="chunking")
    assert memory.retrieve("banana banana", task_family="chunking") == []


def test_retrieval_puts_the_family_into_the_query(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    memory.add_lesson(
        "For zzz_family tasks, alpha beta.", task_family="zzz_family"
    )

    # Neither the description nor the lesson shares a content word; the only
    # bridge is the family.  Without that bridge a family-scoped lesson is
    # invisible to every task whose wording differs from the lesson.
    recalled = memory.retrieve("qqq", task_family="zzz_family")
    assert [item.text for item in recalled] == ["For zzz_family tasks, alpha beta."]


def test_retrieval_excludes_deprecated_lessons(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    lesson = memory.add_lesson("chunk documents first", task_family="chunking")
    memory.deprecate(lesson.lesson_id)
    assert memory.retrieve("chunk documents", task_family="chunking") == []


def test_retrieval_is_scoped_to_the_family(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    memory.add_lesson("write the outline first", task_family="multi_step")
    assert memory.retrieve("write the outline first", task_family="other") == []


def test_retrieval_respects_k(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    for index in range(5):
        memory.add_lesson(f"outline step {index}", task_family="multi_step")
    assert len(memory.retrieve("outline step", k=2, task_family="multi_step")) == 2
    assert memory.retrieve("outline step", k=0) == []


# ---------------------------------------------------------------------------
# the documented tuning constants, pinned by behaviour rather than by name
#
# These three tests exist because mutation testing found the constants were
# never actually checked. The tests above use the imported symbols, so they
# verify the *mechanism* and keep passing when the number changes -- which
# means the report could cite a default that nothing enforces. The literals
# below are deliberate: if someone retunes a constant, this is where they are
# told the documentation has to move with it.
# ---------------------------------------------------------------------------
def test_the_documented_retrieval_default_is_three(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    for index in range(5):
        memory.add_lesson(f"outline step {index}", task_family="multi_step")
    recalled = memory.retrieve("outline step", task_family="multi_step")
    assert len(recalled) == 3, "the default top-k is documented as 3"


def test_the_documented_prune_threshold_is_five_uses(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    lesson = memory.add_lesson("bad advice", task_family="writing")
    for _ in range(4):
        memory.record_feedback(lesson.lesson_id, success=False)
    assert lesson.status == "active", "four attempts is not enough evidence"

    memory.record_feedback(lesson.lesson_id, success=False)
    assert lesson.status == "deprecated", (
        "the fifth failed attempt is the documented retirement point"
    )


def test_lessons_under_the_retrieval_floor_are_not_offered(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    lesson = memory.add_lesson("outline step two", task_family="multi_step")
    for _ in range(3):
        memory.record_feedback(lesson.lesson_id, success=False)

    assert lesson.weight < 0.4, "three straight failures should be under the floor"
    assert lesson.status == "active", "still too few uses to retire outright"
    assert memory.retrieve("outline step two", task_family="multi_step") == [], (
        "a lesson under the retrieval floor must not be offered to the model, "
        "even while it is still nominally active"
    )


def test_prompt_rendering_is_stable(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    memory.add_lesson("write the outline first", task_family="multi_step")
    recalled = memory.retrieve("write the outline first", task_family="multi_step")
    rendered = memory.render_for_prompt(recalled)
    assert "Relevant experience" in rendered
    assert recalled[0].ref_id in rendered
    assert memory.render_for_prompt([]) == ""


def test_stats_count_what_the_report_needs(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    memory.record_episode(_episode("t1", "writing"))
    keep = memory.add_lesson("keep", task_family="writing")
    drop = memory.add_lesson("drop", task_family="writing")
    memory.deprecate(drop.lesson_id)

    stats = memory.stats()
    assert stats["episodes"] == 1
    assert stats["lessons_total"] == 2
    assert stats["lessons_active"] == 1
    assert stats["lessons_deprecated"] == 1
    assert keep.status == "active"


def test_jsonl_files_are_valid_json_lines(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "a")
    memory.record_episode(_episode("t1", "writing"))
    memory.add_lesson("a rule", task_family="writing")
    memory.record_feedback("ls-0001", success=True)

    for name in ("episodes.jsonl", "lessons.jsonl", "lesson_feedback.jsonl"):
        path = memory.root / name
        assert path.exists(), f"{name} should have been created"
        for line in path.read_text().splitlines():
            assert isinstance(json.loads(line), dict)


# ---------------------------------------------------------------------------
# the retirement threshold adapts to how much evidence the family has
# ---------------------------------------------------------------------------
def _success_episode(task_id: str, family: str):
    from agentevo.memory import Episode

    return Episode(
        episode_id="",
        agent_id="a",
        task_id=task_id,
        task_family=family,
        task_description="d",
        outcome="success",
        score=1.0,
        duration_sec=0.1,
    )


def test_the_retirement_threshold_scales_with_the_family_sample(
    tmp_path: Path,
) -> None:
    """A fixed five is unreachable for a family attempted four times.

    Those were exactly the families where bad advice survived forever, because
    the rule that was supposed to remove it could never fire.
    """
    memory = AgentMemory("a", tmp_path / "a")
    for index in range(4):
        memory.record_episode(_success_episode(f"t{index}", "rare"))

    lesson = memory.add_lesson("bad advice", task_family="rare")
    assert memory.evidence_floor("rare") == 4
    assert lesson.min_uses == 4

    for _ in range(4):
        memory.record_feedback(lesson.lesson_id, success=False)
    assert lesson.status == "deprecated", (
        "four failures out of four attempts is everything there was to learn"
    )


def test_two_failures_are_never_enough(tmp_path: Path) -> None:
    """A family that has only been tried once still cannot retire after two."""
    memory = AgentMemory("a", tmp_path / "a")
    memory.record_episode(_success_episode("t0", "tiny"))
    lesson = memory.add_lesson("bad advice", task_family="tiny")

    assert memory.evidence_floor("tiny") == 3
    for _ in range(2):
        memory.record_feedback(lesson.lesson_id, success=False)
    assert lesson.status == "active", "two failures is what a coin does"


def test_the_documented_cap_still_binds_on_a_large_family(tmp_path: Path) -> None:
    """Adaptive below five, fixed at five above it."""
    memory = AgentMemory("a", tmp_path / "a")
    for index in range(9):
        memory.record_episode(_success_episode(f"t{index}", "busy"))
    assert memory.evidence_floor("busy") == MIN_USES_FOR_PRUNE
    assert memory.evidence_floor("never-attempted") == MIN_USES_FOR_PRUNE


def test_the_floor_is_the_same_whichever_accessor_was_used(tmp_path: Path) -> None:
    """`status` is derived; it must not depend on the order of calls."""
    memory = AgentMemory("a", tmp_path / "a")
    for index in range(4):
        memory.record_episode(_success_episode(f"t{index}", "rare"))

    fresh = memory.add_lesson("bad advice", task_family="rare")
    for _ in range(4):
        memory.record_feedback(fresh.lesson_id, success=False)
    # No call to lessons()/get_lesson() in between: the floor has to be right
    # on the object the caller already holds.
    assert fresh.status == "deprecated"

    fetched = memory.get_lesson(fresh.lesson_id)
    assert fetched.status == "deprecated"
    assert [item for item in memory.prune()] == [fetched]


def test_ids_stay_unique_when_processes_share_one_store(tmp_path: Path) -> None:
    """Two writers over one store must not be handed the same lesson id.

    Regression: ids came from an unlocked in-memory counter, so four processes
    that each projected an empty log all produced ``ls-0001``. The log kept all
    four events but the replay keeps the last per id, so three statements
    vanished -- and feedback naming a lost id was replayed onto whichever
    lesson survived, computing one lesson's weight from another's outcomes.
    """
    import subprocess
    import sys
    import textwrap

    root = tmp_path / "shared"
    src = str(Path(__file__).resolve().parents[1] / "src")
    script = textwrap.dedent(
        f"""
        import sys, time
        sys.path.insert(0, {src!r})
        from agentevo.memory import AgentMemory
        store = AgentMemory("team", {str(root)!r})
        time.sleep(0.4)          # everyone loads the same empty view first
        lesson = store.add_lesson("statement from " + sys.argv[1],
                                  task_family="note_taking")
        print(lesson.lesson_id)
        """
    )
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", script, f"proc{index}"],
            stdout=subprocess.PIPE,
            text=True,
        )
        for index in range(4)
    ]
    ids = [proc.communicate(timeout=60)[0].strip() for proc in procs]

    assert all(ids), f"every writer must report its id: {ids}"
    assert len(set(ids)) == 4, f"lesson ids collided: {ids}"

    reloaded = AgentMemory("team", root)
    assert [lesson.lesson_id for lesson in reloaded.lessons()] == sorted(ids)
    assert len({lesson.statement for lesson in reloaded.lessons()}) == 4, (
        "no writer's experience may be dropped by an id clash"
    )


def test_feedback_survives_a_reload_and_names_the_right_lesson(
    tmp_path: Path,
) -> None:
    """Feedback is credited to the lesson it names, after a fresh load too.

    Guards the derived-state design: counters are replayed from the feedback
    log rather than stored, so they have to survive the rebuild that every
    write performs.
    """
    memory = AgentMemory("a", tmp_path / "a")
    first = memory.add_lesson("first piece of advice", task_family="writing")
    second = memory.add_lesson("second piece of advice", task_family="writing")

    for _ in range(4):
        memory.record_feedback(first.lesson_id, success=True)
    memory.record_feedback(second.lesson_id, success=False)

    # The object the caller already holds is updated in place, not detached.
    assert first.used_count == 4 and first.success_count == 4
    assert second.used_count == 1 and second.success_count == 0

    reloaded = AgentMemory("a", tmp_path / "a")
    assert reloaded.get_lesson(first.lesson_id).success_count == 4
    assert reloaded.get_lesson(second.lesson_id).success_count == 0
    assert reloaded.get_lesson(first.lesson_id).weight > reloaded.get_lesson(
        second.lesson_id
    ).weight
