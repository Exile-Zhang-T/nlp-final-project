# Evaluation Report — Evolutionary Multi-Agent Collaboration System

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Backend: `mock` · sandbox: `guarded` · distilled every 1 sub-task(s)

Generated: 2026-10-16T10:40:55.897039+00:00

> **Plumbing-only report.** Every run below used the in-process mock model.
> This validates the harness (completion accounting, failure modes, memory
> plumbing), not the capability of a real model. For the course performance
> report, use [`report-real-guarded-noroom.md`](report-real-guarded-noroom.md)
> or the index in [`SUBMISSION.md`](../../SUBMISSION.md).

Every figure below is computed from the recorded run log; nothing is
transcribed by hand.

## 1. Headline metrics

| Metric | Value |
|---|---|
| Runs | 80 |
| **Task Completion Rate** | **72.5%** (58/80) |
| **Mean Execution Time** | **0.0055 s** |
| Mean tool calls | 2.20 |
| Mean retries | 0.00 |
| Mean score | 0.9040 |

Per run label:

| Run label | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| memory-off | 40 | 65.0% | 0.0055 | 2.20 | 0.00 |
| memory-on | 40 | 80.0% | 0.0054 | 2.20 | 0.00 |

> **Timing caveat.** Every run here was served by the in-process
> mock model, so these timings exercise the plumbing but say nothing
> about real latency; only a run against the real backend produces
> meaningful execution times.

## 2. Evolution curve

Attempts are grouped by how many times that task family had already been
attempted. If memory helps, later attempts should complete more often.

**memory-off**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 12 | 75.0% | 0.0060 | 2.17 | 0.00 |
| attempt 2 | 12 | 75.0% | 0.0059 | 2.17 | 0.00 |
| attempt 3 | 9 | 88.9% | 0.0043 | 2.11 | 0.00 |
| attempt 4 | 5 | 0.0% | 0.0075 | 2.20 | 0.00 |
| attempt 5 | 2 | 0.0% | 0.0010 | 3.00 | 0.00 |

Completion rate went from 75.0% on the first attempts to 0.0% on the last: **declined** (-0.7500).

**memory-on**

| Attempt | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| attempt 1 | 12 | 75.0% | 0.0058 | 2.17 | 0.00 |
| attempt 2 | 12 | 75.0% | 0.0058 | 2.17 | 0.00 |
| attempt 3 | 9 | 88.9% | 0.0043 | 2.11 | 0.00 |
| attempt 4 | 5 | 80.0% | 0.0075 | 2.20 | 0.00 |
| attempt 5 | 2 | 100.0% | 0.0012 | 3.00 | 0.00 |

Completion rate went from 75.0% on the first attempts to 100.0% on the last: **improved** (+0.2500).

## 3. Results by task family

| Family | Runs | Completion | Mean time (s) | Mean tools | Mean retries |
|---|---|---|---|---|---|
| ambiguous_brief | 4 | 100.0% | 0.0007 | 2.00 | 0.00 |
| code_execution | 4 | 100.0% | 0.0298 | 3.00 | 0.00 |
| code_writing | 6 | 100.0% | 0.0006 | 2.00 | 0.00 |
| data_extraction | 8 | 37.5% | 0.0004 | 1.00 | 0.00 |
| exact_computation | 8 | 37.5% | 0.0336 | 3.00 | 0.00 |
| file_editing | 6 | 100.0% | 0.0005 | 2.00 | 0.00 |
| house_style | 10 | 80.0% | 0.0013 | 3.00 | 0.00 |
| multi_step | 6 | 100.0% | 0.0006 | 2.00 | 0.00 |
| note_taking | 8 | 0.0% | 0.0004 | 1.00 | 0.00 |
| retrieval | 4 | 100.0% | 0.0007 | 2.00 | 0.00 |
| source_harvesting | 6 | 100.0% | 0.0007 | 2.00 | 0.00 |
| team_convention | 10 | 80.0% | 0.0010 | 3.00 | 0.00 |

### Step-budget saturation

Step budget(s) used: 12 tool calls per sub-task.

No run exhausted its step budget, so no family's pass rate is being pinned by the budget. Completion rate is therefore a meaningful signal for this run.

## 4. Ablation: memory off vs memory on

| Metric | memory OFF | memory ON | Difference |
|---|---|---|---|
| Runs | 40 | 40 | — |
| Completion rate | 65.0% | 80.0% | +0.1500 |
| Mean duration (s) | 0.0055 | 0.0054 | -0.0001 |
| Mean tool calls | 2.20 | 2.20 | +0.00 |
| Mean retries | 0.00 | 0.00 | +0.00 |
| Runs where memory fired | 0 (0.0%) | 6 (15.0%) | — |
| Mean items recalled | 0.00 | 0.35 | — |
| Mean recalled characters | 0 | 84 | — |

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
| memory-off | 2 | 0.0% | 0.0011 | 3.00 | 0.00 |
| memory-on | 2 | 100.0% | 0.0012 | 3.00 | 0.00 |

Probe outcomes per arm: `memory-off` 0/2, `memory-on` 2/2.

## 5. Failure modes

22 of 80 runs did not succeed, grouped by cause:

| Cause | Count | Example task | Recorded detail |
|---|---|---|---|
| output too short | 17 | `dev-note-01` | unmet: notes.md >= 4 non-empty lines |
| required content missing | 5 | `dev-exact-01` | unmet: result.txt contains '7b78d221b5ef0c4151374982836a124f59ae3609205503d52ce2 |

## 6. How memory evolved

| Agent | Episodes | Lessons (active) | Lessons (deprecated) | Skills | Families |
|---|---|---|---|---|---|
| engineer | 22 | 8 | 0 | 4 | ambiguous_brief, code_execution, code_writing, exact_computation, file_editing, house_style, retrieval, team_convention |
| researcher | 12 | 4 | 0 | 3 | data_extraction, note_taking, source_harvesting, team_convention |
| writer | 6 | 1 | 0 | 1 | multi_step, note_taking, team_convention |

`deprecated` counts lessons that were tried at least the configured
minimum number of times and still underperformed. They are kept on disk
for failure analysis but excluded from retrieval.

## 7. How to reproduce

- Run labels present: `memory-off`, `memory-on`
- Memory enabled: [False, True]
- Raw per-run records are in the metrics JSONL next to this report.
- Re-running with the mock model is deterministic, so the same numbers
  should come back; the real model backend is not deterministic.
