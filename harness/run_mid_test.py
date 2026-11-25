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
import subprocess
import sys
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agentevo import (  # noqa: E402
    HKGAILLM,
    RolePrefixedLLM,
    ScriptedChannel,
    build_scenario,
    deepseek_llm_for_role,
)
from agentevo.goals import ClarificationRequired  # noqa: E402
from agentevo.budget import DEFAULT_GOAL_STEPS, DEFAULT_TASK_STEPS  # noqa: E402
from agentevo.deepseek_research import (  # noqa: E402
    DeepSeekFetchBackend,
    DeepSeekSearchBackend,
)
from agentevo.skill_registry import load_registry, read_registry_files  # noqa: E402
from agentevo.tools import DuckDuckGoBackend  # noqa: E402

DEFAULT_MAX_TASKS = 3


ROLE_BLOCK = re.compile(
    r"^##\s+.*?\(([^)]+)\)\s*\n+```text\n(.*?)\n```",
    re.MULTILINE | re.DOTALL,
)
TASK_BLOCK = re.compile(r"```text\n(.*?)\n```", re.DOTALL)
TASK_FILE = re.compile(
    r"^\d+_task(?:(?:_|\()(?P<number>\d+)\)?)?\.md$"
)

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
    tasks: tuple[str, ...]


def load_scenarios(root: Path) -> list[ScenarioSpec]:
    if isinstance(root, Path) and root.is_file():
        with zipfile.ZipFile(root) as archive:
            return load_scenarios(zipfile.Path(archive))
    scenarios = []
    entries = list(root.iterdir())
    candidates = (
        [root]
        if any(
            path.name.startswith("01_role_initialization")
            for path in entries
        )
        else sorted(
            (path for path in entries if path.is_dir()),
            key=lambda path: path.name,
        )
    )
    for directory in candidates:
        if not directory.is_dir() or directory.name == "__MACOSX":
            continue
        children = list(directory.iterdir())
        role_files = sorted(
            (
                path
                for path in children
                if path.name.startswith("01_role_initialization")
                and path.name.endswith(".md")
            ),
            key=lambda path: path.name,
        )
        numbered_tasks = []
        for path in children:
            match = TASK_FILE.fullmatch(path.name)
            if match:
                numbered_tasks.append((int(match.group("number") or 1), path))
        numbered_tasks.sort()
        task_files = [path for _, path in numbered_tasks]
        if not role_files or not task_files:
            continue
        role_file = role_files[0]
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


def load_skill_snapshot(root: Path = ROOT):
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True
        ).strip()
        source = "mid-test-working-tree"
    except subprocess.CalledProcessError:
        commit = f"experiment:{root.name}"
        source = "experiment"
    return load_registry(
        read_registry_files(root),
        commit=commit,
        source=source,
    )


