"""A deterministic stand-in for a language model.

The mock exists so the whole loop -- delegation, tool use, verification,
distillation, retrieval -- can be exercised end to end without an API key and
without run-to-run variance. It is a *model of a model*: it follows a fixed
exploration cycle and produces output whose quality depends on which step of
that cycle it is on.

Why this shape:

* The cycle ``(1, 2, 3)`` means roughly one attempt in three satisfies the
  acceptance criteria. A freshly started agent therefore fails, fails, then
  succeeds -- and that success is what distillation has to mine.
* Once a skill or lesson for the family has been recalled, the agent jumps
  straight to the quality level that is known to work. Attempts after warm-up
  are then both successful *and* cheaper, which is the shape the evolution
  curve is supposed to show.

**Honest limitation.** With a mock the improvement is a simulation of the
mechanism, not evidence that a real model learns. It proves the plumbing
(distillation -> retrieval -> prompt injection -> behaviour change) works and
is measurable. Claiming real learning requires the DeepSeek backend.
"""

from __future__ import annotations

import json
import re
from typing import Callable

from .llm import Message
from .tools import FixtureSearchBackend, SearchHit

EXPLORATION_CYCLE: tuple[int, ...] = (1, 2, 3)
"""Quality levels the agent tries, in order, for an under-practised family."""

LEARNED_QUALITY = 3
"""Quality level used once memory says which one satisfies the criteria."""

MIN_PASSING_QUALITY = 3
"""The lowest quality level that satisfies every task family's criteria."""

NEEDS_EXPLORATION: frozenset[str] = frozenset(
    {"note_taking", "data_extraction", "exact_computation"}
)
"""Families where the agent's first instinct is too terse.

For every other family the default approach already satisfies the acceptance
criteria. That split is what makes the comparison meaningful: memory is not
credited for tasks the agent could already do, only for the ones it could not.
"""


def make_responder() -> Callable[[list[Message]], str]:
    """Build a stateful responder suitable for :class:`~agentevo.llm.RuleLLM`."""
    attempts: dict[str, int] = {}

    def responder(messages: list[Message]) -> str:
        system = messages[0].content if messages else ""
        task_message = _latest_task(messages) or ""
        family = _parse_family(task_message)
        is_new_task = len(messages) == 2

        if is_new_task:
            attempts[family] = attempts.get(family, 0) + 1

        attempt = attempts.get(family, 1)
        learned = "[Skill" in system or "[Lesson" in system
        if learned or family not in NEEDS_EXPLORATION:
            quality = LEARNED_QUALITY
        else:
            quality = EXPLORATION_CYCLE[(attempt - 1) % len(EXPLORATION_CYCLE)]

        step = _completed_steps(messages)
        plan = _plan(family, quality, messages)
        if step < len(plan):
            entry = plan[step]
            # A step may be a ready-made reply or a thunk. Thunks matter for the
            # families where a later action has to quote an earlier tool's real
            # output -- for example writing a program's stdout to a file.
            return entry(messages) if callable(entry) else entry
        return _final(f"Produced output for {family} at quality {quality}.")

    return responder


def make_search_backend() -> FixtureSearchBackend:
    """Canned search results covering the retrieval tasks in the dev set.

    A fixture backend keeps the evaluation hermetic and reproducible: the
    retrieval family then exercises the real code path (query -> backend ->
    cited summary) without depending on a third-party site staying up. Swap in
    :class:`~agentevo.tools.DuckDuckGoBackend` for live retrieval.
    """
    return FixtureSearchBackend(
        results={
            "reciprocal rank fusion": [
                SearchHit(
                    "Reciprocal Rank Fusion outperforms Condorcet",
                    "https://plg.uwaterloo.ca/~gvcormac/cormacksigir09-rrf.pdf",
                    "RRF combines rankings by summing 1/(k + rank) across systems.",
                ),
                SearchHit(
                    "Hybrid search with RRF",
                    "https://opensearch.org/docs/latest/search-plugins/hybrid-search/",
                    "RRF needs no score calibration, only the ranks.",
                ),
                SearchHit(
                    "Rank fusion in practice",
                    "https://weaviate.io/blog/hybrid-search-fusion-algorithms",
                    "A default k of 60 is common and rarely worth tuning.",
                ),
            ],
            "cross-encoder": [
                SearchHit(
                    "Cross-encoders for reranking",
                    "https://www.sbert.net/examples/applications/cross-encoder/README.html",
                    "A cross-encoder scores a query and document jointly.",
                ),
                SearchHit(
                    "Reranking trade-offs",
                    "https://www.pinecone.io/learn/series/rag/rerankers/",
                    "More accurate than bi-encoders, and far slower per pair.",
                ),
                SearchHit(
                    "Two-stage retrieval",
                    "https://arxiv.org/abs/1908.10594",
                    "Retrieve cheaply, then rerank the top few hundred.",
                ),
            ],
        },
        default=[
            SearchHit(
                "No fixture for this query",
                "https://example.org/placeholder",
                "Add an entry to the fixture backend to cover this query.",
            )
        ],
    )


