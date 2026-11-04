"""Run a free-text goal with HKGAI; writes plan, task evidence and final review."""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agentevo import HKGAILLM, build_scenario, ConsoleChannel, UnavailableChannel
from agentevo.goals import ClarificationRequired, PlanError


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--goal", help="natural-language goal")
    source.add_argument("--goal-file", type=Path, help="UTF-8 goal text")
    parser.add_argument("--input", type=Path, action="append", default=[], help="explicit text attachment (repeatable)")
    parser.add_argument("--work-dir", type=Path, default=Path(".eval-work/goals"))
    parser.add_argument("--parallel", type=int, default=3)
    parser.add_argument("--max-tasks", type=int, default=12)
    parser.add_argument("--max-steps", type=int, default=12)
    parser.add_argument("--max-replans", type=int, default=2, help="bounded feedback decisions; 0 disables replanning")
    args = parser.parse_args(argv)
    try:
        goal = args.goal if args.goal is not None else args.goal_file.read_text(encoding="utf-8-sig")
        inputs = {}
        for path in args.input:
            if path.name.casefold() in {p.casefold() for p in inputs}:
                parser.error("input attachment filenames must be distinct")
            inputs[path.name] = path.read_text(encoding="utf-8-sig")
        # Always create a new run: never clear a caller's existing workspace.
        base = args.work_dir / (datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8])
        with build_scenario(base, clean=False, lead_llm=HKGAILLM(),
                llm_factory=lambda name: HKGAILLM(), max_steps=args.max_steps,
                with_web_tools=False, allow_network=False,
                human=ConsoleChannel() if sys.stdin.isatty() else UnavailableChannel()) as scenario:
            result = scenario.run_goal(goal, inputs=inputs, parallel=args.parallel, max_tasks=args.max_tasks,
                max_replans=args.max_replans,
                on_event=lambda event: print(f"[v{event['version']}] {event['message']}", flush=True))
        print(f"Outcome: {result.outcome}\nEvidence: {result.directory}\nReview: {result.review['detail']}")
        return 0 if result.outcome == "success" else (2 if result.outcome == "needs_attention" else 1)
    except ClarificationRequired as exc:
        print(f"Clarification needed: {exc}", file=sys.stderr)
        return 2
    except (PlanError, OSError, ValueError) as exc:
        print(f"Cannot run goal: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
