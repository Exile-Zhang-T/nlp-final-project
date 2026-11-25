"""Agent-loop tests: tool use, retries, the step budget, and the sandbox."""

from __future__ import annotations

import json
from pathlib import Path

from agentevo.agent import Agent
from agentevo.errors import MalformedResponse
from agentevo.llm import ScriptedLLM
from agentevo.memory import AgentMemory
from agentevo.tools import ToolPolicy, ToolRegistry, ToolResult, WriteFileTool
from agentevo.workspace import Workspace


def _write(path: str, content: str) -> str:
    return json.dumps({"thought": "w", "tool": "write_file", "args": {"path": path, "content": content}})


def _final(text: str = "done") -> str:
    return json.dumps({"thought": "f", "final": text})


def _verify_wrote(name: str, minimum: int = 1):
    def verify(workspace: Workspace) -> tuple[bool, float, str]:
        if not workspace.exists(name):
            return False, 0.0, f"missing {name}"
        lines = [l for l in workspace.read(name).splitlines() if l.strip()]
        if len(lines) < minimum:
            return False, len(lines) / max(minimum, 1), "too short"
        return True, 1.0, "ok"

    return verify


def _agent(tmp_path: Path, replies: list[str], **kwargs) -> Agent:
    return Agent(
        "tester",
        ScriptedLLM(replies),
        Workspace("tester", tmp_path / "ws"),
        memory=kwargs.pop("memory", None),
        **kwargs,
    )


def test_remaining_budget_reminder_uses_task_override(tmp_path: Path) -> None:
    agent = _agent(tmp_path, [_write("out.txt", "hello")] * 4 + [_final()], max_steps=20)
    result = agent.run(
        task_id="t1", task_family="goal_task", description="write it",
        verify=_verify_wrote("out.txt"), max_steps=5,
    )
    assert result.outcome == "success"
    prompts = [call[0].content for call in agent.llm.calls]
    assert all("Remaining action budget:" not in prompt for prompt in prompts[:3])
    assert "Remaining action budget: 2 of 5" in prompts[3]
    assert "Remaining action budget: 1 of 5" in prompts[4]
    assert "Remaining action budget: 2 of 5" not in prompts[4]


def test_progress_check_for_sustained_exploration_resets_after_writing(tmp_path: Path) -> None:
    reads = [json.dumps({"tool": "read_file", "args": {"path": f"{i}.txt"}}) for i in range(10)]
    agent = _agent(tmp_path, [
        *reads, _write("notes.md", "findings"), *reads[:4], _final(),
    ], max_steps=20)
    for i in range(10):
        agent.workspace.write(f"{i}.txt", f"evidence {i}")
    result = agent.run(task_id="review", task_family="goal_task", description="review the evidence",
                       verify=_verify_wrote("notes.md"))
    assert result.outcome == "success"
    prompts = [call[0].content for call in agent.llm.calls]
    assert [i for i, prompt in enumerate(prompts) if "Progress check:" in prompt] == [5, 10]
    assert "last 10 tool calls" in prompts[10]
    assert "Remaining action budget:" in prompts[11]


def test_system_notes_are_selected_by_family(tmp_path: Path) -> None:
    agent = _agent(
        tmp_path,
        [],
        system_note="GLOBAL-NOTE",
        system_notes={"note_taking": "NOTE-ONLY-PROCEDURE"},
    )
    note_messages = agent._initial_messages("note_taking", "write a note", [])
    assert "NOTE-ONLY-PROCEDURE" in note_messages[0].content
    assert "GLOBAL-NOTE" not in note_messages[0].content

    other_messages = agent._initial_messages("data_extraction", "extract", [])
    assert "GLOBAL-NOTE" in other_messages[0].content


def test_agent_exposes_host_search_and_fetch_to_tools(tmp_path: Path) -> None:
    search = object()
    fetch = object()
    agent = Agent(
        "tester",
        ScriptedLLM([]),
        Workspace("tester", tmp_path / "ws"),
        search=search,
        fetch=fetch,
        allow_network=True,
    )
    context = agent._tool_context("task", 0)
    assert context.search is search
    assert context.fetch is fetch


