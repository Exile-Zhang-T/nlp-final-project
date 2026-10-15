# Calibration report — which tasks can measure anything

Source logs: `report-real-budget12.runs.jsonl`, `report-real-docker-noroom.runs.jsonl`, `report-real-families.runs.jsonl`, `report-real-guarded-noroom.runs.jsonl`, `report-real-hard-fixed.runs.jsonl`, `report-real-noroom.runs.jsonl`, `report-real.runs.jsonl`
Tasks seen: 49 · minimum runs per task: 3

Runs that ran out of steps are excluded from the pass rates below: a run cut short by the budget measures the budget, not the task. Their count is kept in the `Pinned` column.

| Verdict | Tasks | Share | Meaning |
|---|---|---|---|
| **headroom** | 5 | 10.2% | mixed results — the only tasks that carry information |
| ceiling | 44 | 89.8% | passed every run — no headroom |
| floor | 0 | 0.0% | failed every run — broken or impossible |
| thin | 0 | 0.0% | not enough runs to judge |
| budget-bound | 0 | 0.0% | every run was cut short by the budget |

| Task | Family | Runs | Passed | Rate | Mean tools | Budget | Pinned | Verdict |
|---|---|---|---|---|---|---|---|---|
| `dev-code-01` | code_writing | 4/4 | 3 | 75% | 2.8 | — | 0 | headroom |
| `dev-implicit-02` | implicit_standard | 3/3 | 2 | 67% | 11.0 | 20 | 0 | headroom |
| `dev-team-01` | team_convention | 23/24 | 22 | 96% | 7.1 | 20 | 1 | headroom |
| `dev-team-04` | team_convention | 23/24 | 17 | 74% | 7.6 | 20 | 1 | headroom |
| `dev-team-05` | team_convention | 23/24 | 16 | 70% | 6.0 | 20 | 1 | headroom |
| `dev-brief-01` | ambiguous_brief | 4/4 | 4 | 100% | 6.0 | — | 0 | ceiling |
| `dev-brief-02` | ambiguous_brief | 4/4 | 4 | 100% | 5.0 | — | 0 | ceiling |
| `dev-code-02` | code_writing | 4/4 | 4 | 100% | 6.2 | — | 0 | ceiling |
| `dev-code-03` | code_writing | 4/4 | 4 | 100% | 4.0 | — | 0 | ceiling |
| `dev-constraint-01` | constraint_stack | 3/3 | 3 | 100% | 2.7 | 20 | 0 | ceiling |
| `dev-constraint-02` | constraint_stack | 3/3 | 3 | 100% | 5.0 | 20 | 0 | ceiling |
| `dev-constraint-03` | constraint_stack | 3/3 | 3 | 100% | 4.7 | 20 | 0 | ceiling |
| `dev-constraint-04` | constraint_stack | 3/3 | 3 | 100% | 3.7 | 20 | 0 | ceiling |
| `dev-edit-01` | file_editing | 4/4 | 4 | 100% | 3.2 | — | 0 | ceiling |
| `dev-edit-02` | file_editing | 4/4 | 4 | 100% | 4.5 | — | 0 | ceiling |
| `dev-edit-03` | file_editing | 4/4 | 4 | 100% | 3.5 | — | 0 | ceiling |
| `dev-exact-01` | exact_computation | 4/4 | 4 | 100% | 2.0 | — | 0 | ceiling |
| `dev-exact-02` | exact_computation | 4/4 | 4 | 100% | 1.5 | — | 0 | ceiling |
| `dev-exact-03` | exact_computation | 4/4 | 4 | 100% | 2.5 | — | 0 | ceiling |
| `dev-exact-04` | exact_computation | 4/4 | 4 | 100% | 1.5 | — | 0 | ceiling |
| `dev-exec-01` | code_execution | 4/4 | 4 | 100% | 3.2 | — | 0 | ceiling |
| `dev-exec-02` | code_execution | 4/4 | 4 | 100% | 3.2 | — | 0 | ceiling |
| `dev-extract-01` | data_extraction | 4/4 | 4 | 100% | 4.8 | — | 0 | ceiling |
| `dev-extract-02` | data_extraction | 4/4 | 4 | 100% | 6.0 | — | 0 | ceiling |
| `dev-extract-03` | data_extraction | 4/4 | 4 | 100% | 7.0 | — | 0 | ceiling |
| `dev-extract-04` | data_extraction | 4/4 | 4 | 100% | 6.5 | — | 0 | ceiling |
| `dev-harvest-01` | source_harvesting | 4/4 | 4 | 100% | 3.5 | — | 0 | ceiling |
| `dev-harvest-02` | source_harvesting | 4/4 | 4 | 100% | 2.5 | — | 0 | ceiling |
| `dev-harvest-03` | source_harvesting | 4/4 | 4 | 100% | 3.2 | — | 0 | ceiling |
| `dev-implicit-01` | implicit_standard | 3/3 | 3 | 100% | 9.0 | 20 | 0 | ceiling |
| `dev-implicit-03` | implicit_standard | 3/3 | 3 | 100% | 6.3 | 20 | 0 | ceiling |
| `dev-implicit-04` | implicit_standard | 3/3 | 3 | 100% | 10.3 | 20 | 0 | ceiling |
| `dev-implicit-05` | implicit_standard | 3/3 | 3 | 100% | 6.0 | 20 | 0 | ceiling |
| `dev-note-01` | note_taking | 4/4 | 4 | 100% | 2.2 | — | 0 | ceiling |
| `dev-note-02` | note_taking | 4/4 | 4 | 100% | 2.0 | — | 0 | ceiling |
| `dev-note-03` | note_taking | 4/4 | 4 | 100% | 1.8 | — | 0 | ceiling |
| `dev-note-04` | note_taking | 4/4 | 4 | 100% | 3.2 | — | 0 | ceiling |
| `dev-report-01` | multi_step | 4/4 | 4 | 100% | 2.5 | — | 0 | ceiling |
| `dev-report-02` | multi_step | 4/4 | 4 | 100% | 2.8 | — | 0 | ceiling |
| `dev-report-03` | multi_step | 4/4 | 4 | 100% | 5.0 | — | 0 | ceiling |
| `dev-retrieve-01` | retrieval | 4/4 | 4 | 100% | 2.5 | — | 0 | ceiling |
| `dev-retrieve-02` | retrieval | 4/4 | 4 | 100% | 2.5 | — | 0 | ceiling |
| `dev-style-01` | house_style | 8/10 | 8 | 100% | 8.0 | 12 | 2 | ceiling |
| `dev-style-02` | house_style | 7/10 | 7 | 100% | 9.0 | 20 | 3 | ceiling |
| `dev-style-03` | house_style | 8/10 | 8 | 100% | 8.0 | 12 | 2 | ceiling |
| `dev-style-04` | house_style | 8/10 | 8 | 100% | 7.7 | 12 | 2 | ceiling |
| `dev-style-05` | house_style | 8/10 | 8 | 100% | 7.0 | 12 | 2 | ceiling |
| `dev-team-02` | team_convention | 22/24 | 22 | 100% | 8.1 | 20 | 2 | ceiling |
| `dev-team-03` | team_convention | 24/24 | 24 | 100% | 6.2 | 20 | 0 | ceiling |

## Budget-pinned tasks

These hit the step ceiling at least once, so their pass rate mixes the task with the budget. Raise `--max-steps` and re-run before treating any of them as a fixed difficulty.

- `dev-style-02`: 3 of 7 runs (43%), budget 20
- `dev-style-01`: 2 of 8 runs (25%), budget 12
- `dev-style-03`: 2 of 8 runs (25%), budget 12
- `dev-style-04`: 2 of 8 runs (25%), budget 12
- `dev-style-05`: 2 of 8 runs (25%), budget 12
- `dev-team-02`: 2 of 22 runs (9%), budget 20
- `dev-team-01`: 1 of 23 runs (4%), budget 20
- `dev-team-04`: 1 of 23 runs (4%), budget 20
- `dev-team-05`: 1 of 23 runs (4%), budget 20

## What to do about the ceiling

44 of 49 tasks passed every run. Replacing all of them is not the goal -- a dev set needs a stable baseline. The goal is to add, next to each ability being tested, a variant the model currently fails, and to keep the probe subset large enough that its result is not a coin flip.
