# Evaluation Report — Evolutionary Multi-Agent Collaboration System

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Backend: `deepseek` · sandbox: `guarded` · distilled every 0 sub-task(s)

Generated: 2026-10-20T07:17:45.540062+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 8 |
| **Task Completion Rate** | **50.0%** (4/8) |
| **Mean Execution Time** | **11.9135 s** |
| Mean tool calls | 7.62 |
| Mean retries | 0.75 |
| Mean score | 0.7000 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 1 | 0.0% | 17.5145 | 11.00 | 1.00 |
| attempt 2 | 1 | 100.0% | 9.0203 | 6.00 | 1.00 |
| attempt 3 | 1 | 0.0% | 17.6201 | 11.00 | 1.00 |
| attempt 4 | 1 | 100.0% | 16.4670 | 10.00 | 0.00 |
| attempt 5 | 1 | 100.0% | 6.7488 | 5.00 | 0.00 |
| attempt 6 | 1 | 0.0% | 8.1762 | 6.00 | 1.00 |
| attempt 7 | 1 | 100.0% | 12.4204 | 7.00 | 1.00 |
| attempt 8 | 1 | 0.0% | 7.3405 | 5.00 | 1.00 |

Completion rate went from 0.0% on the first attempts to 0.0% on the last: **flat** (+0.0000).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| musique | 8 | 50.0% | 11.9135 | 7.62 | 0.75 |

### Step-budget saturation

Step budget(s) used: 12 tool calls per sub-task.

| Family | Runs that ran out of steps | Share |
|---|---|---|
| musique | 2 of 8 | 25.0% |

> **Budget warning.** `musique` exhausted its step budget in 2 of 8 runs (25.0%). Any completion-rate difference on that family is confounded with the budget: raise `--max-steps` and re-run before attributing it to the toggled variable.

## 5. Failure modes

4 of 8 runs did not succeed, grouped by cause:

| Cause | Count | Example task | Recorded detail |
|---|---|---|---|
| ran out of steps | 2 | `musique-01` | hit the 12-step budget without finishing |
| required content missing | 2 | `musique-06` | unmet: contains 'Answer: Fletcher Webster' |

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
