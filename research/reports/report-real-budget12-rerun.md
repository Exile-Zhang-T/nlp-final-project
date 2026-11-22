# Evaluation Report — Evolutionary Multi-Agent Collaboration System

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Backend: `deepseek` · sandbox: `guarded` · distilled every 1 sub-task(s)

Generated: 2026-10-15T17:26:21.267535+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 80 |
| **Task Completion Rate** | **86.2%** (69/80) |
| **Mean Execution Time** | **13.7778 s** |
| Mean tool calls | 5.25 |
| Mean retries | 0.54 |
| Mean score | 0.8797 |

Per run label:

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 40 | 82.5% | 11.4249 | 4.92 | 0.55 |
| memory-on | 40 | 90.0% | 16.1308 | 5.58 | 0.53 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

**memory-off**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 12 | 91.7% | 11.7834 | 4.08 | 0.67 |
| attempt 2 | 12 | 91.7% | 10.2130 | 4.33 | 0.33 |
| attempt 3 | 9 | 88.9% | 10.3879 | 4.89 | 0.56 |
| attempt 4 | 5 | 60.0% | 11.0037 | 6.60 | 0.60 |
| attempt 5 | 2 | 0.0% | 22.2640 | 9.50 | 1.00 |

Completion rate went from 91.7% on the first attempts to 0.0% on the last: **declined** (-0.9167).

**memory-on**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 12 | 91.7% | 12.4179 | 4.67 | 0.58 |
| attempt 2 | 12 | 91.7% | 15.2909 | 5.17 | 0.42 |
| attempt 3 | 9 | 100.0% | 23.1347 | 5.67 | 0.44 |
| attempt 4 | 5 | 80.0% | 11.3032 | 6.40 | 0.60 |
| attempt 5 | 2 | 50.0% | 23.9992 | 11.00 | 1.00 |

Completion rate went from 91.7% on the first attempts to 50.0% on the last: **declined** (-0.4167).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| ambiguous_brief | 4 | 100.0% | 19.6641 | 7.00 | 0.50 |
| code_execution | 4 | 75.0% | 8.8513 | 3.75 | 0.50 |
| code_writing | 6 | 83.3% | 13.6687 | 2.50 | 1.50 |
| data_extraction | 8 | 100.0% | 12.2702 | 6.75 | 0.50 |
| exact_computation | 8 | 100.0% | 3.8891 | 2.00 | 0.00 |
| file_editing | 6 | 100.0% | 5.9559 | 2.83 | 0.17 |
| house_style | 10 | 50.0% | 28.7259 | 11.10 | 0.90 |
| multi_step | 6 | 100.0% | 11.4202 | 2.33 | 0.33 |
| note_taking | 8 | 100.0% | 8.3814 | 1.88 | 0.38 |
| retrieval | 4 | 100.0% | 7.3879 | 2.25 | 0.00 |
| source_harvesting | 6 | 100.0% | 7.9615 | 4.00 | 0.00 |
| team_convention | 10 | 60.0% | 24.0991 | 10.20 | 1.10 |

### Step-budget saturation

Step budget(s) used: 12 tool calls per sub-task.

| Family | Runs that ran out of steps | Share |
|---|---|---|
| house_style | 9 of 10 | 90.0% |
| team_convention | 7 of 10 | 70.0% |

> **Budget warning.** `house_style` exhausted its step budget in 9 of 10 runs (90.0%). Any completion-rate difference on that family is confounded with the budget: raise `--max-steps` and re-run before attributing it to the toggled variable.

## 4. Ablation: memory off vs memory on

| Metric | memory OFF | memory ON | Difference |
|---|---|---|---|
| Runs | 40 | 40 | — |
| Completion rate | 82.5% | 90.0% | +0.0750 |
| Mean duration (s) | 11.4249 | 16.1308 | +4.7059 |
| Mean tool calls | 4.92 | 5.58 | +0.65 |
| Mean retries | 0.55 | 0.53 | -0.03 |
| Runs where memory fired | 0 (0.0%) | 6 (15.0%) | — |
| Mean items recalled | 0.00 | 0.35 | — |
| Mean recalled characters | 0 | 102 | — |

A positive completion-rate difference means the memory-enabled run did
better on the same task set. A negative duration difference means it was
faster. If both differences are near zero, that is a finding worth
reporting rather than hiding: it would mean the retrieved experience was
not useful on this task set.

> **Recall coverage warning.** Memory handed the agent something on only 6 of 40 memory-on runs (15.0%). On every other run the two arms were the *same condition*, so a gap in completion rate or in cost between them cannot be attributed to memory. Read the per-task rows in the raw JSONL before drawing a conclusion.

## 4b. Probe tasks — the subset that carries the signal

These tasks cannot be passed from the agent's own workspace or prompt; success requires cross-task experience. Everything else in the set is the baseline.

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 2 | 0.0% | 20.8365 | 9.50 | 1.00 |
| memory-on | 2 | 0.0% | 18.2061 | 10.50 | 1.50 |

Probe outcomes are identical across arms (`memory-off` 0/2, `memory-on` 0/2), so the toggled variable made no difference on the tasks it was supposed to affect.

## 5. Failure modes

11 of 80 runs did not succeed, grouped by cause:

| Cause | Count | Example task | Recorded detail |
|---|---|---|---|
| ran out of steps | 7 | `dev-style-01` | hit the 12-step budget without finishing |
| model output unparsable | 2 | `dev-style-03` | model kept returning malformed output |
| required content missing | 2 | `dev-team-05` | unmet: interface.md contains 'service:'; interface.md contains 'endpoint:'; inte |

## 6. How memory evolved

| Agent | Episodes | Lessons (active) | Lessons (deprecated) | Skills | Families |
|---|---|---|---|---|---|
| engineer | 22 | 5 | 0 | 4 | ambiguous_brief, code_execution, code_writing, exact_computation, file_editing, house_style, retrieval, team_convention |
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
