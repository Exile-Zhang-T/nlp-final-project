# Evaluation Report — Evolutionary Multi-Agent Collaboration System

Backend: `mock` · distilled every 1 sub-task(s)

Generated: 2026-10-15T11:36:52.987402+00:00

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 40 |
| **Task Completion Rate** | **75.0%** (30/40) |
| **Mean Execution Time** | **0.0004 s** |
| Mean tool calls | 1.60 |
| Mean retries | 0.00 |
| Mean score | 0.9208 |

Per run label:

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 20 | 70.0% | 0.0004 | 1.60 | 0.00 |
| memory-on | 20 | 80.0% | 0.0004 | 1.60 | 0.00 |

> **Timing caveat.** Mean execution time is below one millisecond,
> which means the runs were served by the in-process mock model.
> Those timings exercise the plumbing but say nothing about real
> latency; only a run against the real backend produces meaningful
> execution times.

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

**memory-off**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 6 | 66.7% | 0.0005 | 1.67 | 0.00 |
| attempt 2 | 6 | 66.7% | 0.0004 | 1.67 | 0.00 |
| attempt 3 | 6 | 100.0% | 0.0003 | 1.67 | 0.00 |
| attempt 4 | 2 | 0.0% | 0.0002 | 1.00 | 0.00 |

Completion rate went from 66.7% on the first attempts to 0.0% on the last: **declined** (-0.6667).

**memory-on**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 6 | 66.7% | 0.0004 | 1.67 | 0.00 |
| attempt 2 | 6 | 66.7% | 0.0004 | 1.67 | 0.00 |
| attempt 3 | 6 | 100.0% | 0.0004 | 1.67 | 0.00 |
| attempt 4 | 2 | 100.0% | 0.0003 | 1.00 | 0.00 |

Completion rate went from 66.7% on the first attempts to 100.0% on the last: **improved** (+0.3333).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| code_writing | 6 | 100.0% | 0.0006 | 2.00 | 0.00 |
| data_extraction | 8 | 37.5% | 0.0003 | 1.00 | 0.00 |
| file_editing | 6 | 100.0% | 0.0003 | 2.00 | 0.00 |
| multi_step | 6 | 100.0% | 0.0005 | 2.00 | 0.00 |
| note_taking | 8 | 37.5% | 0.0003 | 1.00 | 0.00 |
| source_harvesting | 6 | 100.0% | 0.0003 | 2.00 | 0.00 |

## 4. Ablation: memory off vs memory on

| Metric | memory OFF | memory ON | Difference |
|---|---|---|---|
| Runs | 20 | 20 | — |
| Completion rate | 70.0% | 80.0% | +0.1000 |
| Mean duration (s) | 0.0004 | 0.0004 | +0.0000 |
| Mean tool calls | 1.60 | 1.60 | +0.00 |
| Mean retries | 0.00 | 0.00 | +0.00 |

A positive completion-rate difference means the memory-enabled run did
better on the same task set. A negative duration difference means it was
faster. If both differences are near zero, that is a finding worth
reporting rather than hiding: it would mean the retrieved experience was
not useful on this task set.

## 5. Failure modes

10 of 40 runs did not succeed, grouped by cause:

| Cause | Count | Example task | Recorded detail |
|---|---|---|---|
| output too short | 10 | `dev-note-01` | unmet: notes.md >= 4 non-empty lines |

## 6. How memory evolved

| Agent | Episodes | Lessons (active) | Lessons (deprecated) | Skills | Families |
|---|---|---|---|---|---|
| engineer | 6 | 2 | 0 | 2 | code_writing, file_editing |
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
