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


def load_memory_model() -> list[dict]:
    path = DOCS / "evidence-memory-model.runs.jsonl"
    if not path.exists():
        raise SystemExit(f"missing evidence file: {path}")
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]


def load_preflight() -> list[dict]:
    path = DOCS / "evidence-memory-preflight.runs.jsonl"
    if not path.exists():
        raise SystemExit(f"missing evidence file: {path}")
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]


def load_preflight_hotpot() -> list[dict]:
    path = DOCS / "evidence-memory-preflight-hotpot.runs.jsonl"
    if not path.exists():
        raise SystemExit(f"missing evidence file: {path}")
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]

def load_hotpot_baseline12() -> list[dict]:
    path = DOCS / "evidence-hotpot-baseline12.runs.jsonl"
    if not path.exists():
        raise SystemExit(f"missing evidence file: {path}")
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]

def load_preflight_chat() -> list[dict]:
    path = DOCS / "evidence-memory-preflight-chat.runs.jsonl"
    if not path.exists():
        raise SystemExit(f"missing evidence file: {path}")
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]


def load_sms_pilot() -> list[dict]:
    path = DOCS / "evidence-sms-pilot.runs.jsonl"
    if not path.exists():
        raise SystemExit(f"missing evidence file: {path}")
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]


def load_placebo_stalled() -> list[dict]:
    path = DOCS / "evidence-placebo-stalled.runs.jsonl"
    if not path.exists():
        raise SystemExit(f"missing evidence file: {path}")
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]


def load_preflight_router() -> list[dict]:
    path = DOCS / "evidence-memory-preflight-router.runs.jsonl"
    if not path.exists():
        raise SystemExit(f"missing evidence file: {path}")
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]