# ---------------------------------------------------------------------------
# planning
# ---------------------------------------------------------------------------
PlanEntry = str | Callable[[list[Message]], str]


def _plan(family: str, quality: int, messages: list[Message]) -> list[PlanEntry]:
    if family == "goal_task":
        request = _goal_request(messages)
        deliverables = request.get("deliverables")
        if deliverables and "output_files" not in request:
            # New goal protocol: the host owns artifacts, filenames, versions
            # and delivery. Register by purpose through submit_artifact.
            return [
                _tool(
                    "submit_artifact",
                    {
                        "title": str(title),
                        "content": _goal_output(quality, messages, str(title)),
                    },
                )
                for title in deliverables
            ]
        # Legacy goal protocol: mirror the namespaced output paths.
        return [
            _write(path, _goal_output(quality, messages, path))
            for path in _goal_output_paths(messages)
        ]

    if family == "note_taking":
        return [_write("notes.md", _notes(quality))]

    if family == "data_extraction":
        return [_write("fields.txt", _fields(quality, messages))]

    if family == "source_harvesting":
        return [
            _read("source.md"),
            _write("findings.md", _findings(quality, messages)),
        ]

    if family == "file_editing":
        return [
            _read("draft.txt"),
            _write("edited.txt", _edited(quality, messages)),
        ]

    if family == "code_writing":
        return [
            _write("script.py", _script(quality)),
            _write("report.md", _report(quality)),
        ]

    if family == "multi_step":
        return [
            _write("outline.md", _outline(quality)),
            _write("report.md", _expanded_report(quality)),
        ]

    if family == "code_execution":
        # Three ordered steps, and the third depends on the second having
        # actually run: that is what makes this family evidence for 2.3.
        return [
            _write("solution.py", _solution(quality, messages)),
            _tool("run_python", {"path": "solution.py"}),
            lambda msgs: _write("output.txt", _program_output(quality, msgs)),
        ]

    if family == "retrieval":
        return [
            lambda msgs: _tool("web_search", {"query": _search_query(msgs)}),
            lambda msgs: _write("findings.md", _retrieval_findings(quality, msgs)),
        ]

    if family == "ambiguous_brief":
        # Ask first, then write the brief around whatever the human said. The
        # audience line is the thing the acceptance criteria check, so the
        # document cannot be produced correctly without the answer.
        return [
            _tool(
                "ask_user",
                {
                    "question": "Who is the intended audience for this brief?",
                    "options": ["an engineer", "a product manager"],
                },
            ),
            lambda msgs: _write("brief.md", _brief(quality, msgs)),
        ]

    if family == "exact_computation":
        # The same shape a real model would use: write a tiny script, run it,
        # and copy its stdout. At low quality the script prints a plausible but
        # wrong value, which is exactly the failure a real model makes when it
        # answers a digest from memory instead of computing it.
        return [
            _write("compute.py", _compute_script(quality, messages)),
            _tool("run_python", {"path": "compute.py"}),
            lambda msgs: _write("result.txt", _computed_result(quality, msgs)),
        ]

    if family in ("house_style", "team_convention"):
        # Three steps, and the third one depends on what the first two found:
        # look around, try to read a worked example, then write using either
        # that example or a remembered convention. With neither, the entry is
        # written as prose and fails -- which is the whole point of the family.
        return [
            _tool("list_files", {"path": "."}),
            _tool("read_file", {"path": "example.md"}),
            lambda msgs: _write(
                "interface.md" if family == "team_convention" else "entries.md",
                _house_style_entry(msgs),
            ),
        ]

    return [_write("output.md", _notes(quality))]


def _goal_request(messages: list[Message]) -> dict:
    text = _latest_task(messages) or ""
    _, _, body = text.partition("\n")
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, TypeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _goal_output_paths(messages: list[Message]) -> list[str]:
    payload = _goal_request(messages)
    outputs = payload.get("output_files") if isinstance(payload, dict) else None
    if not isinstance(outputs, dict):
        return ["output.md"]
    paths = [str(path) for path in outputs.values() if isinstance(path, str) and path]
    return paths or ["output.md"]