def run_scenario(
    spec: ScenarioSpec,
    base: Path,
    *,
    max_steps: int,
    max_tasks: int,
    parallel: int,
    max_replans: int,
    review_context_chars: int,
    task_index: int | None,
    skill_snapshot=None,
    backend: str = "deepseek",
    model: str | None = None,
    lead_model: str | None = None,
    llm_factory=None,
    search=None,
    fetch=None,
) -> dict:
    lead_id = next(iter(spec.roles))
    team = [(name, (f"role:{name}",)) for name in spec.roles if name != lead_id]
    human = ScriptedChannel(
        default=(
            "Please use reasonable assumptions and proceed. "
            "Keep the existing team unchanged unless I explicitly approve a change."
        )
    )
    def make_model(role):
        if llm_factory is not None:
            return llm_factory(role)
        if backend == "hkgai":
            selected = lead_model if role == lead_id and lead_model else model
            return HKGAILLM(model=selected or "")
        selected = (
            lead_model
            if role == lead_id and lead_model
            else model or ""
        )
        return deepseek_llm_for_role(role, model=selected)

    lead = RolePrefixedLLM(make_model(lead_id), spec.roles[lead_id])
    factory = make_model
    if search is None and fetch is None:
        if llm_factory is None and backend == "deepseek":
            search = DeepSeekSearchBackend()
            fetch = DeepSeekFetchBackend()
        else:
            search = DuckDuckGoBackend()
    scenario = build_scenario(
        base,
        clean=True,
        teammates=team,
        lead_llm=lead,
        llm_factory=factory,
        human=human,
        sandbox="docker",
        with_execution_tools=True,
        with_web_tools=search is not None or fetch is not None,
        search=search,
        fetch=fetch,
        allow_network=search is not None or fetch is not None,
        allow_git_push=False,
        record_human_log=True,
        max_steps=DEFAULT_TASK_STEPS,
        max_members=8,
        skill_snapshot=skill_snapshot,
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
            started = time.monotonic()
            print(f"\n=== {spec.name} / task {index} ===", flush=True)
            active_task = task
            for clarification_round in range(3):
                try:
                    result = scenario.run_goal(
                        active_task,
                        parallel=parallel,
                        max_tasks=max_tasks,
                        max_replans=max_replans,
                        review_context_chars=review_context_chars,
                        goal_max_steps=max_steps,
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
    return {
        "scenario": spec.name,
        "roles": spec.roles,
        "runs": runs,
        "skill_registry": (
            {
                "commit": skill_snapshot.commit,
                "digest": skill_snapshot.digest,
                "count": len(skill_snapshot.skills),
            }
            if skill_snapshot is not None
            else None
        ),
    }


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--test-root", type=Path, default=ROOT / "test_sets" / "Mid_Test")
    parser.add_argument("--work-dir", type=Path, default=ROOT / ".eval-work" / "mid-test")
    parser.add_argument("--only", type=int, action="append", help="scenario number to run (repeatable)")
    parser.add_argument(
        "--max-steps",
        type=int,
        default=DEFAULT_GOAL_STEPS,
        help="goal-wide worker model-step ceiling (default: 200)",
    )
    parser.add_argument("--max-tasks", type=int, default=DEFAULT_MAX_TASKS)
    parser.add_argument("--parallel", type=int, default=3)
    parser.add_argument("--max-replans", type=int, default=2)
    parser.add_argument("--review-context-chars", type=int, default=160_000)
    parser.add_argument("--task-index", type=int, choices=(1, 2))
    parser.add_argument(
        "--backend", choices=("deepseek", "hkgai"), default="deepseek"
    )
    parser.add_argument("--model", help="worker model override")
    parser.add_argument("--lead-model", help="Lead model override")
    parser.add_argument(
        "--skills",
        action="store_true",
        help="pin canonical skills from the current working tree into every scenario",
    )
    parser.add_argument(
        "--skills-root",
        type=Path,
        help="Skill registry root for --skills (defaults to this repository)",
    )
    return parser


def parse_args(argv=None):
    return build_parser().parse_args(argv)


def main(argv=None) -> int:
    parser = build_parser()
    args = parse_args(argv)
    scenarios = load_scenarios(args.test_root)
    if args.only:
        scenarios = [spec for index, spec in enumerate(scenarios, 1) if index in args.only]
        if not scenarios:
            parser.error("--only selected no scenarios")
    args.work_dir.mkdir(parents=True, exist_ok=True)
    skill_snapshot = (
        load_skill_snapshot(args.skills_root or ROOT)
        if args.skills
        else None
    )
    if skill_snapshot is not None:
        print(
            f"SKILLS commit={skill_snapshot.commit} "
            f"digest={skill_snapshot.digest} count={len(skill_snapshot.skills)}",
            flush=True,
        )
    summary = []
    for spec in scenarios:
        result = run_scenario(
            spec,
            args.work_dir / re.sub(r"[^A-Za-z0-9_-]+", "-", spec.name),
            max_steps=args.max_steps,
            max_tasks=args.max_tasks,
            parallel=args.parallel,
            max_replans=args.max_replans,
            review_context_chars=args.review_context_chars,
            task_index=args.task_index,
            skill_snapshot=skill_snapshot,
            backend=args.backend,
            model=args.model,
            lead_model=args.lead_model,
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
