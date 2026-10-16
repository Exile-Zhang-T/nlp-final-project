"""Inspect and repair a store of append-only logs.

Reading tolerates a bad line by quarantining it, which keeps the store usable
but leaves the damage in place: the file still contains bytes that will be
skipped (and re-quarantined) on every future load. This is the explicit,
operator-driven counterpart -- it reports what is wrong, and with ``--repair``
rewrites each affected log with only the records that parse.

Repair is not the default on purpose. Dropping a line is a decision about
somebody's data, and the person who owns it should see what would be dropped
before it is dropped.

::

    python -m agentevo.doctor                        # report only
    python -m agentevo.doctor --repair               # rewrite, keeping good lines
    python -m agentevo.doctor --root ~/.agentevo --json

Nothing is deleted: unreadable lines are appended to ``<log>.corrupt`` with the
offset they came from, and the repaired file is written through a temporary
file and an atomic rename, so an interrupted repair leaves the original intact.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from .journal import corrupt_path, iter_logs, scan


def default_root() -> Path:
    override = os.environ.get("AGENTEVO_ROOT", "").strip()
    return Path(override).expanduser() if override else Path.home() / ".agentevo"


@dataclass
class Finding:
    path: str
    records: int
    broken: int
    repaired: bool = False

    @property
    def healthy(self) -> bool:
        return self.broken == 0


def _atomic_write(path: Path, lines: list[str]) -> None:
    """Replace a log without ever leaving a half-written file behind."""
    tmp = path.with_name(path.name + ".repairing")
    with tmp.open("w", encoding="utf-8") as handle:
        handle.write("".join(line + "\n" for line in lines))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def examine(root: Path, *, repair: bool = False) -> list[Finding]:
    findings: list[Finding] = []
    for path in iter_logs(root):
        good, bad = scan(path)
        finding = Finding(path=str(path), records=len(good), broken=len(bad))
        if repair and bad:
            # Preserve the raw material first, then rewrite. Order matters: a
            # crash between the two leaves the bad lines recorded and the log
            # untouched, which is the safe direction.
            for entry in bad:
                with corrupt_path(path).open("a", encoding="utf-8") as handle:
                    handle.write(
                        json.dumps(
                            {
                                "source": path.name,
                                "offset": entry.offset,
                                "error": entry.error,
                                "raw": entry.raw,
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
            _atomic_write(
                path, [json.dumps(record, ensure_ascii=False, sort_keys=True) for record in good]
            )
            finding.repaired = True
        findings.append(finding)
    return findings


def render(findings: list[Finding], *, root: Path) -> str:
    lines = [f"store: {root}", ""]
    if not findings:
        lines.append("no logs found")
        return "\n".join(lines)
    width = max(len(f.path) for f in findings)
    for finding in findings:
        status = "ok" if finding.healthy else f"{finding.broken} unreadable"
        if finding.repaired:
            status += " (repaired)"
        lines.append(f"  {finding.path:<{width}}  {finding.records:6d} records  {status}")
    broken = sum(f.broken for f in findings)
    lines.append("")
    if broken == 0:
        lines.append(f"{len(findings)} log(s), all readable.")
    elif any(f.repaired for f in findings):
        lines.append(
            f"{len(findings)} log(s), {broken} unreadable line(s) moved to "
            "*.corrupt and removed from the logs."
        )
    else:
        lines.append(
            f"{len(findings)} log(s), {broken} unreadable line(s). "
            "Run again with --repair to rewrite the affected logs. "
            "(The reader already skips them; this only stops them being "
            "re-examined on every load.)"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None, help="store root")
    parser.add_argument(
        "--repair",
        action="store_true",
        help="rewrite each affected log with only the lines that parse",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    root = (args.root or default_root()).expanduser()
    if not root.exists():
        print(f"no store at {root}", file=sys.stderr)
        return 1

    findings = examine(root, repair=args.repair)
    if args.json:
        print(
            json.dumps(
                {
                    "root": str(root),
                    "logs": [vars(f) | {"healthy": f.healthy} for f in findings],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(render(findings, root=root))
    # Exit 2 only when something is still wrong after this run, so a script can
    # tell "clean" from "needs attention" -- and a successful --repair counts as
    # clean, because it is.
    outstanding = [f for f in findings if not f.healthy and not f.repaired]
    return 0 if not outstanding else 2


if __name__ == "__main__":  # pragma: no cover - exercised through subprocess
    raise SystemExit(main())
