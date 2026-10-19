# Changelog

## [0.1.0] - 2026-10-20

### Added

- A Python multi-agent core with a Lead, task-board DAG, CAS claims, durable
  mailbox, shared room, per-agent workspaces, and a three-layer memory
  (episodes, lessons, skills).
- Path-guarded workspaces plus Seatbelt/Docker/subprocess sandbox backends,
  command approval, and an operator-facing health/doctor entry point.
- A task-level evaluation harness with completion, duration, tool calls,
  retries, token accounting, failure modes, and an ablation mode.
- `--preflight`: a per-family t=0 operating plan, optionally routed to
  `tool_sequence` vs `reasoning` task families.
- Model-written memory distillation, a configurable distillation trigger, a
  consolidation pass, and a `--memory-top-k` retrieval knob.
- CI on every push: pytest plus a mutation subset, with an uploaded mutation
  report.

### Research

- E1 team-size sweep rerun on a fixed, solvable task set: the null survives at
  1/2/3 steps (28.7 vs 25.0, 68.1 vs 73.8, 93.8 vs 96.2).
- HotpotQA forced-distribution experiment: strict 46.2% vs 55.0% centralized;
  value-level 72.5% vs 75.0%. The rubric accounts for 6.2 points of the gap.
- Four-arm memory experiment: real content beats a matched placebo by 13.8
  points; learning vs a frozen copy is +1.9 (p=0.71).
- Model-distilled memory: 76.2%; trigger 1 → 91.2%; frozen hand-picked pair →
  98.8%.
- Per-family preflight: 96.2% on the dev set with no memory; a router keeps the
  dev gain and skips HotpotQA, where the plan does not beat no-plan.

### Verification

- 641 tests pass, 1 skipped (macOS + optional `mcp`).
- 52/52 hand-written mutations killed.
- `harness/verify_paper_numbers.py` reproduces 51/51 paper claims.

### Known limits

- One hosted model (`deepseek-flash`) for the main results; the local 27B
  replication has a small sample.
- The dev set is eight tasks; the external benchmark is eight HotpotQA
  questions.
- The absolute HotpotQA baseline moved by 12.5 points between days; use
  same-day controls.
- Preflight helps short tool-sequencing tasks, not multi-hop reading.
