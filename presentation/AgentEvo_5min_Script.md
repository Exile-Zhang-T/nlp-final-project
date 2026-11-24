# AgentEvo — Five-Minute Presentation Script

## Confirmed format

- Each team has five minutes, followed by 30 seconds for transition.
- There is normally no Q&A.
- Presentation order: 34 of 41.
- All students attend in person in the classroom.
- Every team joins the same Zoom meeting and shares its own screen.
- The TA sends the in-class agent task link three presentation slots before our turn.
- The in-class task format is similar to the mid-test and does not require web search.

## Slide 1 — Cover (10 seconds)

> We built AgentEvo, a multi-agent collaboration system with verifiable delivery. In the next five minutes, I will cover our method, the mid-test results, the in-class evidence, and what we learned.

## Slide 2 — System flow (55 seconds)

> A user creates a group and sends a goal from the workbench. The Lead proposes a task graph with owners, dependencies and acceptance criteria. The host validates the DAG, schedules ready tasks in parallel, and hands accepted upstream artifacts to downstream workers.

> Each worker calls tools inside its own workspace, and commands run inside a Docker boundary. When a task finishes, the host stores artifact snapshots, execution evidence and dependency information. Only after review passes does the framework assemble the final project, run integration checks and publish the delivery. The model makes judgments. The host owns state and delivery.

## Slide 3 — Control plane (55 seconds)

> Three interfaces matter most. Execution: every agent has an isolated workspace and context, and communication goes through group chat, direct messages and the task board. Evidence: an artifact is a formal object with a hash, revision and provenance, not a filename guessed from chat. Repair: reviews return stable acceptance IDs and structured findings. Failed checks create dependent repair tasks, and original acceptance criteria are never silently weakened.

## Slide 4 — Mid-test (60 seconds)

> I will not merge different conditions into one attractive success rate. The HKGAI structural run on 19 November passed all six Canvas tasks. With DeepSeek, the latest three-way first-goal run passed two of three: newsroom and securities passed, while software still failed on evidence integrity. The full repair path also exposed fact-check corrections that were never applied to the published copy.

> The main bottleneck is no longer search. It is task closure, citation consistency and budget control. These are small-sample runs, not a full benchmark.

## Slide 5 — In-class test (60 seconds)

> The in-class task link arrives three slots before our turn. When the run starts, I will show four pieces of evidence.

> First, the task graph and dependencies. Second, the real command and tool results. Third, the artifact hash and revision. Fourth, the acceptance review, integration checks and final delivery.

> If any gate is missing, the result is failure or needs_attention. An agent saying it is done is not completion. If the link or API fails, I will switch to a saved run and explain the same four gates.

## Slide 6 — Reflection (50 seconds)

> We initially assumed that more agents would be better, but controlled experiments showed no stable gain. What changed outcomes was the interface: where results live, whether artifacts are structured, whether the scorer is consistent, and how long tasks are split.

> The system now records failures and repair paths, but its weaknesses remain task budgets, long model outputs and weak independence when every role uses the same base model. The next step is a finer acceptance matrix and deterministic repair checks, not more agents.

## Closing sentence (5 seconds)

> The value of multi-agent systems is not more models chatting. It is collaboration that remains verifiable, traceable and repairable.

## Pre-presentation checklist

1. Open the workbench with `python harness/run_groups.py`.
2. Keep Docker running and confirm the `agentevo-sandbox:latest` image exists.
3. Keep the DeepSeek credential configured; retain a saved successful run as fallback.
4. When the in-class task link arrives, send it to the group, start the task and keep task activity visible.
5. Do not install dependencies or edit code during the presentation.
