import json
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace
import pytest
from agentevo.groups import GroupService
from agentevo.llm import ScriptedLLM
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
        a=service.create_group('alpha-secret',members=['engineer'])
        b=service.create_group('beta-secret',members=['engineer'])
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


def test_manual_selection_validation_and_lead_selection(tmp_path,monkeypatch):
    monkeypatch.setattr(Scenario,'run_goal',lambda self,*a,**kw:SimpleNamespace(outcome='success',directory=str(self.base_dir)))
    factory=lambda *args:ScriptedLLM([json.dumps({'members':['writer'],'reason':'writing'})])
    with GroupService(tmp_path,model_factory=factory) as s:
        g=s.create_group('write report')
        assert g['selection']['pending']
        s.start(g['id']).result(timeout=10)
        g=s.get_group(g['id'])
        assert [p['id'] for p in g['members']]==['writer','worker_1']
        assert g['selection']['mode']=='lead'
        for bad in [[],['unknown'],['lead'],['engineer','engineer']]:
            with pytest.raises(ValueError):s.create_group('goal',members=bad)
        with pytest.raises(KeyError):s.events('../escape')


def test_guest_persistence_and_profile_snapshots(tmp_path):
    with GroupService(tmp_path) as s:
        g=s.create_group('review',members=['engineer'])
        s._remember_change(g['id'],dict(action='create',agent='qa',skill='testing',procedure='Review independently'),'guest-id')
        guest=next(p for p in s.list_agents() if p['id']=='guest-id')
        assert guest['relationship']=='guest'
        other=s.create_group('another review',members=['guest-id'])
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
        g=service.create_group('review',members=['engineer'])
        service.start(g['id']).result(timeout=15)
        profile=next(p for p in service.list_agents() if p['name']=='qa')
        assert (g['id'],profile['id']) in calls
        assert profile['relationship']=='guest'
        assert service.create_group('next',members=[profile['id']])['members'][0]['id']==profile['id']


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
        group=service.create_group("ship one thing",members=["engineer"])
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
        group = service.create_group("task", members=["engineer"])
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
        group_a = service.create_group("first", members=["engineer"])
        future_a = service.start(group_a["id"])
        assert started.wait(5)
        sync.current_snapshot = second
        group_b = service.create_group("second", members=["engineer"])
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
        model_factory=lambda *args: ScriptedLLM(["{}"]),
    ) as service:
        group = service.create_group("chat demo", members=["engineer"])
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
        group = service.create_group("action chat", members=["engineer"])
        _, future = service.send_group(group["id"], "engineer，你在做什么？", mention="engineer")
        reply = future.result(timeout=10)
        assert "write_file" not in reply["text"]
        assert "engineer，你在做什么" in reply["text"]
