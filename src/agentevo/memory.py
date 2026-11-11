"""Three-layer agent memory (assignment requirement 2.2).

Each agent owns a directory holding:

* ``episodes.jsonl``        -- episodic memory: one record per task attempt
* ``lessons.jsonl``         -- semantic memory: distilled, reusable statements
* ``lesson_feedback.jsonl`` -- append-only usage/success feedback for lessons
* ``skills/*.md``           -- procedural memory: reusable operating templates

Everything is plain text (``.jsonl`` / ``.md``), which satisfies requirement 2.4.

Design note: lesson health is *derived*, never stored. ``used_count`` and
``success_count`` are replayed from the feedback log, and ``status`` is computed
from them. That keeps the files append-only and makes the pruning rule
impossible to desynchronise from the data.
"""

from __future__ import annotations

import json
import os
import shutil
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator, Literal

from .locking import exclusive_file_lock
from .errors import UnknownLesson
from .journal import TailReader, append_line

# --- tunables (single source of truth, referenced by the docs) --------------
MIN_RETRIEVAL_WEIGHT = 0.4
"""Lessons below this weight are not offered to the model."""

MIN_USES_FOR_PRUNE = 5
"""A lesson must be tried this many times before it can be retired."""

MIN_USABLE_SAMPLE = 3
"""Floor under the adaptive retirement threshold.

Never retire advice on two observations, however badly they went: two failures
is what a coin does. Above this, the ceiling adapts to the family (below).
"""

PRUNE_WEIGHT_THRESHOLD = 0.4
"""Below this weight (and past MIN_USES_FOR_PRUNE) a lesson is deprecated."""

DEFAULT_TOP_K = 3

Outcome = Literal["success", "partial", "failure"]
Kind = Literal["lesson", "skill"]


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def lesson_weight(success_count: int, used_count: int) -> float:
    """Bayesian-smoothed success rate, always inside ``[0, 1]``.

    An untried lesson scores 0.5 rather than 0, so brand-new experience still
    gets a chance to prove itself instead of being buried immediately.
    """
    if used_count < 0 or success_count < 0:
        raise ValueError("counts must be non-negative")
    if success_count > used_count:
        raise ValueError("success_count cannot exceed used_count")
    return (success_count + 1) / (used_count + 2)


@dataclass
class Episode:
    """One complete task attempt."""

    episode_id: str
    agent_id: str
    task_id: str
    task_family: str
    task_description: str
    outcome: Outcome
    score: float
    duration_sec: float
    started_at: str = field(default_factory=_utcnow)
    retrieved_lessons: list[str] = field(default_factory=list)
    retrieved_skills: list[str] = field(default_factory=list)
    num_tool_calls: int = 0
    num_retries: int = 0
    human_questions: int = 0
    tool_calls: list[dict] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)
    #: A truncated copy of what the agent actually produced, keyed by path.
    #: Tool sequences alone say "how it worked"; this says "what success looked
    #: like", which is what distillation needs to learn a convention rather
    #: than a procedure.
    artifact_samples: dict[str, str] = field(default_factory=dict)
    #: Immutable full copies captured when the episode finishes. Values are
    #: relative to the owning AgentMemory root, so stores stay relocatable.
    artifact_snapshots: dict[str, str] = field(default_factory=dict)
    error: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.outcome == "success"

    def as_dict(self) -> dict:
        return {
            "episode_id": self.episode_id,
            "agent_id": self.agent_id,
            "task_id": self.task_id,
            "task_family": self.task_family,
            "task_description": self.task_description,
            "outcome": self.outcome,
            "score": round(self.score, 6),
            "duration_sec": round(self.duration_sec, 6),
            "started_at": self.started_at,
            "retrieved_lessons": list(self.retrieved_lessons),
            "retrieved_skills": list(self.retrieved_skills),
            "num_tool_calls": self.num_tool_calls,
            "num_retries": self.num_retries,
            "human_questions": self.human_questions,
            "tool_calls": list(self.tool_calls),
            "artifacts": list(self.artifacts),
            "artifact_samples": dict(self.artifact_samples),
            "artifact_snapshots": dict(self.artifact_snapshots),
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Episode":
        """Rebuild an episode, ignoring fields this build does not know.

        Neither of the two obvious alternatives is acceptable here.
        ``cls(**data)`` raises ``TypeError`` on one unrecognised key, and that
        exception is raised from inside the log reader's callback -- past the
        point where a bad line is quarantined -- so a *newer build's extra
        field* takes the entire store down on an older one. Measured, not
        supposed:

            Episode.__init__() got an unexpected keyword argument
            'a_field_from_a_newer_build'

        Dropping the whole record is the other wrong answer: the fields this
        build does understand are still true.
        """
        return cls(**_known_fields(cls, data))


@dataclass
class Lesson:
    """A distilled, reusable piece of experience."""

    lesson_id: str
    agent_id: str
    task_family: str
    statement: str
    #: What sort of experience this is. Lessons of different kinds are never
    #: merged with each other even when their wording is close -- the generated
    #: statements all open with "For <family> tasks", which made a procedure
    #: and a convention look like duplicates.
    kind: str = "procedure"
    derived_from: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_utcnow)
    used_count: int = 0
    success_count: int = 0
    merge_count: int = 0
    #: Evidence this lesson needs before it can be retired. ``0`` means the
    #: global default; the owning memory sets it from the family's sample size.
    min_uses: int = 0

    @property
    def weight(self) -> float:
        return lesson_weight(self.success_count, self.used_count)

    @property
    def status(self) -> Literal["active", "deprecated"]:
        """Derived, not stored -- see the module docstring."""
        floor = self.min_uses or MIN_USES_FOR_PRUNE
        if self.used_count >= floor and self.weight < PRUNE_WEIGHT_THRESHOLD:
            return "deprecated"
        return "active"

    def as_dict(self) -> dict:
        return {
            "lesson_id": self.lesson_id,
            "agent_id": self.agent_id,
            "task_family": self.task_family,
            "statement": self.statement,
            "kind": self.kind,
            "derived_from": list(self.derived_from),
            "created_at": self.created_at,
        }

    def view(self) -> dict:
        """Full read model, including derived health."""
        return {
            **self.as_dict(),
            "used_count": self.used_count,
            "success_count": self.success_count,
            "merge_count": self.merge_count,
            "evidence_count": len(self.derived_from) + self.merge_count,
            "weight": round(self.weight, 6),
            "status": self.status,
        }


