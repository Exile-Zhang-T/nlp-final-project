"""Retry model transport without unwinding the agent/tool execution stack."""
import json
import threading
import uuid
from dataclasses import asdict

from . import diagnostics
from .llm import Message


class GroupInterrupted(BaseException):
    """Control flow, deliberately not mistaken for a failed model/tool response."""


class Runtime:
    def __init__(self):
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.lock = threading.RLock()
        self.waiting = {}
        self.scenario = None
        self.future = None
        self.portfolios = {}
        self.skill_snapshot = None

    def check(self):
        if self.stop.is_set():
            raise GroupInterrupted('group execution interrupted')


def transient(exc):
    """Inspect wrapped transport errors; never retry authentication/schema failures."""
    import httpx
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, httpx.HTTPStatusError):
            return exc.response.status_code in {408, 429, 500, 502, 503, 504}
        if isinstance(exc, (httpx.TransportError, ConnectionError, TimeoutError)):
            return True
        if isinstance(exc, OSError) and getattr(exc, 'winerror', None) in {10053, 10054, 10060}:
            return True
        exc = exc.__cause__ or exc.__context__
    return False


class RecoveringModel:
    """One model per (group, identity); retries only the unfinished API request.

    Successful tools and evidence fragments are not replayed. Persistence records
    requests and outcomes for UI/audit; it is NOT a crash-replay engine.
    """
    def __init__(self, model, service, group_id, agent_id, runtime, *, include_live_messages=True):
        self.inner = model
        self.service = service
        self.group_id = group_id
        self.agent_id = agent_id
        self.runtime = runtime
        self.include_live_messages = include_live_messages
        self.cursor = 0
        self.human_history = []
        self.lock = threading.RLock()

    def __getattr__(self, name):
        value = getattr(self.inner, name)
        if name in {'complete', 'complete_action', 'complete_structured'}:
            return lambda messages, *args, **kwargs: self._call(name, value, messages, args, kwargs)
        return value

    def _call(self, method, invoke, messages, args, kwargs):
        with self.lock:
            self.runtime.check()
            human = (self.service._model_messages(self.group_id, self.agent_id, self.cursor)
                     if self.include_live_messages else [])
            pending_cursor = human[-1]['sequence'] if human else self.cursor
            self.human_history = list({m['sequence']:m for m in [*self.human_history,*human]}.values())[-20:]
            messages = list(messages)
            if self.human_history:
                messages.append(Message('user', 'Recent human messages and addressed file notices in this group:\n' +
                    '\n'.join(f"[{m['sequence']}] {m['text']}" for m in self.human_history)))
            call_id = uuid.uuid4().hex
            directory = self.service._group_path(self.group_id) / 'files' / 'requests' / call_id
            directory.mkdir(parents=True)
            request = {'method':method, 'agent_id':self.agent_id,
                       'messages':[asdict(m) for m in messages]}
            if method == 'complete_structured' and args:
                request['schema'] = args[0]
            if method == 'complete_action' and args:
                request['tools'] = args[0].names()
            (directory/'request.json').write_text(json.dumps(diagnostics._clean(request),ensure_ascii=False,indent=2),encoding='utf-8')
            attempt = 0
            try:
                while True:
                    self.runtime.check()
                    attempt += 1
                    try:
                        raw = invoke(messages, *args, **kwargs)
                        self.runtime.check()
                        (directory/'response.txt').write_text(diagnostics._clean(raw),encoding='utf-8')
                        self.cursor = pending_cursor
                        self.service._clear_wait(self.group_id, call_id)
                        if attempt > 1:
                            self.service._event(self.group_id, {'kind':'connection_restored','agent_id':self.agent_id,'call_id':call_id})
                        return raw
                    except Exception as exc:
                        if not transient(exc):
                            self.service._clear_wait(self.group_id,call_id)
                            raise
                        delay = min(self.service.retry_max, self.service.retry_initial * 2 ** min(attempt-1,10))
                        failure = dict(kind='waiting_connection',call_id=call_id,agent_id=self.agent_id,
                                       attempt=attempt,retry_in=delay,error_type=type(exc).__name__)
                        (directory/'recovery.json').write_text(json.dumps(failure),encoding='utf-8')
                        self.service._wait(self.group_id,call_id,failure)
                        self.runtime.wake.wait(delay)
                        self.runtime.wake.clear()

            finally:
                self.service._clear_wait(self.group_id,call_id)
