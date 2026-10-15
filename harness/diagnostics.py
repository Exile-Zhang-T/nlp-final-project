#!/usr/bin/env python3
"""Print what this deployment can actually do, right now.

Answers the question a reviewer should ask first: *given this machine, which
capabilities are live and which are merely implemented?* In particular it
reports whether the container backend is usable, because that is the
difference between "isolation by convention" and "isolation by construction".

Usage::

    python harness/diagnostics.py
    python harness/diagnostics.py --json
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agentevo import __version__  # noqa: E402
from agentevo.hitl import describe_channels  # noqa: E402
from agentevo.sandbox import describe_backends  # noqa: E402
from agentevo.tasks import TASKS  # noqa: E402
from agentevo.tools import tool_inventory  # noqa: E402


def collect() -> dict:
    return {
        "agentevo_version": __version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "tools": tool_inventory(),
        "sandboxes": describe_backends(),
        "human_channels": describe_channels(),
        "dev_set": {
            "tasks": len(TASKS),
            "families": sorted({spec.family for spec in TASKS}),
        },
    }


def render(data: dict) -> str:
    lines = [
        f"agentevo {data['agentevo_version']}  ·  python {data['python']}  ·  {data['platform']}",
        "",
        "TOOLS",
    ]
    for tool in data["tools"]:
        flags = [
            label
            for key, label in (
                ("needs_network", "network"),
                ("needs_human", "human"),
                ("writes_externally", "external"),
            )
            if tool[key]
        ]
        lines.append(f"  {tool['name']:14s} {'/'.join(flags) or '-':22s} {tool['summary']}")

    lines += ["", "SANDBOX BACKENDS"]
    for backend in data["sandboxes"]:
        status = "available" if backend["available"] else "unavailable"
        extra = ""
        if backend["name"] == "docker" and backend["available"]:
            extra = " (image present)" if backend.get("image_present") else " (image missing)"
        lines.append(f"  {backend['name']:12s} {status}{extra}")
        lines.append(f"               isolation: {backend['isolation']}")

    lines += ["", "HUMAN CHANNELS"]
    for channel in data["human_channels"]:
        lines.append(f"  {channel['name']:12s} {channel['behaviour']}")

    lines += [
        "",
        "DEV SET",
        f"  {data['dev_set']['tasks']} tasks across {len(data['dev_set']['families'])} families",
        f"  {', '.join(data['dev_set']['families'])}",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    data = collect()
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print(render(data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
