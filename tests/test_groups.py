import json
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace
import pytest
from agentevo.groups import GroupService
from agentevo.llm import Message, RolePrefixedLLM, ScriptedLLM
from agentevo.scenario import Scenario


def test_parallel_same_identity_isolates_sessions(tmp_path,monkeypatch):
    barrier=Barrier(2); sessions=[]; factories=[]
    def factory(gid,aid):
        model=ScriptedLLM([]); factories.append((gid,aid,model));return model
    def run(scenario,goal,**kwargs):
        agent=scenario.agents['engineer'];sessions.append(agent)
        agent.workspace.write('secret.txt',goal)
        scenario.room.post('human',goal)
        barrier.wait(timeout=10)
        assert agent.workspace.read('secret.txt')==goal
        assert goal in str(scenario.room.history())
        kwargs['on_event']({'kind':'checked','message':goal})
        return SimpleNamespace(outcome='success',directory=str(scenario.base_dir))
    monkeypatch.setattr(Scenario,'run_goal',run)
    with GroupService(tmp_path,model_factory=factory) as service:
        a=service.create_group(members=['engineer'])
        service.publish_task(a['id'], 'alpha-secret')
        b=service.create_group(members=['engineer'])
        service.publish_task(b['id'], 'beta-secret')
        fa=service.start(a['id']);fb=service.start(b['id'])
        assert fa.result(timeout=20).outcome==fb.result(timeout=20).outcome=='success'
        assert sessions[0] is not sessions[1]
        assert sessions[0].memory is not sessions[1].memory
        assert sessions[0].llm is not sessions[1].llm
        assert sessions[0].sandbox is not sessions[1].sandbox
        assert all('beta-secret' not in json.dumps(e) for e in service.events(a['id']))
        with pytest.raises(ValueError):service.start(a['id'])
    with GroupService(tmp_path,model_factory=factory) as reopened:
        assert len(reopened.list_groups())==2
        assert len(reopened.list_agents())==5
        assert reopened.get_group(a['id'])['state']=='success'


def test_group_defaults_use_flash_with_role_specific_thinking(
    tmp_path, monkeypatch
):
    seen = []

    class FakeDeepSeek:
        def __init__(self, **kwargs):
            seen.append(kwargs)

    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.delenv("DEEPSEEK_MODEL", raising=False)
    monkeypatch.delenv("DEEPSEEK_LEAD_MODEL", raising=False)
    monkeypatch.setattr("agentevo.llm.DeepSeekLLM", FakeDeepSeek)
    with GroupService(tmp_path) as service:
        service.model_factory("group", "lead")
        service.model_factory("group", "engineer")
    assert seen == [
        {
            "model": "deepseek-flash",
            "thinking_enabled": True,
            "reasoning_effort": "max",
        },
        {
            "model": "deepseek-flash",
            "thinking_enabled": False,
            "reasoning_effort": "",
        },
    ]


def test_seeded_mid_test_roles_can_be_selected_for_a_page_group(tmp_path):
    roles = {
        "dev": "You are the technical lead of a software team.",
        "qa": "You are the test engineer.",
        "release": "You are the release manager.",
    }
    with GroupService(
        tmp_path,
        model_factory=lambda *_: ScriptedLLM([]),
    ) as service:
        service.seed_test_roles(roles)
        group = service.create_group(
            title="Mid_Test scenario 1",
            members=["qa", "release"],
        )
        assert group["lead"]["persona"] == roles["dev"]
        assert [member["id"] for member in group["members"]] == ["qa", "release"]
        assert group["members"][0]["persona"] == roles["qa"]
        assert group["members"][1]["persona"] == roles["release"]


