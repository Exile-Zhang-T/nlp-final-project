# Calibration report — which tasks can measure anything

> Archived evaluator output. Configuration, counts and timings below belong to this run. For workbench-level verification see the [six-task structural run](mid-test-structural-2026-11-19.md) and [current execution protocol](../../docs/natural-language-goals.md).

Source logs: `report-real-budget12-rerun.runs.jsonl`, `report-real-budget12.runs.jsonl`, `report-real-docker-noroom.runs.jsonl`, `report-real-families.runs.jsonl`, `report-real-guarded-noroom.runs.jsonl`, `report-real-hard-fixed.runs.jsonl`, `report-real-noroom.runs.jsonl`, `report-real.runs.jsonl`
Tasks seen: 49 · minimum runs per task: 3

Runs that ran out of steps are excluded from the pass rates below: a run cut short by the budget measures the budget, not the task. Their count is kept in the `Pinned` column.

| Verdict | Tasks | Share | Meaning |
|---|---|---|---|
| **headroom** | 2 | 4.1% | mixed results — the only tasks that carry information |
| ceiling | 42 | 85.7% | passed every run — no headroom |
| floor | 0 | 0.0% | failed every run — broken or impossible |
| noise | 5 | 10.2% | mixed, but only one failure — repeat it |
| thin | 0 | 0.0% | not enough runs to judge |
| budget-bound | 0 | 0.0% | every run was cut short by the budget |

