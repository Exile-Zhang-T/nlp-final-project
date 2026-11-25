import json
import threading
from types import SimpleNamespace

import pytest

from agentevo import ScriptedLLM, build_scenario
from agentevo.goals import ClarificationRequired, PlanError, validate_plan
from agentevo.goals import (
    ProgressLedger,
    StepBudgetPool,
    _finished_at_step_budget,
    acceptance_matrix,
    bounded_fragment_review,
    pin_assembly_checks,
    revision_capacity,
    merge_revision,
    validate_revision,
    _plan_signature,
    _decision_records,
)


def test_acceptance_matrix_gives_each_criterion_a_stable_id():
    assert acceptance_matrix("task_004", ["C1 is applied", "C2 is rechecked"]) == [
        {"id": "task_004:AC-01", "criterion": "C1 is applied"},
        {"id": "task_004:AC-02", "criterion": "C2 is rechecked"},
    ]


def task(ident, owner="engineer", deps=()):
    return dict(id=ident, assignee=owner, description="Write useful text",
                assignment_reason="Relevant experience", depends_on=list(deps),
                outputs=["result.md"], acceptance=["Contains useful text"])


def test_plan_topological_order_and_semantic_assignment():
    plan = validate_plan({"tasks": [task("b", deps=["a"]), task("a")]}, {"engineer"})
    assert [r["id"] for r in plan["tasks"]] == ["a", "b"]


def test_goal_records_and_exposes_pinned_skill_snapshot(tmp_path):
    from pathlib import Path
    from tests.test_skill_registry import variant_files
    from agentevo.skill_registry import load_registry

    snapshot = load_registry(variant_files(), commit="pinned-sha")
    lead = ScriptedLLM([
        json.dumps({"tasks": [task("a")]}),
        verdict(),
        verdict(),
    ])
    with build_scenario(
        tmp_path / "run",
        lead_llm=lead,
        skill_snapshot=snapshot,
    ) as scenario:
        fake_workers(scenario)
        result = scenario.run_goal("Build a local Python web app")
    assert result.outcome == "success"
    saved = json.loads(
        (Path(result.directory) / "skill-snapshot.json").read_text(
            encoding="utf-8"
        )
    )
    assert saved["commit"] == "pinned-sha"
    planning = json.loads(lead.calls[0][-1].content)
    assert planning["shared_skills"][0]["id"] == "python-web-app"


def test_replan_context_keeps_artifact_identity_not_contents():
    compact = _decision_records(
        {
            "task_001": {
                "status": "failure",
                "assignee": "dev",
                "error": "budget",
                "review": {"passed": False},
                "artifacts": {"server.py": "VERY-LARGE-SOURCE"},
                "registered_artifacts": [
                    {
                        "id": "artifact-1",
                        "title": "server",
                        "filename": "server.py",
                        "task_id": "task_001",
                        "agent": "dev",
                        "sha256": "ignored-here",
                    }
                ],
            }
        }
    )
    assert compact["task_001"]["artifacts"] == ["server.py"]
    assert compact["task_001"]["registered_artifacts"][0]["id"] == "artifact-1"
    assert "VERY-LARGE-SOURCE" not in json.dumps(compact)


def test_progress_ledger_detects_repeated_identical_failure():
    ledger = ProgressLedger()
    row = {"id": "task_001"}
    failure = {
        "status": "failure",
        "error": "step budget",
        "review": {"detail": "same"},
        "execution": [{"tool": "web_search"}],
    }
    assert ledger.observe(row, failure) is False
    assert ledger.observe(row, dict(failure)) is True
    assert ledger.observe(
        row,
        {**failure, "status": "success", "error": None},
    ) is False
    assert ledger.observe(row, failure) is False


def test_review_can_accept_a_task_that_finished_at_step_budget():
    assert _finished_at_step_budget("hit the 15-step budget without finishing")
    assert not _finished_at_step_budget("runtime error")
    assert not _finished_at_step_budget(None)


def test_verbose_evidence_fragment_is_bounded_instead_of_failing_the_task():
    value = bounded_fragment_review({
        "observations": "x" * 10_000,
        "unresolved": [f"question {i} " + "y" * 1_000 for i in range(30)],
    })
    assert len(value["observations"]) <= 1_200
    assert len(value["unresolved"]) <= 12
    assert all(len(item) <= 320 for item in value["unresolved"])


def test_assembly_checks_remain_fixed_across_project_repairs():
    first = {
        "action": "assemble_project",
        "files": [],
        "checks": [
            {"purpose": "unit", "argv": ["python", "test_unit.py"]},
            {"purpose": "e2e", "argv": ["python", "test_e2e.py"]},
        ],
        "run_instructions": "run",
    }
    later = {
        **first,
        "checks": [
            {"purpose": "new demo", "argv": ["python", "demo.py"]},
        ],
    }
    pinned = pin_assembly_checks(first, None)
    assert pin_assembly_checks(later, pinned) == first["checks"]


def test_repairs_get_a_small_bounded_overlay_beyond_initial_task_cap():
    assert revision_capacity(3) == 5
    assert revision_capacity(32) == 32


