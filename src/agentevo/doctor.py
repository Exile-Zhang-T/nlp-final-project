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
    python -m agentevo.doctor --migrate              # bring logs up to this build's format
    python -m agentevo.doctor --root ~/.agentevo --json

Nothing is deleted: unreadable lines are appended to ``<log>.corrupt`` with the
offset they came from, and the repaired file is written through a temporary
file and an atomic rename, so an interrupted repair leaves the original intact.

There are two distinct kinds of damage and they need different answers:

* **Unreadable lines** -- torn writes and garbage. Skipped by the reader on
  every load, and ``--repair`` moves them aside so they stop being re-examined.
* **Records from a newer build** -- well formed, in a format this build cannot
  interpret. Skipped and counted, never repaired and never rewritten: the fix
  is to upgrade the reader, and rewriting would silently discard the newest
  data in the store. The exit code is non-zero so a script notices.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from .config import ConfigError, Settings
from .journal import corrupt_path, format_version_of, iter_logs, rewrite, scan
from .log import configure_from_settings
from .schema import SCHEMA_VERSION


def default_root() -> Path:
    return Settings.from_env().root


@dataclass
class Finding:
    path: str
    records: int
    broken: int
    version: int = SCHEMA_VERSION
    unsupported: int = 0
    repaired: bool = False
    migrated: bool = False

    @property
    def healthy(self) -> bool:
        return self.broken == 0

    @property
    def readable(self) -> bool:
        """Everything in this log can be interpreted by this build."""
        return self.broken == 0 and self.unsupported == 0


def _quarantine(path: Path, entries) -> None:
    """Preserve raw material before anything rewrites the log.

    Order matters: a crash between the two leaves the bad lines recorded and
    the log untouched, which is the safe direction.
    """
    for entry in entries:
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


def examine(
    root: Path, *, repair: bool = False, migrate: bool = False
) -> list[Finding]:
    findings: list[Finding] = []
    for path in iter_logs(root):
        good, bad, unsupported = scan(path)
        finding = Finding(
            path=str(path),
            records=len(good),
            broken=len(bad),
            version=format_version_of(path),
            unsupported=len(unsupported),
        )
        rewrite_needed = repair and len(bad) > 0
        if migrate and not unsupported and finding.version != SCHEMA_VERSION:
            rewrite_needed = True
        if unsupported:
            # Never rewrite a log that contains records this build cannot read.
            # ``rewrite`` writes back only what ``scan`` returned, so those
            # records would simply be gone -- "repair" would be data loss
            # dressed as maintenance, and they are the newest lines in the
            # store. An unreadable line is safe to quarantine; this is not.
            rewrite_needed = False
        if rewrite_needed:
            if bad:
                _quarantine(path, bad)
            # ``good`` came back from ``scan`` already upgraded, and ``rewrite``
            # re-stamps the envelope, so both operations are the same write.
            rewrite(path, good)
            finding.repaired = bool(bad)
            finding.migrated = finding.version != SCHEMA_VERSION
            finding.version = SCHEMA_VERSION
        findings.append(finding)
    return findings


def render(findings: list[Finding], *, root: Path) -> str:
    lines = [f"store: {root}", ""]
    if not findings:
        lines.append("no logs found")
        return "\n".join(lines)
    width = max(len(f.path) for f in findings)
    for finding in findings:
        parts: list[str] = []
        if finding.broken:
            parts.append(f"{finding.broken} unreadable")
        if finding.unsupported:
            parts.append(f"{finding.unsupported} from a newer build")
        status = "ok" if not parts else ", ".join(parts)
        if finding.repaired:
            status += " (repaired)"
        if finding.migrated:
            status += " (migrated)"
        lines.append(
            f"  {finding.path:<{width}}  {finding.records:6d} records  "
            f"v{finding.version}  {status}"
        )
    broken = sum(f.broken for f in findings)
    stale = sum(f.unsupported for f in findings)
    behind = [f for f in findings if f.version != SCHEMA_VERSION]
    lines.append("")
    if broken == 0 and stale == 0:
        if behind:
            lines.append(
                f"{len(findings)} log(s), all readable, but {len(behind)} still at "
                f"an older format. Run again with --migrate to bring them to "
                f"v{SCHEMA_VERSION}."
            )
            return "\n".join(lines)
        lines.append(f"{len(findings)} log(s), all readable.")
    elif stale:
        lines.append(
            f"{len(findings)} log(s), {stale} record(s) written by a newer build. "
            "They are skipped, not lost, and will not be rewritten -- upgrade "
            "this code before using the store."
        )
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
    parser.add_argument(
        "--migrate",
        action="store_true",
        help=(
            "rewrite logs written in an older format into this build's format; "
            "refuses to touch a log that contains records from a newer build"
        ),
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        # A different exit code from "the store is damaged": these are
        # different problems, and a supervisor should not page the same person
        # for both.
        print(f"configuration error: {exc}", file=sys.stderr)
        return 3
    configure_from_settings(settings)
    root = (args.root or settings.root).expanduser()
    if not root.exists():
        print(f"no store at {root}", file=sys.stderr)
        return 1

    findings = examine(root, repair=args.repair, migrate=args.migrate)
    if args.json:
        print(
            json.dumps(
                {
                    "root": str(root),
                    "schema_version": SCHEMA_VERSION,
                    "logs": [
                        vars(f) | {"healthy": f.healthy, "readable": f.readable}
                        for f in findings
                    ],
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
    outstanding = [
        f for f in findings if (not f.healthy and not f.repaired) or f.unsupported
    ]
    return 0 if not outstanding else 2


if __name__ == "__main__":  # pragma: no cover - exercised through subprocess
    raise SystemExit(main())
