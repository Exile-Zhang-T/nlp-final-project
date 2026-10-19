#!/usr/bin/env python3
"""HotpotQA with the documents deliberately split across agents.

The centralized version of this benchmark has every document in one workspace,
so it cannot test collaboration -- a single agent is strictly better informed
than any team. This version splits the ten documents of each question across
three agents and gives the answering agent **no documents at all**: it can only
read what its teammates published on the task board.

That makes the comparison meaningful in the only way it can be:

* **centralized** — one agent, all ten documents, one answer (55.0% measured);
* **distributed** — three shard agents each digest their share, a fourth answers
  from the digests alone.

The second arm cannot be better than the first by construction; the question is
how much the handoff costs, and whether a structured one keeps it small.

    python harness/make_hotpot_distributed.py --count 8 --shards 3 --out /tmp/hotpot-dist.json
"""

from __future__ import annotations

import argparse
import json

from make_hotpot_tasks import fetch, render_document


def build(count: int, shards: int) -> list[dict]:
    rows = fetch("distractor", "validation", 0, count)
    tasks: list[dict] = []
    for index, row in enumerate(rows, start=1):
        titles = row["context"]["title"]
        sentences = row["context"]["sentences"]
        documents = [
            (f"doc_{position:02d}.md", render_document(title, body))
            for position, (title, body) in enumerate(zip(titles, sentences), start=1)
        ]
        answer = str(row["answer"]).strip()

        shard_ids = []
        for shard in range(shards):
            mine = documents[shard::shards]  # round-robin, so no shard is all noise
            task_id = f"hotpot{index:02d}-shard{shard + 1}"
            shard_ids.append(task_id)
            tasks.append(
                {
                    "task_id": task_id,
                    "family": "hotpot_shard",
                    "assignee": f"agent{shard + 1}",
                    "description": (
                        f"You hold {len(mine)} of the ten documents for a question "
                        "you cannot see in full. Question:\n\n"
                        f"{row['question']}\n\n"
                        "Read your documents and publish what each one says that "
                        "could bear on the question -- titles, names, dates, "
                        "numbers, and which entity connects to which. Be complete "
                        "but compact: your reader has no other source.\n"
                        'Publish it with task_board, action "result", field '
                        '"digest" (do not name a task id -- it defaults to the one '
                        "you hold). Then write digest.md containing the same text."
                    ),
                    "seed_contents": dict(mine),
                    "artifacts": ("digest.md",),
                    "must_contain": [],
                    "min_lines": 3,
                }
            )

        tasks.append(
            {
                "task_id": f"hotpot{index:02d}-answer",
                "family": "hotpot_answer",
                "assignee": f"agent{shards + 1}",
                "depends_on": shard_ids,
                "description": (
                    "You hold no documents. Three teammates have published their "
                    'digests on the shared task board: call task_board with action '
                    '"list" and read every digest field.\n'
                    f"Question:\n\n{row['question']}\n\n"
                    "Answer it from the digests alone. The answer is short.\n"
                    "Write answer.md with exactly one line:\n"
                    "Answer: <the answer>"
                ),
                "seed_contents": {},
                "artifacts": ("answer.md",),
                "must_contain": [f"Answer: {answer}"],
                "min_lines": 1,
            }
        )
    return tasks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=8)
    parser.add_argument("--shards", type=int, default=3)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    tasks = build(args.count, args.shards)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump({"tasks": tasks}, handle, ensure_ascii=False, indent=2)
    print(f"{len(tasks)} task(s) -> {args.out}  ({len(tasks) // (args.shards + 1)} questions)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
