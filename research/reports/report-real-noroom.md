# Evaluation Report — Evolutionary Multi-Agent Collaboration System

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Backend: `deepseek` · sandbox: `subprocess` · distilled every 1 sub-task(s)

Generated: 2026-10-15T16:31:10.996120+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 30 |
| **Task Completion Rate** | **83.3%** (25/30) |
| **Mean Execution Time** | **16.6121 s** |
| Mean tool calls | 6.77 |
| Mean retries | 0.57 |
| Mean score | 0.9167 |

Per run label:

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 15 | 66.7% | 17.6065 | 6.93 | 0.73 |
| memory-on | 15 | 100.0% | 15.6177 | 6.60 | 0.40 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

**memory-off**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 3 | 100.0% | 14.7227 | 6.00 | 1.00 |
| attempt 2 | 3 | 100.0% | 17.8647 | 7.33 | 0.67 |
| attempt 3 | 3 | 100.0% | 14.0529 | 6.33 | 1.00 |
| attempt 4 | 3 | 33.3% | 22.8680 | 8.33 | 0.67 |
| attempt 5 | 3 | 0.0% | 18.5241 | 6.67 | 0.33 |

Completion rate went from 100.0% on the first attempts to 0.0% on the last: **declined** (-1.0000).

**memory-on**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 3 | 100.0% | 19.1926 | 7.00 | 0.00 |
| attempt 2 | 3 | 100.0% | 22.8180 | 10.00 | 1.00 |
| attempt 3 | 3 | 100.0% | 13.7178 | 5.33 | 1.00 |
| attempt 4 | 3 | 100.0% | 9.8322 | 4.67 | 0.00 |
| attempt 5 | 3 | 100.0% | 12.5281 | 6.00 | 0.00 |

Completion rate went from 100.0% on the first attempts to 100.0% on the last: **flat** (+0.0000).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| team_convention | 30 | 83.3% | 16.6121 | 6.77 | 0.57 |

### Step-budget saturation

Step budget(s) used: 20 tool calls per sub-task.

| Family | Runs that ran out of steps | Share |
|---|---|---|
| team_convention | 1 of 30 | 3.3% |

> **Budget note.** `team_convention` touched the step ceiling in 1 of 30 runs (3.3%). Small, but it is still a run whose outcome was decided by the budget rather than by the task.

## 4. Ablation: memory off vs memory on

| Metric | memory OFF | memory ON | Difference |
|---|---|---|---|
| Runs | 15 | 15 | — |
| Completion rate | 66.7% | 100.0% | +0.3333 |
| Mean duration (s) | 17.6065 | 15.6177 | -1.9888 |
| Mean tool calls | 6.93 | 6.60 | -0.33 |
| Mean retries | 0.73 | 0.40 | -0.33 |
| Runs where memory fired | 0 (0.0%) | 6 (40.0%) | — |
| Mean items recalled | 0.00 | 1.20 | — |

A positive completion-rate difference means the memory-enabled run did
better on the same task set. A negative duration difference means it was
faster. If both differences are near zero, that is a finding worth
reporting rather than hiding: it would mean the retrieved experience was
not useful on this task set.

> **Recall coverage warning.** Memory handed the agent something on only 6 of 15 memory-on runs (40.0%). On every other run the two arms were the *same condition*, so a gap in completion rate or in cost between them cannot be attributed to memory. Read the per-task rows in the raw JSONL before drawing a conclusion.

## 4b. Probe tasks — the subset that carries the signal

These tasks cannot be passed from the agent's own workspace or prompt; success requires cross-task experience. Everything else in the set is the baseline.

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 6 | 16.7% | 20.6961 | 7.50 | 0.50 |
| memory-on | 6 | 100.0% | 11.1801 | 5.33 | 0.00 |

Probe outcomes per arm: `memory-off` 1/6, `memory-on` 6/6.

## 5. Failure modes

5 of 30 runs did not succeed, grouped by cause:

| Cause | Count | Example task | Recorded detail |
|---|---|---|---|
| required content missing | 5 | `dev-team-04` | unmet: interface.md contains 'service:'; interface.md contains 'endpoint:'; inte |

## 6. How memory evolved

| Agent | Episodes | Lessons (active) | Lessons (deprecated) | Skills | Families |
|---|---|---|---|---|---|
| engineer | 3 | 0 | 0 | 0 | team_convention |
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
