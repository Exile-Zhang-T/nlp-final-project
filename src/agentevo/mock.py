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
from typing import Callable

from .llm import Message

EXPLORATION_CYCLE: tuple[int, ...] = (1, 2, 3)
"""Quality levels the agent tries, in order, for an under-practised family."""

LEARNED_QUALITY = 3
"""Quality level used once memory says which one satisfies the criteria."""

MIN_PASSING_QUALITY = 3
"""The lowest quality level that satisfies every task family's criteria."""

NEEDS_EXPLORATION: frozenset[str] = frozenset({"note_taking", "data_extraction"})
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
            return plan[step]
        return _final(f"Produced output for {family} at quality {quality}.")

    return responder


# ---------------------------------------------------------------------------
# planning
# ---------------------------------------------------------------------------
def _plan(family: str, quality: int, messages: list[Message]) -> list[str]:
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

    return [_write("output.md", _notes(quality))]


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