def test_replan_added_task_inherits_nonempty_assignment_reason():
    current = validate_plan({"tasks": [task("a")]}, {"engineer"})
    merged = merge_revision(
        current,
        {
            "reason": "The integration layout is inconsistent",
            "updates": [
                {
                    "key": "fix_layout",
                    "assignee": "engineer",
                    "description": "Reconcile the project layout",
                    "acceptance": ["All scripts start from the root"],
                    "depends_on": [],
                    "deliverables": ["reconciled source tree"],
                }
            ],
        },
    )
    assert merged["tasks"][-1]["assignment_reason"] == "The integration layout is inconsistent"
    assert merged["tasks"][-1]["max_steps"] == 30


def test_replan_keeps_completed_tasks_when_lead_returns_only_additions():
    current = validate_plan({"tasks": [task("a")]}, {"engineer"})
    merged = merge_revision(
        current,
        {
            "reason": "Fix the integration",
            "tasks": [
                {
                    "key": "fix",
                    "assignee": "engineer",
                    "description": "Repair the layout",
                    "assignment_reason": "Corrective work",
                    "depends_on": ["a"],
                    "acceptance": ["layout is consistent"],
                    "deliverables": ["fixed layout"],
                }
            ],
        },
        completed_ids={"a"},
    )
    assert {row.get("id") or row.get("key") for row in merged["tasks"]} == {
        "a",
        "fix",
    }


def test_integration_update_to_completed_task_becomes_dependent_repair():
    current = validate_plan(
        {"tasks": [task("a"), task("b", "reporter")]},
        {"engineer", "reporter"},
    )
    records = {
        "a": {"status": "success"},
        "b": {"status": "success"},
    }
    merged = merge_revision(
        current,
        {
            "reason": "The final project has a stale published article",
            "updates": [{
                "id": "b",
                "description": "Apply the final fact-check corrections",
                "acceptance": ["All corrected claims are applied"],
            }],
        },
        completed_ids={"a", "b"},
        repair_completed=True,
    )
    original = next(row for row in merged["tasks"] if row["id"] == "b")
    repair = next(
        row for row in merged["tasks"]
        if row.get("key") == "integration-repair-b"
    )
    assert original == current["tasks"][1]
    assert repair["depends_on"] == ["b"]
    assert repair["assignee"] == "reporter"
    assert repair["acceptance"] == ["All corrected claims are applied"]
    assert "Contains useful text" not in repair["acceptance"]
    assert "Contains useful text" in original["acceptance"]
    assert repair["max_steps"] == 30
    validate_revision(
        current,
        merged,
        records,
        {"engineer", "reporter"},
        5,
        set(),
    )


def test_new_repair_task_gets_dependencies_for_cited_artifacts():
    current = validate_plan(
        {"tasks": [task("fact", "reporter")]},
        {"reporter", "editor"},
    )
    records = {
        "fact": {
            "status": "success",
            "artifacts": {"reports/factcheck.md": "verified"},
        }
    }
    merged = merge_revision(
        current,
        {
            "tasks": [{
                "id": "repair",
                "assignee": "editor",
                "description": "Apply the corrections in reports/factcheck.md",
                "assignment_reason": "A targeted repair is needed",
                "acceptance": ["Every correction is applied"],
            }]
        },
        completed_ids={"fact"},
        successful_records=records,
    )
    repair = next(row for row in merged["tasks"] if row["id"] == "repair")
    assert repair["depends_on"] == ["fact"]


def test_completed_task_repair_carries_structured_findings_in_its_scope():
    current = validate_plan(
        {"tasks": [task("article", "reporter")]},
        {"reporter"},
    )
    merged = merge_revision(
        current,
        {
            "reason": "The final review found an uncorrected claim",
            "updates": [{
                "id": "article",
                "description": "Apply the final correction",
                "acceptance": ["The corrected claim is present"],
            }],
        },
        completed_ids={"article"},
        repair_completed=True,
        repair_feedback={
            "detail": "One claim remains",
            "findings": [{
                "id": "C1",
                "artifact": "article.md",
                "required_change": "Replace the stale date",
            }],
        },
    )
    repair = next(
        row for row in merged["tasks"]
        if row.get("key") == "integration-repair-article"
    )
    assert "C1" in repair["description"]
    assert "Replace the stale date" in repair["description"]


def test_failed_task_can_be_split_without_losing_its_acceptance_obligations():
    original = {
        **task("article", "reporter"),
        "description": "Research a news event and write an 800-word report",
        "acceptance": [
            "The report is 800 words and cites three credible sources",
            "All claims are supported and no quotes are fabricated",
        ],
        "deliverables": ["news report"],
        "managed": True,
    }
    current = validate_plan({"tasks": [original]}, {"reporter"})
    split = {
        "reason": "The original task was too large and exhausted its budget",
        "tasks": [
            {
                "key": "research",
                "assignee": "reporter",
                "description": "Find and summarize credible sources",
                "assignment_reason": "Focused research is required before writing",
                "depends_on": [],
                "acceptance": ["At least three credible sources are listed"],
                "deliverables": ["source brief"],
            },
            {
                "key": "write",
                "assignee": "reporter",
                "description": "Write the eight-hundred word news report",
                "assignment_reason": "The sourced brief is ready to turn into prose",
                "depends_on": ["research"],
                "acceptance": [
                    "The report has a headline, lead, body and conclusion",
                ],
                "deliverables": ["news report"],
            },
        ],
    }
    merged = merge_revision(
        current,
        split,
        repair_ids={"article"},
    )
    acceptance = [
        criterion
        for row in merged["tasks"]
        for criterion in row["acceptance"]
    ]
    assert set(original["acceptance"]) <= set(acceptance)
    validate_revision(
        current,
        merged,
        {"article": {"status": "failure"}},
        {"reporter"},
        max_tasks=4,
        seen=set(),
    )


