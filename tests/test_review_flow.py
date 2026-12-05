"""Regressions for review handoff, repair scheduling and project layout."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from agentevo import ScriptedLLM, build_scenario
from agentevo.artifacts import ArtifactSession
from agentevo.goal_plan import PlanError, validate_plan
from agentevo.project import assemble, stage_review_project
from agentevo.review_flow import ReviewState, checked_findings, review_verdict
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


@pytest.mark.parametrize("rounds", [1, 2, 3])
def test_blocking_audit_prevents_delivery_until_corrected_version_is_rechecked(tmp_path, rounds):
    original = {}
    seen = []
    initial = {"tasks": [task("source", "researcher"), task("draft", "writer", depends_on=["source"]),
                         task("audit", "engineer", review_of=["draft"])]}

    class Lead(ScriptedLLM):
        def complete(self, messages):
            system = messages[0].content
            payload = json.loads(messages[-1].content)
            if "You now supervise execution feedback" in system:
                assert rounds == 3 and seen.count("fix") == 2
                assert payload["replan_budget"] == {"used": 3, "limit": 4}
                return json.dumps({"action": "keep", "reason": "Outstanding finding requires correction"})
            if "assemble_project" in system:
                catalog = payload["catalog"]
                assert original["id"] not in {a["id"] for a in catalog}
                assert sum(a["filename"] == "audit.md" for a in catalog) == 1
                fixed = next(a for a in catalog if a.get("replaces"))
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
                if "previous" in original and "review_subjects" in request:
                    name = "recheck"
                elif request.get("reported_corrections"):
                    name = "fix"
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
                    submit(title="audit", target="audit.md", content="incorrect figure", blocking_findings=[
                        {"artifact_id": original["id"], "correction": "Use 7"}])
                elif name == "fix":
                    target = request["reported_corrections"][0]["artifact_id"]
                    change = seen.count("fix")
                    original["previous"] = submit(title="article", target="article.md",
                        content=f"measured 7 revision {change}", replaces=target)["id"]
                else:
                    assert name == "recheck"
                    root = request["review_project"]["root"]
                    assert _agent.workspace.read(f"{root}/article.md").startswith("measured 7")
                    findings = [{"artifact_id": original["previous"], "correction": "Clarify the units"}]
                    submit(title="audit", target="audit.md", content="independent evidence", blocking_findings=(
                        findings if seen.count("fix") < rounds else []))
                ok, _, detail = verify(_agent.workspace)
                return SimpleNamespace(error=None if ok else detail)
            agent.run = run
        events = []
        result = scenario.run_goal("Independently check the article", max_tasks=3, on_event=events.append)
    assert events[-1]["replan_budget"]["used"] == rounds
    output = Path(result.directory) / "output/project/article.md"
    if rounds > 2:
        assert result.outcome == "failure" and not output.exists()
        assert result.review["blocking_findings"]
        assert seen.count("fix") == seen.count("recheck") == 2
        return
    assert result.outcome == "success"
    assert output.read_text() == f"measured 7 revision {rounds}"
    assert seen == ["source", "draft", "audit"] + ["fix", "recheck"] * rounds
    assert len(result.tasks) == 3 + 2 * rounds
    latest = result.tasks[f"task_{2 + 2 * rounds:03d}"]["task_version"]
    assert latest == {"task_id": "task_002", "version": 1 + rounds}


def test_rejected_audit_returns_feedback_to_reviewer(tmp_path):
    plan = {"tasks": [task("brief", "writer"), task("audit", "engineer", review_of=["brief"])]}
    correction = "Actually verify eight claims before marking the report complete."
    calls = []
    events = []

    class Lead(ScriptedLLM):
        def complete(self, messages):
            system = messages[0].content
            payload = json.loads(messages[-1].content)
            if "You now supervise execution feedback" in system:
                feedback = payload["feedback"][0]["review"]
                assert feedback["task_feedback"] == [correction]
                assert "blocking_findings" not in feedback
                return json.dumps({"action": "replan", "reason": correction, "updates": [
                    {"id": "task_002", "description": "Recheck eight source claims for the audit"}]})
            if "assemble_project" in system:
                brief = next(a for a in payload["catalog"] if a["title"] == "brief")
                return json.dumps({"action": "assemble_project", "checks": [], "run_instructions": "Read brief.md",
                                   "files": [{"artifact_id": brief["id"], "destination": "brief.md"}]})
            if "Review artifacts and host" in system:
                reply = {"passed": True, "detail": "Meets criteria"}
                if "review_subjects" in (payload.get("requirement") or {}):
                    reply["blocking_findings"] = []
                    if calls.count("task_002") == 1:
                        reply.update(passed=False, detail="Only two claims were verified",
                                     blocking_findings=[{"artifact_id": "mistyped-report-id", "correction": correction}])
                return json.dumps(reply)
            return json.dumps(plan)

    with build_scenario(tmp_path / "scenario", lead_llm=Lead([])) as scenario:
        for agent in scenario.agents.values():
            def run(*, task_id, description, verify, _agent=agent, **kwargs):
                calls.append(task_id)
                if calls.count("task_002") == 2:
                    assert json.loads(description)["previous_review"]["task_feedback"] == [correction]
                title = "brief" if task_id == "task_001" else "audit"
                _agent.submit_artifact(title=title, target=f"{title}.md", content=title)
                ok, _, detail = verify(_agent.workspace)
                return SimpleNamespace(error=None if ok else detail)
            agent.run = run
        result = scenario.run_goal("Write and audit a brief", max_replans=1, on_event=events.append)
    assert result.outcome == "success"
    assert calls == ["task_001", "task_002", "task_002"]
    assert not {"changes_requested", "needs_attention"} & {e["kind"] for e in events}


def test_accepted_audit_needs_valid_upstream_targets():
    reply = {"passed": True, "detail": "Audit completed",
             "blocking_findings": [{"artifact_id": "report", "correction": "Repeat the missing check"}]}
    verdict = review_verdict(reply, subjects={"brief": "brief.md"}, submissions=[{"id": "report"}])
    assert verdict["status"] == "failed" and verdict["task_feedback"] == ["Repeat the missing check"]
    with pytest.raises(ValueError, match="Unknown reviewed artifact"):
        review_verdict(reply, subjects={"brief": "brief.md"})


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


@pytest.mark.parametrize("recover", [True, False])
def test_placeholder_retries_the_review_with_original_evidence(tmp_path, recover):
    from tests.test_goals import fake_workers, task as legacy_task, verdict
    placeholder = json.dumps({"passed": False, "detail": "placeholder"})
    replies = [placeholder, verdict(), verdict()] if recover else [placeholder] * 3
    lead = ScriptedLLM([json.dumps({"tasks": [legacy_task("a")]}), *replies])
    events = []
    with build_scenario(tmp_path, lead_llm=lead) as scenario:
        fake_workers(scenario)
        result = scenario.run_goal("Write useful text", on_event=events.append)
    assert result.outcome == ("success" if recover else "needs_attention")
    assert sum(e["kind"] == "task_started" for e in events) == 1
    assert events[-1]["replan_decisions"] == 0
    assert lead.calls[1][1] == lead.calls[2][1]


@pytest.mark.parametrize("recover", [True, False])
def test_worker_disconnect_keeps_submitted_snapshot(tmp_path, monkeypatch, recover):
    import httpx
    from agentevo import HKGAILLM
    from agentevo import model_transport

    replies = []
    def post(url, *, json, **kwargs):
        replies.append(json)
        if len(replies) == 1:
            name, args = "submit_artifact", {"title": "brief", "content": "verified text"}
        elif len(replies) == 2 or not recover:
            raise httpx.ReadError("connection lost")
        else:
            name, args = "finish_task", {"summary": "Brief submitted"}
        from json import dumps
        message = {"tool_calls": [{"type": "function", "function": {"name": name, "arguments": dumps(args)}}]}
        return httpx.Response(200, request=httpx.Request("POST", url), json={"choices": [{"message": message}]})
    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(model_transport.time, "sleep", lambda seconds: None)

    class Lead(ScriptedLLM):
        def complete(self, messages):
            payload = json.loads(messages[-1].content)
            if "catalog" in payload:
                return json.dumps({"action": "assemble_project", "checks": [], "run_instructions": "Read brief.md",
                    "files": [{"artifact_id": payload["catalog"][0]["id"], "destination": "brief.md"}]})
            if "requirement" in payload:
                return json.dumps({"passed": True, "detail": "The submitted brief contains the requested text"})
            return json.dumps({"tasks": [task("brief", "writer")]})

    events = []
    with build_scenario(tmp_path, lead_llm=Lead([]),
                        llm_factory=lambda _: HKGAILLM(api_key="test-key", max_retries=1)) as scenario:
        result = scenario.run_goal("Write a brief", on_event=events.append)
    assert result.outcome == ("success" if recover else "needs_attention")
    assert len(replies) == 3 and replies[1] == replies[2]
    assert events[-1]["replan_decisions"] == 0
    registry = Path(result.directory) / "registry"
    entries = (registry / "registry.jsonl").read_text().splitlines()
    assert len(entries) == 1
    assert (registry / json.loads(entries[0])["snapshot"]).read_text() == "verified text"
