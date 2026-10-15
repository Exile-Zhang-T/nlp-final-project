"""Human-in-the-loop tests: channels, logging, and the approval policy."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentevo.hitl import (
    Answer,
    ApprovalPolicy,
    ConsoleChannel,
    Question,
    RecordingChannel,
    ScriptedChannel,
    UnavailableChannel,
    describe_channels,
    make_channel,
)


def _question(**kwargs) -> Question:
    base = {"agent_name": "a", "task_id": "t1", "text": "shall I continue?"}
    base.update(kwargs)
    return Question(**base)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# the question itself
# ---------------------------------------------------------------------------
def test_question_renders_name_and_text() -> None:
    rendered = _question().render()
    assert rendered.startswith("[a] shall I continue?")


def test_question_renders_reason_and_options() -> None:
    rendered = _question(reason="irreversible", options=("yes", "no")).render()
    assert "why: irreversible" in rendered
    assert "1. yes" in rendered and "2. no" in rendered


# ---------------------------------------------------------------------------
# channels
# ---------------------------------------------------------------------------
def test_unavailable_channel_refuses_instead_of_hanging() -> None:
    answer = UnavailableChannel().ask(_question())
    assert "no human is available" in answer.text
    assert answer.answered_by == "system-default"


def test_console_channel_uses_injected_io() -> None:
    prompts: list[str] = []
    channel = ConsoleChannel(
        input_fn=lambda prompt: "go ahead", output_fn=prompts.append
    )
    answer = channel.ask(_question())
    assert answer.text == "go ahead"
    assert prompts and "shall I continue?" in prompts[0]


def test_console_channel_handles_interrupt() -> None:
    def explode(prompt: str) -> str:
        raise EOFError

    answer = ConsoleChannel(input_fn=explode, output_fn=lambda _: None).ask(_question())
    assert answer.answered_by == "interrupted"


def test_scripted_channel_returns_replies_in_order() -> None:
    channel = ScriptedChannel(replies=["first", "second"])
    assert channel.ask(_question()).text == "first"
    assert channel.ask(_question()).text == "second"
    assert channel.ask(_question()).text == "yes"  # the default
    assert len(channel.asked) == 3


def test_scripted_channel_records_what_was_asked() -> None:
    channel = ScriptedChannel()
    channel.ask(_question(text="which source?"))
    assert channel.asked[0].text == "which source?"


def test_recording_channel_writes_an_audit_log(tmp_path: Path) -> None:
    log = tmp_path / "human" / "exchanges.jsonl"
    channel = RecordingChannel(ScriptedChannel(replies=["approved"]), log_path=log)
    channel.ask(_question(critical=True))

    lines = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(lines) == 1
    assert lines[0]["answer"] == "approved"
    assert lines[0]["critical"] is True
    assert lines[0]["agent"] == "a"


def test_recording_channel_keeps_exchanges_in_memory(tmp_path: Path) -> None:
    channel = RecordingChannel(ScriptedChannel(replies=["ok"]))
    channel.ask(_question())
    assert len(channel.exchanges) == 1
    question, answer = channel.exchanges[0]
    assert isinstance(question, Question) and isinstance(answer, Answer)


def test_make_channel_factory() -> None:
    assert isinstance(make_channel("console"), ConsoleChannel)
    assert isinstance(make_channel("scripted"), ScriptedChannel)
    assert isinstance(make_channel("none"), UnavailableChannel)
    with pytest.raises(ValueError):
        make_channel("telepathy")


def test_channel_descriptions_exist() -> None:
    assert {row["name"] for row in describe_channels()} == {
        "console",
        "scripted",
        "unavailable",
    }


# ---------------------------------------------------------------------------
# approval policy
# ---------------------------------------------------------------------------
def test_irreversible_actions_need_approval() -> None:
    policy = ApprovalPolicy()
    needs, reason = policy.needs_approval("git", {"action": "push"})
    assert needs and "irreversible" in reason


@pytest.mark.parametrize("action", ["status", "log", "add", "commit"])
def test_harmless_git_actions_do_not_interrupt(action: str) -> None:
    """Over-asking is a failure mode too: an operator who is prompted for every
    read learns to approve without reading."""
    needs, _ = ApprovalPolicy().needs_approval("git", {"action": action})
    assert needs is False


@pytest.mark.parametrize("tool", ["write_file", "read_file", "run_python"])
def test_workspace_local_actions_do_not_interrupt(tool: str) -> None:
    needs, _ = ApprovalPolicy().needs_approval(tool, {"path": "a.md"})
    assert needs is False


def test_question_budget_is_finite() -> None:
    policy = ApprovalPolicy(max_questions_per_task=2)
    assert policy.exhausted(1) is False
    assert policy.exhausted(2) is True
