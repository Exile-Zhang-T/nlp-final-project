# Changelog

## [Unreleased]

### DeepSeek routing

- Native and text-action paths now treat `finish_reason=length` as a recoverable
  protocol failure. Fallback text actions use JSON object mode, while file
  writes are bounded to 6000-character chunks so a long document does not
  consume the whole completion budget.
- JSON validation strips optional `null` fields and recovers literal control
  characters before schema validation; required fields still fail closed.
- A successful artifact registration reminds the worker to register remaining
  deliverables and to re-register after later edits.
- Task prompts now carry stable `task_XXX:AC-NN` acceptance IDs, and failed
  reviews can return structured `findings` with artifact, location and
  required_change. URL fetching is bounded to eight calls per task so a verifier
  cannot spend its entire budget re-fetching evidence.
- Final integration review can turn an update to a completed task into a
  dependent repair task without copying the already-satisfied acceptance set
  into the repair scope.

- Both Lead and workers now use the canonical `deepseek-flash` model. Lead
  enables thinking at `reasoning_effort=max`; workers disable thinking.
- Native tool continuations preserve `reasoning_content`, as required by
  DeepSeek when thinking mode and tools are used together. The thinking Lead
  uses `tool_choice=auto`, which the provider requires instead of `required`.
- Search and Fetch now run on the host through DeepSeek's standalone tool APIs,
  keeping Docker network access disabled while returning bounded page evidence.
- A no-progress controller nudges after four low-information calls and stops
  after eight instead of exhausting the full task budget.
- Workbench Skill synchronization is opt-in with `--skills`; the DeepSeek
  baseline no longer injects the known-harmful registry by default.
- DeepSeek usage records cache hit/miss and reasoning tokens, and the default
  request timeout is 180 seconds.

### Group workbench and task execution

- Group creation records the initial roster. Lead always joins; with no selection the service adds engineer, writer and researcher. A generated title follows membership. One Send action supports group text, mentions and attachments; Lead recognizes task requests before execution.
- Initial planning and bounded replanning can invite an existing friend by identity. Creating an identity or adding a skill requires human approval. Groups keep separate runtime state and share a persistent identity directory.
- The host snapshots registered outputs, hands accepted artifacts to dependent tasks and publishes an assembled, integration-checked project with a group notification.
- Live requests recover from transient disconnections. Read-only exploration reminders, retry drafts, task-level deadlines and bounded evidence review address distinct sources of delay.

See the [design history](docs/top-level-design.md) and [historical six-task run](research/reports/mid-test-structural-2026-11-19.md).

### Added

- Lead may set bounded per-task `max_steps`, `context.room_chars` and
  `context.memory_top_k` in a plan. The agent runtime applies the override to
  that task only; missing fields retain scenario defaults and invalid or
  excessive values are rejected by plan validation.
- Review evidence has its own bounded budget (default 160k characters),
  configurable through `run_goal(review_context_chars=...)` and GroupService.

## [0.2.1] - 2026-10-20

### Fixed

- Deduplicated the paper-claim verifier and made duplicate labels a hard
  error; the verifier now reports **72/72 unique claims** instead of counting
  the same assertion twice.
- Reconciled stale statements across the README, architecture, technical
  report and review guide: default-sequential vs optional `parallel`, CI
  coverage, mutation count, and the mock-vs-real report distinction.
- Added `SUBMISSION.md` as the course-facing entry point (four deliverables,
  primary report, verification commands, P0 compliance checklist).
- Marked mock reports as plumbing-only at the top of the generated report, so
  near-zero mock timings cannot be mistaken for real-model performance.
- Corrected the paper abstract's budget-sign wording and clarified that the
  second-model result is a router-boundary check, not a preflight efficacy
  test.

### Verification

- 644 tests pass, 1 skipped.

## [0.2.0] - 2026-10-20

### Added

- Task-aware preflight router: `tool_sequence` families get a t=0 plan;
  `reasoning` families skip it.
- `--stalled-room` placebo: a same-shape, same-length transcript whose every
  line says `blocked; no change; waiting`.
- Kaggle SMS pilot and second-model (`deepseek-chat`) replication.

### Research

- Team-size null survives on the fixed dev set (1/2/3 steps) and HotpotQA.
- Preflight on the dev set: 96.2%; same-day router: 70.0% → 92.5%
  (p≈0.007). It does not transfer to HotpotQA or `deepseek-chat`.
- Stalled transcript: 40/40 (100%) with 2.2 tool calls / 4.6s, versus
  36/40 (90%) and 5.15 calls / 13.2s for the structured sham. The mechanism
  is an action-policy change ("stop exploring; write the artifact"), not a
  progress signal.

### Verification

- 643 tests pass, 1 skipped.
- 52/52 mutations killed.
- `verify_paper_numbers.py` reproduces 79/79 claims as counted at the time
  (the script still counted duplicate labels; fixed in 0.2.1).

## [0.1.1] - 2026-10-20

### Fixed

- Pool two independent 12-step HotpotQA no-plan samples into a 43.75% (35/80)
  baseline for the preflight comparison, instead of comparing a single 40-run
  sample. This is the estimate used by the paper and the verifier.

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

- 642 tests pass, 1 skipped (macOS + optional `mcp`).
- 52/52 hand-written mutations killed.
- `harness/verify_paper_numbers.py` reproduces 54/54 paper claims.

### Known limits

- One hosted model (`deepseek-flash`) for the main results; the local 27B
  replication has a small sample.
- The dev set is eight tasks; the external benchmark is eight HotpotQA
  questions.
- HotpotQA absolute rates depend on the step budget (10 vs 12 steps) and on
  run-to-run variance (~2.5 points); only same-budget controls are comparable.
- Preflight helps short tool-sequencing tasks, not multi-hop reading; a router
  can skip it on reasoning tasks.