# ---------------------------------------------------------------------------
# happy path
# ---------------------------------------------------------------------------
def test_agent_writes_a_file_and_finishes(tmp_path: Path) -> None:
    agent = _agent(tmp_path, [_write("out.txt", "hello"), _final()])
    result = agent.run(
        task_id="t1", task_family="f", description="write it",
        verify=_verify_wrote("out.txt"),
    )
    assert result.outcome == "success"
    assert result.num_tool_calls == 1
    assert result.artifacts == ["out.txt"]
    assert result.answer == "done"


def test_agent_preserves_reasoning_content_for_native_continuation(
    tmp_path: Path,
) -> None:
    class ReasoningLLM(ScriptedLLM):
        native_tools = True
        last_reasoning_content = ""

        def complete_action(self, messages, registry):
            self.calls.append(list(messages))
            raw = self._replies.pop(0)
            self.last_reasoning_content = f"reason-{len(self.calls)}"
            return raw

    llm = ReasoningLLM([_write("out.txt", "hello"), _final()])
    agent = Agent(
        "tester",
        llm,
        Workspace("tester", tmp_path / "ws"),
    )
    result = agent.run(
        task_id="t1",
        task_family="f",
        description="write it",
        verify=_verify_wrote("out.txt"),
    )
    assert result.outcome == "success"
    previous_action = next(
        message for message in llm.calls[1] if message.role == "assistant"
    )
    assert previous_action.reasoning_content == "reason-1"


def test_per_task_step_budget_can_raise_the_agent_default(tmp_path: Path) -> None:
    agent = _agent(
        tmp_path,
        [_write("out.txt", "hello"), _final()],
        max_steps=1,
    )
    result = agent.run(
        task_id="t1",
        task_family="f",
        description="write it with the task-specific budget",
        verify=_verify_wrote("out.txt"),
        max_steps=2,
    )
    assert result.outcome == "success"
    assert result.step_budget == 2
    assert result.steps_used == 2


def test_task_deadline_stops_before_a_tool_call_after_a_slow_model(tmp_path: Path) -> None:
    now = [0.0]

    class SlowLLM(ScriptedLLM):
        def complete(self, messages):
            now[0] += 10
            return super().complete(messages)

    agent = Agent(
        "tester",
        SlowLLM([_write("late.txt", "should not run"), _final()]),
        Workspace("tester", tmp_path / "ws"),
        clock=lambda: now[0],
    )
    result = agent.run(
        task_id="t1",
        task_family="f",
        description="obey the wall-clock limit",
        verify=_verify_wrote("late.txt"),
        deadline_sec=5,
    )
    assert result.outcome == "failure"
    assert result.num_tool_calls == 0
    assert "deadline exceeded" in (result.error or "")
    assert not (tmp_path / "ws" / "late.txt").exists()


def test_agent_injects_only_relevant_canonical_skill(tmp_path: Path) -> None:
    from tests.test_skill_registry import variant_files
    from agentevo.skill_registry import SkillFeedbackStore, load_registry

    snapshot = load_registry(variant_files(), commit="abc")
    feedback = SkillFeedbackStore(tmp_path / "feedback.jsonl")
    llm = ScriptedLLM([_write("out.txt", "x"), _final()])
    llm.model = "t2_hkgai-v3_fp8_1m_e7"
    agent = Agent(
        "tester",
        llm,
        Workspace("tester", tmp_path / "ws"),
        skill_snapshot=snapshot,
        skill_feedback=feedback,
    )
    result = agent.run(
        task_id="t",
        task_family="goal_task",
        description="Build a local Python web app",
        verify=_verify_wrote("out.txt"),
    )
    prompt = llm.calls[0][0].content
    assert "Shared capability skills at commit abc" in prompt
    assert "cannot override the base safety contract" in prompt
    assert "Use native function calls" in prompt
    assert result.registry_skills == [
        {"skill_id": "python-web-app", "variant": "hkgai-native"}
    ]
    saved = json.loads(
        (tmp_path / "feedback.jsonl").read_text(encoding="utf-8")
    )
    assert saved["registry_commit"] == "abc"
    assert saved["variant"] == "hkgai-native"
    assert saved["success"] is True


def test_agent_records_an_episode(tmp_path: Path) -> None:
    memory = AgentMemory("tester", tmp_path / "mem")
    agent = _agent(tmp_path, [_write("a.md", "x"), _final()], memory=memory)
    agent.run(task_id="t1", task_family="fam", description="d", verify=_verify_wrote("a.md"))
    episodes = memory.episodes()
    assert len(episodes) == 1
    assert episodes[0].task_family == "fam"
    assert episodes[0].outcome == "success"
    assert episodes[0].num_tool_calls == 1


