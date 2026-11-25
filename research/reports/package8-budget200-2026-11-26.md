# Package 8 goal-budget validation — 2026-11-26

This run validates the goal-wide step-budget pool on the Canvas
Lost-and-Found Log task. It is a task-level result, not evidence that the full
final test set passes.

## Configuration

| Setting | Value |
| --- | --- |
| Model | `deepseek-flash` |
| Lead mode | thinking enabled, `reasoning_effort=max` |
| Worker mode | thinking disabled |
| Shared Skill registry | off |
| Parallel tasks | 1 |
| Goal step ceiling | 200 |
| Ordinary task allocation | 60 |
| Observed task count | 2: `dev`, then independent `qa` |
| Work directory | `.eval-work/package8-budget200-20261126` |

## Outcome

The application implementation passed. The final goal failed because the
independent QA report did not satisfy its own evidence contract.

| Task | Owner | Result | Allocated | Used |
| --- | --- | --- | ---: | ---: |
| Lost-and-found application and tests | `dev` | success | 60 | 36 |
| Independent verification and repair | `qa` | failure after two repairs | 45 | 21 |

The goal used **109 of 200 steps**, leaving 91. The run took 973.99 seconds.
The failure was therefore not caused by exhausting the new budget.

## What passed

- A standard-library-only persistent lost-and-found application was produced.
- The application test suite passed 20/20.
- The QA harness passed 25/25 checks, including ISO-date validation.
- The application remained unmodified while QA repaired its own verification
  artifacts.
- The shared pool funded two sequential QA attempts after the initial
  implementation task.

## Remaining failure

The final reviewer rejected the QA report on five concrete evidence defects:

1. The captured transcript did not contain the exact unittest and harness
   command lines.
2. A report block described a Python file read as a shell `head` command.
3. The `/tmp` evidence claim was contradicted by the cleanup sequence in the
   transcript.
4. The AC-02 report row did not cite the newly captured ISO-date output.
5. An invalid `--data` path result was claimed without captured evidence and
   was not guaranteed by the harness error handling.

These are verification-report authenticity and traceability defects, not
application behavior or budget defects.

## Evidence

- Goal result:
  `.eval-work/package8-budget200-20261126/package8/metrics/goals/a5e2a63ef9bb460282eb2cdea0c1eec4/result.json`
- Budget snapshot:
  `.eval-work/package8-budget200-20261126/package8/metrics/goals/a5e2a63ef9bb460282eb2cdea0c1eec4/goal-budget.json`
- Event log:
  `.eval-work/package8-budget200-20261126/package8/metrics/goals/a5e2a63ef9bb460282eb2cdea0c1eec4/events.jsonl`
- Harness summary:
  `.eval-work/package8-budget200-20261126/summary.json`