@dataclass
class Skill:
    """A reusable operating template (procedural memory)."""

    skill_id: str
    name: str
    task_family: str
    body: str
    agent_roles: list[str] = field(default_factory=list)
    use_count: int = 0
    success_count: int = 0
    #: See :attr:`Lesson.min_uses`.
    min_uses: int = 0

    @property
    def weight(self) -> float:
        return lesson_weight(self.success_count, self.use_count)

    @property
    def status(self) -> Literal["active", "deprecated"]:
        floor = self.min_uses or MIN_USES_FOR_PRUNE
        if self.use_count >= floor and self.weight < PRUNE_WEIGHT_THRESHOLD:
            return "deprecated"
        return "active"

    def as_dict(self) -> dict:
        return {
            "skill_id": self.skill_id,
            "name": self.name,
            "task_family": self.task_family,
            "agent_roles": list(self.agent_roles),
            "use_count": self.use_count,
            "success_count": self.success_count,
            "weight": round(self.weight, 6),
            "status": self.status,
        }


@dataclass(frozen=True)
class Recalled:
    """One memory item offered to the model, with the numbers behind it."""

    kind: Kind
    ref_id: str
    text: str
    similarity: float
    weight: float
    score: float
    #: Which store this came from. With a shared team store, an id alone is not
    #: enough to route the feedback that follows.
    store: str = "own"


