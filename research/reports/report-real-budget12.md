# Evaluation Report — Evolutionary Multi-Agent Collaboration System

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Backend: `deepseek` · sandbox: `subprocess` · distilled every 1 sub-task(s)

Generated: 2026-10-15T16:31:11.055560+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 80 |
| **Task Completion Rate** | **88.8%** (71/80) |
| **Mean Execution Time** | **14.9951 s** |
| Mean tool calls | 5.30 |
| Mean retries | 0.28 |
| Mean score | 0.8875 |

Per run label:

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 40 | 100.0% | 14.8407 | 5.38 | 0.17 |
| memory-on | 40 | 77.5% | 15.1494 | 5.22 | 0.38 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

**memory-off**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 12 | 100.0% | 14.2896 | 5.00 | 0.08 |
| attempt 2 | 12 | 100.0% | 13.2699 | 4.83 | 0.25 |
| attempt 3 | 9 | 100.0% | 15.5765 | 5.33 | 0.22 |
| attempt 4 | 5 | 100.0% | 15.7371 | 6.20 | 0.00 |
| attempt 5 | 2 | 100.0% | 22.0208 | 9.00 | 0.50 |

Completion rate went from 100.0% on the first attempts to 100.0% on the last: **flat** (+0.0000).

**memory-on**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 12 | 75.0% | 13.1705 | 4.25 | 0.42 |
| attempt 2 | 12 | 83.3% | 15.3366 | 5.00 | 0.25 |
| attempt 3 | 9 | 88.9% | 14.3683 | 4.78 | 0.33 |
| attempt 4 | 5 | 60.0% | 15.5605 | 6.80 | 0.20 |
| attempt 5 | 2 | 50.0% | 28.3875 | 10.50 | 1.50 |

Completion rate went from 75.0% on the first attempts to 50.0% on the last: **declined** (-0.2500).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| ambiguous_brief | 4 | 100.0% | 19.6704 | 5.50 | 0.25 |
| code_execution | 4 | 100.0% | 10.1900 | 3.25 | 1.00 |
| code_writing | 6 | 83.3% | 15.9076 | 3.67 | 1.17 |
| data_extraction | 8 | 100.0% | 15.1273 | 6.00 | 0.25 |
| exact_computation | 8 | 100.0% | 6.7979 | 2.00 | 0.00 |
| file_editing | 6 | 100.0% | 8.4411 | 3.67 | 0.00 |
| house_style | 10 | 50.0% | 23.8616 | 11.50 | 0.50 |
| multi_step | 6 | 100.0% | 15.5427 | 3.00 | 0.17 |
| note_taking | 8 | 100.0% | 10.7219 | 2.12 | 0.00 |
| retrieval | 4 | 100.0% | 8.2894 | 2.25 | 0.00 |
| source_harvesting | 6 | 100.0% | 6.9572 | 3.17 | 0.00 |
| team_convention | 10 | 70.0% | 26.6123 | 10.30 | 0.20 |

### Step-budget saturation

Step budget(s) used: 12 tool calls per sub-task.

| Family | Runs that ran out of steps | Share |
|---|---|---|
| house_style | 10 of 10 | 100.0% |
| team_convention | 4 of 10 | 40.0% |

> **Budget warning.** `house_style` exhausted its step budget in 10 of 10 runs (100.0%). Any completion-rate difference on that family is confounded with the budget: raise `--max-steps` and re-run before attributing it to the toggled variable.

## 4. Ablation: memory off vs memory on

| Metric | memory OFF | memory ON | Difference |
|---|---|---|---|
| Runs | 40 | 40 | — |
| Completion rate | 100.0% | 77.5% | -0.2250 |
| Mean duration (s) | 14.8407 | 15.1494 | +0.3087 |
| Mean tool calls | 5.38 | 5.22 | -0.15 |
| Mean retries | 0.17 | 0.38 | +0.20 |
| Runs where memory fired | 0 (0.0%) | 0 (0.0%) | — |
| Mean items recalled | 0.00 | 0.00 | — |

A positive completion-rate difference means the memory-enabled run did
better on the same task set. A negative duration difference means it was
faster. If both differences are near zero, that is a finding worth
reporting rather than hiding: it would mean the retrieved experience was
not useful on this task set.

> **Recall coverage warning.** Memory handed the agent something on only 0 of 40 memory-on runs (0.0%). On every other run the two arms were the *same condition*, so a gap in completion rate or in cost between them cannot be attributed to memory. Read the per-task rows in the raw JSONL before drawing a conclusion.

## 4b. Probe tasks — the subset that carries the signal

These tasks cannot be passed from the agent's own workspace or prompt; success requires cross-task experience. Everything else in the set is the baseline.

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 2 | 100.0% | 18.6603 | 7.00 | 0.00 |
| memory-on | 2 | 50.0% | 29.0482 | 11.50 | 0.50 |

Probe outcomes per arm: `memory-off` 2/2, `memory-on` 1/2.

## 5. Failure modes

9 of 80 runs did not succeed, grouped by cause:

| Cause | Count | Example task | Recorded detail |
|---|---|---|---|
| ran out of steps | 8 | `dev-style-01` | hit the 12-step budget without finishing |
| model output unparsable | 1 | `dev-code-01` | model kept returning malformed output |

## 6. How memory evolved

| Agent | Episodes | Lessons (active) | Lessons (deprecated) | Skills | Families |
|---|---|---|---|---|---|
| engineer | 22 | 8 | 0 | 4 | ambiguous_brief, code_execution, code_writing, exact_computation, file_editing, house_style, retrieval, team_convention |
| researcher | 14 | 5 | 0 | 4 | data_extraction, note_taking, source_harvesting, team_convention |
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
