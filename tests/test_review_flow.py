"""Regressions for review handoff, repair scheduling and project layout."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from agentevo import ScriptedLLM, build_scenario
from agentevo.artifacts import ArtifactSession
from agentevo.goal_plan import PlanError, validate_plan
from agentevo.project import assemble, stage_review_project
from agentevo.review_flow import ReviewState, checked_findings
from agentevo.tools import RunCommandTool, ToolContext
from agentevo.workspace import Workspace
from tests.test_project import LocalRunner, inputs


def task(key, owner, **edges):
    return dict(key=key, assignee=owner, description=key, acceptance=[key],
                assignment_reason="Relevant background", **edges)


def test_reviews_bind_future_tasks_and_sources_but_leave_siblings_private():
    rows = [task("check", "qa", review_of=["article"]), task("other", "dev"),
            task("source", "dev"), task("article", "dev", depends_on=["source"])]
    plan = validate_plan({"tasks": rows}, {"qa", "dev"})
    assert plan["tasks"][-1]["depends_on"] == ["task_004", "task_003"]
    with pytest.raises(PlanError, match="cycle"):
        validate_plan({"tasks": [task("a", "qa", review_of=["b"]),
                                 task("b", "dev", depends_on=["a"])]}, {"qa", "dev"})
    with pytest.raises(ValueError, match="reviewed artifact"):
        checked_findings([{"artifact_id": "outside", "correction": "change it"}], {})


@pytest.mark.parametrize("decision", ["repair", "keep"])
def test_blocking_audit_prevents_delivery_until_corrected_version_is_rechecked(tmp_path, decision):
    original = {}
    seen = []
    initial = {"tasks": [task("source", "researcher"), task("draft", "writer", depends_on=["source"]),
                         task("audit", "engineer", review_of=["draft"])]}

    class Lead(ScriptedLLM):
        def complete(self, messages):
            system = messages[0].content
            payload = json.loads(messages[-1].content)
            if "You now supervise execution feedback" in system:
                assert payload["feedback"][0]["review"]["blocking_findings"][0]["artifact_id"] == original["id"]
                if decision == "keep":
                    return json.dumps({"action": "keep", "reason": "no change"})
                return json.dumps({"action": "replan", "reason": "apply review",
                                   "updates": [task("recheck", "engineer", review_of=["fix"]),
                                               task("fix", "writer", corrects="task_003")]})
            if "assemble_project" in system:
                catalog = payload["catalog"]
                assert original["id"] not in {a["id"] for a in catalog}
                fixed = next(a for a in catalog if a.get("replaces") == original["id"])
                return json.dumps({"action": "assemble_project", "checks": [], "run_instructions": "Read article.md",
                                   "files": [{"artifact_id": fixed["id"], "destination": "article.md"}]})
            if "Review artifacts and host" in system:
                # A Lead that overlooks the worker's structured objection cannot clear it.
                result = {"passed": True, "detail": "Task complete"}
                if "Also return blocking_findings" in system:
                    result["blocking_findings"] = []
                return json.dumps(result)
            return json.dumps(initial)

    with build_scenario(tmp_path / "scenario", lead_llm=Lead([])) as scenario:
        for agent in scenario.agents.values():
            def run(*, description, verify, _agent=agent, **kwargs):
                request = json.loads(description)
                name = request["task"]
                seen.append(name)
                submit = _agent.submit_artifact
                if name == "source":
                    submit(title="source", target="source.md", content="measured 7")
                elif name == "draft":
                    original.update(submit(title="article", target="article.md", content="measured 9"))
                elif name == "audit":
                    root = request["review_project"]["root"]
                    assert _agent.workspace.read(f"{root}/source.md") == "measured 7"
                    assert _agent.workspace.read(f"{root}/article.md") == "measured 9"
                    submit(title="audit", content="incorrect figure", blocking_findings=[
                        {"artifact_id": original["id"], "correction": "Use 7"}])
                elif name == "fix":
                    assert request["reported_corrections"][0]["correction"] == "Use 7"
                    submit(title="article", target="article.md", content="measured 7", replaces=original["id"])
                else:
                    assert name == "recheck"
                    root = request["review_project"]["root"]
                    assert _agent.workspace.read(f"{root}/article.md") == "measured 7"
                    submit(title="audit", content="corrected figure verified", blocking_findings=[])
                ok, _, detail = verify(_agent.workspace)
                return SimpleNamespace(error=None if ok else detail)
            agent.run = run
        result = scenario.run_goal("Independently check the article", max_replans=1)
    output = Path(result.directory) / "output/project/article.md"
    if decision == "keep":
        assert result.outcome == "failure" and not output.exists()
        assert result.review["blocking_findings"]["task_003"]
        assert seen == ["source", "draft", "audit"]
    else:
        assert result.outcome == "success"
        assert output.read_text() == "measured 7"
        assert seen == ["source", "draft", "audit", "fix", "recheck"]


def test_review_and_final_integration_use_same_project_paths(tmp_path):
    proposal, catalog = inputs()
    workspace = Workspace("reviewer", tmp_path / "reviewer")
    for selection in proposal["files"]:
        entry = catalog[selection["artifact_id"]]
        entry["project_path"] = selection["destination"]
    preview = stage_review_project(workspace, "attempt", catalog)
    command = proposal["checks"][0]["argv"]
    ctx = ToolContext("reviewer", workspace, LocalRunner())
    assert RunCommandTool().run({"cwd": preview["root"], "argv": command}, ctx).ok
    result, _ = assemble(tmp_path, proposal, catalog, LocalRunner)
    assert result["passed"]
    proposal["files"][1]["destination"] = "qa/check.py"
    with pytest.raises(ValueError, match="registered project path"):
        assemble(tmp_path, proposal, catalog, LocalRunner)


def test_correcting_one_report_does_not_clear_another_about_the_same_version():
    plan = {"tasks": [
        {"id": "draft"}, {"id": "accuracy", "review_of": ["draft"]},
        {"id": "privacy", "review_of": ["draft"]}, {"id": "fix", "corrects": "accuracy"},
        {"id": "recheck", "review_of": ["fix"]},
    ]}
    records = {
        "draft": {"registered_artifacts": [{"id": "old"}]},
        "accuracy": {"review": {"blocking_findings": [{"artifact_id": "old", "correction": "Fix date"}]}},
        "privacy": {"review": {"blocking_findings": [{"artifact_id": "old", "correction": "Remove name"}]}},
        "fix": {"registered_artifacts": [{"id": "new", "replaces": "old"}]},
        "recheck": {"review": {"blocking_findings": []}},
    }
    state = ReviewState(plan, {key: dict(status="success", **rec) for key, rec in records.items()})
    assert set(state.open) == {"privacy"}


def test_artifact_registered_from_preview_keeps_tested_path(tmp_path):
    ws = Workspace("qa", tmp_path / "ws")
    path = "attempt/project/checks/accept.py"
    ws.write(path, "print('ok')")
    registry = ArtifactSession(tmp_path / "registry", ws, "audit", "qa", 1, {},
                               review_subjects={}, review_project="attempt/project")
    with pytest.raises(ValueError, match="tested project path"):
        registry.submit("test", path=path, target="accept.py")
    result = registry.submit("test", path=path)
    assert result["project_path"] == result["filename"] == "checks/accept.py"
