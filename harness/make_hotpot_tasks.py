#!/usr/bin/env python3
"""Build task specs from HotpotQA, so not every task set is ours.

Everything in `tasks.py` was written by the project being measured, which makes
"our mechanism wins on our tasks" an easy accident. HotpotQA gives three things
that set does not:

* **an external author** — the questions and the gold answers come from the
  dataset, not from us;
* **multi-hop structure** — answering needs two documents, with ten in the
  workspace as distractors;
* **a hard subset** — `level == "hard"` questions where a single hop is not
  enough.

Fetched through the HuggingFace datasets-server HTTP API rather than the
`datasets` library, so this needs nothing but `httpx`.

    python harness/make_hotpot_tasks.py --count 10 --out /tmp/hotpot.json
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse

API = "https://datasets-server.huggingface.co/rows"
DATASET = "hotpotqa/hotpot_qa"


def fetch(config: str, split: str, offset: int, length: int) -> list[dict]:
    import httpx

    query = urllib.parse.urlencode(
        {"dataset": DATASET, "config": config, "split": split,
         "offset": offset, "length": length}
    )
    response = httpx.get(f"{API}?{query}", timeout=60.0)
    response.raise_for_status()
    return [row["row"] for row in response.json()["rows"]]


def render_document(title: str, sentences: list[str]) -> str:
    return f"# {title}\n\n" + " ".join(sentences).strip() + "\n"


def make_task(index: int, row: dict) -> dict:
    titles = row["context"]["title"]
    sentence_lists = row["context"]["sentences"]
    seeds = {
        f"doc_{position:02d}.md": render_document(title, sentences)
        for position, (title, sentences) in enumerate(zip(titles, sentence_lists), start=1)
    }
    answer = str(row["answer"]).strip()
    return {
        "task_id": f"hotpot-{index:02d}",
        "family": "hotpot",
        "description": (
            f"Answer this question using the documents in your workspace:\n\n"
            f"{row['question']}\n\n"
            "Several documents are present and most of them are irrelevant. "
            "Work out which two you need. The answer is short — a name, a date, "
            "a yes/no.\n"
            "Write answer.md with exactly one line:\n"
            "Answer: <the answer>"
        ),
        "seed_contents": seeds,
        "artifacts": ("answer.md",),
        "must_contain": [f"Answer: {answer}"],
        "min_lines": 1,
        "notes": f"hotpot level={row.get('level')} type={row.get('type')} id={row.get('id')}",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--config", default="distractor")
    parser.add_argument("--split", default="validation")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    rows = fetch(args.config, args.split, args.offset, args.count)
    tasks = [make_task(i, row) for i, row in enumerate(rows, start=args.offset + 1)]
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump({"tasks": tasks}, handle, ensure_ascii=False, indent=2)
    print(f"{len(tasks)} task(s) -> {args.out}")
    for task in tasks:
        print(f"  {task['task_id']:14s} {task['must_contain'][0][:70]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
