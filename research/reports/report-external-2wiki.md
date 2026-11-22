# Evaluation Report — Evolutionary Multi-Agent Collaboration System

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Backend: `deepseek` · sandbox: `guarded` · distilled every 0 sub-task(s)

Generated: 2026-10-20T07:12:36.942694+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 8 |
| **Task Completion Rate** | **100.0%** (8/8) |
| **Mean Execution Time** | **7.3409 s** |
| Mean tool calls | 4.50 |
| Mean retries | 1.12 |
| Mean score | 1.0000 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 1 | 100.0% | 9.9471 | 5.00 | 1.00 |
| attempt 2 | 1 | 100.0% | 5.6780 | 3.00 | 1.00 |
| attempt 3 | 1 | 100.0% | 6.3986 | 5.00 | 1.00 |
| attempt 4 | 1 | 100.0% | 8.3717 | 6.00 | 1.00 |
| attempt 5 | 1 | 100.0% | 7.1858 | 3.00 | 1.00 |
| attempt 6 | 1 | 100.0% | 8.7186 | 5.00 | 2.00 |
| attempt 7 | 1 | 100.0% | 6.5198 | 5.00 | 1.00 |
| attempt 8 | 1 | 100.0% | 5.9077 | 4.00 | 1.00 |

Completion rate went from 100.0% on the first attempts to 100.0% on the last: **flat** (+0.0000).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| 2wiki | 8 | 100.0% | 7.3409 | 4.50 | 1.12 |

### Step-budget saturation

Step budget(s) used: 12 tool calls per sub-task.

No run exhausted its step budget, so no family's pass rate is being pinned by the budget. Completion rate is therefore a meaningful signal for this run.

## 5. Failure modes

No failed runs were recorded.

## 6. How memory evolved

| Agent | Episodes | Lessons (active) | Lessons (deprecated) | Skills | Families |
|---|---|---|---|---|---|
| agent1 | 8 | 0 | 0 | 0 | 2wiki |

`deprecated` counts lessons that were tried at least the configured
minimum number of times and still underperformed. They are kept on disk
for failure analysis but excluded from retrieval.

## 7. How to reproduce

- Run labels present: `memory-off`
- Memory enabled: [False]
- Raw per-run records are in the metrics JSONL next to this report.
- Re-running with the mock model is deterministic, so the same numbers
  should come back; the real model backend is not deterministic.
