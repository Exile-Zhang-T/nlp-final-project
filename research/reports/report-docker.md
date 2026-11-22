# Evaluation Report — Evolutionary Multi-Agent Collaboration System

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Backend: `mock` · distilled every 1 sub-task(s)

Generated: 2026-10-15T11:58:27.652636+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 52 |
| **Task Completion Rate** | **80.8%** (42/52) |
| **Mean Execution Time** | **0.0149 s** |
| Mean tool calls | 1.77 |
| Mean retries | 0.00 |
| Mean score | 0.9391 |

Per run label:

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 26 | 76.9% | 0.0152 | 1.77 | 0.00 |
| memory-on | 26 | 84.6% | 0.0146 | 1.77 | 0.00 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

**memory-off**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 9 | 77.8% | 0.0223 | 1.89 | 0.00 |
| attempt 2 | 9 | 77.8% | 0.0214 | 1.89 | 0.00 |
| attempt 3 | 6 | 100.0% | 0.0004 | 1.67 | 0.00 |
| attempt 4 | 2 | 0.0% | 0.0003 | 1.00 | 0.00 |

Completion rate went from 77.8% on the first attempts to 0.0% on the last: **declined** (-0.7778).

**memory-on**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 9 | 77.8% | 0.0207 | 1.89 | 0.00 |
| attempt 2 | 9 | 77.8% | 0.0209 | 1.89 | 0.00 |
| attempt 3 | 6 | 100.0% | 0.0005 | 1.67 | 0.00 |
| attempt 4 | 2 | 100.0% | 0.0004 | 1.00 | 0.00 |

Completion rate went from 77.8% on the first attempts to 100.0% on the last: **improved** (+0.2222).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| ambiguous_brief | 4 | 100.0% | 0.0004 | 2.00 | 0.00 |
| code_execution | 4 | 100.0% | 0.1884 | 3.00 | 0.00 |
| code_writing | 6 | 100.0% | 0.0005 | 2.00 | 0.00 |
| data_extraction | 8 | 37.5% | 0.0003 | 1.00 | 0.00 |
| file_editing | 6 | 100.0% | 0.0005 | 2.00 | 0.00 |
| multi_step | 6 | 100.0% | 0.0005 | 2.00 | 0.00 |
| note_taking | 8 | 37.5% | 0.0004 | 1.00 | 0.00 |
| retrieval | 4 | 100.0% | 0.0005 | 2.00 | 0.00 |
| source_harvesting | 6 | 100.0% | 0.0004 | 2.00 | 0.00 |

## 4. Ablation: memory off vs memory on

| Metric | memory OFF | memory ON | Difference |
|---|---|---|---|
| Runs | 26 | 26 | — |
| Completion rate | 76.9% | 84.6% | +0.0769 |
| Mean duration (s) | 0.0152 | 0.0146 | -0.0006 |
| Mean tool calls | 1.77 | 1.77 | +0.00 |
| Mean retries | 0.00 | 0.00 | +0.00 |

A positive completion-rate difference means the memory-enabled run did
better on the same task set. A negative duration difference means it was
faster. If both differences are near zero, that is a finding worth
reporting rather than hiding: it would mean the retrieved experience was
not useful on this task set.

## 5. Failure modes

10 of 52 runs did not succeed, grouped by cause:

| Cause | Count | Example task | Recorded detail |
|---|---|---|---|
| output too short | 10 | `dev-note-01` | unmet: notes.md >= 4 non-empty lines |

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