def test_page_group_uses_seeded_mid_test_role_for_lead(
    tmp_path, monkeypatch
):
    import agentevo.groups as groups_module

    seen = {}
    models = {}
    real_build = groups_module.build_scenario

    def model_factory(group_id, agent_id):
        model = ScriptedLLM(["done"])
        models[agent_id] = model
        return model

    def capture_build(*args, **kwargs):
        seen["lead_llm"] = kwargs["lead_llm"]
        return real_build(*args, **kwargs)

    def run(scenario, goal, **kwargs):
        seen["run_kwargs"] = kwargs
        return SimpleNamespace(outcome="success", directory=str(scenario.base_dir))

    monkeypatch.setattr(groups_module, "build_scenario", capture_build)
    monkeypatch.setattr(Scenario, "run_goal", run)
    with GroupService(tmp_path, model_factory=model_factory) as service:
        service.seed_test_roles(
            {
                "chief_editor": "You are the editor-in-chief.",
                "reporter": "You are the reporter.",
            }
        )
        group = service.create_group(members=["reporter"])
        service.publish_task(group["id"], "Write a news report")
        service.start(group["id"]).result(timeout=20)
        assert isinstance(seen["lead_llm"], RolePrefixedLLM)
        seen["lead_llm"].complete([Message("user", "Plan the task")])

    assert models["lead"].calls[0][0].role == "system"
    assert models["lead"].calls[0][0].content == (
        "You are the editor-in-chief."
    )
    assert seen["run_kwargs"]["goal_max_steps"] == 200


def test_group_defaults_use_host_deepseek_research(
    tmp_path, monkeypatch
):
    from agentevo.deepseek_research import (
        DeepSeekFetchBackend,
        DeepSeekSearchBackend,
    )

    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    with GroupService(tmp_path / "default") as service:
        assert isinstance(service.search, DeepSeekSearchBackend)
        assert isinstance(service.fetch, DeepSeekFetchBackend)
    with GroupService(
        tmp_path / "custom",
        model_factory=lambda *_: ScriptedLLM([]),
    ) as service:
        assert service.search is None
        assert service.fetch is None


def test_initial_members_and_invitation(tmp_path, monkeypatch):
    from agentevo.capabilities import apply_change
    def run(scenario, goal, **kwargs):
        assert set(scenario.agents) == {"writer", "researcher"}
        change = dict(action="invite", agent="engineer", friend_id="engineer", reason="Implement the tool")
        apply_change(scenario, change)
        assert scenario.room.has("engineer")
        assert "code_writing" in scenario.team.get_member("engineer").skills
        assert "Stable identity" in scenario.agents["engineer"].system_note
        assert not scenario.available_friends()
        return SimpleNamespace(outcome="success", directory=str(scenario.base_dir))
    monkeypatch.setattr(Scenario, "run_goal", run)
    with GroupService(tmp_path,model_factory=lambda *_:ScriptedLLM([])) as s:
        for choices in [None, []]:
            assert [p["id"] for p in s.create_group(members=choices)["members"]] == ["engineer","writer","researcher"]
        group = s.create_group(members=["writer","researcher"])
        s.publish_task(group["id"], "Build a tool")
        s.start(group["id"]).result(timeout=10)
        assert [p["id"] for p in s.get_group(group["id"])["members"]] == ["writer","researcher","engineer"]
        assert s.questions(group["id"]) == []
        for bad in [["unknown"],["lead"],["engineer","engineer"]]:
            with pytest.raises(ValueError):
                s.create_group(members=bad)


def test_guest_persistence_and_profile_snapshots(tmp_path):
    with GroupService(tmp_path) as s:
        g=s.create_group(members=['engineer'])
        s._remember_change(g['id'],dict(action='create',agent='qa',skill='testing',procedure='Review independently'),'guest-id')
        guest=next(p for p in s.list_agents() if p['id']=='guest-id')
        assert guest['relationship']=='guest'
        other=s.create_group(members=['guest-id'])
        assert other['members'][0]['procedure']=='Review independently'
        s._remember_change(g['id'],dict(action='add_skill',agent='qa',skill='integration',procedure='Test integration'))
        assert 'integration' not in other['members'][0]['skills']
    with GroupService(tmp_path) as s:
        assert 'integration' in next(p for p in s.list_agents() if p['id']=='guest-id')['skills']


def test_approved_dynamic_member_survives_group(tmp_path,monkeypatch):
    from agentevo.capabilities import apply_change
    from agentevo.hitl import ScriptedChannel
    calls=[]
    def factory(gid,aid):
        calls.append((gid,aid));return ScriptedLLM([])
    def run(scenario,goal,**kwargs):
        apply_change(scenario,dict(action='create',agent='qa',reason='independent review',skill='testing',procedure='Test independently'))
        return SimpleNamespace(outcome='success',directory=str(scenario.base_dir))
    monkeypatch.setattr(Scenario,'run_goal',run)
    with GroupService(tmp_path,model_factory=factory,human_factory=lambda gid:ScriptedChannel(['yes'])) as service:
        g=service.create_group(members=['engineer'])
        service.publish_task(g['id'], 'review')
        service.start(g['id']).result(timeout=15)
        profile=next(p for p in service.list_agents() if p['name']=='qa')
        assert (g['id'],profile['id']) in calls
        assert profile['relationship']=='guest'
        assert service.create_group(members=[profile['id']])['members'][0]['id']==profile['id']


