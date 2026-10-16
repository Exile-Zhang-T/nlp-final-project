"""A one-shot JSON bridge, so another process can use this memory.

The dsh plugin needs three-layer memory, retrieval, distillation and pruning.
All of that already exists here, with a test suite. Re-implementing it in
TypeScript would fork the logic into two versions that drift, which is the
failure this repository keeps finding elsewhere: a capability that exists twice
and agrees with neither.

So the plugin spawns this instead. One JSON object in, one JSON object out, no
protocol to speak of::

    echo '{"op":"recall","family":"code_writing","query":"fix a bug"}' \\
        | python -m agentevo.bridge

State lives under ``$AGENTEVO_ROOT`` (default ``~/.agentevo``), which is what
makes the memory outlive a dsh session -- the whole point of putting it here.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from .config import Settings
from . import log
from .memory import AgentMemory, Episode, MemoryFederation

DEFAULT_ROOT = Path.home() / ".agentevo"
DEFAULT_AGENT = "lead"
"""Who owns a memory when the caller does not name one.

Not a placeholder: dsh's team has a Lead, and the Lead's private episodes
should be the Lead's rather than shared. Naming it keeps the store layout
readable on disk (``memory/lead/episodes.jsonl``)."""


def memory_root() -> Path:
    """Where the stores live, resolved through the one settings module.

    Kept as a function rather than a module constant because the plugin runs
    one process per call: whatever the environment says at that moment is the
    answer, and a value captured at import time would be the wrong one the
    second time it is used.
    """
    return Settings.from_env().root


def federation_for(root: Path, agent: str) -> MemoryFederation:
    """One agent's private store plus the team's shared store."""
    name = (agent or DEFAULT_AGENT).strip() or DEFAULT_AGENT
    own = AgentMemory(name, root / "memory" / name)
    shared = AgentMemory("team", root / "memory" / "_shared")
    return MemoryFederation(own, shared, contribute=True)


def _recall(root: Path, payload: dict) -> dict:
    memory = federation_for(root, payload.get("agent", ""))
    family = str(payload.get("family") or "")
    query = str(payload.get("query") or family)
    k = int(payload.get("k") or 3)
    recalled = memory.retrieve(query, k=k, task_family=family or None)
    # Retrieval deliberately records nothing.
    #
    # The first version credited each recalled item with success=True, on the
    # reasoning that the pruning rule needs usage data. That was a false claim
    # in a system whose whole point is not making them: being *offered* is not
    # evidence of being *useful*, and crediting every retrieval as a win would
    # make every lesson look good forever -- defeating exactly the pruning this
    # project calls its most valuable part. It also crashed on skills, which go
    # through a different counter (see the feedback op below).
    #
    # Credit is applied at `record` time instead, where the outcome is actually
    # known: the caller passes back the ids it was given, with whether the
    # attempt worked.
    return {
        "recalled": [
            {
                "id": item.ref_id,
                "kind": item.kind,
                "text": item.text,
                "weight": round(float(item.weight), 4),
                "score": round(float(item.score), 4),
                "store": item.store,
            }
            for item in recalled
        ],
        "rendered": memory.render_for_prompt(recalled),
    }


def _apply_credit(memory: MemoryFederation, credit: list, *, success: bool) -> dict:
    """Credit or blame the experience that was in play for an attempt.

    ``kind`` decides which counter moves: lessons and skills are tracked
    separately, and calling the lesson API for a skill raises ``UnknownLesson``
    -- which is how the end-to-end test found this, after a skill had been
    distilled into the shared store.
    """
    applied, missing = 0, []
    for entry in credit or []:
        if not isinstance(entry, dict):
            continue
        ref = str(entry.get("id") or "")
        if not ref:
            continue
        store = str(entry.get("store") or "own")
        try:
            if str(entry.get("kind")) == "skill":
                memory.record_skill_outcome(ref, success=success, store=store)
            else:
                memory.record_feedback(ref, success=success, store=store)
            applied += 1
        except Exception as exc:
            # A lesson retired between recall and record is normal, not fatal.
            # Reported rather than swallowed, so a wrong id is visible.
            missing.append({"id": ref, "error": f"{type(exc).__name__}: {exc}"})
    return {"credited": applied, "uncredited": missing}


def _record(root: Path, payload: dict) -> dict:
    memory = federation_for(root, payload.get("agent", ""))
    outcome = str(payload.get("outcome") or "success")
    score = {"success": 1.0, "partial": 0.5, "failure": 0.0}.get(outcome, 0.0)
    tools = [str(name) for name in (payload.get("tools") or [])]
    episode = memory.record_episode(
        Episode(
            episode_id="",
            agent_id=memory.agent_id,
            task_id=str(payload.get("task") or "task"),
            task_family=str(payload.get("family") or "general"),
            task_description=str(payload.get("detail") or payload.get("task") or ""),
            outcome=outcome,  # type: ignore[arg-type]
            score=score,
            duration_sec=float(payload.get("duration") or 0.0),
            num_tool_calls=len(tools),
            tool_calls=[{"tool": name, "args": {}, "ok": True} for name in tools],
        )
    )
    result = {"episode_id": episode.episode_id}
    result.update(
        _apply_credit(memory, payload.get("credit") or [], success=outcome == "success")
    )
    return result


def _feedback(root: Path, payload: dict) -> dict:
    """Explicit report that a specific piece of experience did or did not help."""
    memory = federation_for(root, payload.get("agent", ""))
    return _apply_credit(
        memory,
        [
            {
                "id": payload.get("id"),
                "kind": payload.get("kind"),
                "store": payload.get("store"),
            }
        ],
        success=bool(payload.get("success")),
    )


def _distill(root: Path, payload: dict) -> dict:
    from .evolution import Evolver

    memory = federation_for(root, payload.get("agent", ""))
    family = str(payload.get("family") or "")
    if not family:
        return {"created": [], "skipped": "a family is required to distil"}
    outcome = Evolver(memory).distill(family)

    def as_row(item) -> dict:
        """Lessons and skills are dataclasses; send values, not objects.

        Returning them raw raised ``TypeError: Object of type Lesson is not
        JSON serializable`` -- from inside a subprocess whose stderr the caller
        may not be reading, which is the worst place for an error to live.
        """
        if isinstance(item, str):
            return {"id": item}
        return {
            "id": getattr(item, "lesson_id", None) or getattr(item, "skill_id", ""),
            "statement": getattr(item, "statement", "")
            or getattr(item, "name", ""),
            "kind": getattr(item, "kind", "lesson"),
        }

    return {
        "created": [as_row(item) for item in outcome.created_lessons],
        "skills": [as_row(item) for item in (getattr(outcome, "created_skills", None) or [])],
        "episodes": outcome.episodes_considered,
        "successes": outcome.successes,
        "skipped": outcome.skipped or "",
    }


def _stats(root: Path, payload: dict) -> dict:
    wanted = str(payload.get("agent") or "").strip()
    names = (
        [wanted]
        if wanted
        else sorted(
            path.name for path in (root / "memory").glob("*") if path.is_dir()
        )
    )
    agents = []
    for name in names:
        memory = federation_for(root, name)
        stats = memory.stats()
        stats["agent"] = name
        agents.append(stats)
    # The shared store is not an agent, but a reader wants its numbers too.
    shared = AgentMemory("team", root / "memory" / "_shared").stats()
    shared["agent"] = "_shared"
    agents.append(shared)
    return {"agents": agents, "root": str(root)}


OPERATIONS = {
    "recall": _recall,
    "record": _record,
    "distill": _distill,
    "stats": _stats,
    "feedback": _feedback,
}


def handle(payload: dict) -> dict:
    op = str(payload.get("op") or "")
    handler = OPERATIONS.get(op)
    if handler is None:
        return {"error": f"unknown op {op!r}", "known": sorted(OPERATIONS)}
    try:
        return handler(memory_root(), payload)
    except Exception as exc:  # a bridge failure must not look like empty memory
        return {"error": f"{type(exc).__name__}: {exc}"}


def main(argv: list[str] | None = None) -> int:
    raw = sys.stdin.read() if not (argv or sys.argv[1:]) else " ".join((argv or sys.argv[1:]))
    # Best effort, and never fatal: the plugin starts one of these per tool
    # call, and a bad log setting must not turn "recall" into "no memory".
    try:
        log.configure_from_settings(Settings.from_env())
    except Exception:
        pass
    try:
        payload = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        print(json.dumps({"error": f"request is not JSON: {exc}"}))
        return 2
    print(json.dumps(handle(payload), ensure_ascii=False))
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through subprocess
    raise SystemExit(main())
