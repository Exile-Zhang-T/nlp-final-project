#!/usr/bin/env python3
"""Build task specs from GSM8K.

GSM8K (Cobbe et al., 2021) is a standard grade-school math benchmark.  Each
problem is seeded as ``problem.txt``; the agent must write exactly one line to
``answer.txt``.  The task is deliberately tool-friendly: a model may use
``run_python`` for arithmetic, but the final answer remains a file artifact.

    python harness/make_gsm8k_tasks.py --count 8 --out /tmp/gsm8k.json
"""

from __future__ import annotations

import argparse
import json
import urllib.parse
from pathlib import Path

API = "https://datasets-server.huggingface.co/rows"
DATASET = "openai/gsm8k"


def fetch(config: str, split: str, offset: int, length: int) -> list[dict]:
    import httpx

    query = urllib.parse.urlencode(
        {
            "dataset": DATASET,
            "config": config,
            "split": split,
            "offset": offset,
            "length": length,
        }
    )
    response = httpx.get(f"{API}?{query}", timeout=60.0)
    response.raise_for_status()
    return [row["row"] for row in response.json()["rows"]]


def final_answer(raw: str) -> str:
    if "####" not in raw:
        raise ValueError("GSM8K answer has no '####' marker")
    return raw.rsplit("####", 1)[1].strip()


def make_task(index: int, row: dict) -> dict:
    answer = final_answer(str(row["answer"]))
    return {
        "task_id": f"gsm8k-{index:04d}",
        "family": "gsm8k",
        "description": (
            "Solve the problem in problem.txt. You may use Python for arithmetic, "
            "but the final artifact must be answer.txt with exactly one line:\n"
            "Answer: <the numeric answer>\n"
            "Do not put the derivation in answer.txt."
        ),
        "seed_contents": {"problem.txt": str(row["question"]).strip()},
        "artifacts": ("answer.txt",),
        "must_contain": [f"Answer: {answer}"],
        "exact_lines_in": {"answer.txt": 1},
        "min_lines": 1,
        "min_bytes": 1,
        "notes": f"gsm8k answer={answer!r}",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=8)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--config", default="main")
    parser.add_argument("--split", default="test")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)

    rows = fetch(args.config, args.split, args.offset, args.count)
    tasks = [
        make_task(i, row)
        for i, row in enumerate(rows, start=args.offset + 1)
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps({"tasks": tasks}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"{len(tasks)} task(s) -> {args.out}")
    for task in tasks:
        print(f"  {task['task_id']:14s} {task['must_contain'][0][:80]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
