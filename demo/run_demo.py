#!/usr/bin/env python3
"""A readable end-to-end walkthrough of one goal.

Run it with::

    python demo/run_demo.py

It prints, in order:

1. the team the Lead assembles,
2. each sub-task being delegated and executed,
3. the memory that distillation produced,
4. the same task family run again, showing what changed,
5. the metric summary.

Everything runs offline against the deterministic mock model, so the output is
identical on every machine.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agentevo import build_scenario, load_dev_set  # noqa: E402


def rule(title: str) -> None:
    print()
    print("=" * 72)
    print(title)
    print("=" * 72)


def main() -> int:
    base = Path(tempfile.mkdtemp(prefix="agentevo-demo-"))
    scenario = build_scenario(base)

    rule("1. The Lead assembles a team")
    for member in scenario.team.roster():
        skills = ", ".join(member.skills) or "-"
        print(f"  {member.role:8s} {member.name:12s} skills: {skills}")

    # Two tasks from one family, so the second can benefit from the first.
    specs = [spec for spec in load_dev_set() if spec.family == "note_taking"][:3]

    rule("2. Delegating and running the first goal")
    goal = scenario.run_specs(specs, run_label="demo", distill_every=1, goal="Write the notes")
    for step in goal.steps:
        result = step.result
        owner = step.step.owner
        outcome = result.outcome if result else "not run"
        calls = result.num_tool_calls if result else 0
        print(
            f"  {step.step.title:16s} owner={owner:12s} "
            f"outcome={outcome:8s} tools={calls} status={step.task_status}"
        )
    print()
    print(goal.summary)

    rule("3. What distillation learned")
    for name, stats in scenario.memory_stats().items():
        if not stats["episodes"]:
            continue
        print(f"  agent {name}: {stats['episodes']} episode(s), "
              f"{stats['lessons_active']} active lesson(s), "
              f"{stats['skills_total']} skill(s)")
        for lesson in scenario.memories[name].lessons():
            print(f"      [{lesson.status}] {lesson.lesson_id}: {lesson.statement}")

    rule("4. Same family again — the memory should now be used")
    later = [spec for spec in load_dev_set() if spec.family == "note_taking"][3:]
    goal2 = scenario.run_specs(later, run_label="demo", distill_every=1, goal="More notes")
    for step in goal2.steps:
        result = step.result
        recalled = [item.ref_id for item in (result.recalled if result else [])]
        print(
            f"  {step.step.title:16s} outcome={result.outcome if result else '-':8s} "
            f"tools={result.num_tool_calls if result else 0} recalled={recalled}"
        )

    rule("5. Metrics")
    overall = scenario.metrics.overall()
    print(f"  runs                 : {overall.runs}")
    print(f"  Task Completion Rate : {overall.completion_rate:.1%}")
    print(f"  mean execution time  : {overall.mean_duration_sec:.4f} s")
    print(f"  mean tool calls      : {overall.mean_tool_calls:.2f}")
    print()
    print(f"  artefacts are under {base}")
    print("  (timings are near zero because the mock model runs in-process)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