def _goal_output(quality: int, messages: list[Message], label: str) -> str:
    text = _latest_task(messages) or ""
    task = text.splitlines()[-1][:240]
    bullets = [
        "- The requested deliverable is recorded against the task's declared output path.",
        "- Facts are separated from assumptions; the run directory holds the evidence.",
        "- Acceptance checks are stated explicitly before the result is reported.",
    ]
    return (
        f"# Deliverable\n\n{label}\n\n"
        f"Task context: {task}\n\n"
        + "\n".join(bullets[: max(1, quality)])
        + "\n"
    )


# ---------------------------------------------------------------------------
# content generators (quality controls how much structure is produced)
# ---------------------------------------------------------------------------
def _notes(quality: int) -> str:
    bullets = [
        "- Recall@k measures how often a correct item appears in the top k.",
        "- Latency budgets decide how much recall you can afford.",
        "- Precision matters when downstream steps are expensive.",
        "- Freshness guarantees change how often the index must be rebuilt.",
    ]
    return "# Notes\n\n" + "\n".join(bullets[:quality]) + "\n"


def _fields(quality: int, messages: list[Message]) -> str:
    """Emit exactly the keys the task asked for.

    The keys are read out of the task description ("...covering: a, b, c")
    rather than hard-coded, so the same responder works for paper, dataset,
    model and benchmark variants.
    """
    keys = _required_keys(_latest_task(messages) or "")
    values = {
        "name": "attention-is-all-you-need",
        "author": "Vaswani et al.",
        "year": "2017",
        "task": "machine translation",
        "size": "16000 sentences",
        "license": "CC-BY-4.0",
        "parameters": "65M",
        "metric": "BLEU",
        "split": "test",
    }
    pairs = [f"{key}: {values.get(key, 'unspecified')}" for key in keys]
    return "\n".join(pairs[: max(quality, 1)]) + "\n"


