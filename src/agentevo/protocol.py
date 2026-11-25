"""Content-agnostic JSON syntax and schema validation; never coerce types."""
import json
from jsonschema import Draft202012Validator
from .errors import MalformedResponse


def _strip_optional_nulls(value, schema):
    """Normalize omitted optional fields that the model spelled as null."""
    if not isinstance(schema, dict) or not isinstance(value, dict):
        return value
    if schema.get("type") != "object":
        return value
    properties = schema.get("properties", {})
    required = set(schema.get("required", []))
    for key in list(value):
        if key not in properties:
            continue
        if value[key] is None and key not in required:
            del value[key]
            continue
        value[key] = _strip_optional_nulls(value[key], properties[key])
    return value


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
        try:
            data = json.loads(
                text,
                object_pairs_hook=pairs,
                parse_constant=constant,
            )
        except json.JSONDecodeError as exc:
            # Some providers emit a literal newline inside a JSON string.
            # Recover that syntax error only; schema validation still decides
            # whether the value is usable.
            if "invalid control character" not in str(exc).casefold():
                raise
            data = json.loads(
                text,
                object_pairs_hook=pairs,
                parse_constant=constant,
                strict=False,
            )
        return validate(_strip_optional_nulls(data, schema), schema)
    except (ValueError, TypeError) as exc:
        raise MalformedResponse(f'invalid JSON: {exc}') from exc

S={'type':'string'}
B={'type':'boolean'}
SA={'type':'array','items':S}
def obj(props, required=(), extra=False):
    return {'type':'object','properties':props,'required':list(required),'additionalProperties':extra}
REVIEW=obj({'passed':B,'detail':S,'needs_replan':B},['passed','detail'])
FINDING=obj({
    'id':S,
    'artifact':S,
    'location':S,
    'required_change':S,
},['id','required_change'])
REVIEW['properties']['findings']={
    'type':'array',
    'items':FINDING,
    'maxItems':12,
}
ACTION={'oneOf':[obj({'thought':S,'tool':S,'args':{'type':'object'}},['tool','args']),obj({'thought':S,'final':S},['final'])]}
TOOL_ARGS={
 'write_file':obj({'path':S,'content':S},['path','content']),
 'append_file':obj({'path':S,'content':S},['path','content']),
 'read_file':obj({'path':S},['path']), 'delete_file':obj({'path':S},['path']),
 'list_files':obj({'path':S}), 'search_files':obj({'pattern':S,'path':S},['pattern']),
 'run_command':obj({'argv':{'type':'array','items':S,'minItems':1},'timeout':{'type':'number'}},['argv']),
 'run_python':{**obj({'code':S,'path':S}),'oneOf':[{'required':['code']},{'required':['path']}]},
 'web_search':obj({'query':S,'limit':{'type':'integer'}},['query']),
 'fetch_url':obj({'url':S,'max_chars':{'type':'integer','minimum':1000,'maximum':48000}},['url']),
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

TOOL_ARGS["submit_artifact"] = {**obj({"title":S,"path":S,"content":S,"upstream_id":S,"target":S,
    "format":{"enum":["md","txt","py","json","csv","js","html","css","yaml","toml"]}},["title"]),
    "oneOf":[{"required":["path"]},{"required":["content"]},{"required":["upstream_id"]}]}
TASK["properties"].update({
    "key":S,"deliverables":SA,"managed":{"type":"boolean"},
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
