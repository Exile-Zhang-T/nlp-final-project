"""Renders the Markdown evaluation report.

Assignment deliverable 3 asks for task completion rates, execution times, a
discussion of failure modes, and an account of how the agents' memory evolved.
This module turns the recorded metrics and memory state into exactly that
document, so the numbers in the report are always the numbers that were
measured -- there is no hand-copied table to drift out of date.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from .metrics import Aggregate, Metrics, RunRecord


def render_report(
    *,
    metrics: Metrics,
    memory_stats: dict | None = None,
    ablation: dict | None = None,
    title: str = "Evaluation Report",
    subtitle: str = "",
) -> str:
    """Build the full report as a Markdown string."""
    lines: list[str] = [
        f"# {title}",
        "",
    ]
    if subtitle:
        lines += [subtitle, ""]
    lines += [
        f"Generated: {datetime.now(timezone.utc).isoformat()}",
        "",
        "Every figure below is computed from the recorded run log; nothing is",
        "transcribed by hand.",
        "",
    ]

    lines += _section_overall(metrics)
    lines += _section_curve(metrics)
    lines += _section_families(metrics)
    if ablation:
        lines += _section_ablation(ablation)
    lines += _section_failures(metrics)
    if memory_stats:
        lines += _section_memory(memory_stats)
    lines += _section_method(metrics)
    return "\n".join(lines)


def write_report(path: str | Path, **kwargs) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_report(**kwargs), encoding="utf-8")
    return target


# ---------------------------------------------------------------------------
# sections
# ---------------------------------------------------------------------------
def _section_overall(metrics: Metrics) -> list[str]:
    overall = metrics.overall()
    lines = [
        "## 1. Headline metrics",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Runs | {overall.runs} |",
        f"| **Task Completion Rate** | **{_pct(overall.completion_rate)}** "
        f"({overall.successes}/{overall.runs}) |",
        f"| **Mean Execution Time** | **{overall.mean_duration_sec:.4f} s** |",
        f"| Mean tool calls | {overall.mean_tool_calls:.2f} |",
        f"| Mean retries | {overall.mean_retries:.2f} |",
        f"| Mean score | {overall.mean_score:.4f} |",
        "",
    ]
    by_label = metrics.by_label()
    if len(by_label) > 1:
        lines += [
            "Per run label:",
            "",
            _aggregate_table(by_label.values(), first_column="Run label"),
            "",
        ]
    if overall.runs and overall.mean_duration_sec < 0.001:
        lines += [
            "> **Timing caveat.** Mean execution time is below one millisecond,",
            "> which means the runs were served by the in-process mock model.",
            "> Those timings exercise the plumbing but say nothing about real",
            "> latency; only a run against the real backend produces meaningful",
            "> execution times.",
            "",
        ]
    return lines


def _section_curve(metrics: Metrics) -> list[str]:
    labels = sorted({record.run_label for record in metrics.records()})
    if not labels:
        return []
    lines = [
        "## 2. Evolution curve",
        "",
        "Attempts are grouped by how many times that task family had already been",
        "attempted. If memory helps, later attempts should complete more often.",
        "",
    ]
    for label in labels:
        rows = metrics.by_attempt_index(run_label=label)
        if not rows:
            continue
        if len(labels) > 1:
            lines += [f"**{label}**", ""]
        lines += [_aggregate_table(rows, first_column="Attempt"), ""]
        if len(rows) >= 2:
            first, last = rows[0], rows[-1]
            delta = last.completion_rate - first.completion_rate
            trend = "improved" if delta > 0 else ("declined" if delta < 0 else "flat")
            lines += [
                f"Completion rate went from {_pct(first.completion_rate)} on the "
                f"first attempts to {_pct(last.completion_rate)} on the last: "
                f"**{trend}** ({delta:+.4f}).",
                "",
            ]
    return lines


def _section_families(metrics: Metrics) -> list[str]:
    by_family = metrics.by_family()
    if not by_family:
        return []
    return [
        "## 3. Results by task family",
        "",
        _aggregate_table(by_family.values(), first_column="Family"),
        "",
    ]


def _section_ablation(ablation: dict) -> list[str]:
    left = ablation["left"]
    right = ablation["right"]
    lines = [
        "## 4. Ablation: memory off vs memory on",
        "",
        "| Metric | memory OFF | memory ON | Difference |",
        "|---|---|---|---|",
        f"| Runs | {left['runs']} | {right['runs']} | — |",
        f"| Completion rate | {_pct(left['completion_rate'])} | "
        f"{_pct(right['completion_rate'])} | "
        f"{ablation['delta_completion_rate']:+.4f} |",
        f"| Mean duration (s) | {left['mean_duration_sec']:.4f} | "
        f"{right['mean_duration_sec']:.4f} | "
        f"{ablation['delta_mean_duration_sec']:+.4f} |",
        f"| Mean tool calls | {left['mean_tool_calls']:.2f} | "
        f"{right['mean_tool_calls']:.2f} | "
        f"{ablation['delta_mean_tool_calls']:+.2f} |",
        f"| Mean retries | {left['mean_retries']:.2f} | "
        f"{right['mean_retries']:.2f} | "
        f"{ablation['delta_mean_retries']:+.2f} |",
        f"| Runs where memory fired | {left.get('runs_with_recall', 0)} "
        f"({_pct(left.get('recall_coverage', 0.0))}) | "
        f"{right.get('runs_with_recall', 0)} "
        f"({_pct(right.get('recall_coverage', 0.0))}) | — |",
        f"| Mean items recalled | {left.get('mean_recalled', 0.0):.2f} | "
        f"{right.get('mean_recalled', 0.0):.2f} | — |",
        "",
        "A positive completion-rate difference means the memory-enabled run did",
        "better on the same task set. A negative duration difference means it was",
        "faster. If both differences are near zero, that is a finding worth",
        "reporting rather than hiding: it would mean the retrieved experience was",
        "not useful on this task set.",
        "",
    ]
    # An ablation whose memory arm never actually recalled anything is not an
    # ablation. Say so in the document itself, because the numbers alone look
    # like a verdict on memory.
    coverage = right.get("recall_coverage", 0.0)
    if right.get("runs", 0) and coverage < 0.5:
        lines += [
            f"> **Recall coverage warning.** Memory handed the agent something on "
            f"only {right.get('runs_with_recall', 0)} of {right.get('runs', 0)} "
            f"memory-on runs ({_pct(coverage)}). On every other run the two arms "
            f"were the *same condition*, so a gap in completion rate or in cost "
            f"between them cannot be attributed to memory. Read the per-task rows "
            f"in the raw JSONL before drawing a conclusion.",
            "",
        ]
    return lines


def _section_failures(metrics: Metrics) -> list[str]:
    failures = metrics.failures()
    lines = [
        "## 5. Failure modes",
        "",
    ]
    if not failures:
        lines += ["No failed runs were recorded.", ""]
        return lines

    buckets: dict[str, list[RunRecord]] = {}
    for record in failures:
        key = _bucket(record.error or "unknown")
        buckets.setdefault(key, []).append(record)

    lines += [
        f"{len(failures)} of {len(metrics)} runs did not succeed, grouped by cause:",
        "",
        "| Cause | Count | Example task | Recorded detail |",
        "|---|---|---|---|",
    ]
    for cause, rows in sorted(buckets.items(), key=lambda item: -len(item[1])):
        example = rows[0]
        detail = (example.error or "").replace("|", "\\|")[:80]
        lines.append(f"| {cause} | {len(rows)} | `{example.task_id}` | {detail} |")
    lines.append("")
    return lines


def _section_memory(memory_stats: dict) -> list[str]:
    lines = [
        "## 6. How memory evolved",
        "",
        "| Agent | Episodes | Lessons (active) | Lessons (deprecated) | Skills | Families |",
        "|---|---|---|---|---|---|",
    ]
    for name, stats in sorted(memory_stats.items()):
        families = ", ".join(stats.get("families", [])) or "—"
        lines.append(
            f"| {name} | {stats.get('episodes', 0)} | "
            f"{stats.get('lessons_active', 0)} | "
            f"{stats.get('lessons_deprecated', 0)} | "
            f"{stats.get('skills_total', 0)} | {families} |"
        )
    lines += [
        "",
        "`deprecated` counts lessons that were tried at least the configured",
        "minimum number of times and still underperformed. They are kept on disk",
        "for failure analysis but excluded from retrieval.",
        "",
    ]
    return lines


def _section_method(metrics: Metrics) -> list[str]:
    labels = sorted({record.run_label for record in metrics.records()})
    memory_flags = sorted({record.memory_enabled for record in metrics.records()})
    return [
        "## 7. How to reproduce",
        "",
        f"- Run labels present: {', '.join(f'`{label}`' for label in labels) or '—'}",
        f"- Memory enabled: {memory_flags}",
        "- Raw per-run records are in the metrics JSONL next to this report.",
        "- Re-running with the mock model is deterministic, so the same numbers",
        "  should come back; the real model backend is not deterministic.",
        "",
    ]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _aggregate_table(rows, *, first_column: str) -> str:
    out = [
        f"| {first_column} | Runs | Completion | Mean time (s) | Mean tools | Mean retries |",
        "|---|---|---|---|---|---|",
    ]
    for row in rows:
        out.append(
            f"| {row.label} | {row.runs} | {_pct(row.completion_rate)} | "
            f"{row.mean_duration_sec:.4f} | {row.mean_tool_calls:.2f} | "
            f"{row.mean_retries:.2f} |"
        )
    return "\n".join(out)


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def _bucket(error: str) -> str:
    text = error.lower()
    if "non-empty lines" in text:
        return "output too short"
    if "contains" in text:
        return "required content missing"
    if "missing artifact" in text:
        return "no artifact produced"
    if "escapes" in text or "escape" in text:
        return "sandbox escape attempt"
    if "malformed" in text:
        return "model output unparsable"
    if "step budget" in text:
        return "ran out of steps"
    if "claim rejected" in text:
        return "task could not be claimed"
    return "other"