def _findings(quality: int, messages: list[Message]) -> str:
    lines = [
        line.strip()
        for line in _last_tool_output(messages).splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    bullets = [f"- {line}" for line in lines[: max(quality, 1)]]
    while len(bullets) < quality:
        bullets.append("- (no further detail in the source)")
    return "# Findings\n\n" + "\n".join(bullets) + "\n"


def _edited(quality: int, messages: list[Message]) -> str:
    source = _last_tool_output(messages).strip() or "the draft was empty"
    lines = [
        f"Revised: {source}",
        "Change: made the subject explicit instead of implied.",
        "Change: replaced vague wording with a measurable claim.",
        "Change: added the consequence of the problem.",
    ]
    return "\n".join(lines[: max(quality, 1)]) + "\n"


def _script(quality: int) -> str:
    body = [
        '"""Demo script produced by the agent."""',
        "",
        "",
        "def tokenise(text):",
        '    """Split text into lowercased word tokens."""',
        "    return [word.lower() for word in text.split()]",
        "",
        "",
        "def main():",
        '    print(tokenise("Hello World"))',
        "",
        "",
        'if __name__ == "__main__":',
        "    main()",
    ]
    # Lower quality trims the file below the three-line acceptance bar.
    if quality < MIN_PASSING_QUALITY:
        body = body[: max(quality, 1)]
    return "\n".join(body) + "\n"


def _report(quality: int) -> str:
    bullets = [
        "- `tokenise` lowercases and splits on whitespace.",
        "- `main` prints a demonstration so the file is runnable.",
        "- The module has no third-party dependencies.",
    ]
    return "# Report\n\n" + "\n".join(bullets[:quality]) + "\n"


def _outline(quality: int) -> str:
    bullets = [
        "- Data collection and labelling decisions set the ceiling.",
        "- Feature extraction or fine-tuning determines the model.",
        "- Evaluation must be fixed before tuning begins.",
        "- Deployment constraints feed back into model choice.",
    ]
    return "# Outline\n\n" + "\n".join(bullets[:quality]) + "\n"


def _expanded_report(quality: int) -> str:
    sections = [
        "# Report\n",
        "## Data\nCollection and labelling set the ceiling for everything else.\n",
        "## Model\nFeature extraction or fine-tuning decides the achievable accuracy.\n",
        "## Evaluation\nFreeze the metric before tuning, or the numbers are meaningless.\n",
        "## Risks\nKeyword search misses paraphrases and silently rewards exact matches.\n",
    ]
    # Low quality omits the closing Risks section and the body lines, which is
    # exactly what the acceptance criteria are meant to catch.
    if quality < MIN_PASSING_QUALITY:
        return "\n".join(sections[: max(quality, 1)]) + "\n"
    return "\n".join(sections) + "\n"


def _solution(quality: int, messages: list[Message]) -> str:
    """A program matched to the sub-task named in the description.

    Below :data:`MIN_PASSING_QUALITY` the program is written but its `main`
    prints the wrong thing, so the output file fails its per-artifact check --
    which is the point: the criteria inspect the *result of execution*, not the
    mere presence of a file.
    """
    description = _latest_task(messages) or ""
    broken = quality < MIN_PASSING_QUALITY

    if "wordcount" in description:
        body = [
            '"""Word counting demo."""',
            "",
            "def wordcount(text):",
            '    """Return the number of whitespace-separated words."""',
            "    return len(text.split())",
            "",
            "def main():",
            "    print(-1 if BROKEN else wordcount('the cat sat on the mat'))",
        ]
    else:
        body = [
            '"""Fibonacci demo."""',
            "",
            "def fib(n):",
            '    """Return the n-th Fibonacci number, counting from zero."""',
            "    a, b = 0, 1",
            "    for _ in range(n):",
            "        a, b = b, a + b",
            "    return a",
            "",
            "def main():",
            "    print(-1 if BROKEN else fib(10))",
        ]

    body += ["", "", 'if __name__ == "__main__":', "    main()"]
    source = "\n".join(body) + "\n"
    return source.replace("BROKEN", "True" if broken else "False")


def _program_output(quality: int, messages: list[Message]) -> str:
    """Write what the program actually printed, or the failure it hit."""
    raw = _last_tool_output(messages).strip()
    lines = [line for line in raw.splitlines() if line.strip()]
    # The run tools emit a status header first ("exit=0 in 0.01s"). A task that
    # asks for the program's output means its *stdout*, so the header is dropped
    # rather than copied into the artefact.
    if lines and lines[0].startswith(("exit=", "[subprocess]", "[docker]")):
        lines = lines[1:]
    if not lines:
        lines = ["(the command produced no output)"]
    return "\n".join(lines) + "\n"


def _brief(quality: int, messages: list[Message]) -> str:
    """Write the brief around the human's answer, not around a guess."""
    answer = _last_tool_output(messages).strip()
    marker = "human answered:"
    if marker in answer:
        answer = answer.split(marker, 1)[1].strip()
    answer = answer.splitlines()[0].strip() if answer else "unspecified"

    body = [
        "# Brief",
        "",
        f"audience: {answer}",
        "",
        "## Summary",
        "The system retrieves passages, then reranks the top candidates.",
        "",
        "## Why it matters",
        "A two-stage design keeps latency low while preserving relevance.",
    ]
    # Lower quality truncates the document below the four-line bar.
    if quality < MIN_PASSING_QUALITY:
        body = body[: max(quality, 1)]
    return "\n".join(body) + "\n"


def _compute_script(quality: int, messages: list[Message]) -> str:
    """Emit a script that prints the right value, or a wrong one.

    The expected value is read out of the task description so the mock does not
    have to duplicate the computation table.
    """
    description = _latest_task(messages) or ""
    payload = _extract_backtick(description, after="of `") or ""
    broken = quality < MIN_PASSING_QUALITY
    body = [
        '"""Compute the requested value."""',
        "import base64",
        "import hashlib",
        "",
        "",
        "def main():",
    ]
    if "SHA-256" in description:
        body.append(f"    value = hashlib.sha256({payload!r}.encode()).hexdigest()")
    elif "Base64" in description:
        body.append(f"    value = base64.b64encode({payload!r}.encode()).decode()")
    else:
        body.append("    value = str(2 ** 128)")
    if broken:
        # A plausible-looking but incorrect answer.
        body.append("    print('0' * 8 + value[8:])")
    else:
        body.append("    print(value)")
    body += ["", "", 'if __name__ == "__main__":', "    main()"]
    return "\n".join(body) + "\n"


def _computed_result(quality: int, messages: list[Message]) -> str:
    raw = _last_tool_output(messages).strip()
    lines = [line for line in raw.splitlines() if line.strip()]
    if lines and lines[0].startswith(("exit=", "[subprocess]", "[docker]")):
        lines = lines[1:]
    if not lines:
        lines = ["(the command produced no output)"]
    return lines[0] + "\n"


def _extract_backtick(text: str, *, after: str) -> str | None:
    start = text.find(after)
    if start == -1:
        return None
    rest = text[start + len(after) :]
    end = rest.find("`")
    return rest[:end] if end != -1 else None


def _house_style_entry(messages: list[Message]) -> str:
    """Write an entry in the house format -- if the format is actually known.

    Unlike the other families this one reads the *content* of recalled memory:
    the convention lesson names the required keys, and the responder extracts
    them from the system prompt exactly as a model would. That keeps the
    simulation honest -- the behaviour changes because of what the lesson says,
    not merely because some memory was present.
    """
    system = messages[0].content if messages else ""
    known = _convention_keys(system) or _keys_from_example(messages)
    body = ["# Entries", "", "Weekly operations review."]
    for key in sorted(known):
        body.append(f"{key}: filled in for this entry")
    return "\n".join(body) + "\n"


def _convention_keys(system_prompt: str) -> set[str]:
    """Read required keys out of a recalled convention lesson."""
    return {
        match.group(1)
        for match in re.finditer(r"must contain a line starting with `([a-z_]+):`", system_prompt)
    }


def _keys_from_example(messages: list[Message]) -> set[str]:
    """Read the required keys out of a worked example the agent just read."""
    text = _last_tool_output(messages)
    return {
        match.group(1).lower()
        for match in re.finditer(r"^([A-Za-z][A-Za-z0-9_]*)\s*:", text, re.M)
    }


def _search_query(messages: list[Message]) -> str:
    description = _latest_task(messages) or ""
    marker = "Search for '"
    start = description.find(marker)
    if start == -1:
        return description.strip()[:80] or "nlp"
    rest = description[start + len(marker) :]
    end = rest.find("'")
    return rest[:end] if end != -1 else rest.strip()[:80]


def _retrieval_findings(quality: int, messages: list[Message]) -> str:
    """Turn the web_search tool's numbered output into a citable summary.

    The tool renders one block per hit: a numbered title line, an indented URL,
    then an indented snippet. Parsing by that shape keeps each title paired with
    its own URL -- a naive "collect all lines, then zip titles with URLs" gets
    the pairing wrong as soon as a snippet is present.
    """
    raw = _last_tool_output(messages)
    hits = _parse_search_blocks(raw)
    bullets = [
        f"- {title} -- source: {url}" if url else f"- {title}"
        for title, url in hits
    ]
    if not bullets:
        bullets = ["- (search returned nothing usable)"]

    header = "# Findings\n"
    body = bullets[: max(quality, 1)]
    while len(body) < quality:
        body.append("- (no further detail available)")
    return header + "\n" + "\n".join(body) + "\n"


def _parse_search_blocks(raw: str) -> list[tuple[str, str]]:
    """Split the web_search rendering into ``(title, url)`` pairs."""
    hits: list[tuple[str, str]] = []
    title: str | None = None
    url: str | None = None

    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped[0].isdigit() and ". " in stripped[:5]:
            if title is not None:
                hits.append((title, url or ""))
            title = stripped.split(". ", 1)[1]
            url = None
        elif title is not None and url is None and stripped.startswith("http"):
            url = stripped

    if title is not None:
        hits.append((title, url or ""))
    return hits


# ---------------------------------------------------------------------------
# message inspection helpers
# ---------------------------------------------------------------------------
def _latest_task(messages: list[Message]) -> str | None:
    for message in messages:
        if message.role == "user" and message.content.startswith("Task family:"):
            return message.content
    return None


def _parse_family(task_message: str) -> str:
    for line in task_message.splitlines():
        if line.startswith("Task family:"):
            return line.split(":", 1)[1].strip() or "general"
    return "general"


def _required_keys(task_message: str) -> list[str]:
    """Extract the field names listed after ``covering:`` in the description."""
    marker = "covering:"
    index = task_message.find(marker)
    if index == -1:
        return ["name", "author", "year"]
    tail = task_message[index + len(marker) :].split(".")[0]
    return [part.strip() for part in tail.split(",") if part.strip()]


def _completed_steps(messages: list[Message]) -> int:
    """How many tool calls the agent has already issued in this task."""
    return sum(
        1
        for message in messages
        if message.role == "user" and message.content.startswith("Tool ")
    )


def _last_tool_output(messages: list[Message]) -> str:
    for message in reversed(messages):
        if message.role == "user" and message.content.startswith("Tool "):
            _, _, body = message.content.partition(":\n")
            return body
    return ""


# ---------------------------------------------------------------------------
# action rendering
# ---------------------------------------------------------------------------
def _tool(name: str, args: dict) -> str:
    return json.dumps(
        {"thought": f"use {name}", "tool": name, "args": args}, ensure_ascii=False
    )


def _write(path: str, content: str) -> str:
    return _tool("write_file", {"path": path, "content": content})


def _read(path: str) -> str:
    return _tool("read_file", {"path": path})


def _final(text: str) -> str:
    return json.dumps({"thought": "done", "final": text}, ensure_ascii=False)
