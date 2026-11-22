# Evaluation Report — Evolutionary Multi-Agent Collaboration System

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Backend: `deepseek` · sandbox: `guarded` · distilled every 1 sub-task(s)

Generated: 2026-10-15T16:56:18.305377+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 27 |
| **Task Completion Rate** | **96.3%** (26/27) |
| **Mean Execution Time** | **13.2784 s** |
| Mean tool calls | 6.52 |
| Mean retries | 0.30 |
| Mean score | 0.9938 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 6 | 100.0% | 10.2256 | 5.83 | 0.50 |
| attempt 2 | 6 | 83.3% | 24.4968 | 8.00 | 0.17 |
| attempt 3 | 6 | 100.0% | 8.9647 | 5.50 | 0.50 |
| attempt 4 | 6 | 100.0% | 11.4267 | 7.00 | 0.17 |
| attempt 5 | 3 | 100.0% | 9.2777 | 6.00 | 0.00 |

Completion rate went from 100.0% on the first attempts to 100.0% on the last: **flat** (+0.0000).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| constraint_stack | 12 | 100.0% | 6.2734 | 4.00 | 0.17 |
| implicit_standard | 15 | 93.3% | 18.8823 | 8.53 | 0.40 |

### Step-budget saturation

Step budget(s) used: 20 tool calls per sub-task.

No run exhausted its step budget, so no family's pass rate is being pinned by the budget. Completion rate is therefore a meaningful signal for this run.

## 5. Failure modes

1 of 27 runs did not succeed, grouped by cause:

| Cause | Count | Example task | Recorded detail |
|---|---|---|---|
| output too short | 1 | `dev-implicit-02` | unmet: entries/week-03.md contains 'two shards'; entries/week-03.md has exactly  |

## 6. How memory evolved

| Agent | Episodes | Lessons (active) | Lessons (deprecated) | Skills | Families |
|---|---|---|---|---|---|
| engineer | 9 | 2 | 0 | 2 | constraint_stack, implicit_standard |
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
