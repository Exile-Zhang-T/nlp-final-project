"""Model-layer tests: reply parsing and the three backends."""

from __future__ import annotations

import json

import pytest

from agentevo.errors import LLMError, MalformedResponse, MissingAPIKey
from agentevo.llm import (
    DeepSeekLLM,
    Message,
    RolePrefixedLLM,
    RuleLLM,
    ScriptedLLM,
    deepseek_model_for_role,
    parse_action,
)
from agentevo.tools import default_tools


# ---------------------------------------------------------------------------
# reply parsing
# ---------------------------------------------------------------------------
def test_plain_tool_reply() -> None:
    action = parse_action('{"thought": "t", "tool": "write_file", "args": {"path": "a"}}')
    assert action.tool == "write_file"
    assert action.args == {"path": "a"}
    assert not action.is_final


def test_plain_final_reply() -> None:
    action = parse_action('{"thought": "t", "final": "done"}')
    assert action.is_final and action.final == "done"


def test_fenced_reply_is_unwrapped() -> None:
    raw = '```json\n{"thought": "t", "final": "ok"}\n```'
    assert parse_action(raw).final == "ok"


def test_reply_wrapped_in_prose_is_recovered() -> None:
    raw = 'Sure! Here is my answer:\n{"thought": "t", "final": "ok"}\nHope that helps.'
    assert parse_action(raw).final == "ok"


def test_missing_args_defaults_to_empty_object() -> None:
    with pytest.raises(MalformedResponse):
        parse_action('{"tool": "list_files"}')


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "not json at all",
        "{broken",
        "[1, 2, 3]",
        '{"thought": "no target"}',
        '{"tool": 5}',
        '{"tool": "x", "args": "not-an-object"}',
    ],
)
def test_unusable_replies_raise(raw: str) -> None:
    with pytest.raises(MalformedResponse):
        parse_action(raw)


def test_none_reply_raises() -> None:
    with pytest.raises(MalformedResponse):
        parse_action(None)  # type: ignore[arg-type]


def test_tool_and_final_together_are_rejected() -> None:
    with pytest.raises(MalformedResponse):
        parse_action('{"tool":"write_file","final":"already done"}')


def test_scripted_llm_returns_replies_in_order() -> None:
    llm = ScriptedLLM(["a", "b"])
    assert llm.complete([]) == "a"
    assert llm.complete([]) == "b"
    assert llm.remaining == 0


def test_scripted_llm_raises_when_exhausted() -> None:
    llm = ScriptedLLM([])
    with pytest.raises(LLMError):
        llm.complete([])


def test_scripted_llm_records_the_conversation() -> None:
    llm = ScriptedLLM(["x"])
    llm.complete([Message(role="user", content="hello")])
    assert llm.calls[0][0].content == "hello"


def test_rule_llm_delegates_to_the_responder() -> None:
    llm = RuleLLM(lambda messages: f"saw {len(messages)} message(s)")
    assert llm.complete([Message(role="user", content="hi")]) == "saw 1 message(s)"


def test_role_prefixed_llm_prepends_every_system_prompt() -> None:
    inner = ScriptedLLM(["ok"])
    llm = RolePrefixedLLM(inner, "You are the release manager.")

    assert llm.complete([Message("system", "Base instruction")]) == "ok"
    assert inner.calls[0][0].content == (
        "You are the release manager.\n\nBase instruction"
    )
    assert inner.calls[0][0].reasoning_content == ""


def test_role_prefixed_llm_adds_a_system_prompt_to_user_only_calls() -> None:
    inner = ScriptedLLM(["ok"])
    llm = RolePrefixedLLM(inner, "You are the fact checker.")

    assert llm.complete([Message("user", "Check this claim")]) == "ok"
    assert [message.role for message in inner.calls[0]] == ["system", "user"]


def test_role_prefixed_llm_falls_back_when_backend_has_no_structured_call() -> None:
    inner = ScriptedLLM(["fallback"])
    llm = RolePrefixedLLM(inner, "You are the release manager.")

    assert llm.complete_structured([Message("user", "Plan")], object()) == "fallback"
    assert inner.calls[0][0].content == "You are the release manager."


# ---------------------------------------------------------------------------
# real backend
# ---------------------------------------------------------------------------
def test_deepseek_requires_a_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setattr(
        "agentevo.llm._DEEPSEEK_CONFIG_PATH", tmp_path / "missing.json"
    )
    with pytest.raises(MissingAPIKey):
        DeepSeekLLM()


def test_deepseek_reads_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "from-env")
    assert DeepSeekLLM().api_key == "from-env"


def test_deepseek_timeout_is_configurable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "from-env")
    monkeypatch.setenv("DEEPSEEK_TIMEOUT_SECONDS", "90")
    assert DeepSeekLLM().timeout == 90.0


