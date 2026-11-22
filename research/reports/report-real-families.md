# Evaluation Report — Evolutionary Multi-Agent Collaboration System

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Backend: `deepseek` · sandbox: `subprocess` · distilled every 1 sub-task(s)

Generated: 2026-10-15T16:31:10.934540+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 60 |
| **Task Completion Rate** | **100.0%** (60/60) |
| **Mean Execution Time** | **14.7852 s** |
| Mean tool calls | 5.40 |
| Mean retries | 0.50 |
| Mean score | 1.0000 |

Per run label:

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 30 | 100.0% | 16.9820 | 5.93 | 0.53 |
| memory-on | 30 | 100.0% | 12.5885 | 4.87 | 0.47 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

**memory-off**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 6 | 100.0% | 15.6782 | 5.00 | 0.50 |
| attempt 2 | 6 | 100.0% | 20.3712 | 6.83 | 0.67 |
| attempt 3 | 6 | 100.0% | 15.9912 | 6.33 | 0.33 |
| attempt 4 | 6 | 100.0% | 14.5816 | 6.00 | 0.33 |
| attempt 5 | 6 | 100.0% | 18.2877 | 5.50 | 0.83 |

Completion rate went from 100.0% on the first attempts to 100.0% on the last: **flat** (+0.0000).

**memory-on**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 6 | 100.0% | 16.8838 | 5.83 | 0.33 |
| attempt 2 | 6 | 100.0% | 12.0729 | 5.00 | 0.33 |
| attempt 3 | 6 | 100.0% | 9.9227 | 3.83 | 1.17 |
| attempt 4 | 6 | 100.0% | 12.9011 | 5.17 | 0.17 |
| attempt 5 | 6 | 100.0% | 11.1619 | 4.50 | 0.33 |

Completion rate went from 100.0% on the first attempts to 100.0% on the last: **flat** (+0.0000).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| house_style | 30 | 100.0% | 14.9085 | 5.40 | 0.37 |
| team_convention | 30 | 100.0% | 14.6620 | 5.40 | 0.63 |

## 4. Ablation: memory off vs memory on

| Metric | memory OFF | memory ON | Difference |
|---|---|---|---|
| Runs | 30 | 30 | — |
| Completion rate | 100.0% | 100.0% | +0.0000 |
| Mean duration (s) | 16.9820 | 12.5885 | -4.3935 |
| Mean tool calls | 5.93 | 4.87 | -1.07 |
| Mean retries | 0.53 | 0.47 | -0.07 |
| Runs where memory fired | 0 (0.0%) | 12 (40.0%) | — |
| Mean items recalled | 0.00 | 1.20 | — |

A positive completion-rate difference means the memory-enabled run did
better on the same task set. A negative duration difference means it was
faster. If both differences are near zero, that is a finding worth
reporting rather than hiding: it would mean the retrieved experience was
not useful on this task set.

> **Recall coverage warning.** Memory handed the agent something on only 12 of 30 memory-on runs (40.0%). On every other run the two arms were the *same condition*, so a gap in completion rate or in cost between them cannot be attributed to memory. Read the per-task rows in the raw JSONL before drawing a conclusion.

## 4b. Probe tasks — the subset that carries the signal

These tasks cannot be passed from the agent's own workspace or prompt; success requires cross-task experience. Everything else in the set is the baseline.

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 6 | 100.0% | 18.4765 | 5.67 | 0.83 |
| memory-on | 6 | 100.0% | 12.1025 | 5.00 | 0.33 |

Probe outcomes are identical across arms (`memory-off` 6/6, `memory-on` 6/6), so the toggled variable made no difference on the tasks it was supposed to affect.

## 5. Failure modes

No failed runs were recorded.

## 6. How memory evolved

| Agent | Episodes | Lessons (active) | Lessons (deprecated) | Skills | Families |
|---|---|---|---|---|---|
| engineer | 18 | 6 | 0 | 3 | house_style, team_convention |
| researcher | 9 | 6 | 0 | 3 | team_convention |
| writer | 3 | 0 | 0 | 0 | team_convention |

`deprecated` counts lessons that were tried at least the configured
minimum number of times and still underperformed. They are kept on disk
for failure analysis but excluded from retrieval.

## 7. How to reproduce

- Run labels present: `memory-off`, `memory-on`
- Memory enabled: [False, True]
- Raw per-run records are in the metrics JSONL next to this report.
- Re-running with the mock model is deterministic, so the same numbers
  should come back; the real model backend is not deterministic.
