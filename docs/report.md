# Evaluation Report — Evolutionary Multi-Agent Collaboration System

Backend: `mock` · distilled every 1 sub-task(s)

Generated: 2026-10-15T12:34:05.277488+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 70 |
| **Task Completion Rate** | **75.7%** (53/70) |
| **Mean Execution Time** | **0.0036 s** |
| Mean tool calls | 2.09 |
| Mean retries | 0.00 |
| Mean score | 0.9179 |

Per run label:

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 35 | 68.6% | 0.0036 | 2.09 | 0.00 |
| memory-on | 35 | 82.9% | 0.0036 | 2.09 | 0.00 |

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

**memory-off**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 11 | 72.7% | 0.0035 | 2.09 | 0.00 |
| attempt 2 | 11 | 72.7% | 0.0035 | 2.09 | 0.00 |
| attempt 3 | 8 | 100.0% | 0.0031 | 2.00 | 0.00 |
| attempt 4 | 4 | 0.0% | 0.0054 | 2.00 | 0.00 |
| attempt 5 | 1 | 0.0% | 0.0019 | 3.00 | 0.00 |

Completion rate went from 72.7% on the first attempts to 0.0% on the last: **declined** (-0.7273).

**memory-on**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 11 | 72.7% | 0.0034 | 2.09 | 0.00 |
| attempt 2 | 11 | 72.7% | 0.0035 | 2.09 | 0.00 |
| attempt 3 | 8 | 100.0% | 0.0032 | 2.00 | 0.00 |
| attempt 4 | 4 | 100.0% | 0.0055 | 2.00 | 0.00 |
| attempt 5 | 1 | 100.0% | 0.0022 | 3.00 | 0.00 |

Completion rate went from 72.7% on the first attempts to 100.0% on the last: **improved** (+0.2727).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| ambiguous_brief | 4 | 100.0% | 0.0009 | 2.00 | 0.00 |
| code_execution | 4 | 100.0% | 0.0114 | 3.00 | 0.00 |
| code_writing | 6 | 100.0% | 0.0008 | 2.00 | 0.00 |
| data_extraction | 8 | 37.5% | 0.0005 | 1.00 | 0.00 |
| exact_computation | 8 | 37.5% | 0.0191 | 3.00 | 0.00 |
| file_editing | 6 | 100.0% | 0.0006 | 2.00 | 0.00 |
| house_style | 10 | 80.0% | 0.0020 | 3.00 | 0.00 |
| multi_step | 6 | 100.0% | 0.0007 | 2.00 | 0.00 |
| note_taking | 8 | 37.5% | 0.0005 | 1.00 | 0.00 |
| retrieval | 4 | 100.0% | 0.0009 | 2.00 | 0.00 |
| source_harvesting | 6 | 100.0% | 0.0008 | 2.00 | 0.00 |

## 4. Ablation: memory off vs memory on

| Metric | memory OFF | memory ON | Difference |
|---|---|---|---|
| Runs | 35 | 35 | — |
| Completion rate | 68.6% | 82.9% | +0.1429 |
| Mean duration (s) | 0.0036 | 0.0036 | +0.0000 |
| Mean tool calls | 2.09 | 2.09 | +0.00 |
| Mean retries | 0.00 | 0.00 | +0.00 |

A positive completion-rate difference means the memory-enabled run did
better on the same task set. A negative duration difference means it was
faster. If both differences are near zero, that is a finding worth
reporting rather than hiding: it would mean the retrieved experience was
not useful on this task set.

## 5. Failure modes

17 of 70 runs did not succeed, grouped by cause:

| Cause | Count | Example task | Recorded detail |
|---|---|---|---|
| output too short | 12 | `dev-note-01` | unmet: notes.md >= 4 non-empty lines |
| required content missing | 5 | `dev-exact-01` | unmet: result.txt contains '7b78d221b5ef0c4151374982836a124f59ae3609205503d52ce2 |

## 6. How memory evolved

| Agent | Episodes | Lessons (active) | Lessons (deprecated) | Skills | Families |
|---|---|---|---|---|---|
| engineer | 21 | 8 | 0 | 4 | ambiguous_brief, code_execution, code_writing, exact_computation, file_editing, house_style, retrieval |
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
