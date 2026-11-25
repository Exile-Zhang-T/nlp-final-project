# Natural-language task execution

The workbench accepts an ordinary request such as “Build a word counter with tests and a Chinese usage guide.” Users may send it as text, mention Lead, or send an unaddressed text attachment. They need not prescribe filenames, roles or a graph. After intake, the user starts the task from the group. The group service persists the goal and originating message ID. See [group conversations and identities](multi-group-design.md).

## Contract between Lead and the scheduler

Lead proposes a graph of task keys, descriptions, assignees, reasons, dependencies, semantic deliverables and acceptance criteria. The host allocates task IDs, validates member references and rejects cycles. An invalid initial plan gets at most two repair attempts. Missing essential information can produce a question for the human. The current group roster and eligible friends are provided separately. An invite references a friend's stable ID and name. A create or add_skill proposal includes the reason, skill and procedure and requires human approval. A proposed owner can be assigned in the graph that adds them.

Different owners can run ready tasks concurrently. Each owner runs one task at a time within a group. The workbench defaults to a six-task initial limit, three concurrent tasks, a goal-wide 200-step pool and two Lead replanning decisions. Ordinary tasks receive 60 steps; complex tasks may request up to 80. Unused steps return to the shared pool, which also funds dependent tasks and repairs. Optional per-task controls also include deadline_sec (30–3600) and context limits for room text and memory retrieval. Worker requests carry stable `task_XXX:AC-NN` acceptance IDs, and URL fetching is capped at eight calls per task. Deadlines are checked between actions. See [implementation](../src/agentevo/goals.py).

## Evidence and handoff

In managed mode a member calls `submit_artifact` with a title and one source: existing workspace path, inline content, or an accepted direct-upstream artifact ID. The registry snapshots content and records author, task, plan version, revision and hash. Register an edited file again to make its new revision available. Acceptance releases artifacts to direct dependents. A failed attempt may provide drafts for a retry; a draft still needs registration and review. The older explicit `outputs`/submission-manifest protocol remains available to existing evaluators.

Member tools use typed arguments and one action per step. HKGAI's native calls and structured replies pass through local validation. A valid response describes a proposed action. The host tool result supplies execution evidence. The runtime can prompt a member after repeated exploratory calls, and reminds it of the remaining budget each turn below half. A step-limit result can still be accepted if the required outputs and review support it.

## Lead feedback and review budgets

Significant feedback stops new dispatch until active work has drained. Lead can keep the graph, submit a bounded revision or request human attention. Revised graphs preserve successful work and user obligations. A new repair that cites an accepted artifact automatically depends on the task that produced it, so the artifact is copied into the repair workspace. Bounded final-review findings are also included in the repair description. Repair capacity allows up to two additional task slots above the initial cap, subject to the global cap of 32. Format repair and business replanning have separate bounds. The group receives progress events while the evidence and graph versions are written under the run directory.

Review defaults to 160,000 JSON characters, configurable from 20,000 to 500,000. Repeated long content can share an immutable reference. Oversized evidence is assessed in fragments of up to 48,000 characters with a cap of 64. A failed review may return up to twelve findings, each with a stable ID, artifact, location and required change; the next repair receives that structured list. The final review uses task review records and integration evidence. These limits refer to evidence preparation; model context and transport failures have their own handling. [Evidence packing](../src/agentevo/attachments.py) · [Connection recovery](../src/agentevo/recovery.py)

## Completion and inspection

Lead submits the registered artifact IDs, destination paths, run instructions and checks through `assemble_project`. The framework assembles a clean candidate and runs the specified integration checks there. A code project requires a check; its value depends on which behavior it exercises. On successful final acceptance the framework publishes the project and notifies the human in the group. Inspect `metrics/goals/<run>/result.json` for the outcome, `delivery/` for accepted subtask artifacts and `output/` for the final package. Failed integration may trigger replanning.

For reproducible experiments an internal caller can use `Scenario.run_goal(goal, inputs=..., on_event=...)`. The web app wraps this call with group ownership, approvals, human message delivery and request recovery. The fixed-family evaluator exercises a separate experimental path. [Group entry point](../harness/run_groups.py) · [Project assembly](../src/agentevo/project.py)
