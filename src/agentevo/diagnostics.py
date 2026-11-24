"""Durable goal diagnostics, scoped across worker threads; no credentials/headers."""
from contextvars import ContextVar
from datetime import datetime, timezone
from dataclasses import asdict, is_dataclass
from pathlib import Path
import json
import re
import time
import traceback
import uuid
from .journal import append_line
from .attachments import TextStore

_current = ContextVar('goal_diagnostics', default=None)
_scope = ContextVar('diagnostic_scope', default={})


def _clean(value):
    if is_dataclass(value):
        value = asdict(value)
    if isinstance(value, dict):
        return {str(k): '[REDACTED]' if re.search(r'api.?key|authorization|password|secret|access.?token', str(k), re.I) else _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, str):
        value = re.sub(r'(?<![A-Za-z0-9_])sk-[A-Za-z0-9_-]+', '[REDACTED]', value)
        return re.sub(r'(?i)Bearer\s+\S+', 'Bearer [REDACTED]', value)
    if value is None or isinstance(value, (int, float, bool)):
        return value
    return str(value)


class Diagnostics:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.run_id = self.directory.name
        self.attachments = TextStore(self.directory / "attachments")

    def write(self, kind, **data):
        payload = _clean(dict(at=datetime.now(timezone.utc).isoformat(), run_id=self.run_id, kind=kind, **data))
        def externalize(value):
            if isinstance(value,str) and len(value)>8192:
                return {"text_attachment":self.attachments.put(value)}
            if isinstance(value,dict): return {k:externalize(v) for k,v in value.items()}
            if isinstance(value,list): return [externalize(v) for v in value]
            return value
        append_line(self.directory / 'diagnostics.jsonl', externalize(payload))


def record(kind, **data):
    logger = _current.get()
    if logger is not None:
        logger.write(kind, **{**_scope.get(), **data})


def failure(stage, exc, **data):
    record('exception', stage=stage, exception_type=type(exc).__name__,
           message=str(exc), traceback=''.join(traceback.format_exception(type(exc), exc, exc.__traceback__)), **data)


def complete(model, messages, *, phase, action_registry=None, schema=None, **context):
    call_id = uuid.uuid4().hex
    started = time.monotonic()
    record('model_request', call_id=call_id, phase=phase, **context,
           backend=getattr(model, 'name', type(model).__name__),
           model=getattr(model, 'model', None), messages=messages)
    try:
        if (
            action_registry is not None
            and getattr(model, "native_tools", False)
            and hasattr(model, "complete_action")
        ):
            raw = model.complete_action(messages, action_registry)
        elif schema is not None and hasattr(model, "complete_structured"):
            raw = model.complete_structured(messages, schema)
        else:
            raw = model.complete(messages)
    except Exception as exc:
        failure('model_call', exc, call_id=call_id, phase=phase, **context)
        raise
    record('model_response', call_id=call_id, phase=phase, **context,
           raw=raw, elapsed_seconds=time.monotonic()-started)
    return raw