class AgentMemory:
    """The memory store for exactly one agent."""

    def __init__(self, agent_id: str, root: str | os.PathLike[str]) -> None:
        self.agent_id = agent_id
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "skills").mkdir(exist_ok=True)

        self.episodes_path = self.root / "episodes.jsonl"
        self.lessons_path = self.root / "lessons.jsonl"
        self.feedback_path = self.root / "lesson_feedback.jsonl"
        self.skill_feedback_path = self.root / "skill_feedback.jsonl"
        self.merge_path = self.root / "lesson_merges.jsonl"

        self._episodes: list[Episode] = []
        self._episode_by_id: dict[str, Episode] = {}
        self._lessons: dict[str, Lesson] = {}
        self._skills: dict[str, Skill] = {}
        self._skill_feedback: dict[str, list[bool]] = {}
        self._episode_seq = 0
        self._lesson_seq = 0
        self._skill_seq = 0

        # One tail per append-only log. Reads start at zero, so the same
        # readers serve both the initial load and "what did another process
        # append since" -- see `_refresh`. Keeping one mechanism rather than
        # two is what stops the incremental path from disagreeing with the
        # full one.
        self._tails: dict[str, TailReader] = {
            name: TailReader(path)
            for name, path in (
                ("episodes", self.episodes_path),
                ("lessons", self.lessons_path),
                ("feedback", self.feedback_path),
                ("skill_feedback", self.skill_feedback_path),
                ("merges", self.merge_path),
            )
        }
        # Skill files are rewritten in place rather than appended to, so they
        # are tracked by stamp instead of by offset.
        self._skill_stamps: dict[Path, tuple[int, int]] = {}
        self._load_all()

    @property
    def corrupt_lines(self) -> int:
        """Unreadable lines this store has met, across every log."""
        return sum(tail.corrupt for tail in self._tails.values())

    # -- concurrent writers ------------------------------------------------
    @contextmanager
    def _write_lock(self) -> Iterator[None]:
        """Serialise the complete read-modify-write on every supported OS."""
        with exclusive_file_lock(self.root / ".memory.lock"):
            yield

    # -- loading -----------------------------------------------------------
    def _reset_state(self) -> None:
        self._episodes = []
        self._episode_by_id = {}
        self._lessons = {}
        self._skills = {}
        self._skill_feedback.clear()
        self._episode_seq = 0
        self._lesson_seq = 0
        self._skill_seq = 0

    def _apply_episode(self, data: dict) -> None:
        fresh = Episode.from_dict(data)
        # Idempotent by id: the write path appends to the log without rebuilding,
        # so the same line is read back on the next refresh. Appending blindly
        # here would list every episode twice.
        current = self._episode_by_id.get(fresh.episode_id)
        if current is None:
            self._episodes.append(fresh)
            self._episode_by_id[fresh.episode_id] = fresh
        else:
            current.__dict__.update(fresh.__dict__)
        self._episode_seq = max(self._episode_seq, _suffix(fresh.episode_id))

    def _apply_lesson(self, data: dict) -> None:
        fresh = Lesson(**_known_fields(Lesson, data))
        lesson = _reuse(self._lessons, fresh.lesson_id, fresh)
        self._lessons[lesson.lesson_id] = lesson
        self._lesson_seq = max(self._lesson_seq, _suffix(lesson.lesson_id))

    def _apply_feedback(self, data: dict) -> None:
        lesson = self._lessons.get(data["lesson_id"])
        if lesson is None:
            return
        lesson.used_count += 1
        if data.get("success"):
            lesson.success_count += 1

    def _apply_merge(self, data: dict) -> None:
        lesson = self._lessons.get(data["lesson_id"])
        if lesson is not None:
            lesson.merge_count += len(data.get("episode_ids", ()))

    def _apply_skill_feedback(self, data: dict) -> None:
        outcomes = self._skill_feedback.setdefault(data["skill_id"], [])
        outcomes.append(bool(data.get("success")))

    def _read_skill(self, path: Path) -> None:
        fresh = _parse_skill(path)
        skill = _reuse(self._skills, fresh.skill_id, fresh)
        self._skills[skill.skill_id] = skill
        self._skill_seq = max(self._skill_seq, _suffix(skill.skill_id))
        stamp = path.stat()
        self._skill_stamps[path] = (stamp.st_size, stamp.st_mtime_ns)

    def _load_all(self) -> None:
        """Rebuild everything from disk, preserving object identity.

        Rebuilding rather than patching is what stops a stale view from
        surviving a write by another process. But callers legitimately hold
        references across a write -- the evolver returns the lessons it
        created, and a test asserts on a lesson it was handed -- so an id we
        already know about is *updated in place* rather than replaced. Values
        are rebuilt; objects are not.

        Reading goes through the same tolerant reader the incremental path
        uses, so an unreadable line is quarantined and counted here too --
        otherwise a store that cannot be loaded would still be unloadable, just
        from a different function.
        """
        self._reset_state()
        for tail in self._tails.values():
            tail.reset()
        self._skill_stamps.clear()

        self._tails["episodes"].read(self._apply_episode)
        self._tails["lessons"].read(self._apply_lesson)
        self._tails["feedback"].read(self._apply_feedback)
        self._tails["merges"].read(self._apply_merge)
        # Feedback can name a skill that has not been read yet, so skills go
        # before it; the counters are recomputed afterwards either way.
        for path in sorted((self.root / "skills").glob("*.md")):
            self._read_skill(path)
        self._tails["skill_feedback"].read(self._apply_skill_feedback)
        self._recount_skills()

    def _refresh(self) -> None:
        """Pick up what other writers appended, without re-reading history.

        The write path used to call a full rebuild, which made every append
        cost O(everything ever recorded): measured at 0.42 ms per write with
        100 episodes and 8.81 ms with 2,000, still climbing. Tailing the log
        makes a write cost what it appends plus whatever is genuinely new.
        """
        for name, apply in (
            ("episodes", self._apply_episode),
            ("lessons", self._apply_lesson),
            ("feedback", self._apply_feedback),
            ("merges", self._apply_merge),
        ):
            self._tails[name].read(apply)

        replaced = {name for name, tail in self._tails.items() if tail.replaced}
        for path in sorted((self.root / "skills").glob("*.md")):
            stamp = path.stat()
            if self._skill_stamps.get(path) != (stamp.st_size, stamp.st_mtime_ns):
                self._read_skill(path)
        if replaced:
            # A log was rewritten, so incremental patching cannot be trusted.
            # Rebuilding is rare and correctness beats speed here.
            self._load_all()
            return
        self._tails["skill_feedback"].read(self._apply_skill_feedback)
        self._recount_skills()

    def _recount_skills(self) -> None:
        for skill_id, outcomes in self._skill_feedback.items():
            skill = self._skills.get(skill_id)
            if skill is not None:
                skill.use_count = len(outcomes)
                skill.success_count = sum(1 for o in outcomes if o)

    def _reload(self) -> None:
        """Deprecated alias for a full rebuild; kept for callers and tests."""
        self._load_all()

    # -- episodes ----------------------------------------------------------
    def record_episode(self, episode: Episode) -> Episode:
        with self._write_lock():
            self._refresh()
            self._episode_seq += 1
            if not episode.episode_id:
                episode.episode_id = f"ep-{self._episode_seq:05d}"
            _append_jsonl(self.episodes_path, episode.as_dict())
            # The log is the source of truth, so the projection is updated by
            # reading back what was written rather than by mutating it here.
            # Doing both is how counters doubled when this path stopped
            # rebuilding from scratch: the direct increment survived *and* the
            # replayed event applied again.
            self._refresh()
        return self._episode_by_id.get(episode.episode_id, episode)

    def episodes(self) -> list[Episode]:
        return list(self._episodes)

    def capture_artifacts(
        self, source_root: str | os.PathLike[str], artifacts: Iterable[str]
    ) -> dict[str, str]:
        """Copy full task outputs into an immutable per-attempt directory."""
        relative_paths = [str(path) for path in artifacts]
        if not relative_paths:
            return {}
        source_root = Path(source_root)
        snapshot_id = uuid.uuid4().hex
        snapshot_root = self.root / "artifacts" / snapshot_id
        captured: dict[str, str] = {}
        for relative in relative_paths:
            source = source_root / relative
            target = snapshot_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            captured[relative] = str(target.relative_to(self.root))
        return captured

    def episodes_for_family(self, task_family: str) -> list[Episode]:
        return [e for e in self._episodes if e.task_family == task_family]

    def families(self) -> list[str]:
        return sorted({e.task_family for e in self._episodes})

    # -- lessons -----------------------------------------------------------
    def add_lesson(
        self,
        statement: str,
        *,
        task_family: str,
        kind: str = "procedure",
        derived_from: Iterable[str] = (),
    ) -> Lesson:
        with self._write_lock():
            self._refresh()
            self._lesson_seq += 1
            lesson = Lesson(
                lesson_id=f"ls-{self._lesson_seq:04d}",
                agent_id=self.agent_id,
                task_family=task_family,
                statement=statement.strip(),
                kind=kind,
                derived_from=list(derived_from),
            )
            _append_jsonl(self.lessons_path, lesson.as_dict())
            self._refresh()
            lesson = self._lessons[lesson.lesson_id]
        self._apply_floor(lesson)
        return lesson

    def _apply_floor(self, item) -> None:
        """Attach the family's evidence floor to a lesson or skill.

        Called on every path that hands one out, so ``status`` reads the same
        no matter which accessor a caller used. Leaving it to a single accessor
        would make a derived property depend on call order, which is exactly
        the kind of state the module refuses to store.
        """
        item.min_uses = self.evidence_floor(item.task_family)

    def lessons(self, *, include_deprecated: bool = True) -> list[Lesson]:
        items = sorted(self._lessons.values(), key=lambda lesson: lesson.lesson_id)
        for lesson in items:
            self._apply_floor(lesson)
        if include_deprecated:
            return items
        return [lesson for lesson in items if lesson.status == "active"]

    def evidence_floor(self, task_family: str) -> int:
        """How many tries a lesson needs before it can be retired.

        A fixed threshold of five is unreachable for a family that has only
        been attempted four times, so rare families kept bad advice forever --
        the retirement rule silently did not apply to exactly the families with
        the least evidence to spare.

        The rule is "as many uses as the family has attempts, capped at the
        documented five and floored at three": a lesson that failed every
        attempt a family ever made has seen all the evidence there is, while
        two failures are still indistinguishable from a coin.

        A family with no recorded attempts keeps the documented five: an empty
        sample is not evidence that the family is small.
        """
        attempts = len(self.episodes_for_family(task_family))
        if attempts == 0:
            return MIN_USES_FOR_PRUNE
        return max(MIN_USABLE_SAMPLE, min(MIN_USES_FOR_PRUNE, attempts))

    def get_lesson(self, lesson_id: str) -> Lesson:
        try:
            lesson = self._lessons[lesson_id]
        except KeyError as exc:
            raise UnknownLesson(
                f"no lesson {lesson_id!r} for agent {self.agent_id!r}"
            ) from exc
        self._apply_floor(lesson)
        return lesson

    def record_feedback(
        self, lesson_id: str, *, success: bool, store: str = "own"
    ) -> Lesson:
        """Credit or blame a lesson.

        ``store`` is accepted so a caller does not need to know whether it holds
        a single store or a :class:`MemoryFederation`; a lone store has nowhere
        else to route to and ignores it.
        """
        with self._write_lock():
            self._refresh()
            lesson = self.get_lesson(lesson_id)
            _append_jsonl(
                self.feedback_path, {"lesson_id": lesson_id, "success": bool(success)}
            )
            self._refresh()
        return lesson

    def record_merge(self, lesson_id: str, episode_ids: Iterable[str]) -> Lesson:
        """Attach extra supporting episodes to an existing lesson.

        Distillation produces overlapping statements as the corpus grows. Rather
        than storing near-duplicates (which would crowd the top-k retrieval
        slots), the caller merges them and records the added evidence here.
        """
        with self._write_lock():
            self._refresh()
            lesson = self.get_lesson(lesson_id)
            ids = [str(item) for item in episode_ids]
            _append_jsonl(
                self.merge_path, {"lesson_id": lesson_id, "episode_ids": ids}
            )
            self._refresh()
        return lesson

    # -- skills ------------------------------------------------------------
    def add_skill(
        self,
        name: str,
        *,
        task_family: str,
        body: str,
        agent_roles: Iterable[str] = (),
    ) -> Skill:
        with self._write_lock():
            self._refresh()
            self._skill_seq += 1
            skill = Skill(
                skill_id=f"sk-{self._skill_seq:04d}",
                name=name,
                task_family=task_family,
                body=body.strip(),
                agent_roles=list(agent_roles),
            )
            self._skills[skill.skill_id] = skill
            path = self.root / "skills" / f"{skill.skill_id}-{_slug(name)}.md"
            path.write_text(_render_skill(skill), encoding="utf-8")
        self._apply_floor(skill)
        return skill

    def skills(self, *, include_deprecated: bool = True) -> list[Skill]:
        items = sorted(self._skills.values(), key=lambda skill: skill.skill_id)
        for skill in items:
            skill.min_uses = self.evidence_floor(skill.task_family)
        if include_deprecated:
            return items
        return [skill for skill in items if skill.status == "active"]

    def record_skill_outcome(
        self, skill_id: str, *, success: bool, store: str = "own"
    ) -> Skill:
        """As :meth:`record_feedback`, for skills."""
        with self._write_lock():
            self._refresh()
            skill = self._skills.get(skill_id)
            if skill is None:
                raise UnknownLesson(
                    f"no skill {skill_id!r} for agent {self.agent_id!r}"
                )
            _append_jsonl(
                self.skill_feedback_path,
                {"skill_id": skill_id, "success": bool(success)},
            )
            self._refresh()
            for path in (self.root / "skills").glob(f"{skill_id}-*.md"):
                path.write_text(_render_skill(skill), encoding="utf-8")
        return skill

    # -- retrieval ---------------------------------------------------------
    def retrieve(
        self,
        task_description: str,
        *,
        k: int = DEFAULT_TOP_K,
        min_weight: float = MIN_RETRIEVAL_WEIGHT,
        task_family: str | None = None,
    ) -> list[Recalled]:
        """Rank active memory by ``cosine_similarity * weight``.

        Zero-similarity items are dropped: offering an unrelated lesson costs
        prompt tokens and adds noise, so "no match" is a valid answer.
        """
        if k <= 0:
            return []

        lessons = [
            lesson
            for lesson in self.lessons(include_deprecated=False)
            if lesson.weight >= min_weight
            and (task_family is None or lesson.task_family == task_family)
        ]
        skills = [
            skill
            for skill in self.skills(include_deprecated=False)
            if skill.weight >= min_weight
            and (task_family is None or skill.task_family == task_family)
        ]

        pool: list[tuple[str, str, str, float]] = [
            ("lesson", lesson.lesson_id, lesson.statement, lesson.weight)
            for lesson in lessons
        ] + [
            ("skill", skill.skill_id, _skill_document(skill), skill.weight)
            for skill in skills
        ]
        if not pool:
            return []

        # The family is a strong, cheap signal that the description itself may
        # not contain: "Extract the paper metadata" never says
        # "data_extraction", so a family-scoped lesson could sit unused until a
        # later task happened to share a word with it.  Put the family into the
        # query before the TF-IDF comparison; the lesson still has to clear the
        # same similarity/weight bar, so unrelated text is not injected.
        query = (
            f"{task_family} {task_description}"
            if task_family is not None
            else task_description
        )
        similarities = _cosine_scores(
            query, [text for _, _, text, _ in pool]
        )
        recalled: list[Recalled] = []
        for (kind, ref_id, text, weight), similarity in zip(pool, similarities):
            if similarity <= 0.0:
                continue
            recalled.append(
                Recalled(
                    kind=kind,  # type: ignore[arg-type]
                    ref_id=ref_id,
                    text=text,
                    similarity=round(float(similarity), 6),
                    weight=round(float(weight), 6),
                    score=round(float(similarity) * float(weight), 6),
                )
            )
        recalled.sort(key=lambda item: (-item.score, item.ref_id))
        return recalled[:k]

    def render_for_prompt(self, recalled: list[Recalled]) -> str:
        """Format recalled memory for injection into a system prompt."""
        if not recalled:
            return ""
        lines = ["Relevant experience from past tasks:"]
        for item in recalled:
            label = "Lesson" if item.kind == "lesson" else "Skill"
            lines.append(
                f"- [{label} {item.ref_id}] (score {item.score:.3f}) {item.text}"
            )
        return "\n".join(lines)

    # -- evolution ---------------------------------------------------------
    def prune(self) -> list[Lesson]:
        """Lessons that have been tried enough and still underperform."""
        return [lesson for lesson in self.lessons() if lesson.status == "deprecated"]

    def deprecate(self, lesson_id: str) -> Lesson:
        """Force-retire a lesson by recording enough failures to cross the bar.

        How many failures are needed is *computed* from the smoothing formula
        rather than discovered by trial and error. A lesson with a strong
        history needs many, so a fixed iteration cap would silently fail to
        retire it; this loop instead steps straight to the required count and
        raises if it somehow still cannot converge.
        """
        lesson = self.get_lesson(lesson_id)
        for _ in range(_MAX_PRUNE_PASSES):
            if lesson.status == "deprecated":
                return lesson
            needed = _failures_needed_to_deprecate(lesson)
            if needed <= 0:
                break
            for _ in range(needed):
                self.record_feedback(lesson_id, success=False)
        if lesson.status != "deprecated":  # pragma: no cover - defensive
            raise UnknownLesson(
                f"could not deprecate {lesson_id!r}: weight stayed at "
                f"{lesson.weight:.4f} after {lesson.used_count} uses"
            )
        return lesson

    def stats(self) -> dict:
        active = self.lessons(include_deprecated=False)
        return {
            "agent_id": self.agent_id,
            "episodes": len(self._episodes),
            "lessons_total": len(self._lessons),
            "lessons_active": len(active),
            "lessons_deprecated": len(self._lessons) - len(active),
            "skills_total": len(self._skills),
            "families": self.families(),
            # Both are zero on a healthy store, and both are reported rather
            # than hidden: "this store lost lines" and "this store was written
            # by a newer build" are different problems with different fixes.
            "corrupt_lines": self.corrupt_lines,
            "unsupported_lines": self.unsupported_lines,
        }

    @property
    def unsupported_lines(self) -> int:
        """Records skipped because they declare a format from the future."""
        return sum(tail.unsupported for tail in self._tails.values())


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
class MemoryFederation:
    """One agent's private memory plus a shared store for the whole team.

    The split is deliberate:

    * **Episodes stay private.** What you personally did is your record; a
      teammate's raw history is not evidence about your own competence.
    * **Lessons and skills are shared.** A convention one teammate discovered is
      useful to everyone, and a team whose members cannot learn from each other
      is barely a team.

    Retrieval merges both stores and de-duplicates by text, preferring the
    private copy so that feedback lands on the lesson that originated there.
    """

    def __init__(
        self,
        own: AgentMemory,
        shared: AgentMemory | None = None,
        *,
        contribute: bool = True,
    ) -> None:
        self.own = own
        self.shared = shared
        self.contribute = contribute and shared is not None

    # -- identity ----------------------------------------------------------
    @property
    def agent_id(self) -> str:
        return self.own.agent_id

    @property
    def root(self) -> Path:
        return self.own.root

    # -- reads -------------------------------------------------------------
    def retrieve(
        self,
        task_description: str,
        *,
        k: int = DEFAULT_TOP_K,
        min_weight: float = MIN_RETRIEVAL_WEIGHT,
        task_family: str | None = None,
    ) -> list[Recalled]:
        own = self.own.retrieve(
            task_description, k=k, min_weight=min_weight, task_family=task_family
        )
        if self.shared is None:
            return own
        from_shared = self.shared.retrieve(
            task_description, k=k, min_weight=min_weight, task_family=task_family
        )

        merged: dict[tuple[str, str], Recalled] = {}
        for item in own:
            merged[(item.kind, item.text)] = item
        for item in from_shared:
            key = (item.kind, item.text)
            if key in merged:
                continue  # the private copy wins: feedback belongs to it
            merged[key] = Recalled(
                kind=item.kind,
                ref_id=item.ref_id,
                text=item.text,
                similarity=item.similarity,
                weight=item.weight,
                score=item.score,
                store="shared",
            )
        ranked = sorted(merged.values(), key=lambda r: (-r.score, r.ref_id))
        return ranked[:k]

    def render_for_prompt(self, recalled: list[Recalled]) -> str:
        return self.own.render_for_prompt(recalled)

    def episodes(self) -> list[Episode]:
        return self.own.episodes()

    def episodes_for_family(self, task_family: str) -> list[Episode]:
        return self.own.episodes_for_family(task_family)

    def families(self) -> list[str]:
        return self.own.families()

    def lessons(self, *, include_deprecated: bool = True) -> list[Lesson]:
        return self.own.lessons(include_deprecated=include_deprecated)

    def skills(self, *, include_deprecated: bool = True) -> list[Skill]:
        return self.own.skills(include_deprecated=include_deprecated)

    def get_lesson(self, lesson_id: str) -> Lesson:
        return self.own.get_lesson(lesson_id)

    # -- writes ------------------------------------------------------------
    def record_episode(self, episode: Episode) -> Episode:
        return self.own.record_episode(episode)

    def capture_artifacts(
        self, source_root: str | os.PathLike[str], artifacts: Iterable[str]
    ) -> dict[str, str]:
        return self.own.capture_artifacts(source_root, artifacts)

    def add_lesson(self, statement: str, **kwargs) -> Lesson:
        return self.own.add_lesson(statement, **kwargs)

    def add_skill(self, name: str, **kwargs) -> Skill:
        return self.own.add_skill(name, **kwargs)

    def record_feedback(
        self, lesson_id: str, *, success: bool, store: str = "own"
    ) -> Lesson:
        if store == "shared" and self.shared is not None:
            return self.shared.record_feedback(lesson_id, success=success)
        return self.own.record_feedback(lesson_id, success=success)

    def record_skill_outcome(
        self, skill_id: str, *, success: bool, store: str = "own"
    ) -> Skill:
        if store == "shared" and self.shared is not None:
            return self.shared.record_skill_outcome(skill_id, success=success)
        return self.own.record_skill_outcome(skill_id, success=success)

    def prune(self) -> list[Lesson]:
        return self.own.prune()

    def deprecate(self, lesson_id: str) -> Lesson:
        return self.own.deprecate(lesson_id)

    def record_merge(self, lesson_id: str, episode_ids) -> Lesson:
        """Attach extra supporting episodes to a lesson in the private store."""
        return self.own.record_merge(lesson_id, episode_ids)

    # -- contribution ------------------------------------------------------
    def contribute_lesson(self, lesson: Lesson) -> Lesson | None:
        """Copy a proven lesson into the shared store.

        Text-identical entries are skipped, so repeated distillation of the same
        convention does not grow the shared store without bound.
        """
        if not self.contribute or self.shared is None:
            return None
        for existing in self.shared.lessons():
            if existing.statement == lesson.statement:
                return None
        return self.shared.add_lesson(
            lesson.statement,
            task_family=lesson.task_family,
            kind=lesson.kind,
            derived_from=lesson.derived_from,
        )

    def contribute_skill(self, skill: Skill) -> Skill | None:
        if not self.contribute or self.shared is None:
            return None
        for existing in self.shared.skills():
            if existing.name == skill.name:
                return None
        return self.shared.add_skill(
            skill.name,
            task_family=skill.task_family,
            body=skill.body,
            agent_roles=skill.agent_roles,
        )

    def stats(self) -> dict:
        stats = self.own.stats()
        if self.shared is not None:
            stats["shared_lessons"] = len(self.shared.lessons())
            stats["shared_skills"] = len(self.shared.skills())
            stats["contributes"] = self.contribute
        return stats


