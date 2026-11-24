#!/usr/bin/env python3
"""Turn successful Mid_Test runs into an experimental canonical Skill registry."""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.casefold()).strip("-")[:60]


def latest_task_records(run_dir: Path) -> dict[str, dict]:
    latest = {}
    for path in sorted(run_dir.glob("task-task_*-v*.json")):
        value = json.loads(path.read_text(encoding="utf-8"))
        match = re.search(r"task-(task_\d+)-v\d+\.json$", path.name)
        if not match:
            continue
        task_id = match.group(1)
        previous = latest.get(task_id)
        if previous is None or int(value.get("version", 0)) >= int(
            previous.get("version", 0)
        ):
            latest[task_id] = value
    return latest


def create_skill(summary_row: dict, run: dict, output_root: Path) -> dict:
    run_dir = Path(run["directory"])
    events = [
        json.loads(line)
        for line in (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    goal = next(
        (row.get("goal", "") for row in events if row.get("kind") == "run_started"),
        "",
    )
    latest = latest_task_records(run_dir)
    successful = {
        task_id: record
        for task_id, record in latest.items()
        if record.get("status") == "success"
    }
    if not successful:
        return {}

    scenario = summary_row["scenario"]
    skill_id = slug(f"midtest-{scenario}-task-{run['task']}")
    version_sections = []
    tool_names = []
    acceptance = []
    for task in run.get("plan", {}).get("tasks", []):
        task_id = task.get("id")
        record = successful.get(task_id)
        if record is None:
            continue
        tools = []
        for item in record.get("execution", []):
            name = item.get("tool")
            if item.get("ok") and name and name not in tools:
                tools.append(name)
        tool_names.extend(name for name in tools if name not in tool_names)
        acceptance.extend(task.get("acceptance", []))
        version_sections.append(
            "\n".join(
                [
                    f"### Successful step: {task_id} ({record.get('assignee', '')})",
                    f"Task: {task.get('description', '')}",
                    f"Observed successful tools: {', '.join(tools) or '(none)'}",
                    "Acceptance:",
                    *[f"- {item}" for item in task.get("acceptance", [])],
                    f"Evidence: {record.get('feedback', '')[:1200]}",
                ]
            )
        )

    failures = []
    for path in sorted(run_dir.glob("task-task_*-v*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("status") == "failure" and record.get("error"):
            failures.append(str(record["error"]).splitlines()[0][:500])
    body = "\n\n".join(
        [
            f"# Distilled Mid_Test capability: {scenario} task {run['task']}",
            "## Applies when",
            goal[:1600],
            "## Verified method",
            *version_sections,
            "## Failure modes observed",
            *([f"- {item}" for item in sorted(set(failures))] or ["- None recorded."]),
            "## Evidence",
            f"Successful source run: {run_dir}",
        ]
    )
    summary = goal.strip().splitlines()[0][:240] if goal.strip() else scenario
    manifest = {
        "schema_version": 1,
        "id": skill_id,
        "name": f"Distilled {scenario} task {run['task']}",
        "version": "0.1.0",
        "status": "active",
        "summary": summary,
        "owners": ["mid-test-distiller"],
        "task_families": ["goal_task"],
        "tools": ["write_file", "append_file", "run_command", "submit_artifact"],
        "applies_when": [
            f"A Mid_Test task resembles {scenario} task {run['task']}.",
            "The task needs a verified implementation plus independent acceptance checks.",
        ],
        "does_not_apply_when": [
            "The task requires external evidence not present in the source run.",
        ],
        "variants": [
            {
                "id": "deepseek-native-tools",
                "path": "variants/deepseek-native-tools.md",
                "models": ["deepseek-chat", "deepseek-reasoner"],
                "tools": [
                    "write_file",
                    "append_file",
                    "run_command",
                    "submit_artifact",
                ],
            }
        ],
        "provenance": {
            "source_skills": [],
            "experiments": [str(run_dir)],
            "evidence": ["successful Mid_Test artifacts and reviews"],
        },
        "improvements": [],
    }
    cases = {
        "schema_version": 1,
        "cases": [
            {
                "id": "verified-mid-test",
                "description": (
                    "The distilled method preserves the successful acceptance "
                    "criteria and execution evidence."
                ),
            }
        ],
    }
    prefix = output_root / "skills" / "distilled" / skill_id
    prefix.mkdir(parents=True, exist_ok=True)
    (prefix / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (prefix / "SKILL.md").write_text(body.rstrip() + "\n", encoding="utf-8")
    (prefix / "evals").mkdir(exist_ok=True)
    (prefix / "evals" / "cases.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (prefix / "variants").mkdir(exist_ok=True)
    (prefix / "variants" / "deepseek-native-tools.md").write_text(
        "Use one native tool call at a time. Keep large files below 6000 "
        "characters per write and use append_file for later chunks. Register "
        "the implementation and verification evidence before finishing.\n",
        encoding="utf-8",
    )
    return {
        "id": skill_id,
        "scenario": scenario,
        "task": run["task"],
        "source": str(run_dir),
        "tools": tool_names,
        "acceptance": acceptance,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    summary = json.loads((args.run_root / "summary.json").read_text(encoding="utf-8"))
    if args.output.exists():
        shutil.rmtree(args.output)
    args.output.mkdir(parents=True)
    created = []
    for scenario in summary:
        for run in scenario.get("runs", []):
            if run.get("outcome") != "success":
                continue
            item = create_skill(scenario, run, args.output)
            if item:
                created.append(item)
    result = {"skills": created, "count": len(created)}
    (args.output / "distillation.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if created else 1


if __name__ == "__main__":
    raise SystemExit(main())
