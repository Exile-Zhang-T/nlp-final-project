# Mid_Test structural rerun — 2026-11-19

> Dated Mid_Test experiment using the scenario runner. For comparison see the [other documented run](mid-test-dynamic-2026-11-18.md). The web workbench has its own intake, membership and recovery paths. [Current architecture](../../docs/multi-group-design.md)

All six Canvas tasks passed in continuous per-scenario runs using the real
HKGAI backend and Docker integration workspaces. Each run created a fresh
working directory; results were not copied from earlier attempts.

| Scenario | Task 1 | Task 2 |
| --- | --- | --- |
| Software engineering | `success` (343.26s) | `success` (1309.67s) |
| Newsroom | `success` (293.82s) | `success` (368.74s) |
| Securities fund | `success` (132.59s) | `success` (552.35s) |

Successful goals reached `goal_finished: success`, passed the project assembly
and integration gate, and emitted `project_delivered` with an output project.

## What changed

- Review evidence now uses a hierarchical task ledger. A parent/final review
  consumes worker review results and integration evidence instead of replaying
  every raw dependency transcript.
- Oversized evidence uses bounded, lossless 48k-character batches with visible
  progress and a hard fragment cap.
- Agents have optional wall-clock deadlines, a 12-search per-task budget, and a
  nudge after repeated searches produce no new results.
- Plans use at most three Mid_Test tasks by default. A builder owns related
  implementation, documentation and packaging work; an independent verifier
  checks the result.
- Integration checks are limited to three, pinned across repair versions, and
  use separate bounded repair budgets from ordinary task execution.
- Replanning can split an oversized failed task without losing its original
  acceptance obligations. Keyed revisions preserve matching existing task IDs.
- Artifact registration accepts a portable package `target`, so verified
  upstream files can be placed at a release path without copying or renaming
  them through ad-hoc shell commands.

## Verification

The repository test suite passed after the changes:

```text
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest tests -q -p no:cacheprovider
```

Raw diagnostics and delivered projects remain under the git-ignored
`.eval-work/` directories. They include the exact `events.jsonl`, task reviews,
tool outputs, integration execution, and final run directories referenced in
the table above.

Run roots:

- `.eval-work/mid-test-software-final6/`
- `.eval-work/mid-test-news-final5/`
- `.eval-work/mid-test-securities-final2/`
