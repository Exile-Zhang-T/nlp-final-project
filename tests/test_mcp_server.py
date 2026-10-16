"""MCP server tests: protocol conformance and the memory surface."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from agentevo.mcp_server import PROTOCOL_VERSION, MemoryServer, tool_definitions


@pytest.fixture()
def server(tmp_path: Path) -> MemoryServer:
    return MemoryServer(tmp_path / "memory")


def call(server: MemoryServer, method: str, params: dict | None = None, id_: int = 1):
    return server.handle(
        {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}
    )


def call_tool(server: MemoryServer, name: str, arguments: dict, id_: int = 1) -> dict:
    reply = call(server, "tools/call", {"name": name, "arguments": arguments}, id_)
    assert "result" in reply, reply
    return reply["result"]


# ---------------------------------------------------------------------------
# protocol
# ---------------------------------------------------------------------------
def test_initialize_reports_a_protocol_version(server: MemoryServer) -> None:
    reply = call(server, "initialize")
    assert reply["result"]["protocolVersion"] == PROTOCOL_VERSION
    assert reply["result"]["serverInfo"]["name"] == "agentevo-memory"
    assert "tools" in reply["result"]["capabilities"]


def test_initialized_notification_gets_no_reply(server: MemoryServer) -> None:
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_unknown_method_is_a_protocol_error(server: MemoryServer) -> None:
    reply = call(server, "does/not/exist")
    assert reply["error"]["code"] == -32601


def test_unknown_tool_is_an_invalid_params_error(server: MemoryServer) -> None:
    reply = call(server, "tools/call", {"name": "nope", "arguments": {}})
    assert reply["error"]["code"] == -32602


def test_tools_list_has_schemas(server: MemoryServer) -> None:
    reply = call(server, "tools/list")
    tools = reply["result"]["tools"]
    assert len(tools) == 5
    for tool in tools:
        assert tool["name"] and tool["description"]
        schema = tool["inputSchema"]
        assert schema["type"] == "object"
        assert schema["properties"]
        assert schema["required"], f"{tool['name']} should declare required fields"


def test_ping(server: MemoryServer) -> None:
    assert call(server, "ping")["result"] == {}


# ---------------------------------------------------------------------------
# the memory surface
# ---------------------------------------------------------------------------
def test_record_then_retrieve(server: MemoryServer) -> None:
    for index, outcome in enumerate(("failure", "failure", "success"), start=1):
        call_tool(
            server,
            "memory_record_episode",
            {
                "agent_id": "alice",
                "task_id": f"t{index}",
                "task_family": "note_taking",
                "task_description": "write structured notes about retrieval",
                "outcome": outcome,
                "tool_calls": [{"tool": "write_file"}],
            },
        )
    distill = call_tool(
        server, "evolution_distill", {"agent_id": "alice", "task_family": "note_taking"}
    )
    assert "lesson" in distill["content"][0]["text"]

    recall = call_tool(
        server,
        "memory_retrieve",
        {
            "agent_id": "alice",
            "task_description": "write structured notes about retrieval",
            "task_family": "note_taking",
        },
    )
    assert "ls-0001" in recall["content"][0]["text"]


def test_retrieve_before_anything_is_learned(server: MemoryServer) -> None:
    reply = call_tool(
        server, "memory_retrieve", {"agent_id": "nobody", "task_description": "anything"}
    )
    assert "no relevant experience" in reply["content"][0]["text"]


def test_feedback_moves_the_weight(server: MemoryServer) -> None:
    # Distillation needs the family's repeat threshold, so record three.
    for index in range(3):
        call_tool(
            server,
            "memory_record_episode",
            {
                "agent_id": "a",
                "task_id": f"t{index}",
                "task_family": "f",
                "outcome": "success",
                "tool_calls": [{"tool": "write_file"}],
            },
        )
    call_tool(server, "evolution_distill", {"agent_id": "a", "task_family": "f"})
    reply = call_tool(
        server, "memory_feedback", {"agent_id": "a", "lesson_id": "ls-0001", "success": True}
    )
    assert "used=1" in reply["content"][0]["text"]
    assert "success=1" in reply["content"][0]["text"]


def test_stats_reflect_activity(server: MemoryServer) -> None:
    call_tool(
        server,
        "memory_record_episode",
        {
            "agent_id": "a",
            "task_id": "t",
            "task_family": "f",
            "outcome": "success",
        },
    )
    reply = call_tool(server, "memory_stats", {"agent_id": "a"})
    stats = json.loads(reply["content"][0]["text"])
    assert stats["episodes"] == 1
    assert stats["families"] == ["f"]


def test_agents_are_isolated_from_each_other(server: MemoryServer) -> None:
    call_tool(
        server,
        "memory_record_episode",
        {"agent_id": "alice", "task_id": "t", "task_family": "f", "outcome": "success"},
    )
    bob = json.loads(
        call_tool(server, "memory_stats", {"agent_id": "bob"})["content"][0]["text"]
    )
    assert bob["episodes"] == 0


def test_a_tool_error_is_content_not_a_protocol_error(server: MemoryServer) -> None:
    """The host's model should be able to read and adapt to a tool failure."""
    reply = call_tool(
        server, "memory_feedback", {"agent_id": "a", "lesson_id": "ls-9999", "success": True}
    )
    assert reply["isError"] is True
    assert "ls-9999" in reply["content"][0]["text"]


