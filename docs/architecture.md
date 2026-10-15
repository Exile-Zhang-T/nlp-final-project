# System Architecture — agentevo

**Project:** Evolutionary Multi-Agent Collaboration System
**Course:** MAIE5221 / ARIN5202 (L1) Natural Language Processing
**Version:** 0.1.0 (round 1) · 2026-10-15

---

## 1. Summary

`agentevo` is a multi-agent core in which a Lead agent decomposes a goal, delegates
the sub-tasks to named teammates by capability, and every agent keeps its own
workspace and its own memory. Agents record what they did, distil reusable
lessons from their own history, retrieve those lessons on later tasks, and
retire experience that stops working.

The system is deliberately **independent of any agent framework**. That is what
lets it be evaluated on its own, and it is what makes a later move to DeepSeek
Harness plugins a thin integration rather than a rewrite.

Everything the system produces is plain text (`.md`, `.txt`, `.jsonl`), matching
constraint 2.4.

## 2. Requirement mapping

| Requirement | Where it lives | Status |
|---|---|---|
| 2.1 Direct and group messaging | `team.py` — durable mailbox, per-member queues | ✅ |
| 2.1 Autonomous delegation | `orchestrator.py` — Lead plans, matches capability tags, assigns owners | ✅ |
| 2.1 Human-in-the-loop | `agent.py` tool surface is designed for an `ask_user` tool; the pause/answer seam is not yet wired | ⚠️ partial |
| 2.2 Per-agent memory | `memory.py` — three layers, per-agent directory | ✅ |
| 2.2 Learning from success/failure | `evolution.py` + feedback loop in `agent.py` | ✅ |
| 2.2 Isolated workspace and filesystem | `workspace.py` — path guard, one root per agent | ✅ (in-process, not kernel-level) |
| 2.3 Web search / file ops / code execution / Git | file ops ✅ (`write_file`, `read_file`, `list_files`, `delete_file`); others pending | ⚠️ partial |
| 2.4 Plain-text only | enforced by task acceptance criteria and by the dev set's artifact extensions | ✅ |
| 2.5 Minimal UI | CLI (`demo/run_demo.py`, `harness/run_eval.py`) | ✅ |
| 2.6 DeepSeek or HKGAI only | `llm.py` — DeepSeek over plain HTTP, no OpenAI SDK | ✅ |
| Evaluation harness (completion rate, execution time) | `metrics.py` + `harness/run_eval.py` + `report.py` | ✅ |

## 3. Components

### 3.1 Isolation — `workspace.py`

Each agent owns a root directory. Every path a caller supplies is resolved with
`Path.resolve()` (which follows symlinks) and then checked for containment.
Absolute paths, `..` traversal, and symlink escapes raise `WorkspaceEscape` and
increment a per-workspace counter, which the report uses to show the guard
actually fired.

The guard is intentionally *not* kernel-level: it defends against a
cooperative agent that misuses its tools, not against arbitrary hostile code.
Upgrading means replacing `_resolve` with a container-backed backend; the
public surface (`read`/`write`/`list`/`delete`) does not change.

### 3.2 Coordination — `team.py`

State is an append-only JSONL event log; in-memory state is a projection
replayed at construction, so a restart restores the roster, the mailbox and the
board exactly.

* **Roster** — one Lead plus named teammates carrying capability tags.
* **Mailbox** — a message to an idle or running member is delivered
  immediately (`accepted`); a message to an inactive or failed member is
  queued and delivered when it wakes. Acknowledgements are idempotent.
* **Task board** — tasks carry dependency edges (a DAG) and an integer
  revision. Every mutation is compare-and-set: a caller passing a stale
  revision gets `StaleRevision` instead of silently overwriting a peer.
  `add_dependency` rejects any edge that would close a cycle.

### 3.3 Memory — `memory.py`

Three layers, one directory per agent:

| Layer | File | Contents |
|---|---|---|
| Episodic | `episodes.jsonl` | one record per attempt: outcome, score, duration, tool calls, retries, which memory was retrieved |
| Semantic | `lessons.jsonl` + `lesson_feedback.jsonl` | distilled statements plus append-only usage/success feedback |
| Procedural | `skills/*.md` + `skill_feedback.jsonl` | reusable operating templates with front-matter health |

**Lesson health is derived, never stored.** `used_count` and `success_count`
are replayed from the feedback log, and `status` is computed from them:

```
weight = (success_count + 1) / (used_count + 2)      # Bayesian smoothing
status = "deprecated" if used_count >= 5 and weight < 0.4 else "active"
```

Derivation rather than storage removes any possibility of the counters and the
files disagreeing.

**Retrieval** ranks active memory by `cosine_similarity × weight` over a
hand-written TF-IDF vectoriser, scoped to the task family. Candidates with zero
similarity are dropped: offering an unrelated lesson costs prompt tokens and
adds noise, so "no match" is a legitimate answer.

### 3.4 Evolution — `evolution.py`

Distillation groups episodes by task family, extracts the modal tool sequence
from the successful attempts, and contrasts it with the modal failing sequence.

Two guards keep the memory healthy:

* **Merge, do not duplicate.** A candidate whose cosine similarity to an
  existing lesson in the *same family* exceeds 0.75 is merged: the extra
  supporting episodes are appended as evidence rather than a near-identical
  second lesson. The family scoping matters — the generated statements share a
  template, so a cross-family comparison would silently swallow one family's
  experience. (This was a real bug found during development; see
  `tests/test_evolution.py::test_similar_lessons_from_different_families_are_not_merged`.)
