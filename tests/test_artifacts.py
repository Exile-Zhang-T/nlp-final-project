import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from agentevo import build_scenario, ScriptedLLM
from agentevo.artifacts import ArtifactSession
from agentevo.workspace import Workspace
from agentevo.goals import validate_plan, merge_revision


def task(key,owner,deps=()):
    return dict(key=key,assignee=owner,depends_on=list(deps),description='Produce useful findings',assignment_reason='Expertise',deliverables=['Findings'],acceptance=['Useful findings'])

def test_managed_graph_handoff_delivery_and_experience(tmp_path):
    plan={'tasks':[task('research','researcher'),task('report','writer',['research'])]}
    class PackagingLLM(ScriptedLLM):
        def complete(self, messages):
            if 'assemble_project' in messages[0].content:
                catalog=json.loads(messages[-1].content)['catalog']
                return json.dumps(dict(action='assemble_project',files=[dict(artifact_id=catalog[-1]['id'],destination='report.md')],checks=[],run_instructions='Read report.md'))
            return super().complete(messages)
    model=PackagingLLM([json.dumps(plan)]+[json.dumps({'passed':True,'detail':'verified'})]*3)
    events=[]
    with build_scenario(tmp_path/'run',lead_llm=model) as scenario:
        for name,agent in scenario.agents.items():
            def run(*,description,verify,_agent=agent,**kwargs):
                assert "task_board" not in _agent.tools.names()
                request=json.loads(description)
                assert 'output_files' not in request and 'submission_manifest' not in request
                _agent.submit_artifact(title='Findings',content='useful findings')
                for upstream in request['upstream_catalog']:
                    _agent.submit_artifact(title='Referenced research',upstream_id=upstream['id'])
                ok,_,detail=verify(_agent.workspace)
                return SimpleNamespace(outcome='success' if ok else 'failure',error=None if ok else detail)
            agent.run=run
        result=scenario.run_goal('Collaborate',on_experience=events.append)
    assert result.outcome=='success'
    assert (Path(result.directory)/'output/project/report.md').exists()
    assert '@human' in (Path(result.directory)/'events.jsonl').read_text(encoding='utf-8')
    assert list(result.tasks)==['task_001','task_002']
    assert len(result.tasks['task_002']['registered_artifacts'])==2
    manifest=json.loads((Path(result.directory)/'delivery/manifest.json').read_text())
    assert len(manifest['task_002'])==2
    assert len(events)==2
    assert all(e['status']=='success' for e in events)


def test_artifact_snapshot_versions_and_source_guards(tmp_path):
    ws=Workspace('worker',tmp_path/'ws')
    session=ArtifactSession(tmp_path/'registry',ws,'task_001','engineer',1,{})
    ws.write('code.py','old')
    first=session.submit('Implementation',path='code.py')
    ws.write('code.py','new')
    assert session.evidence()['code.py']=='old'
    second=session.submit('Implementation',path='code.py')
    assert second['revision']==2 and first['id']!=second['id']
    assert session.evidence()['code.py']=='new'
    with pytest.raises(ValueError):session.submit('Private',upstream_id='unknown')
    with pytest.raises(Exception):session.submit('Escape',path='../secret.txt')


def test_later_registration_for_the_same_target_replaces_a_checkpoint(tmp_path):
    ws = Workspace("worker", tmp_path / "ws")
    session = ArtifactSession(
        tmp_path / "registry", ws, "task_001", "engineer", 1, {}
    )

    checkpoint = session.submit(
        "Verification checkpoint",
        content="pending",
        target="docs/verification.md",
    )
    final = session.submit(
        "Completed verification",
        content="passed",
        target="docs/verification.md",
    )

    assert session.evidence() == {"docs/verification.md": "passed"}
    assert [item["id"] for item in session.catalog()] == [final["id"]]
    assert checkpoint["id"] != final["id"]


def test_upstream_artifact_can_be_packaged_at_a_portable_target_path(tmp_path):
    ws = Workspace("worker", tmp_path / "ws")
    session = ArtifactSession(
        tmp_path / "registry",
        ws,
        "task_002",
        "release",
        1,
        {
            "artifact-upstream": {
                "filename": "API_CONTRACT.md",
                "content": "verified contract",
                "title": "API contract",
            }
        },
    )
    record = session.submit(
        "Packaged API contract",
        upstream_id="artifact-upstream",
        target="docs/API_CONTRACT.md",
    )
    assert record["filename"] == "docs/API_CONTRACT.md"
    assert record["source_artifact"] == "artifact-upstream"
    assert session.evidence() == {"docs/API_CONTRACT.md": "verified contract"}
    with pytest.raises(ValueError):
        session.submit(
            "Escaping package",
            upstream_id="artifact-upstream",
            target="../outside.md",
        )


def test_managed_replan_adds_host_assigned_task():
    plan=validate_plan({'tasks':[task('a','engineer')]},{'engineer'})
    updated=merge_revision(plan,{'updates':[task('new','engineer',['task_001'])]})
    result=validate_plan(updated,{'engineer'})
    assert [r['id'] for r in result['tasks']]==['task_001','task_002']
    assert result['tasks'][1]['depends_on']==['task_001']


def test_retry_reuses_snapshot_only_after_explicit_resubmission(tmp_path):
    workspace = Workspace("worker", tmp_path / "ws")
    root = tmp_path / "registry"
    original = ArtifactSession(root, workspace, "task_001", "engineer", 1, {})
    workspace.write("suite.py", "original suite")
    original.submit("Suite", path="suite.py", target="tests/suite.py")
    workspace.write("suite.py", "unregistered change")

    retry = ArtifactSession(root, workspace, "task_001", "engineer", 2, {})
    draft, = retry.stage_retry_drafts(original.selected(), "run/v2/task_001")
    assert retry.evidence() == {}
    retry.submit(**draft)
    assert retry.evidence() == {"tests/suite.py": "original suite"}


def test_failed_review_does_not_publish_and_observer_cannot_change_result(tmp_path):
    plan={'tasks':[task('research','researcher')]}
    model=ScriptedLLM([json.dumps(plan),json.dumps({'passed':False,'detail':'missing evidence'})])
    def observer(event):
        event['status']='success'
        raise RuntimeError('observer disconnected')
    with build_scenario(tmp_path/'run',lead_llm=model) as scenario:
        agent=scenario.agents['researcher']
        def run(*,verify,**kwargs):
            agent.submit_artifact(title='Findings',content='unverified')
            ok,_,detail=verify(agent.workspace)
            return SimpleNamespace(outcome='success' if ok else 'failure',error=None if ok else detail)
        agent.run=run
        result=scenario.run_goal('work',max_replans=0,on_experience=observer)
    assert result.outcome=='failure'
    assert result.tasks['task_001']['registered_artifacts']==[]
    assert json.loads((Path(result.directory)/'delivery/manifest.json').read_text())=={}
    assert list((Path(result.directory)/'registry').glob('**/artifact-*'))