def test_keyed_replan_preserves_semantically_matching_existing_ids():
    current = validate_plan({
        "tasks": [
            {
                **task("article", "reporter"),
                "acceptance": [
                    "The news report cites three credible sources",
                ],
            },
            {
                **task("checks", "fact_checker", ["article"]),
                "acceptance": [
                    "Every factual claim is independently verified",
                ],
            },
        ]
    }, {"reporter", "fact_checker"})
    merged = merge_revision(
        current,
        {
            "reason": "Split research from drafting",
            "tasks": [
                {
                    "key": "research",
                    "assignee": "reporter",
                    "description": "Gather credible sources",
                    "assignment_reason": "Research precedes drafting",
                    "depends_on": [],
                    "acceptance": ["Three credible sources are gathered"],
                },
                {
                    "key": "draft",
                    "assignee": "reporter",
                    "description": "Draft the sourced news report",
                    "assignment_reason": "The evidence brief is ready",
                    "depends_on": ["research"],
                    "acceptance": ["A publication-ready report is produced"],
                },
                {
                    "key": "factcheck",
                    "assignee": "fact_checker",
                    "description": "Independently verify every factual claim",
                    "assignment_reason": "Independent verification is required",
                    "depends_on": ["draft"],
                    "acceptance": ["Each claim has a verification status"],
                },
            ],
        },
        repair_ids={"article"},
    )
    revised = validate_revision(
        current,
        merged,
        {"article": {"status": "failure"}},
        {"reporter", "fact_checker"},
        max_tasks=5,
        seen=set(),
    )
    by_id = {row["id"]: row for row in revised["tasks"]}
    assert "The news report cites three credible sources" in by_id["article"]["acceptance"]
    assert "Every factual claim is independently verified" in by_id["checks"]["acceptance"]


def test_plan_carries_bounded_per_task_budgets():
    row = {
        **task("a"),
        "max_steps": 37,
        "deadline_sec": 600,
        "context": {"room_chars": 9000, "memory_top_k": 6},
    }
    plan = validate_plan({"tasks": [row]}, {"engineer"})
    assert plan["tasks"][0]["max_steps"] == 37
    assert plan["tasks"][0]["deadline_sec"] == 600
    assert plan["tasks"][0]["context"] == {
        "room_chars": 9000,
        "memory_top_k": 6,
    }


def test_step_budget_pool_reuses_unused_task_allocations():
    pool = StepBudgetPool(200)

    first = pool.allocate(60)
    pool.refund(first, used=22)
    second = pool.allocate(80)

    assert first == 60
    assert second == 80
    assert pool.remaining == 98


def test_step_budget_pool_caps_a_task_at_the_remaining_goal_budget():
    pool = StepBudgetPool(50)

    assert pool.allocate(80) == 50
    assert pool.remaining == 0
    assert pool.allocate(60) == 0


def test_step_budget_pool_rejects_refunds_above_the_allocation():
    pool = StepBudgetPool(200)
    allocation = pool.allocate(60)

    with pytest.raises(ValueError):
        pool.refund(allocation, used=61)


def test_goal_budget_reuses_unused_steps_for_three_sequential_tasks(tmp_path):
    plan = {
        "tasks": [
            {**task("first"), "outputs": ["first.md"], "depends_on": []},
            {**task("second"), "outputs": ["second.md"], "depends_on": ["first"]},
            {**task("third"), "outputs": ["third.md"], "depends_on": ["second"]},
        ]
    }
    lead = ScriptedLLM(
        [json.dumps(plan), verdict(), verdict(), verdict(), verdict()]
    )
    seen_budgets = []
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        agent = scenario.agents["engineer"]

        def run(*, task_id, description, verify, **kwargs):
            seen_budgets.append(kwargs["max_steps"])
            payload = json.loads(description)
            for path in payload["output_files"].values():
                agent.workspace.write(path, f"useful text from {task_id}")
            ok, _, detail = verify(agent.workspace)
            return SimpleNamespace(
                outcome="success" if ok else "failure",
                error=None if ok else detail,
                steps_used=10,
            )

        agent.run = run
        result = scenario.run_goal(
            "Complete three sequential tasks",
            parallel=1,
            goal_max_steps=150,
        )

    assert result.outcome == "success"
    assert seen_budgets == [60, 60, 60]
    assert result.budget == {
        "goal_limit": 150,
        "steps_used": 30,
        "remaining": 120,
    }


def test_plan_allows_complex_task_budget_up_to_eighty_steps():
    plan = validate_plan(
        {"tasks": [{**task("a"), "max_steps": 80}]},
        {"engineer"},
    )
    assert plan["tasks"][0]["max_steps"] == 80


