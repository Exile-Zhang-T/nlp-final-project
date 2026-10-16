"""Expose agentevo's memory and evolution to an external agent host over MCP.

`dsh` (DeepSeek Harness) ships an MCP client, so the cheapest real integration
is not a Cordis plugin in TypeScript but a **Model Context Protocol server**
that dsh mounts like any other tool provider. That is a deliberate choice:

* MCP is the cross-vendor standard for exactly this job, so the same server
  works with dsh, Claude Code, Codex, or anything else that speaks it;
* it keeps the memory/evolution code in Python, where it already lives and is
  already tested, instead of re-implementing it in the host's language;
* the host can be swapped without touching the memory layer, which is the same
  "framework-independent core" argument the architecture rests on.

The server is deliberately narrow. It exposes *memory and evolution*, not the
sandbox or the file tools: the host already has those, and re-exposing them
would create two competing notions of a workspace.

Protocol: JSON-RPC 2.0, one object per line, over stdin/stdout, per the MCP
stdio transport. Implemented against the standard library only so it can be
launched by any host without an install step.

Run it directly to check it by hand::

    python -m agentevo.mcp_server --root /tmp/agentevo-memory
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable, TextIO

from . import __version__
from .evolution import Evolver
from .memory import AgentMemory, Episode

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "agentevo-memory"


def tool_definitions() -> list[dict]:
    """The MCP tool catalogue, with JSON Schemas for each input."""
    return [
        {
            "name": "memory_retrieve",
            "description": (
                "Return the lessons and skills an agent should consult before "
                "starting a task. Ranked by TF-IDF similarity times the "
                "experience's measured success rate, scoped to the task family."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "agent_id": {"type": "string"},
                    "task_description": {"type": "string"},
                    "task_family": {"type": "string"},
                    "k": {"type": "integer", "minimum": 1, "maximum": 20, "default": 3},
                },
                "required": ["agent_id", "task_description"],
            },
        },
        {
            "name": "memory_record_episode",
            "description": (
                "Record what an agent just did, so it can be distilled into "
                "reusable experience later."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "agent_id": {"type": "string"},
                    "task_id": {"type": "string"},
                    "task_family": {"type": "string"},
                    "task_description": {"type": "string"},
                    "outcome": {"type": "string", "enum": ["success", "partial", "failure"]},
                    "score": {"type": "number"},
                    "duration_sec": {"type": "number"},
                    "num_tool_calls": {"type": "integer"},
                    "num_retries": {"type": "integer"},
                    "tool_calls": {"type": "array", "items": {"type": "object"}},
                    "artifacts": {"type": "array", "items": {"type": "string"}},
                    "error": {"type": "string"},
                },
                "required": ["agent_id", "task_id", "task_family", "outcome"],
            },
        },
        {
            "name": "memory_feedback",
            "description": (
                "Report whether a retrieved lesson actually helped. This is what "
                "lets the store retire advice that does not work."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "agent_id": {"type": "string"},
                    "lesson_id": {"type": "string"},
                    "success": {"type": "boolean"},
                },
                "required": ["agent_id", "lesson_id", "success"],
            },
        },
        {
            "name": "evolution_distill",
            "description": (
                "Distil recent episodes for a task family into reusable lessons "
                "and, when a procedure has succeeded repeatedly, a skill."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "agent_id": {"type": "string"},
                    "task_family": {"type": "string"},
                },
                "required": ["agent_id", "task_family"],
            },
        },
        {
            "name": "memory_stats",
            "description": "How much an agent has learned: episodes, lessons, skills, families.",
            "inputSchema": {
                "type": "object",
                "properties": {"agent_id": {"type": "string"}},
                "required": ["agent_id"],
            },
        },
    ]


class MemoryServer:
    """Implements the MCP surface over a directory of agent memory stores."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._cache: dict[str, AgentMemory] = {}

    def memory(self, agent_id: str) -> AgentMemory:
        """The store for one agent, refusing ids that leave the root.

        ``agent_id`` is untrusted input from a *remote* client, and it used to
        be joined to the root and resolved with no check at all. Measured
        consequences of that: ``{"agent_id": "../other"}`` returned a peer
        agent's lessons, an absolute id such as ``/tmp/somewhere`` created
        ``episodes.jsonl`` and ``skills/`` anywhere the server process could
        write, and ``../../../../Users/<name>`` was accepted as a store. The
        MCP surface is the one place in this project where the caller is not
        the local harness, so it is the one place that has to validate.
        """
        key = str(agent_id)
        if key not in self._cache:
            self._cache[key] = AgentMemory(key, self._store_path(key))
        return self._cache[key]

    def _store_path(self, agent_id: str) -> Path:
        """Resolve ``agent_id`` to a directory strictly inside the root."""
        if not agent_id or agent_id != agent_id.strip():
            raise ValueError(f"agent_id must be a non-empty plain name: {agent_id!r}")
        if agent_id in {".", ".."} or "/" in agent_id or "\\" in agent_id:
            raise ValueError(
                f"agent_id must not be a path or contain a separator: {agent_id!r}"
            )
        candidate = (self.root / agent_id).resolve()
        # Defence in depth: even if a separator slipped through, the resolved
        # path still has to be a child of the root.
        if candidate == self.root or not candidate.is_relative_to(self.root):
            raise ValueError(
                f"agent_id {agent_id!r} resolves outside the memory root"
            )
        return candidate

    # -- tool implementations ---------------------------------------------
    def memory_retrieve(self, args: dict) -> str:
        memory = self.memory(str(args["agent_id"]))
        recalled = memory.retrieve(
            str(args["task_description"]),
            k=int(args.get("k", 3)),
            task_family=args.get("task_family") or None,
        )
        if not recalled:
            return "no relevant experience yet"
        return "\n".join(
            f"[{item.kind} {item.ref_id}] score={item.score:.3f} "
            f"(sim {item.similarity:.3f} x weight {item.weight:.3f})\n  {item.text}"
            for item in recalled
        )

    def memory_record_episode(self, args: dict) -> str:
        memory = self.memory(str(args["agent_id"]))
        episode = Episode(
            episode_id="",
            agent_id=str(args["agent_id"]),
            task_id=str(args["task_id"]),
            task_family=str(args["task_family"]),
            task_description=str(args.get("task_description", "")),
            outcome=str(args["outcome"]),  # type: ignore[arg-type]
            score=float(args.get("score", 1.0 if args["outcome"] == "success" else 0.0)),
            duration_sec=float(args.get("duration_sec", 0.0)),
            num_tool_calls=int(args.get("num_tool_calls", 0)),
            num_retries=int(args.get("num_retries", 0)),
            tool_calls=list(args.get("tool_calls", [])),
            artifacts=list(args.get("artifacts", [])),
            error=args.get("error"),
        )
        memory.record_episode(episode)
        return f"recorded {episode.episode_id} for {args['agent_id']}"

    def memory_feedback(self, args: dict) -> str:
        memory = self.memory(str(args["agent_id"]))
        lesson = memory.record_feedback(
            str(args["lesson_id"]), success=bool(args["success"])
        )
        return (
            f"{lesson.lesson_id}: used={lesson.used_count} "
            f"success={lesson.success_count} weight={lesson.weight:.3f} "
            f"status={lesson.status}"
        )

    def evolution_distill(self, args: dict) -> str:
        memory = self.memory(str(args["agent_id"]))
        outcome = Evolver(memory).distill(str(args["task_family"]))
        return outcome.summary()

    def memory_stats(self, args: dict) -> str:
        return json.dumps(self.memory(str(args["agent_id"])).stats(), ensure_ascii=False)

    # -- JSON-RPC ----------------------------------------------------------
    def handle(self, request: dict) -> dict | None:
        """Dispatch one JSON-RPC request. ``None`` means "no reply" (notification)."""
        method = request.get("method")
        request_id = request.get("id")
        params = request.get("params") or {}

        if method == "initialize":
            return _result(
                request_id,
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": SERVER_NAME, "version": __version__},
                },
            )

        if method in {"notifications/initialized", "initialized"}:
            return None

        if method == "ping":
            return _result(request_id, {})

        if method == "tools/list":
            return _result(request_id, {"tools": tool_definitions()})

        if method == "tools/call":
            name = str(params.get("name", ""))
            arguments = params.get("arguments") or {}
            handler: Callable[[dict], str] | None = getattr(self, name, None)
            if name not in {t["name"] for t in tool_definitions()} or handler is None:
                return _error(request_id, -32602, f"unknown tool {name!r}")
            try:
                text = handler(arguments)
            except Exception as exc:
                # A tool failure is reported as content, not as a protocol
                # error, so the host's model can read it and adapt.
                return _result(
                    request_id,
                    {
                        "content": [{"type": "text", "text": f"error: {exc}"}],
                        "isError": True,
                    },
                )
            return _result(
                request_id, {"content": [{"type": "text", "text": text}]}
            )

        return _error(request_id, -32601, f"method not found: {method}")

    # -- transport ---------------------------------------------------------
    def serve(self, stdin: TextIO, stdout: TextIO) -> None:
        """Read newline-delimited JSON-RPC until stdin closes."""
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            try:
                request = json.loads(line)
            except json.JSONDecodeError:
                _write(stdout, _error(None, -32700, "parse error"))
                continue

            if isinstance(request, list):
                batch = [self.handle(item) for item in request]
                replies = [reply for reply in batch if reply is not None]
                if replies:
                    _write(stdout, replies)
                continue

            reply = self.handle(request)
            if reply is not None:
                _write(stdout, reply)


def _result(request_id: Any, payload: dict) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": payload}


def _error(request_id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _write(stdout: TextIO, payload: Any) -> None:
    stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.home() / ".agentevo" / "memory",
        help="directory holding one memory store per agent id",
    )
    args = parser.parse_args(argv)
    MemoryServer(args.root).serve(sys.stdin, sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
