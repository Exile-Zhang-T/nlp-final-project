"""Re-score saved answer artefacts without re-running the model.

The harness validates answers with the task's ``must_contain`` strings, and
those comparisons are byte-exact.  That is the right default for a reproducible
benchmark, but it also means an answer such as ``Answer: No`` fails a criterion
written as ``Answer: no`` even though the question was answered correctly.

This script reads the episode journals that every run already writes, extracts
the saved ``answer.md`` sample, and reports both:

* the strict outcome recorded by the harness, and
* a case-insensitive rescoring of the same artefact.

The second number is an analysis aid, not a replacement for the primary
metric.  It exists to separate "the model did not know" from "the model did not
match the casing of a rubric".

Examples
--------

    python harness/rescore_answers.py \
        --tasks /tmp/hotpot.json --tasks /tmp/hotpot-dist.json \
        --arm single=/tmp/hotpot1 --arm 'single=/tmp/hp1-*' \
        --arm 'team3=/tmp/hp3-*' --arm 'distributed=/tmp/hpd-*' \
        --expected single=80 --expected team3=80 --expected distributed=80

Arm globs may expand to files; only paths that contain ``episodes.jsonl`` are
used, so ``hp1-*`` can safely match the report and JSONL files next to the
work directories.
"""

from __future__ import annotations

import argparse
import glob
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable


def load_criteria(paths: Iterable[str]) -> dict[str, tuple[str, ...]]:
    """Map task id -> substrings that a successful answer must contain."""
    criteria: dict[str, tuple[str, ...]] = {}
    for raw in paths:
        payload = json.loads(Path(raw).read_text(encoding="utf-8"))
        tasks = payload["tasks"] if isinstance(payload, dict) else payload
        for task in tasks:
            criteria[task["task_id"]] = tuple(task.get("must_contain", ()))
    return criteria


def as_text(sample: object) -> str:
    """Episode samples are normally strings; tolerate the odd null/bytes."""
    if sample is None:
        return ""
    if isinstance(sample, bytes):
        return sample.decode("utf-8", errors="replace")
    return str(sample)


def semantic_match(answer: object, required: Iterable[str]) -> bool:
    """Case-insensitive value match over the saved answer text.

    The rubric strings are written as ``Answer: <value>``.  Comparing the
    whole string makes ``Answer: Yes`` fail ``Answer: yes``, and makes
    ``Answer: 4,000 (3,677 seated)`` fail ``Answer: 3,677 seated`` even though
    both contain the requested value.  Strip the optional ``Answer:`` prefix
    from both sides before comparing; everything else remains a substring
    check, so a wrong value still fails.
    """
    required = tuple(required)
    if not required:
        return False
    text = as_text(answer)
    if not text.strip():
        return False
    low = _without_answer_prefix(text).lower()
    return all(
        _without_answer_prefix(str(needle)).lower() in low for needle in required
    )


def _without_answer_prefix(text: str) -> str:
    return re.sub(r"^\s*answer\s*:\s*", "", text, flags=re.IGNORECASE)


def read_arm(patterns: Iterable[str], families: set[str]) -> list[dict]:
    """Read matching episode journals, de-duplicating repeated files."""
    seen_files: set[Path] = set()
    records: list[dict] = []
    for pattern in patterns:
        for match in glob.glob(pattern):
            root = Path(match)
            if not root.is_dir():
                continue
            for journal in root.glob("**/episodes.jsonl"):
                resolved = journal.resolve()
                if resolved in seen_files:
                    continue
                seen_files.add(resolved)
                for line in journal.read_text(encoding="utf-8").splitlines():
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if record.get("task_family") in families:
                        record = dict(record)
                        try:
                            record["_journal"] = str(journal.relative_to("/tmp"))
                        except ValueError:
                            record["_journal"] = str(journal)
                        records.append(record)
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tasks",
        action="append",
        required=True,
        help="task JSON containing task_id and must_contain (repeatable)",
    )
    parser.add_argument(
        "--arm",
        action="append",
        required=True,
        metavar="NAME=GLOB",
        help="arm name and a path/glob to its work directory (repeatable)",
    )
    parser.add_argument(
        "--expected",
        action="append",
        default=[],
        metavar="NAME=N",
        help="expected number of answer tasks for an arm, including blocked ones",
    )
    parser.add_argument(
        "--family",
        default="hotpot,hotpot_answer",
        help=(
            "comma-separated task families to keep "
            "(default: hotpot,hotpot_answer; the single/team runs use the "
            "first, the distributed runs the second)"
        ),
    )
    parser.add_argument(
        "--out",
        help="optional JSONL with one row per answer attempt",
    )
    args = parser.parse_args()

    criteria = load_criteria(args.tasks)
    expected = {}
    for item in args.expected:
        name, _, value = item.partition("=")
        if not name or not value.isdigit():
            parser.error(f"--expected wants NAME=N, got {item!r}")
        expected[name] = int(value)

    arms: dict[str, list[str]] = defaultdict(list)
    for item in args.arm:
        name, sep, pattern = item.partition("=")
        if not sep or not name or not pattern:
            parser.error(f"--arm wants NAME=GLOB, got {item!r}")
        arms[name].append(pattern)

    families = {part.strip() for part in args.family.split(",") if part.strip()}
    rows: list[dict] = []
    for name, patterns in arms.items():
        records = read_arm(patterns, families)
        strict = sum(1 for r in records if r.get("outcome") == "success")
        semantic = sum(
            1
            for r in records
            if semantic_match(
                (r.get("artifact_samples") or {}).get("answer.md"),
                criteria.get(r.get("task_id"), ()),
            )
        )
        total = expected.get(name, len(records))
        blocked = max(0, total - len(records))
        strict_rate = strict / total if total else 0.0
        semantic_rate = semantic / total if total else 0.0
        print(
            f"{name:12s} episodes={len(records):3d} expected={total:3d} "
            f"blocked={blocked:2d} strict={strict:3d}/{total:<3d} "
            f"({strict_rate:6.1%}) case-insensitive={semantic:3d}/{total:<3d} "
            f"({semantic_rate:6.1%})"
        )
        for record in records:
            answer = (record.get("artifact_samples") or {}).get("answer.md")
            rows.append(
                {
                    "arm": name,
                    "task_id": record.get("task_id"),
                    "agent_id": record.get("agent_id"),
                    "outcome": record.get("outcome"),
                    "answer": as_text(answer),
                    "strict_success": record.get("outcome") == "success",
                    "semantic_success": semantic_match(
                        answer, criteria.get(record.get("task_id"), ())
                    ),
                    "started_at": record.get("started_at"),
                    "source": record.get("_journal"),
                }
            )

    if args.out:
        Path(args.out).write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
            encoding="utf-8",
        )
        print(f"wrote {len(rows)} rows -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
