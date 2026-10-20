#!/usr/bin/env python3
"""Recompute the external-benchmark pilot numbers from committed run logs.

The pilot is small (8 tasks per benchmark, one run), but the numbers should
still be reproducible.  This script reads the same evidence files the
experiment record cites and exits non-zero if a count drifts.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"

EXPECTED = {
    "gsm8k": (8, 8),
    "2wiki": (8, 8),
    "musique": (8, 5),
    "musique-preflight": (8, 4),
}


def main() -> int:
    failures = 0
    for name, (expected_runs, expected_successes) in EXPECTED.items():
        path = DOCS / f"evidence-external-{name}.runs.jsonl"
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
    print(f"{len(EXPECTED) - failures}/{len(EXPECTED)} external pilot checks reproduced")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
