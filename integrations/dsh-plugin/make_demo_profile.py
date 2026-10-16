#!/usr/bin/env python3
"""Create (or refresh) the dsh profile the demo runs against.

Why a dedicated profile rather than the desktop one: the desktop app's profile
is managed exclusively by the app, so the CLI refuses to boot it and the demo
cannot be scripted. This one is a plain profile the CLI owns.

It is a composition, not new code:

  dsh-base                              the runtime
  dsh-headless                          so a task can be run and printed
  dsh-experimental-agent-team-profile   dsh's own agent team (Lead + teammates)
  dsh-plugin-agentevo                   this project's memory and evolution

That is the point of the whole integration: the team is dsh's, the memory is
ours, and the frontend is dsh's.

Idempotent: safe to run again after moving the checkout.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

PROFILE = "demo"
BUNDLES = [
    "@deepseek-ai/dsh-base",
    "@deepseek-ai/dsh-headless",
    "@deepseek-ai/dsh-experimental-agent-team-profile",
    "dsh-plugin-agentevo",
]
DSH = (
    "/Applications/DeepSeek Harness.app/Contents/Resources/runtime/cli/bin/dsh"
)


def dsh_home() -> Path:
    override = os.environ.get("DSH_HOME", "").strip()
    return Path(override).expanduser() if override else Path.home() / ".dsh"


def main() -> int:
    plugin = Path(__file__).resolve().parent
    profile = dsh_home() / "profiles" / PROFILE
    profile.mkdir(parents=True, exist_ok=True)

    package = {
        "name": f"dsh-profile-{PROFILE}",
        "private": True,
        "dependencies": {"dsh-plugin-agentevo": f"link:{plugin}"},
        "dsh": {"profile": {"bundles": BUNDLES}},
    }
    (profile / "package.json").write_text(json.dumps(package, indent=2) + "\n")
    (profile / "cordis.patch.yml").write_text(
        "# Demo profile patch layer; every bundle is composed as shipped.\n[]\n"
    )

    # Share the plugin dependency tree with the headless profile: it already
    # has the `link:` installed, so there is no second pnpm install to keep in
    # sync. A missing tree falls back to asking the plugin manager to install.
    shared = dsh_home() / "profiles" / "headless" / "node_modules"
    link = profile / "node_modules"
    if shared.is_dir():
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(os.path.relpath(shared, profile))
    else:  # pragma: no cover - depends on which profiles exist
        print(
            f"no {shared}; run: {DSH} plugin --profile {PROFILE} add {plugin}",
            file=sys.stderr,
        )

    print(f"profile '{PROFILE}' ready at {profile}")
    print(f"  bundles: {', '.join(BUNDLES)}")
    print(f"  try:     {DSH} --profile {PROFILE} --dump-config | grep -c '^- id:'")
    if Path(DSH).exists():
        probe = subprocess.run(
            [DSH, "--profile", PROFILE, "--dump-config"],
            capture_output=True,
            text=True,
        )
        entries = sum(1 for line in probe.stdout.splitlines() if line.startswith("- id:"))
        if entries:
            print(f"  composed {entries} entries (ok)")
        else:
            print(f"  composition failed: {probe.stderr.strip()[:200]}")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
