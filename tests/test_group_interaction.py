import base64
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
import httpx
import pytest
from agentevo.groups import GroupService
from agentevo.hitl import Question
from agentevo.llm import Message, ScriptedLLM
from agentevo.recovery import GroupInterrupted, transient
from agentevo.scenario import Scenario


def eventually(fn):
    end=time.monotonic()+8
    while time.monotonic()<end:
        result=fn()
        if result:return result
        time.sleep(.01)
    pytest.fail('condition did not become true')


def test_disconnect_preserves_execution_and_other_groups_continue(tmp_path,monkeypatch):
    reconnect=threading.Event();operations=[];calls=[]
    class Model:
        def complete(self,messages):
            calls.append(messages)
            if not reconnect.is_set():raise ConnectionError('offline')
            return 'recovered'
    def run(scenario,goal,**kwargs):
        operations.append(goal)
        scenario.agents['engineer'].workspace.write('once.txt',goal)
        if goal=='offline':assert scenario.agents['engineer'].llm.complete([Message('user','continue')])=='recovered'
        return SimpleNamespace(outcome='success',directory=str(scenario.base_dir))
    monkeypatch.setattr(Scenario,'run_goal',run)
    with GroupService(tmp_path,model_factory=lambda *a:Model(),retry_initial=10,retry_max=10) as s:
        a=s.create_group(members=['engineer'])
        s.publish_task(a['id'], 'offline')
        b=s.create_group(members=['engineer'])
        s.publish_task(b['id'], 'other')
        f=s.start(a['id']);eventually(lambda:s.get_group(a['id'])['state']=='waiting_connection')
        assert s.start(b['id']).result(timeout=5).outcome=='success'
        reconnect.set();s.retry(a['id']);assert f.result(timeout=5).outcome=='success'
        assert operations.count('offline')==1
        assert len(calls)==2 and calls[0]==calls[1]
        assert list((tmp_path/'groups'/a['id']/'files/requests').glob('*/response.txt'))
        assert any(e['kind']=='connection_restored' for e in s.events(a['id']))


def test_permanent_errors_not_retried(tmp_path,monkeypatch):
    count=[]
    class Model:
        def complete(self,messages):
            count.append(1)
            raise httpx.HTTPStatusError('bad key',request=httpx.Request('POST','https://example.invalid'),response=httpx.Response(401))
    def run(scenario,*a,**kw):return scenario.orchestrator.lead_llm.complete([Message('user','x')])
    monkeypatch.setattr(Scenario,'run_goal',run)
    with GroupService(tmp_path,model_factory=lambda *a:Model()) as s:
        g=s.create_group(members=['engineer'])
        s.publish_task(g['id'], 'x')
        with pytest.raises(httpx.HTTPStatusError):s.start(g['id']).result(timeout=5)
        assert len(count)==1
        assert s.get_group(g['id'])['state']=='needs_attention'


def test_group_mention_is_public_private_chat_is_separate(tmp_path,monkeypatch):
    prompts=[]
    class Model:
        def complete(self,messages):prompts.append(messages);return 'acknowledged'
    with GroupService(tmp_path,model_factory=lambda *a:Model()) as s:
        g=s.create_group(title='secret project',members=['engineer','writer'])
        msg,f=s.send_group(g['id'],'public instruction',mention='engineer');f.result(timeout=5)
        assert msg['visibility']=='group' and msg['kind']=='mention'
        assert 'public instruction' in s._model_messages(g['id'],'writer',0)[0]['text']
        dm=s.open_direct('engineer')
        _,f=s.send_direct(dm['id'],'private-only password example');f.result(timeout=5)
        private_prompt=str(prompts[-1])
        assert 'secret project' in private_prompt  # own participation is personal memory
        assert 'public instruction' not in private_prompt  # raw group chat is not auto-injected
        assert 'private-only' not in json.dumps(s.messages(g['id']))
        assert s.direct_messages(dm['id'])[-1]['text']=='acknowledged'
        other=s.create_group(members=['engineer'])
        assert not s.messages(other['id'])
        with pytest.raises(KeyError):s.direct_messages(g['id'])
        with pytest.raises(ValueError):s.post_message(other['id'],'x',target='writer')