def test_read_and_list_tools(tmp_path: Path) -> None:
    replies = [
        _write("data.txt", "line1\nline2"),
        json.dumps({"tool": "read_file", "args": {"path": "data.txt"}}),
        json.dumps({"tool": "list_files", "args": {"path": "."}}),
        _final(),
    ]
    agent = _agent(tmp_path, replies)
    result = agent.run(
        task_id="t", task_family="f", description="d", verify=_verify_wrote("data.txt", 2)
    )
    assert result.outcome == "success"
    assert [inv.tool for inv in result.invocations] == ["write_file", "read_file", "list_files"]
    assert all(inv.ok for inv in result.invocations)


# ---------------------------------------------------------------------------
# recovery
# ---------------------------------------------------------------------------
def test_malformed_reply_is_retried(tmp_path: Path) -> None:
    agent = _agent(tmp_path, ["not json", _write("a.txt", "x"), _final()])
    result = agent.run(task_id="t", task_family="f", description="d", verify=_verify_wrote("a.txt"))
    assert result.outcome == "success"
    assert result.num_retries == 1


def test_persistent_malformed_replies_eventually_fail(tmp_path: Path) -> None:
    agent = _agent(tmp_path, ["bad", "bad", "bad", "bad"], max_retries=2)
    result = agent.run(task_id="t", task_family="f", description="d", verify=_verify_wrote("a.txt"))
    assert result.outcome == "failure"
    assert "malformed" in (result.error or "")
    assert result.num_retries == 3


def test_agent_falls_back_to_text_actions_after_native_parse_failure(
    tmp_path: Path,
) -> None:
    class FlakyNative:
        name = "flaky-native"
        native_tools = True
        model = "deepseek-flash"

        def __init__(self):
            self.calls = 0

        def complete_action(self, messages, registry):
            raise MalformedResponse("truncated native tool arguments")

        def complete(self, messages):
            self.calls += 1
            return _write("fallback.txt", "ok") if self.calls == 1 else _final()

    llm = FlakyNative()
    agent = Agent(
        "tester",
        llm,
        Workspace("tester", tmp_path / "ws"),
    )
    result = agent.run(
        task_id="fallback",
        task_family="software",
        description="recover through text actions",
        verify=_verify_wrote("fallback.txt"),
    )
    assert result.outcome == "success", (
        result.error,
        result.num_retries,
        llm.native_tools,
        llm.calls,
        [(item.tool, item.ok, item.error) for item in result.invocations],
    )
    assert result.num_retries == 1
    assert llm.native_tools is False


def test_agent_requests_chunked_actions_after_a_truncated_reply(
    tmp_path: Path,
) -> None:
    class TruncatingNative:
        name = "truncating-native"
        native_tools = True
        model = "deepseek-flash"

        def __init__(self):
            self.calls = 0
            self.seen: list[list] = []

        def complete_action(self, messages, registry):
            raise MalformedResponse("response was truncated at the completion limit")

        def complete(self, messages):
            self.calls += 1
            self.seen.append(list(messages))
            return _write("fallback.txt", "ok") if self.calls == 1 else _final()

    llm = TruncatingNative()
    agent = Agent(
        "tester",
        llm,
        Workspace("tester", tmp_path / "ws"),
    )
    result = agent.run(
        task_id="truncated",
        task_family="software",
        description="recover from an output limit",
        verify=_verify_wrote("fallback.txt"),
    )
    assert result.outcome == "success"
    reminder = "\n".join(message.content for message in llm.seen[0])
    assert "truncated" in reminder.casefold()
    assert "append_file" in reminder
    assert "6000" in reminder


def test_artifact_registration_reminds_the_model_to_resubmit_after_edits(
    tmp_path: Path,
) -> None:
    agent = _agent(
        tmp_path,
        [
            json.dumps({
                "tool": "submit_artifact",
                "args": {"title": "report", "path": "a.md"},
            }),
            _write("a.md", "refined"),
            _final(),
        ],
    )
    agent.submit_artifact = lambda **args: {"id": "artifact-1", "title": "report"}
    result = agent.run(
        task_id="artifact",
        task_family="writing",
        description="produce and register a report",
        verify=_verify_wrote("a.md"),
    )
    assert result.outcome == "success"
    next_turn = "\n".join(message.content for message in agent.llm.calls[1])
    assert "edit this path" in next_turn.casefold()
    assert "submit_artifact" in next_turn


