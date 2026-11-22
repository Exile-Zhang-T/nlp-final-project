# Evaluation Report — Evolutionary Multi-Agent Collaboration System

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Backend: `deepseek` · sandbox: `guarded` · distilled every 0 sub-task(s)

Generated: 2026-10-20T07:15:20.321473+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 8 |
| **Task Completion Rate** | **62.5%** (5/8) |
| **Mean Execution Time** | **19.7397 s** |
| Mean tool calls | 7.88 |
| Mean retries | 1.12 |
| Mean score | 0.8250 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 1 | 100.0% | 8.1289 | 6.00 | 1.00 |
| attempt 2 | 1 | 100.0% | 13.7540 | 8.00 | 1.00 |
| attempt 3 | 1 | 100.0% | 74.7527 | 11.00 | 1.00 |
| attempt 4 | 1 | 0.0% | 15.3309 | 11.00 | 1.00 |
| attempt 5 | 1 | 100.0% | 8.1149 | 5.00 | 2.00 |
| attempt 6 | 1 | 0.0% | 8.7830 | 6.00 | 1.00 |
| attempt 7 | 1 | 100.0% | 21.7137 | 10.00 | 1.00 |
| attempt 8 | 1 | 0.0% | 7.3394 | 6.00 | 1.00 |

Completion rate went from 100.0% on the first attempts to 0.0% on the last: **declined** (-1.0000).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| musique | 8 | 62.5% | 19.7397 | 7.88 | 1.12 |

### Step-budget saturation

Step budget(s) used: 12 tool calls per sub-task.

| Family | Runs that ran out of steps | Share |
|---|---|---|
| musique | 2 of 8 | 25.0% |

> **Budget warning.** `musique` exhausted its step budget in 2 of 8 runs (25.0%). Any completion-rate difference on that family is confounded with the budget: raise `--max-steps` and re-run before attributing it to the toggled variable.

## 5. Failure modes

3 of 8 runs did not succeed, grouped by cause:

| Cause | Count | Example task | Recorded detail |
|---|---|---|---|
| required content missing | 2 | `musique-06` | unmet: contains 'Answer: Fletcher Webster' |
| ran out of steps | 1 | `musique-04` | hit the 12-step budget without finishing |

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
