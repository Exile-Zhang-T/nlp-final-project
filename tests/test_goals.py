import json
import threading
from types import SimpleNamespace

import pytest

from agentevo import ScriptedLLM, build_scenario
from agentevo.goals import ClarificationRequired, PlanError, validate_plan


def task(ident, owner="engineer", deps=()):
    return dict(id=ident, assignee=owner, description="Write useful text",
                assignment_reason="Relevant experience", depends_on=list(deps),
                outputs=["result.md"], acceptance=["Contains useful text"])


def test_plan_topological_order_and_semantic_assignment():
    plan = validate_plan({"tasks": [task("b", deps=["a"]), task("a")]}, {"engineer"})
    assert [r["id"] for r in plan["tasks"]] == ["a", "b"]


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
        assert result.outcome == "failure"
        assert len(scenario.team.list_tasks()) == 1


def test_preexisting_output_cannot_satisfy_new_goal(tmp_path):
    lead = ScriptedLLM([json.dumps({"tasks": [task("a")]})])
    with build_scenario(tmp_path / "run", lead_llm=lead,
                        llm_factory=lambda name: ScriptedLLM(['{"final":"done"}'])) as scenario:
        scenario.agents["engineer"].workspace.write("result.md", "old result")
        result = scenario.run_goal("Produce a fresh result")
        assert result.outcome == "failure"
        assert result.tasks["a"]["artifacts"] == {}
