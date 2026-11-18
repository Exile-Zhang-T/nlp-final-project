# Mid_Test Task 1 runs — 2026-11-18

This directory contains the final Task 1 evidence for the three Canvas
`Mid_Test.zip` scenarios. The Canvas archive itself is intentionally not
committed; it is course-provided test material.

## Results

| Scenario | Top-level result | Duration | Successful subtasks |
|---|---|---:|---:|
| Software engineering | `failure` | 949.76s | 4 |
| Newsroom | `failure` | 292.09s | 4 |
| Securities fund | `needs_attention` | 906.17s | 4 |

These are **not** full Mid_Test passes. Task 2 was not completed for any
scenario. The failures were caused by the 20-step sub-task budget, downstream
dependency blocking, and an evidence-review context-budget failure.

## Files

Each scenario directory contains:

- `plan.json`: the Lead's final task graph;
- `tasks.json`: final per-task status and failure details;
- `result.json`: top-level outcome and review;
- `events.jsonl`: planning, execution, retry and acceptance events;
- `experience.jsonl`: experience observations;
- `registry.jsonl`: artifact registration/provenance records;
- `manifest.json`: delivery manifest when tasks produced accepted artifacts;
- `diagnostics.jsonl`: model/tool diagnostics from the final run.

The run used real HKGAI and Docker. Human clarification was supplied by a
reproducible test-driver assumption set; see
`harness/run_mid_test.py` and `docs/mid-test-run-2026-11-18.md`.

Do not treat the presence of a delivery manifest as a successful top-level
goal. Use `result.json` for the final verdict.