@pytest.mark.parametrize(
    "extra",
    [
        {"max_steps": 0},
        {"max_steps": 81},
        {"max_steps": True},
        {"deadline_sec": 0},
        {"deadline_sec": 3601},
        {"deadline_sec": True},
        {"context": {"room_chars": -1}},
        {"context": {"memory_top_k": 9}},
        {"context": {"unknown": 1}},
    ],
)
def test_invalid_task_budgets_are_rejected(extra):
    with pytest.raises(PlanError):
        validate_plan({"tasks": [{**task("a"), **extra}]}, {"engineer"})


@pytest.mark.parametrize("rows", [
    [], [task("a"), task("a")], [task("a", "unknown")],
    [task("a", deps=["missing"])], [task("a", deps=["a"])],
    [task("a", deps=["b"]), task("b", deps=["a"])],
    [{**task("a"), "outputs": ["../escape"]}],
    [{**task("a"), "outputs": ["C:\\escape"]}],
    [{**task("a"), "outputs": ["CON.txt"]}],
    [{**task("a"), "outputs": ["a.md", "A.md"]}],
    [{**task("a"), "outputs": ["a", "a/b"]}],
    [{**task("a"), "acceptance": []}],
])
def test_invalid_plan_rejected(rows):
    with pytest.raises(PlanError):
        validate_plan({"tasks": rows}, {"engineer"})


def test_essential_question_does_not_start_work(tmp_path):
    with build_scenario(tmp_path / "run", lead_llm=ScriptedLLM([
        json.dumps({"questions": ["Which data should I use?"]})])) as scenario:
        with pytest.raises(ClarificationRequired):
            scenario.run_goal("Analyze it")
        assert scenario.team.list_tasks() == []


def fake_workers(scenario, *, barrier=None, fail=None):
    seen = {}
    for name, agent in scenario.agents.items():
        def run(*, task_id, description, verify, _agent=agent, **kwargs):
            payload = json.loads(description)
            seen[task_id] = [_agent.workspace.read(p) for p in payload["input_files"]]
            if barrier is not None and task_id in {"a", "b"}:
                barrier.wait(timeout=5)  # Serial execution fails this test.
            for path in payload["output_files"].values():
                _agent.workspace.write(path, f"useful text from {task_id}")
            ok, _, detail = verify(_agent.workspace)
            return SimpleNamespace(outcome="success" if ok else "failure",
                                   error="worker error" if fail == task_id else (None if ok else detail))
        agent.run = run
    return seen


def verdict(passed=True):
    return json.dumps({"passed": passed, "detail": "Evidence checked"})


def test_parallel_fanin_publishes_only_verified_snapshots(tmp_path):
    plan = {"tasks": [task("a", "researcher"), task("b", "engineer"), task("c", "writer", ["a", "b"])]}
    lead = ScriptedLLM([json.dumps(plan)] + [verdict()] * 4)
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        seen = fake_workers(scenario, barrier=threading.Barrier(2))
        result = scenario.run_goal("Analyze and combine", parallel=2, inputs={"source.txt": "input"})
        assert result.outcome == "success"
        assert seen["c"] == ["input", "useful text from a", "useful text from b"]
        assert all(t.status == "done" for t in scenario.team.list_tasks())
        assert (tmp_path / "run" / "metrics" / "goals").exists()


def test_rejected_task_blocks_dependents(tmp_path):
    lead = ScriptedLLM([json.dumps({"tasks": [task("a"), task("b", "writer", ["a"])]}), verdict(False)])
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        seen = fake_workers(scenario)
        result = scenario.run_goal("Produce a report")
        assert result.outcome == "failure"
        assert result.tasks["a"]["status"] == "failure"
        assert result.tasks["b"]["status"] == "blocked"
        assert "b" not in seen


def test_worker_error_cannot_be_overridden_by_passing_review(tmp_path):
    lead = ScriptedLLM([json.dumps({"tasks": [task("a")]}), verdict()])
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        fake_workers(scenario, fail="a")
        assert scenario.run_goal("Do work").outcome == "failure"


def test_final_review_detects_omitted_goal_requirements(tmp_path):
    lead = ScriptedLLM([json.dumps({"tasks": [task("a")]}), verdict(), verdict(False)])
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        fake_workers(scenario)
        result = scenario.run_goal("Write text and supply missing analysis")
        assert result.tasks["a"]["status"] == "success"
        assert result.outcome == "failure"


def test_plan_repairs_are_bounded_and_do_not_create_tasks(tmp_path):
    with build_scenario(tmp_path / "run", lead_llm=ScriptedLLM(["bad"] * 3)) as scenario:
        with pytest.raises(PlanError, match="3 attempts"):
            scenario.run_goal("Do work")
        assert scenario.team.list_tasks() == []


def test_missing_lead_rejected(tmp_path):
    with build_scenario(tmp_path / "run") as scenario:
        with pytest.raises(PlanError, match="lead_llm"):
            scenario.run_goal("Do work")


def test_real_agent_loop_and_same_owner_serialization(tmp_path):
    from agentevo import RuleLLM
    def respond(messages):
        if messages[-1].content.startswith("Tool "):
            return '{"final":"finished"}'
        payload = json.loads(messages[1].content.split("\n", 1)[1])
        path = next(iter(payload["output_files"].values()))
        return json.dumps({"tool": "write_file", "args": {"path": path, "content": "useful text"}})
    lead = ScriptedLLM([json.dumps({"tasks": [task("a"), task("b")]}), verdict(), verdict(), verdict()])
    with build_scenario(tmp_path / "run", lead_llm=lead,
                        llm_factory=lambda name: RuleLLM(respond)) as scenario:
        result = scenario.run_goal("Write two independent documents", parallel=2)
        assert result.outcome == "success"
        assert len(result.tasks) == 2


