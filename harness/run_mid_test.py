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
import sys
import time
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agentevo import HKGAILLM, Message, ScriptedChannel, build_scenario  # noqa: E402
from agentevo.goals import ClarificationRequired  # noqa: E402
from agentevo.tools import DuckDuckGoBackend  # noqa: E402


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
    tasks: tuple[str, ...]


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
    if isinstance(root, Path) and root.is_file():
        with zipfile.ZipFile(root) as archive:
            return load_scenarios(zipfile.Path(archive))
    scenarios = []
    for directory in sorted(root.iterdir(), key=lambda p: p.name):
        if not directory.is_dir() or directory.name == "__MACOSX":
            continue
        role_file = directory / "01_role_initialization.md"
        numbered = sorted((int(match[1]), p.name) for p in directory.iterdir()
                          if (match := re.fullmatch(r"\d+_task_(\d+)\.md", p.name)))
        task_files = [directory / name for _, name in numbered]
        if numbered and [n for n, _ in numbered] != list(range(1, len(numbered) + 1)):
            raise ValueError(f"nonconsecutive task numbers in {directory}")
        if not role_file.exists() or not task_files:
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
    parallel: int,
    max_replans: int,
    task_index: int | None,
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
        progress = {i: {"task": i, "state": "pending"} for i, _ in selected_tasks}
        def checkpoint(index, state, **data):
            progress[index] = {"task": index, "state": state, **data}
            path = base / "task-index.json"
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(list(progress.values()), indent=2), encoding="utf-8")
            tmp.replace(path)
        for index, task in selected_tasks:
            checkpoint(index, "started")
            started = time.monotonic()
            print(f"\n=== {spec.name} / task {index} ===", flush=True)
            active_task = task
            for clarification_round in range(3):
                try:
                    result = scenario.run_goal(
                        active_task,
                        parallel=parallel,
                        max_replans=max_replans,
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
            checkpoint(index, result.outcome, directory=str(result.directory),
                       successful_subtasks=sum(r["status"] == "success" for r in result.tasks.values()))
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
    finally:
        scenario.close()
    return {"scenario": spec.name, "roles": spec.roles, "runs": runs}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--test-root", type=Path, default=(ROOT / "Mid_Test.zip" if (ROOT / "Mid_Test.zip").exists() else ROOT / "test_sets" / "Mid_Test"))
    parser.add_argument("--work-dir", type=Path, default=ROOT / ".eval-work" / "mid-test")
    parser.add_argument("--only", type=int, action="append", help="scenario number to run (repeatable)")
    parser.add_argument("--max-steps", type=int, default=20)
    parser.add_argument("--parallel", type=int, default=3)
    parser.add_argument("--max-replans", type=int, default=2)
    parser.add_argument("--task-index", type=int)
    args = parser.parse_args(argv)
    scenarios = load_scenarios(args.test_root)
    if args.only:
        scenarios = [spec for index, spec in enumerate(scenarios, 1) if index in args.only]
        if not scenarios:
            parser.error("--only selected no scenarios")
    if args.task_index is not None and any(not 1 <= args.task_index <= len(s.tasks) for s in scenarios):
        parser.error("task index outside scenario")
    args.work_dir = args.work_dir / uuid.uuid4().hex
    args.work_dir.mkdir(parents=True, exist_ok=True)
    summary = []
    for spec in scenarios:
        result = run_scenario(
            spec,
            args.work_dir / re.sub(r"[^A-Za-z0-9_-]+", "-", spec.name),
            max_steps=args.max_steps,
            parallel=args.parallel,
            max_replans=args.max_replans,
            task_index=args.task_index,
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
