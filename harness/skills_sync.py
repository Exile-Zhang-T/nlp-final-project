#!/usr/bin/env python3
"""Synchronize the shared capability registry into a read-only runtime cache."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agentevo.skill_sync import SkillSyncManager  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("sync", "status"))
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--branch", default="main")
    parser.add_argument("--min-interval", type=float, default=60.0)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    manager = SkillSyncManager(
        args.repo,
        args.cache,
        remote=args.remote,
        branch=args.branch,
        min_interval_seconds=args.min_interval,
    )
    state = manager.sync(force=args.force) if args.action == "sync" else manager.status()
    print(json.dumps(state, ensure_ascii=False, indent=2))
    return 0 if state.get("error_type") is None else 1


if __name__ == "__main__":
    raise SystemExit(main())