def load_preflight_chat() -> list[dict]:
    path = DOCS / "evidence-memory-preflight-chat.runs.jsonl"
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
    stalled = load_placebo_stalled()
    claim("4.3 stalled transcript", rate(stalled)[2], 1.000)
    claim(
        "4.3 stalled - structured sham",
        rate(stalled)[2] - rate(by_source(placebo, lambda s: s.startswith("sham-")))[2],
        0.100,
        tolerance=0.008,
    )
    sham_rows = by_source(placebo, lambda s: s.startswith("sham-"))
    claim(
        "4.3 stalled mean tools",
        statistics.mean(row["num_tool_calls"] for row in stalled),
        2.20,
        tolerance=0.10,
    )
    claim(
        "4.3 sham mean tools",
        statistics.mean(row["num_tool_calls"] for row in sham_rows),
        5.15,
        tolerance=0.10,
    )
    claim(
        "4.3 stalled prompt median",
        statistics.median(row["prompt_tokens"] for row in stalled),
        3171,
        tolerance=50,
    )
    claim(
        "4.3 sham prompt median",
        statistics.median(row["prompt_tokens"] for row in sham_rows),
        5985.5,
        tolerance=50,
    )

    # --- 4.1 team size on the fixed, solvable dev set ----------------------
    e1 = load("evidence-e1-fixed")
    for arm, expected in (
        ("single-b1", 0.2875),
        ("team-b1", 0.2500),
        ("single-b2", 0.68125),
        ("team-b2", 0.7375),
        ("single-b3", 0.9375),
        ("team-b3", 0.9625),
    ):
        rows = [row for row in e1 if row["arm"] == arm]
        claim(f"4.1 fixed task set {arm}", rate(rows)[2], expected)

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

    # --- 4.8 the model distiller ------------------------------------------
    model_memory = load_memory_model()
    for arm, expected in (
        ("model-learn", 0.76250),
        ("model-learn-t1", 0.91250),
        ("model-learn-top1", 0.75000),
        ("model-frozen", 0.98750),
        ("model-consolidated", 0.68750),
    ):
        rows = [row for row in model_memory if row["arm"] == arm]
        claim(f"4.8 {arm}", rate(rows)[2], expected)
    learn = [row for row in model_memory if row["arm"] == "model-learn"]
    learn_t1 = [row for row in model_memory if row["arm"] == "model-learn-t1"]
    frozen = [row for row in model_memory if row["arm"] == "model-frozen"]
    claim("4.8 model t1 - learn", rate(learn_t1)[2] - rate(learn)[2], 0.1500, tolerance=0.008)
    claim("4.8 model frozen - learn", rate(frozen)[2] - rate(learn)[2], 0.2250, tolerance=0.008)

    # --- 4.8 preflight: a plan without any memory --------------------------
    preflight = load_preflight()
    for arm, expected in (
        ("preflight-single", 0.8500),
        ("preflight-split-v1", 0.8500),
        ("preflight-split-v2", 0.9625),
    ):
        rows = [row for row in preflight if row["arm"] == arm]
        claim(f"4.8 {arm}", rate(rows)[2], expected)
    single = [row for row in preflight if row["arm"] == "preflight-single"]
    split = [row for row in preflight if row["arm"] == "preflight-split-v2"]
    claim(
        "4.8 preflight split - single",
        rate(split)[2] - rate(single)[2],
        0.1125,
        tolerance=0.008,
    )
    hotpot_preflight = load_preflight_hotpot()
    for arm, expected in (
        ("hotpot-preflight-ungrounded", 0.3750),
        ("hotpot-preflight-grounded", 0.4750),
    ):
        rows = [row for row in hotpot_preflight if row["arm"] == arm]
        claim(f"4.8 {arm}", rate(rows)[2], expected)
    ungrounded = [
        row for row in hotpot_preflight if row["arm"] == "hotpot-preflight-ungrounded"
    ]
    grounded = [
        row for row in hotpot_preflight if row["arm"] == "hotpot-preflight-grounded"
    ]
    claim(
        "4.8 hotpot grounded - ungrounded",
        rate(grounded)[2] - rate(ungrounded)[2],
        0.1000,
        tolerance=0.008,
    )
    router = load_preflight_router()
    for arm, expected in (
        ("dev-no-plan", 0.7000),
        ("dev-preflight-auto", 0.9250),
        ("hotpot-no-plan", 0.4250),
        ("hotpot-preflight-auto", 0.3750),
    ):
        rows = [row for row in router if row["arm"] == arm]
        claim(f"4.8 router {arm}", rate(rows)[2], expected)
    dev_plain = [row for row in router if row["arm"] == "dev-no-plan"]
    dev_auto = [row for row in router if row["arm"] == "dev-preflight-auto"]
    hp_plain = [row for row in router if row["arm"] == "hotpot-no-plan"]
    hp_auto = [row for row in router if row["arm"] == "hotpot-preflight-auto"]
    claim("4.8 router dev gain", rate(dev_auto)[2] - rate(dev_plain)[2], 0.2250, tolerance=0.008)
    claim("4.8 router hotpot delta", rate(hp_auto)[2] - rate(hp_plain)[2], -0.0500, tolerance=0.008)
    chat = load_preflight_chat()
    for arm, expected in (
        ("chat-dev-no-plan", 1.0000),
        ("chat-dev-preflight", 1.0000),
        ("chat-hard-no-plan", 0.6250),
        ("chat-hard-preflight", 0.6250),
        ("chat-hard80-no-plan", 0.6250),
        ("chat-hard80-preflight", 0.6250),
    ):
        rows = [row for row in chat if row["arm"] == arm]
        claim(f"4.8 {arm}", rate(rows)[2], expected)
    chat_dev_plain = [row for row in chat if row["arm"] == "chat-dev-no-plan"]
    chat_dev_pre = [row for row in chat if row["arm"] == "chat-dev-preflight"]
    chat_hard_plain = [row for row in chat if row["arm"] == "chat-hard-no-plan"]
    chat_hard_pre = [row for row in chat if row["arm"] == "chat-hard-preflight"]
    claim("4.8 chat dev delta", rate(chat_dev_pre)[2] - rate(chat_dev_plain)[2], 0.0, tolerance=0.008)
    claim("4.8 chat hard delta", rate(chat_hard_pre)[2] - rate(chat_hard_plain)[2], 0.0, tolerance=0.008)
    chat_hard80_plain = [row for row in chat if row["arm"] == "chat-hard80-no-plan"]
    chat_hard80_pre = [row for row in chat if row["arm"] == "chat-hard80-preflight"]
    claim(
        "4.8 chat hard80 delta",
        rate(chat_hard80_pre)[2] - rate(chat_hard80_plain)[2],
        0.0,
        tolerance=0.008,
    )
    sms = load_sms_pilot()
    sms_plain = [row for row in sms if row["arm"] == "sms-no-plan"]
    sms_pre = [row for row in sms if row["arm"] == "sms-preflight-auto"]
    claim("4.8 sms no-plan", rate(sms_plain)[2], 0.6667, tolerance=0.01)
    claim("4.8 sms preflight-auto", rate(sms_pre)[2], 0.5000, tolerance=0.01)
    claim("4.8 sms delta", rate(sms_pre)[2] - rate(sms_plain)[2], -0.1667, tolerance=0.01)
    chat_hard80_plain = [row for row in chat if row["arm"] == "chat-hard80-no-plan"]
    chat_hard80_pre = [row for row in chat if row["arm"] == "chat-hard80-preflight"]
    claim("4.8 chat hard80 delta", rate(chat_hard80_pre)[2] - rate(chat_hard80_plain)[2], 0.0, tolerance=0.008)
    hotpot_baseline12 = load_hotpot_baseline12()
    claim("4.8 hotpot baseline 12-step", rate(hotpot_baseline12)[2], 0.4500)
    claim(
        "4.8 hotpot grounded - baseline12",
        rate(grounded)[2] - rate(hotpot_baseline12)[2],
        0.0250,
        tolerance=0.008,
    )
    claim(
        "4.8 hotpot ungrounded - baseline12",
        rate(ungrounded)[2] - rate(hotpot_baseline12)[2],
        -0.0750,
        tolerance=0.008,
    )
    hotpot_no_plan12 = hotpot_baseline12 + hp_plain
    claim("4.8 hotpot no-plan pooled12", rate(hotpot_no_plan12)[2], 0.4375)
    claim(
        "4.8 hotpot grounded - pooled12",
        rate(grounded)[2] - rate(hotpot_no_plan12)[2],
        0.0375,
        tolerance=0.008,
    )
    claim(
        "4.8 hotpot ungrounded - pooled12",
        rate(ungrounded)[2] - rate(hotpot_no_plan12)[2],
        -0.0625,
        tolerance=0.008,
    )
    chat = load_preflight_chat()
    for arm, expected in (
        ("chat-dev-no-plan", 1.0000),
        ("chat-dev-preflight", 1.0000),
        ("chat-hard-no-plan", 0.6250),
        ("chat-hard-preflight", 0.6250),
        ("chat-hard80-no-plan", 0.6250),
        ("chat-hard80-preflight", 0.6250),
    ):
        rows = [row for row in chat if row["arm"] == arm]
        claim(f"4.8 {arm}", rate(rows)[2], expected)

    failures = sum(1 for label, _, _ in CLAIMS if label == "")
    print()
    print(f"{len(CLAIMS) - failures}/{len(CLAIMS)} claims reproduced")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
