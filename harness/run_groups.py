"""Start the persistent multi-group workbench (no single-goal execution mode)."""
import argparse
import json
from pathlib import Path
import sys
import webbrowser
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from agentevo.groups import GroupService
from agentevo.web import make_server
from agentevo.llm import (
    HKGAILLM,
    RuleLLM,
    deepseek_llm_for_role,
)
from agentevo.mock import make_responder
from agentevo.supervisor import DemoLeadLLM
from agentevo.skill_sync import SkillSyncManager


def build_parser():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path('.agentevo'))
    parser.add_argument('--port',type=int,default=0,help='listen port (default: automatically assigned)')
    parser.add_argument('--concurrent-groups',type=int,default=4)
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--demo',action='store_true',help='use deterministic models; no API key needed')
    parser.add_argument('--backend',choices=('deepseek','hkgai'),default='deepseek')
    parser.add_argument('--model',help='worker model override')
    parser.add_argument('--lead-model',help='Lead model override')
    parser.add_argument('--requests',type=Path,help='optional JSON array of initial groups')
    parser.add_argument('--skills-remote',default='origin')
    parser.add_argument('--skills-branch',default='main')
    parser.add_argument(
        '--skills',
        action='store_true',
        help='sync and inject the shared Skill registry (off by default)',
    )
    parser.add_argument('--no-skill-sync',action='store_true')
    return parser


def parse_args(argv=None):
    return build_parser().parse_args(argv)


def make_skill_sync(args):
    if not args.skills or args.no_skill_sync:
        return None
    manager = SkillSyncManager(
        Path(__file__).resolve().parents[1],
        args.root/'skill-library',
        remote=args.skills_remote,
        branch=args.skills_branch,
    )
    manager.sync(force=True)
    return manager


def main(argv=None):
    parser=build_parser()
    args=parser.parse_args(argv)
    model_factory=None
    if args.demo:
        def model_factory(gid,aid):
            if aid == 'lead':
                return DemoLeadLLM()
            return RuleLLM(make_responder(), name=aid)
    elif args.backend == 'deepseek':
        def model_factory(gid,aid):
            model = (
                args.lead_model
                if aid == 'lead' and args.lead_model
                else args.model or ''
            )
            return deepseek_llm_for_role(aid, model=model)
    else:
        def model_factory(gid,aid):
            model = args.lead_model if aid == 'lead' and args.lead_model else args.model
            return HKGAILLM(model=model or '')
    skill_sync=make_skill_sync(args)
    with GroupService(args.root,max_groups=args.concurrent_groups,model_factory=model_factory,skill_sync=skill_sync) as service:
        server=make_server(service,args.port)
        if args.requests:
            requests=json.loads(args.requests.read_text(encoding='utf-8-sig'))
            if not isinstance(requests,list):parser.error('requests must be an array')
            for request in requests:
                goal = request.pop("goal", None)
                group=service.create_group(**request)
                if not goal:
                    continue
                service.publish_task(group["id"], goal)
                service.start(group['id'])
        url=f'http://127.0.0.1:{server.server_port}/'
        print(f'Open workbench: {url}\nData: {service.root}\nCtrl+C stops the service.',flush=True)
        if not args.no_browser:webbrowser.open(url)
        try:server.serve_forever()
        except KeyboardInterrupt:pass
        finally:server.server_close()
    return 0

if __name__=='__main__':raise SystemExit(main())
