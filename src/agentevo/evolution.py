"""Distillation: turning episodes into reusable experience.

The evolution loop has three parts, and this module owns two of them:

1. **Distill** -- mine episodes for a task family and write reusable memory.
   Overlapping candidates are *merged* into the existing entry rather than
   stored again, so retrieval slots are not crowded by near-duplicates.
2. **Prune** -- delegated to :meth:`AgentMemory.prune`, which derives health
   from recorded outcomes (see ``memory.py`` for the rule).

Retrieval lives on ``AgentMemory`` because it is a read path used on every task.

Two candidate generators are provided:

* :meth:`Evolver._heuristic_candidates` -- deterministic, offline, no model
  call. This is the default and what the test suite exercises.
* :meth:`Evolver._llm_candidates` -- asks the configured model to phrase the
  same evidence more fluently. Same inputs, same merge rules.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field

from .llm import LLM, Message
from .memory import AgentMemory, Episode, Lesson, Skill, _cosine_scores

DEFAULT_TRIGGER_EPISODES = 10
"""Distil after this many new episodes for a family."""

DEFAULT_TRIGGER_REPEATS = 3
"""...or once a family has been attempted at least this many times."""

DEFAULT_DEDUP_THRESHOLD = 0.75
"""Cosine similarity above which a candidate is merged instead of added."""

DEFAULT_MIN_SUCCESSES_FOR_SKILL = 2
"""A procedure is only promoted to a skill once it has worked twice."""

MAX_NEW_PER_RUN = 3
"""Cap on new lessons created per distillation, to avoid a memory flood."""

SAMPLE_LIMIT = 4000
"""Characters of each artefact kept in an episode."""

MIN_CONVENTION_SUPPORT = 2
"""How many successful attempts must share a structural feature before it
counts as a convention. One is a coincidence; two is a pattern."""


@dataclass
class DistillOutcome:
    """What one distillation pass did for one task family."""

    task_family: str
    created_lessons: list[Lesson] = field(default_factory=list)
    created_skills: list[Skill] = field(default_factory=list)
    merged_into: list[str] = field(default_factory=list)
    skipped: str | None = None
    episodes_considered: int = 0
    successes: int = 0
    failures: int = 0
    #: Structural features shared by every successful attempt and absent from
    #: the failures.
    conventions: dict[str, tuple[str, ...]] = field(default_factory=dict)

    @property
    def did_something(self) -> bool:
        return bool(self.created_lessons or self.created_skills or self.merged_into)

    def summary(self) -> str:
        if self.skipped:
            return f"{self.task_family}: skipped ({self.skipped})"
        conventions = (
            f", {len(self.conventions)} convention(s)" if self.conventions else ""
        )
        return (
            f"{self.task_family}: +{len(self.created_lessons)} lesson(s), "
            f"+{len(self.created_skills)} skill(s){conventions}, "
            f"{len(self.merged_into)} merged, "
            f"from {self.episodes_considered} episode(s)"
        )


class Evolver:
    """Turns an agent's episodes into lessons and skills."""

    def __init__(
        self,
        memory: AgentMemory,
        *,
        llm: LLM | None = None,
        trigger_episodes: int = DEFAULT_TRIGGER_EPISODES,
        trigger_repeats: int = DEFAULT_TRIGGER_REPEATS,
        dedup_threshold: float = DEFAULT_DEDUP_THRESHOLD,
        min_successes_for_skill: int = DEFAULT_MIN_SUCCESSES_FOR_SKILL,
        max_new_per_run: int | None = None,
        consolidate: bool = False,
    ) -> None:
        self.memory = memory
        self.llm = llm
        self.trigger_episodes = trigger_episodes
        self.trigger_repeats = trigger_repeats
        self.dedup_threshold = dedup_threshold
        self.min_successes_for_skill = min_successes_for_skill
        # A model distiller writes one strong condition-action lesson; letting
        # it emit three per family on an eight-task set produces a dozen
        # overlapping instructions that crowd the prompt. The heuristic keeps
        # its historical budget.
        self.max_new_per_run = (
            (1 if llm is not None else MAX_NEW_PER_RUN)
            if max_new_per_run is None
            else max_new_per_run
        )
        # Consolidation changes the model-distiller result (76.2% -> 68.8% on
        # the dev set), so it is opt-in: the default must reproduce the
        # pre-consolidation numbers, and experiments that want it pass the flag.
        self.consolidate_enabled = consolidate
        self._distilled_families: dict[str, int] = {}

    # -- triggers ----------------------------------------------------------
    def should_distill(self, task_family: str) -> bool:
        """True when the family has enough new material since the last pass."""
        episodes = self.memory.episodes_for_family(task_family)
        if not episodes:
            return False
        seen = self._distilled_families.get(task_family, 0)
        new_since = len(episodes) - seen
        if seen == 0:
            return len(episodes) >= self.trigger_repeats
        return new_since >= self.trigger_episodes

    # -- main entry point --------------------------------------------------
    def distill_all(self) -> list[DistillOutcome]:
        return [self.distill(family) for family in self.memory.families()]

    def distill(self, task_family: str) -> DistillOutcome:
        episodes = self.memory.episodes_for_family(task_family)
        outcome = DistillOutcome(
            task_family=task_family,
            episodes_considered=len(episodes),
            successes=sum(1 for e in episodes if e.succeeded),
            failures=sum(1 for e in episodes if not e.succeeded),
        )

        if len(episodes) < self.trigger_repeats:
            outcome.skipped = (
                f"only {len(episodes)} attempt(s), need {self.trigger_repeats}"
            )
            return outcome
        if outcome.successes == 0:
            outcome.skipped = "no successful attempt to learn from yet"
            return outcome

        candidates = (
            self._llm_candidates(task_family, episodes)
            if self.llm is not None
            else self._heuristic_candidates(task_family, episodes)
        )

        # Content-level experience, mined separately from the tool sequence.
        #
        # A tool-sequence lesson answers "how did it work"; this answers "what
        # did success look like". The distinction matters because a competent
        # model already uses tools well -- measured on the dev set it solved 29
        # of 30 tasks with no memory at all -- so the only experience that can
        # still add value is a *convention* the model cannot infer.
        conventions = extract_conventions(episodes)
        if conventions:
            outcome.conventions = conventions

        if not candidates:
            outcome.skipped = "no reusable pattern found"
            return outcome

        supporting = [e.episode_id for e in episodes if e.succeeded]
        # The candidate list carries the kind of each entry, so a convention is
        # never merged into a procedure that happens to share a sentence opener.
        labelled: list[tuple[str, str]] = [
            (statement, "procedure") for statement in candidates[: self.max_new_per_run]
        ]
        if conventions:
            labelled.append((_convention_statement(task_family, conventions), "convention"))

        for statement, kind in labelled:
            merged_id = self._merge_if_duplicate(
                statement, supporting, task_family, kind=kind
            )
            if merged_id is not None:
                outcome.merged_into.append(merged_id)
                continue
            outcome.created_lessons.append(
                self.memory.add_lesson(
                    statement,
                    task_family=task_family,
                    kind=kind,
                    derived_from=supporting,
                )
            )

        skill = self._maybe_create_skill(task_family, episodes, supporting)
        if skill is not None:
            outcome.created_skills.append(skill)

        # Hand what was learned to the rest of the team. Without this a teammate
        # that never saw the original task cannot benefit from it, which makes
        # "collective" learning a figure of speech.
        contribute = getattr(self.memory, "contribute_lesson", None)
        if contribute is not None:
            for lesson in outcome.created_lessons:
                contribute(lesson)
            contribute_skill = getattr(self.memory, "contribute_skill", None)
            if contribute_skill is not None:
                for created in outcome.created_skills:
                    contribute_skill(created)

        self._distilled_families[task_family] = len(episodes)
        # A model distiller can produce a useful lesson and then produce five
        # paraphrases of it on later passes. Retrieval then has to choose among
        # near-duplicates. Consolidate a family once it has more than two
        # active lessons: one canonical condition-action replaces the variants,
        # and the old rows stay on disk as deprecated history.
        if self.llm is not None and self.consolidate_enabled:
            self.consolidate(task_family)
        return outcome

    def consolidate(self, task_family: str) -> Lesson | None:
        """Merge a family's active lessons into one canonical lesson.

        Only the model distiller uses this. The deterministic template already
        emits one procedure per family, so consolidating it would be a no-op
        with an extra API cost.
        """
        if self.llm is None:
            return None
        lessons = [
            lesson
            for lesson in self.memory.lessons(include_deprecated=False)
            if lesson.task_family == task_family
        ]
        if len(lessons) <= 2:
            return None

        listing = "\n".join(f"- {lesson.statement}" for lesson in lessons)
        prompt = (
            "You are consolidating an agent's memory for one task family.\n"
            "Merge the lessons below into exactly ONE canonical condition-action\n"
            "lesson. Keep only advice supported by the episodes; remove\n"
            "near-duplicates and budget-specific overfitting unless every lesson\n"
            "agrees on it. Return JSON: {\"lesson\": \"...\"}.\n\n"
            f"Task family: {task_family}\n{listing}"
        )
        try:
            raw = self.llm.complete([Message(role="user", content=prompt)])  # type: ignore[union-attr]
            start, end = raw.find("{"), raw.rfind("}")
            payload = json.loads(raw[start : end + 1])
            statement = str(payload.get("lesson", "")).strip()
        except Exception:
            return None
        if not statement:
            return None

        canonical = self.memory.add_lesson(
            statement,
            task_family=task_family,
            kind="procedure",
            derived_from=[episode for lesson in lessons for episode in lesson.derived_from],
        )
        for lesson in lessons:
            self.memory.deprecate(lesson.lesson_id)
        return canonical

    # -- candidate generation ---------------------------------------------
    def _heuristic_candidates(
        self, task_family: str, episodes: list[Episode]
    ) -> list[str]:
        successes = [e for e in episodes if e.succeeded]
        failures = [e for e in episodes if not e.succeeded]

        success_signature, success_hits = _modal_signature(successes)
        if not success_signature:
            return []

        rendered_good = " -> ".join(success_signature)
        statement = (
            f"For {task_family} tasks, the sequence {rendered_good} succeeded "
            f"in {success_hits} of {len(episodes)} attempts"
        )

        failure_signature, failure_hits = _modal_signature(failures)
        if failure_signature and failure_signature != success_signature:
            statement += (
                f", while {' -> '.join(failure_signature)} failed "
                f"{failure_hits} time(s); prefer the former"
            )
        return [statement + "."]

    def _llm_candidates(
        self, task_family: str, episodes: list[Episode]
    ) -> list[str]:
        digest = _episode_digest(task_family, episodes)
        prompt = (
            "You are distilling transferable lessons from an agent's task history.\n"
            "Write at most 1 lesson. It must be ONE sentence, actionable, and\n"
            "concrete (say what to do in which condition, not that one should\n"
            "'be careful'). Use the failed episodes as well as the successes.\n"
            "Return them as a JSON object: {\"lessons\": [\"...\", \"...\"]}.\n\n"
            f"{digest}"
        )
        try:
            raw = self.llm.complete([Message(role="user", content=prompt)])  # type: ignore[union-attr]
        except Exception:
            # A model outage must not break the loop; fall back to the
            # deterministic generator rather than losing the pass.
            return self._heuristic_candidates(task_family, episodes)

        import json

        try:
            start, end = raw.find("{"), raw.rfind("}")
            payload = json.loads(raw[start : end + 1])
            lessons = [
                str(item).strip()
                for item in payload.get("lessons", [])
                if str(item).strip()
            ]
        except Exception:
            return self._heuristic_candidates(task_family, episodes)
        return lessons or self._heuristic_candidates(task_family, episodes)

    # -- merge / promote ---------------------------------------------------
    def _merge_if_duplicate(
        self,
        statement: str,
        supporting: list[str],
        task_family: str,
        *,
        kind: str = "procedure",
    ) -> str | None:
        """Merge only within the same task family.

        The generated statements share a template ("For <family> tasks, the
        sequence ... succeeded in ..."), so two families' lessons look almost
        identical to a bag-of-words similarity measure. Comparing across
        families would silently swallow one family's experience, so the
        comparison is deliberately scoped.
        """
        existing = [
            lesson
            for lesson in self.memory.lessons()
            if lesson.task_family == task_family and lesson.kind == kind
        ]
        if not existing:
            return None
        scores = _cosine_scores(statement, [lesson.statement for lesson in existing])
        best_index = max(range(len(existing)), key=lambda i: scores[i])
        if scores[best_index] >= self.dedup_threshold:
            lesson = existing[best_index]
            self.memory.record_merge(lesson.lesson_id, supporting)
            return lesson.lesson_id
        return None

    def _maybe_create_skill(
        self,
        task_family: str,
        episodes: list[Episode],
        supporting: list[str],
    ) -> Skill | None:
        successes = [e for e in episodes if e.succeeded]
        if len(successes) < self.min_successes_for_skill:
            return None
        signature, hits = _modal_signature(successes)
        if not signature:
            return None

        existing = {
            skill.name for skill in self.memory.skills() if skill.task_family == task_family
        }
        name = f"{task_family}-procedure"
        if name in existing:
            return None

        steps = "\n".join(
            f"{index}. Use `{tool}`" for index, tool in enumerate(signature, start=1)
        )
        body = (
            f"## Applies when\n"
            f"Tasks in the `{task_family}` family.\n\n"
            f"## Steps\n{steps}\n\n"
            f"## Evidence\n"
            f"This sequence completed {hits} of {len(episodes)} recorded attempts.\n"
        )
        return self.memory.add_skill(
            name, task_family=task_family, body=body, agent_roles=("teammate",)
        )


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
_KEY_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9_-]{1,30})\s*:", re.M)


