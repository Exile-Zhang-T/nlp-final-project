"""The local backend: same wire format, no key, and a weaker instrument.

Two things worth pinning beyond "it talks HTTP". First, a thinking model can
spend its whole token budget on reasoning and return no content -- that must be
a model failure, not an empty reply parsed as ``{}``. Second, usage has to be
counted, because the cost experiments are meaningless without it.
"""

from __future__ import annotations

import json

import pytest

from agentevo.llm import LLMError, LocalLLM, MalformedResponse, Message


class _Response:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self._payload = payload
        self.status_code = status

    def json(self) -> dict:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_a_normal_reply_is_returned_and_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    calls: list[dict] = []

    def fake_post(url, json=None, timeout=None):
        calls.append(json)
        return _Response(
            {
                "choices": [{"message": {"content": '{"tool": "read_file"}'}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 30},
            }
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    llm = LocalLLM(model="qwen/test")
    assert llm.complete([Message(role="user", content="hi")]).startswith('{"tool"')
    assert llm.usage.prompt_tokens == 120
    assert llm.usage.completion_tokens == 30
    assert llm.usage.calls == 1
    assert calls[0]["model"] == "qwen/test"
    assert llm.name == "local:qwen/test"


def test_a_reply_with_no_content_is_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """A thinking model that spends its budget reasoning has not answered."""
    import httpx

    def fake_post(url, json=None, timeout=None):
        return _Response(
            {
                "choices": [{"message": {"content": None}}],
                "usage": {"completion_tokens_details": {"reasoning_tokens": 2048}},
            }
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    with pytest.raises(MalformedResponse, match="reasoning"):
        LocalLLM(model="m").complete([Message(role="user", content="hi")])


def test_an_empty_reply_escalates_the_budget_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A thinking model that returns ``''`` gets one more, larger, attempt.

    Measured with a Qwen3 MoE model: 2048 tokens of budget went entirely into
    reasoning and the reply was an empty string. Raising immediately wastes the
    entire task; doubling the budget once is cheap and usually enough.
    """
    import httpx

    budgets: list[int] = []
    replies = [
        {"choices": [{"message": {"content": ""}}]},
        {"choices": [{"message": {"content": '{"tool": "x"}'}}]},
    ]

    def fake_post(url, json=None, timeout=None):
        budgets.append(json["max_tokens"])
        return _Response(replies.pop(0))

    monkeypatch.setattr(httpx, "post", fake_post)
    llm = LocalLLM(model="m", max_tokens=100)
    assert llm.complete([Message(role="user", content="hi")]) == '{"tool": "x"}'
    assert budgets == [100, 200]


def test_an_empty_reply_twice_is_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    def fake_post(url, json=None, timeout=None):
        return _Response({"choices": [{"message": {"content": "  "}}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    with pytest.raises(MalformedResponse, match="doubling"):
        LocalLLM(model="m").complete([Message(role="user", content="hi")])


def test_a_transport_error_is_retried_then_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    attempts: list[int] = []

    def fake_post(url, json=None, timeout=None):
        attempts.append(1)
        raise RuntimeError("connection refused")

    monkeypatch.setattr(httpx, "post", fake_post)
    with pytest.raises(LLMError):
        LocalLLM(model="m", max_retries=1).complete(
            [Message(role="user", content="hi")]
        )
    assert len(attempts) == 2


def test_the_local_backend_needs_no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    LocalLLM(model="m")  # constructs without complaint


def test_the_default_endpoint_is_the_documented_one() -> None:
    assert LocalLLM(model="m").base_url == "http://127.0.0.1:1234/v1"
