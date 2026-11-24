# DeepSeek Mid_Test Skill comparison — 2026-11-24

This run compares three configurations on the same Canvas Mid_Test tasks:

1. no canonical Skill;
2. the existing two-skill registry;
3. a temporary registry distilled from the successful no-Skill runs.

All runs used DeepSeek, `deepseek-reasoner` for the Lead,
`deepseek-chat` for workers, Docker, `max_tasks=2`, and fresh work directories.
The evaluation package is local course material and is not copied from the
running workspaces.

## Results

| Arm | Success / 6 | Attempted | Sum of task durations |
| --- | ---: | ---: | ---: |
| No Skill | 3 | 5 | 1,671.28s |
| Existing Skill registry | 1 | 4 | 1,874.29s |
| No-Skill-trajectory distilled registry | 3 | 5 | 3,790.76s |

The existing capability registry reduced completion on this run. Its guidance
encouraged extra verification and correction loops, and the QA agents repeatedly
exhausted their step budgets. This is evidence against activating these Skills
unchanged as a general DeepSeek baseline.

The distilled registry recovered the no-Skill completion count but required
about 2.27 times the task duration. The generated Skill bodies were therefore
too long and promoted repeated polishing rather than a shorter verified path.

## Per-task outcomes

| Task | No Skill | Existing Skill | Distilled Skill |
| --- | --- | --- | --- |
| Software 1 | success, 581.51s | failure, 697.36s | success, 1,207.49s |
| Software 2 | failure, 383.52s | blocked | failure, 1,661.36s |
| Newsroom 1 | failure, 222.51s | failure, 440.78s | failure, 358.36s |
| Newsroom 2 | blocked | blocked | blocked |
| Securities 1 | success, 162.05s | success, 258.30s | success, 236.32s |
| Securities 2 | success, 321.69s | failure, 477.85s | success, 327.23s |

## Engineering findings

- Large DeepSeek tool arguments can hit the 8,192 completion-token limit. The
  implementation now provides `append_file` and instructs native tools to write
  large files in chunks below 6,000 characters.
- Reviewing every small attachment separately produced 26–39 model calls.
  Evidence review now bundles fragments across attachments while preserving
  complete character coverage.
- A checkpoint and a completed artifact can share one target path; the latest
  registration now replaces the earlier checkpoint.
- The no-Skill run produced three successful project directories. The
  distillation tool converted those trajectories into three temporary active
  Skills, but they were not merged into the canonical registry.

## Decision

Do not merge the experimental distilled Skills into `skills/`. Keep DeepSeek as
the default provider, but keep the existing capability Skills out of the default
Mid_Test path until they are shortened and evaluated on DeepSeek-specific
variants. The next experiment should compare Skill bodies of similar length,
not only different content.

Raw results:

- `.eval-work/mid-test-deepseek-no-skill-v3-20261124/`
- `.eval-work/mid-test-deepseek-skill-v3-20261124/`
- `.eval-work/mid-test-deepseek-distilled-v3-20261124/`
