# DeepSeek Evidence Compaction Mid_Test — 2026-11-24

This run validates the workflow hardening introduced after the
`deepseek-flash` role-routing commit. The comparison uses the same three Canvas
scenarios, no canonical Skills, DeepSeek Search/Fetch on the host, and one task
closure per scenario at a time.

## Configurations

| Arm | Research | Progress control | Skill registry |
| --- | --- | --- | --- |
| Before compaction | DeepSeek Search/Fetch, full body in tool message | enabled | off |
| After compaction | DeepSeek Search/Fetch, full body in workspace evidence file; compact message index | enabled | off |

Both runs used commit `14d4407` plus the evidence-compaction working tree.
The scenarios ran in three independent processes with `--parallel 1`.

## Results

| Mid_Test task | Before | After | After duration |
| --- | --- | --- | ---: |
| Software 1 | failure | failure | 779.40s |
| Newsroom 1 | success | success | 406.89s |
| Newsroom 2 | failure | failure | 493.98s |
| Securities 1 | success | success | 224.61s |
| Securities 2 | failure | failure | 246.70s |

Success remains **2/5 attempted tasks**, but the failures moved from missing
research access to bounded execution/verification budgets.

## Efficiency

- Sum of attempted-task durations fell from **3287.38s** to **2151.58s**, a
  **34.5% reduction**.
- Software task 1 fell from **1310.46s** to **779.40s**.
- Newsroom task 2 fell from **834.01s** to **493.98s**.
- Securities task 2 fell from **443.98s** to **246.70s**.
- HTTP failures fell from **14** to **2**.
- Search calls fell from **86** to **40**; Fetch calls fell from **106** to
  **40**.
- The no-progress controller produced **7 nudges** and **2 hard stops**.

## Evidence sizes

Moving page bodies out of the tool message reduced representative review
payloads:

- Newsroom task 1: about 272k → 73k characters.
- Securities task 1: about 254k → 63k characters.
- Software task 1: about 143k–279k → 132k characters.

The reduction is substantial but some executions still grow beyond 200k when
multiple retries accumulate. The next target is an acceptance matrix that sends
only evidence referenced by unmet criteria.

## Remaining failures

- Software QA still enters low-information verification loops; no-progress stops
  them early, but the verification deliverable is not always produced.
- Newsroom fact-checking often exhausts its 25-step budget after a large claim
  table.
- Securities task 2 can spend its full 30–60-step research budget before
  registering a partial deliverable.

## Decision

Keep host-side DeepSeek research and evidence compaction. The change improves
runtime and removes the previous search outage, but it is not sufficient to
raise task success by itself. The next architecture change should introduce a
structured acceptance matrix and an earlier checkpoint-submission rule.

Raw roots:

- `.eval-work/mid-test-ds-research-progress-20261124-parallel/`
- `.eval-work/mid-test-ds-evidence-compact-20261124-parallel/`