_MAX_PRUNE_PASSES = 4
"""Outer iterations for :meth:`AgentMemory.deprecate`; each pass is analytic."""


def _failures_needed_to_deprecate(lesson: Lesson) -> int:
    """Extra failures required before ``lesson`` crosses the weight threshold.

    Solving ``(success+1)/(used+2) < threshold`` for ``used`` gives the target
    use count; the result is also floored at ``MIN_USES_FOR_PRUNE`` so a lesson
    is never retired on too little evidence.
    """
    import math

    target = math.floor((lesson.success_count + 1) / PRUNE_WEIGHT_THRESHOLD - 2 + 1e-9) + 1
    target = max(target, MIN_USES_FOR_PRUNE, lesson.used_count)
    return max(0, target - lesson.used_count)


def _append_jsonl(path: Path, payload: dict) -> None:
    """Durable append: one write, flushed and fsynced (see journal.py)."""
    append_line(path, payload)


def _suffix(identifier: str) -> int:
    try:
        return int(identifier.rsplit("-", 1)[-1])
    except (ValueError, IndexError):  # pragma: no cover - defensive
        return 0


def _known_fields(cls, payload: dict) -> dict:
    """Keep the fields ``cls`` declares, and only those.

    Additive schema changes are the safe kind and must not need a version
    bump, so a reader has to tolerate keys it has never heard of. This is the
    single place that decides what "known" means, so a new dataclass field
    cannot be silently dropped from one reconstruction path and not another.
    """
    names = cls.__dataclass_fields__
    return {key: value for key, value in payload.items() if key in names}


