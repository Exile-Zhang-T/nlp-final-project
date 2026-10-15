# Evaluation Report — Evolutionary Multi-Agent Collaboration System

Backend: `deepseek` · distilled every 1 sub-task(s)

Generated: 2026-10-15T13:04:15.202778+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 70 |
| **Task Completion Rate** | **94.3%** (66/70) |
| **Mean Execution Time** | **11.3562 s** |
| Mean tool calls | 4.21 |
| Mean retries | 0.27 |
| Mean score | 0.9429 |

Per run label:

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 35 | 91.4% | 11.4384 | 4.17 | 0.31 |
| memory-on | 35 | 97.1% | 11.2739 | 4.26 | 0.23 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

**memory-off**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 11 | 81.8% | 9.3834 | 3.18 | 0.45 |
| attempt 2 | 11 | 90.9% | 11.5280 | 4.36 | 0.18 |
| attempt 3 | 8 | 100.0% | 11.2618 | 4.25 | 0.25 |
| attempt 4 | 4 | 100.0% | 11.0848 | 5.00 | 0.50 |
| attempt 5 | 1 | 100.0% | 35.8861 | 9.00 | 0.00 |

Completion rate went from 81.8% on the first attempts to 100.0% on the last: **improved** (+0.1818).

**memory-on**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 11 | 90.9% | 10.8539 | 3.82 | 0.18 |
| attempt 2 | 11 | 100.0% | 12.7234 | 4.73 | 0.18 |
| attempt 3 | 8 | 100.0% | 9.2771 | 3.25 | 0.38 |
| attempt 4 | 4 | 100.0% | 10.3540 | 4.50 | 0.00 |
| attempt 5 | 1 | 100.0% | 19.6049 | 11.00 | 1.00 |

Completion rate went from 90.9% on the first attempts to 100.0% on the last: **improved** (+0.0909).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| ambiguous_brief | 4 | 100.0% | 20.8025 | 5.75 | 0.25 |
| code_execution | 4 | 100.0% | 7.7712 | 3.25 | 0.25 |
| code_writing | 6 | 83.3% | 13.3013 | 3.00 | 1.33 |
| data_extraction | 8 | 100.0% | 11.0796 | 5.00 | 0.25 |
| exact_computation | 8 | 100.0% | 3.8641 | 1.50 | 0.00 |
| file_editing | 6 | 100.0% | 7.2671 | 3.67 | 0.00 |
| house_style | 10 | 70.0% | 22.0437 | 11.20 | 0.40 |
| multi_step | 6 | 100.0% | 15.4735 | 2.83 | 0.17 |
| note_taking | 8 | 100.0% | 6.9768 | 1.25 | 0.00 |
| retrieval | 4 | 100.0% | 7.4469 | 2.25 | 0.00 |
| source_harvesting | 6 | 100.0% | 6.4663 | 3.17 | 0.33 |

## 4. Ablation: memory off vs memory on

| Metric | memory OFF | memory ON | Difference |
|---|---|---|---|
| Runs | 35 | 35 | — |
| Completion rate | 91.4% | 97.1% | +0.0571 |
| Mean duration (s) | 11.4384 | 11.2739 | -0.1645 |
| Mean tool calls | 4.17 | 4.26 | +0.09 |
| Mean retries | 0.31 | 0.23 | -0.09 |

A positive completion-rate difference means the memory-enabled run did
better on the same task set. A negative duration difference means it was
faster. If both differences are near zero, that is a finding worth
reporting rather than hiding: it would mean the retrieved experience was
not useful on this task set.

## 5. Failure modes

4 of 70 runs did not succeed, grouped by cause:

| Cause | Count | Example task | Recorded detail |
|---|---|---|---|
| ran out of steps | 3 | `dev-style-01` | hit the 12-step budget without finishing |
| model output unparsable | 1 | `dev-code-01` | model kept returning malformed output |

## 6. How memory evolved

| Agent | Episodes | Lessons (active) | Lessons (deprecated) | Skills | Families |
|---|---|---|---|---|---|
| engineer | 21 | 5 | 0 | 4 | ambiguous_brief, code_execution, code_writing, exact_computation, file_editing, house_style, retrieval |
| researcher | 11 | 4 | 0 | 3 | data_extraction, note_taking, source_harvesting |
| writer | 3 | 1 | 0 | 1 | multi_step |

`deprecated` counts lessons that were tried at least the configured
minimum number of times and still underperformed. They are kept on disk
for failure analysis but excluded from retrieval.

## 7. How to reproduce

- Run labels present: `memory-off`, `memory-on`
- Memory enabled: [False, True]
- Raw per-run records are in the metrics JSONL next to this report.
- Re-running with the mock model is deterministic, so the same numbers
  should come back; the real model backend is not deterministic.
