#!/usr/bin/env python3
"""A readable end-to-end walkthrough of one goal.

Run it with::

    python demo/run_demo.py

It prints, in order:

1. the team the Lead assembles, and the shared room they all read,
2. each sub-task being delegated and executed, with the room transcript,
3. a task the agent runs real code for, showing the program's own output,
4. a task where the agent stops and asks the human,
5. the memory that distillation produced,
6. the same task family run again, showing what changed,
7. the metric summary.

Everything runs offline against the deterministic mock model, so the output is
identical on every machine.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agentevo import build_scenario, load_dev_set  # noqa: E402
from agentevo.hitl import ScriptedChannel  # noqa: E402
from agentevo.mock import make_search_backend  # noqa: E402
from agentevo.room import render_transcript  # noqa: E402


def rule(title: str) -> None:
    print()
    print("=" * 72)
    print(title)
    print("=" * 72)


def main() -> int:
    base = Path(tempfile.mkdtemp(prefix="agentevo-demo-"))
    # A scripted human so the demo never blocks on stdin. Every answer is
    # recorded, and the exchange count is printed at the end.
    human = ScriptedChannel(replies=["use the second source", "yes"], default="yes")
    scenario = build_scenario(
        base,
        human=human,
        with_web_tools=True,
        search=make_search_backend(),
        allow_network=True,
        record_human_log=True,
    )

    try:
        rule("1. The Lead assembles a team")
        for member in scenario.team.roster():
            skills = ", ".join(member.skills) or "-"
            print(f"  {member.role:8s} {member.name:12s} skills: {skills}")
        print()
        print(f"  shared room '{scenario.room.room_id}': "
              f"{', '.join(p.name for p in scenario.room.participants())}")

        # One family, three attempts to learn from and one to benefit. The family
        # matters: `data_extraction` has a single capable teammate, while
        # `note_taking` is shared by two. Routing rotates shared families between
        # their capable agents, and because each agent's exploration cycle is its
        # own, a family split across two agents never accumulates three attempts in
        # either one -- so the demo stopped demonstrating learning.
        #
        # That interaction is real and worth knowing about (rotation trades
        # learning speed for balance), but a demo is supposed to show the mechanism
        # working, not a second-order effect of it.
        DEMO_FAMILY = "data_extraction"
        specs = [spec for spec in load_dev_set() if spec.family == DEMO_FAMILY][:3]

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

        rule("3. The shared room saw the whole exchange")
        print(render_transcript(scenario.room))

        rule("4. Private chat: one member, not the room")
        room_before = len(scenario.room.transcript())
        scenario.team.send(
            "lead", "writer", "house convention: title / summary / owner, one line each"
        )
        print(f"  room messages before the DM : {room_before}")
        print(f"  room messages after the DM  : {len(scenario.room.transcript())} "
              "(a private message must not appear in the room)")
        waiting = scenario.team.inbox("writer")
        print(f"  writer's unread inbox       : "
              f"{[m.content for m in waiting]}")

        private_specs = [s for s in load_dev_set() if s.family == "multi_step"][:1]
        scenario.run_specs(private_specs, run_label="demo", goal="Private handover")
        print(f"  writer's unread inbox after : {scenario.team.inbox('writer')} "
              "(reading it is what clears it)")

        rule("5. A task the agent executes code for")
        exec_specs = [s for s in load_dev_set() if s.family == "code_execution"][:1]
        goal_exec = scenario.run_specs(exec_specs, run_label="demo", goal="Run a program")
        step = goal_exec.steps[0]
        for invocation in step.result.invocations:
            print(f"  {invocation.tool:12s} ok={invocation.ok}")
            print(f"      {invocation.output.strip().splitlines()[0][:100]}")
        workspace = scenario.registry.for_agent(step.step.owner)
        if workspace.exists("output.txt"):
            print()
            print(f"  {step.step.owner}/output.txt -> "
                  f"{workspace.read('output.txt').strip()!r}  (the program's real stdout)")

        rule("6. A task where the agent asks the human")
        print(f"  questions asked so far: {len(human.asked)}")
        for question in human.asked:
            print(f"    -> {question.text}")

        rule("7. What distillation learned")
        for name, stats in scenario.memory_stats().items():
            if not stats["episodes"]:
                continue
            print(f"  agent {name}: {stats['episodes']} episode(s), "
                  f"{stats['lessons_active']} active lesson(s), "
                  f"{stats['skills_total']} skill(s)")
            for lesson in scenario.memories[name].lessons():
                print(f"      [{lesson.status}] {lesson.lesson_id}: {lesson.statement}")

        rule("8. Same family again — the memory should now be used")
        later = [spec for spec in load_dev_set() if spec.family == DEMO_FAMILY][3:]
        goal2 = scenario.run_specs(later, run_label="demo", distill_every=1, goal="More notes")
        for step in goal2.steps:
            result = step.result
            recalled = [item.ref_id for item in (result.recalled if result else [])]
            print(
                f"  {step.step.title:16s} outcome={result.outcome if result else '-':8s} "
                f"tools={result.num_tool_calls if result else 0} recalled={recalled}"
            )

        rule("9. Metrics")
        overall = scenario.metrics.overall()
        print(f"  runs                 : {overall.runs}")
        print(f"  Task Completion Rate : {overall.completion_rate:.1%}")
        print(f"  mean execution time  : {overall.mean_duration_sec:.4f} s")
        print(f"  mean tool calls      : {overall.mean_tool_calls:.2f}")
        print(f"  human questions      : {overall.human_questions}")
        print(f"  sandbox backend      : {scenario.sandbox.name}")
        print(f"  private messages read: {sum(r.unread_messages for r in scenario.metrics.records())}")
        print()
        print(f"  artefacts are under {base}")
        print("  (timings are near zero for the mock model; only code_execution")
        print("   has real duration, because it actually starts a process)")
        return 0
    finally:
        scenario.close()


if __name__ == "__main__":
    raise SystemExit(main())
