#!/usr/bin/env python3
"""WeChat-shaped workbench for the super-agent team.

The page is a chat client, not a dashboard: the group conversation is the
project, direct messages are one-to-one conversations, and the right drawer
exposes the evidence behind the chat (members, tasks, reusable assets and the
evolution trail).

The server is standard-library only. It binds to localhost and is a single-user
workbench, matching the course's "minimal UI" constraint.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agentevo import HKGAILLM, Answer, Question, RuleLLM, build_scenario  # noqa: E402
from agentevo.hitl import HumanChannel  # noqa: E402
from agentevo.mock import make_responder, make_search_backend  # noqa: E402
from agentevo.supervisor import (  # noqa: E402
    DemoLeadLLM,
    SuperTeam,
    default_teammates,
)

STATIC = Path(__file__).resolve().parent / "static"
MAX_BODY_BYTES = 256_000
DM_HISTORY_LIMIT = 40


class UIHumanChannel(HumanChannel):
    """HITL channel that surfaces questions and waits for an explicit reply."""

    name = "ui"
    available = True

    def __init__(self, *, timeout_sec: float = 300.0) -> None:
        self.timeout_sec = timeout_sec
        self.pending: dict[str, dict] = {}
        self.exchanges: list[tuple[Question, Answer]] = []
        self._condition = threading.Condition()
        self._seq = 0

    def ask(self, question: Question) -> Answer:
        with self._condition:
            self._seq += 1
            qid = f"q-{self._seq:04d}"
            row = {
                "id": qid,
                "agent": question.agent_name,
                "task_id": question.task_id,
                "text": question.text,
                "reason": question.reason,
                "critical": question.critical,
                "options": list(question.options),
                "asked_at": datetime.now(timezone.utc).isoformat(),
            }
            self.pending[qid] = {"question": question, "view": row, "answer": None}
            deadline = time.monotonic() + self.timeout_sec
            while self.pending[qid]["answer"] is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    answer = Answer(
                        text="(no answer)",
                        answered_by="interrupted",
                    )
                    break
                self._condition.wait(timeout=min(remaining, 1.0))
            else:
                answer = self.pending[qid]["answer"]
            self.pending.pop(qid, None)
            self.exchanges.append((question, answer))
            return answer

    def answer(self, qid: str, text: str) -> bool:
        text = str(text).strip()
        if not text:
            raise ValueError("answer must not be empty")
        with self._condition:
            row = self.pending.get(qid)
            if row is None:
                return False
            row["answer"] = Answer(text=text, answered_by="human:ui")
            self._condition.notify_all()
            return True

    def pending_view(self) -> list[dict]:
        with self._condition:
            return [dict(row["view"]) for row in self.pending.values()]

    def recent_view(self) -> list[dict]:
        with self._condition:
            return [
                {
                    "agent": question.agent_name,
                    "text": question.text,
                    "reason": question.reason,
                    "answer": answer.text,
                    "answered_by": answer.answered_by,
                }
                for question, answer in self.exchanges[-12:]
            ]


@dataclass
class RunState:
    run_id: str
    goal: str
    status: str = "running"
    started: float = field(default_factory=time.monotonic)
    elapsed: float = 0.0
    events: list[dict] = field(default_factory=list)
    outcome: str | None = None
    error: str | None = None
    promoted: list[dict] = field(default_factory=list)
    artifacts: list[dict] = field(default_factory=list)
    run_dir: str = ""
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add_event(self, event: dict) -> None:
        with self._lock:
            self.events.append(event)
            self.events = self.events[-200:]

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "run_id": self.run_id,
                "goal": self.goal,
                "status": self.status,
                "outcome": self.outcome,
                "error": self.error,
                "elapsed": round(self.elapsed, 2),
                "events": list(self.events),
                "promoted": list(self.promoted),
                "artifacts": list(self.artifacts),
                "run_dir": self.run_dir,
            }


class Workbench:
    """One live scenario, plus the chat projections the UI polls."""

    def __init__(
        self,
        *,
        work_root: Path,
        real_llm: bool = False,
        sandbox: str = "guarded",
        max_steps: int = 12,
        parallel: int = 3,
    ) -> None:
        self.work_root = Path(work_root).expanduser().resolve()
        self.work_root.mkdir(parents=True, exist_ok=True)
        session_id = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.session_id = session_id
        self.base = self.work_root / session_id
        self.real_llm = real_llm
        self.parallel = parallel
        self.max_steps = max_steps
        self.human = UIHumanChannel()
        lead = HKGAILLM() if real_llm else DemoLeadLLM()
        factory = (
            (lambda name: HKGAILLM())
            if real_llm
            else (lambda name: RuleLLM(make_responder(), name=name))
        )
        self.scenario = build_scenario(
            self.base,
            clean=True,
            teammates=default_teammates(),
            lead_llm=lead,
            llm_factory=factory,
            sandbox=sandbox,
            max_steps=max_steps,
            max_members=9,
            human=self.human,
            with_web_tools=True,
            with_execution_tools=True,
            search=make_search_backend(),
            allow_network=False,
            room_compact=0,
            record_human_log=True,
        )
        self.team = SuperTeam(self.scenario, real_llm=real_llm)
        self.worker = self.team.spawn_worker("lead")
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.runs: dict[str, RunState] = {}
        self.active_run_id: str | None = None
        self._run_lock = threading.Lock()
        self.dms: dict[str, list[dict]] = {}
        self.dm_status: dict[str, str] = {}
        self._dm_lock = threading.Lock()
        self._dm_path = self.base / "ui" / "direct_messages.jsonl"
        self._dm_path.parent.mkdir(parents=True, exist_ok=True)
        self._load_dms()
        if not self.scenario.room.transcript():
            self.scenario.room.post(
                "lead",
                "超级 Agent 团队已就位：主控、调研、实现、审查和经验五个固定角色，"
                f"外加一个空白 Worker（{self.worker}）。给我一个目标，或者直接在私信里问某个角色。",
                kind="chat",
            )

    # -- direct messages ---------------------------------------------------
    def _load_dms(self) -> None:
        if not self._dm_path.exists():
            return
        for line in self._dm_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            agent = row.get("agent")
            if agent in self._roster_names():
                self.dms.setdefault(agent, []).append(row)

    def _append_dm(self, row: dict) -> None:
        with self._dm_lock:
            self.dms.setdefault(row["agent"], []).append(row)
            self.dms[row["agent"]] = self.dms[row["agent"]][-DM_HISTORY_LIMIT:]
            with self._dm_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    def send_dm(self, agent: str, text: str) -> dict:
        if agent not in self._roster_names():
            raise ValueError(f"unknown agent: {agent}")
        text = text.strip()
        if not text:
            raise ValueError("message must not be empty")
        row = {
            "agent": agent,
            "from": "human",
            "text": text,
            "at": datetime.now(timezone.utc).isoformat(),
        }
        self._append_dm(row)
        with self._dm_lock:
            self.dm_status[agent] = "thinking"
        threading.Thread(
            target=self._dm_reply, args=(agent, text), daemon=True
        ).start()
        return row

    def _dm_reply(self, agent: str, text: str) -> None:
        try:
            with self._dm_lock:
                history = list(self.dms.get(agent, []))
            reply = self.team.dm_reply(agent, text, history)
            self._append_dm(
                {
                    "agent": agent,
                    "from": "agent",
                    "text": reply["text"],
                    "at": datetime.now(timezone.utc).isoformat(),
                    "context": reply["context"],
                    "recalled": reply["recalled"],
                }
            )
        except Exception as exc:
            self._append_dm(
                {
                    "agent": agent,
                    "from": "agent",
                    "text": f"[私有回复失败] {type(exc).__name__}: {exc}",
                    "at": datetime.now(timezone.utc).isoformat(),
                }
            )
        finally:
            with self._dm_lock:
                self.dm_status.pop(agent, None)

    def send_group(self, text: str) -> dict:
        text = text.strip()
        if not text:
            raise ValueError("message must not be empty")
        message = self.scenario.room.post("human", text, kind="chat")
        return message.as_dict()

    # -- goal runs ---------------------------------------------------------
    def start_run(self, goal: str) -> str:
        goal = goal.strip()
        if not goal:
            raise ValueError("goal must not be empty")
        with self._run_lock:
            if self.active_run_id is not None:
                active = self.runs.get(self.active_run_id)
                if active and active.status == "running":
                    raise ValueError("a goal is already running")
            run = RunState(run_id=uuid.uuid4().hex[:12], goal=goal)
            self.runs[run.run_id] = run
            self.active_run_id = run.run_id
        self.scenario.room.post("human", goal, kind="chat")
        threading.Thread(target=self._execute, args=(run,), daemon=True).start()
        return run.run_id

    def _execute(self, run: RunState) -> None:
        try:
            result = self.scenario.run_goal(
                run.goal,
                parallel=self.parallel,
                max_replans=2,
                on_event=run.add_event,
            )
            promoted = self.team.promote_run(run.goal, result)
            artifacts = []
            for task_id, record in result.tasks.items():
                registered = {
                    item.get("filename"): item
                    for item in record.get("registered_artifacts", [])
                    if isinstance(item, dict)
                }
                for path, content in (record.get("artifacts") or {}).items():
                    meta = registered.get(path, {})
                    artifacts.append(
                        {
                            "task_id": task_id,
                            "name": path,
                            "title": meta.get("title", path),
                            "artifact_id": meta.get("id"),
                            "sha256": meta.get("sha256"),
                            "source": meta.get("source_artifact"),
                            "chars": len(content),
                            "content": content[:5000],
                        }
                    )
            with run._lock:
                run.outcome = result.outcome
                run.status = result.outcome
                run.elapsed = time.monotonic() - run.started
                run.promoted = promoted
                run.artifacts = artifacts
                run.run_dir = result.directory
            if promoted:
                self.scenario.room.post(
                    "curator",
                    f"本轮把 {len(promoted)} 条已验证的正确流程晋升为共享资产；"
                    "固定角色与后续 Worker 都会在相关任务里检索到它们。",
                    kind="system",
                )
        except Exception as exc:
            with run._lock:
                run.status = "error"
                run.error = f"{type(exc).__name__}: {exc}"
                run.elapsed = time.monotonic() - run.started
        finally:
            with self._run_lock:
                if self.active_run_id == run.run_id:
                    self.active_run_id = None

    # -- projections -------------------------------------------------------
    def state(self) -> dict:
        agents = self.team.agent_view()
        titles = {row["name"]: row["title"] for row in agents}
        tasks = []
        for task in self.scenario.team.list_tasks(include_cancelled=True):
            row = task.as_dict()
            row["assignee_title"] = titles.get(task.owner or "", task.owner or "")
            tasks.append(row)
        room = [
            message.as_dict() for message in self.scenario.room.transcript()[-120:]
        ]
        group_messages = self._group_messages(room, titles)
        dms = [
            {
                "agent": name,
                "title": titles.get(name, name),
                "status": self.dm_status.get(name, "idle"),
                "messages": list(self.dms.get(name, [])),
            }
            for name in self._roster_names()
        ]
        episodes = []
        for name, memory in self.scenario.memories.items():
            for episode in memory.episodes()[-12:]:
                episodes.append(
                    {
                        "agent": name,
                        "agent_title": titles.get(name, name),
                        "episode_id": episode.episode_id,
                        "outcome": episode.outcome,
                        "task_family": episode.task_family,
                        "task": episode.task_description[:240],
                        "error": episode.error,
                        "started_at": episode.started_at,
                        "recalled_skills": list(episode.retrieved_skills),
                        "recalled_lessons": list(episode.retrieved_lessons),
                    }
                )
        episodes.sort(key=lambda row: row["started_at"], reverse=True)
        assets = self.asset_payload(titles)
        recent_run = None
        if self.active_run_id and self.active_run_id in self.runs:
            recent_run = self.runs[self.active_run_id].snapshot()
        elif self.runs:
            recent_run = list(self.runs.values())[-1].snapshot()
        artifacts = (recent_run or {}).get("artifacts", [])
        return {
            "session": {
                "id": self.session_id,
                "mode": "real" if self.real_llm else "demo",
                "workspace": str(self.base),
                "started_at": self.started_at,
            },
            "group": {
                "id": "group",
                "name": "NLP 多智能体项目组",
                "member_count": len(agents),
                "messages": group_messages,
            },
            "agents": agents,
            "tasks": tasks,
            "assets": assets,
            "artifacts": artifacts,
            "episodes": episodes[:30],
            "questions": {
                "pending": self._pending_questions(),
                "recent": self.human.recent_view(),
            },
            "dms": dms,
            "run": recent_run,
            "metrics": self._metrics(),
        }

    def _group_messages(self, room: list[dict], titles: dict[str, str]) -> list[dict]:
        rows = []
        for message in room:
            sender = message["sender"]
            kind = message.get("message_kind", "chat")
            if kind == "chat" and sender not in {"human", "lead"} and len(message["content"]) > 1500:
                continue
            rows.append(
                {
                    **message,
                    "sender_title": "我" if sender == "human" else titles.get(sender, sender),
                    "kind": kind,
                }
            )
        return rows

    def _pending_questions(self) -> list[dict]:
        channel = self.scenario.human
        inner = getattr(channel, "inner", channel)
        return inner.pending_view() if hasattr(inner, "pending_view") else []

    def _roster_names(self) -> list[str]:
        return [member.name for member in self.scenario.team.roster()]

    def _private_assets(self, titles: dict[str, str]) -> list[dict]:
        rows = []
        for name, memory in self.scenario.memories.items():
            for skill in memory.skills():
                rows.append(
                    {
                        **skill.as_dict(),
                        "body": skill.body,
                        "scope": "private",
                        "owner": name,
                        "owner_title": titles.get(name, name),
                    }
                )
        return rows

    def asset_payload(self, titles: dict[str, str] | None = None) -> dict:
        titles = titles or {
            agent["name"]: agent["title"] for agent in self.team.agent_view()
        }
        assets = self.team.asset_view()
        assets["private"] = self._private_assets(titles)
        return assets

    def context_view(self, name: str) -> dict:
        """Explain, from live data, what a role would carry into a task.

        This is a bounded preview rather than a dump of the hidden final
        prompt: it uses the same role policy, memory query, retrieved assets
        and room compaction that the agent sees, but omits tool schemas and
        framework boilerplate.
        """
        agents = {agent["name"]: agent for agent in self.team.agent_view()}
        if name not in agents:
            raise ValueError(f"unknown agent: {name}")
        profile = self.team.roles[name]
        memory = self.scenario.memories.get(name)
        episodes = memory.episodes() if memory is not None else []
        last = episodes[-1] if episodes else None
        owned = [
            task
            for task in self.scenario.team.list_tasks(include_cancelled=True)
            if task.owner == name
        ]
        query = (
            last.task_description
            if last is not None
            else owned[-1].details
            if owned
            else profile.mission
        )
        store = memory or self.scenario.shared_memory
        recalled = store.retrieve(
            query, k=profile.memory_top_k, task_family="goal_task"
        )
        asset_text = store.render_for_prompt(recalled) or "(没有召回到相关共享资产)"
        if last is not None:
            task_text = (
                f"{last.episode_id} · {last.outcome}\n"
                f"{last.task_description[:1600]}\n"
                f"工具调用 {last.num_tool_calls} 次 · 重试 {last.num_retries} 次"
            )
        elif owned:
            task = owned[-1]
            task_text = f"{task.task_id} · {task.status}\n{task.details[:1600]}"
        elif name == "lead":
            tasks = self.scenario.team.list_tasks(include_cancelled=True)[-6:]
            task_text = "最近任务图：\n" + "\n".join(
                f"- {task.task_id} [{task.status}] {task.title} → {task.owner or '未分配'}"
                for task in tasks
            ) if tasks else "(还没有任务图；等待人类目标)"
        else:
            task_text = "(还没有分配到这个角色的任务)"
        room_text = (
            self.scenario.room.render_for(name, content_limit=profile.room_chars)
            or "(群聊还没有消息)"
        )
        sections = [
            {
                "id": "role",
                "label": "角色与上下文策略",
                "text": f"{profile.title}\n{profile.mission}\n\n{profile.context_policy}",
            },
            {"id": "task", "label": "最近任务", "text": task_text},
            {"id": "assets", "label": f"召回资产（top {profile.memory_top_k}）", "text": asset_text},
            {"id": "room", "label": f"群聊窗口（最多 {profile.room_chars} 字符）", "text": room_text},
        ]
        budget = profile.room_chars + 2400
        remaining = budget
        for section in sections:
            text = section["text"]
            if len(text) > remaining:
                marker = "… [context budget exhausted]"
                keep = max(0, remaining - len(marker))
                text = (text[:keep].rstrip() + marker) if keep else marker[:remaining]
            section["text"] = text
            section["chars"] = len(text)
            remaining = max(0, remaining - len(text))
        total = sum(section["chars"] for section in sections)
        return {
            "agent": name,
            "title": profile.title,
            "kind": profile.kind,
            "budget_chars": budget,
            "used_chars": total,
            "used_pct": round(min(100.0, total / budget * 100.0), 1),
            "sections": sections,
            "note": "预览只展示角色策略、任务簿、召回资产与群聊窗口；不包含工具 schema 等框架固定开销。",
        }

    def _metrics(self) -> dict:
        overall = self.scenario.metrics.overall()
        finished = [
            run for run in self.runs.values() if run.status != "running"
        ]
        if finished:
            successes = sum(run.status == "success" for run in finished)
            episodes = [
                episode
                for memory in self.scenario.memories.values()
                for episode in memory.episodes()
            ]
            mean_tools = (
                sum(episode.num_tool_calls for episode in episodes) / len(episodes)
                if episodes
                else overall.mean_tool_calls
            )
            return {
                "runs": len(finished),
                "successes": successes,
                "completion_rate": round(successes / len(finished), 4),
                "mean_duration_sec": round(
                    sum(run.elapsed for run in finished) / len(finished), 3
                ),
                "mean_tool_calls": round(mean_tools, 2),
                "human_questions": len(self.human.exchanges),
            }
        return {
            "runs": overall.runs,
            "successes": overall.successes,
            "completion_rate": round(overall.completion_rate, 4),
            "mean_duration_sec": round(overall.mean_duration_sec, 3),
            "mean_tool_calls": round(overall.mean_tool_calls, 2),
            "human_questions": overall.human_questions,
        }


class Handler(BaseHTTPRequestHandler):
    server_version = "agentevo-wechat"
    protocol_version = "HTTP/1.1"
    workbench: Workbench

    def log_message(self, fmt: str, *args: Any) -> None:
        pass

    def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self._send(body, "application/json; charset=utf-8", status)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > MAX_BODY_BYTES:
            raise ValueError("request body too large")
        value = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(value, dict):
            raise ValueError("body must be a JSON object")
        return value

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            if path in {"/", "/index.html"}:
                page = STATIC / "index.html"
                if not page.exists():
                    return self._json({"error": "ui/static/index.html is missing"}, 500)
                return self._send(page.read_bytes(), "text/html; charset=utf-8")
            if path == "/api/health":
                return self._json({"ok": True, "session": self.workbench.session_id})
            if path == "/api/state":
                return self._json(self.workbench.state())
            if path.startswith("/api/agents/") and path.endswith("/context"):
                name = path[len("/api/agents/") : -len("/context")]
                if not name or "/" in name:
                    return self._json({"error": "not found"}, 404)
                return self._json(self.workbench.context_view(name))
            if path.startswith("/static/"):
                name = path.rsplit("/", 1)[-1]
                if "/" in name or ".." in name:
                    return self._json({"error": "not found"}, 404)
                file = STATIC / name
                if not file.exists():
                    return self._json({"error": "not found"}, 404)
                ctype = {
                    ".css": "text/css; charset=utf-8",
                    ".js": "text/javascript; charset=utf-8",
                }.get(file.suffix, "application/octet-stream")
                return self._send(file.read_bytes(), ctype)
            self._json({"error": "not found"}, 404)
        except Exception as exc:
            self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            payload = self._body()
            if path == "/api/runs":
                run_id = self.workbench.start_run(str(payload.get("goal", "")))
                return self._json({"run_id": run_id}, 202)
            if path == "/api/messages":
                target = str(payload.get("target", "group"))
                text = str(payload.get("text", ""))
                if target == "group":
                    return self._json({"message": self.workbench.send_group(text)}, 201)
                return self._json(
                    {"message": self.workbench.send_dm(target, text)}, 201
                )
            if path == "/api/assets/feedback":
                kind = str(payload.get("kind", ""))
                item_id = str(payload.get("id", ""))
                success = payload.get("success")
                if type(success) is not bool:
                    raise ValueError("success must be a boolean")
                item = self.workbench.team.record_asset_feedback(
                    kind, item_id, success=success
                )
                assets = self.workbench.asset_payload()
                return self._json({"ok": True, "item": item, "assets": assets})
            if path.startswith("/api/questions/"):
                qid = path.rsplit("/", 1)[-1]
                ok = self.workbench.human.answer(qid, str(payload.get("text", "")))
                if not ok:
                    return self._json({"error": "no such pending question"}, 404)
                return self._json({"ok": True})
            if path == "/api/workers":
                parent = str(payload.get("parent", "lead"))
                name = self.workbench.team.spawn_worker(parent)
                return self._json({"agent": name}, 201)
            self._json({"error": "not found"}, 404)
        except json.JSONDecodeError:
            self._json({"error": "body is not valid JSON"}, 400)
        except ValueError as exc:
            self._json({"error": str(exc)}, 409)
        except Exception as exc:
            self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)


def make_server(
    *, host: str, port: int, workbench: Workbench
) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"workbench": workbench})
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--work-dir", type=Path, default=ROOT / ".ui-runs"
    )
    parser.add_argument(
        "--sandbox", default="guarded", help="guarded/docker (both select the reusable Docker runtime)"
    )
    parser.add_argument(
        "--real",
        action="store_true",
        help="use HKGAI instead of the deterministic demo model",
    )
    parser.add_argument("--max-steps", type=int, default=12)
    parser.add_argument("--parallel", type=int, default=3)
    args = parser.parse_args(argv)
    workbench = Workbench(
        work_root=args.work_dir,
        real_llm=args.real,
        sandbox=args.sandbox,
        max_steps=args.max_steps,
        parallel=args.parallel,
    )
    server = make_server(host=args.host, port=args.port, workbench=workbench)
    url = f"http://{args.host}:{server.server_address[1]}/"
    print(f"agentevo WeChat UI -> {url}")
    print(f"mode: {'HKGAI' if args.real else 'demo'}  workspace: {workbench.base}")
    print("Ctrl-C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()
        workbench.scenario.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
