# Evaluation Report — Evolutionary Multi-Agent Collaboration System

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Backend: `deepseek` · sandbox: `guarded` · distilled every 1 sub-task(s)

Generated: 2026-10-15T16:59:51.990816+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 20 |
| **Task Completion Rate** | **80.0%** (16/20) |
| **Mean Execution Time** | **19.6040 s** |
| Mean tool calls | 7.10 |
| Mean retries | 0.80 |
| Mean score | 0.9000 |

Per run label:

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 10 | 60.0% | 21.8190 | 7.90 | 0.60 |
| memory-on | 10 | 100.0% | 17.3890 | 6.30 | 1.00 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

**memory-off**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 2 | 100.0% | 32.8488 | 10.50 | 0.50 |
| attempt 2 | 2 | 100.0% | 27.1699 | 8.50 | 0.50 |
| attempt 3 | 2 | 100.0% | 11.0595 | 5.50 | 1.00 |
| attempt 4 | 2 | 0.0% | 18.8819 | 7.50 | 0.00 |
| attempt 5 | 2 | 0.0% | 19.1350 | 7.50 | 1.00 |

Completion rate went from 100.0% on the first attempts to 0.0% on the last: **declined** (-1.0000).

**memory-on**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 2 | 100.0% | 16.3859 | 6.50 | 0.50 |
| attempt 2 | 2 | 100.0% | 33.9797 | 8.00 | 2.00 |
| attempt 3 | 2 | 100.0% | 12.0883 | 4.50 | 2.00 |
| attempt 4 | 2 | 100.0% | 14.1667 | 7.00 | 0.50 |
| attempt 5 | 2 | 100.0% | 10.3244 | 5.50 | 0.00 |

Completion rate went from 100.0% on the first attempts to 100.0% on the last: **flat** (+0.0000).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| team_convention | 20 | 80.0% | 19.6040 | 7.10 | 0.80 |

### Step-budget saturation

Step budget(s) used: 20 tool calls per sub-task.

No run exhausted its step budget, so no family's pass rate is being pinned by the budget. Completion rate is therefore a meaningful signal for this run.

## 4. Ablation: memory off vs memory on

| Metric | memory OFF | memory ON | Difference |
|---|---|---|---|
| Runs | 10 | 10 | — |
| Completion rate | 60.0% | 100.0% | +0.4000 |
| Mean duration (s) | 21.8190 | 17.3890 | -4.4300 |
| Mean tool calls | 7.90 | 6.30 | -1.60 |
| Mean retries | 0.60 | 1.00 | +0.40 |
| Runs where memory fired | 0 (0.0%) | 4 (40.0%) | — |
| Mean items recalled | 0.00 | 1.20 | — |
| Mean recalled characters | 0 | 0 | — |

A positive completion-rate difference means the memory-enabled run did
better on the same task set. A negative duration difference means it was
faster. If both differences are near zero, that is a finding worth
reporting rather than hiding: it would mean the retrieved experience was
not useful on this task set.

> **Recall coverage warning.** Memory handed the agent something on only 4 of 10 memory-on runs (40.0%). On every other run the two arms were the *same condition*, so a gap in completion rate or in cost between them cannot be attributed to memory. Read the per-task rows in the raw JSONL before drawing a conclusion.

## 4b. Probe tasks — the subset that carries the signal

These tasks cannot be passed from the agent's own workspace or prompt; success requires cross-task experience. Everything else in the set is the baseline.

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 4 | 0.0% | 19.0084 | 7.50 | 0.50 |
| memory-on | 4 | 100.0% | 12.2455 | 6.25 | 0.25 |

Probe outcomes per arm: `memory-off` 0/4, `memory-on` 4/4.

## 5. Failure modes

4 of 20 runs did not succeed, grouped by cause:

| Cause | Count | Example task | Recorded detail |
|---|---|---|---|
| required content missing | 4 | `dev-team-04` | unmet: interface.md contains 'service:'; interface.md contains 'endpoint:'; inte |

## 6. How memory evolved

| Agent | Episodes | Lessons (active) | Lessons (deprecated) | Skills | Families |
|---|---|---|---|---|---|
| engineer | 2 | 0 | 0 | 0 | team_convention |
| researcher | 6 | 4 | 0 | 2 | team_convention |
| writer | 2 | 0 | 0 | 0 | team_convention |

`deprecated` counts lessons that were tried at least the configured
minimum number of times and still underperformed. They are kept on disk
for failure analysis but excluded from retrieval.

## 7. How to reproduce

- Run labels present: `memory-off`, `memory-on`
- Memory enabled: [False, True]
- Raw per-run records are in the metrics JSONL next to this report.
- Re-running with the mock model is deterministic, so the same numbers
  should come back; the real model backend is not deterministic.