def test_questions_are_group_scoped_and_chat_is_not_approval(tmp_path,monkeypatch):
    def run(scenario,*args,**kwargs):
        answer=scenario.human.ask(Question('lead','task','Approve?',critical=True))
        assert answer.text=='yes'
        return SimpleNamespace(outcome='success',directory=str(scenario.base_dir))
    monkeypatch.setattr(Scenario,'run_goal',run)
    with GroupService(tmp_path,model_factory=lambda *a:ScriptedLLM([])) as s:
        a=s.create_group(members=['engineer'])
        s.publish_task(a['id'], 'a')
        b=s.create_group(members=['engineer'])
        f=s.start(a['id']);q=eventually(lambda:s.questions(a['id']))[0]
        s.post_message(a['id'],'yes')
        assert not f.done()
        with pytest.raises(ValueError):s.answer(b['id'],q['id'],'yes')
        s.answer(a['id'],q['id'],'yes');assert f.result(timeout=5).outcome=='success'
        with pytest.raises(ValueError):s.answer(a['id'],q['id'],'no')


def test_group_files_and_long_messages_are_scoped(tmp_path):
    with GroupService(tmp_path) as s:
        a=s.create_group(members=['engineer','writer'])
        s.publish_task(a['id'], 'a')
        b=s.create_group(members=['engineer'])
        f=s.upload_file(a['id'],'data.txt','中文 input')
        assert base64.b64decode(s.read_file(a['id'],f['id'])['data']).decode()=='中文 input'
        with pytest.raises(KeyError):s.read_file(b['id'],f['id'])
        with pytest.raises(ValueError):s.upload_file(a['id'],'../escape','bad')
        with pytest.raises(ValueError):s.upload_file(a['id'],'DATA.txt','duplicate')
        m=s.post_message(a['id'],'长消息'*4000,target='engineer')
        assert len(s.read_human_message(a['id'],'writer',m['sequence'],8000,100)['text'])==100
        with pytest.raises(KeyError):s.read_human_message(b['id'],'engineer',m['sequence'])
        assert any(item['kind']=='input' for item in s.files(a['id']))
        try:(tmp_path/'groups'/a['id']/'escape.txt').symlink_to(tmp_path/'catalog.sqlite3')
        except OSError:pass
        else:assert not any(i['path']=='escape.txt' for i in s.files(a['id']))


def test_single_owner_and_stop_waiting_request(tmp_path,monkeypatch):
    class Model:
        def complete(self,*a):raise ConnectionError('offline')
    monkeypatch.setattr(Scenario,'run_goal',lambda self,*a,**kw:self.orchestrator.lead_llm.complete([Message('user','x')]))
    with GroupService(tmp_path,model_factory=lambda *a:Model(),retry_initial=10,retry_max=10) as s:
        with pytest.raises(RuntimeError):GroupService(tmp_path)
        g=s.create_group(members=['engineer'])
        s.publish_task(g['id'], 'x')
        f=s.start(g['id'])
        eventually(lambda:s.waiting(g['id']))
        s.cancel(g['id'])
        with pytest.raises(GroupInterrupted):f.result(timeout=5)
        assert s.get_group(g['id'])['state']=='interrupted'
    with GroupService(tmp_path) as s:
        assert s.get_group(g['id'])['state']=='interrupted'
        with pytest.raises(ValueError):s.start(g['id'])


