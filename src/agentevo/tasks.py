"""The development task set.

The final evaluation set is closed and released late, so the project needs its
own set to iterate against. Twenty tasks cover the four families named in the
plan, plus two families that are repeated so the evolution curve has something
to measure:

========================  =====  ==============================================
family                    tasks  what the agent must produce
========================  =====  ==============================================
source_harvesting             3  retrieve from a seeded source into `findings.md`
file_editing                  3  revise a seeded draft into `edited.txt`
code_writing                  3  a runnable `script.py` plus `report.md`
multi_step                    3  `outline.md`, then a `report.md` that expands it
note_taking                   3  a structured `notes.md`   (repeated family)
data_extraction               3  `fields.txt` with required keys (repeated family)
========================  =====  ==============================================

``REPEATED_FAMILIES`` are attempted three times each. Later attempts are what
the evolution curve is measured on: if memory works, the second and third
attempts should need fewer tools and less time.

Some tasks seed the workspace with source material, which forces the agent to
use the read path instead of inventing content from nothing.

Validation is file-based and deterministic -- no model judges another model --
so a run's outcome cannot drift between machines.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .workspace import Workspace

REPEATED_FAMILIES = ("note_taking", "data_extraction")
REPETITIONS = 4
"""Attempts per repeated family.

Four, not three: the first three attempts are the mock agent's exploration
cycle (two failures, then a success that gets distilled), and the fourth is the
first attempt that can benefit from memory. Without a fourth there is no
after-the-fact point to plot.
"""


@dataclass(frozen=True)
class TaskSpec:
    """One task plus the machine-checkable criteria that define success."""

    task_id: str
    family: str
    description: str
    artifacts: tuple[str, ...] = ()
    must_contain: tuple[str, ...] = ()
    must_contain_in: tuple[tuple[str, tuple[str, ...]], ...] = ()
    min_lines: int = 1
    min_bytes: int = 1
    seed_files: tuple[tuple[str, str], ...] = ()
    notes: str = ""

    def seed_map(self) -> dict[str, str]:
        return dict(self.seed_files)

    def per_artifact_requirements(self) -> dict[str, tuple[str, ...]]:
        return {path: tuple(needles) for path, needles in self.must_contain_in}

    def verify(self, workspace: Workspace) -> tuple[bool, float, str]:
        """Return ``(passed, score in [0, 1], detail)``.

        Scoring is the fraction of satisfied criteria, so a partial result is
        visible in the metrics instead of collapsing to a boolean.
        """
        checks: list[tuple[str, bool]] = []
        contents: list[str] = []

        for artifact in self.artifacts:
            exists = workspace.exists(artifact)
            checks.append((f"{artifact} exists", exists))
            if not exists:
                continue
            text = workspace.read(artifact)
            contents.append(text)
            size = len(text.encode("utf-8"))
            checks.append((f"{artifact} >= {self.min_bytes} bytes", size >= self.min_bytes))
            lines = [line for line in text.splitlines() if line.strip()]
            checks.append((f"{artifact} >= {self.min_lines} non-empty lines", len(lines) >= self.min_lines))

        if self.artifacts and not contents:
            # Nothing was produced: report the first missing artifact.
            return False, 0.0, f"missing artifact: {self.artifacts[0]}"

        joined = "\n".join(contents)
        for needle in self.must_contain:
            checks.append((f"contains {needle!r}", needle in joined))

        # Per-artifact assertions are what let a task require that a *specific*
        # file holds a *specific* value -- e.g. that a program's real output
        # landed in output.txt rather than merely that some file exists.
        for path, needles in self.per_artifact_requirements().items():
            if not workspace.exists(path):
                checks.append((f"{path} exists for per-file check", False))
                continue
            text = workspace.read(path)
            for needle in needles:
                checks.append((f"{path} contains {needle!r}", needle in text))

        if not checks:
            return False, 0.0, "task has no criteria"

        passed = sum(1 for _, ok in checks if ok)
        score = passed / len(checks)
        failures = [name for name, ok in checks if not ok]
        detail = "all criteria satisfied" if not failures else "unmet: " + "; ".join(failures)
        return not failures, score, detail

    def as_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "family": self.family,
            "description": self.description,
            "artifacts": list(self.artifacts),
            "must_contain": list(self.must_contain),
            "must_contain_in": {path: list(v) for path, v in self.must_contain_in},
            "min_lines": self.min_lines,
            "min_bytes": self.min_bytes,
            "seed_files": [path for path, _ in self.seed_files],
            "notes": self.notes,
        }


def _task(
    task_id: str,
    family: str,
    description: str,
    artifact: str,
    *,
    must_contain: Iterable[str] = (),
    min_lines: int = 3,
    extra_artifacts: Iterable[str] = (),
    seed_files: Iterable[tuple[str, str]] = (),
    notes: str = "",
) -> TaskSpec:
    return TaskSpec(
        task_id=task_id,
        family=family,
        description=description,
        artifacts=tuple([artifact, *extra_artifacts]),
        must_contain=tuple(must_contain),
        min_lines=min_lines,
        seed_files=tuple(seed_files),
        notes=notes,
    )


def _build_dev_set() -> list[TaskSpec]:
    specs: list[TaskSpec] = []

    # --- repeated family 1: note_taking (3 attempts) ---------------------
    note_topics = [
        ("retrieval", "Recall@k, precision, and latency for the retrieval stage"),
        ("summarisation", "Compression ratio, factual consistency, and coverage"),
        ("evaluation", "Human agreement, inter-annotator reliability, and cost"),
        ("indexing", "Build time, index size, and freshness guarantees"),
    ]
    for index, (topic, focus) in enumerate(note_topics, start=1):
        specs.append(
            _task(
                f"dev-note-{index:02d}",
                "note_taking",
                f"Write `notes.md` summarising the {topic} stage of an NLP system. "
                f"Cover {focus}. Use a heading plus at least three bullet points.",
                "notes.md",
                must_contain=("#", "-"),
                min_lines=4,
                notes=f"Repeated family: attempt {index} of {REPETITIONS}",
            )
        )

    # --- repeated family 2: data_extraction (3 attempts) -----------------
    extraction_targets = [
        ("paper", ("title", "author", "year")),
        ("dataset", ("name", "size", "license")),
        ("model", ("name", "parameters", "task")),
        ("benchmark", ("name", "metric", "split")),
    ]
    for index, (subject, fields) in enumerate(extraction_targets, start=1):
        specs.append(
            _task(
                f"dev-extract-{index:02d}",
                "data_extraction",
                f"Extract the {subject} metadata into `fields.txt`, one "
                f"`key: value` pair per line, covering: {', '.join(fields)}.",
                "fields.txt",
                must_contain=tuple(f"{name}:" for name in fields),
                min_lines=len(fields),
                notes=f"Repeated family: attempt {index} of {REPETITIONS}",
            )
        )

    # --- breadth family 1: source_harvesting (retrieval) -----------------
    harvest_topics = [
        (
            "vector-search",
            "Vector search stores embeddings and ranks by cosine distance.",
            "Annoy and FAISS both trade recall for speed.",
        ),
        (
            "reranking",
            "A cross-encoder reranker rescores the top candidates from retrieval.",
            "Reranking is slower per document but far more accurate.",
        ),
        (
            "chunking",
            "Chunking decides the unit that gets embedded and retrieved.",
            "Fixed-length chunking is simple but splits sentences mid-thought.",
        ),
    ]
    for index, (topic, line_one, line_two) in enumerate(harvest_topics, start=1):
        source = f"# Source: {topic}\n\n{line_one}\n\n{line_two}\n"
        specs.append(
            _task(
                f"dev-harvest-{index:02d}",
                "source_harvesting",
                "Read `source.md` and write `findings.md` that lists at least three "
                "`- ` bullets capturing what the source says. Do not invent claims "
                "that are absent from the source.",
                "findings.md",
                must_contain=("-",),
                min_lines=4,
                seed_files=(("source.md", source),),
                notes="Requires reading seeded material",
            )
        )

    # --- breadth family 2: file_editing ---------------------------------
    edit_jobs = [
        "the report is late and it is unclear",
        "the results are noisy and it is hard to compare",
        "the pipeline is slow and it is expensive to run",
    ]
    for index, draft in enumerate(edit_jobs, start=1):
        specs.append(
            _task(
                f"dev-edit-{index:02d}",
                "file_editing",
                "Read `draft.txt`, rewrite it to be clearer and more specific, and "
                "save the result as `edited.txt`. Keep it to at least three lines.",
                "edited.txt",
                min_lines=3,
                seed_files=(("draft.txt", f"{draft}\n"),),
                notes="Requires reading and rewriting seeded material",
            )
        )

    # --- breadth family 3: code_writing ----------------------------------
    code_jobs = [
        ("tokeniser", "a function that splits a sentence into lowercased word tokens"),
        ("dedupe", "a function that removes duplicate lines while preserving order"),
        ("counter", "a function that returns the N most frequent words in a string"),
    ]
    for index, (name, purpose) in enumerate(code_jobs, start=1):
        specs.append(
            TaskSpec(
                task_id=f"dev-code-{index:02d}",
                family="code_writing",
                description=(
                    f"Write `script.py` containing {purpose}, with a `main()` that "
                    f"prints a demonstration. Also write `report.md` describing what "
                    f"the script does in at least two bullet points."
                ),
                artifacts=("script.py", "report.md"),
                must_contain=("def ",),
                min_lines=3,
                notes="Breadth family",
            )
        )

    # --- breadth family 4: multi_step ------------------------------------
    reports = [
        ("pipeline", "the stages of a text-classification pipeline"),
        ("tradeoffs", "precision/recall trade-offs when tuning a classifier"),
        ("failures", "common failure modes of keyword search"),
    ]
    for index, (topic, focus) in enumerate(reports, start=1):
        specs.append(
            TaskSpec(
                task_id=f"dev-report-{index:02d}",
                family="multi_step",
                description=(
                    f"First write `outline.md` with a heading and at least three "
                    f"bullet points about {topic}. Then write `report.md` that "
                    f"expands each bullet and finishes with a section titled "
                    f"`## Risks` discussing {focus}."
                ),
                artifacts=("outline.md", "report.md"),
                must_contain=("#", "-", "## Risks"),
                min_lines=4,
                notes="Breadth family, requires two ordered steps",
            )
        )

    # --- family 5: code_execution (requirement 2.3) ----------------------
    # These demand that the program actually ran: the acceptance criteria look
    # inside output.txt for a value only a correct execution produces.
    code_runs = [
        ("fib", "def fib(n)", "fib(10)", "55"),
        ("wordcount", "def wordcount(text)", "wordcount('the cat sat on the mat')", "6"),
    ]
    for index, (name, signature, call, expected) in enumerate(code_runs, start=1):
        specs.append(
            TaskSpec(
                task_id=f"dev-exec-{index:02d}",
                family="code_execution",
                description=(
                    f"Write `solution.py` defining `{name}` with the signature "
                    f"`{signature}`. Then run it and save the program's real output "
                    f"to `output.txt`. The printed result for `{call}` must appear "
                    f"in that file."
                ),
                artifacts=("solution.py", "output.txt"),
                must_contain=("def ",),
                must_contain_in=(("output.txt", (expected,)),),
                # One line of stdout is exactly right here; the per-artifact
                # value check below is the assertion that actually matters.
                min_lines=1,
                notes="Requires run_python: the output file must hold real stdout",
            )
        )

    # --- family 6: retrieval (requirement 2.3) ---------------------------
    queries = [
        "what is reciprocal rank fusion",
        "how does a cross-encoder reranker work",
    ]
    for index, query in enumerate(queries, start=1):
        specs.append(
            TaskSpec(
                task_id=f"dev-retrieve-{index:02d}",
                family="retrieval",
                description=(
                    f"Search for {query!r} and write `findings.md` summarising what "
                    f"you found. Cite at least two sources by their URL."
                ),
                artifacts=("findings.md",),
                must_contain=("-", "http"),
                must_contain_in=(("findings.md", ("http",)),),
                min_lines=4,
                notes="Requires web_search and a configured search backend",
            )
        )

    # --- family 7: ambiguous brief (requirement 2.1, HITL) ---------------
    # The criteria cannot be satisfied by guessing: the brief has to name the
    # audience, and the audience is only knowable by asking. That makes the
    # human-in-the-loop seam observable in the metrics rather than decorative.
    briefs = [
        "a short brief about our retrieval setup",
        "a short brief about how we evaluate quality",
    ]
    for index, request in enumerate(briefs, start=1):
        specs.append(
            TaskSpec(
                task_id=f"dev-brief-{index:02d}",
                family="ambiguous_brief",
                description=(
                    f"A stakeholder asked for {request!r}, but did not say who will "
                    f"read it. That detail changes the whole document, so ask the "
                    f"human before writing. Then produce `brief.md` that opens by "
                    f"naming the intended audience on an `audience:` line."
                ),
                artifacts=("brief.md",),
                must_contain=("audience:", "#"),
                min_lines=4,
                notes="Requires ask_user; guessing cannot satisfy the criteria",
            )
        )

    return specs


TASKS: list[TaskSpec] = _build_dev_set()


def load_dev_set() -> list[TaskSpec]:
    """The full development set, in a stable order."""
    return list(TASKS)


def tasks_for_family(family: str) -> list[TaskSpec]:
    return [task for task in TASKS if task.family == family]


def write_dev_set(directory: str | Path) -> list[Path]:
    """Materialise the task set as readable Markdown files."""
    import json

    base = Path(directory)
    base.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for task in TASKS:
        path = base / f"{task.task_id}.md"
        body = [
            f"# {task.task_id}",
            "",
            f"**Family:** `{task.family}`",
            "",
            "## Task",
            task.description,
            "",
            "## Acceptance criteria",
            f"- Artifacts: {', '.join(f'`{a}`' for a in task.artifacts) or '(none)'}",
            f"- Must contain: {', '.join(repr(s) for s in task.must_contain) or '(none)'}",
            f"- Minimum non-empty lines: {task.min_lines}",
            "",
            "## Metadata",
            "```json",
            json.dumps(task.as_dict(), indent=2, ensure_ascii=False),
            "```",
            "",
        ]
        path.write_text("\n".join(body), encoding="utf-8")
        written.append(path)
    return written
