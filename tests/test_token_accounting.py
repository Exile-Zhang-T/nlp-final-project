"""Every run has to carry what it cost, or no experiment can compare arms.

The question this project now wants to answer -- does a team of agents beat one
agent? -- is unanswerable from a log that records completion and time but not
tokens. A team of four gets four budgets unless the total is held equal, and
without a token column "the team won" and "the team spent more" are the same
observation. These tests pin the plumbing, not the experiment.
"""

from __future__ import annotations

import json
from pathlib import Path

from agentevo.agent import Agent, _usage_of
from agentevo.llm import RuleLLM, ScriptedLLM, Usage
from agentevo.metrics import Metrics, RunRecord
from agentevo.mock import make_responder
from agentevo.sandbox import SubprocessSandbox
from agentevo.workspace import Workspace


class _CountingLLM(RuleLLM):
    """A rule model that reports the tokens it would have spent."""

    def __init__(self, per_call: int = 100) -> None:
        super().__init__(make_responder(), name="counting")
        self.usage = Usage()
        self.per_call = per_call

    def complete(self, messages):
        self.usage.calls += 1
        self.usage.prompt_tokens += self.per_call
        self.usage.completion_tokens += self.per_call // 4
        return super().complete(messages)


def _agent(tmp_path: Path, llm) -> Agent:
    return Agent(
        "tester",
        llm,
        Workspace("tester", tmp_path / "ws"),
        sandbox=SubprocessSandbox(),
    )


def _verify(workspace):
    return True, 1.0, "ok"


def test_a_run_records_the_tokens_it_spent(tmp_path: Path) -> None:
    llm = _CountingLLM()
    result = _agent(tmp_path, llm).run(
        task_id="t",
        task_family="f",
        description="d",
        verify=_verify,
    )
    assert llm.usage.calls > 0
    assert result.llm_calls == llm.usage.calls
    assert result.prompt_tokens == llm.usage.prompt_tokens
    assert result.completion_tokens == llm.usage.completion_tokens


def test_a_second_run_reports_only_its_own_spend(tmp_path: Path) -> None:
    """The counter is cumulative on the model; the record must be a delta.

    Otherwise the second task of a session looks twice as expensive as the
    first, and a per-task cost curve slopes upward for no reason.
    """
    llm = _CountingLLM()
    agent = _agent(tmp_path, llm)
    first = agent.run(task_id="t1", task_family="f", description="d", verify=_verify)
    second = agent.run(task_id="t2", task_family="f", description="d", verify=_verify)
    assert first.prompt_tokens > 0
    assert second.prompt_tokens == first.prompt_tokens
    assert llm.usage.prompt_tokens == first.prompt_tokens + second.prompt_tokens


def test_the_mock_reports_zero_rather_than_a_fabricated_cost(tmp_path: Path) -> None:
    """A deterministic mock spends no tokens; a zero is the honest number."""
    agent = _agent(
        tmp_path, ScriptedLLM([json.dumps({"thought": "t", "final": "ok"})])
    )
    result = agent.run(task_id="t", task_family="f", description="d", verify=_verify)
    assert (result.prompt_tokens, result.completion_tokens, result.llm_calls) == (0, 0, 0)
    assert _usage_of(agent.llm) == (0, 0, 0)


def test_the_run_log_round_trips_the_token_fields(tmp_path: Path) -> None:
    path = tmp_path / "runs.jsonl"
    metrics = Metrics(path)
    metrics.record(
        RunRecord(
            task_id="t",
            task_family="f",
            agent_id="a",
            outcome="success",
            score=1.0,
            duration_sec=1.0,
            num_tool_calls=2,
            num_retries=0,
            attempt_index=1,
            memory_enabled=True,
            run_label="l",
            prompt_tokens=900,
            completion_tokens=100,
            llm_calls=3,
        )
    )
    raw = json.loads(path.read_text().strip())
    assert raw["prompt_tokens"] == 900 and raw["completion_tokens"] == 100
    reloaded = Metrics.from_jsonl(path).records()[0]
    assert reloaded.total_tokens == 1000
    assert reloaded.llm_calls == 3


def test_an_old_log_without_token_fields_still_loads(tmp_path: Path) -> None:
    """Logs written before this field existed must keep their meaning."""
    path = tmp_path / "runs.jsonl"
    path.write_text(
        json.dumps(
            {
                "task_id": "t",
                "task_family": "f",
                "agent_id": "a",
                "outcome": "success",
                "score": 1.0,
                "duration_sec": 0.1,
                "num_tool_calls": 1,
                "num_retries": 0,
                "attempt_index": 1,
                "memory_enabled": True,
                "run_label": "l",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    record = Metrics.from_jsonl(path).records()[0]
    assert record.total_tokens == 0


def _record(metrics: Metrics, outcome: str, tokens: int) -> None:
    metrics.record(
        RunRecord(
            task_id=f"t-{outcome}-{tokens}",
            task_family="f",
            agent_id="a",
            outcome=outcome,
            score=1.0 if outcome == "success" else 0.0,
            duration_sec=1.0,
            num_tool_calls=1,
            num_retries=0,
            attempt_index=1,
            memory_enabled=True,
            run_label="l",
            prompt_tokens=tokens,
        )
    )


def test_cost_per_success_is_computed_only_over_successes() -> None:
    """A cheap arm that never succeeds has no cost-per-success to boast about.

    Averaging over every run makes a failing arm look efficient: it spends
    little and finishes nothing. The number a comparison needs is what a
    *successful* task cost, and an arm with no successes has no such number.
    """
    metrics = Metrics()
    _record(metrics, "success", 1000)
    _record(metrics, "success", 2000)
    _record(metrics, "failure", 10)
    aggregate = metrics.overall()
    assert aggregate.mean_tokens == (1000 + 2000 + 10) / 3
    assert aggregate.mean_tokens_per_success == 1500


def test_an_arm_with_no_successes_reports_no_cost_per_success() -> None:
    metrics = Metrics()
    _record(metrics, "failure", 50)
    assert metrics.overall().mean_tokens_per_success == 0.0
