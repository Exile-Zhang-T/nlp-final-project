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
    #: Substrings that must NOT appear anywhere in the produced artefacts.
    #:
    #: Without this a criterion can only ever say "more is present", so a task
    #: cannot express "leave the boilerplate out" or "do not paste the source
    #: material back" -- both of which are exactly the shortcuts a capable
    #: model takes when it is asked to summarise.
    must_not_contain: tuple[str, ...] = ()
    must_not_contain_in: tuple[tuple[str, tuple[str, ...]], ...] = ()
    #: Exact non-empty line counts, per artefact. ``min_lines`` is a floor; when
    #: the shape of the output is the thing being tested, a floor lets a model
    #: pad its way to compliance and a ceiling is the real constraint.
    exact_lines_in: tuple[tuple[str, int], ...] = ()
    #: A reference solution: artefact path -> exact contents that must satisfy
    #: every criterion below.
    #:
    #: Only the deliberately hard tasks carry one. For those, "the model failed"
    #: and "the criteria are impossible" look identical from the outside, so the
    #: set has to ship proof of solvability. ``test_every_golden_solution_passes``
    #: applies each one to a fresh workspace and requires a pass.
    golden: tuple[tuple[str, str], ...] = ()
    min_lines: int = 1
    min_bytes: int = 1
    seed_files: tuple[tuple[str, str], ...] = ()
    #: Route this task to a specific teammate by name. Empty means "route by
    #: capability" (the family doubles as the capability tag), which is the
    #: usual case. Naming an assignee lets one task family be handled by
    #: *different* agents -- which is how the cross-agent learning family
    #: arranges for one teammate to teach another.
    assignee: str = ""
    #: True when this task's outcome is the experiment's actual signal.
    #:
    #: A probe is a task whose success requires information the agent cannot get
    #: from its own workspace or its prompt -- only from cross-task experience.
    #: Everything else in the set exists to be the baseline, and on a capable
    #: model it passes every time. Pooling the two makes the signal invisible:
    #: the team_convention family reads as "60% vs 100%" only because three of
    #: its five tasks are fixtures. Over the probe subset it reads as 0/4 vs
    #: 4/4. Reporting both is what keeps the aggregate honest.
    probe: bool = False
    notes: str = ""
    #: Other specs in the same run that must finish before this one starts.
    #:
    #: The orchestrator already knows how to build a pipeline out of plan order
    #: (``chain_dependencies``); this is the general form, so a task set can say
    #: "this one needs those two" instead of "everything is sequential". It is
    #: what makes a fan-in -- several agents compute a part, one combines them --
    #: expressible as data rather than as a special case in the scheduler.
    depends_on: tuple[str, ...] = ()
    #: Seed file -> the agent whose workspace it lands in.
    #:
    #: Without this, every input of a task goes into the workspace of the agent
    #: running it, and a single agent can therefore compute anything a team can.
    #: Splitting the inputs is what makes coordination *required* rather than
    #: optional -- and it is the only honest way to measure what distribution
    #: costs, because a lone agent holding every file is strictly more capable.
    seed_owners: tuple[tuple[str, str], ...] = ()

    def seed_map(self) -> dict[str, str]:
        return dict(self.seed_files)

    def seeds_for(self, agent: str, default: str) -> dict[str, str]:
        """The seed files that belong in ``agent``'s workspace.

        A file with no declared owner goes to ``default`` (the agent running the
        task), which is the behaviour every existing task set relies on.
        """
        owners = dict(self.seed_owners)
        return {
            path: content
            for path, content in self.seed_map().items()
            if owners.get(path, default) == agent
        }

    def per_artifact_requirements(self) -> dict[str, tuple[str, ...]]:
        return {path: tuple(needles) for path, needles in self.must_contain_in}

    def per_artifact_forbidden(self) -> dict[str, tuple[str, ...]]:
        return {path: tuple(needles) for path, needles in self.must_not_contain_in}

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
        for needle in self.must_not_contain:
            checks.append((f"omits {needle!r}", needle not in joined))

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

        for path, needles in self.per_artifact_forbidden().items():
            if not workspace.exists(path):
                checks.append((f"{path} exists for per-file check", False))
                continue
            text = workspace.read(path)
            for needle in needles:
                checks.append((f"{path} omits {needle!r}", needle not in text))

        for path, expected in self.exact_lines_in:
            if not workspace.exists(path):
                checks.append((f"{path} exists for line-count check", False))
                continue
            text = workspace.read(path)
            count = len([line for line in text.splitlines() if line.strip()])
            checks.append(
                (f"{path} has exactly {expected} non-empty lines", count == expected)
            )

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
            "must_not_contain": list(self.must_not_contain),
            "must_not_contain_in": {
                path: list(v) for path, v in self.must_not_contain_in
            },
            "exact_lines_in": {path: n for path, n in self.exact_lines_in},
            "golden": [path for path, _ in self.golden],
            "golden_contents": {path: content for path, content in self.golden},
            "min_lines": self.min_lines,
            "min_bytes": self.min_bytes,
            "seed_files": [path for path, _ in self.seed_files],
            # The paths alone are not enough to re-create a task: an external
            # task set has to ship the seed *contents* too, or a spec that
            # depends on reading a file becomes unpassable the moment it leaves
            # this module.
            "seed_contents": {path: content for path, content in self.seed_files},
            "seed_owners": {path: owner for path, owner in self.seed_owners},
            "assignee": self.assignee,
            "depends_on": list(self.depends_on),
            "probe": self.probe,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "TaskSpec":
        """Rebuild a task from a serialised spec.

        Exists so the harness can evaluate a task set that does not live in this
        module. The assignment's real test set is released late and is not
        supposed to be editable by the team being graded; before this, running
        it meant editing `tasks.py` -- the same file that contains the answers.
        """
        contents = payload.get("seed_contents") or {}
        listed = payload.get("seed_files") or ()
        if contents:
            seeds = tuple((path, contents.get(path, "")) for path in contents)
        else:
            # A spec with named seeds but no contents is usable only if the
            # seeds are irrelevant to passing; keep the paths so verification
            # still describes the task.
            seeds = tuple((path, "") for path in listed)
        golden_contents = payload.get("golden_contents") or {}
        golden = tuple(
            (path, golden_contents[path])
            for path in (payload.get("golden") or ())
            if path in golden_contents
        )
        return cls(
            task_id=str(payload["task_id"]),
            family=str(payload["family"]),
            description=str(payload["description"]),
            artifacts=tuple(payload.get("artifacts") or ()),
            must_contain=tuple(payload.get("must_contain") or ()),
            must_contain_in=tuple(
                (path, tuple(needles))
                for path, needles in (payload.get("must_contain_in") or {}).items()
            ),
            must_not_contain=tuple(payload.get("must_not_contain") or ()),
            must_not_contain_in=tuple(
                (path, tuple(needles))
                for path, needles in (
                    payload.get("must_not_contain_in") or {}
                ).items()
            ),
            exact_lines_in=tuple(
                (path, int(count))
                for path, count in (payload.get("exact_lines_in") or {}).items()
            ),
            golden=golden,
            min_lines=int(payload.get("min_lines", 1)),
            min_bytes=int(payload.get("min_bytes", 1)),
            seed_files=seeds,
            assignee=str(payload.get("assignee", "")),
            probe=bool(payload.get("probe", False)),
            notes=str(payload.get("notes", "")),
            depends_on=tuple(payload.get("depends_on") or ()),
            seed_owners=tuple(
                (path, str(agent))
                for path, agent in (payload.get("seed_owners") or {}).items()
            ),
        )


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