def _keys_of(text: str) -> set[str]:
    """The ``key:`` prefixes an artefact uses, lowercased.

    Deliberately naive: it only recognises the shape ``name: value``. That
    covers the convention-style artefacts this project produces, and refusing
    to guess on free prose keeps a wrong inference out of memory.
    """
    return {match.group(1).lower() for match in _KEY_LINE.finditer(text or "")}


def extract_conventions(
    episodes: list[Episode],
    *,
    min_support: int = MIN_CONVENTION_SUPPORT,
) -> dict[str, tuple[str, ...]]:
    """Structural features every success shared and no failure had.

    Returns ``{artifact_path: (required_key, ...)}``. Empty when there is not
    enough evidence, which is the common case: most families have no fixed
    structure to discover.
    """
    successes = [e for e in episodes if e.succeeded]
    failures = [e for e in episodes if not e.succeeded]
    if len(successes) < min_support:
        return {}

    by_path: dict[str, list[str]] = {}
    for episode in successes:
        for path, sample in episode.artifact_samples.items():
            by_path.setdefault(path, []).append(sample)

    failure_keys: dict[str, set[str]] = {}
    for episode in failures:
        for path, sample in episode.artifact_samples.items():
            failure_keys.setdefault(path, set()).update(_keys_of(sample))

    conventions: dict[str, tuple[str, ...]] = {}
    for path, samples in by_path.items():
        if len(samples) < min_support:
            continue
        shared = set.intersection(*(_keys_of(sample) for sample in samples))
        if not shared:
            continue
        # Keep only the keys that actually discriminated success from failure;
        # a key every attempt produced is not information.
        required = sorted(shared - failure_keys.get(path, set()))
        if required:
            conventions[path] = tuple(required[:8])
    return conventions


