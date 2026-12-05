#!/usr/bin/env python3
"""Run the Canvas mid-test scenarios through the agentevo core.

The Canvas package defines roles and two tasks per scenario, but deliberately
leaves the harness open. This driver keeps one Scenario (room, team board and
memory) per scenario and sends its two tasks sequentially to the same team.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agentevo import HKGAILLM, Message, ScriptedChannel, build_scenario  # noqa: E402
from agentevo.goals import ClarificationRequired  # noqa: E402
from agentevo.skill_experience import Portfolio, SkillExperience  # noqa: E402
from agentevo.skill_registry import load_registry, read_registry_files  # noqa: E402
from agentevo.tools import DuckDuckGoBackend  # noqa: E402

DEFAULT_MAX_TASKS = 3


ROLE_BLOCK = re.compile(
    r"^##\s+.*?\(([^)]+)\)\s*\n+```text\n(.*?)\n```",
    re.MULTILINE | re.DOTALL,
)
TASK_BLOCK = re.compile(r"```text\n(.*?)\n```", re.DOTALL)

ASSUMPTIONS = {
    "room usage": (
        "Use the same booking rules and records from the meeting-room system. "
        "Assume the manager wants a date-range dashboard; daily and hourly "
        "summaries are sufficient, with cancelled-booking rate shown."
    ),
    "meeting room": (
        "Please build a simple local browser-accessible web app using Python "
        "standard library. Assume five rooms, ten users, open access without "
        "login, one-hour slots with a four-hour maximum, no recurring bookings. "
        "Do not integrate with the spreadsheet; use a local server."
    ),
    "news report": (
        "Choose a recent, verifiable HKUST-related AI event and write for "
        "students and faculty. Use public sources; include a concise newsletter "
        "version and a web version. Flag any uncertainty explicitly."
    ),
    "fact-check": (
        "Treat the claim as a factual claim about a current technical system. "
        "Use accessible, authoritative sources and explain uncertainty; do not "
        "overstate detector reliability."
    ),
    "investment proposal": (
        "Assume a 25-year-old investor with HKD 1,000,000, a five-year horizon, "
        "moderate risk tolerance, and diversified US stocks. This is a simulated "
        "proposal, not personalized financial advice; explain risks and assumptions."
    ),
    "semiconductor": (
        "Prepare an end-of-2026 investment-research presentation for the fund "
        "team. Focus on AI/data-center demand, foundry leadership, memory cycles, "
        "China exposure and valuation risk. Deliver standalone HTML slides."
    ),
}


def clarification_for(task: str) -> str:
    lower = task.lower()
    if "dashboard" in lower or "room usage" in lower:
        return ASSUMPTIONS["room usage"]
    for marker, answer in ASSUMPTIONS.items():
        if marker in lower:
            return answer
    return (
        "Please use reasonable, explicitly stated assumptions and proceed. "
        "Keep the existing team unchanged unless I explicitly approve a change."
    )


@dataclass(frozen=True)
class ScenarioSpec:
    name: str
    roles: dict[str, str]
    tasks: tuple[str, str]


class RolePrefixedLLM:
    """Apply a role prompt to every lead call, including native tool calls."""

    def __init__(self, inner, prompt: str):
        self.inner = inner
        self.prompt = prompt.strip()

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def _with_role(self, messages: list[Message]) -> list[Message]:
        if messages and messages[0].role == "system":
            return [
                Message("system", f"{self.prompt}\n\n{messages[0].content}"),
                *messages[1:],
            ]
        return [Message("system", self.prompt), *messages]

    def complete(self, messages):
        return self.inner.complete(self._with_role(messages))

    def complete_structured(self, messages, schema):
        return self.inner.complete_structured(self._with_role(messages), schema)

    def complete_action(self, messages, registry):
        return self.inner.complete_action(self._with_role(messages), registry)


def load_scenarios(root: Path) -> list[ScenarioSpec]:
    scenarios = []
    for directory in sorted(root.iterdir()):
        if not directory.is_dir() or directory.name == "__MACOSX":
            continue
        role_file = directory / "01_role_initialization.md"
        task_files = [directory / "02_task_1.md", directory / "03_task_2.md"]
        if not role_file.exists() or not all(path.exists() for path in task_files):
            continue
        roles = {
            match.group(1): match.group(2).strip()
            for match in ROLE_BLOCK.finditer(role_file.read_text(encoding="utf-8"))
        }
        if not roles:
            raise ValueError(f"{directory}: no role prompts")
        tasks = []
        for path in task_files:
            match = TASK_BLOCK.search(path.read_text(encoding="utf-8"))
            if not match:
                raise ValueError(f"{path}: no text task block")
            tasks.append(match.group(1).strip())
        scenarios.append(ScenarioSpec(directory.name, roles, tuple(tasks)))
    if not scenarios:
        raise ValueError(f"no scenarios found under {root}")
    return scenarios


def run_scenario(
    spec: ScenarioSpec,
    base: Path,
    *,
    max_steps: int,
    max_tasks: int,
    parallel: int,
    review_context_chars: int,
    task_index: int | None,
    skill_snapshot,
    experience: SkillExperience,
) -> dict:
    lead_id = next(iter(spec.roles))
    team = [(name, (f"role:{name}",)) for name in spec.roles if name != lead_id]
    human = ScriptedChannel(
        default=(
            "Please use reasonable assumptions and proceed. "
            "Keep the existing team unchanged unless I explicitly approve a change."
        )
    )
    lead = RolePrefixedLLM(HKGAILLM(), spec.roles[lead_id])
    factory = lambda name: HKGAILLM()  # noqa: E731
    scenario = build_scenario(
        base,
        clean=True,
        teammates=team,
        lead_llm=lead,
        llm_factory=factory,
        human=human,
        sandbox="docker",
        with_execution_tools=True,
        with_web_tools=True,
        search=DuckDuckGoBackend(),
        allow_network=True,
        allow_git_push=False,
        record_human_log=True,
        max_steps=max_steps,
        max_members=8,
        skill_snapshot=skill_snapshot,
        share_learning=False,
    )
    runs = []
    try:
        for name, prompt in spec.roles.items():
            if name in scenario.agents:
                scenario.agents[name].system_note = (
                    prompt
                    + "\n\nWork only inside this group. Use the supplied tools, "
                    "register deliverables with submit_artifact, and collaborate "
                    "with the other named roles. Do not claim work you did not run."
                )
        selected_tasks = (
            list(enumerate(spec.tasks, 1))
            if task_index is None
            else [(task_index, spec.tasks[task_index - 1])]
        )
        for index, task in selected_tasks:
            portfolios = experience.portfolios(skill_snapshot)
            for name, agent in scenario.agents.items():
                agent.portfolio = portfolios.get(f"{spec.name}:{name}", Portfolio())
            started = time.monotonic()
            print(f"\n=== {spec.name} / task {index} ===", flush=True)
            active_task = task
            for clarification_round in range(3):
                try:
                    result = scenario.run_goal(
                        active_task,
                        parallel=parallel,
                        max_tasks=max_tasks,
                        review_context_chars=review_context_chars,
                        on_experience=lambda event: experience.record(
                            spec.name, f"{spec.name}:{event['agent']}", event, skill_snapshot
                        ),
                        on_event=lambda event: print(
                            f"[{event.get('kind')}] {event.get('message', '')[:220]}",
                            flush=True,
                        ),
                    )
                    break
                except ClarificationRequired as exc:
                    answer = clarification_for(active_task)
                    print(f"CLARIFICATION: {exc}\nANSWER: {answer}", flush=True)
                    active_task += f"\n\nHuman clarification: {answer}"
            else:
                raise RuntimeError(f"task still needs clarification: {task[:120]}")
            runs.append(
                {
                    "task": index,
                    "outcome": result.outcome,
                    "duration_sec": round(time.monotonic() - started, 2),
                    "directory": result.directory,
                    "review": result.review,
                    "tasks": result.tasks,
                    "plan": result.plan,
                }
            )
            print(
                f"RESULT {spec.name} task {index}: {result.outcome} "
                f"({runs[-1]['duration_sec']}s) {result.directory}",
                flush=True,
            )
            if result.outcome != "success":
                print(
                    f"STOP {spec.name}: task {index} did not pass; "
                    "later tasks in this scenario would lack a valid baseline.",
                    flush=True,
                )
                break
    finally:
        scenario.close()
    return {"scenario": spec.name, "roles": spec.roles, "runs": runs}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--test-root", type=Path, default=ROOT / "test_sets" / "Mid_Test")
    parser.add_argument("--work-dir", type=Path, default=ROOT / ".eval-work" / "mid-test")
    parser.add_argument("--only", type=int, action="append", help="scenario number to run (repeatable)")
    parser.add_argument("--max-steps", type=int, default=20)
    parser.add_argument("--max-tasks", type=int, default=DEFAULT_MAX_TASKS)
    parser.add_argument("--parallel", type=int, default=3)
    parser.add_argument("--review-context-chars", type=int, default=160_000)
    parser.add_argument("--task-index", type=int, choices=(1, 2))
    parser.add_argument("--max-replans", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.max_replans is not None:
        print("--max-replans is deprecated; the framework uses the live team size.", file=sys.stderr)
    scenarios = load_scenarios(args.test_root)
    if args.only:
        scenarios = [spec for index, spec in enumerate(scenarios, 1) if index in args.only]
        if not scenarios:
            parser.error("--only selected no scenarios")
    args.work_dir.mkdir(parents=True, exist_ok=True)
    skill_snapshot = load_registry(read_registry_files(ROOT), commit="working-tree")
    experience_path = args.work_dir / "skill_experience.sqlite3"
    experience = SkillExperience(lambda: sqlite3.connect(experience_path, timeout=30))
    print(f"SKILLS {len(skill_snapshot.skills)} registry entries; experience {experience_path}", flush=True)
    summary = []
    for spec in scenarios:
        result = run_scenario(
            spec,
            args.work_dir / re.sub(r"[^A-Za-z0-9_-]+", "-", spec.name),
            max_steps=args.max_steps,
            max_tasks=args.max_tasks,
            parallel=args.parallel,
            review_context_chars=args.review_context_chars,
            task_index=args.task_index,
            skill_snapshot=skill_snapshot,
            experience=experience,
        )
        summary.append(result)
    output = args.work_dir / "summary.json"
    output.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nSUMMARY {output}", flush=True)
    return 0 if all(
        run["outcome"] == "success"
        for scenario in summary
        for run in scenario["runs"]
    ) else 1


if __name__ == "__main__":
    raise SystemExit(main())
