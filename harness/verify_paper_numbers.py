#!/usr/bin/env python3
"""Recompute every number the paper draft claims, from the committed run logs.

The draft asserts a lot of specific figures. A reader should not have to trust
them, and should not have to guess how they were aggregated -- means or medians,
which runs belong to which arm, whether failures count. So the claims live here
as constants, the aggregation lives here as code, and the evidence lives in
`docs/evidence-*.runs.jsonl`.

    python harness/verify_paper_numbers.py

Exit code 0 means every claim reproduced. 1 means at least one did not.

The `_source` field on each record names the run it came from, which is how the
arm is recovered: the run log itself does not yet record team size.
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def load(name: str) -> list[dict]:
    path = DOCS / f"{name}.runs.jsonl"
    if not path.exists():
        raise SystemExit(f"missing evidence file: {path}")
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]


def load_answer_text() -> list[dict]:
    """Per-answer artefacts saved by the rescoring pass."""
    path = DOCS / "evidence-hotpot-answer-text.jsonl"
    if not path.exists():
        raise SystemExit(f"missing evidence file: {path}")
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]


def load_memory_arms() -> list[dict]:
    path = DOCS / "evidence-memory-arms.runs.jsonl"
    if not path.exists():
        raise SystemExit(f"missing evidence file: {path}")
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]


def rate(rows: list[dict]) -> tuple[int, int, float]:
    ok = sum(1 for row in rows if row["outcome"] == "success")
    return ok, len(rows), (ok / len(rows) if rows else 0.0)


def median_tokens(rows: list[dict]) -> float:
    return statistics.median(
        row["prompt_tokens"] + row["completion_tokens"] for row in rows
    )


def by_source(rows: list[dict], predicate) -> list[dict]:
    return [row for row in rows if predicate(row.get("_source", ""))]


CLAIMS: list[tuple[str, str, float]] = []


def claim(label: str, computed: float, expected: float, tolerance: float = 0.006) -> None:
    CLAIMS.append((label, "computed", computed))
    ok = abs(computed - expected) <= tolerance
    status = "OK  " if ok else "FAIL"
    print(f"{status} {label:52s} {computed:8.3f}  expected {expected:8.3f}")
    if not ok:
        CLAIMS.append(("", "mismatch", 1.0))


def main() -> int:
    # --- 4.3 the four-arm placebo -----------------------------------------
    placebo = load("evidence-placebo")
    claim("4.3 structured sham (sham-*)", rate(by_source(placebo, lambda s: s.startswith("sham-")))[2], 0.900)
    claim("4.3 blank block (blank-*)", rate(by_source(placebo, lambda s: s.startswith("blank-")))[2], 0.775)
    claim("4.3 room off (one-nr-*)", rate(by_source(placebo, lambda s: s.startswith("one-nr-")))[2], 0.575)
    claim("4.3 truncated to 1 char (c1-*)", rate(by_source(placebo, lambda s: s.startswith("c1-")))[2], 0.750)

    # --- 4.4 the guardrail --------------------------------------------------
    e1 = load("evidence-e1-sweep")
    # The single arm at budget 5 spans two file names: reps 2-10 are
    # `b5s-*`, and rep 1 is `bud-5` because it was run during calibration
    # before the naming settled. Counting only `b5s-*` gives 38/72; the full
    # arm is 43/80. The paper quotes the full arm, so the check does too.
    claim(
        "4.4 budget 5, single (b5s-* + bud-5)",
        rate(by_source(e1, lambda s: s.startswith("b5s-") or s == "bud-5.runs.jsonl"))[2],
        0.538,
    )
    claim("4.4 budget 5, team   (b5t-*)", rate(by_source(e1, lambda s: s.startswith("b5t-")))[2], 0.575)
    claim("4.4 budget 3, single (sw-3-1-*)",
          rate(by_source(e1, lambda s: s.startswith("sw-3-1-")))[2], 0.425)
    claim("4.4 budget 3, team   (sw-3-3-*)",
          rate(by_source(e1, lambda s: s.startswith("sw-3-3-")))[2], 0.475)
    claim("4.4 budget 7, single (sw-7-1-*)",
          rate(by_source(e1, lambda s: s.startswith("sw-7-1-")))[2], 0.700)
    claim("4.4 budget 7, team   (sw-7-3-*)",
          rate(by_source(e1, lambda s: s.startswith("sw-7-3-")))[2], 0.625)
    claim("4.4 budget 10, single (sw-10-1-*)",
          rate(by_source(e1, lambda s: s.startswith("sw-10-1-")))[2], 1.000)
    claim("4.4 budget 10, team   (sw-10-3-*)",
          rate(by_source(e1, lambda s: s.startswith("sw-10-3-")))[2], 0.975)

    # --- 4.2 the fan-in -----------------------------------------------------
    fanin = load("evidence-fanin")
    chat = by_source(fanin, lambda s: s.startswith("chat12-") or s == "d12-r.runs.jsonl")
    board = by_source(fanin, lambda s: s.startswith("board12-") or s == "d12s-r.runs.jsonl")
    for label, rows in (("chat", chat), ("board", board)):
        combines = [row for row in rows if row["task_id"] == "dist-total"]
        shards = [row for row in rows if row["task_id"] != "dist-total"]
        ok, total, _ = rate(combines)
        sok, stotal, _ = rate(shards)
        print(f"     fan-in {label}: combiner {ok}/{total}, shard tasks {sok}/{stotal}")
    claim("4.2 combiner, chat", rate([r for r in chat if r["task_id"] == "dist-total"])[2], 0.400)
    claim("4.2 combiner, board", rate([r for r in board if r["task_id"] == "dist-total"])[2], 1.000)
    claim("4.2 shard tasks, chat", rate([r for r in chat if r["task_id"] != "dist-total"])[2], 1.000)

    # --- 4.6 the external benchmark ----------------------------------------
    hotpot = load("evidence-hotpot")
    single = by_source(hotpot, lambda s: s.startswith("hp1-") or s == "hotpot1.runs.jsonl")
    team = by_source(hotpot, lambda s: s.startswith("hp3-"))
    claim("4.6 HotpotQA single", rate(single)[2], 0.550)
    claim("4.6 HotpotQA team=3", rate(team)[2], 0.475)
    print(f"     HotpotQA median tokens: single {median_tokens(single):.0f}, team {median_tokens(team):.0f}")

    # --- 4.7 forced distribution on the same benchmark ----------------------
    dist = load("evidence-hotpot-distributed")
    answers = [row for row in dist if row["task_family"] == "hotpot_answer"]
    shards = [row for row in dist if row["task_family"] == "hotpot_shard"]
    claim("4.7 distributed answers (strict)", rate(answers)[2], 0.4625)
    claim("4.7 distributed shard tasks", rate(shards)[2], 0.983)
    blocked = sum(1 for row in answers if "waiting on" in str(row.get("error")))
    print(f"     answer tasks blocked by a shard: {blocked}/{len(answers)}")

    # Same artefacts, value-level rubric.  This is the secondary metric in
    # §4.7: strip the optional `Answer:` prefix, ignore case, then look for the
    # value.  It removes format penalties but still cannot rescue a wrong value.
    answer_text = load_answer_text()
    for arm, expected in (
        ("single", 0.750),
        ("team3", 0.675),
        ("distributed", 0.725),
    ):
        rows = [row for row in answer_text if row["arm"] == arm]
        claim(f"4.7 {arm} value-level", sum(r["semantic_success"] for r in rows) / 80, expected)
    q1 = [
        row
        for row in answer_text
        if row["task_id"] in ("hotpot-01", "hotpot01-answer")
    ]
    claim(
        "4.7 Q1 strict (all arms)",
        sum(row["strict_success"] for row in q1) / len(q1),
        0.000,
    )
    claim(
        "4.7 Q1 value-level (all arms)",
        sum(row["semantic_success"] for row in q1) / len(q1),
        1.000,
    )

    # --- 4.8 the four-arm memory experiment --------------------------------
    memory_arms = load_memory_arms()
    for arm, expected in (
        ("no-memory", 0.68125),
        ("memory-learn", 0.71875),
        ("placebo", 0.58125),
        ("frozen-real", 0.70000),
    ):
        rows = [row for row in memory_arms if row["arm"] == arm]
        claim(f"4.8 memory {arm}", rate(rows)[2], expected)
    b = [row for row in memory_arms if row["arm"] == "memory-learn"]
    c = [row for row in memory_arms if row["arm"] == "placebo"]
    d = [row for row in memory_arms if row["arm"] == "frozen-real"]
    claim("4.8 memory B-C", rate(b)[2] - rate(c)[2], 0.13750, tolerance=0.008)
    claim("4.8 memory B-D", rate(b)[2] - rate(d)[2], 0.01875, tolerance=0.008)

    failures = sum(1 for label, _, _ in CLAIMS if label == "")
    print()
    print(f"{len(CLAIMS) - failures}/{len(CLAIMS)} claims reproduced")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
