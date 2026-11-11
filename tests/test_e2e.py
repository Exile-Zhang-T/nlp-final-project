"""End-to-end and ablation tests.

These are the tests that justify the project's central claim, so they assert
the direction of the effect rather than exact numbers.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from agentevo import TASKS, build_scenario, load_dev_set
from agentevo.llm import ScriptedLLM
from agentevo.metrics import Metrics, RunRecord
from agentevo.report import render_report
from agentevo.tasks import (
    REPEATED_FAMILIES,
    REPETITIONS,
    TaskSpec,
    load_task_specs,
)
from agentevo.workspace import Workspace


# ---------------------------------------------------------------------------
# the dev set itself
# ---------------------------------------------------------------------------
def test_dev_set_shape() -> None:
    specs = load_dev_set()
    assert len(specs) == 40
    families = {spec.family for spec in specs}
    assert {
        "note_taking",
        "data_extraction",
        "code_writing",
        "multi_step",
        "code_execution",
        "retrieval",
        "ambiguous_brief",
        "exact_computation",
        "house_style",
        "team_convention",
    } <= families
    for family in REPEATED_FAMILIES:
        assert len([s for s in specs if s.family == family]) == REPETITIONS


def test_execution_tasks_assert_on_real_output() -> None:
    """The code-execution family must check a value only a run can produce."""
    exec_tasks = [s for s in load_dev_set() if s.family == "code_execution"]
    assert exec_tasks, "requirement 2.3 needs tasks that actually execute code"
    for spec in exec_tasks:
        per_file = spec.per_artifact_requirements()
        assert per_file, f"{spec.task_id} should assert on a specific file"
        assert any(path == "output.txt" for path in per_file), (
            f"{spec.task_id} must inspect the program's output, not just its source"
        )


def test_retrieval_tasks_require_citations() -> None:
    retrieval = [s for s in load_dev_set() if s.family == "retrieval"]
    assert retrieval, "requirement 2.3 needs retrieval tasks"
    for spec in retrieval:
        needles = spec.per_artifact_requirements().get("findings.md", ())
        assert needles, f"{spec.task_id} should require citations"


def test_ambiguous_tasks_cannot_be_satisfied_by_guessing() -> None:
    """Requirement 2.1's human-in-the-loop seam needs a task that forces it.

    The criteria demand an `audience:` line, and the audience is not stated in
    the description, so the only way to pass is to ask someone.
    """
    briefs = [s for s in load_dev_set() if s.family == "ambiguous_brief"]
    assert briefs, "HITL needs at least one task that cannot be guessed"
    for spec in briefs:
        assert "ask" in spec.description.lower()
        assert "audience:" in spec.must_contain


def test_exact_computation_tasks_resist_guessing() -> None:
    """The real-model discriminator.

    Every other family can be passed by a model writing plausible text. These
    cannot: the expected value is a digest, an encoding, or a large power, so
    the only reliable route is to compute it. Without a family like this, a
    competent model passes the whole set first try and the memory experiment has
    no headroom to measure anything.
    """
    exact = [spec for spec in load_dev_set() if spec.family == "exact_computation"]
    assert exact, "the dev set needs a family a real model cannot guess"
    for spec in exact:
        expected = spec.per_artifact_requirements().get("result.txt", ())
        assert expected, f"{spec.task_id} must assert on the computed value"
        value = expected[0]
        assert len(value) >= 32, f"{spec.task_id} expects a value worth computing"
        # Nothing in the description may leak the answer.
        assert value not in spec.description


def test_team_convention_isolates_distilled_memory(tmp_path: Path) -> None:
    """The experiment the earlier rounds could not run.

    Every previous family let an agent read its own earlier output from its
    persistent workspace, so the ablation measured "distilled memory plus
    filesystem memory" rather than the first alone. Here the teacher and the
    students are *different agents*: they have separate, empty workspaces and
    never see the worked example, so the only route for the format to travel is
    the shared team store.
    """
    specs = [s for s in load_dev_set() if s.family == "team_convention"]
    assert len(specs) >= 3

    def run(share: bool) -> tuple[float, dict[str, str]]:
        scenario = build_scenario(tmp_path / f"share-{share}", share_learning=share)
        scenario.run_specs(specs, run_label=str(share), distill_every=1)
        outcomes = {r.task_id: r.outcome for r in scenario.metrics.records()}
        return scenario.metrics.overall().completion_rate, outcomes

    without, without_outcomes = run(False)
    with_shared, with_outcomes = run(True)

    # The teacher's own tasks pass either way; the students' only pass when the
    # convention is shared.
    student_tasks = [s.task_id for s in specs if not s.seed_files]
    assert student_tasks, "the family needs tasks with no worked example"
    for task_id in student_tasks:
        assert without_outcomes[task_id] != "success", (
            f"{task_id} should fail without shared memory"
        )
        assert with_outcomes[task_id] == "success", (
            f"{task_id} should pass once the convention is shared"
        )
    assert with_shared > without


def test_team_convention_students_never_see_the_example(tmp_path: Path) -> None:
    """Guard the isolation itself, not just the score."""
    specs = [s for s in load_dev_set() if s.family == "team_convention"]
    unseeded = [s for s in specs if not s.seed_files]
    assert unseeded, "at least one student task must have no worked example"

    scenario = build_scenario(tmp_path / "run", share_learning=True)
    scenario.run_specs(specs, run_label="r", distill_every=1)

    # Each unseeded task targets a different agent from the seeded ones.
    teachers = {s.assignee for s in specs if s.seed_files}
    students = {s.assignee for s in unseeded}
    assert not (teachers & students), (
        "a student that also seeded the format would not be a test of sharing"
    )

    for name in students:
        workspace = scenario.registry.for_agent(name)
        assert not workspace.exists("example.md"), (
            f"{name} must never have had the worked example"
        )


def test_every_task_is_self_consistent() -> None:
    for spec in TASKS:
        assert spec.task_id
        assert spec.family
        assert spec.description
        assert spec.artifacts, f"{spec.task_id} has no artifacts to check"
        for artifact in spec.artifacts:
            # Only plain text is permitted by assignment constraint 2.4.
            assert artifact.endswith((".md", ".txt", ".py")), artifact


def test_minimum_line_budget_matches_the_repeated_families() -> None:
    for spec in TASKS:
        if spec.family in REPEATED_FAMILIES:
            assert spec.min_lines >= 3, "repeated families must be non-trivial to pass"


# ---------------------------------------------------------------------------
# a full run
# ---------------------------------------------------------------------------
def test_full_dev_set_runs_and_reports(tmp_path: Path) -> None:
    scenario = build_scenario(tmp_path / "run")
    goal = scenario.run_specs(load_dev_set(), run_label="memory-on", distill_every=1)

    assert len(goal.steps) == len(TASKS)
    assert len(scenario.metrics.records()) == len(TASKS)
    # Every task ends in one of the three documented outcomes.
    assert {r.outcome for r in scenario.metrics.records()} <= {
        "success",
        "partial",
        "failure",
    }
    assert goal.summary


def test_memory_is_populated_by_a_full_run(tmp_path: Path) -> None:
    scenario = build_scenario(tmp_path / "run")
    scenario.run_specs(load_dev_set(), run_label="memory-on", distill_every=1)
    stats = scenario.memory_stats()
    trained = [s for s in stats.values() if s["episodes"]]
    assert trained, "at least one agent should have recorded episodes"
    assert sum(s["lessons_total"] for s in stats.values()) > 0
    assert sum(s["skills_total"] for s in stats.values()) > 0


def test_recall_is_recorded_per_run_so_an_ablation_can_be_trusted(
    tmp_path: Path,
) -> None:
    """An ablation only means something if memory actually reached the model.

    The first real-model ablation reported memory as harmful. The metrics log
    could not say whether memory had ever fired, so the run was re-instrumented:
    every record now carries how many lessons and skills retrieval delivered.
    """
    scenario = build_scenario(tmp_path / "on")
    scenario.run_specs(load_dev_set(), run_label="memory-on", distill_every=1)
    records = scenario.metrics.records()

    served = [record for record in records if record.recalled > 0]
    assert served, "memory must actually reach the model somewhere in a full run"
    for record in records:
        assert record.recalled == record.retrieved_lessons + record.retrieved_skills
        # Nothing may be recalled for a family that has not yet produced a
        # successful attempt, because retrieval is keyed on the family.
        if record.recalled:
            assert record.attempt_index > 1 or record.task_family == "house_style"

    aggregate = scenario.metrics.overall()
    assert aggregate.runs_with_recall == len(served)
    assert 0.0 < aggregate.recall_coverage <= 1.0

    # With memory switched off nothing may be handed over, whatever else happens.
    off = build_scenario(tmp_path / "off", use_memory=False)
    off.run_specs(load_dev_set(), run_label="memory-off", distill_every=0)
    assert all(record.recalled == 0 for record in off.metrics.records())


def test_report_warns_when_the_memory_arm_never_fired() -> None:
    def pair(outcome_off: str, recalled_on: int) -> Metrics:
        metrics = Metrics()
        for index in range(4):
            metrics.record(
                RunRecord(
                    task_id=f"t{index}",
                    task_family="f",
                    agent_id="a",
                    outcome=outcome_off,
                    score=1.0,
                    duration_sec=1.0,
                    num_tool_calls=2,
                    num_retries=0,
                    attempt_index=1,
                    memory_enabled=False,
                    run_label="memory-off",
                )
            )
            metrics.record(
                RunRecord(
                    task_id=f"t{index}",
                    task_family="f",
                    agent_id="a",
                    outcome="failure",
                    score=0.0,
                    duration_sec=1.0,
                    num_tool_calls=2,
                    num_retries=0,
                    attempt_index=1,
                    memory_enabled=True,
                    run_label="memory-on",
                    retrieved_lessons=recalled_on,
                )
            )
        return metrics

    inert = pair("success", 0)
    text = render_report(
        metrics=inert, ablation=inert.compare_labels("memory-off", "memory-on")
    )
    assert "Recall coverage warning" in text, (
        "a memory arm that never recalled anything must be called out"
    )
    assert "0 of 4" in text

    live = pair("failure", 2)
    text = render_report(
        metrics=live, ablation=live.compare_labels("memory-off", "memory-on")
    )
    assert "Recall coverage warning" not in text


def test_artifacts_land_in_isolated_directories(tmp_path: Path) -> None:
    scenario = build_scenario(tmp_path / "run")
    scenario.run_specs(load_dev_set()[:4], run_label="r", distill_every=1)
    workspaces = scenario.registry.all()
    roots = [str(ws.root) for ws in workspaces.values()]
    assert len(set(roots)) == len(roots), "each agent needs its own directory"
    for name, workspace in workspaces.items():
        assert workspace.root.name == name


def test_metrics_keep_artifact_samples_for_rescoring(tmp_path: Path) -> None:
    """The workspace is reused, so the run log must keep the final answer.

    External benchmarks need strict and value-level scoring on the *same*
    run.  Keeping a truncated artifact sample in the record makes that
    possible; otherwise ``--fresh-workspace`` overwrites every answer before
    it can be rescored.
    """
    scenario = build_scenario(tmp_path / "run")
    specs = [
        spec
        for spec in load_dev_set()
        if spec.task_id in ("dev-note-01", "dev-extract-01")
    ]
    scenario.run_specs(specs, run_label="r", distill_every=0)
    records = {record.task_id: record for record in scenario.metrics.records()}
    assert records["dev-note-01"].artifact_samples["notes.md"].strip()
    assert records["dev-extract-01"].artifact_samples["fields.txt"].strip()
    round_trip = type(records["dev-note-01"]).from_dict(
        records["dev-note-01"].as_dict()
    )
    assert round_trip.artifact_samples["notes.md"].strip()


def test_determinism_same_seed_same_result(tmp_path: Path) -> None:
    """The mock backend must make a run reproducible."""
    first = build_scenario(tmp_path / "a")
    first.run_specs(load_dev_set(), run_label="r", distill_every=1)
    second = build_scenario(tmp_path / "b")
    second.run_specs(load_dev_set(), run_label="r", distill_every=1)

    def fingerprint(scenario):
        return [
            (r.task_id, r.outcome, r.num_tool_calls, r.attempt_index)
            for r in scenario.metrics.records()
        ]

    assert fingerprint(first) == fingerprint(second)


# ---------------------------------------------------------------------------
# ablation
# ---------------------------------------------------------------------------
def test_memory_improves_completion_on_the_dev_set(tmp_path: Path) -> None:
    """The headline claim, asserted as a direction rather than a magnitude."""
    off = build_scenario(tmp_path / "off", use_memory=False)
    off.run_specs(load_dev_set(), run_label="memory-off", distill_every=0)
    on = build_scenario(tmp_path / "on", use_memory=True)
    on.run_specs(load_dev_set(), run_label="memory-on", distill_every=1)

    off_rate = off.metrics.overall().completion_rate
    on_rate = on.metrics.overall().completion_rate
    assert on_rate > off_rate, (
        f"memory-enabled runs should complete more tasks: {on_rate:.3f} vs {off_rate:.3f}"
    )


def test_later_attempts_benefit_from_memory(tmp_path: Path) -> None:
    scenario = build_scenario(tmp_path / "on", use_memory=True)
    scenario.run_specs(load_dev_set(), run_label="memory-on", distill_every=1)
    curve = {row.label: row for row in scenario.metrics.by_attempt_index()}
    assert "attempt 3" in curve and "attempt 4" in curve
    assert curve["attempt 4"].completion_rate >= curve["attempt 1"].completion_rate


def test_tasks_the_agent_can_already_do_are_unaffected(tmp_path: Path) -> None:
    """Memory must not be credited for tasks that never needed it."""
    breadth = [spec for spec in load_dev_set() if spec.family == "code_writing"]
    off = build_scenario(tmp_path / "off", use_memory=False)
    off.run_specs(breadth, run_label="off", distill_every=0)
    assert off.metrics.overall().completion_rate == 1.0


# ---------------------------------------------------------------------------
# the report
# ---------------------------------------------------------------------------
def test_report_renders_every_required_section(tmp_path: Path) -> None:
    off = build_scenario(tmp_path / "off", use_memory=False)
    off.run_specs(load_dev_set(), run_label="memory-off", distill_every=0)
    on = build_scenario(tmp_path / "on", use_memory=True)
    on.run_specs(load_dev_set(), run_label="memory-on", distill_every=1)

    combined = Metrics(tmp_path / "runs.jsonl")
    combined.extend(off.metrics.records())
    combined.extend(on.metrics.records())

    text = render_report(
        metrics=combined,
        memory_stats=on.memory_stats(),
        ablation=combined.compare_labels("memory-off", "memory-on"),
    )
    for heading in (
        "Headline metrics",
        "Evolution curve",
        "Results by task family",
        "Ablation",
        "Failure modes",
        "How memory evolved",
        "How to reproduce",
    ):
        assert heading in text, f"report is missing the {heading} section"
    assert "Task Completion Rate" in text
    assert "memory OFF" in text and "memory ON" in text


def test_report_flags_meaningless_mock_timings(tmp_path: Path) -> None:
    """The caveat must key on *who ran it*, not on how fast it looked.

    This test used to run only the three cheapest tasks, whose mean duration is
    under a millisecond -- so it kept passing even when the condition was
    ``mean_duration_sec < 0.001``, which is the bug: the caveat then vanishes
    for exactly the mock runs that really spawn a process. A mutation that
    restores that condition survived until this test was fixed; it now runs a
    ``code_execution`` task and asserts the timings are non-trivial first, so
    the assertion can only pass for the right reason.
    """
    scenario = build_scenario(tmp_path / "run")
    specs = [spec for spec in load_dev_set() if spec.family == "code_execution"][:1]
    specs += load_dev_set()[:2]
    scenario.run_specs(specs, run_label="r", distill_every=1)
    assert scenario.metrics.overall().mean_duration_sec > 0.001, (
        "this test is only meaningful with timings above one millisecond; "
        "without a code_execution task it would pass on the buggy condition"
    )
    text = render_report(metrics=scenario.metrics)
    assert "Timing caveat" in text
    assert "Plumbing-only report" in text


def test_report_handles_zero_runs() -> None:
    text = render_report(metrics=Metrics())
    assert "Task Completion Rate" in text
    assert "No failed runs were recorded" in text


def test_report_warns_when_a_family_is_pinned_to_the_step_budget() -> None:
    """The round-4 ablation reported memory as harmful because of this.

    ``house_style`` passed at 11-12 of 12 steps in *both* arms, so the two
    arms differed only in how briskly the model happened to explore. The
    report has to say so rather than let the difference stand as a result.
    """
    metrics = Metrics()
    for index in range(4):
        metrics.record(
            RunRecord(
                task_id=f"t{index}",
                task_family="house_style",
                agent_id="a",
                outcome="failure",
                score=0.0,
                duration_sec=1.0,
                num_tool_calls=12,
                num_retries=0,
                attempt_index=1,
                memory_enabled=True,
                run_label="memory-on",
                max_steps=12,
                error="hit the 12-step budget without finishing",
            )
        )
    assert metrics.records()[0].exhausted_budget

    text = render_report(metrics=metrics)
    assert "Step-budget saturation" in text
    assert "Step budget(s) used: 12" in text
    assert "Budget warning" in text
    assert "`house_style` exhausted its step budget in 4 of 4 runs" in text

    # A log written before the budget was a recorded field still carries it in
    # the failure message, so the warning survives the schema change.
    legacy = Metrics()
    legacy.record(
        RunRecord(
            task_id="old",
            task_family="house_style",
            agent_id="a",
            outcome="failure",
            score=0.0,
            duration_sec=1.0,
            num_tool_calls=12,
            num_retries=0,
            attempt_index=1,
            memory_enabled=True,
            run_label="memory-on",
            error="hit the 12-step budget without finishing",
        )
    )
    legacy_text = render_report(metrics=legacy)
    assert "Step budget(s) used: 12" in legacy_text
    assert "Budget warning" in legacy_text


def test_a_single_budget_hit_is_reported_without_overstating_it() -> None:
    """One pinned run out of ten is a note, not a verdict on the family."""
    metrics = Metrics()
    for index in range(10):
        metrics.record(
            RunRecord(
                task_id=f"t{index}",
                task_family="house_style",
                agent_id="a",
                outcome="failure" if index == 0 else "success",
                score=0.0 if index == 0 else 1.0,
                duration_sec=1.0,
                num_tool_calls=20,
                num_retries=0,
                attempt_index=1,
                memory_enabled=False,
                run_label="memory-off",
                max_steps=20,
                error="hit the 20-step budget without finishing" if index == 0 else None,
            )
        )
    text = render_report(metrics=metrics)
    assert "Budget note" in text
    assert "Budget warning" not in text
    assert "1 of 10" in text


def test_report_clears_the_budget_when_no_family_is_saturated() -> None:
    metrics = Metrics()
    metrics.record(
        RunRecord(
            task_id="t0",
            task_family="note_taking",
            agent_id="a",
            outcome="success",
            score=1.0,
            duration_sec=1.0,
            num_tool_calls=2,
            num_retries=0,
            attempt_index=1,
            memory_enabled=False,
            run_label="memory-off",
            max_steps=12,
        )
    )
    text = render_report(metrics=metrics)
    assert "No run exhausted its step budget" in text
    assert "Budget warning" not in text


# ---------------------------------------------------------------------------
# probe tasks: the subset the hypothesis is about
# ---------------------------------------------------------------------------
def test_the_probes_are_the_tasks_that_need_cross_task_experience() -> None:
    """A probe must be unreachable from the agent's own workspace.

    ``team_convention``'s student tasks qualify: a different agent, an empty
    workspace and no worked example, so the format can only arrive from shared
    experience. The teacher tasks are fixtures and are not probes.
    """
    probes = [spec for spec in load_dev_set() if spec.probe]
    assert probes, "the dev set needs at least one task with a signal to measure"
    for spec in probes:
        assert spec.family == "team_convention"
        assert not spec.seed_files, "a probe must not ship its own answer"
    students = {
        spec.task_id
        for spec in load_dev_set()
        if spec.family == "team_convention" and not spec.seed_files
    }
    assert {spec.task_id for spec in probes} == students

    # Every probe targets an agent that never saw the worked example.
    teachers = {
        spec.assignee
        for spec in load_dev_set()
        if spec.family == "team_convention" and spec.seed_files
    }
    assert teachers, "the family needs a teacher"
    for spec in probes:
        assert spec.assignee not in teachers


def test_a_full_run_records_probe_flags() -> None:
    scenario = build_scenario(tmp_path := Path(tempfile.mkdtemp()) / "run")
    scenario.run_specs(load_dev_set(), run_label="memory-on", distill_every=1)
    flagged = [r.task_id for r in scenario.metrics.records() if r.probe]
    assert flagged, "the probe flag has to survive from the spec into the record"
    assert set(flagged) == {
        spec.task_id for spec in load_dev_set() if spec.probe
    }


def test_report_separates_probe_results_from_the_baseline() -> None:
    metrics = Metrics()
    for index in range(4):
        is_probe = index < 2
        for label, outcome in (("memory-off", "failure"), ("memory-on", "success")):
            metrics.record(
                RunRecord(
                    task_id=f"t{index}",
                    task_family="team_convention",
                    agent_id="a",
                    outcome=outcome,
                    score=0.0 if outcome == "failure" else 1.0,
                    duration_sec=1.0,
                    num_tool_calls=3,
                    num_retries=0,
                    attempt_index=1,
                    memory_enabled=label == "memory-on",
                    run_label=label,
                    probe=is_probe,
                )
            )
    text = render_report(metrics=metrics)
    assert "Probe tasks" in text
    assert "`memory-off` 0/2" in text
    assert "`memory-on` 2/2" in text
    # The overall rate is still reported: the probe view supplements it.
    assert "Task Completion Rate" in text


def test_report_says_so_when_the_probes_did_not_move() -> None:
    metrics = Metrics()
    for label in ("memory-off", "memory-on"):
        metrics.record(
            RunRecord(
                task_id="t0",
                task_family="team_convention",
                agent_id="a",
                outcome="success",
                score=1.0,
                duration_sec=1.0,
                num_tool_calls=3,
                num_retries=0,
                attempt_index=1,
                memory_enabled=label == "memory-on",
                run_label=label,
                probe=True,
            )
        )
    text = render_report(metrics=metrics)
    assert "made no difference on the tasks it was supposed to affect" in text


# ---------------------------------------------------------------------------
# the calibration set: tasks that are hard on purpose
# ---------------------------------------------------------------------------
def test_the_calibration_set_is_opt_in(tmp_path: Path) -> None:
    """Adding hard tasks must not silently move every recorded baseline."""
    assert len(load_dev_set()) == 40
    assert len(load_dev_set("core")) == 40
    hard = load_dev_set("hard")
    assert len(hard) == 9
    assert {spec.family for spec in hard} == {
        "constraint_stack",
        "implicit_standard",
    }
    assert len(load_dev_set("all")) == 49
    assert {spec.task_id for spec in hard} <= {
        spec.task_id for spec in load_dev_set("all")
    }
    with pytest.raises(ValueError):
        load_dev_set("impossible")


def test_every_golden_solution_passes(tmp_path: Path) -> None:
    """Proof of solvability.

    For a deliberately hard task, "the model failed" and "the criteria are
    impossible" look identical from outside. Every task in the calibration set
    therefore ships a reference solution, and this test applies it to a fresh
    workspace and requires a clean pass. If a criterion is unreachable, this
    fails instead of the model.
    """
    hard = load_dev_set("hard")
    assert all(spec.golden for spec in hard), "every hard task needs a golden"
    for spec in hard:
        workspace = Workspace("solver", tmp_path / spec.task_id)
        for path, content in spec.seed_map().items():
            workspace.write(path, content)
        for path, content in spec.golden:
            workspace.write(path, content)
        ok, score, detail = spec.verify(workspace)
        assert ok, f"{spec.task_id} rejects its own reference solution: {detail}"
        assert score == 1.0


def test_a_hard_task_rejects_padding_and_forbidden_content(tmp_path: Path) -> None:
    """The two criteria the core set could not express before this round."""
    spec = {s.task_id: s for s in load_dev_set("hard")}["dev-constraint-01"]

    padded = Workspace("solver", tmp_path / "padded")
    for path, content in spec.seed_map().items():
        padded.write(path, content)
    for path, content in spec.golden:
        padded.write(path, content + "\nNote: this is the invoice you asked for.\n")
    ok, score, detail = spec.verify(padded)
    assert not ok, "an extra line must break an exact line count"
    assert score < 1.0

    scaffolded = Workspace("solver", tmp_path / "scaffolded")
    for path, content in spec.seed_map().items():
        scaffolded.write(path, content)
    scaffolded.write("invoice.txt", "id: A-4731\nINVOICE A-4731\ntotal: 47\n")
    ok, _, detail = spec.verify(scaffolded)
    assert not ok, "copying the seed label back must be rejected"
    assert "id:" in detail


def test_hard_tasks_stack_several_independent_constraints() -> None:
    """The point of the family is breadth of simultaneous requirements."""
    for spec in load_dev_set("hard"):
        kinds = [
            bool(spec.artifacts),
            bool(spec.must_contain_in),
            bool(spec.must_not_contain_in),
            bool(spec.exact_lines_in),
            bool(spec.seed_files),
        ]
        assert sum(kinds) >= 4, (
            f"{spec.task_id} only exercises {sum(kinds)} kinds of criterion; "
            "the family exists to stack them"
        )


def test_no_task_demands_a_sentence_the_model_could_not_obtain() -> None:
    """A criterion that asserts my own phrasing measures nothing.

    ``dev-implicit-04`` originally required the body line "Queue backlog
    worsened; treat as high severity." -- a paraphrase I wrote. No model could
    produce that exact sentence, so the task scored 0/3 for a reason that had
    nothing to do with difficulty. A sentence-length needle is only fair if the
    model can copy it from something it was given.
    """
    for spec in load_dev_set("hard"):
        seeds = "\n".join(
            content for _, content in spec.seed_files
        )
        golden = dict(spec.golden)
        for path, needles in spec.must_contain_in:
            for needle in needles:
                looks_like_a_sentence = " " in needle and needle.rstrip().endswith(".")
                if not looks_like_a_sentence:
                    continue
                assert needle in seeds, (
                    f"{spec.task_id} requires {needle!r}, which appears in no "
                    "seed file; the model cannot guess the author's phrasing"
                )
                assert needle in golden.get(path, ""), (
                    f"{spec.task_id}'s own golden solution omits {needle!r}"
                )


# ---------------------------------------------------------------------------
# handover: the other half of per-agent isolation
# ---------------------------------------------------------------------------
def test_collect_outputs_keeps_colliding_filenames_apart(tmp_path: Path) -> None:
    """Every task in a family writes the same filename, by construction.

    A flat copy would keep one ``notes.md`` and silently drop the rest, which
    is the failure mode this whole module exists to avoid.
    """
    scenario = build_scenario(tmp_path / "run")
    spec = [s for s in load_dev_set() if s.family == "note_taking"][:2]
    scenario.run_specs(spec, run_label="r", distill_every=1)

    handover = scenario.collect_outputs(tmp_path / "handover", include_failed=True)
    produced = sorted(
        task_id for task_id, _, relative in handover.collected if relative == "notes.md"
    )
    assert produced == ["dev-note-01", "dev-note-02"], produced
    for task_id in produced:
        assert (tmp_path / "handover" / task_id / "notes.md").exists()


def test_the_handover_manifest_names_every_source(tmp_path: Path) -> None:
    scenario = build_scenario(tmp_path / "run")
    scenario.run_specs(load_dev_set()[:3], run_label="r", distill_every=1)
    handover = scenario.collect_outputs(tmp_path / "handover", include_failed=True)

    assert handover.count, "the mock produces artefacts even when a task is partial"
    manifest = (tmp_path / "handover" / "manifest.md").read_text(encoding="utf-8")
    assert "Handover manifest" in manifest
    assert f"Collected {handover.count} artefact(s)" in manifest
    for task_id, agent, relative in handover.collected:
        assert f"`{task_id}`" in manifest and f"`{relative}`" in manifest
        assert agent in manifest


def test_handover_preserves_each_task_s_artifact_version(tmp_path: Path) -> None:
    replies = [
        json.dumps(
            {
                "tool": "write_file",
                "args": {"path": "answer.txt", "content": "version one\n"},
            }
        ),
        json.dumps({"final": "first complete"}),
        json.dumps(
            {
                "tool": "write_file",
                "args": {"path": "answer.txt", "content": "version two\n"},
            }
        ),
        json.dumps({"final": "second complete"}),
    ]
    scenario = build_scenario(
        tmp_path / "run",
        teammates=(("worker", ("f",)),),
        llm_factory=lambda name: ScriptedLLM(replies, name=name),
        sandbox="docker",
    )
    first = TaskSpec(
        task_id="first",
        family="f",
        description="write version one",
        artifacts=("answer.txt",),
    )
    second = TaskSpec(
        task_id="second",
        family="f",
        description="write version two",
        artifacts=("answer.txt",),
    )

    scenario.run_specs([first], run_label="one")
    scenario.run_specs([second], run_label="two")
    handover = scenario.collect_outputs(tmp_path / "export")

    assert (tmp_path / "export/first/answer.txt").read_text() == "version one\n"
    assert (tmp_path / "export/second/answer.txt").read_text() == "version two\n"
    assert handover.count == 2


def test_the_handover_reports_a_recorded_artefact_that_vanished(
    tmp_path: Path,
) -> None:
    """Produced-then-deleted is a different fact from never-produced."""
    scenario = build_scenario(tmp_path / "run")
    scenario.run_specs(load_dev_set()[:1], run_label="r", distill_every=1)

    agent = next(name for name, memory in scenario.memories.items() if memory.episodes())
    workspace = scenario.registry.for_agent(agent)
    episode = scenario.memories[agent].episodes()[0]
    victim = episode.artifacts[0]
    workspace.delete(victim)
    snapshot = scenario.memories[agent].root / episode.artifact_snapshots[victim]
    snapshot.unlink()

    handover = scenario.collect_outputs(tmp_path / "handover", include_failed=True)
    assert [path for _, path in handover.missing] == [victim]
    manifest = (tmp_path / "handover" / "manifest.md").read_text(encoding="utf-8")
    assert "recorded but not found" in manifest


def test_the_handover_skips_unfinished_work_unless_asked(tmp_path: Path) -> None:
    """A partial artefact is not a deliverable; gathering it is opt-in."""
    scenario = build_scenario(tmp_path / "run")
    scenario.run_specs(load_dev_set("hard")[:1], run_label="r", distill_every=1)
    records = scenario.metrics.records()
    assert all(record.outcome != "success" for record in records), (
        "this test needs a run that did not succeed"
    )

    default = scenario.collect_outputs(tmp_path / "default")
    assert default.count == 0
    assert default.missing == [], "an unfinished task is not a missing artefact"
    assert [p.name for p in (tmp_path / "default").iterdir()] == ["manifest.md"]
    assert "Nothing was produced" in (
        tmp_path / "default" / "manifest.md"
    ).read_text(encoding="utf-8")

    everything = scenario.collect_outputs(tmp_path / "everything", include_failed=True)
    assert everything.count >= 0  # nothing to copy, but nothing may crash either


# ---------------------------------------------------------------------------
# evaluating a task set that does not live in this repository
#
# The graded set is released late and is not ours to edit. Before this, running
# it meant editing tasks.py -- which is also where the expected answers live.
# ---------------------------------------------------------------------------
def test_a_task_spec_round_trips_through_json(tmp_path: Path) -> None:
    """Seeds must survive, or a task that reads a file becomes unpassable."""
    spec = next(s for s in load_dev_set() if s.seed_files)
    assert spec.seed_map(), "pick a spec that actually has seeds"

    restored = TaskSpec.from_dict(spec.as_dict())
    assert restored == spec
    assert restored.seed_map() == spec.seed_map()


def test_an_external_task_set_can_be_loaded_and_run(tmp_path: Path) -> None:
    payload = [spec.as_dict() for spec in load_dev_set()[:3]]
    path = tmp_path / "grading-set.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    loaded = load_task_specs(path)
    assert [spec.task_id for spec in loaded] == [
        spec.task_id for spec in load_dev_set()[:3]
    ]
    assert loaded[0].seed_map() == load_dev_set()[0].seed_map()

    # And it runs through the real harness path, not just the loader.
    scenario = build_scenario(tmp_path / "run")
    goal = scenario.run_specs(loaded, run_label="external", distill_every=0)
    assert len(goal.steps) == 3
    assert len(scenario.metrics.records()) == 3


def test_a_jsonl_task_set_is_also_accepted(tmp_path: Path) -> None:
    payload = [spec.as_dict() for spec in load_dev_set()[:2]]
    path = tmp_path / "grading-set.jsonl"
    path.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in payload) + "\n",
        encoding="utf-8",
    )
    assert len(load_task_specs(path)) == 2


def test_a_duplicate_task_id_in_an_external_set_is_refused(tmp_path: Path) -> None:
    """Silently running one of two same-named tasks would corrupt the report."""
    spec = load_dev_set()[0].as_dict()
    path = tmp_path / "dupes.json"
    path.write_text(json.dumps([spec, spec]), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate task_id"):
        load_task_specs(path)


# ---------------------------------------------------------------------------
# the bridge another process uses to reach this memory
#
# The dsh plugin spawns `python -m agentevo.bridge` once per call rather than
# re-implementing three-layer memory in TypeScript. That makes the bridge a
# contract: its shape is what an external host depends on, so it gets tested
# here rather than only through the host.
# ---------------------------------------------------------------------------
def _bridge(payload: dict, root: Path) -> dict:
    import os
    import subprocess
    import sys

    src = str(Path(__file__).resolve().parents[1] / "src")
    env = {**os.environ, "AGENTEVO_ROOT": str(root), "PYTHONPATH": src}
    proc = subprocess.run(
        [sys.executable, "-m", "agentevo.bridge"],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_the_bridge_runs_the_whole_evolution_loop(tmp_path: Path) -> None:
    """record -> distill -> recall, across two different agents."""
    root = tmp_path / "memory"

    def record(task: str, outcome: str, tools: list[str], agent: str) -> None:
        result = _bridge(
            {
                "op": "record",
                "family": "literature_review",
                "task": task,
                "outcome": outcome,
                "agent": agent,
                "tools": tools,
            },
            root,
        )
        assert "episode_id" in result, result

    record("a", "failure", ["web_search"], "researcher")
    record("b", "failure", ["web_search"], "researcher")
    record("c", "success", ["write_file", "web_search"], "researcher")

    distilled = _bridge(
        {"op": "distill", "family": "literature_review", "agent": "researcher"}, root
    )
    assert distilled["created"], distilled
    assert "write_file" in distilled["created"][0]["statement"]

    # A different agent finds it through the shared store: the team learns, not
    # just the individual who happened to do the work.
    recalled = _bridge(
        {
            "op": "recall",
            "family": "literature_review",
            "query": "review the literature",
            "agent": "writer",
        },
        root,
    )
    assert recalled["recalled"], recalled
    assert "Relevant experience" in recalled["rendered"]
    assert recalled["recalled"][0]["store"] == "shared"


def test_the_bridge_reports_a_bad_request_instead_of_pretending(
    tmp_path: Path,
) -> None:
    """An unknown op or malformed request must not look like empty memory."""
    assert "error" in _bridge({"op": "nonsense"}, tmp_path / "m")
    unknown = _bridge({"op": "distill"}, tmp_path / "m")
    assert unknown["skipped"], "distilling with no family must say why"

    import os
    import subprocess
    import sys

    src = str(Path(__file__).resolve().parents[1] / "src")
    proc = subprocess.run(
        [sys.executable, "-m", "agentevo.bridge"],
        input="not json",
        capture_output=True,
        text=True,
        env={**os.environ, "AGENTEVO_ROOT": str(tmp_path / "m"), "PYTHONPATH": src},
        timeout=60,
    )
    assert json.loads(proc.stdout)["error"].startswith("request is not JSON")


def test_the_bridge_and_the_mcp_server_share_one_store(tmp_path: Path) -> None:
    """Two entry points, one memory.

    The MCP integration already writes under $AGENTEVO_ROOT/memory/<agent>.
    The plugin's bridge has to land in the same place, or dsh would have two
    unrelated memories depending on which door the model came through.
    """
    import agentevo.bridge as bridge_module

    root = tmp_path / "agentevo"
    memory = bridge_module.federation_for(root, "researcher")
    assert memory.own.root == root / "memory" / "researcher"

    # And the MCP server's default is the same tree. Read from source rather
    # than importing a constant that is not exported: the point is that the two
    # entry points agree, and asserting on the literal is what proves it.
    import inspect

    from agentevo import mcp_server

    source = inspect.getsource(mcp_server)
    assert 'Path.home() / ".agentevo" / "memory"' in source, (
        "the MCP server's default store moved; the bridge and the plugin must "
        "follow it or dsh ends up with two unrelated memories"
    )


def test_recall_writes_nothing(tmp_path: Path) -> None:
    """Retrieval must be free of side effects.

    The first bridge credited every recalled item with success=True, reasoning
    that the pruning rule needs usage data. That is a false claim -- being
    offered is not evidence of being useful -- and in a system whose stated
    value is not making false claims, it would have made every lesson look good
    forever, which is the opposite of what pruning is for.
    """
    root = tmp_path / "memory"
    for task, outcome, tools in (
        ("a", "success", ["x"]),
        ("b", "failure", ["y"]),
        ("c", "success", ["x"]),
    ):
        _bridge(
            {
                "op": "record",
                "family": "f",
                "task": task,
                "outcome": outcome,
                "agent": "r",
                "tools": tools,
            },
            root,
        )
    _bridge({"op": "distill", "family": "f", "agent": "r"}, root)

    def snapshot() -> dict:
        return {
            str(path.relative_to(root)): path.read_text()
            for path in sorted(root.rglob("*"))
            if path.is_file()
        }

    before = snapshot()
    recalled = _bridge(
        {"op": "recall", "family": "f", "query": "do f", "agent": "r"}, root
    )
    assert recalled["recalled"], "the fixture should have something to recall"
    assert snapshot() == before, "recall must not touch the store"


def test_a_skill_is_credited_through_the_skill_counter(tmp_path: Path) -> None:
    """The end-to-end crash.

    Distillation produces both a lesson and a skill. Crediting a recalled item
    through the lesson API raises ``UnknownLesson`` for a skill, which is how
    this was found: a dsh session recalled a skill and the tool call failed with
    the skill id in the error.
    """
    root = tmp_path / "memory"
    for task, outcome, tools in (
        ("a", "success", ["x"]),
        ("b", "failure", ["y"]),
        ("c", "success", ["x"]),
    ):
        _bridge(
            {
                "op": "record",
                "family": "f",
                "task": task,
                "outcome": outcome,
                "agent": "r",
                "tools": tools,
            },
            root,
        )
    _bridge({"op": "distill", "family": "f", "agent": "r"}, root)

    recalled = _bridge(
        {"op": "recall", "family": "f", "query": "do f", "agent": "r"}, root
    )
    kinds = {item["kind"] for item in recalled["recalled"]}
    assert kinds == {"lesson", "skill"}, kinds

    skill = next(item for item in recalled["recalled"] if item["kind"] == "skill")
    result = _bridge(
        {
            "op": "feedback",
            "id": skill["id"],
            "kind": "skill",
            "success": False,
            "store": skill["store"],
            "agent": "r",
        },
        root,
    )
    assert result["credited"] == 1, result

    # AGENTEVO_ROOT is the root; each agent's store is <root>/memory/<agent>.
    skill_log = (root / "memory" / "r" / "skill_feedback.jsonl").read_text()
    assert skill["id"] in skill_log and "false" in skill_log


def test_an_outcome_credits_what_the_attempt_was_offered(tmp_path: Path) -> None:
    """Credit arrives with the outcome, not with the offering."""
    root = tmp_path / "memory"
    for task, outcome, tools in (
        ("a", "success", ["x"]),
        ("b", "failure", ["y"]),
        ("c", "success", ["x"]),
    ):
        _bridge(
            {
                "op": "record",
                "family": "f",
                "task": task,
                "outcome": outcome,
                "agent": "r",
                "tools": tools,
            },
            root,
        )
    _bridge({"op": "distill", "family": "f", "agent": "r"}, root)
    recalled = _bridge(
        {"op": "recall", "family": "f", "query": "do f", "agent": "r"}, root
    )
    lesson = next(i for i in recalled["recalled"] if i["kind"] == "lesson")

    result = _bridge(
        {
            "op": "record",
            "family": "f",
            "task": "d",
            "outcome": "failure",
            "agent": "r",
            "credit": [
                {
                    "id": lesson["id"],
                    "kind": lesson["kind"],
                    "store": lesson["store"],
                }
            ],
        },
        root,
    )
    assert result["credited"] == 1, result
    assert result["uncredited"] == []
    log = (root / "memory" / "r" / "lesson_feedback.jsonl").read_text()
    assert lesson["id"] in log


def test_a_stale_id_is_reported_not_swallowed(tmp_path: Path) -> None:
    """An id that no longer exists is a fact about the caller, not noise."""
    result = _bridge(
        {
            "op": "record",
            "family": "f",
            "task": "t",
            "outcome": "success",
            "agent": "r",
            "credit": [{"id": "ls-9999", "kind": "lesson", "store": "own"}],
        },
        tmp_path / "memory",
    )
    assert result["credited"] == 0
    assert result["uncredited"][0]["id"] == "ls-9999"