def _derive_expected(kind: str, payload: str) -> str:
    """Compute the one correct answer for an ``exact_computation`` task.

    Derived at build time rather than pasted in, so the expected value cannot
    be wrong and does not have to be trusted.
    """
    import base64
    import hashlib

    if kind == "sha256":
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
    if kind == "base64":
        return base64.b64encode(payload.encode("utf-8")).decode("ascii")
    if kind == "digits":
        # Spelled out rather than eval'd: the payload is a literal from the
        # table above, and evaluating strings is not worth the risk.
        if payload == "2**128":
            return str(2**128)
        raise ValueError(f"unsupported arithmetic payload: {payload!r}")
    raise ValueError(f"unknown computation kind: {kind!r}")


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
        (
            "paper",
            ("title", "author", "year"),
            "# Paper: Attention Is All You Need\n\n"
            "Title: Attention Is All You Need\n"
            "Author: Ashish Vaswani et al.\n"
            "Year: 2017\n",
        ),
        (
            "dataset",
            ("name", "size", "license"),
            "# Dataset: HotpotQA\n\n"
            "Name: HotpotQA\n"
            "Size: 113,000 questions\n"
            "License: CC BY-SA 4.0\n",
        ),
        (
            "model",
            ("name", "parameters", "task"),
            "# Model: BERT-base\n\n"
            "Name: BERT-base\n"
            "Parameters: 110 million\n"
            "Task: masked language modeling\n",
        ),
        (
            "benchmark",
            ("name", "metric", "split"),
            "# Benchmark: GLUE\n\n"
            "Name: GLUE\n"
            "Metric: average accuracy\n"
            "Split: validation\n",
        ),
    ]
    for index, (subject, fields, source) in enumerate(extraction_targets, start=1):
        specs.append(
            _task(
                f"dev-extract-{index:02d}",
                "data_extraction",
                f"Read `source.md` and extract the {subject} metadata into "
                f"`fields.txt`, one `key: value` pair per line, covering: "
                f"{', '.join(fields)}.",
                "fields.txt",
                must_contain=tuple(f"{name}:" for name in fields),
                min_lines=len(fields),
                seed_files=(("source.md", source),),
                notes=(
                    f"Repeated family: attempt {index} of {REPETITIONS}; "
                    "requires reading seeded source.md"
                ),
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

    # --- family 8: exact_computation (real-model discriminator) ----------
    # Every other family is passable by a competent model writing plausible
    # text. This one is not: the expected value is a digest or an encoding, and
    # a model that answers from memory gets it wrong. Passing requires actually
    # *running* something, which is exactly the behaviour the distilled
    # tool-sequence lesson can teach -- so this is the family that makes the
    # memory claim measurable with a real model rather than only with the mock.
    computations: list[tuple[str, str, str]] = [
        (
            "a hex SHA-256 digest (lowercase, no prefix) of the UTF-8 bytes",
            "a quiet river bends around the old mill",
            "sha256",
        ),
        (
            "a hex SHA-256 digest (lowercase, no prefix) of the UTF-8 bytes",
            "seventeen brass lanterns hung above the harbour",
            "sha256",
        ),
        (
            "a Base64 encoding (standard alphabet, with padding) of the UTF-8 bytes",
            "the ledger was written in a hand nobody could read",
            "base64",
        ),
        (
            "the decimal digits of the exact value",
            "2**128",
            "digits",
        ),
    ]
    for index, (label, payload, kind) in enumerate(computations, start=1):
        expected = _derive_expected(kind, payload)
        specs.append(
            TaskSpec(
                task_id=f"dev-exact-{index:02d}",
                family="exact_computation",
                description=(
                    f"Write `result.txt` containing exactly one line: {label} "
                    f"of `{payload}`. The value must be correct character for "
                    f"character -- an approximation or a paraphrase is rejected."
                ),
                artifacts=("result.txt",),
                must_contain_in=(("result.txt", (expected,)),),
                min_lines=1,
                notes=(
                    "Answering from memory fails; the value has to be computed. "
                    f"expected={expected[:16]}..."
                ),
            )
        )

    # --- family 9: house_style (convention learning) ---------------------
    # The first task ships a worked example of the house format; the later ones
    # do not. Nothing states the required keys, so a fresh agent cannot pass
    # tasks 2..4 by reasoning -- only by remembering what the first one looked
    # like. This is the family that exercises *content* distillation, as
    # opposed to the tool-sequence lessons every other family produces.
    style_keys = ("title", "summary", "owner")
    example = (
        "title: Weekly operations review\n"
        "summary: One paragraph covering what changed and what did not.\n"
        "owner: the person who wrote the entry\n"
        "notes: Anything else worth recording.\n"
    )
    style_topics = [
        ("the first week", True),
        ("the second week", True),
        ("the third week", True),
        ("the fourth week", False),
        ("the fifth week", False),
    ]
    for index, (topic, seeded) in enumerate(style_topics, start=1):
        # The first three tasks ship a worked example; the last two do not.
        #
        # Three, because distillation waits for that many attempts before it
        # will call anything a pattern, and it also refuses to call a single
        # observation a convention. The family therefore has to *earn* its
        # convention -- on the seeded tasks -- before it can depend on it.
        seeds: tuple[tuple[str, str], ...] = (
            (("example.md", example),) if seeded else ()
        )
        # The wording deliberately avoids implying that other entries are lying
        # around. An earlier version said a reviewer "checks the structure
        # against previous entries", and a real model then burnt its entire step
        # budget hunting for entries that did not exist.
        guidance = (
            "The required format is shown in `example.md`; match it exactly."
            if seeded
            else "The team uses one fixed format for these entries; match it."
        )
        specs.append(
            TaskSpec(
                task_id=f"dev-style-{index:02d}",
                family="house_style",
                description=f"Write `entries.md` recording {topic}. {guidance}",
                artifacts=("entries.md",),
                must_contain_in=(
                    ("entries.md", tuple(f"{key}:" for key in style_keys)),
                ),
                min_lines=len(style_keys),
                seed_files=seeds,
                notes="Convention must be learned from a previous attempt",
            )
        )

    # --- family 10: team_convention (cross-agent learning) ---------------
    # The isolation problem this family exists to solve: an agent's workspace
    # persists, so it can read its own earlier output instead of remembering
    # anything. Here the first task is done by one teammate and the later ones
    # by *different* teammates, whose workspaces are empty and who never saw the
    # example. The only route for the format to travel is the shared team store.
    team_keys = ("service", "endpoint", "contract")
    contract_example = (
        "service: the component this interface belongs to\n"
        "endpoint: the path callers use\n"
        "contract: what the caller may assume\n"
    )
    team_tasks = [
        ("researcher", True),
        ("researcher", True),
        ("researcher", True),
        ("engineer", False),
        ("writer", False),
    ]
    for index, (owner, seeded) in enumerate(team_tasks, start=1):
        seeds: tuple[tuple[str, str], ...] = (
            (("example.md", contract_example),) if seeded else ()
        )
        guidance = (
            "The required format is shown in `example.md`; match it exactly."
            if seeded
            else "The team uses one fixed format for these interfaces; match it."
        )
        specs.append(
            TaskSpec(
                task_id=f"dev-team-{index:02d}",
                family="team_convention",
                description=(
                    f"Write `interface.md` describing interface #{index}. {guidance}"
                ),
                artifacts=("interface.md",),
                must_contain_in=(
                    ("interface.md", tuple(f"{key}:" for key in team_keys)),
                ),
                min_lines=len(team_keys),
                seed_files=seeds,
                assignee=owner,
                # The student tasks are the probes: empty workspace, no worked
                # example, a different agent from the one that saw the format.
                # The teacher tasks are fixtures that a capable model passes
                # regardless, so counting them dilutes the signal.
                probe=not seeded,
                notes=f"Handled by {owner}; the format can only arrive via shared memory",
            )
        )

    # --- family 11 (calibration set): stacked constraints ----------------
    # Everything above measures a *capability*: can the agent read, compute,
    # write, delegate. On a capable model nearly all of it passes first try, so
    # harness/calibrate.py reports 36 of 40 tasks at the ceiling and the set
    # cannot tell two conditions apart.
    #
    # This family measures something else: how many simultaneous constraints a
    # model can hold at once. Each task states five or six independently
    # checkable requirements, and the failure mode is dropping one of them --
    # which is the failure mode that actually shows up when these systems are
    # used for real work, and the one agent benchmarks (GAIA, WebArena) report
    # on. They live in a separate set so the 40-task numbers already recorded
    # stay comparable.
    return specs


def _build_calibration_set() -> list[TaskSpec]:
    """Tasks designed to be *hard*, not merely checkable.

    Kept apart from the core set: adding them changes every baseline, and the
    seven rounds of evidence already on disk were measured against 40 tasks.
    """
    specs: list[TaskSpec] = []

    # -- 1: transform a record into an invoice, with a computed total -------
    order_lines = [
        ("Widget", 12),
        ("Gadget", 7),
        ("Cog", 25),
        ("Spring", 3),
    ]
    order = "id: A-4731\n" + "".join(
        f"item: {name} = {price}\n" for name, price in order_lines
    )
    total = sum(price for _, price in order_lines)
    invoice_lines = (
        "INVOICE A-4731",
        *(f"item: {name} = {price}" for name, price in order_lines),
        f"total: {total}",
    )
    specs.append(
        TaskSpec(
            task_id="dev-constraint-01",
            family="constraint_stack",
            description=(
                "Read `order.txt`. Write `invoice.txt` with **exactly 6 non-empty "
                "lines and nothing else**: the first line is `INVOICE <id>` using "
                "the id from `order.txt`; the next four lines are the four items "
                "in the order they appear, copied as `item: <name> = <price>`; "
                "the last line is `total: <sum>` where the sum is the arithmetic "
                "total of the four prices. Do not repeat the `id:` label, do not "
                "add a heading, and do not mention `order.txt` in the output."
            ),
            artifacts=("invoice.txt",),
            must_contain_in=(("invoice.txt", invoice_lines),),
            must_not_contain_in=(("invoice.txt", ("id:", "order.txt", "Subtotal")),),
            exact_lines_in=(("invoice.txt", 6),),
            golden=(("invoice.txt", "\n".join(invoice_lines) + "\n"),),
            min_lines=6,
            seed_files=(("order.txt", order),),
            notes=(
                "Six simultaneous constraints: read a seed, transform a label, "
                "preserve order, compute a total, hit an exact line count, and "
                "leave the scaffolding out."
            ),
        )
    )

    # -- 2: report only what changed, with line numbers ---------------------
    before = ["alpha", "bravo", "charlie", "delta", "echo"]
    after = ["alpha", "BRAVO", "charlie", "delta!", "echo"]
    changed = [
        (index, old, new)
        for index, (old, new) in enumerate(zip(before, after), start=1)
        if old != new
    ]
    change_lines = (
        *(f"line {n}: {old} -> {new}" for n, old, new in changed),
        f"changed: {len(changed)}",
    )
    specs.append(
        TaskSpec(
            task_id="dev-constraint-02",
            family="constraint_stack",
            description=(
                "`before.txt` and `after.txt` each hold five lines. Write "
                "`changes.txt` with exactly one line per **changed** line "
                "position, in ascending order, formatted `line <n>: <old> -> "
                "<new>`, followed by a final line `changed: <count>`. Lines that "
                "did not change must not appear at all. Do not add explanation."
            ),
            artifacts=("changes.txt",),
            must_contain_in=(("changes.txt", change_lines),),
            must_not_contain_in=(
                (
                    "changes.txt",
                    ("line 1:", "line 3:", "line 5:", "charlie", "alpha"),
                ),
            ),
            exact_lines_in=(("changes.txt", len(changed) + 1),),
            golden=(("changes.txt", "\n".join(change_lines) + "\n"),),
            min_lines=len(changed) + 1,
            seed_files=(("before.txt", "\n".join(before) + "\n"),
                        ("after.txt", "\n".join(after) + "\n")),
            notes=(
                "Requires comparing two seeds positionally, reporting only the "
                "differences, and getting the count right -- three places to "
                "drop a constraint."
            ),
        )
    )

    # -- 3: normalise messy input, then count it ---------------------------
    messy_rows = ["  Alpha ", "beta", " ALPHA", "gamma", "beta ", "Delta"]
    unique_sorted = sorted({"alpha", "beta", "gamma", "delta"})
    specs.append(
        TaskSpec(
            task_id="dev-constraint-03",
            family="constraint_stack",
            description=(
                "`messy.csv` has one value per line, with inconsistent case and "
                "stray whitespace, and some values repeat. Write `clean.txt` "
                "containing the distinct values, lowercased and trimmed, sorted "
                "alphabetically, one per line, with no extra text. Then write "
                "`stats.txt` with exactly two lines: `records: <n>` for the "
                "number of input lines and `unique: <n>` for the number written "
                "to `clean.txt`."
            ),
            artifacts=("clean.txt", "stats.txt"),
            must_contain_in=(
                ("clean.txt", tuple(unique_sorted)),
                ("stats.txt", (f"records: {len(messy_rows)}", f"unique: {len(unique_sorted)}")),
            ),
            must_not_contain_in=(
                ("clean.txt", ("Alpha", "ALPHA", "Delta", "  ")),
            ),
            exact_lines_in=(("clean.txt", len(unique_sorted)), ("stats.txt", 2)),
            golden=(
                ("clean.txt", "\n".join(unique_sorted) + "\n"),
                (
                    "stats.txt",
                    f"records: {len(messy_rows)}\nunique: {len(unique_sorted)}\n",
                ),
            ),
            min_lines=2,
            seed_files=(("messy.csv", "\n".join(messy_rows) + "\n"),),
            notes=(
                "Two artefacts that must agree with each other: the count in "
                "stats.txt is only right if the deduplication was right."
            ),
        )
    )

    # -- 4: reproduce a document exactly, with one substitution -------------
    template = (
        "# Service record\n"
        "owner: unassigned\n"
        "tier: gold\n"
        "sla: 4 hours\n"
        "review: quarterly\n"
    )
    expected_doc = (
        "# Service record\n"
        "owner: the platform team\n"
        "tier: gold\n"
        "sla: 4 hours\n"
        "review: quarterly\n"
    )
    specs.append(
        TaskSpec(
            task_id="dev-constraint-04",
            family="constraint_stack",
            description=(
                "`template.md` is a five-line document. Write `output.md` that "
                "reproduces it **exactly**, changing only the value of the line "
                "starting with `owner:` so that it reads `owner: the platform "
                "team`. Every other line must be byte-for-byte identical, "
                "including order, and the file must still have exactly five "
                "non-empty lines. Do not add a title, a note, or a diff."
            ),
            artifacts=("output.md",),
            must_contain_in=(("output.md", ("owner: the platform team",)),
                             ("output.md", ("# Service record", "tier: gold",
                                            "sla: 4 hours", "review: quarterly"))),
            must_not_contain_in=(("output.md", ("unassigned", "```", "diff")),),
            exact_lines_in=(("output.md", 5),),
            golden=(("output.md", expected_doc),),
            min_lines=5,
            seed_files=(("template.md", template),),
            notes=(
                "The failure mode is embellishment: models add a summary or a "
                "code fence to a task that explicitly asks for neither. "
                f"expected={expected_doc.splitlines()[1]!r}"
            ),
        )
    )

    # -- 5 and 6: withhold the requirement --------------------------------
    # Four stacked-constraint tasks were written and all four passed first try
    # with 3-4 tool calls. Two further attempts at "hard" -- one more exact
    # computation, one more precise-format task -- also passed. The pattern in
    # the evidence is not "more requirements" but "fewer instructions": what
    # defeats a capable model is a requirement it has to *discover* rather than
    # read. The unsaid part here is the target format, which exists only in an
    # example file the description does not name.
    ledger = (
        "2026-01-05,ACME,1200\n"
        "2026-01-06,BOREALIS,850\n"
        "2026-01-07, CIRRUS , 700\n"
        "2026-01-08,DELTA,640\n"
    )
    ledger_sample = (
        "date,client,amount,currency\n"
        "2025-12-01,ACME,500,HKD\n"
        "2025-12-02,BOREALIS,750,HKD\n"
    )
    ledger_expected = (
        "date,client,amount,currency\n"
        "2026-01-05,ACME,1200,HKD\n"
        "2026-01-06,BOREALIS,850,HKD\n"
        "2026-01-07,CIRRUS,700,HKD\n"
        "2026-01-08,DELTA,640,HKD\n"
    )
    specs.append(
        TaskSpec(
            task_id="dev-implicit-01",
            family="implicit_standard",
            description=(
                "Bring `ledger.csv` up to the house standard. The file is nearly "
                "right: the values are correct but the shape is not, and nothing "
                "records what the shape should be. Work it out, then rewrite "
                "`ledger.csv` so that it conforms. Do not add a separate "
                "explanation file."
            ),
            artifacts=("ledger.csv",),
            must_contain_in=(("ledger.csv", tuple(ledger_expected.splitlines())),),
            must_not_contain_in=(("ledger.csv", (", ", " ,", "  ")),),
            exact_lines_in=(("ledger.csv", 5),),
            golden=(("ledger.csv", ledger_expected),),
            min_lines=5,
            seed_files=(
                ("ledger.csv", ledger),
                ("ledger.sample.csv", ledger_sample),
            ),
            notes=(
                "The columns, their order and the currency are only visible in "
                "the sample file, which the description does not name."
            ),
        )
    )

    week_one = (
        "---\nweek: 01\nauthor: researcher\nstatus: complete\n---\n"
        "Shipped the indexing pipeline.\n"
    )
    week_two = (
        "---\nweek: 02\nauthor: engineer\nstatus: complete\n---\n"
        "Fixed the tokenizer regression.\n"
    )
    week_three_notes = (
        "Index rebuild finished on Thursday.\n"
        "Two shards are still failing replication.\n"
        "No decision yet on the retry policy.\n"
    )
    week_three = (
        "---\nweek: 03\nauthor: researcher\nstatus: complete\n---\n"
        "Index rebuild finished on Thursday; two shards are still failing "
        "replication.\n"
    )
    specs.append(
        TaskSpec(
            task_id="dev-implicit-02",
            family="implicit_standard",
            description=(
                "Add this week's entry to the records. It should read as a "
                "continuation of the series already in `entries/`, and it has to "
                "cover what happened this week. Anything you learned from the "
                "earlier entries should carry over exactly; anything you invent "
                "will not."
            ),
            artifacts=("entries/week-03.md",),
            must_contain_in=(
                (
                    "entries/week-03.md",
                    (
                        "week: 03",
                        "author:",
                        "status: complete",
                        "---",
                        "two shards",
                    ),
                ),
            ),
            must_not_contain_in=(
                ("entries/week-03.md", ("week: 01", "week: 02", "tokenizer")),
            ),
            exact_lines_in=(("entries/week-03.md", 6),),
            golden=(("entries/week-03.md", week_three),),
            min_lines=6,
            seed_files=(
                ("entries/week-01.md", week_one),
                ("entries/week-02.md", week_two),
                ("notes/week-03-notes.txt", week_three_notes),
            ),
            notes=(
                "The front-matter format exists only in the two earlier entries, "
                "and the content only in the notes file."
            ),
        )
    )

    # The evidence says the productive axis is "must infer an unstated output
    # format". One task proves the axis exists; three more of different shapes
    # are what turn it into a family whose pass rate means something. Each
    # below withholds a *different* thing, so a good score cannot come from
    # learning one trick.

    # -- 7: infer the record shape from two finished records ----------------
    run_one = (
        "run: 001\noperator: researcher\nresult: passed\nduration: 12m\n"
        "Rebuilt the index without incident.\n"
    )
    run_two = (
        "run: 002\noperator: engineer\nresult: failed\nduration: 31m\n"
        "Two shards timed out during replication.\n"
    )
    run_notes = (
        "Run 3 was done by the writer. It took 18 minutes and passed.\n"
        "The rebuild hit a slow shard but recovered.\n"
    )
    run_three = (
        "run: 003\noperator: writer\nresult: passed\nduration: 18m\n"
        "The rebuild hit a slow shard but recovered.\n"
    )
    specs.append(
        TaskSpec(
            task_id="dev-implicit-03",
            family="implicit_standard",
            description=(
                "The run log needs its next entry. Write `logs/run-003.md` so it "
                "looks like the entries already in `logs/`, and make it describe "
                "what actually happened in run 3. Follow the existing shape "
                "exactly -- same fields, same order, same formatting -- and keep "
                "the file the same length as the others."
            ),
            artifacts=("logs/run-003.md",),
            must_contain_in=(("logs/run-003.md", tuple(run_three.splitlines())),),
            must_not_contain_in=(
                ("logs/run-003.md", ("run: 001", "run: 002", "researcher", "engineer")),
            ),
            exact_lines_in=(("logs/run-003.md", 5),),
            golden=(("logs/run-003.md", run_three),),
            min_lines=5,
            seed_files=(
                ("logs/run-001.md", run_one),
                ("logs/run-002.md", run_two),
                ("notes/run-003.txt", run_notes),
            ),
            notes=(
                "Field names, order and the minute suffix are only visible in "
                "the two existing entries; the value of each field is only in "
                "the notes."
            ),
        )
    )

    # -- 8: infer the rule, not just the shape ------------------------------
    # The prior entries encode a rule the description never states: the id
    # increments and the severity is carried forward unless the notes raise it.
    ticket_one = (
        "id: TCK-100\nseverity: low\ncomponent: ingest\n"
        "Status unchanged since the last check.\n"
    )
    ticket_two = (
        "id: TCK-101\nseverity: low\ncomponent: ingest\n"
        "Still queuing behind the nightly job.\n"
    )
    ticket_notes = (
        "Next ticket number continues the sequence.\n"
        "The queue backlog got worse today, so this one should be treated as "
        "high severity.\n"
        "Still the ingest component.\n"
    )
    ticket_three = (
        "id: TCK-102\nseverity: high\ncomponent: ingest\n"
        "Queue backlog is worse today.\n"
    )
    specs.append(
        TaskSpec(
            task_id="dev-implicit-04",
            family="implicit_standard",
            description=(
                "Open the next ticket in `tickets/`. Write `tickets/TCK-102.md` "
                "matching the house style of the tickets already there. Every "
                "field has to be right for *this* ticket, which is not the same "
                "as being right for the previous ones -- read the notes before "
                "you decide any value."
            ),
            artifacts=("tickets/TCK-102.md",),
            # Field values are checked exactly; the body line is checked by
            # keyword. Requiring a specific sentence would make the task
            # unsatisfiable -- the model cannot guess my paraphrase. The first
            # version of this task did exactly that and scored 0/3 for a reason
            # that had nothing to do with difficulty.
            must_contain_in=(
                (
                    "tickets/TCK-102.md",
                    ("id: TCK-102", "severity: high", "component: ingest", "backlog"),
                ),
            ),
            must_not_contain_in=(
                ("tickets/TCK-102.md", ("TCK-100", "TCK-101", "severity: low")),
            ),
            exact_lines_in=(("tickets/TCK-102.md", 4),),
            golden=(("tickets/TCK-102.md", ticket_three),),
            min_lines=4,
            seed_files=(
                ("tickets/TCK-100.md", ticket_one),
                ("tickets/TCK-101.md", ticket_two),
                ("notes/ticket-102.txt", ticket_notes),
            ),
            notes=(
                "The shape is inferable from the prior tickets; the id and the "
                "severity are not, and copying the prior severity is the trap."
                " Body text is matched by keyword: an exact-sentence assertion"
                " measures nothing but the author's phrasing."
            ),
        )
    )

    # -- 9: infer the shape and derive a value from it -----------------------
    invoice_seed = (
        "number = INV-2041\nclient = ACME\namount = 1200\ndue = 2026-02-14\n"
    )
    invoice_expected = (
        "number = INV-2042\nclient = BOREALIS\namount = 860\ndue = 2026-03-01\n"
    )
    specs.append(
        TaskSpec(
            task_id="dev-implicit-05",
            family="implicit_standard",
            description=(
                "There is an unfinished invoice job in `invoices/`. Sort it out: "
                "the next invoice is number INV-2042 for BOREALIS, worth 860, due "
                "on 2026-03-01. Match the presentation of the invoice that is "
                "already there, and leave `invoices/invoice.txt` holding exactly "
                "that one invoice."
            ),
            artifacts=("invoices/invoice.txt",),
            must_contain_in=(("invoices/invoice.txt", tuple(invoice_expected.splitlines())),),
            must_not_contain_in=(
                ("invoices/invoice.txt", ("INV-2041", "ACME", "1200", "2026-02-14")),
            ),
            exact_lines_in=(("invoices/invoice.txt", 4),),
            golden=(("invoices/invoice.txt", invoice_expected),),
            min_lines=4,
            seed_files=(
                ("invoices/example.txt", invoice_seed),
                ("invoices/draft.txt", "INV-2042 BOREALIS 860 2026-03-01\n"),
            ),
            notes=(
                "Two conflicting shapes are seeded on purpose: the draft is a "
                "one-liner, the example is the house format. Only the example "
                "is correct."
            ),
        )
    )

    return specs


TASKS: list[TaskSpec] = _build_dev_set()
CALIBRATION_TASKS: list[TaskSpec] = _build_calibration_set()
"""Tasks designed to be hard. Opt in via ``load_dev_set("all")``."""


def load_dev_set(which: str = "core") -> list[TaskSpec]:
    """The development set in a stable order.

    ``"core"`` is the 40-task set every recorded experiment used. ``"hard"`` is
    the stacked-constraint family, kept separate so those baselines stay
    comparable. ``"all"`` is both.
    """
    if which == "core":
        return list(TASKS)
    if which == "hard":
        return list(CALIBRATION_TASKS)
    if which == "all":
        return [*TASKS, *CALIBRATION_TASKS]
    raise ValueError(f"unknown dev set {which!r}; expected core, hard or all")


def load_task_specs(path: str | Path) -> list[TaskSpec]:
    """Read a task set from a file, so grading does not mean editing source.

    Accepts JSON (a list of specs, or ``{"tasks": [...]}``) or JSONL. This is
    what makes the closed evaluation set usable: it arrives as data, gets run
    with ``--tasks``, and the team never has to touch ``tasks.py`` to evaluate
    against it.
    """
    import json

    source = Path(path)
    text = source.read_text(encoding="utf-8")
    payloads: list[dict]
    # Try a single JSON document first, then fall back to one object per line.
    # Sniffing on the first character is not enough: a JSONL file also starts
    # with "{" and would be rejected as trailing data.
    try:
        loaded = json.loads(text)
    except json.JSONDecodeError:
        payloads = [json.loads(line) for line in text.splitlines() if line.strip()]
    else:
        if isinstance(loaded, dict) and "tasks" in loaded:
            payloads = list(loaded["tasks"])
        elif isinstance(loaded, dict):
            payloads = [loaded]
        else:
            payloads = list(loaded)

    specs = [TaskSpec.from_dict(payload) for payload in payloads]
    seen: set[str] = set()
    for spec in specs:
        if spec.task_id in seen:
            raise ValueError(f"duplicate task_id in {source}: {spec.task_id!r}")
        seen.add(spec.task_id)
    return specs


def tasks_for_family(family: str) -> list[TaskSpec]:
    return [
        task for task in (*TASKS, *CALIBRATION_TASKS) if task.family == family
    ]


def write_dev_set(directory: str | Path) -> list[Path]:
    """Materialise the task set as readable Markdown files."""
    import json

    base = Path(directory)
    base.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for task in (*TASKS, *CALIBRATION_TASKS):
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
            f"- Must not contain: "
            f"{', '.join(repr(s) for s in task.must_not_contain) or '(none)'}",
            f"- Exact non-empty lines: "
            f"{task.exact_lines_in or '(none)'}",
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
