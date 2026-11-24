import json
import re
import time
import threading
import urllib.error
import urllib.request
from pathlib import Path
import pytest
from agentevo.groups import GroupService
from agentevo.llm import ScriptedLLM
from agentevo.supervisor import DemoLeadLLM
from agentevo.web import dispatch, make_server
from agentevo.skill_registry import load_registry
from tests.test_skill_registry import variant_files


def test_local_web_api_and_private_routes(tmp_path):
    with GroupService(tmp_path,model_factory=lambda *a:DemoLeadLLM()) as service:
        server=make_server(service,0)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        try:
            html=urllib.request.urlopen(base+'/').read().decode()
            assert '个人工作记忆' in html
            assert 'sync-skills' in html and 'skills_status' in html
            match = re.search(r"""\btoken\s*=\s*['"]([A-Za-z0-9_-]+)['"]""", html)
            assert match and match[1] != "__TOKEN__", "Page must include the issued session token"
            token = match[1]
            def call(action,args={},auth=True,origin=None):
                headers={'Content-Type':'application/json'}
                if auth:headers['X-Agentevo-Token']=token
                if origin:headers['Origin']=origin
                req=urllib.request.Request(base+'/api',data=json.dumps(dict(action=action,args=args)).encode(),headers=headers)
                return json.load(urllib.request.urlopen(req))['result']
            with pytest.raises(urllib.error.HTTPError) as e:call('agents',auth=False)
            assert e.value.code==403
            with pytest.raises(urllib.error.HTTPError):call('agents',origin='https://example.invalid')
            assert call('skills_status') == {
                'enabled': False,
                'commit': None,
                'count': 0,
            }
            assert call('sync_skills')['enabled'] is False
            group=call('create',dict(members=['engineer']))
            assert group['goal'] == ''
            assert group['title'] == '你，lead，engineer(3)'
            with pytest.raises(urllib.error.HTTPError):
                call('start', dict(group_id=group['id']))
            msg = call('send_group', dict(gid=group['id'], mention='lead', text='Write a report'))
            assert msg['target'] == 'lead' and msg['visibility'] == 'group'
            deadline = time.monotonic() + 5
            while not call('group', dict(group_id=group['id']))['goal'] and time.monotonic() < deadline:
                time.sleep(0.02)
            saved = call('group', dict(group_id=group['id']))
            assert saved['goal'] == 'Write a report' and saved['goal_source'] == msg['sequence']
            assert call('groups')[0]['id']==group['id']
            assert call('memory',dict(agent_id='engineer'))['participation'][0]['id']==group['id']
            assert call('group_skills',dict(gid=group['id']))==[]
            assert '最多两项' in call('context',dict(gid=group['id'],agent_id='worker_1'))['context_policy']
            dm=call('open_direct',dict(agent_id='engineer'))
            assert dm['visibility']=='private'
            assert call('direct_messages',dict(chat_id=dm['id']))==[]
            f=call('upload',dict(gid=group['id'],name='input.txt',content='hello'))
            assert call('read_file',dict(gid=group['id'],fid=f['id']))['encoding']=='base64'
            with pytest.raises(urllib.error.HTTPError):call('unknown')
        finally:
            server.shutdown();server.server_close();thread.join(timeout=3)


def test_removed_single_goal_entry_and_html_is_packaged():
    root=Path(__file__).resolve().parents[1]
    assert not (root/'harness/run_goal.py').exists()
    assert 'workbench.html' in (root/'pyproject.toml').read_text()


def test_web_dispatches_skill_status_and_manual_sync(tmp_path):
    snapshot = load_registry(variant_files(), commit="abc")

    class FakeSkillSync:
        def sync(self, *, force=False):
            assert force is True
            return {"commit": "abc", "count": 1, "skipped": False}

        def current(self):
            return snapshot

        def status(self):
            return {"commit": "abc", "count": 1}

    with GroupService(
        tmp_path,
        model_factory=lambda *args: ScriptedLLM([]),
        skill_sync=FakeSkillSync(),
    ) as service:
        status = dispatch(service, {"action": "skills_status", "args": {}})
        assert status == {"enabled": True, "commit": "abc", "count": 1}
        state = dispatch(service, {
            "action": "sync_skills",
            "args": {"force": True},
        })
        assert state["commit"] == "abc"
        assert state["enabled"] is True
