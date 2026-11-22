# Mid_Test dynamic-budget rerun — 2026-11-18

> Dated Mid_Test experiment using the scenario runner. For comparison see the [other documented run](mid-test-structural-2026-11-19.md). The web workbench has its own intake, membership and recovery paths. [Current architecture](../../docs/multi-group-design.md)

This run used the dynamic per-task budget implementation on branch
`feat/dynamic-task-budgets`.

## Result

| Scenario | Task 1 | Task 2 |
|---|---|---|
| Software engineering | `needs_attention` | `needs_attention` |
| Newsroom | `failure` | `failure` |
| Securities fund | `failure` | stopped, no final result |

No scenario reached top-level success. The second securities run was stopped
after its research/HTML task produced no events for more than 15 minutes; the
process was confirmed stopped afterward.

## Dynamic-budget evidence

The Lead did emit task-level budgets. For the newsroom run, the first plan
assigned the research task `max_steps=25`; after that task exhausted its budget,
the replan raised it to `max_steps=40`. The retry then produced the research
dossier successfully. This confirms the mechanism is wired through planning,
validation and Agent execution.

The remaining bottlenecks were independent of per-task step count:

- evidence review exceeded the review-context budget in both software runs;
- a fact-check task still exhausted a 15-step task budget;
- artifact filename collisions failed one newsroom verification;
- the final securities research/HTML task stalled for over 15 minutes before
  the run was stopped.

## Conclusion

Dynamic task budgets are working, but they are not sufficient by themselves.
The next fixes should be a separate, bounded review-evidence budget, a total
wall-clock/API timeout for a task, and stronger artifact filename/deliverable
validation. Do not describe this rerun as a Mid_Test pass.
