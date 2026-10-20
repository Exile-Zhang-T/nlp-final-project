#!/usr/bin/env python3
"""Build task specs from MuSiQue.

MuSiQue (Trivedi et al., TACL 2022) is a compositional multi-hop QA benchmark.
The validation split exposes the gold answer and the supporting paragraphs;
each question carries twenty candidate paragraphs, only a few of which are
needed.

    python harness/make_musique_tasks.py --count 8 --out /tmp/musique.json
"""

from __future__ import annotations

import argparse
import json
import urllib.parse
from pathlib import Path

API = "https://datasets-server.huggingface.co/rows"
DATASET = "dgslibisey/MuSiQue"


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


def make_task(index: int, row: dict) -> dict:
    seeds = {}
    for position, paragraph in enumerate(row["paragraphs"], start=1):
        seeds[f"doc_{position:02d}.md"] = (
            f"# {paragraph['title']}\n\n{paragraph['paragraph_text'].strip()}\n"
        )
    answer = str(row["answer"]).strip()
    return {
        "task_id": f"musique-{index:02d}",
        "family": "musique",
        "description": (
            "Answer this compositional multi-hop question using the documents "
            "in your workspace:\n\n"
            f"{row['question']}\n\n"
            "Only a few of the twenty documents are relevant. "
            "For yes/no answers use lowercase `yes` or `no`. "
            "Write answer.md with exactly one line:\n"
            "Answer: <the answer>"
        ),
        "seed_contents": seeds,
        "artifacts": ("answer.md",),
        "must_contain": [f"Answer: {answer}"],
        "exact_lines_in": {"answer.md": 1},
        "min_lines": 1,
        "min_bytes": 1,
        "notes": (
            f"musique id={row.get('id')} answerable={row.get('answerable')} "
            f"answer={answer!r}"
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=8)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--config", default="default")
    parser.add_argument("--split", default="validation")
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
