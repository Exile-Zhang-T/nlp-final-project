"""Local UI transport. Domain logic lives in GroupService, not HTTP handlers."""
import json
import secrets
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


def dispatch(service, command):
    action = command['action']
    args = command.get('args', {})
    methods = {'agents':'list_agents','groups':'list_groups','group':'get_group',
               'create':'create_group','publish_task':'publish_task','events':'events','messages':'messages',
               'files':'files','read_file':'read_file','upload':'upload_file',
               'questions':'questions','answer':'answer','retry':'retry',
               'cancel':'cancel','waiting':'waiting','friend':'set_friend',
               'memory':'agent_memory','direct':'list_direct','open_direct':'open_direct',
               'direct_messages':'direct_messages','group_skills':'group_skills',
               'skill_feedback':'skill_feedback','skill_review_draft':'skill_review_draft','context':'agent_context','logs':'logs',
               'skills_status':'skills_status','sync_skills':'sync_skills'}
    if action in methods: return getattr(service,methods[action])(**args)
    if action == 'start':
        service.start(**args)
        return {'started':True}
    if action == 'send_group':
        result, _ = service.send_group(**args)
        return result
    if action == 'send_direct':
        result, _ = service.send_direct(**args)
        return result
    raise ValueError('unknown action')


def make_server(service, port=8765):
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            # Local-only request log; do not print request bodies or session tokens.
            print("[HTTP] " + (fmt % args), file=sys.stderr, flush=True)

        def _reply(self,status,body,kind='application/json; charset=utf-8'):
            if not isinstance(body,bytes): body=json.dumps(body,ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type',kind)
            self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'")
            self.end_headers()
            self.wfile.write(body)

        def _local(self):
            allowed={f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'}
            if self.headers.get('Host') not in allowed: return False
            origin=self.headers.get('Origin')
            return not origin or origin in {'http://'+a for a in allowed}

        def do_GET(self):
            if not self._local():return self._reply(403,{'error':'local origin required'})
            if urlsplit(self.path).path!='/':return self._reply(404,{'error':'not found'})
            html=Path(__file__).with_name('workbench.html').read_text(encoding='utf-8')
            self._reply(200,html.replace('__TOKEN__',token).encode('utf-8'),'text/html; charset=utf-8')

        def do_POST(self):
            if not self._local() or self.headers.get('X-Agentevo-Token')!=token:
                return self._reply(403,{'error':'invalid local session token'})
            if self.path!='/api':return self._reply(404,{'error':'not found'})
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=10*1024*1024:raise ValueError('invalid request size')
                data=json.loads(self.rfile.read(length))
                result=dispatch(service,data)
                self._reply(200,{'result':result})
            except (ValueError,TypeError,KeyError) as exc:
                print(f"[API ERROR] {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
                traceback.print_exc(file=sys.stderr)
                self._reply(400,{'error':str(exc)})
            except Exception as exc:
                print(f"[API ERROR] {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
                traceback.print_exc(file=sys.stderr)
                self._reply(409,{'error':str(exc)})

    return ThreadingHTTPServer(('127.0.0.1',port),Handler)