def test_group_persists_shared_assets_and_context(tmp_path,monkeypatch):
    def run(scenario,goal,**kwargs):
        return SimpleNamespace(
            outcome="success",
            directory=str(scenario.base_dir / "fake-goal"),
            plan={"tasks":[{"id":"task_001","assignee":"engineer",
                "description":"implement a small deliverable",
                "deliverables":["implementation"],"outputs":[],
                "acceptance":["the deliverable is registered"]}]},
            tasks={"task_001":{"status":"success","artifacts":{}}},
            review={"passed":True,"detail":"demo"},
        )
    monkeypatch.setattr(Scenario,"run_goal",run)
    with GroupService(tmp_path,model_factory=lambda *a:ScriptedLLM([])) as service:
        group=service.create_group(members=["engineer"])
        service.publish_task(group['id'], 'ship one thing')
        service.start(group["id"]).result(timeout=10)
        assets=service.assets(group["id"])
        assert any(item["asset_type"]=="skill" for item in assets)
        context=service.agent_context(group["id"],"worker_1")
        assert "top2" in context["context_policy"]
        assert context["assets"]


def test_group_pins_registry_commit_before_execution(tmp_path, monkeypatch):
    from tests.test_skill_registry import variant_files
    from agentevo.skill_registry import load_registry

    snapshot = load_registry(variant_files(), commit="pinned-sha")
    seen = {}

    class FakeSkillSync:
        def sync(self, *, force=False):
            return {"commit": snapshot.commit, "count": 1, "skipped": False}

        def current(self):
            return snapshot

        def status(self):
            return {"commit": snapshot.commit, "count": 1}

    def run(scenario, *args, **kwargs):
        seen["snapshot"] = scenario.skill_snapshot
        return SimpleNamespace(
            outcome="success",
            directory=str(scenario.base_dir),
        )

    monkeypatch.setattr(Scenario, "run_goal", run)
    with GroupService(
        tmp_path,
        model_factory=lambda *a: ScriptedLLM([]),
        skill_sync=FakeSkillSync(),
    ) as service:
        group = service.create_group(members=["engineer"])
        service.publish_task(group["id"], "task")
        service.start(group["id"]).result(timeout=10)
        saved = service.get_group(group["id"])
        assert saved["skill_registry_commit"] == "pinned-sha"
        assert saved["skill_registry_digest"] == snapshot.digest
        assert seen["snapshot"].commit == "pinned-sha"


def test_running_group_does_not_hot_reload_registry(tmp_path, monkeypatch):
    from tests.test_skill_registry import variant_files
    from agentevo.skill_registry import load_registry

    first = load_registry(variant_files(), commit="snapshot-a")
    second = load_registry(variant_files(), commit="snapshot-b")
    started = Event()
    release = Event()
    seen = []

    class FakeSkillSync:
        current_snapshot = first

        def sync(self, *, force=False):
            return {
                "commit": self.current_snapshot.commit,
                "count": 1,
                "skipped": False,
            }

        def current(self):
            return self.current_snapshot

        def status(self):
            return {
                "commit": self.current_snapshot.commit,
                "count": 1,
            }

    sync = FakeSkillSync()

    def run(scenario, *args, **kwargs):
        commit = scenario.skill_snapshot.commit
        seen.append(commit)
        if commit == "snapshot-a":
            started.set()
            assert release.wait(5)
        return SimpleNamespace(
            outcome="success",
            directory=str(scenario.base_dir),
        )

    monkeypatch.setattr(Scenario, "run_goal", run)
    with GroupService(
        tmp_path,
        model_factory=lambda *a: ScriptedLLM([]),
        skill_sync=sync,
    ) as service:
        group_a = service.create_group(members=["engineer"])
        service.publish_task(group_a["id"], "first")
        future_a = service.start(group_a["id"])
        assert started.wait(5)
        sync.current_snapshot = second
        group_b = service.create_group(members=["engineer"])
        service.publish_task(group_b["id"], "second")
        future_b = service.start(group_b["id"])
        release.set()
        assert future_a.result(timeout=10).outcome == "success"
        assert future_b.result(timeout=10).outcome == "success"
        assert seen == ["snapshot-a", "snapshot-b"]
        assert service.get_group(group_a["id"])["skill_registry_commit"] == "snapshot-a"
        assert service.get_group(group_b["id"])["skill_registry_commit"] == "snapshot-b"


