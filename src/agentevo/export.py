"""What a monitoring system needs: a health document and a metrics endpoint.

The project has always been able to *report* on itself -- ``harness`` writes a
markdown report and the doctor prints a table -- but a report answers "how did
that experiment go" and is read by a person after the fact. Neither question a
deployment actually asks has an answer:

* **Is this healthy right now?** (:func:`health`) One JSON document: the format
  version, the settings in force, every log with its record count and damage
  counts, and per-agent memory size. ``ok`` is false when anything is
  unreadable or from a newer build, so a health check is one field away from a
  boolean.
* **What are the numbers, in a shape a scraper understands?**
  (:func:`prometheus`) The run log exposed in the text exposition format, so
  completion rate and duration can be graphed over time instead of read per
  experiment.

Deliberately dependency-free: this is a text format and a dict, and adding a
client library to write them would be the kind of dependency that turns a
five-line module into a maintenance problem.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from .config import Settings
from .journal import format_version_of, iter_logs, scan
from .memory import AgentMemory
from .metrics import Metrics
from .schema import SCHEMA_VERSION


def _escape(value: str) -> str:
    """Prometheus label escaping: backslash, quote, newline. Nothing else."""
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _sample(name: str, value: float, **labels: str) -> str:
    if not labels:
        return f"{name} {value}"
    rendered = ",".join(f'{key}="{_escape(str(item))}"' for key, item in sorted(labels.items()))
    return f"{name}{{{rendered}}} {value}"


def metrics_lines(metrics: Metrics) -> list[str]:
    """One run log, as exposition lines."""
    lines: list[str] = []
    records = metrics.records()
    by_label: dict[str, list] = {}
    for record in records:
        by_label.setdefault(record.run_label, []).append(record)

    lines.append("# HELP agentevo_runs_total Runs recorded, by label and outcome.")
    lines.append("# TYPE agentevo_runs_total counter")
    outcomes: Counter[tuple[str, str]] = Counter()
    for record in records:
        outcomes[(record.run_label, record.outcome)] += 1
    for (label, outcome), count in sorted(outcomes.items()):
        lines.append(
            _sample("agentevo_runs_total", count, run_label=label, outcome=outcome)
        )

    lines.append("# HELP agentevo_completion_rate Share of runs that succeeded.")
    lines.append("# TYPE agentevo_completion_rate gauge")
    lines.append(
        "# HELP agentevo_mean_duration_seconds Mean wall-clock seconds per run."
    )
    lines.append("# TYPE agentevo_mean_duration_seconds gauge")
    lines.append("# HELP agentevo_mean_tool_calls Mean tool calls per run.")
    lines.append("# TYPE agentevo_mean_tool_calls gauge")
    lines.append(
        "# HELP agentevo_runs_with_recall Runs where memory handed over something."
    )
    lines.append("# TYPE agentevo_runs_with_recall gauge")
    for label, aggregate in sorted(metrics.by_label().items()):
        lines.append(
            _sample("agentevo_completion_rate", aggregate.completion_rate, run_label=label)
        )
        lines.append(
            _sample(
                "agentevo_mean_duration_seconds",
                aggregate.mean_duration_sec,
                run_label=label,
            )
        )
        lines.append(
            _sample(
                "agentevo_mean_tool_calls", aggregate.mean_tool_calls, run_label=label
            )
        )
        lines.append(
            _sample(
                "agentevo_runs_with_recall", aggregate.runs_with_recall, run_label=label
            )
        )
    return lines


def store_lines(root: Path) -> list[str]:
    """Every log under a store root, as record and damage counts."""
    lines = [
        "# HELP agentevo_store_records Records currently readable in each log.",
        "# TYPE agentevo_store_records gauge",
        "# HELP agentevo_store_unreadable_lines Lines the reader had to skip.",
        "# TYPE agentevo_store_unreadable_lines gauge",
        "# HELP agentevo_store_unsupported_lines Records from a newer build.",
        "# TYPE agentevo_store_unsupported_lines gauge",
    ]
    for path in iter_logs(root):
        good, bad, unsupported = scan(path)
        log = str(path.relative_to(root)) if root in path.parents else path.name
        lines.append(_sample("agentevo_store_records", len(good), log=log))
        lines.append(_sample("agentevo_store_unreadable_lines", len(bad), log=log))
        lines.append(
            _sample("agentevo_store_unsupported_lines", len(unsupported), log=log)
        )
    return lines


def memory_lines(root: Path) -> list[str]:
    """Per-agent memory size, which is the project's own progress bar."""
    memory_root = root / "memory"
    if not memory_root.is_dir():
        return []
    lines = [
        "# HELP agentevo_memory_episodes Task attempts recorded per agent.",
        "# TYPE agentevo_memory_episodes gauge",
        "# HELP agentevo_memory_lessons_active Lessons not yet retired.",
        "# TYPE agentevo_memory_lessons_active gauge",
        "# HELP agentevo_memory_lessons_deprecated Lessons the team outgrew.",
        "# TYPE agentevo_memory_lessons_deprecated gauge",
        "# HELP agentevo_memory_skills Reusable templates per agent.",
        "# TYPE agentevo_memory_skills gauge",
    ]
    for store in sorted(path for path in memory_root.iterdir() if path.is_dir()):
        stats = AgentMemory(store.name, store).stats()
        agent = store.name
        lines.append(_sample("agentevo_memory_episodes", stats["episodes"], agent=agent))
        lines.append(
            _sample("agentevo_memory_lessons_active", stats["lessons_active"], agent=agent)
        )
        lines.append(
            _sample(
                "agentevo_memory_lessons_deprecated",
                stats["lessons_deprecated"],
                agent=agent,
            )
        )
        lines.append(_sample("agentevo_memory_skills", stats["skills_total"], agent=agent))
    return lines