def test_same_member_never_reenters(tmp_path):
    lead = ScriptedLLM([json.dumps({"tasks": [task("a"), task("b")]}), verdict(), verdict(), verdict()])
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        fake_workers(scenario)
        original = scenario.agents["engineer"].run
        lock = threading.Lock()
        def guarded(**kwargs):
            assert lock.acquire(blocking=False), "same agent entered concurrently"
            try:
                threading.Event().wait(0.05)
                return original(**kwargs)
            finally:
                lock.release()
        scenario.agents["engineer"].run = guarded
        assert scenario.run_goal("Two tasks", parallel=2).outcome == "success"


def test_repair_then_run_and_invalid_review_fails_closed(tmp_path):
    lead = ScriptedLLM(["invalid", json.dumps({"tasks": [task("a")]}),
                        '{"passed":"true","detail":"not a boolean"}'])
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        fake_workers(scenario)
        result = scenario.run_goal("Do work")
        assert result.outcome == "needs_attention"
        assert len(scenario.team.list_tasks()) == 1


def test_preexisting_output_cannot_satisfy_new_goal(tmp_path):
    lead = ScriptedLLM([json.dumps({"tasks": [task("a")]})])
    with build_scenario(tmp_path / "run", lead_llm=lead,
                        llm_factory=lambda name: ScriptedLLM(['{"final":"done"}'])) as scenario:
        scenario.agents["engineer"].workspace.write("result.md", "old result")
        result = scenario.run_goal("Produce a fresh result")
        assert result.outcome == "failure"
        assert result.tasks["a"]["artifacts"] == {}


def decision(rows=None, action="replan", reason="Correct decomposition based on observed feedback"):
    payload = dict(action=action, reason=reason)
    if rows is not None:
        payload["tasks"] = rows
    return json.dumps(payload)


