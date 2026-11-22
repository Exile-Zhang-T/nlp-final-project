# Evaluation Report — Evolutionary Multi-Agent Collaboration System

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Backend: `deepseek` · sandbox: `guarded` · distilled every 0 sub-task(s)

Generated: 2026-10-20T07:34:11.704851+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 24 |
| **Task Completion Rate** | **70.8%** (17/24) |
| **Mean Execution Time** | **13.0812 s** |
| Mean tool calls | 6.92 |
| Mean retries | 1.08 |
| Mean score | 0.8417 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 3 | 100.0% | 11.0566 | 5.67 | 1.00 |
| attempt 2 | 3 | 100.0% | 15.9921 | 6.33 | 0.67 |
| attempt 3 | 3 | 33.3% | 20.8666 | 10.33 | 1.00 |
| attempt 4 | 3 | 66.7% | 13.8028 | 9.33 | 1.00 |
| attempt 5 | 3 | 100.0% | 9.0315 | 5.67 | 1.33 |
| attempt 6 | 3 | 66.7% | 8.6445 | 6.00 | 0.67 |
| attempt 7 | 3 | 100.0% | 15.7333 | 6.33 | 1.67 |
| attempt 8 | 3 | 0.0% | 9.5226 | 5.67 | 1.33 |

Completion rate went from 100.0% on the first attempts to 0.0% on the last: **declined** (-1.0000).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| musique | 24 | 70.8% | 13.0812 | 6.92 | 1.08 |

### Step-budget saturation

Step budget(s) used: 12 tool calls per sub-task.

| Family | Runs that ran out of steps | Share |
|---|---|---|
| musique | 3 of 24 | 12.5% |

> **Budget note.** `musique` touched the step ceiling in 3 of 24 runs (12.5%). Small, but it is still a run whose outcome was decided by the budget rather than by the task.

## 5. Failure modes

7 of 24 runs did not succeed, grouped by cause:

| Cause | Count | Example task | Recorded detail |
|---|---|---|---|
| required content missing | 4 | `musique-06` | unmet: contains 'Answer: Fletcher Webster' |
| ran out of steps | 3 | `musique-03` | hit the 12-step budget without finishing |

## 6. How memory evolved

| Agent | Episodes | Lessons (active) | Lessons (deprecated) | Skills | Families |
|---|---|---|---|---|---|
| agent1 | 8 | 0 | 0 | 0 | musique |

`deprecated` counts lessons that were tried at least the configured
minimum number of times and still underperformed. They are kept on disk
for failure analysis but excluded from retrieval.

## 7. How to reproduce

- Run labels present: `memory-off`
- Memory enabled: [False]
- Raw per-run records are in the metrics JSONL next to this report.
- Re-running with the mock model is deterministic, so the same numbers
  should come back; the real model backend is not deterministic.