def test_deepseek_timeout_defaults_to_180_seconds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "from-env")
    monkeypatch.delenv("DEEPSEEK_TIMEOUT_SECONDS", raising=False)
    assert DeepSeekLLM().timeout == 180.0


def test_deepseek_reads_untracked_local_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    path = tmp_path / "deepseek.local.json"
    path.write_text('{"api_key":"from-local"}', encoding="utf-8")
    monkeypatch.setattr("agentevo.llm._DEEPSEEK_CONFIG_PATH", path)
    assert DeepSeekLLM().api_key == "from-local"


class _FakeResponse:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self._payload = payload
        self.status_code = status

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> dict:
        return self._payload


def test_deepseek_returns_content_and_counts_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    payload = {
        "choices": [{"message": {"content": "hello"}}],
        "usage": {
            "prompt_tokens": 11,
            "completion_tokens": 4,
            "prompt_cache_hit_tokens": 7,
            "prompt_cache_miss_tokens": 4,
            "completion_tokens_details": {"reasoning_tokens": 2},
        },
    }
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _FakeResponse(payload))

    llm = DeepSeekLLM(api_key="k")
    assert llm.complete([Message(role="user", content="hi")]) == "hello"
    assert llm.usage.prompt_tokens == 11
    assert llm.usage.completion_tokens == 4
    assert llm.usage.cache_hit_tokens == 7
    assert llm.usage.cache_miss_tokens == 4
    assert llm.usage.reasoning_tokens == 2
    assert llm.usage.calls == 1


def test_deepseek_reports_a_malformed_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    monkeypatch.setattr(httpx, "post", lambda *a, **k: _FakeResponse({"unexpected": True}))
    with pytest.raises(MalformedResponse):
        DeepSeekLLM(api_key="k", max_retries=0).complete([])


