"""The health check a supervisor runs: ``python -m agentevo.health``.

Exits 0 when the store is usable and 2 when it is not, so ``launchd``,
``systemd``, or a shell script can decide without parsing anything. ``--json``
prints the document from :func:`agentevo.export.health` for a monitoring
system; the default prints a short table for a person.

::

    python -m agentevo.health                     # report, exit 0 or 2
    python -m agentevo.health --json              # machine-readable
    python -m agentevo.health --prometheus        # scrape format
    python -m agentevo.health --runs research/evidence/report-real.runs.jsonl

An unusable configuration exits 3 rather than 2: "the store is damaged" and
"these settings cannot be read" are different problems with different owners,
and collapsing them into one code makes a supervisor page the wrong person.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import ConfigError, Settings
from .export import health, prometheus
from .log import configure_from_settings


def render(document: dict) -> str:
    lines = [
        f"store:    {document['root']}",
        f"schema:   v{document['schema_version']}",
        f"ok:       {'yes' if document['ok'] else 'NO'}",
        "",
    ]
    lines.append("settings:")
    width = max(len(key) for key in document["settings"])
    for key, value in document["settings"].items():
        lines.append(f"  {key:<{width}}  {value}")
    lines.append("")
    if document["logs"]:
        lines.append("logs:")
        for entry in document["logs"]:
            damage = []
            if entry["unreadable"]:
                damage.append(f"{entry['unreadable']} unreadable")
            if entry["unsupported"]:
                damage.append(f"{entry['unsupported']} from a newer build")
            lines.append(
                f"  {entry['path']}  {entry['records']} records  "
                f"v{entry['version']}  {', '.join(damage) if damage else 'ok'}"
            )
    else:
        lines.append("logs:     none")
    if document["agents"]:
        lines.append("")
        lines.append("agents:")
        for entry in document["agents"]:
            lines.append(
                f"  {entry['agent_id']:<12} {entry['episodes']:5d} episodes  "
                f"{entry['lessons_active']:3d} active / "
                f"{entry['lessons_deprecated']:3d} retired lessons  "
                f"{entry['skills_total']:3d} skills"
            )
    totals = document["totals"]
    lines.append("")
    lines.append(
        f"runs:     {totals['runs']} recorded, "
        f"{totals['success']} succeeded "
        f"({totals['completion_rate']:.1%})"
        if totals["runs"]
        else "runs:     no run log given (--runs <path>)"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None, help="store root")
    parser.add_argument("--runs", type=Path, default=None, help="run log to summarise")
    parser.add_argument("--json", action="store_true", help="machine-readable")
    parser.add_argument(
        "--prometheus", action="store_true", help="exposition format for a scraper"
    )
    args = parser.parse_args(argv)

    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 3
    configure_from_settings(settings)

    root = (args.root or settings.root).expanduser()
    if not root.exists():
        print(f"no store at {root}", file=sys.stderr)
        return 2

    # Building either document can fail on the *run log* rather than on the
    # store: `read_records` is strict on purpose, so a torn line or a record
    # from a newer build raises instead of quietly shrinking the report. That
    # is right for the reader and wrong as a crash -- a health check that dies
    # with a traceback has told its supervisor nothing it can act on.
    try:
        if args.prometheus:
            sys.stdout.write(prometheus(root=root, settings=settings, runs=args.runs))
            return 0
        document = health(root=root, settings=settings, runs=args.runs)
    except ValueError as exc:
        print(f"the run log cannot be read: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(document, ensure_ascii=False, indent=2))
    else:
        print(render(document))
    return 0 if document["ok"] else 2


if __name__ == "__main__":  # pragma: no cover - exercised through subprocess
    raise SystemExit(main())