def test_replan_drains_running_tasks_reuses_success_and_notifies(tmp_path):
    a, b = task("a", "engineer"), task("b", "researcher")
    c = task("c", "writer", ["a", "b"])
    fixed_a = {**a, "description": "Use a corrected method"}
    lead = ScriptedLLM([json.dumps({"tasks": [a, b, c]}), verdict(False), verdict(),
                        decision([fixed_a, b, c]), verdict(), verdict(), verdict()])
    events, executions = [], []
    release_b = threading.Event()
    def event_sink(event):
        events.append(event)
        if event["kind"] == "task_finished" and event["task_id"] == "a":
            release_b.set()
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        seen = fake_workers(scenario)
        for agent in scenario.agents.values():
            original = agent.run
            def wrapped(*, task_id, _run=original, **kwargs):
                executions.append(task_id)
                if task_id == "b":
                    assert release_b.wait(5)
                return _run(task_id=task_id, **kwargs)
            agent.run = wrapped
        result = scenario.run_goal("Parallel work with a correction", parallel=2, on_event=event_sink)
        assert result.outcome == "success"
        assert executions.count("a") == 2
        assert executions.count("b") == executions.count("c") == 1
        assert seen["c"] == ["useful text from a", "useful text from b"]
        changed = next(i for i, e in enumerate(events) if e["kind"] == "plan_changed")
        b_finished = next(i for i, e in enumerate(events) if e["kind"] == "task_finished" and e["task_id"] == "b")
        assert changed > b_finished
        assert events[changed]["changed"] == ["a"]
        from pathlib import Path
        assert (Path(result.directory) / "tasks-v1.json").exists()
        assert (Path(result.directory) / "plan-v2.json").exists()
        saved = [json.loads(line) for line in (Path(result.directory) / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        assert saved == events
        assert any("计划更新为 v2" in m.content for m in scenario.room.transcript())


@pytest.mark.parametrize("change", ["completed", "weaken", "cosmetic", "failed_retry"])
def test_revision_constraints(change):
    current = validate_plan({"tasks": [task("a"), task("b")]}, {"engineer"})
    proposed = json.loads(json.dumps(current))
    records = {}
    if change == "completed":
        records["a"] = {"status": "success"}
        proposed["tasks"][0]["description"] = "different"
    elif change == "weaken":
        proposed["tasks"][0]["acceptance"] = ["anything is acceptable"]
    elif change == "cosmetic":
        proposed["tasks"][0]["assignment_reason"] = "cosmetic explanation"
    else:
        records["a"] = {"status": "failure"}
        proposed["tasks"][1]["description"] = "change unrelated task"
    with pytest.raises(PlanError):
        validate_revision(current, proposed, records, {"engineer"}, 12, {_plan_signature(current)})


def test_final_review_can_add_missing_work_without_rerunning_success(tmp_path):
    a, b = task("a"), task("b", "writer", ["a"])
    lead = ScriptedLLM([json.dumps({"tasks": [a]}), verdict(), verdict(False),
                        decision([a, b]), verdict(), verdict()])
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        seen = fake_workers(scenario)
        result = scenario.run_goal("Include a summary")
        assert result.outcome == "success"
        assert seen["b"] == ["useful text from a"]
        assert len(scenario.team.list_tasks()) == 2


def test_replanning_budget_stops_repeated_failures(tmp_path):
    a = task("a")
    fixed_a = {**a, "description": "different method"}
    lead = ScriptedLLM([json.dumps({"tasks": [a]}), verdict(False),
                        decision([fixed_a]), verdict(False)])
    events = []
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        fake_workers(scenario)
        result = scenario.run_goal("Difficult work", max_replans=1, on_event=events.append)
        assert result.outcome == "failure"
        assert len([e for e in events if e["kind"] == "lead_deciding"]) == 1
        assert any(e["kind"] == "replan_limit" for e in events)
        assert len(lead.calls) == 4


def test_keep_does_not_trigger_more_decisions_for_same_failure(tmp_path):
    lead = ScriptedLLM([json.dumps({"tasks": [task("a"), task("b", "writer", ["a"])]}),
                        verdict(False), decision(action="keep")])
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        fake_workers(scenario)
        result = scenario.run_goal("Do work")
        assert result.tasks["b"]["status"] == "blocked"
        assert len(lead.calls) == 3


def test_stop_requires_user_attention_and_observer_errors_are_isolated(tmp_path):
    lead = ScriptedLLM([json.dumps({"tasks": [task("a"), task("b", "writer", ["a"])]}),
                        verdict(False), json.dumps({"action":"request_human","reason":"Need original data", "question":"Provide original data?", "blocking_reason":"Input missing"})])
    def broken_observer(event):
        raise RuntimeError("UI disconnected")
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        fake_workers(scenario)
        result = scenario.run_goal("Do work", on_event=broken_observer)
        assert result.outcome == "needs_attention"
        assert result.tasks["b"]["status"] == "blocked"


def test_zero_replans_preserves_fixed_graph_behavior(tmp_path):
    lead = ScriptedLLM([json.dumps({"tasks": [task("a")]}), verdict(False)])
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        fake_workers(scenario)
        assert scenario.run_goal("Do work", max_replans=0).outcome == "failure"
        assert len(lead.calls) == 2


def test_invalid_revision_never_mutates_task_board(tmp_path):
    a = task("a")
    invalid = {**a, "assignee": "imaginary_worker"}
    lead = ScriptedLLM([json.dumps({"tasks": [a]}), verdict(False), decision([invalid])])
    events = []
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        fake_workers(scenario)
        result = scenario.run_goal("Do work", on_event=events.append)
        assert result.outcome == "failure"
        assert len(scenario.team.list_tasks()) == 1
        assert not any(e["kind"] == "plan_changed" for e in events)
        assert any(e["kind"] == "replan_rejected" for e in events)


def test_replan_format_error_gets_a_bounded_repair_without_extra_decision(tmp_path):
    a = task("a")
    fixed = {**a, "description": "Use a corrected implementation method"}
    lead = ScriptedLLM([
        json.dumps({"tasks": [a]}),
        verdict(False),
        json.dumps({
            "action": "replan",
            "reason": "I will add a corrective task",
        }),
        json.dumps({
            "action": "replan",
            "reason": "Repair the failed implementation",
            "updates": [fixed],
        }),
        verdict(),
        verdict(),
    ])
    events = []
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        fake_workers(scenario)
        result = scenario.run_goal("Do work", on_event=events.append)
    assert result.outcome == "success"
    assert len([e for e in events if e["kind"] == "lead_deciding"]) == 1
    assert any(e["kind"] == "plan_changed" for e in events)


def test_review_can_request_plan_change_even_when_task_passed(tmp_path):
    a, b = task("a"), task("b", "writer", ["a"])
    lead = ScriptedLLM([json.dumps({"tasks": [a]}),
        json.dumps({"passed": True, "detail": "Missing downstream synthesis", "needs_replan": True}),
        decision([a, b]), verdict(), verdict()])
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        fake_workers(scenario)
        result = scenario.run_goal("Analyze and synthesize")
        assert result.outcome == "success"
        assert result.tasks["b"]["status"] == "success"

@pytest.mark.parametrize('location', ['root', 'canonical'])
def test_output_contract_mirrors_and_hands_off(tmp_path, location):
    lead = ScriptedLLM([json.dumps({'tasks': [task('a'), task('b', 'writer', ['a'])]})] + [verdict()] * 3)
    with build_scenario(tmp_path / 'run', lead_llm=lead) as scenario:
        seen = fake_workers(scenario)
        agent = scenario.agents['engineer']
        def run(*, description, verify, **kwargs):
            payload = json.loads(description)
            canonical = payload['output_files']['result.md']
            agent.workspace.write('result.md' if location == 'root' else canonical, 'fresh evidence')
            ok, _, detail = verify(agent.workspace)
            assert agent.workspace.read(canonical) == agent.workspace.read('result.md') == 'fresh evidence'
            return SimpleNamespace(outcome='success' if ok else 'failure', error=None if ok else detail)
        agent.run = run
        result = scenario.run_goal('Produce and combine', max_replans=0)
        assert result.outcome == 'success'
        assert seen['b'] == ['fresh evidence']


def test_stale_root_backup_is_not_a_new_deliverable(tmp_path):
    lead = ScriptedLLM([json.dumps({'tasks': [task('a')]})])
    with build_scenario(tmp_path / 'run', lead_llm=lead) as scenario:
        agent = scenario.agents['engineer']
        agent.workspace.write('result.md', 'old success')
        def run(*, verify, **kwargs):
            ok, _, detail = verify(agent.workspace)
            return SimpleNamespace(outcome='success' if ok else 'failure', error=None if ok else detail)
        agent.run = run
        result = scenario.run_goal('New task', max_replans=0)
        assert result.outcome == 'failure'
        assert 'missing artifact' in result.tasks['a']['review']['detail']


def test_canonical_wins_when_root_backup_disagrees(tmp_path):
    from agentevo.goals import _collect_outputs, _artifact_stamp
    from agentevo.workspace import Workspace
    ws = Workspace('test', tmp_path)
    ws.write('result.md', 'old')
    before = {'result.md': _artifact_stamp(ws, 'result.md')}
    ws.write('result.md', 'wrong')
    ws.write('goal_runs/new/outputs/result.md', 'canonical')
    _collect_outputs(ws, {'result.md': 'goal_runs/new/outputs/result.md'}, before)
    assert ws.read('result.md') == 'canonical'


def test_review_format_retries_without_rerunning_worker(tmp_path):
    model = ScriptedLLM([json.dumps({'tasks':[task('a')]}), '{"passed":"true"}', verdict(), verdict()])
    with build_scenario(tmp_path/'run', lead_llm=model) as scenario:
        seen = fake_workers(scenario)
        result = scenario.run_goal('work', max_replans=0)
        assert result.outcome == 'success'
        assert list(seen) == ['a']


def test_partial_revision_preserves_original_requirements():
    from agentevo.goals import merge_revision
    original = {'tasks':[task('a')]}
    merged = merge_revision(original, {'updates':[{'id':'a','description':'Deliver test script',
        'outputs':['test.py'], 'acceptance':['Tests are reproducible']}]})
    row = merged['tasks'][0]
    assert row['acceptance'] == ['Contains useful text','Tests are reproducible']
    assert row['outputs'] == ['result.md','test.py']
    validate_revision(original, merged, {'a':{'status':'failure'}}, {'engineer'}, 5, {_plan_signature(original)})


def test_supplement_manifest_handoff_and_execution_review(tmp_path):
    model = ScriptedLLM([json.dumps({'tasks':[task('a'), task('b','writer',['a'])]})]+[verdict()]*3)
    with build_scenario(tmp_path/'run', lead_llm=model) as scenario:
        seen = fake_workers(scenario)
        agent = scenario.agents['engineer']
        def run(*, description, verify, **kwargs):
            payload=json.loads(description)
            root=payload['output_files']['result.md'].rsplit('/',1)[0]
            agent.workspace.write(root+'/result.md','done')
            agent.workspace.write(root+'/test.py','assert True')
            agent.workspace.write(payload['submission_manifest'],json.dumps(['test.py']))
            verify.execution_evidence=[{'tool':'run_command','ok':True,'args':{'argv':['python',root+'/test.py']},'output':'[docker] exit=0'}]
            ok,_,detail=verify(agent.workspace)
            return SimpleNamespace(outcome='success' if ok else 'failure',error=None if ok else detail)
        agent.run=run
        result=scenario.run_goal('work',max_replans=0)
        assert result.outcome=='success'
        assert result.tasks['a']['artifacts']['test.py']=='assert True'
        assert 'assert True' in seen['b']
        assert result.tasks['a']['execution'][0]['ok'] is True


def test_managed_review_uses_dependency_ledger_not_replayed_transcripts(tmp_path):
    plan = {
        "tasks": [
            {**task("research", "researcher"), "managed": True},
            {**task("report", "writer", ["research"]), "managed": True},
        ]
    }

    class PackagingLLM(ScriptedLLM):
        def complete(self, messages):
            if "assemble_project" in messages[0].content:
                catalog = json.loads(messages[-1].content)["catalog"]
                return json.dumps({
                    "action": "assemble_project",
                    "files": [{
                        "artifact_id": catalog[-1]["id"],
                        "destination": "report.md",
                    }],
                    "checks": [],
                    "run_instructions": "Read report.md",
                })
            return super().complete(messages)

    lead = PackagingLLM(
        [json.dumps(plan)]
        + [verdict()] * 4
    )
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        for name, agent in scenario.agents.items():
            def run(*, description, verify, _agent=agent, _name=name, **kwargs):
                _agent.submit_artifact(
                    title=f"{_name} deliverable",
                    content=f"{_name} verified result",
                )
                ok, _, detail = verify(_agent.workspace)
                return SimpleNamespace(
                    outcome="success" if ok else "failure",
                    error=None if ok else detail,
                )

            agent.run = run
        result = scenario.run_goal("Produce a combined report")

    assert result.outcome == "success"
    review_payloads = [
        json.loads(call[-1].content)
        for call in lead.calls
        if "Review artifacts and host-recorded execution evidence" in call[0].content
    ]
    dependency_review = next(
        payload["evidence"]["structure"]
        for payload in review_payloads
        if isinstance(payload["requirement"], dict)
        and payload["requirement"].get("task", "").startswith("Write useful text")
        and payload["evidence"]["structure"].get("dependency_results")
    )
    assert dependency_review["dependency_results"]["research"]["status"] == "success"
    assert "dependency_execution" not in dependency_review


def test_final_review_uses_task_ledger_for_managed_work(tmp_path):
    plan = {
        "tasks": [
            {**task("implementation", "engineer"), "managed": True},
        ]
    }

    class PackagingLLM(ScriptedLLM):
        def complete(self, messages):
            if "assemble_project" in messages[0].content:
                catalog = json.loads(messages[-1].content)["catalog"]
                return json.dumps({
                    "action": "assemble_project",
                    "files": [{
                        "artifact_id": catalog[-1]["id"],
                        "destination": "result.md",
                    }],
                    "checks": [],
                    "run_instructions": "Read result.md",
                })
            return super().complete(messages)

    lead = PackagingLLM(
        [json.dumps(plan), verdict(), verdict()]
    )
    with build_scenario(tmp_path / "run", lead_llm=lead) as scenario:
        agent = scenario.agents["engineer"]

        def run(*, verify, **kwargs):
            agent.submit_artifact(
                title="Implementation",
                content="large verified implementation",
            )
            ok, _, detail = verify(agent.workspace)
            return SimpleNamespace(
                outcome="success" if ok else "failure",
                error=None if ok else detail,
            )

        agent.run = run
        result = scenario.run_goal("Deliver the implementation")

    assert result.outcome == "success"
    final_payload = next(
        json.loads(call[-1].content)
        for call in lead.calls
        if "Review artifacts and host-recorded execution evidence" in call[0].content
        and isinstance(json.loads(call[-1].content)["requirement"], str)
    )
    structure = final_payload["evidence"]["structure"]
    assert structure["task_results"]["implementation"]["review"]["passed"] is True
    assert "outputs" not in structure
    assert structure["assembled_project"]["passed"] is True


def test_stop_cannot_mean_success(tmp_path):
    model=ScriptedLLM([json.dumps({'tasks':[task('a')]}),verdict(False),
        json.dumps({'action':'stop','reason':'Everything is complete'})])
    events=[]
    with build_scenario(tmp_path/'run',lead_llm=model) as scenario:
        fake_workers(scenario)
        result=scenario.run_goal('work',on_event=events.append)
        assert result.outcome=='failure'
        assert any(e['kind']=='replan_rejected' for e in events)

@pytest.mark.parametrize('entry', ['../inputs/private.txt', '/etc/passwd', 'missing.py'])
def test_supplement_cannot_escape_or_reference_missing_files(tmp_path, entry):
    model=ScriptedLLM([json.dumps({'tasks':[task('a')]})])
    with build_scenario(tmp_path/'run',lead_llm=model) as scenario:
        agent=scenario.agents['engineer']
        def run(*,description,verify,**kwargs):
            payload=json.loads(description)
            agent.workspace.write(payload['output_files']['result.md'],'text')
            agent.workspace.write(payload['submission_manifest'],json.dumps([entry]))
            verify(agent.workspace)
        agent.run=run
        result=scenario.run_goal('work',max_replans=0)
        assert result.outcome=='failure'
        assert result.tasks['a']['artifacts']=={}


def test_upstream_submission_uses_verified_snapshot(tmp_path):
    from agentevo.goals import collect_submission
    from agentevo.workspace import Workspace
    ws=Workspace('writer',tmp_path)
    ws.write('task/inputs/a/code.py','tampered input copy')
    evidence={'report.md':'report'}
    provenance=collect_submission(ws,'task',[{'task':'a','artifact':'code.py','as':'package/code.py'}],{'a':{'code.py':'verified original'}},evidence)
    assert ws.read('task/outputs/package/code.py')=='verified original'
    assert evidence['package/code.py']=='verified original'
    assert provenance['package/code.py']=={'task':'a','artifact':'code.py'}


def test_legacy_manifest_resolves_unique_upstream(tmp_path):
    from agentevo.goals import collect_submission
    from agentevo.workspace import Workspace
    ws=Workspace('writer',tmp_path)
    evidence={}
    collect_submission(ws,'task',['rules.md'],{'a':{'rules.md':'rules'}},evidence)
    assert evidence=={'rules.md':'rules'}


@pytest.mark.parametrize('manifest,deps',[
    ([{'task':'unrelated','artifact':'a.py'}],{'a':{'a.py':'x'}}),
    (['a.py'],{'a':{'a.py':'x'},'b':{'a.py':'y'}}),
    ([{'task':'a','artifact':'a.py','as':'../escape.py'}],{'a':{'a.py':'x'}}),
    ([{'task':'a','artifact':'a.py','as':'report.md'}],{'a':{'a.py':'x'}}),
])
def test_upstream_reference_rejects_ambiguity_and_collisions(tmp_path,manifest,deps):
    from agentevo.goals import collect_submission
    from agentevo.workspace import Workspace
    with pytest.raises(PlanError):
        collect_submission(Workspace('writer',tmp_path),'task',manifest,deps,{'report.md':'new report'})


def test_instruction_is_not_an_artifact_name():
    with pytest.raises(PlanError,match='instructions in description'):
        validate_plan({'tasks':[{**task('a'),'outputs':['report.md 已存在，无需重写内容，仅需补齐清单文件并重写 submission.json。']}]},{'engineer'})
