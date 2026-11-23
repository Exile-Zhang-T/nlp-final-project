# Evaluation Report — Evolutionary Multi-Agent Collaboration System

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Backend: `deepseek` · sandbox: `subprocess` · distilled every 1 sub-task(s)

Generated: 2026-10-15T16:31:10.868216+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 80 |
| **Task Completion Rate** | **100.0%** (80/80) |
| **Mean Execution Time** | **17.2333 s** |
| Mean tool calls | 5.50 |
| Mean retries | 0.23 |
| Mean score | 1.0000 |

Per run label:

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 40 | 100.0% | 14.4303 | 5.22 | 0.25 |
| memory-on | 40 | 100.0% | 20.0363 | 5.78 | 0.20 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

**memory-off**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 12 | 100.0% | 13.8616 | 5.00 | 0.25 |
| attempt 2 | 12 | 100.0% | 14.1688 | 5.08 | 0.17 |
| attempt 3 | 9 | 100.0% | 12.4985 | 4.44 | 0.33 |
| attempt 4 | 5 | 100.0% | 17.5661 | 6.80 | 0.20 |
| attempt 5 | 2 | 100.0% | 20.2650 | 7.00 | 0.50 |

Completion rate went from 100.0% on the first attempts to 100.0% on the last: **flat** (+0.0000).

**memory-on**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 12 | 100.0% | 14.4688 | 4.67 | 0.17 |
| attempt 2 | 12 | 100.0% | 13.2952 | 4.75 | 0.33 |
| attempt 3 | 9 | 100.0% | 20.8281 | 6.56 | 0.22 |
| attempt 4 | 5 | 100.0% | 47.7597 | 8.40 | 0.00 |
| attempt 5 | 2 | 100.0% | 21.0151 | 8.50 | 0.00 |

Completion rate went from 100.0% on the first attempts to 100.0% on the last: **flat** (+0.0000).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| ambiguous_brief | 4 | 100.0% | 17.5822 | 5.50 | 0.00 |
| code_execution | 4 | 100.0% | 7.4523 | 3.25 | 0.00 |
| code_writing | 6 | 100.0% | 17.9725 | 5.00 | 0.67 |
| data_extraction | 8 | 100.0% | 13.6224 | 6.12 | 0.38 |
| exact_computation | 8 | 100.0% | 4.8757 | 1.75 | 0.12 |
| file_editing | 6 | 100.0% | 9.4027 | 3.83 | 0.17 |
| house_style | 10 | 100.0% | 46.7201 | 12.00 | 0.70 |
| multi_step | 6 | 100.0% | 17.0758 | 3.83 | 0.17 |
| note_taking | 8 | 100.0% | 12.5917 | 2.50 | 0.00 |
| retrieval | 4 | 100.0% | 8.4919 | 2.75 | 0.00 |
| source_harvesting | 6 | 100.0% | 6.9388 | 3.00 | 0.00 |
| team_convention | 10 | 100.0% | 22.0297 | 9.70 | 0.10 |

### Step-budget saturation

Step budget(s) used: 20 tool calls per sub-task.

| Family | Runs that ran out of steps | Share |
|---|---|---|
| house_style | 1 of 10 | 10.0% |

> **Budget note.** `house_style` touched the step ceiling in 1 of 10 runs (10.0%). Small, but it is still a run whose outcome was decided by the budget rather than by the task.

## 4. Ablation: memory off vs memory on

| Metric | memory OFF | memory ON | Difference |
|---|---|---|---|
| Runs | 40 | 40 | — |
| Completion rate | 100.0% | 100.0% | +0.0000 |
| Mean duration (s) | 14.4303 | 20.0363 | +5.6060 |
| Mean tool calls | 5.22 | 5.78 | +0.55 |
| Mean retries | 0.25 | 0.20 | -0.05 |
| Runs where memory fired | 0 (0.0%) | 7 (17.5%) | — |
| Mean items recalled | 0.00 | 0.45 | — |

A positive completion-rate difference means the memory-enabled run did
better on the same task set. A negative duration difference means it was
faster. If both differences are near zero, that is a finding worth
reporting rather than hiding: it would mean the retrieved experience was
not useful on this task set.

> **Recall coverage warning.** Memory handed the agent something on only 7 of 40 memory-on runs (17.5%). On every other run the two arms were the *same condition*, so a gap in completion rate or in cost between them cannot be attributed to memory. Read the per-task rows in the raw JSONL before drawing a conclusion.

## 4b. Probe tasks — the subset that carries the signal

These tasks cannot be passed from the agent's own workspace or prompt; success requires cross-task experience. Everything else in the set is the baseline.

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 2 | 100.0% | 33.7618 | 13.00 | 0.00 |
| memory-on | 2 | 100.0% | 17.2316 | 9.50 | 0.00 |

Probe outcomes are identical across arms (`memory-off` 2/2, `memory-on` 2/2), so the toggled variable made no difference on the tasks it was supposed to affect.

## 5. Failure modes

No failed runs were recorded.

## 6. How memory evolved

| Agent | Episodes | Lessons (active) | Lessons (deprecated) | Skills | Families |
|---|---|---|---|---|---|
| engineer | 22 | 5 | 0 | 4 | ambiguous_brief, code_execution, code_writing, exact_computation, file_editing, house_style, retrieval, team_convention |
| researcher | 14 | 6 | 0 | 4 | data_extraction, note_taking, source_harvesting, team_convention |
| writer | 4 | 1 | 0 | 1 | multi_step, team_convention |

`deprecated` counts lessons that were tried at least the configured
minimum number of times and still underperformed. They are kept on disk
for failure analysis but excluded from retrieval.

## 7. How to reproduce

- Run labels present: `memory-off`, `memory-on`
- Memory enabled: [False, True]
- Raw per-run records are in the metrics JSONL next to this report.
- Re-running with the mock model is deterministic, so the same numbers
  should come back; the real model backend is not deterministic.
