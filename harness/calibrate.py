#!/usr/bin/env python3
"""Which tasks can actually tell two conditions apart?

A dev set is mostly fixtures. On a capable model most tasks pass every single
time no matter what is being toggled, so they contribute no information to an
ablation -- they only add noise to the average. This script reads the recorded
run logs, computes a per-task pass rate and a per-task budget usage, and sorts
every task into one of four buckets:

``headroom``
    Mixed results across runs. These are the only tasks that can measure an
    effect, and the report should quote them separately (see the probe section).
``noise``
    Mixed, but only one failure out of many. A single miss is usually a
    one-off -- a malformed response, a transient -- rather than difficulty.
    Repeat it before counting it.
``ceiling``
    Passed every run. Either genuinely easy or the model already has the
    capability; replace with something harder before the next round.
``floor``
    Failed every run. Either impossible, or the criteria are broken, or the
    budget is too tight. Investigate before keeping it.
``thin``
    Too few runs to say. Run more before drawing a conclusion.

Usage::

    python harness/calibrate.py                     # real-model logs only
    python harness/calibrate.py research/evidence/report-real.runs.jsonl
    python harness/calibrate.py --all               # include the mock runs
    python harness/calibrate.py --out .eval-work/reports/calibration.md

The logs are the only input. Nothing here re-runs a model, so it is free to
run any time there is new evidence.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agentevo.journal import read_records  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

_BUDGET_IN_ERROR = re.compile(r"hit the (\d+)-step budget")


@dataclass
class TaskStat:
    task_id: str
    family: str
    total_runs: int
    runs: int  # runs that were *not* pinned to the step budget
    passes: int
    budget_pinned: int
    mean_tools: float
    budget: int
    verdict: str

    @property
    def rate(self) -> float:
        return self.passes / self.runs if self.runs else 0.0


def _load(paths: list[Path]) -> list[dict]:
    """Read run logs through the shared, version-aware reader.

    It used to parse the lines itself, which meant the calibration report had
    no idea that a log might be from a newer build: it would have read such a
    record happily and mixed it into the same table as the current format.
    """
    records: list[dict] = []
    for path in paths:
        for record in read_records(path):
            record["_source"] = path.name
            records.append(record)
    return records


def _budget_of(record: dict) -> int:
    if record.get("max_steps"):
        return int(record["max_steps"])
    match = _BUDGET_IN_ERROR.search(record.get("error") or "")
    return int(match.group(1)) if match else 0


def _is_transient(rows: list[dict]) -> bool:
    """True when the misses look like accidents rather than difficulty.

    Two shapes qualify. One failure out of many is a coin landing badly. And
    if *every* failure is the model emitting something unparsable, the task
    itself was never the obstacle -- ``dev-code-01``'s two misses were both
    malformed JSON, and treating them as difficulty would have been a
    misdiagnosis with a very specific wrong fix.
    """
    misses = [r for r in rows if r.get("outcome") != "success"]
    if not misses:
        return False
    if len(misses) == 1:
        return True
    return all("malformed" in (r.get("error") or "").lower() for r in misses)


def _is_real(record: dict) -> bool:
    """Real-model runs only, by default.

    The deterministic mock is *designed* to fail its first attempts, so pooling
    it with real runs makes tasks look discriminating when they are not. Logs
    without a backend field predate it; they are treated as real, which is true
    of everything in this repository except the mock reports.
    """
    backend = (record.get("backend") or "").lower()
    return not backend.startswith("mock")


def summarise(
    records: list[dict], *, min_runs: int, include_pinned: bool = False
) -> list[TaskStat]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for record in records:
        groups[record["task_id"]].append(record)

    stats: list[TaskStat] = []
    for task_id, all_rows in sorted(groups.items()):
        pinned_rows = [
            r for r in all_rows if "step budget" in (r.get("error") or "").lower()
        ]
        rows = all_rows if include_pinned else [r for r in all_rows if r not in pinned_rows]
        runs = len(rows)
        passes = sum(1 for r in rows if r.get("outcome") == "success")
        tools = [r.get("num_tool_calls", 0) for r in all_rows]
        budgets = sorted({b for b in (_budget_of(r) for r in all_rows) if b})
        if runs < min_runs:
            # A task whose runs were all cut short by the budget cannot be
            # judged at all; that is a different problem from "too few runs".
            verdict = "budget-bound" if pinned_rows and runs == 0 else "thin"
        elif passes == runs:
            verdict = "ceiling"
        elif passes == 0:
            verdict = "floor"
        elif _is_transient(rows):
            # A task can look discriminating for reasons that have nothing to
            # do with difficulty: a single bad run, or failures whose recorded
            # cause is the model emitting unparsable text. Counting those as
            # headroom would send someone off to make an easy task harder.
            verdict = "noise"
        else:
            verdict = "headroom"
        stats.append(
            TaskStat(
                task_id=task_id,
                family=all_rows[0].get("task_family", "?"),
                total_runs=len(all_rows),
                runs=runs,
                passes=passes,
                budget_pinned=len(pinned_rows),
                mean_tools=sum(tools) / len(all_rows) if all_rows else 0.0,
                budget=budgets[-1] if budgets else 0,
                verdict=verdict,
            )
        )
    return stats


def render(
    stats: list[TaskStat], *, sources: list[str], min_runs: int
) -> str:
    counts: dict[str, int] = defaultdict(int)
    for stat in stats:
        counts[stat.verdict] += 1
    total = len(stats)

    lines = [
        "# Calibration report — which tasks can measure anything",
        "",
        f"Source logs: {', '.join(f'`{s}`' for s in sources) or '—'}",
        f"Tasks seen: {total} · minimum runs per task: {min_runs}",
        "",
        "Runs that ran out of steps are excluded from the pass rates below: a"
        " run cut short by the budget measures the budget, not the task. Their"
        " count is kept in the `Pinned` column.",
        "",
        "| Verdict | Tasks | Share | Meaning |",
        "|---|---|---|---|",
        f"| **headroom** | {counts['headroom']} | "
        f"{counts['headroom'] / total:.1%} | "
        "mixed results — the only tasks that carry information |"
        if total
        else "| **headroom** | 0 | — | mixed results |",
        f"| ceiling | {counts['ceiling']} | "
        f"{counts['ceiling'] / total:.1%} | passed every run — no headroom |"
        if total
        else "| ceiling | 0 | — | passed every run |",
        f"| floor | {counts['floor']} | "
        f"{counts['floor'] / total:.1%} | failed every run — broken or impossible |"
        if total
        else "| floor | 0 | — | failed every run |",
        f"| noise | {counts['noise']} | "
        f"{counts['noise'] / total:.1%} | mixed, but only one failure — repeat it |"
        if total
        else "| noise | 0 | — | mixed, but only one failure |",
        f"| thin | {counts['thin']} | "
        f"{counts['thin'] / total:.1%} | not enough runs to judge |"
        if total
        else "| thin | 0 | — | not enough runs |",
        f"| budget-bound | {counts['budget-bound']} | "
        f"{counts['budget-bound'] / total:.1%} | every run was cut short by the budget |"
        if total
        else "| budget-bound | 0 | — | every run was cut short |",
        "",
    ]

    if total and counts["ceiling"] == total:
        lines += [
            "> **No task in this log has any headroom.** Every task passed every"
            " run, so completion rate cannot distinguish the conditions under"
            " test. Either raise the budget if runs were pinned (see the table"
            " below), or replace tasks with harder ones.",
            "",
        ]

    lines += [
        "| Task | Family | Runs | Passed | Rate | Mean tools | Budget | Pinned | Verdict |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    order = {
        "floor": 0,
        "budget-bound": 1,
        "headroom": 2,
        "noise": 3,
        "thin": 4,
        "ceiling": 5,
    }
    for stat in sorted(stats, key=lambda s: (order[s.verdict], s.task_id)):
        budget = str(stat.budget) if stat.budget else "—"
        rate = f"{stat.rate:.0%}" if stat.runs else "—"
        lines.append(
            f"| `{stat.task_id}` | {stat.family} | {stat.runs}/{stat.total_runs} | "
            f"{stat.passes} | {rate} | {stat.mean_tools:.1f} | {budget} | "
            f"{stat.budget_pinned} | {stat.verdict} |"
        )
    lines.append("")

    pinned = [s for s in stats if s.budget_pinned]
    if pinned:
        lines += [
            "## Budget-pinned tasks",
            "",
            "These hit the step ceiling at least once, so their pass rate mixes"
            " the task with the budget. Raise `--max-steps` and re-run before"
            " treating any of them as a fixed difficulty.",
            "",
        ]
        for stat in sorted(pinned, key=lambda s: -s.budget_pinned):
            lines.append(
                f"- `{stat.task_id}`: {stat.budget_pinned} of {stat.runs} runs "
                f"({stat.budget_pinned / stat.runs:.0%}), budget {stat.budget}"
            )
        lines.append("")

    ceiling = [s for s in stats if s.verdict == "ceiling"]
    if ceiling:
        lines += [
            "## What to do about the ceiling",
            "",
            f"{len(ceiling)} of {total} tasks passed every run. Replacing all of"
            " them is not the goal -- a dev set needs a stable baseline. The"
            " goal is to add, next to each ability being tested, a variant the"
            " model currently fails, and to keep the probe subset large enough"
            " that its result is not a coin flip.",
            "",
        ]
    return "\n".join(lines)


def discover() -> list[Path]:
    """Every run log, minus the ones recorded against a known-bad instrument.

    A ``*-prefix`` log is one whose task set was later found to be broken --
    currently the first run of the hard set, where one criterion demanded a
    sentence no model could produce. Pooling it with the corrected run would
    make that task look discriminating for a reason that is entirely an
    artefact of the fix, so it is kept in the repository as evidence and left
    out of the statistics.
    """
    return sorted(
        path
        for path in (ROOT / "research" / "evidence").glob("*.runs.jsonl")
        if "-prefix" not in path.name
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="*", type=Path, help="run logs to read")
    parser.add_argument("--min-runs", type=int, default=4)
    parser.add_argument(
        "--all",
        action="store_true",
        help="include mock runs too; off by default because the mock is designed "
        "to fail its first attempts and would fake discrimination",
    )
    parser.add_argument(
        "--include-pinned",
        action="store_true",
        help="count runs that ran out of steps; off by default because they "
        "measure the budget rather than the task",
    )
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.logs:
        paths = [p for p in args.logs if p.exists()]
    else:
        paths = (
            sorted(
                p
                for p in (ROOT / "research" / "evidence").glob("report-real*.runs.jsonl")
                if "-prefix" not in p.name
            )
            if not args.all
            else discover()
        )
    paths = [p for p in paths if p.exists()]
    if not paths:
        print("no run logs found")
        return 2

    records = _load(paths)
    if not args.all:
        records = [r for r in records if _is_real(r)]
    stats = summarise(
        records, min_runs=args.min_runs, include_pinned=args.include_pinned
    )
    text = render(stats, sources=[p.name for p in paths], min_runs=args.min_runs)

    counts: dict[str, int] = defaultdict(int)
    for stat in stats:
        counts[stat.verdict] += 1
    print(
        f"{len(stats)} tasks, {len(records)} runs — "
        f"headroom {counts['headroom']}, ceiling {counts['ceiling']}, "
        f"floor {counts['floor']}, budget-bound {counts['budget-bound']}, "
        f"noise {counts['noise']}, thin {counts['thin']}"
    )
    for stat in stats:
        if stat.verdict in {"headroom", "floor", "budget-bound", "noise"}:
            print(f"  {stat.verdict:8} {stat.task_id:16} {stat.passes}/{stat.runs}")

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"report written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