def prometheus(
    *,
    root: Path,
    settings: Settings | None = None,
    runs: Path | None = None,
) -> str:
    """The whole store as one exposition document."""
    settings = settings or Settings.from_env()
    lines = [f"# agentevo schema_version={SCHEMA_VERSION}", f"# root {root}"]
    if runs is not None and Path(runs).exists():
        lines.extend(metrics_lines(Metrics.from_jsonl(runs)))
    lines.extend(store_lines(root))
    lines.extend(memory_lines(root))
    lines.append("# settings " + ", ".join(f"{k}={v}" for k, v in settings.describe().items()))
    return "\n".join(lines) + "\n"


def health(
    *,
    root: Path,
    settings: Settings | None = None,
    runs: Path | None = None,
) -> dict:
    """One document answering "is this store usable right now".

    ``ok`` is the conjunction of the two conditions that make a store
    untrustworthy -- unreadable lines and records from a future format -- and
    nothing else. A store with a lot of memory is not more healthy than a small
    one, and saying otherwise would make the flag useless as an alarm.
    """
    settings = settings or Settings.from_env()
    logs: list[dict] = []
    unreadable = unsupported = 0
    for path in iter_logs(root):
        good, bad, future = scan(path)
        unreadable += len(bad)
        unsupported += len(future)
        logs.append(
            {
                "path": str(path),
                "records": len(good),
                "version": format_version_of(path),
                "unreadable": len(bad),
                "unsupported": len(future),
            }
        )

    agents: list[dict] = []
    memory_root = root / "memory"
    if memory_root.is_dir():
        for store in sorted(path for path in memory_root.iterdir() if path.is_dir()):
            stats = AgentMemory(store.name, store).stats()
            agents.append(
                {
                    "agent_id": stats["agent_id"],
                    "episodes": stats["episodes"],
                    "lessons_active": stats["lessons_active"],
                    "lessons_deprecated": stats["lessons_deprecated"],
                    "skills_total": stats["skills_total"],
                    "corrupt_lines": stats["corrupt_lines"],
                    "unsupported_lines": stats["unsupported_lines"],
                }
            )

    totals: dict = {"runs": 0, "success": 0, "completion_rate": 0.0}
    if runs is not None and Path(runs).exists():
        records = Metrics.from_jsonl(runs).records()
        successes = sum(1 for record in records if record.succeeded)
        totals = {
            "runs": len(records),
            "success": successes,
            "completion_rate": round(successes / len(records), 4) if records else 0.0,
        }

    return {
        "ok": root.exists() and unreadable == 0 and unsupported == 0,
        "schema_version": SCHEMA_VERSION,
        "root": str(root),
        "settings": settings.describe(),
        "logs": logs,
        "agents": agents,
        "totals": totals,
    }


__all__ = ["health", "memory_lines", "metrics_lines", "prometheus", "store_lines"]