def _reuse(existing: dict, key: str, fresh):
    """Update the object we already handed out instead of replacing it.

    A caller that received a ``Lesson`` keeps a live view of it across later
    writes; replacing the object would leave that caller holding a detached
    snapshot whose counters never move again.
    """
    current = existing.get(key)
    if current is None:
        return fresh
    current.__dict__.update(fresh.__dict__)
    return current


def _slug(text: str) -> str:
    cleaned = "".join(ch if ch.isalnum() else "-" for ch in text.lower())
    return "-".join(part for part in cleaned.split("-") if part)[:48] or "skill"


def _skill_document(skill: Skill) -> str:
    return f"{skill.name}. {skill.body}"


def _render_skill(skill: Skill) -> str:
    front_matter = {
        "skill_id": skill.skill_id,
        "name": skill.name,
        "task_family": skill.task_family,
        "agent_roles": skill.agent_roles,
        "use_count": skill.use_count,
        "success_count": skill.success_count,
        "weight": round(skill.weight, 6),
        "status": skill.status,
    }
    lines = ["---"]
    for key, value in front_matter.items():
        if isinstance(value, list):
            lines.append(f"{key}: [{', '.join(value)}]")
        else:
            lines.append(f"{key}: {value}")
    lines.append("---")
    lines.append("")
    lines.append(skill.body)
    lines.append("")
    return "\n".join(lines)