* **Skills need repetition.** A procedure is only promoted to a `skills/*.md`
  template after it has succeeded at least twice.

Pruning is delegated to the derived `status` above, so a lesson that keeps
failing leaves the retrieval pool automatically. Deprecated lessons stay on
disk: they are the raw material for the failure analysis in the report.

### 3.5 Execution — `agent.py`, `orchestrator.py`

The agent loop is small and observable:

1. retrieve memory for the task family and inject it into the system prompt;
2. ask the model for one JSON action (`tool` or `final`);
3. execute the tool against the agent's workspace, or finish;
4. verify the workspace against the task's criteria;
5. record an episode and write success/failure feedback for each memory item
   that was offered.

Malformed model output is retried a bounded number of times and counted as a
retry, so a flaky model degrades the metrics instead of crashing the run. A
failed tool call is recorded and the loop continues.

The orchestrator turns a list of task specs into board entries, assigns each to
the teammate whose tags match, executes them in order, and records every step
in the metrics store. A claim that is rejected (blocked, contended, stale) is
recorded as a failed step rather than aborting the goal.

### 3.6 Measurement — `metrics.py`, `report.py`

Two headline metrics are required by the assignment — **task completion rate**
and **execution time** — and two more are recorded because the project's claim
is about evolution: **tool calls** and **retries** should fall as memory
accumulates.

The report is generated from the run log, never hand-transcribed. It contains
the headline metrics, the evolution curve (grouped by attempt index and split
per run label), a per-family breakdown, the ablation comparison, failure modes
bucketed by cause, and the memory-evolution table.

## 4. Data flow

```
human goal
   │
   ▼
Lead ── plans steps ──▶ task board (deps + CAS revisions)
   │                         │
   │        capability match │
   ▼                         ▼
teammate agent ◀──── claim(task)
   │
   ├─ retrieve(family) ──▶ lessons / skills ──▶ injected into system prompt
   ├─ tool calls ─────────▶ own workspace (path-guarded)
   ├─ verify(criteria) ───▶ outcome + score
   └─ record episode + feedback
   │
   ▼
distil → merge/append → prune
   │
   ▼
metrics → report.md
```

## 5. Interfaces

| Component | Interface |
|---|---|
| LLM | `complete(messages) -> str`; `ScriptedLLM`, `RuleLLM`, `DeepSeekLLM` |
| Workspace | `Workspace(agent_id, root)`; `read/write/append/list/delete/exists`; raises `WorkspaceEscape` |
| Team | `add_member`, `send(sender,target,content) -> accepted\|queued`, `add_task(deps,write_scopes)`, `claim/complete/release/cancel(task_id, member, expected_revision)` |
| Memory | `retrieve(description, k, task_family)`, `record_episode`, `add_lesson`, `record_feedback`, `add_skill`, `record_skill_outcome`, `prune` |
| Evolver | `should_distill(family)`, `distill(family)`, `distill_all()` |
| Orchestrator | `plan(goal)`, `run_specs(specs, run_label, distill_every, chain_dependencies)` |
| Metrics | `record(RunRecord)`, `overall/by_label/by_family/by_attempt_index/compare_labels` |

## 6. Testing

154 automated tests, run with `python -m pytest tests/ -q`.

Five layers, matching the plan:

1. **Unit** — the weight formula, TF-IDF retrieval, DAG validation, CAS
   conflicts, path refusal, reply parsing.
2. **Property-based (Hypothesis)** — invariants rather than examples:
   * no generated relative path may resolve outside its workspace;
   * a task never ends up with an ambiguous owner under any sequence of
     claim/complete/release/cancel;
   * mail is never lost and never duplicated (send *N*, account for exactly *N*);
   * a lesson's weight is always inside `(0, 1)`.
3. **Integration** — team + memory + workspace + orchestrator acting together.
4. **End-to-end** — the full 20-task dev set, determinism across two runs, and
   the ablation direction.
5. **Failure injection** — unparsable model replies, unknown tools, missing
   files, sandbox escapes, step-budget exhaustion, blocked and contended
   claims, oversized writes, mailbox and member limits.

Two bugs found by these tests during development are worth recording, because
they are exactly the class of defect the suite is meant to catch:

* a generic `TeamError` escaped from `claim` on a completed task (fixed by
  adding `TaskAlreadyDone`);
* cross-family lesson merging silently discarded one family's experience
  (fixed by scoping the dedup comparison to the family).

## 7. Known limitations and next steps

| Limitation | Consequence | Next step |
|---|---|---|
| Sandbox is a path guard, not kernel isolation | A malicious tool implementation could still reach the host | Container backend behind the same interface |
| Web search, code execution and Git tools absent | 2.3 is only partly satisfied | Add tool plugins |
| HITL seam not wired to the model | 2.1's "proactively ask the human" is designed but not exercised | Add an `ask_user` tool that suspends the loop |
| Mock model is deterministic by construction | The measured improvement demonstrates the *mechanism*, not that a real model learns | Run the ablation against DeepSeek |
| Execution time near zero under the mock | Timing figures are not meaningful in mock runs | The report flags this explicitly |
| No dsh plugin integration yet | The system is standalone | Wrap `Evolver`/`AgentMemory` behind dsh tools |
