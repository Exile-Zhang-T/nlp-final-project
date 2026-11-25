"""Content-agnostic JSON syntax and schema validation; never coerce types."""
import json
from jsonschema import Draft202012Validator
from .errors import MalformedResponse


def validate(data, schema):
    Draft202012Validator.check_schema(schema)
    errors = sorted(Draft202012Validator(schema).iter_errors(data), key=lambda e: str(list(e.path)))
    if errors:
        e = errors[0]
        raise MalformedResponse(f'$ {list(e.path)}: {e.message}')
    return data


def loads(text, schema):
    def pairs(items):
        result = {}
        for k,v in items:
            if k in result:
                raise ValueError(f'duplicate key: {k}')
            result[k] = v
        return result
    def constant(value):
        raise ValueError(f'non-JSON number: {value}')
    try:
        return validate(json.loads(text, object_pairs_hook=pairs, parse_constant=constant), schema)
    except (ValueError, TypeError) as exc:
        raise MalformedResponse(f'invalid JSON: {exc}') from exc

S={'type':'string'}
B={'type':'boolean'}
SA={'type':'array','items':S}
def obj(props, required=(), extra=False):
    return {'type':'object','properties':props,'required':list(required),'additionalProperties':extra}
REVIEW=obj({'passed':B,'detail':S,'needs_replan':B},['passed','detail'])
# For an explicit audit, task acceptance and the publishability of its inputs
# are independent decisions. An empty list records a clean audit.
FINDINGS = {"type": "array", "maxItems": 32, "items": obj({
    "artifact_id": S, "correction": {"type": "string", "minLength": 1, "maxLength": 1200},
}, ["artifact_id", "correction"])}

AUDIT_REVIEW = obj({**REVIEW["properties"], "blocking_findings": FINDINGS},
                   ["passed", "detail", "blocking_findings"])
ACTION={'oneOf':[obj({'thought':S,'tool':S,'args':{'type':'object'}},['tool','args']),obj({'thought':S,'final':S},['final'])]}
TOOL_ARGS={
 'write_file':obj({'path':S,'content':S},['path','content']),
 'read_file':obj({'path':S},['path']), 'delete_file':obj({'path':S},['path']),
 'list_files':obj({'path':S}), 'search_files':obj({'pattern':S,'path':S},['pattern']),
 'run_command':obj({'cwd':S,'argv':{'type':'array','items':S,'minItems':1},'timeout':{'type':'number'}},['argv']),
 'run_python':{**obj({'code':S,'path':S}),'oneOf':[{'required':['code']},{'required':['path']}]},
 'web_search':obj({'query':S,'limit':{'type':'integer'}},['query']),
 'git':obj({'action':S,'message':S,'paths':SA},['action']),
 'ask_user':obj({'question':S,'options':SA},['question']),
 'post_message':obj({'content':S,'target':S},['content']),
 'task_board':obj({'action':S,'task_id':S,'title':S,'details':S,'depends_on':SA,'result':{'type':'object'}}),
}
TASK=obj({'id':S,'assignee':S,'description':S,'assignment_reason':S,'depends_on':SA,'outputs':SA,'acceptance':SA},['id','assignee','description','assignment_reason','outputs','acceptance'])
CHANGE=obj({'action':{'enum':['create','add_skill','invite']},'agent':S,'reason':S,'skill':S,'procedure':S,'friend_id':S},['action','agent','reason'])
PLAN=obj({'questions':SA,'tasks':{'type':'array','items':TASK},'team_change':CHANGE})
PATCH=obj(TASK['properties'],['id'])
DECISION=obj({'action':{'enum':['keep','replan','request_human','stop']},'reason':S,'question':S,'blocking_reason':S,'tasks':{'type':'array','items':TASK},'updates':{'type':'array','items':PATCH},'team_change':CHANGE},['action','reason'])

TOOL_ARGS["read_message"] = obj({"message_id":S,"channel":{"enum":["room","private"]},"offset":{"type":"integer","minimum":0},"limit":{"type":"integer","minimum":1,"maximum":8192}},["message_id"])

TOOL_ARGS["submit_artifact"] = {**obj({"title":S,"path":S,"content":S,"upstream_id":S,"target":S,"replaces":S,"blocking_findings":FINDINGS,
    "format":{"enum":["md","txt","py","json","csv","js","html","css","yaml","toml"]}},["title"]),
    "oneOf":[{"required":["path"]},{"required":["content"]},{"required":["upstream_id"]}]}
TASK["properties"].update({
    "key":S,"review_of":SA,"corrects":S,"deliverables":SA,"input_artifact_ids":SA,"managed":{"type":"boolean"},
    "max_steps":{"type":"integer","minimum":1,"maximum":60},
    "deadline_sec":{"type":"integer","minimum":30,"maximum":3600},
    "context":obj({
        "room_chars":{"type":"integer","minimum":0,"maximum":16000},
        "memory_top_k":{"type":"integer","minimum":1,"maximum":8},
    }),
})
TASK["required"]=["assignee","description","assignment_reason","acceptance"]
PATCH["properties"].update(TASK["properties"])

PATCH["required"]=[]
PATCH["anyOf"]=[{"required":["id"]},{"required":["key"]}]

TOOL_ARGS["read_human_message"] = obj({"file_id":S,"message_id":{"type":"integer","minimum":1},"offset":{"type":"integer","minimum":0},"limit":{"type":"integer","minimum":1,"maximum":8192}},["message_id"])