def _parse_skill(path: Path) -> Skill:
    text = path.read_text(encoding="utf-8")
    meta: dict[str, str] = {}
    body = text
    if text.startswith("---"):
        _, _, rest = text.partition("---")
        front, _, body = rest.partition("---")
        for line in front.strip().splitlines():
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip()

    roles = [
        item.strip()
        for item in meta.get("agent_roles", "").strip("[]").split(",")
        if item.strip()
    ]
    parts = path.stem.split("-")
    fallback_id = "-".join(parts[:2]) if len(parts) >= 2 else path.stem
    return Skill(
        skill_id=meta.get("skill_id") or fallback_id,
        name=meta.get("name", path.stem),
        task_family=meta.get("task_family", "general"),
        body=body.strip(),
        agent_roles=roles,
    )


def _cosine_scores(query: str, documents: list[str]) -> list[float]:
    """TF-IDF cosine similarity between one query and N documents.

    Implemented directly rather than delegating to scikit-learn so the exact
    behaviour is inspectable in a code review. With no shared vocabulary every
    score is 0.0, which the caller treats as "no relevant memory".
    """
    import math
    import re
    from collections import Counter

    pattern = re.compile(r"[a-z0-9]+")

    def tokens(text: str) -> list[str]:
        return pattern.findall(text.lower())

    doc_tokens = [tokens(document) for document in documents]
    query_tokens = tokens(query)
    n_docs = len(documents)

    vocab = sorted({term for doc in doc_tokens for term in doc} | set(query_tokens))
    if not vocab:
        return [0.0] * n_docs

    doc_freq = {term: 0 for term in vocab}
    for doc in doc_tokens:
        for term in set(doc):
            doc_freq[term] += 1
    idf = {term: math.log((1 + n_docs) / (1 + doc_freq[term])) + 1.0 for term in vocab}

    def vector(words: list[str]) -> dict[str, float]:
        return {
            term: count * idf[term] for term, count in Counter(words).items()
        }

    query_vec = vector(query_tokens)
    query_norm = math.sqrt(sum(value * value for value in query_vec.values()))

    scores: list[float] = []
    for doc in doc_tokens:
        doc_vec = vector(doc)
        doc_norm = math.sqrt(sum(value * value for value in doc_vec.values()))
        if query_norm == 0.0 or doc_norm == 0.0:
            scores.append(0.0)
            continue
        dot = sum(query_vec.get(term, 0.0) * value for term, value in doc_vec.items())
        scores.append(dot / (query_norm * doc_norm))
    return scores
