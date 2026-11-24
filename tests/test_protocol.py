import json
import pytest
from agentevo import HKGAILLM
from agentevo.llm import Message
from agentevo.tools import default_tools
from agentevo.protocol import DECISION, loads, REVIEW, TOOL_ARGS
from agentevo.errors import MalformedResponse

@pytest.mark.parametrize('raw', ['{"passed":"true","detail":"x"}', '{"passed":1,"detail":"x"}', '{"passed":true,"passed":false,"detail":"x"}', '{"passed":NaN,"detail":"x"}', '{"passed":true,"detail":"x"} {}'])
def test_strict_json(raw):
    with pytest.raises(MalformedResponse): loads(raw,REVIEW)


def test_nested_argument_types():
    with pytest.raises(MalformedResponse): loads('{"argv":["python",3]}',TOOL_ARGS['run_command'])


def test_optional_null_is_treated_as_an_absent_decision_field():
    value = loads(
        '{"action":"keep","reason":"ok","team_change":null}',
        DECISION,
    )
    assert value == {"action": "keep", "reason": "ok"}


def test_required_null_is_still_rejected():
    with pytest.raises(MalformedResponse):
        loads('{"action":null,"reason":"ok"}', DECISION)


def test_unescaped_control_character_inside_a_string_is_recovered():
    value = loads(
        '{"passed":true,"detail":"line one\nline two"}',
        REVIEW,
    )
    assert value["detail"] == "line one\nline two"


def test_review_accepts_structured_correction_findings():
    value = loads(
        json.dumps({
            "passed": False,
            "detail": "The article still contains a stale date",
            "findings": [{
                "id": "C1",
                "artifact": "report.md",
                "location": "byline",
                "required_change": "Replace the stale date with the verified date",
            }],
        }),
        REVIEW,
    )
    assert value["findings"][0]["id"] == "C1"


def test_fetch_url_has_a_native_tool_schema():
    assert TOOL_ARGS["fetch_url"]["required"] == ["url"]


def test_native_roundtrip_history(monkeypatch):
    import agentevo.native as native
    captured=[]
    def request(model,messages,**options):
        captured.append((messages,options))
        return {'content':None,'tool_calls':[{'id':'c1','type':'function','function':{'name':'finish_task','arguments':'{"summary":"done"}'}}]}
    monkeypatch.setattr(native,'request',request)
    model=HKGAILLM(api_key='test')
    class WireMessage:
        def __init__(self, role, content, reasoning_content=""):
            self.role=role
            self.content=content
            self.reasoning_content=reasoning_content
    messages=[
        WireMessage('system','Use tools'),
        WireMessage('assistant','{"tool":"write_file","args":{"path":"a","content":"x"}}',
                    reasoning_content='checked the target path'),
        WireMessage('user','Tool write_file succeeded:\nwrote 1 byte'),
    ]
    assert json.loads(model.complete_action(messages,default_tools()))=={'final':'done'}
    wire,options=captured[0]
    assert wire[-1]['role']=='tool'
    assert wire[-1]['tool_call_id']==wire[-2]['tool_calls'][0]['id']
    assert wire[-2]['reasoning_content']=='checked the target path'
    assert options['parallel_tool_calls'] is False


@pytest.mark.parametrize('calls', [[],[{'type':'function','function':{'name':'delete_file','arguments':'{"path":3}'}}],[{'type':'function','function':{'name':'unknown','arguments':'{}'}}],[{'type':'function','function':{'name':'finish_task','arguments':'{"summary":"done"}'}}]*2])
def test_native_rejects_without_execution(monkeypatch,calls):
    import agentevo.native as native
    monkeypatch.setattr(native,'request',lambda *a,**kw:{'tool_calls':calls})
    with pytest.raises(MalformedResponse):
        HKGAILLM(api_key='test').complete_action([Message('user','work')],default_tools())


def test_native_request_rejects_a_truncated_completion(monkeypatch):
    import httpx
    import agentevo.native as native

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "choices": [{
                    "finish_reason": "length",
                    "message": {
                        "tool_calls": [{
                            "type": "function",
                            "function": {
                                "name": "write_file",
                                "arguments": '{"path":"a","content":"unfinished',
                            },
                        }],
                    },
                }],
                "usage": {},
            }

    monkeypatch.setattr(httpx, "post", lambda *a, **k: Response())
    with pytest.raises(MalformedResponse, match="truncat"):
        HKGAILLM(api_key="test").complete_action(
            [Message("user", "write")],
            default_tools(),
        )
