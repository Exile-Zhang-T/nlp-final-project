"""Explicitly approved procedural skills and runtime team expansion."""
import json
import re
from .hitl import Question
from .orchestrator import LEAD_NAME
from .journal import append_line
from .evolution import Evolver


def prepare_change(scenario, proposal):
    if proposal is None:
        return None
    if isinstance(proposal, dict) and proposal.get("action") == "invite":
        if set(proposal) != {"action", "agent", "reason", "friend_id"} or not all(
                isinstance(v, str) and v.strip() for v in proposal.values()):
            raise ValueError("invite requires agent, reason and friend_id")
        if not any(p["id"] == proposal["friend_id"] and p["name"] == proposal["agent"]
                   for p in scenario.available_friends()):
            raise ValueError("choose an available friend with matching id and name")
        if scenario.invite_friend is None or len(scenario.team.roster()) >= scenario.team.max_members:
            raise ValueError("cannot invite another member")
        return dict(proposal)
    if not isinstance(proposal, dict) or set(proposal) != {"action", "agent", "reason", "skill", "procedure"}:
        raise ValueError("team_change requires action, agent, reason, skill, procedure")
    p = dict(proposal)
    if any(not isinstance(v, str) or not v.strip() for v in p.values()):
        raise ValueError("team_change fields must be nonempty strings")
    if p["action"] not in {"create", "add_skill"}:
        raise ValueError("unsupported team change")
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", p["agent"]) or p["agent"] == LEAD_NAME:
        raise ValueError("invalid agent name")
    if len(p["procedure"]) > 4000 or len(p["skill"]) > 80 or len(p["reason"]) > 1000:
        raise ValueError("capability proposal exceeds limits")
    if p["action"] == "create":
        if any(friend["name"] == p["agent"] for friend in scenario.available_friends()):
            raise ValueError("invite the existing friend with this name")
        if p["agent"] in {m.name for m in scenario.team.roster()}:
            raise ValueError("agent already exists")
        if len(scenario.team.roster()) >= scenario.team.max_members:
            raise ValueError("team capacity reached")
        if scenario.create_member is None:
            raise ValueError("member factory unavailable")
    elif p["agent"] not in scenario.agents:
        raise ValueError("unknown skill recipient")
    return p


def apply_change(scenario, proposal):
    """Called only after graph validation and with no workers running."""
    if proposal is None:
        return
    from .goals import ClarificationRequired
    p = prepare_change(scenario, proposal)
    if p["action"] == "invite":
        scenario.invite_friend(p["friend_id"])
        scenario.evolver._evolvers[p["agent"]] = Evolver(scenario.agents[p["agent"]].memory)
        scenario.room.post(LEAD_NAME, f"已邀请好友 {p['agent']} 加入群聊。{p['reason']}", kind="system")
        return
    text = "请确认成员能力变更（不会增加工具或网络权限）：\n" + json.dumps(p, ensure_ascii=False, indent=2)
    scenario.room.post(LEAD_NAME, text, kind="system")
    channel = scenario.human
    if not getattr(channel, "available", True):
        raise ClarificationRequired(text)
    # An exhausted scripted channel must not manufacture consent from its default.
    inner = getattr(channel, "inner", channel)
    if getattr(inner, "name", "") == "scripted" and not inner.replies:
        raise ClarificationRequired("No explicit approval available")
    answer = channel.ask(Question(LEAD_NAME, "team_change", text,
        options=("yes", "no"), reason=p["reason"], critical=True))
    approved = (answer.answered_by not in {"system-default", "interrupted"}
                and answer.text.strip().lower() in {"yes", "y", "approve", "同意", "确认"})
    append_line(scenario.base_dir / "human" / "capability-approvals.jsonl",
                {"proposal": p, "answer": answer.text, "approved": approved})
    scenario.room.post("human", answer.text.strip() or "（未提供明确答复）", kind="chat")
    if not approved:
        raise ClarificationRequired("Capability change not approved; no changes applied")
    if p["action"] == "create":
        scenario.create_member(p["agent"], (p["skill"],))
        scenario.evolver._evolvers[p["agent"]] = Evolver(scenario.agents[p["agent"]].memory)
    agent = scenario.agents[p["agent"]]
    # Store locally, not in shared proven-knowledge storage. Evidence accrues later.
    scenario.memories[p["agent"]].add_skill(p["skill"], task_family="goal_task",
        body=p["procedure"], agent_roles=(p["agent"],))
    agent.system_note += "\nHuman-approved procedure (not yet independently validated):\n" + p["procedure"]
    observer = getattr(scenario, "on_capability_change", None)
    if observer is not None:
        observer(p)
    scenario.room.post(LEAD_NAME, f"已应用确认的能力变更：{p['agent']} / {p['skill']}。", kind="system")
