"""Collect what the team produced into one place.

Requirement 2.2 gives every agent its own filesystem, which is right: separate
workspaces are what stop two teammates from overwriting each other. But a goal
does not end with files scattered across N private directories -- something has
to gather them, and until this module existed the answer was "read them out by
hand from workflows/", which is the missing half of the isolation story.

The design follows from one constraint: **artefact paths collide**. Every task
in a family writes the same filename by construction (``notes.md``,
``entries.md``, ``interface.md``), so a flat copy would silently keep one and
drop the rest. Outputs are therefore namespaced by task id, and a manifest
records where each file came from.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Handover:
    """The result of gathering a run's artefacts."""

    destination: Path
    collected: list[tuple[str, str, str]] = field(default_factory=list)
    """``(task_id, agent, relative_path)`` for everything copied."""

    missing: list[tuple[str, str]] = field(default_factory=list)
    """``(task_id, path)`` for artefacts an episode claims but no longer exist.

    Recorded rather than ignored: a file that was produced and then deleted is
    a different fact from a file that was never produced, and the manifest is
    the only place that distinction can survive.
    """

    @property
    def count(self) -> int:
        return len(self.collected)

    def manifest(self) -> str:
        lines = [
            "# Handover manifest",
            "",
            f"Collected {self.count} artefact(s) into `{self.destination.name}/`.",
            "",
        ]
        if not self.collected and not self.missing:
            lines += ["Nothing was produced.", ""]
            return "\n".join(lines)

        if self.collected:
            lines += [
                "Every artefact is namespaced by task id, because tasks in the",
                "same family deliberately write the same filename.",
                "",
                "| Task | Agent | Artefact | Collected as |",
                "|---|---|---|---|",
            ]
            for task_id, agent, relative in sorted(self.collected):
                lines.append(
                    f"| `{task_id}` | {agent} | `{relative}` | "
                    f"`{task_id}/{relative}` |"
                )
            lines.append("")

        if self.missing:
            lines += [
                "## Artefacts recorded but not found",
                "",
                "The episode log says these were written, but neither the",
                "immutable snapshot nor the workspace fallback still contains",
                "them. This is reported rather than silently omitted.",
                "",
            ]
            for task_id, relative in sorted(self.missing):
                lines.append(f"- `{task_id}`: `{relative}`")
            lines.append("")
        return "\n".join(lines)


def collect(
    *,
    destination: str | Path,
    workspace_for,
    snapshot_root_for=None,
    episodes_for,
    include_failed: bool = False,
) -> Handover:
    """Copy every recorded artefact into ``destination``, namespaced by task.

    ``workspace_for(name)`` and ``episodes_for(name)`` are supplied by the
    caller (a :class:`~agentevo.scenario.Scenario`, normally) so this stays
    independent of how the team is wired together.
    """
    dest = Path(destination)
    dest.mkdir(parents=True, exist_ok=True)
    handover = Handover(destination=dest)

    for agent_name in sorted(episodes_for):
        workspace = workspace_for(agent_name)
        if workspace is None:
            continue
        for episode in episodes_for[agent_name]:
            if not include_failed and episode.outcome != "success":
                continue
            for relative in episode.artifacts:
                snapshot = episode.artifact_snapshots.get(relative)
                snapshot_root = (
                    snapshot_root_for(agent_name)
                    if snapshot_root_for is not None
                    else None
                )
                source = (
                    Path(snapshot_root) / snapshot
                    if snapshot and snapshot_root is not None
                    else workspace.root / relative
                )
                if not source.exists():
                    handover.missing.append((episode.task_id, relative))
                    continue
                target = dest / episode.task_id / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                handover.collected.append((episode.task_id, agent_name, relative))

    (dest / "manifest.md").write_text(handover.manifest(), encoding="utf-8")
    return handover
