#!/usr/bin/env python3
"""How the group chat's cost changes as the team grows.

The project plan asked for exactly this and it never got run: "verify how
communication overhead behaves as the number of agents goes from 3 to 8". The
usual claim is that a shared broadcast channel drowns every agent's context as
the team grows, which is the argument for hierarchies and for keeping
sub-agents from talking to each other at all.

This measures it rather than asserting it. For each team size it runs the same
task set and reports:

* how many messages the room accumulated,
* how large the transcript an individual agent actually sees is,
* whether that view hit the window (``DEFAULT_VIEW_LIMIT``),
* and what the work cost in tool calls.

Usage::

    python harness/scaling.py
    python harness/scaling.py --sizes 3,5,8 --tasks 12 --out .eval-work/reports/scaling.md

Runs against the deterministic mock by default so the numbers are about the
topology rather than about model variance.
"""

from __future__ import annotations

import argparse
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agentevo import build_scenario, load_dev_set  # noqa: E402
from agentevo.room import DEFAULT_VIEW_LIMIT  # noqa: E402

CAPABILITY_GROUPS = (
    ("source_harvesting", "data_extraction", "note_taking"),
    ("code_writing", "file_editing"),
    ("multi_step", "note_taking"),
)


def teammates_for(size: int) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Build a roster of ``size`` teammates covering every task family.

    Extra teammates take the same capability tags as the first three, so the
    router has a genuine choice -- otherwise the additional agents would sit
    idle and the experiment would measure nothing.
    """
    roster: list[tuple[str, tuple[str, ...]]] = []
    for index in range(size):
        skills = CAPABILITY_GROUPS[index % len(CAPABILITY_GROUPS)]
        roster.append((f"agent{index + 1}", skills))
    return tuple(roster)


def run_size(size: int, base: Path, tasks: int) -> dict:
    scenario = build_scenario(
        base / f"team-{size}",
        teammates=teammates_for(size),
    )
    try:
        specs = load_dev_set()[:tasks] if tasks else load_dev_set()
        scenario.run_specs(specs, run_label=f"n{size}", distill_every=0)

        views = []
        for member in scenario.team.roster():
            if member.is_lead:
                continue
            views.append(len(scenario.room.render_for(member.name)))

        records = scenario.metrics.records()
        workers = len(views)
        return {
            "size": size,
            "messages": scenario.room.stats()["messages"],
            "view_chars_mean": statistics.fmean(views) if views else 0.0,
            "view_chars_max": max(views) if views else 0,
            # Per-agent context is bounded by the window; the *total* context the
            # team spends reading the same transcript is not.
            "aggregate_chars": (statistics.fmean(views) if views else 0.0) * workers,
            "window": DEFAULT_VIEW_LIMIT,
            "saturated": scenario.room.stats()["messages"] > DEFAULT_VIEW_LIMIT,
            "tool_calls": statistics.fmean(r.num_tool_calls for r in records)
            if records
            else 0.0,
            "runs": len(records),
        }
    finally:
        scenario.close()


def render(rows: list[dict], *, tasks: int) -> str:
    lines = [
        "# Scaling report — the group chat as the team grows",
        "",
        f"Same task set ({tasks} tasks), deterministic mock model, only the team"
        " size varies.",
        "",
        "| Teammates | Room messages | View an agent reads (chars) | Team-wide reading (chars) | Window | View saturated | Mean tool calls |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row['size']} | {row['messages']} | {row['view_chars_mean']:.0f} "
            f"(max {row['view_chars_max']}) | {row['aggregate_chars']:.0f} | "
            f"{row['window']} | "
            f"{'yes' if row['saturated'] else 'no'} | {row['tool_calls']:.2f} |"
        )
    lines.append("")

    if rows:
        first, last = rows[0], rows[-1]
        lines += [
            "## What this shows",
            "",
            f"Going from {first['size']} to {last['size']} teammates multiplied the",
            f"room traffic by {last['messages'] / max(first['messages'], 1):.2f}x, but the",
            f"transcript an individual agent reads moved from "
            f"{first['view_chars_mean']:.0f} to {last['view_chars_mean']:.0f} characters.",
            "",
        ]
        if last["saturated"] and first["saturated"]:
            lines += [
                "**The view does not grow with the team: it is capped by the",
                f"window.** Once the room holds more than {DEFAULT_VIEW_LIMIT}",
                "messages, every agent reads the most recent ones and nothing",
                "earlier. So the usual fear -- 'broadcast drowns the context as",
                "the team grows' -- is not what happens here.",
                "",
                "The real cost is the other one: **context is dropped, not",
                "bounded**. An agent that was offline for a while comes back to a",
                "window that no longer contains what was decided while it was",
                "away. A window makes the cost predictable and makes the loss",
                "silent, which is a different failure rather than a smaller one.",
                "",
                "This is the argument for a task board and a mailbox next to the",
                "group chat: durable state and addressed messages survive the",
                "window, and the broadcast becomes a notification layer.",
                "",
            ]
            if first["aggregate_chars"]:
                lines += [
                    f"**The cost that does scale is the aggregate.** Per agent the",
                    f"transcript is capped, but every agent reads it, so the",
                    f"team-wide reading cost went from "
                    f"{first['aggregate_chars']:.0f} to "
                    f"{last['aggregate_chars']:.0f} characters "
                    f"({last['aggregate_chars'] / first['aggregate_chars']:.2f}x) as the",
                    "roster grew. A broadcast is free per message and linear in",
                    "recipients, which is exactly why the topology question is",
                    "\"who needs to know\" rather than \"how do we send it\".",
                    "",
                ]
        elif not last["saturated"]:
            lines += [
                "The room never exceeded the window, so no context was dropped and",
                "the view scales with traffic. Push the team or the task count",
                "higher to see the capped regime.",
                "",
            ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    import tempfile

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sizes",
        default="3,5,7",
        help=(
            "comma-separated teammate counts. Seven is the ceiling: the Team "
            "caps membership at eight including the Lead, and that cap is "
            "itself a finding rather than an inconvenience."
        ),
    )
    parser.add_argument("--tasks", type=int, default=12, help="how many tasks to run")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    sizes = [int(part) for part in args.sizes.split(",") if part.strip()]
    base = Path(tempfile.mkdtemp(prefix="agentevo-scaling-"))

    rows = []
    for size in sizes:
        row = run_size(size, base, args.tasks)
        rows.append(row)
        print(
            f"teammates={size:2}  room messages={row['messages']:4}  "
            f"view={row['view_chars_mean']:.0f} chars "
            f"(max {row['view_chars_max']})  saturated={row['saturated']}"
        )

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(render(rows, tasks=args.tasks), encoding="utf-8")
        print(f"report written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
