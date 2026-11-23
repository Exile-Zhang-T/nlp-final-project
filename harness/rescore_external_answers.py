#!/usr/bin/env python3
"""Rescore saved external-benchmark answer artifacts.

The run log keeps a truncated copy of every produced artifact in
``artifact_samples``.  This script takes a task set and a runs JSONL, then
reports strict completion next to a value-level check on the *same* run.

    python harness/rescore_external_answers.py \
      --tasks /tmp/agentevo-bench/musique.json \
      --runs research/evidence/evidence-external-musique-rescore.runs.jsonl
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agentevo.tasks import load_task_specs  # noqa: E402


def gold_answer(spec) -> str:
    if not spec.must_contain:
        raise ValueError(f"{spec.task_id}: no must_contain criterion")
    value = spec.must_contain[0]
    prefix = "Answer: "
    return value[len(prefix) :] if value.startswith(prefix) else value


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"\s+", " ", text).strip()


def contains_answer(text: str, answer: str) -> bool:
    text, answer = normalise(text), normalise(answer)
    if not text or not answer:
        return False
    pattern = r"(?<!\w)" + re.escape(answer) + r"(?!\w)"
    return bool(re.search(pattern, text))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", required=True, type=Path)
    parser.add_argument("--runs", required=True, type=Path)
    args = parser.parse_args(argv)

    specs = {spec.task_id: spec for spec in load_task_specs(args.tasks)}
    rows = [
        json.loads(line)
        for line in args.runs.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    strict = value = 0
    for row in rows:
        spec = specs.get(row["task_id"])
        if spec is None:
            print(f"MISSING TASK {row['task_id']}")
            continue
        text = "\n".join((row.get("artifact_samples") or {}).values())
        strict_ok = row.get("outcome") == "success"
        value_ok = contains_answer(text, gold_answer(spec))
        strict += strict_ok
        value += value_ok
        print(
            f"{row['task_id']:14s} strict={'yes' if strict_ok else 'no ':3s} "
            f"value={'yes' if value_ok else 'no ':3s} "
            f"artifact={text[:90]!r}"
        )

    print()
    print(f"strict completion: {strict}/{len(rows)}")
    print(f"value-level match: {value}/{len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