def test_same_person_remembers_own_work_across_groups_and_restart(tmp_path):
    with GroupService(tmp_path) as s:
        a=s.create_group(title='Project A',members=['engineer'])
        b=s.create_group(title='Project B',members=['engineer'])
        c=s.create_group(members=['writer'])
        for g in [a,b]:
            s._remember_work(g['id'],dict(agent='engineer',task_id='task_001',plan_version=1,status='success',review={'detail':'verified'},artifacts=[{'filename':g['title']+'.py'}]))
        context=s.identity_context('engineer',a['id'])
        assert context['active_group_id']==a['id']
        assert 'Project B' not in json.dumps(context)
        assert 'Project B.py' not in json.dumps(context)
    with GroupService(tmp_path,model_factory=lambda *a:ScriptedLLM(['I worked on A and B.'])) as s:
        memory=s.agent_memory('engineer')
        assert {g['title'] for g in memory['participation']}=={'Project A','Project B'}
        assert {w['group_id'] for w in memory['work']}=={a['id'],b['id']}
        assert len(s.agent_memory('engineer',a['id'])['work'])==1
        assert not s.agent_memory('writer')['work']
        d=s.open_direct('engineer');_,future=s.send_direct(d['id'],'What did you do in A and B?')
        assert future.result(timeout=5)['text']=='I worked on A and B.'


def test_real_agent_tool_is_not_replayed_after_transport_failure(tmp_path,monkeypatch):
    calls=[];results=[]
    class Model:
        def complete(self,messages):
            calls.append(messages)
            if len(calls)==1:return json.dumps({'tool':'write_file','args':{'path':'done.txt','content':'once'}})
            if len(calls)==2:raise ConnectionError('temporary disconnect')
            return json.dumps({'final':'done'})
    def run(scenario,*a,**kw):
        result=scenario.agents['engineer'].run(task_id='one',task_family='code_writing',description='write once',
            verify=lambda ws:(ws.read('done.txt')=='once',1.0,'checked'))
        results.append(result)
        return SimpleNamespace(outcome=result.outcome,directory=str(scenario.base_dir))
    monkeypatch.setattr(Scenario,'run_goal',run)
    with GroupService(tmp_path,model_factory=lambda *a:Model(),retry_initial=0,retry_max=0) as s:
        g=s.create_group(members=['engineer'])
        s.publish_task(g['id'], 'write')
        assert s.start(g['id']).result(timeout=10).outcome=='success'
        assert results[0].num_tool_calls==1
        assert len(calls)==3


def test_concurrent_uploads_preserve_all_inputs_and_reject_after_start(tmp_path,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from agentevo.recovery import Runtime
    received=[]
    def run(scenario,*args,**kwargs):
        received.append(kwargs['inputs'])
        return SimpleNamespace(outcome='success',directory=str(scenario.base_dir))
    monkeypatch.setattr(Scenario,'run_goal',run)
    with GroupService(tmp_path,model_factory=lambda *a:ScriptedLLM([])) as s:
        g=s.create_group(members=['engineer'])
        s.publish_task(g['id'], 'inputs')
        s._runtimes[g['id']]=Runtime()  # A discussion can exist before task start.
        with pytest.raises(ValueError,match='not running'):s.cancel(g['id'])
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda i:s.upload_file(g['id'],f'{i}.txt',str(i)),range(16)))
        assert len(s.get_group(g['id'])['inputs'])==16
        s.start(g['id']).result(timeout=10)
        assert received==[{f'{i}.txt':str(i) for i in range(16)}]
        with pytest.raises(ValueError,match='before starting'):s.upload_file(g['id'],'late.txt','late')


def test_planning_clarification_resumes_in_same_group(tmp_path,monkeypatch):
    from agentevo.goals import ClarificationRequired
    goals=[]
    def run(scenario,goal,**kwargs):
        goals.append(goal)
        if len(goals)==1:raise ClarificationRequired('Which input language?')
        return SimpleNamespace(outcome='success',directory=str(scenario.base_dir))
    monkeypatch.setattr(Scenario,'run_goal',run)
    with GroupService(tmp_path,model_factory=lambda *a:ScriptedLLM([])) as s:
        g=s.create_group(members=['engineer'])
        s.publish_task(g['id'], 'analyze text')
        future=s.start(g['id'])
        q=eventually(lambda:s.questions(g['id']))[0]
        assert s.get_group(g['id'])['state']=='waiting_human'
        s.answer(g['id'],q['id'],'English')
        assert future.result(timeout=10).outcome=='success'
        assert len(goals)==2 and goals[1].endswith('Human clarification: English')
