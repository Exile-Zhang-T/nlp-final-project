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

## Rejected checkpoint experiment

A third parallel run tested automatic artifact checkpoints at roughly one
quarter and two thirds of each task budget. The change was reverted because the
parallel validation did not support it.

| Mid_Test task | Result | Duration |
| --- | --- | ---: |
| Software 1 | failure | 1393.10s |
| Newsroom 1 | failure | 428.76s |
| Securities 1 | success | 249.39s |
| Securities 2 | failure | 701.60s |

Only **1/4 attempted tasks** passed. Software regressed from 779.40s to
1393.10s, and checkpoint prompts did not prevent malformed final reviews or
factual verification failures. The experimental controller, tests, and runtime
hooks were removed; the committed baseline remains the evidence-compaction
version.

Raw root:

- `.eval-work/mid-test-ds-checkpoint-20261124-parallel/`

## Rejected output-budget experiment

A fourth parallel run increased Chat Completions `max_tokens` to 32768 and
added a 6000-character schema limit for file-write content. Runtime diagnosis
showed that some failures did reach `finish_reason=length` at the old 8192-token
limit, but the larger request budget did not improve parallel completion.

| Mid_Test task | Result | Duration |
| --- | --- | ---: |
| Software 1 | failure | 253.79s |
| Newsroom 1 | failure | 292.33s |
| Securities 1 | success | 364.14s |
| Securities 2 | failure | 316.13s |

Only **1/4 attempted tasks** passed. Malformed native calls persisted, software
failed faster without producing artifacts, and the larger output ceiling did
not address the underlying model/tool-call instability. The `max_tokens`,
`finish_reason`, and schema-limit experiment was reverted.

Raw root:

- `.eval-work/mid-test-ds-output-budget-20261124-parallel/`

## Adopted native-to-text fallback

A fifth parallel run kept native function calls as the primary path and fell
back once to the same model's JSON-text action format after a native parse
failure.

| Mid_Test task | Result | Duration |
| --- | --- | ---: |
| Software 1 | success | 801.89s |
| Software 2 | failure | 832.89s |
| Newsroom 1 | failure | 352.16s |
| Securities 1 | success | 221.26s |
| Securities 2 | failure | 495.96s |

The fallback triggered **once** and reduced recorded malformed-action failures
from the previous run, but did not eliminate them. Its clearest benefit was
software task 1, which changed from failure to a complete project delivery with
QA and final integration passing.

Newsroom task 1 had all four worker tasks marked successful. The overall run
failed because final integration feedback caused the Lead to modify an already
completed task, and the host rejected that plan as
`completed task task_002 is immutable`. This is a separate control-plane bug,
not a content-generation failure.

Decision: keep the native-to-text fallback. The next architectural fix is to
convert changes to completed tasks after final integration review into new
dependent repair tasks.

Raw root:

- `.eval-work/mid-test-ds-native-fallback-20261124-parallel/`

## Protocol and repair-scope run

A sixth parallel run tested the completed-task repair conversion plus a
stricter recovery path for malformed or truncated DeepSeek responses.

| Mid_Test task | Result | Duration |
| --- | --- | ---: |
| Software 1 | failure | 1264.21s |
| Newsroom 1 | failure | 263.75s |
| Securities 1 | success | 201.22s |

The repair conversion removed the immutable-task error, but it exposed the next
scope problem: a closing task could inherit the old task's full evidence
obligations. A seventh run added bounded 6000-character write chunks,
`finish_reason=length` detection, JSON-object mode for text fallback, optional
`null` normalization and a reminder to re-register artifacts after edits.

| Mid_Test task | Result | Duration |
| --- | --- | ---: |
| Software 1 | failure | 868.28s |
| Newsroom 1 | failure | 390.27s |
| Securities 1 | success | 281.94s |

The protocol fixes removed parser failures from the software and news runs, and
securities completed the full researched proposal with integration checks.
One malformed native call still appeared in the securities run, so this does
not eliminate the class of failure. The changes did not raise the overall pass
count by themselves:

- Software produced a working application and tests, but the follow-up evidence
  and browser/interface verification still exhausted the task budget.
- Newsroom produced a sourced brief and both channel drafts. Independent
  fact-checking found five corrections; the repair loop applied most of C2–C7
  but missed one exact C1 assertion, so the final gate correctly rejected the
  package.
- A task with a large acceptance matrix can still spend its budget on
  presentation polish after the useful artifact exists.

The correct next architecture is not to weaken review. It is to pass a
structured acceptance matrix and a machine-readable correction list into each
repair task, split research/drafting/verification at channel or check-group
boundaries, and require a deterministic post-edit scan before re-submission.

Raw roots:

- `.eval-work/mid-test-ds-integration-repair-20261124-parallel/`
- `.eval-work/mid-test-ds-protocol-scope-20261125-parallel/`
- `.eval-work/mid-test-ds-final-protocol-20261125-parallel/`

## Structured acceptance and fetch-budget run

An eighth parallel run used stable `AC-NN` IDs, machine-readable review
findings and an eight-URL-per-task fetch ceiling. Each process ran the first
Mid_Test goal for its scenario so these three tests were independent.

| Mid_Test task | Result | Duration |
| --- | --- | ---: |
| Software 1 | failure | 1084.36s |
| Newsroom 1 | success | 497.49s |
| Securities 1 | success | 229.48s |

This is **2/3 successful first-goal runs**, up from the preceding structured
protocol run's 1/3. Newsroom used the strict path as intended: the
fact-checker found C1–C6 in the drafts, the final gate rejected the uncorrected
package, the editor repaired and re-registered the files, and the final review
passed. Securities also passed its complete first goal.

Software still failed. Its final review was not vague: it returned two
structured findings, C1 for a hand-written transcript that did not match the
captured smoke output, and C2 for a smoke script with no assertions. The app,
38-test suite and basic run logs existed, but the evidence contract was not
satisfied before the repair budget expired. This is a remaining evidence
authenticity problem, not a malformed-tool-call problem.

Raw root:

- `.eval-work/mid-test-ds-fetch-budget-20261125-parallel/`

## Repair-graph run

The next run inspected the full repair path after a strict final review. The
host now adds a dependency when a new repair task cites an accepted artifact:
the resulting newsroom repair tasks depended on both the drafting task and the
fact-check task, instead of seeing only filenames in prose.

A follow-up three-process run also injected the final review's bounded findings
into the repair task description. Its results were:

| Mid_Test task | Result | Duration |
| --- | --- | ---: |
| Software 1 | failure | 1447.56s |
| Newsroom 1 | success | 232.30s |
| Newsroom 2 | failure | 237.73s |
| Securities 1 | failure | 439.07s |

The newsroom test again showed that strict verification can catch substantive
source defects; this is intended. The software and securities failures now
point to evidence/citation quality and task budget rather than immutable-task
or missing-dependency errors. The repair-graph result is therefore a structural
improvement, not a claim that every scenario passes.

Raw root:

- `.eval-work/mid-test-ds-repair-feedback-20261125-parallel/`