def test_step_budget_is_enforced(tmp_path: Path) -> None:
    replies = [_write(f"f{i}.txt", "x") for i in range(10)]
    agent = _agent(tmp_path, replies, max_steps=3)
    result = agent.run(task_id="t", task_family="f", description="d", verify=_verify_wrote("missing.txt"))
    assert "budget" in (result.error or "")
    assert result.num_tool_calls == 3


def test_agent_stops_repeated_tiny_commands_before_step_budget(
    tmp_path: Path,
) -> None:
    replies = [
        json.dumps({
            "tool": "run_command",
            "args": {"argv": ["python3", "-c", f"print({index})"]},
        })
        for index in range(10)
    ]
    agent = _agent(tmp_path, replies, max_steps=20)
    result = agent.run(
        task_id="no-progress",
        task_family="verification",
        description="stop a low-information inspection loop",
        verify=lambda workspace: (False, 0.0, "not finished"),
    )
    assert result.outcome == "failure"
    assert result.num_tool_calls == 8
    assert "no measurable progress" in (result.error or "")


def test_unknown_tool_is_reported_but_not_fatal(tmp_path: Path) -> None:
    replies = [
        json.dumps({"tool": "launch_missiles", "args": {}}),
        _write("a.txt", "x"),
        _final(),
    ]
    agent = _agent(tmp_path, replies)
    result = agent.run(task_id="t", task_family="f", description="d", verify=_verify_wrote("a.txt"))
    assert result.outcome == "success"
    assert result.invocations[0].ok is False
    assert "unknown tool" in (result.invocations[0].error or "")


def test_repeated_empty_searches_force_a_change_of_approach(tmp_path: Path) -> None:
    class EmptySearch:
        name = "web_search"
        summary = "search"
        policy = ToolPolicy()

        def run(self, args, ctx):
            return ToolResult.success("no results")

    searches = [
        json.dumps({"tool": "web_search", "args": {"query": f"query {i}"}})
        for i in range(3)
    ]
    llm = ScriptedLLM([
        *searches,
        _write("report.md", "use the evidence already found"),
        _final(),
    ])
    agent = Agent(
        "tester",
        llm,
        Workspace("tester", tmp_path / "ws"),
        tools=ToolRegistry([EmptySearch(), WriteFileTool()]),
    )
    result = agent.run(
        task_id="t",
        task_family="f",
        description="research and write",
        verify=_verify_wrote("report.md"),
    )
    assert result.outcome == "success"
    nudge_call = llm.calls[3]
    assert any(
        "no new results" in message.content
        and "write" in message.content.lower()
        for message in nudge_call
    )


def test_per_task_search_budget_stops_open_ended_browsing(tmp_path: Path) -> None:
    searched = []

    class Search:
        name = "web_search"
        summary = "search"
        policy = ToolPolicy()

        def run(self, args, ctx):
            searched.append(args["query"])
            return ToolResult.success("a result that may still be useful")

    searches = [
        json.dumps({"tool": "web_search", "args": {"query": f"query {i}"}})
        for i in range(13)
    ]
    agent = Agent(
        "tester",
        ScriptedLLM([
            *searches,
            _write("report.md", "write from the evidence already gathered"),
            _final(),
        ]),
        Workspace("tester", tmp_path / "ws"),
        tools=ToolRegistry([Search(), WriteFileTool()]),
    )
    result = agent.run(
        task_id="t",
        task_family="f",
        description="research and write",
        verify=_verify_wrote("report.md"),
        max_steps=20,
    )
    assert result.outcome == "success"
    assert len(searched) == 12
    assert result.invocations[12].ok is False
    assert "search budget" in (result.invocations[12].error or "")