def test_group_chat_replaces_empty_model_json_with_text(tmp_path):
    with GroupService(
        tmp_path,
        model_factory=lambda *args: ScriptedLLM([json.dumps({"action":"reply","text":"{}"})]),
    ) as service:
        group = service.create_group(members=["engineer"])
        message, future = service.send_group(group["id"], "what is happening?")
        reply = future.result(timeout=10)
        assert reply["text"].strip() not in {"{}", "null", ""}
        assert "what is happening?" in reply["text"]


def test_group_chat_does_not_leak_action_json(tmp_path):
    action = json.dumps(
        {
            "thought": "use write_file",
            "tool": "write_file",
            "args": {"path": "output.md", "content": "x"},
        }
    )
    with GroupService(
        tmp_path,
        model_factory=lambda *args: ScriptedLLM([action]),
    ) as service:
        group = service.create_group(members=["engineer"])
        _, future = service.send_group(group["id"], "engineer，你在做什么？", mention="engineer")
        reply = future.result(timeout=10)
        assert "write_file" not in reply["text"]
        assert "engineer，你在做什么" in reply["text"]


@pytest.mark.parametrize("during_replan", [False, True])
def test_invited_friend_executes_planned_task(tmp_path, during_replan):
    from agentevo import RuleLLM

    goal = "Implement a small tool"
    plan = {"team_change":{"action":"invite","friend_id":"engineer","agent":"engineer","reason":"Needs code"},
            "tasks":[{"id":"build","assignee":"engineer","assignment_reason":"Build the tool",
                      "description":"Implement tool","outputs":["tool.py"],"acceptance":["Code exists"]}]}
    review = json.dumps({"passed":True,"detail":"checked"})

    responses = [json.dumps(plan), review, review]
    if during_replan:
        first = {**plan["tasks"][0], "assignee":"writer"}
        revision = {"action":"replan","reason":"Implementation needs an engineer",
                    "team_change":plan["team_change"],
                    "updates":[{"id":"build","assignee":"engineer","description":"Implement corrected code"}]}
        responses = [json.dumps({"tasks":[first]}), json.dumps({"passed":False,"detail":"Incorrect code"}),
                     json.dumps(revision), review, review]

    def member(messages):
        if messages[-1].content.startswith("Tool "):
            return '{"final":"done"}'
        task = json.loads(messages[1].content.split("\n", 1)[1])
        path = next(iter(task["output_files"].values()))
        return json.dumps({"tool":"write_file","args":{"path":path,"content":"print(42)"}})

    def factory(gid, aid):
        if aid == "lead":
            return ScriptedLLM(responses)
        return RuleLLM(member)

    with GroupService(tmp_path,model_factory=factory) as service:
        gid = service.create_group(members=["writer","researcher"])["id"]
        service.publish_task(gid, goal)
        result = service.start(gid).result(timeout=30)
        assert result.outcome == "success"
        assert service.questions(gid) == []
        assert any(e["kind"] == "friend_invited" for e in service.events(gid))
        assert any(w["status"] == "success" for w in service.agent_memory("engineer",gid)["work"])

def test_single_send_distinguishes_lead_tasks_from_conversation(tmp_path):
    from agentevo.supervisor import DemoLeadLLM
    with GroupService(tmp_path, model_factory=lambda *_: DemoLeadLLM()) as service:
        gid = service.create_group(members=["writer"])["id"]
        for target, text in [(None,"Write a report"), ("lead","Improve the report")]:
            message, future = service.send_group(gid, text, mention=target)
            assert future.result(timeout=5)["reply_to"] == message["sequence"]
            assert service.get_group(gid)["goal"] == text
        for target in ["lead","writer"]:
            _, future = service.send_group(gid, "Any updates?", mention=target)
            assert future.result(timeout=5)["sender"] == target
            assert service.get_group(gid)["goal"] == "Improve the report"
