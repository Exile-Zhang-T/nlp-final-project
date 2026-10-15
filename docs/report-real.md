# Evaluation Report — Evolutionary Multi-Agent Collaboration System

Backend: `deepseek` · distilled every 1 sub-task(s)

Generated: 2026-10-15T12:13:20.677174+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 52 |
| **Task Completion Rate** | **98.1%** (51/52) |
| **Mean Execution Time** | **14.8901 s** |
| Mean tool calls | 4.15 |
| Mean retries | 0.29 |
| Mean score | 0.9808 |

Per run label:

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 26 | 96.2% | 12.7639 | 3.38 | 0.46 |
| memory-on | 26 | 100.0% | 17.0162 | 4.92 | 0.12 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

**memory-off**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 9 | 88.9% | 11.3832 | 2.78 | 0.44 |
| attempt 2 | 9 | 100.0% | 13.3023 | 4.00 | 0.44 |
| attempt 3 | 6 | 100.0% | 13.7788 | 3.33 | 0.50 |
| attempt 4 | 2 | 100.0% | 13.5101 | 3.50 | 0.50 |

Completion rate went from 88.9% on the first attempts to 100.0% on the last: **improved** (+0.1111).

**memory-on**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 9 | 100.0% | 14.1097 | 3.78 | 0.33 |
| attempt 2 | 9 | 100.0% | 17.9948 | 5.67 | 0.00 |
| attempt 3 | 6 | 100.0% | 21.7723 | 6.17 | 0.00 |
| attempt 4 | 2 | 100.0% | 11.4238 | 3.00 | 0.00 |

Completion rate went from 100.0% on the first attempts to 100.0% on the last: **flat** (+0.0000).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| ambiguous_brief | 4 | 100.0% | 23.7396 | 7.25 | 0.25 |
| code_execution | 4 | 100.0% | 13.2732 | 6.25 | 0.00 |
| code_writing | 6 | 83.3% | 23.8295 | 4.17 | 1.50 |
| data_extraction | 8 | 100.0% | 13.4984 | 5.25 | 0.25 |
| file_editing | 6 | 100.0% | 9.5250 | 4.00 | 0.00 |
| multi_step | 6 | 100.0% | 22.5992 | 4.17 | 0.17 |
| note_taking | 8 | 100.0% | 8.2733 | 1.25 | 0.25 |
| retrieval | 4 | 100.0% | 15.4243 | 4.00 | 0.00 |
| source_harvesting | 6 | 100.0% | 9.1066 | 3.33 | 0.00 |

## 4. Ablation: memory off vs memory on

| Metric | memory OFF | memory ON | Difference |
|---|---|---|---|
| Runs | 26 | 26 | — |
| Completion rate | 96.2% | 100.0% | +0.0385 |
| Mean duration (s) | 12.7639 | 17.0162 | +4.2523 |
| Mean tool calls | 3.38 | 4.92 | +1.54 |
| Mean retries | 0.46 | 0.12 | -0.35 |

A positive completion-rate difference means the memory-enabled run did
better on the same task set. A negative duration difference means it was
faster. If both differences are near zero, that is a finding worth
reporting rather than hiding: it would mean the retrieved experience was
not useful on this task set.

## 5. Failure modes

1 of 52 runs did not succeed, grouped by cause:

| Cause | Count | Example task | Recorded detail |
|---|---|---|---|
| model output unparsable | 1 | `dev-code-01` | model kept returning malformed output |

## 6. How memory evolved

| Agent | Episodes | Lessons (active) | Lessons (deprecated) | Skills | Families |
|---|---|---|---|---|---|
| engineer | 12 | 2 | 0 | 2 | ambiguous_brief, code_execution, code_writing, file_editing, retrieval |
| researcher | 11 | 3 | 0 | 3 | data_extraction, note_taking, source_harvesting |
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
