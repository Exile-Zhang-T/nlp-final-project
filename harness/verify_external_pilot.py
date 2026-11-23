#!/usr/bin/env python3
"""Recompute the external-benchmark pilot numbers from committed run logs.

The pilot is small (8 tasks per benchmark, one run; MuSiQue also has a
3-repeat check), but the numbers should still be reproducible.  This script
reads the same evidence files the experiment record cites and exits non-zero
if a count drifts.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "research" / "evidence"

EXPECTED = {
    "gsm8k": (8, 8),
    "2wiki": (8, 8),
    "musique": (8, 5),
    "musique-preflight": (8, 4),
    "musique-rescore": (8, 6),
    "musique-3x": (24, 17),
}

VALUE_EXPECTED = {
    "musique-rescore": (8, 7),
    "musique-3x": (24, 21),
}


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"\s+", " ", text).strip()


def contains_answer(text: str, answer: str) -> bool:
    text, answer = normalise(text), normalise(answer)
    if not text or not answer:
        return False
    return bool(
        re.search(r"(?<!\w)" + re.escape(answer) + r"(?!\w)", text)
    )


def main() -> int:
    failures = 0
    for name, (expected_runs, expected_successes) in EXPECTED.items():
        path = EVIDENCE / f"evidence-external-{name}.runs.jsonl"
        if not path.exists():
            print(f"FAIL {name}: missing {path}")
            failures += 1
            continue
        rows = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        successes = sum(1 for row in rows if row.get("outcome") == "success")
        ok = (
            len(rows) == expected_runs
            and successes == expected_successes
        )
        print(
            f"{'OK  ' if ok else 'FAIL'} {name:18s} "
            f"{successes}/{len(rows)} (expected "
            f"{expected_successes}/{expected_runs})"
        )
        if not ok:
            failures += 1

    gold_path = EVIDENCE / "external-musique-gold.json"
    gold = (
        json.loads(gold_path.read_text(encoding="utf-8"))
        if gold_path.exists()
        else {}
    )
    for name, (expected_runs, expected_value) in VALUE_EXPECTED.items():
        path = EVIDENCE / f"evidence-external-{name}.runs.jsonl"
        if not path.exists():
            print(f"FAIL {name}: missing {path}")
            failures += 1
            continue
        rows = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        value = sum(
            contains_answer(
                "\n".join((row.get("artifact_samples") or {}).values()),
                gold.get(row["task_id"], ""),
            )
            for row in rows
        )
        ok = len(rows) == expected_runs and value == expected_value
        print(
            f"{'OK  ' if ok else 'FAIL'} {name + ' value':18s} "
            f"{value}/{len(rows)} (expected "
            f"{expected_value}/{expected_runs})"
        )
        if not ok:
            failures += 1

    checks = len(EXPECTED) + len(VALUE_EXPECTED)
    print(f"{checks - failures}/{checks} external pilot checks reproduced")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