def test_deepseek_raises_after_retries_are_exhausted(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    calls = {"n": 0}

    def boom(*args, **kwargs):
        calls["n"] += 1
        raise RuntimeError("network down")

    monkeypatch.setattr(httpx, "post", boom)
    with pytest.raises(LLMError):
        DeepSeekLLM(api_key="k", max_retries=1).complete([])
    assert calls["n"] == 2, "should retry exactly once past the first attempt"


def test_deepseek_payload_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    """The request must carry the model, the messages and stream=False."""
    import httpx

    seen: dict = {}

    def capture(url, headers=None, json=None, timeout=None):
        seen["url"] = url
        seen["payload"] = json
        seen["auth"] = (headers or {}).get("Authorization")
        return _FakeResponse({"choices": [{"message": {"content": "ok"}}], "usage": {}})

    monkeypatch.setattr(httpx, "post", capture)
    DeepSeekLLM(api_key="secret", model="deepseek-flash").complete(
        [Message(role="user", content="hi")]
    )
    assert seen["url"].endswith("/chat/completions")
    assert seen["payload"]["model"] == "deepseek-flash"
    assert seen["payload"]["stream"] is False
    assert seen["auth"] == "Bearer secret"
    assert json.dumps(seen["payload"])  # payload must be serialisable


def test_deepseek_text_action_fallback_uses_json_object_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A native fallback must not depend on the model voluntarily staying JSON."""
    import httpx

    seen: dict = {}

    def capture(url, headers=None, json=None, timeout=None):
        seen["payload"] = json
        return _FakeResponse({
            "choices": [{"message": {"content": '{"thought":"done","final":"ok"}'}}],
            "usage": {},
        })

    monkeypatch.setattr(httpx, "post", capture)
    llm = DeepSeekLLM(api_key="k")
    llm.native_tools = False
    assert llm.complete([Message(role="user", content="finish")]) == (
        '{"thought":"done","final":"ok"}'
    )
    assert seen["payload"]["response_format"] == {"type": "json_object"}


def test_deepseek_rejects_a_response_cut_off_by_the_completion_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    payload = {
        "choices": [{
            "finish_reason": "length",
            "message": {"content": '{"thought":"unfinished"'},
        }],
        "usage": {"completion_tokens": 8192},
    }
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _FakeResponse(payload))

    with pytest.raises(MalformedResponse, match="truncat"):
        DeepSeekLLM(api_key="k", max_retries=0).complete(
            [Message(role="user", content="write a large file")]
        )


def test_deepseek_uses_native_tool_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    seen: dict = {}

    def capture(url, headers=None, json=None, timeout=None):
        seen["payload"] = json
        return _FakeResponse({
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call-1",
                        "type": "function",
                        "function": {
                            "name": "write_file",
                            "arguments": '{"path":"out.txt","content":"ok"}',
                        },
                    }],
                }
            }],
            "usage": {},
        })

    monkeypatch.setattr(httpx, "post", capture)
    raw = DeepSeekLLM(api_key="k", model="deepseek-flash").complete_action(
        [Message(role="user", content="write a file")],
        default_tools(),
    )
    action = parse_action(raw)
    assert action.tool == "write_file"
    assert action.args == {"path": "out.txt", "content": "ok"}
    assert seen["payload"]["tool_choice"] == "required"
    assert seen["payload"]["parallel_tool_calls"] is False
    assert any(
        item["function"]["name"] == "write_file"
        for item in seen["payload"]["tools"]
    )


def test_deepseek_thinking_tool_roundtrip_preserves_reasoning(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    import httpx
    from agentevo.agent import Agent
    from agentevo.workspace import Workspace

    payloads: list[dict] = []
    responses = [
        {
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": None,
                    "reasoning_content": "checked the target path",
                    "tool_calls": [{
                        "id": "call-1",
                        "type": "function",
                        "function": {
                            "name": "write_file",
                            "arguments": '{"path":"out.txt","content":"ok"}',
                        },
                    }],
                }
            }],
            "usage": {},
        },
        {
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": None,
                    "reasoning_content": "verified the written file",
                    "tool_calls": [{
                        "id": "call-2",
                        "type": "function",
                        "function": {
                            "name": "finish_task",
                            "arguments": '{"summary":"done"}',
                        },
                    }],
                }
            }],
            "usage": {},
        },
    ]

    def capture(url, headers=None, json=None, timeout=None):
        payloads.append(json)
        return _FakeResponse(responses.pop(0))

    monkeypatch.setattr(httpx, "post", capture)
    llm = DeepSeekLLM(
        api_key="k",
        model="deepseek-flash",
        thinking_enabled=True,
        reasoning_effort="max",
        max_retries=0,
    )
    agent = Agent(
        "lead",
        llm,
        Workspace("lead", tmp_path / "ws"),
    )
    result = agent.run(
        task_id="lead-task",
        task_family="planning",
        description="write the file and finish",
        verify=lambda workspace: (
            workspace.exists("out.txt"),
            1.0,
            "checked",
        ),
    )

    assert result.outcome == "success"
    assert len(payloads) == 2
    assert all(payload["tool_choice"] == "auto" for payload in payloads)
    assert all(
        payload["thinking"] == {"type": "enabled"}
        and payload["reasoning_effort"] == "max"
        for payload in payloads
    )
    previous_action = next(
        message
        for message in payloads[1]["messages"]
        if message["role"] == "assistant"
    )
    assert previous_action["reasoning_content"] == "checked the target path"


def test_deepseek_structured_output_uses_json_object(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    seen: dict = {}

    def capture(url, headers=None, json=None, timeout=None):
        seen["payload"] = json
        return _FakeResponse({
            "choices": [{"message": {"content": '{"status":"ok"}'}}],
            "usage": {},
        })

    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["status"],
        "properties": {"status": {"type": "string", "enum": ["ok"]}},
    }
    monkeypatch.setattr(httpx, "post", capture)
    raw = DeepSeekLLM(api_key="k").complete_structured(
        [Message(role="user", content="return status")],
        schema,
    )
    assert json.loads(raw) == {"status": "ok"}
    assert seen["payload"]["response_format"] == {"type": "json_object"}
    assert '"enum":["ok"]' in seen["payload"]["messages"][-1]["content"]


def test_deepseek_routes_both_roles_to_flash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DEEPSEEK_MODEL", raising=False)
    monkeypatch.delenv("DEEPSEEK_LEAD_MODEL", raising=False)
    assert deepseek_model_for_role("lead") == "deepseek-flash"
    assert deepseek_model_for_role("engineer") == "deepseek-flash"


def test_group_models_use_flash_and_role_specific_thinking(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    import httpx
    from agentevo.groups import GroupService

    monkeypatch.setenv("DEEPSEEK_API_KEY", "from-env")
    monkeypatch.delenv("DEEPSEEK_MODEL", raising=False)
    monkeypatch.delenv("DEEPSEEK_LEAD_MODEL", raising=False)
    seen: dict[str, dict] = {}

    def capture(url, headers=None, json=None, timeout=None):
        seen["next"] = json
        return _FakeResponse(
            {
                "choices": [{"message": {"content": "ok"}}],
                "usage": {},
            }
        )

    monkeypatch.setattr(httpx, "post", capture)
    with GroupService(tmp_path, max_groups=1) as service:
        lead = service.model_factory("group", "lead")
        worker = service.model_factory("group", "engineer")
        assert lead.model == "deepseek-flash"
        assert worker.model == "deepseek-flash"

        lead.complete([Message(role="user", content="plan")])
        seen["lead"] = seen.pop("next")
        worker.complete([Message(role="user", content="work")])
        seen["worker"] = seen.pop("next")

    assert seen["lead"]["thinking"] == {"type": "enabled"}
    assert seen["lead"]["reasoning_effort"] == "max"
    assert "temperature" not in seen["lead"]
    assert seen["worker"]["thinking"] == {"type": "disabled"}
    assert "reasoning_effort" not in seen["worker"]