def test_per_task_fetch_budget_stops_open_ended_verification(tmp_path: Path) -> None:
    fetched = []

    class Fetch:
        name = "fetch_url"
        summary = "fetch"
        policy = ToolPolicy(needs_network=True)

        def run(self, args, ctx):
            fetched.append(args["url"])
            return ToolResult.success("cached page evidence")

    fetches = [
        json.dumps({"tool": "fetch_url", "args": {"url": f"https://example.test/{i}"}})
        for i in range(10)
    ]
    agent = Agent(
        "tester",
        ScriptedLLM([
            *fetches,
            _write("report.md", "verify the core evidence only"),
            _final(),
        ]),
        Workspace("tester", tmp_path / "ws"),
        tools=ToolRegistry([Fetch(), WriteFileTool()]),
        allow_network=True,
    )
    result = agent.run(
        task_id="fact-check",
        task_family="verification",
        description="verify the bounded claim set",
        verify=_verify_wrote("report.md"),
        max_steps=20,
    )
    assert result.outcome == "success"
    assert len(fetched) == 8
    assert result.invocations[8].ok is False
    assert "fetch budget" in (result.invocations[8].error or "")


def test_a_failing_tool_does_not_abort_the_run(tmp_path: Path) -> None:
    replies = [
        json.dumps({"tool": "read_file", "args": {"path": "does-not-exist.txt"}}),
        _write("a.txt", "x"),
        _final(),
    ]
    agent = _agent(tmp_path, replies)
    result = agent.run(task_id="t", task_family="f", description="d", verify=_verify_wrote("a.txt"))
    assert result.outcome == "success"
    assert result.invocations[0].ok is False


# ---------------------------------------------------------------------------
# sandbox
# ---------------------------------------------------------------------------
def test_escape_attempt_is_refused_and_counted(tmp_path: Path) -> None:
    agent = _agent(tmp_path, [_write("../../escape.txt", "nope"), _final()])
    result = agent.run(
        task_id="t", task_family="f", description="d", verify=_verify_wrote("escape.txt")
    )
    assert result.outcome == "failure"
    assert result.invocations[0].ok is False
    assert "outside the workspace" in (result.invocations[0].error or "")
    assert result.escape_attempts == 1
    assert not (tmp_path / "escape.txt").exists()


def test_agent_recovers_after_a_refused_escape(tmp_path: Path) -> None:
    replies = [
        _write("/etc/passwd", "nope"),
        _write("safe.txt", "fine"),
        _final(),
    ]
    agent = _agent(tmp_path, replies)
    result = agent.run(task_id="t", task_family="f", description="d", verify=_verify_wrote("safe.txt"))
    assert result.outcome == "success"
    assert result.escape_attempts == 1


# ---------------------------------------------------------------------------
# memory integration
# ---------------------------------------------------------------------------
def test_retrieved_memory_is_injected_into_the_prompt(tmp_path: Path) -> None:
    memory = AgentMemory("tester", tmp_path / "mem")
    memory.add_lesson("write the outline before the report", task_family="multi_step")
    llm = ScriptedLLM([_write("a.txt", "x"), _final()])
    agent = Agent("tester", llm, Workspace("tester", tmp_path / "ws"), memory=memory)
    agent.run(
        task_id="t", task_family="multi_step",
        description="write the outline before the report",
        verify=_verify_wrote("a.txt"),
    )
    system_prompt = llm.calls[0][0].content
    assert "Relevant experience" in system_prompt
    assert "ls-0001" in system_prompt


def test_memory_can_be_disabled_per_run(tmp_path: Path) -> None:
    memory = AgentMemory("tester", tmp_path / "mem")
    memory.add_lesson("write the outline before the report", task_family="multi_step")
    llm = ScriptedLLM([_write("a.txt", "x"), _final()])
    agent = Agent("tester", llm, Workspace("tester", tmp_path / "ws"), memory=memory)
    result = agent.run(
        task_id="t", task_family="multi_step",
        description="write the outline before the report",
        verify=_verify_wrote("a.txt"), use_memory=False,
    )
    assert "Relevant experience" not in llm.calls[0][0].content
    assert result.recalled == []
    # The episode is still recorded, so the ablation differs only in retrieval.
    assert len(memory.episodes()) == 1


def test_feedback_is_written_back_after_use(tmp_path: Path) -> None:
    memory = AgentMemory("tester", tmp_path / "mem")
    lesson = memory.add_lesson("write the outline before the report", task_family="multi_step")
    agent = _agent(
        tmp_path,
        [_write("a.txt", "x"), _final()],
        memory=memory,
    )
    agent.run(
        task_id="t", task_family="multi_step",
        description="write the outline before the report",
        verify=_verify_wrote("a.txt"),
    )
    assert lesson.used_count == 1
    assert lesson.success_count == 1
