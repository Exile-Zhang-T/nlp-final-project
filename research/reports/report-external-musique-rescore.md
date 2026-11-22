# Evaluation Report — Evolutionary Multi-Agent Collaboration System

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Backend: `deepseek` · sandbox: `guarded` · distilled every 0 sub-task(s)

Generated: 2026-10-20T07:24:19.158753+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 8 |
| **Task Completion Rate** | **75.0%** (6/8) |
| **Mean Execution Time** | **11.7522 s** |
| Mean tool calls | 7.25 |
| Mean retries | 0.75 |
| Mean score | 0.8500 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 1 | 100.0% | 9.8144 | 6.00 | 0.00 |
| attempt 2 | 1 | 100.0% | 13.8306 | 8.00 | 1.00 |
| attempt 3 | 1 | 0.0% | 21.6270 | 11.00 | 1.00 |
| attempt 4 | 1 | 100.0% | 12.2630 | 9.00 | 1.00 |
| attempt 5 | 1 | 100.0% | 8.5991 | 6.00 | 1.00 |
| attempt 6 | 1 | 100.0% | 8.9589 | 6.00 | 1.00 |
| attempt 7 | 1 | 100.0% | 10.2703 | 6.00 | 0.00 |
| attempt 8 | 1 | 0.0% | 8.6543 | 6.00 | 1.00 |

Completion rate went from 100.0% on the first attempts to 0.0% on the last: **declined** (-1.0000).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| musique | 8 | 75.0% | 11.7522 | 7.25 | 0.75 |

### Step-budget saturation

Step budget(s) used: 12 tool calls per sub-task.

| Family | Runs that ran out of steps | Share |
|---|---|---|
| musique | 1 of 8 | 12.5% |

> **Budget note.** `musique` touched the step ceiling in 1 of 8 runs (12.5%). Small, but it is still a run whose outcome was decided by the budget rather than by the task.

## 5. Failure modes

2 of 8 runs did not succeed, grouped by cause:

| Cause | Count | Example task | Recorded detail |
|---|---|---|---|
| ran out of steps | 1 | `musique-03` | hit the 12-step budget without finishing |
| required content missing | 1 | `musique-08` | unmet: contains 'Answer: European integration' |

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
