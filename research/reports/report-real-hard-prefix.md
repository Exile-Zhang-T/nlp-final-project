# Evaluation Report — Evolutionary Multi-Agent Collaboration System

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Backend: `deepseek` · sandbox: `guarded` · distilled every 1 sub-task(s)

Generated: 2026-10-15T16:49:54.466639+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 27 |
| **Task Completion Rate** | **88.9%** (24/27) |
| **Mean Execution Time** | **14.9266 s** |
| Mean tool calls | 7.22 |
| Mean retries | 0.63 |
| Mean score | 0.9899 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 6 | 100.0% | 11.5570 | 7.33 | 0.33 |
| attempt 2 | 6 | 100.0% | 20.4370 | 8.50 | 0.67 |
| attempt 3 | 6 | 100.0% | 8.0151 | 5.17 | 0.83 |
| attempt 4 | 6 | 50.0% | 18.8079 | 7.00 | 0.33 |
| attempt 5 | 3 | 100.0% | 16.7053 | 9.00 | 1.33 |

Completion rate went from 100.0% on the first attempts to 100.0% on the last: **flat** (+0.0000).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| constraint_stack | 12 | 100.0% | 6.1495 | 3.83 | 0.25 |
| implicit_standard | 15 | 80.0% | 21.9483 | 9.93 | 0.93 |

### Step-budget saturation

Step budget(s) used: 20 tool calls per sub-task.

No run exhausted its step budget, so no family's pass rate is being pinned by the budget. Completion rate is therefore a meaningful signal for this run.

## 5. Failure modes

3 of 27 runs did not succeed, grouped by cause:

| Cause | Count | Example task | Recorded detail |
|---|---|---|---|
| required content missing | 3 | `dev-implicit-04` | unmet: tickets/TCK-102.md contains 'Queue backlog worsened; treat as high severi |

## 6. How memory evolved

| Agent | Episodes | Lessons (active) | Lessons (deprecated) | Skills | Families |
|---|---|---|---|---|---|
| engineer | 18 | 4 | 0 | 4 | constraint_stack, implicit_standard |
| researcher | 0 | 0 | 0 | 0 | — |
| writer | 0 | 0 | 0 | 0 | — |

`deprecated` counts lessons that were tried at least the configured
minimum number of times and still underperformed. They are kept on disk
for failure analysis but excluded from retrieval.

## 7. How to reproduce

- Run labels present: `memory-on`
- Memory enabled: [True]
- Raw per-run records are in the metrics JSONL next to this report.
- Re-running with the mock model is deterministic, so the same numbers
  should come back; the real model backend is not deterministic.
