# AgentEvo Presentation Cheat Sheet

## One-minute mental model

```text
User goal
-> Lead plan
-> Task DAG
-> Workers + tools
-> Artifact snapshots
-> Review findings
-> Clean integration
-> Delivery
```

**Model decides. Host records, validates and gates.**

## The five terms

- **Task graph:** dependency-aware work plan.
- **Artifact:** immutable snapshot with hash and revision.
- **Evidence:** real tool output, not the worker's claim.
- **Review:** maps artifacts and execution to acceptance IDs.
- **Repair:** structured finding becomes a dependent repair task.

## Slide 2 — System flow

Say:

> One goal enters through the workbench. The Lead proposes a DAG. The scheduler dispatches ready tasks. Workers use tools in private workspaces. The host records artifacts and execution evidence. Review and clean integration decide whether the project ships.

## Slide 3 — Reliability

Say:

> Reliability comes from three interfaces. Execution is isolated by workspace and Docker. Evidence is durable through artifact snapshots. Repair is structured through stable acceptance IDs and dependent repair tasks.

## Slide 4 — Mid-test

Say:

> The HKGAI structural run passed six of six tasks. With DeepSeek, the latest first-goal run passed two of three. The remaining bottleneck moved from search access to task closure and evidence consistency. These are small-sample runs, not a full benchmark.

Do not say:

- "The system always passes."
- "Multi-agent is always better."
- "The 6/6 and 2/3 runs are directly comparable."

## Slide 5 — In-class test

Point to:

1. task graph and dependencies;
2. command/tool output;
3. artifact hash/revision;
4. AC review, integration and delivery.

If asked whether an agent can just claim success:

> No. The host checks accepted snapshots and actual execution evidence.

## Slide 6 — Reflection

Say:

> More agents do not guarantee better outcomes. Interfaces changed outcomes: where results live, how artifacts are structured, how acceptance is evaluated and how long tasks are split.

## Memorable final sentence

> The value of multi-agent systems is not more models chatting. It is collaboration that remains verifiable, traceable and repairable.