def _convention_statement(
    task_family: str, conventions: dict[str, tuple[str, ...]]
) -> str:
    parts = [
        f"`{path}` must contain a line starting with `{key}:`"
        for path, keys in sorted(conventions.items())
        for key in keys
    ]
    return (
        f"For {task_family} tasks, the output structure is fixed: "
        + "; ".join(parts)
        + ". Every successful attempt had these lines and the failures did not."
    )


def _signature(episode: Episode) -> tuple[str, ...]:
    return tuple(str(call.get("tool", "?")) for call in episode.tool_calls)


def _modal_signature(episodes: list[Episode]) -> tuple[tuple[str, ...], int]:
    """Most common tool sequence, with how many episodes used it."""
    if not episodes:
        return (), 0
    counter = Counter(_signature(episode) for episode in episodes)
    signature, hits = counter.most_common(1)[0]
    return signature, hits


def _episode_digest(task_family: str, episodes: list[Episode]) -> str:
    lines = [f"Task family: {task_family}", ""]
    for episode in episodes:
        tools = " -> ".join(_signature(episode)) or "(no tools)"
        lines.append(
            f"- {episode.episode_id} outcome={episode.outcome} "
            f"score={episode.score:.2f} tools={tools} "
            f"retries={episode.num_retries} error={episode.error or '-'}"
        )
    return "\n".join(lines)