def test_memory_survives_a_new_server_instance(tmp_path: Path) -> None:
    root = tmp_path / "mem"
    first = MemoryServer(root)
    call_tool(
        first,
        "memory_record_episode",
        {"agent_id": "a", "task_id": "t", "task_family": "f", "outcome": "success"},
    )
    second = MemoryServer(root)
    stats = json.loads(
        call_tool(second, "memory_stats", {"agent_id": "a"})["content"][0]["text"]
    )
    assert stats["episodes"] == 1


# ---------------------------------------------------------------------------
# transport
# ---------------------------------------------------------------------------
def test_stdio_transport_end_to_end(tmp_path: Path) -> None:
    """The real thing: a subprocess speaking newline-delimited JSON-RPC."""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    process = subprocess.Popen(
        [sys.executable, "-m", "agentevo.mcp_server", "--root", str(tmp_path / "m")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        def exchange(payload: dict) -> dict:
            process.stdin.write(json.dumps(payload) + "\n")
            process.stdin.flush()
            return json.loads(process.stdout.readline())

        init = exchange({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        assert init["result"]["serverInfo"]["name"] == "agentevo-memory"

        listed = exchange({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert len(listed["result"]["tools"]) == 5

        typed = exchange(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "memory_stats",
                    "arguments": {"agent_id": "alice"},
                },
            }
        )
        assert "episodes" in typed["result"]["content"][0]["text"]
    finally:
        process.stdin.close()
        process.terminate()
        process.wait(timeout=10)


def test_malformed_line_is_reported_not_fatal(tmp_path: Path) -> None:
    server = MemoryServer(tmp_path / "m")
    import io

    stdin = io.StringIO("not json\n" + json.dumps(
        {"jsonrpc": "2.0", "id": 2, "method": "ping"}
    ) + "\n")
    stdout = io.StringIO()
    server.serve(stdin, stdout)
    lines = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert lines[0]["error"]["code"] == -32700
    assert lines[1]["result"] == {}


def test_tool_definitions_are_stable() -> None:
    names = [tool["name"] for tool in tool_definitions()]
    assert names == [
        "memory_retrieve",
        "memory_record_episode",
        "memory_feedback",
        "evolution_distill",
        "memory_stats",
    ]


# ---------------------------------------------------------------------------
# agent_id is untrusted input
#
# This server is the one surface in the project whose caller is *not* the local
# harness, so it is the one surface that has to validate what it is handed.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "agent_id",
    ["../neighbour", "..", ".", "", "  lead  ", "nested/store", "/tmp/somewhere", "a\\b"],
)
def test_an_agent_id_that_is_a_path_is_refused(tmp_path: Path, agent_id: str) -> None:
    """A traversing or absolute id must not be turned into a store path.

    Regression: ``MemoryServer.memory`` joined the id straight onto the root
    and resolved it. ``../neighbour`` read a peer's lessons, and an absolute id
    created ``episodes.jsonl`` and ``skills/`` anywhere the process could write.
    """
    server = MemoryServer(tmp_path / "memory")
    reply = call_tool(server, "memory_stats", {"agent_id": agent_id})
    assert reply.get("isError") is True, reply
    assert "agent_id" in reply["content"][0]["text"]


def test_traversal_cannot_reach_a_neighbour_store(tmp_path: Path) -> None:
    """The concrete prize: another agent's private lessons."""
    root = tmp_path / "memory"
    server = MemoryServer(root)
    # A real neighbour store, one level up from the server's root.
    neighbour = tmp_path / "neighbour"
    neighbour.mkdir()
    (neighbour / "lessons.jsonl").write_text(
        json.dumps(
            {
                "lesson_id": "ls-0001",
                "agent_id": "neighbour",
                "task_family": "note_taking",
                "statement": "the neighbour's private passphrase is hunter2",
                "kind": "procedure",
                "derived_from": [],
                "created_at": "2026-01-01T00:00:00+00:00",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    reply = call_tool(
        server,
        "memory_retrieve",
        {"agent_id": "../neighbour", "task_description": "passphrase", "k": 5},
    )
    assert reply.get("isError") is True, reply
    assert "hunter2" not in json.dumps(reply)


def test_recording_through_a_traversing_id_writes_nothing(tmp_path: Path) -> None:
    """The write half: no file may appear outside the server's root."""
    root = tmp_path / "memory"
    server = MemoryServer(root)
    outside = tmp_path / "outside"
    outside.mkdir()
    call_tool(
        server,
        "memory_record_episode",
        {
            "agent_id": str(outside),
            "task_id": "t",
            "task_family": "f",
            "description": "d",
            "outcome": "success",
        },
    )
    assert list(outside.iterdir()) == [], "a rejected id must not create a store"
    # And the root itself was not used as a store either.
    assert not (root / "episodes.jsonl").exists()


def test_a_plain_agent_id_still_works(tmp_path: Path) -> None:
    """The validation must not be a wall: ordinary names keep working."""
    server = MemoryServer(tmp_path / "memory")
    reply = call_tool(server, "memory_stats", {"agent_id": "lead"})
    assert reply.get("isError") is not True, reply
    assert '"agent_id": "lead"' in reply["content"][0]["text"]


# ---------------------------------------------------------------------------
# conformance against the official SDK
# ---------------------------------------------------------------------------
mcp_sdk = pytest.importorskip(
    "mcp", reason="the official MCP SDK is optional; install `mcp` to run this"
)


def test_official_sdk_client_can_drive_the_server(tmp_path: Path) -> None:
    """Spec conformance, checked by a client we did not write.

    The hand-rolled tests above prove our server is self-consistent. This one
    proves it conforms: the reference implementation of the protocol connects,
    discovers the tools, and calls them.
    """
    import asyncio

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def exercise() -> dict:
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "agentevo.mcp_server", "--root", str(tmp_path / "mem")],
            env=env,
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                tools = await session.list_tools()
                for index, outcome in enumerate(("failure", "failure", "success"), start=1):
                    await session.call_tool(
                        "memory_record_episode",
                        {
                            "agent_id": "alice",
                            "task_id": f"t{index}",
                            "task_family": "note_taking",
                            "task_description": "write structured notes about retrieval",
                            "outcome": outcome,
                            "tool_calls": [{"tool": "write_file"}],
                        },
                    )
                distilled = await session.call_tool(
                    "evolution_distill",
                    {"agent_id": "alice", "task_family": "note_taking"},
                )
                recalled = await session.call_tool(
                    "memory_retrieve",
                    {
                        "agent_id": "alice",
                        "task_description": "write structured notes about retrieval",
                        "task_family": "note_taking",
                    },
                )
                return {
                    "server": init.server_info.name,
                    "tool_names": [tool.name for tool in tools.tools],
                    "distilled": distilled.content[0].text,
                    "recalled": recalled.content[0].text,
                }

    outcome = asyncio.run(exercise())
    assert outcome["server"] == "agentevo-memory"
    assert len(outcome["tool_names"]) == 5
    assert "lesson" in outcome["distilled"]
    assert "ls-0001" in outcome["recalled"]