| Task | Family | Runs | Passed | Rate | Mean tools | Budget | Pinned | Verdict |
|---|---|---|---|---|---|---|---|---|
| `dev-team-04` | team_convention | 23/26 | 17 | 74% | 7.8 | 20 | 3 | headroom |
| `dev-team-05` | team_convention | 24/26 | 16 | 67% | 6.3 | 20 | 2 | headroom |
| `dev-code-01` | code_writing | 6/6 | 4 | 67% | 2.3 | 12 | 0 | noise |
| `dev-exec-02` | code_execution | 6/6 | 5 | 83% | 3.5 | 12 | 0 | noise |
| `dev-implicit-02` | implicit_standard | 3/3 | 2 | 67% | 11.0 | 20 | 0 | noise |
| `dev-style-03` | house_style | 9/12 | 8 | 89% | 8.4 | 12 | 3 | noise |
| `dev-team-01` | team_convention | 25/26 | 24 | 96% | 7.3 | 20 | 1 | noise |
| `dev-brief-01` | ambiguous_brief | 6/6 | 6 | 100% | 6.3 | 12 | 0 | ceiling |
| `dev-brief-02` | ambiguous_brief | 6/6 | 6 | 100% | 5.7 | 12 | 0 | ceiling |
| `dev-code-02` | code_writing | 6/6 | 6 | 100% | 5.2 | 12 | 0 | ceiling |
| `dev-code-03` | code_writing | 6/6 | 6 | 100% | 3.7 | 12 | 0 | ceiling |
| `dev-constraint-01` | constraint_stack | 3/3 | 3 | 100% | 2.7 | 20 | 0 | ceiling |
| `dev-constraint-02` | constraint_stack | 3/3 | 3 | 100% | 5.0 | 20 | 0 | ceiling |
| `dev-constraint-03` | constraint_stack | 3/3 | 3 | 100% | 4.7 | 20 | 0 | ceiling |
| `dev-constraint-04` | constraint_stack | 3/3 | 3 | 100% | 3.7 | 20 | 0 | ceiling |
| `dev-edit-01` | file_editing | 6/6 | 6 | 100% | 3.0 | 12 | 0 | ceiling |
| `dev-edit-02` | file_editing | 6/6 | 6 | 100% | 3.8 | 12 | 0 | ceiling |
| `dev-edit-03` | file_editing | 6/6 | 6 | 100% | 3.5 | 12 | 0 | ceiling |
| `dev-exact-01` | exact_computation | 6/6 | 6 | 100% | 2.2 | 12 | 0 | ceiling |
| `dev-exact-02` | exact_computation | 6/6 | 6 | 100% | 1.7 | 12 | 0 | ceiling |
| `dev-exact-03` | exact_computation | 6/6 | 6 | 100% | 2.2 | 12 | 0 | ceiling |
| `dev-exact-04` | exact_computation | 6/6 | 6 | 100% | 1.7 | 12 | 0 | ceiling |
| `dev-exec-01` | code_execution | 6/6 | 6 | 100% | 3.3 | 12 | 0 | ceiling |
| `dev-extract-01` | data_extraction | 6/6 | 6 | 100% | 4.8 | 12 | 0 | ceiling |
| `dev-extract-02` | data_extraction | 6/6 | 6 | 100% | 6.3 | 12 | 0 | ceiling |
| `dev-extract-03` | data_extraction | 6/6 | 6 | 100% | 7.8 | 12 | 0 | ceiling |
| `dev-extract-04` | data_extraction | 6/6 | 6 | 100% | 6.2 | 12 | 0 | ceiling |
| `dev-harvest-01` | source_harvesting | 6/6 | 6 | 100% | 3.5 | 12 | 0 | ceiling |
| `dev-harvest-02` | source_harvesting | 6/6 | 6 | 100% | 2.8 | 12 | 0 | ceiling |
| `dev-harvest-03` | source_harvesting | 6/6 | 6 | 100% | 3.8 | 12 | 0 | ceiling |
| `dev-implicit-01` | implicit_standard | 3/3 | 3 | 100% | 9.0 | 20 | 0 | ceiling |
| `dev-implicit-03` | implicit_standard | 3/3 | 3 | 100% | 6.3 | 20 | 0 | ceiling |
| `dev-implicit-04` | implicit_standard | 3/3 | 3 | 100% | 10.3 | 20 | 0 | ceiling |
| `dev-implicit-05` | implicit_standard | 3/3 | 3 | 100% | 6.0 | 20 | 0 | ceiling |
| `dev-note-01` | note_taking | 6/6 | 6 | 100% | 2.0 | 12 | 0 | ceiling |
| `dev-note-02` | note_taking | 6/6 | 6 | 100% | 2.0 | 12 | 0 | ceiling |
| `dev-note-03` | note_taking | 6/6 | 6 | 100% | 1.5 | 12 | 0 | ceiling |
| `dev-note-04` | note_taking | 6/6 | 6 | 100% | 3.2 | 12 | 0 | ceiling |
| `dev-report-01` | multi_step | 6/6 | 6 | 100% | 2.7 | 12 | 0 | ceiling |
| `dev-report-02` | multi_step | 6/6 | 6 | 100% | 2.5 | 12 | 0 | ceiling |
| `dev-report-03` | multi_step | 6/6 | 6 | 100% | 4.0 | 12 | 0 | ceiling |
| `dev-retrieve-01` | retrieval | 6/6 | 6 | 100% | 2.3 | 12 | 0 | ceiling |
| `dev-retrieve-02` | retrieval | 6/6 | 6 | 100% | 2.5 | 12 | 0 | ceiling |
| `dev-style-01` | house_style | 8/12 | 8 | 100% | 8.5 | 12 | 4 | ceiling |
| `dev-style-02` | house_style | 7/12 | 7 | 100% | 9.4 | 20 | 5 | ceiling |
| `dev-style-04` | house_style | 8/12 | 8 | 100% | 8.2 | 12 | 4 | ceiling |
| `dev-style-05` | house_style | 8/12 | 8 | 100% | 7.8 | 12 | 4 | ceiling |
| `dev-team-02` | team_convention | 22/26 | 22 | 100% | 8.3 | 20 | 4 | ceiling |
| `dev-team-03` | team_convention | 24/26 | 24 | 100% | 6.7 | 20 | 2 | ceiling |

## Budget-pinned tasks

These hit the step ceiling at least once, so their pass rate mixes the task with the budget. Raise `--max-steps` and re-run before treating any of them as a fixed difficulty.

- `dev-style-02`: 5 of 7 runs (71%), budget 20
- `dev-style-01`: 4 of 8 runs (50%), budget 12
- `dev-style-04`: 4 of 8 runs (50%), budget 12
- `dev-style-05`: 4 of 8 runs (50%), budget 12
- `dev-team-02`: 4 of 22 runs (18%), budget 20
- `dev-style-03`: 3 of 9 runs (33%), budget 12
- `dev-team-04`: 3 of 23 runs (13%), budget 20
- `dev-team-03`: 2 of 24 runs (8%), budget 20
- `dev-team-05`: 2 of 24 runs (8%), budget 20
- `dev-team-01`: 1 of 25 runs (4%), budget 20

## What to do about the ceiling

42 of 49 tasks passed every run. Replacing all of them is not the goal -- a dev set needs a stable baseline. The goal is to add, next to each ability being tested, a variant the model currently fails, and to keep the probe subset large enough that its result is not a coin flip.
