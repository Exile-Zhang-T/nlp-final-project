"""HKGAI native function and structured response adapter. No text scraping."""
import json
import uuid
import httpx
from . import diagnostics as diag
from .errors import LLMError, MalformedResponse
from .llm import record_usage
from .protocol import TOOL_ARGS, S, obj, loads


def request(model, messages, **options):
    call_id=uuid.uuid4().hex
    provider_options=(
        model.completion_options()
        if hasattr(model,'completion_options')
        else {'temperature':model.temperature}
    )
    payload={'model':model.model,'messages':messages,'stream':False,**provider_options,**options}
    diag.record('native_request',call_id=call_id,payload=payload)
    model.last_reasoning_content=''
    for attempt in range(model.max_retries+1):
        try:
            r=httpx.post(model.base_url.rstrip('/')+'/chat/completions',
                headers={'Authorization':'Bearer '+model.api_key,'Content-Type':'application/json'},
                json=payload,timeout=model.timeout)
            r.raise_for_status()
            body=r.json()
            usage=body.get('usage') or {}
            record_usage(model.usage, usage)
            diag.record('native_response',call_id=call_id,requested_model=model.model,
                served_model=body.get('model'),response_id=body.get('id'),usage=usage,
                choices=[{'finish_reason':c.get('finish_reason'),'message':{k:v for k,v in c.get('message',{}).items() if k!='reasoning'}} for c in body.get('choices',[])])
            try:
                choice=body['choices'][0]
                if choice.get('finish_reason')=='length':
                    raise MalformedResponse(
                        'native response was truncated at the completion limit'
                    )
                message=choice['message']
                if not isinstance(message,dict): raise TypeError('expected message object')
            except (KeyError,IndexError,TypeError) as exc:
                raise MalformedResponse('invalid native response envelope') from exc
            reasoning=message.get('reasoning_content')
            model.last_reasoning_content=reasoning if isinstance(reasoning,str) else ''
            return message
        except MalformedResponse:
            raise
        except Exception as exc:
            diag.failure('native_transport',exc,call_id=call_id,attempt=attempt+1)
            if attempt==model.max_retries: raise LLMError(f'native request failed: {exc}') from exc


def structured(model,messages,schema):
    message=request(model,[{'role':m.role,'content':m.content} for m in messages],
        response_format={'type':'json_schema','json_schema':{'name':'response','strict':True,'schema':schema}})
    raw=message.get('content')
    loads(raw,schema)
    return raw


def structured_object(model, messages, schema):
    """Structured output for providers that support JSON mode, not JSON Schema."""
    wire = [{'role': m.role, 'content': m.content} for m in messages]
    instruction = (
        "\n\nReturn exactly one JSON object matching this JSON Schema. "
        "Do not wrap it in Markdown or add prose:\n"
        + json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
    )
    if wire:
        wire[-1]['content'] += instruction
    else:
        wire = [{'role': 'user', 'content': instruction.strip()}]
    message = request(
        model,
        wire,
        response_format={'type': 'json_object'},
    )
    raw = message.get('content')
    loads(raw, schema)
    return raw


def action(model,messages,registry):
    from .llm import parse_action
    schemas={t.name:getattr(t,'parameters',TOOL_ARGS.get(t.name)) for t in registry.tools()}
    if any(v is None for v in schemas.values()):
        raise MalformedResponse('native tools require explicit parameter schemas')
    schemas['finish_task']=obj({'summary':S},['summary'])
    definitions=[{'type':'function','function':{'name':name,'parameters':schema,
        'description':'Finish after observing actual results' if name=='finish_task' else registry.get(name).summary}}
        for name,schema in schemas.items()]
    wire=[]
    skip=False
    for i,m in enumerate(messages):
        if skip:
            skip=False
            continue
        if m.role=='assistant' and i+1<len(messages) and messages[i+1].role=='user':
            try: previous=parse_action(m.content)
            except MalformedResponse: previous=None
            if previous and previous.tool:
                ident=f'executed_{i}'
                assistant={'role':'assistant','content':None,'tool_calls':[{'id':ident,'type':'function','function':{'name':previous.tool,'arguments':json.dumps(previous.args)}}]}
                reasoning=getattr(m,'reasoning_content','')
                if reasoning:
                    assistant['reasoning_content']=reasoning
                wire.append(assistant)
                wire.append({'role':'tool','tool_call_id':ident,'content':messages[i+1].content})
                skip=True
                continue
        content=m.content
        if m.role=='system':
            a=content.find('Reply with exactly one JSON object')
            b=content.find('Available tools:',a)
            if a>=0 and b>=0: content=content[:a]+content[b:]
            content+='\nUse exactly ONE native function call per turn. No text JSON, DSML, invented results or multiple calls. Wait for actual tool results before the next action. Use finish_task only when complete. For large files, keep each write_file/append_file content chunk below 6000 characters: write the first chunk with write_file, then add later chunks with append_file.'
        turn={'role':m.role,'content':content}
        reasoning=getattr(m,'reasoning_content','')
        if reasoning:
            turn['reasoning_content']=reasoning
        wire.append(turn)
    tool_choice='auto' if getattr(model,'thinking_enabled',False) else 'required'
    message=request(model,wire,tools=definitions,tool_choice=tool_choice,parallel_tool_calls=False)
    calls=message.get('tool_calls')
    if not isinstance(calls,list) or len(calls)!=1:
        raise MalformedResponse('expected exactly one native tool call; nothing executed')
    call=calls[0]
    if not isinstance(call,dict) or call.get('type')!='function' or not isinstance(call.get('function'),dict):
        raise MalformedResponse('invalid native function call')
    fn=call['function'];name=fn.get('name')
    if not isinstance(name,str) or name not in schemas: raise MalformedResponse('unknown native function')
    args=loads(fn.get('arguments'),schemas[name])
    return json.dumps({'final':args['summary']} if name=='finish_task' else {'tool':name,'args':args},ensure_ascii=False)
