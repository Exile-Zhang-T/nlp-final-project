#!/usr/bin/env python3
"""Build task specs from 2WikiMultiHopQA.

2WikiMultiHopQA is an external, peer-reviewed multi-hop QA benchmark
(Ho et al., COLING 2020).  Each question comes with ten documents and a short
gold answer; answering requires composing information from at least two
documents.

The official dataset files are large, so this script downloads ``dev.json``
once into a caller-supplied cache path and then samples rows.  The generated
tasks use the same file-based contract as the rest of the harness:
``answer.md`` must contain exactly one line, ``Answer: <gold>``.

    python harness/make_2wiki_tasks.py --count 8 --out /tmp/2wiki.json
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

URLS = {
    "dev": "https://huggingface.co/datasets/voidful/2WikiMultihopQA/resolve/main/dev.json",
    "test": "https://huggingface.co/datasets/voidful/2WikiMultihopQA/resolve/main/test.json",
}


def load_rows(path: Path, split: str) -> list[dict]:
    if not path.exists():
        url = URLS[split]
        print(f"downloading {url} -> {path}", file=sys.stderr)
        path.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(url, path)
    return json.loads(path.read_text(encoding="utf-8"))


def render_document(title: str, sentences: list[str]) -> str:
    return f"# {title}\n\n" + " ".join(sentences).strip() + "\n"


def make_task(index: int, row: dict) -> dict:
    seeds = {}
    for position, item in enumerate(row["context"], start=1):
        title, sentences = item[0], item[1]
        seeds[f"doc_{position:02d}.md"] = render_document(title, sentences)
    answer = str(row["answer"]).strip()
    return {
        "task_id": f"2wiki-{index:02d}",
        "family": "2wiki",
        "description": (
            "Answer this multi-hop question using the documents in your workspace:\n\n"
            f"{row['question']}\n\n"
            "Most documents are irrelevant; the answer needs at least two of them. "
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
            f"2wiki type={row.get('type')} id={row.get('_id')} "
            f"answer={answer!r}"
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=8)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--split", choices=sorted(URLS), default="dev")
    parser.add_argument(
        "--data",
        type=Path,
        default=Path("/tmp/agentevo-bench/2wiki-dev.json"),
    )
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)

    rows = load_rows(args.data, args.split)
    selected = rows[args.offset : args.offset + args.count]
    if len(selected) < args.count:
        raise SystemExit(
            f"asked for {args.count} rows at offset {args.offset}, "
            f"but only {len(selected)} are available"
        )
    tasks = [
        make_task(i, row)
        for i, row in enumerate(selected, start=args.offset + 1)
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
