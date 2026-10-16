#!/usr/bin/env python3
"""A small local web UI for agentevo.

Run it and open the URL it prints::

    python ui/server.py
    python ui/server.py --port 8765 --work-dir /tmp/agentevo-ui

Why it looks like this:

* **Standard library only.** The project has no runtime dependencies and that
  is a property worth keeping; a UI that pulls in Flask to render a few tables
  would be the first crack in it. `http.server` plus one static page is enough.
* **Localhost, one user.** It runs agent-issued commands on this machine, so it
  binds to 127.0.0.1 and has no authentication. It is a workbench, not a
  service.
* **One sub-task at a time.** The orchestrator can run a whole task list in one
  call, but then nothing is observable until it finishes. Running the specs
  one at a time produces byte-identical outcomes (verified over the demo
  family) and lets the page show the team working.
* **The human is scripted.** Every question is auto-answered so the page never
  blocks; each exchange is shown, labelled, rather than dressed up as a real
  operator.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agentevo import build_scenario, load_dev_set  # noqa: E402
from agentevo.hitl import ScriptedChannel  # noqa: E402
from agentevo.mock import make_search_backend  # noqa: E402
from agentevo.sandbox import describe_backends  # noqa: E402
from agentevo.tools import tool_inventory  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"

#: A run may not exceed these. The values are the UI's contract with the core,
#: not security boundaries -- the workbench is local and single-user -- but a
#: bounded request keeps a stray click from starting a forty-task docker run.
MAX_TASKS_PER_RUN = 12
MAX_STEPS_BOUNDS = (1, 40)
ALLOWED_SANDBOXES = ("guarded", "seatbelt", "subprocess", "docker", "auto")

#: A trickle between sub-tasks so the page can show them landing. The mock model
#: answers in under a millisecond, which makes an unpaced run a single flicker.
DEFAULT_PACE_SEC = 0.35


# ---------------------------------------------------------------------------
# views
# ---------------------------------------------------------------------------
def _step_view(step: Any) -> dict:
    result = step.result
    return {
        "task_id": step.step.title,
        "family": step.step.family,
        "description": step.step.description,
        "owner": step.step.owner,
        "status": step.task_status,
        "outcome": result.outcome if result else None,
        "tools": result.num_tool_calls if result else 0,
        "duration": round(result.duration_sec, 4) if result else 0.0,
        "error": result.error if result else None,
        "recalled": [
            {
                "ref_id": item.ref_id,
                "kind": item.kind,
                "text": item.text,
                "score": item.score,
                "similarity": item.similarity,
                "weight": item.weight,
            }
            for item in (result.recalled if result else [])
        ],
        "invocations": [
            {
                "tool": call.tool,
                "ok": call.ok,
                "args": call.args,
                "output": (call.output or "")[:600],
                "error": call.error,
            }
            for call in (result.invocations if result else [])
        ],
    }


def _memory_view(scenario: Any) -> dict:
    view: dict[str, dict] = {}
    for name, memory in scenario.memories.items():
        stats = memory.stats()
        view[name] = {
            "episodes": stats["episodes"],
            "lessons_active": stats["lessons_active"],
            "lessons_total": stats["lessons_total"],
            "skills_total": stats["skills_total"],
            "families": stats["families"],
            "lessons": [
                {
                    "lesson_id": lesson.lesson_id,
                    "statement": lesson.statement,
                    "status": lesson.status,
                    "kind": lesson.kind,
                    "family": lesson.task_family,
                    "weight": round(lesson.weight, 3),
                    "used": lesson.used_count,
                    "success": lesson.success_count,
                }
                for lesson in memory.lessons()
            ],
        }
    return view


def _metrics_view(scenario: Any) -> dict:
    overall = scenario.metrics.overall()
    return {
        "runs": overall.runs,
        "successes": overall.successes,
        "completion_rate": round(overall.completion_rate, 4),
        "mean_tool_calls": round(overall.mean_tool_calls, 3),
        "mean_duration_sec": round(overall.mean_duration_sec, 5),
        "human_questions": overall.human_questions,
        "runs_with_recall": overall.runs_with_recall,
        "mean_recalled": round(overall.mean_recalled, 3),
    }


def _questions_view(scenario: Any) -> list[dict]:
    exchanges = getattr(scenario.human, "exchanges", [])
    return [
        {
            "agent": question.agent_name,
            "task_id": question.task_id,
            "text": question.text,
            "reason": question.reason,
            "critical": question.critical,
            "answer": answer.text,
        }
        for question, answer in exchanges
    ]


# ---------------------------------------------------------------------------
# run registry
# ---------------------------------------------------------------------------
@dataclass
class RunState:
    run_id: str
    task_ids: list[str]
    options: dict
    work_dir: str
    status: str = "running"          # running | done | error
    completed: int = 0
    total: int = 0
    steps: list[dict] = field(default_factory=list)
    room: list[dict] = field(default_factory=list)
    board: list[dict] = field(default_factory=list)
    roster: list[dict] = field(default_factory=list)
    memory: dict = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)
    questions: list[dict] = field(default_factory=list)
    sanitised: list[str] = field(default_factory=list)
    goal_summary: str = ""
    error: str | None = None
    elapsed: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "run_id": self.run_id,
                "status": self.status,
                "completed": self.completed,
                "total": self.total,
                "steps": list(self.steps),
                "room": list(self.room),
                "board": list(self.board),
                "roster": list(self.roster),
                "memory": self.memory,
                "metrics": self.metrics,
                "questions": list(self.questions),
                "sanitised": list(self.sanitised),
                "goal_summary": self.goal_summary,
                "error": self.error,
                "work_dir": self.work_dir,
                "elapsed": round(self.elapsed, 3),
                "options": dict(self.options),
            }


class RunRegistry:
    """Starts runs in a thread and keeps their last snapshot for polling."""

    def __init__(self, *, work_dir: Path, pace_sec: float = DEFAULT_PACE_SEC) -> None:
        self.work_dir = Path(work_dir).expanduser().resolve()
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.pace_sec = pace_sec
        self._runs: dict[str, RunState] = {}
        self._lock = threading.Lock()
        self._tasks = {spec.task_id: spec for spec in load_dev_set("all")}

    # -- catalogue ---------------------------------------------------------
    def options(self) -> dict:
        families: dict[str, list[dict]] = {}
        for spec in load_dev_set("core"):
            families.setdefault(spec.family, []).append(
                {"task_id": spec.task_id, "description": spec.description}
            )
        demonstration = [
            spec.task_id for spec in load_dev_set("core")
            if spec.family == "data_extraction"
        ]
        return {
            "tools": tool_inventory(),
            "sandboxes": describe_backends(),
            "families": [
                {"name": name, "tasks": tasks} for name, tasks in families.items()
            ],
            "defaults": {
                "task_ids": demonstration,
                "memory": True,
                "sandbox": "guarded",
                "distill_every": 1,
                "max_steps": 12,
                "goal": "Write the notes",
            },
            "limits": {"max_tasks_per_run": MAX_TASKS_PER_RUN},
            "notes": [
                "The model is a deterministic mock: same input, same output, no API key.",
                "The human channel is scripted and auto-answers, so the page never blocks.",
                f"Runs are written under {self.work_dir}.",
            ],
        }

    # -- lifecycle ---------------------------------------------------------
    def start(self, request: dict) -> str:
        task_ids, options = self._validate(request)
        run_id = uuid.uuid4().hex[:12]
        state = RunState(
            run_id=run_id,
            task_ids=task_ids,
            options=options,
            work_dir=str(self.work_dir / run_id),
            total=len(task_ids),
        )
        with self._lock:
            self._runs[run_id] = state
        threading.Thread(
            target=self._execute, args=(state,), daemon=True
        ).start()
        return run_id

    def snapshot(self, run_id: str) -> dict | None:
        with self._lock:
            state = self._runs.get(run_id)
        return state.snapshot() if state is not None else None

    # -- validation --------------------------------------------------------
    def _validate(self, request: dict) -> tuple[list[str], dict]:
        if not isinstance(request, dict):
            raise ValueError("body must be a JSON object")

        raw_ids = request.get("task_ids")
        if not isinstance(raw_ids, list) or not raw_ids:
            raise ValueError("task_ids must be a non-empty list")
        task_ids: list[str] = []
        for item in raw_ids:
            name = str(item)
            if name not in self._tasks:
                raise ValueError(f"unknown task id: {name!r}")
            if name not in task_ids:
                task_ids.append(name)
        if len(task_ids) > MAX_TASKS_PER_RUN:
            raise ValueError(
                f"at most {MAX_TASKS_PER_RUN} tasks per run, got {len(task_ids)}"
            )

        sandbox = str(request.get("sandbox", "guarded"))
        if sandbox not in ALLOWED_SANDBOXES:
            raise ValueError(f"unknown sandbox {sandbox!r}")

        low, high = MAX_STEPS_BOUNDS
        try:
            max_steps = int(request.get("max_steps", 12))
        except (TypeError, ValueError):
            raise ValueError("max_steps must be an integer") from None
        if not low <= max_steps <= high:
            raise ValueError(f"max_steps must be between {low} and {high}")

        try:
            distill_every = int(request.get("distill_every", 1))
        except (TypeError, ValueError):
            raise ValueError("distill_every must be an integer") from None
        if not 0 <= distill_every <= 5:
            raise ValueError("distill_every must be between 0 and 5")

        goal = str(request.get("goal", "")).strip()[:200]
        return task_ids, {
            "memory": bool(request.get("memory", True)),
            "sandbox": sandbox,
            "max_steps": max_steps,
            "distill_every": distill_every,
            "goal": goal or "Complete the selected tasks",
        }

    # -- the run -----------------------------------------------------------
    def _execute(self, state: RunState) -> None:
        started = time.monotonic()
        options = state.options
        try:
            scenario = build_scenario(
                state.work_dir,
                use_memory=options["memory"],
                sandbox=options["sandbox"],
                max_steps=options["max_steps"],
                # A scripted human so the page never blocks on stdin; every
                # exchange is surfaced rather than hidden.
                human=ScriptedChannel(default="yes"),
                record_human_log=True,
                with_web_tools=True,
                search=make_search_backend(),
                allow_network=True,
            )
            self._publish(state, scenario, started)

            summaries: list[str] = []
            for task_id in state.task_ids:
                spec = self._tasks[task_id]
                goal = scenario.run_specs(
                    [spec],
                    run_label="ui",
                    goal=options["goal"],
                    distill_every=options["distill_every"],
                )
                with state._lock:
                    if goal.steps:
                        state.steps.append(_step_view(goal.steps[0]))
                    state.completed += 1
                    if not summaries:
                        state.goal_summary = goal.summary
                    summaries.append(goal.summary)
                self._publish(state, scenario, started)
                if self.pace_sec:
                    time.sleep(self.pace_sec)

            with state._lock:
                state.status = "done"
                state.elapsed = time.monotonic() - started
        except Exception as exc:  # a failed run is reported, not swallowed
            with state._lock:
                state.status = "error"
                state.error = f"{type(exc).__name__}: {exc}"
                state.elapsed = time.monotonic() - started

    def _publish(self, state: RunState, scenario: Any, started: float) -> None:
        """Refresh the snapshot the page polls."""
        roster = [
            {
                "name": member.name,
                "role": member.role,
                "skills": list(member.skills),
                "status": member.status,
            }
            for member in scenario.team.roster()
        ]
        board = [task.as_dict() for task in scenario.team.list_tasks(include_cancelled=True)]
        room = [message.as_dict() for message in scenario.room.transcript()]
        memory = _memory_view(scenario)
        metrics = _metrics_view(scenario)
        questions = _questions_view(scenario)
        with state._lock:
            state.roster = roster
            state.board = board
            state.room = room
            state.memory = memory
            state.metrics = metrics
            state.questions = questions
            state.sanitised = [
                name
                for name, workspace in scenario.registry.all().items()
                if workspace.escape_count
            ]
            state.elapsed = time.monotonic() - started


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "agentevo-ui"
    protocol_version = "HTTP/1.1"

    registry: RunRegistry  # set on the server subclass

    def log_message(self, fmt: str, *args: Any) -> None:  # keep stdout readable
        pass

    # -- helpers -----------------------------------------------------------
    def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self._send(body, "application/json; charset=utf-8", status)

    # -- routes ------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 - name fixed by BaseHTTPRequestHandler
        path = urlparse(self.path).path
        if path in {"/", "/index.html"}:
            page = STATIC / "index.html"
            if not page.exists():  # pragma: no cover - packaging accident
                return self._send_json({"error": "ui/static/index.html is missing"}, 500)
            return self._send(page.read_bytes(), "text/html; charset=utf-8")
        if path == "/api/options":
            return self._send_json(self.registry.options())
        if path.startswith("/api/runs/"):
            snapshot = self.registry.snapshot(path.rsplit("/", 1)[-1])
            if snapshot is None:
                return self._send_json({"error": "no such run"}, 404)
            return self._send_json(snapshot)
        self._send_json({"error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802 - name fixed by BaseHTTPRequestHandler
        if urlparse(self.path).path != "/api/runs":
            return self._send_json({"error": "not found"}, 404)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length) or b"{}")
            run_id = self.registry.start(payload)
        except ValueError as exc:
            return self._send_json({"error": str(exc)}, 400)
        except json.JSONDecodeError:
            return self._send_json({"error": "body is not valid JSON"}, 400)
        self._send_json({"run_id": run_id}, 202)


def make_server(
    *, host: str, port: int, registry: RunRegistry
) -> ThreadingHTTPServer:
    """Bind the handler to a registry. Exposed so tests can use port 0."""
    handler = type("BoundHandler", (Handler,), {"registry": registry})
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=ROOT / ".ui-runs",
        help="where each run's workspaces and memory are written",
    )
    parser.add_argument(
        "--pace",
        type=float,
        default=DEFAULT_PACE_SEC,
        help="seconds between sub-tasks, so the page can show them land",
    )
    args = parser.parse_args(argv)

    registry = RunRegistry(work_dir=args.work_dir, pace_sec=args.pace)
    server = make_server(host=args.host, port=args.port, registry=registry)
    url = f"http://{args.host}:{server.server_address[1]}/"
    print(f"agentevo UI  ->  {url}")
    print(f"runs land in  ->  {registry.work_dir}")
    print("Ctrl-C to stop. The model is the deterministic mock; no API key needed.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
