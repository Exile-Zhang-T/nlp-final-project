"""Calibration tooling: which tasks can actually measure an effect.

The dev set is mostly fixtures. On a capable model 36 of 40 tasks pass every
run, so averaging them into an ablation dilutes whatever the four real probes
are doing. These tests cover the classification that makes that visible, and
the two filters that stop it from being fooled.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location(
    "agentevo_calibrate", ROOT / "harness" / "calibrate.py"
)
assert _spec is not None and _spec.loader is not None
calibrate = importlib.util.module_from_spec(_spec)
sys.modules["agentevo_calibrate"] = calibrate
_spec.loader.exec_module(calibrate)


def _run(task_id: str, outcome: str, **extra) -> dict:
    record = {
        "task_id": task_id,
        "task_family": extra.pop("family", "f"),
        "outcome": outcome,
        "num_tool_calls": extra.pop("num_tool_calls", 3),
        "error": extra.pop("error", None),
    }
    record.update(extra)
    return record


# ---------------------------------------------------------------------------
# classification
# ---------------------------------------------------------------------------
def test_tasks_are_sorted_into_headroom_ceiling_and_floor() -> None:
    records = (
        [_run("ceiling", "success") for _ in range(6)]
        + [_run("floor", "failure") for _ in range(6)]
        + [_run("mixed", "success"), _run("mixed", "failure")] * 2
        + [_run("rare", "success")]
    )
    stats = {s.task_id: s for s in calibrate.summarise(records, min_runs=4)}
    assert stats["ceiling"].verdict == "ceiling"
    assert stats["floor"].verdict == "floor"
    assert stats["mixed"].verdict == "headroom"
    assert stats["rare"].verdict == "thin", "one run is not evidence"


# ---------------------------------------------------------------------------
# separating difficulty from accidents
# ---------------------------------------------------------------------------
def test_a_single_failure_is_called_noise_not_headroom() -> None:
    """One coin landing badly is not evidence that a task is hard."""
    records = [_run("t", "success") for _ in range(9)] + [_run("t", "failure")]
    (stat,) = calibrate.summarise(records, min_runs=4)
    assert stat.passes == 9 and stat.runs == 10
    assert stat.verdict == "noise"


def test_failures_caused_by_unparsable_output_are_noise() -> None:
    """dev-code-01's misses were malformed JSON, not difficulty.

    Classifying them as headroom would send someone off to make a task harder
    that the model had already solved -- a very specific wrong fix.
    """
    records = [_run("t", "success") for _ in range(4)] + [
        _run("t", "failure", error="model kept returning malformed output")
        for _ in range(2)
    ]
    (stat,) = calibrate.summarise(records, min_runs=4)
    assert stat.verdict == "noise"


def test_repeated_verification_failures_are_real_headroom() -> None:
    records = [_run("t", "success") for _ in range(4)] + [
        _run("t", "partial", error="unmet: x.md contains 'service:'")
        for _ in range(2)
    ]
    (stat,) = calibrate.summarise(records, min_runs=4)
    assert stat.verdict == "headroom"


def test_a_budget_pinned_run_is_excluded_from_the_pass_rate() -> None:
    """A run cut short by the budget measures the budget, not the task."""
    records = [_run("t", "success") for _ in range(4)] + [
        _run(
            "t",
            "failure",
            error="hit the 12-step budget without finishing",
            max_steps=12,
        )
        for _ in range(3)
    ]
    (stat,) = calibrate.summarise(records, min_runs=4, include_pinned=False)
    assert stat.total_runs == 7
    assert stat.budget_pinned == 3
    assert stat.runs == 4 and stat.passes == 4
    assert stat.verdict == "ceiling", "the apparent failures were all budget artefacts"

    (included,) = calibrate.summarise(records, min_runs=4, include_pinned=True)
    assert included.runs == 7 and included.passes == 4
    assert included.verdict == "headroom", (
        "counting them flips the verdict, which is exactly the trap"
    )


def test_a_task_whose_every_run_was_budget_bound_says_so() -> None:
    records = [
        _run("t", "failure", error="hit the 20-step budget without finishing")
        for _ in range(5)
    ]
    (stat,) = calibrate.summarise(records, min_runs=4)
    assert stat.verdict == "budget-bound"
    assert stat.runs == 0
    assert stat.budget_pinned == 5


# ---------------------------------------------------------------------------
# filters
# ---------------------------------------------------------------------------
def test_mock_runs_are_excluded_by_default() -> None:
    """The mock fails its first attempts by design, so it fakes discrimination."""
    assert calibrate._is_real({"backend": "deepseek:deepseek-flash"})
    assert not calibrate._is_real({"backend": "mock:engineer"})
    # Logs predating the field are treated as real; every such log in this
    # repository is a real-model run.
    assert calibrate._is_real({})


def test_the_report_warns_when_nothing_has_headroom() -> None:
    stats = calibrate.summarise([_run("a", "success") for _ in range(4)], min_runs=4)
    text = calibrate.render(stats, sources=["x.runs.jsonl"], min_runs=4)
    assert "No task in this log has any headroom" in text
    assert "| ceiling | 1 |" in text
