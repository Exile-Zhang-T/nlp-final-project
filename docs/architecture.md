# System Architecture — agentevo

## Current group architecture

The application starts at `harness/run_groups.py`. The web layer calls GroupService, which owns a persistent identity directory, public groups, private conversations and human approvals. A group starts with Lead and the selected roles, or with engineer, writer and researcher by default. The goal comes from a group message or a Lead-reviewed attachment. A stable identity may work in multiple groups concurrently; its workspaces and execution contexts are group-local while its personal record retains participation across groups.

Lead proposes dependencies, owners and verifiable outcomes. The scheduler validates the DAG, runs ready owners concurrently and feeds execution evidence back for bounded replanning. Lead can invite a directory friend directly. Creating a new identity or extending a skill requires an explicit approval. The host owns communication, snapshots and dependency handoff. Member commands use reusable Linux containers on Windows and macOS. Final delivery requires successful project assembly and review; the human receives a linkable location in the group.

| Inspection point | Source or evidence |
| --- | --- |
| Identity-bound learning and group isolation | [Verified skill observations and per-run portfolios](../src/agentevo/skill_experience.py), [concurrent-room regression](../tests/test_skill_experience.py) |
| Human routing and data boundaries | [Group service](../src/agentevo/groups.py), [recovery](../src/agentevo/recovery.py) |
| Planning, membership and execution evidence | [Goal runner](../src/agentevo/goals.py), [capability changes](../src/agentevo/capabilities.py) |
| Composition of independently produced files | [Artifact registry](../src/agentevo/artifacts.py), [project assembly](../src/agentevo/project.py) |
| Research-to-product decisions | [Design history](top-level-design.md), [Docker runtime](docker-runtime.md) |

## Archived course architecture · v0.2.1

The numbered sections below document the earlier evaluator and its original isolation experiments. References there to Seatbelt, subprocess fallbacks, fixed task families and test totals apply to that version.

**Project:** Evolutionary Multi-Agent Collaboration System
**Course:** MAIE5221 / ARIN5202 (L1) Natural Language Processing
**Version:** 0.2.1 (archived research architecture) · 2026-10-20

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
| 2.1 Direct messaging | `team.py` durable mailbox, reachable from the loop via `post_message(target=<member>)`, drained at the start of each sub-task | ✅ (wired in this round; it was library-only before, and `target` was merely a label) |
| 2.1 **Multi-agent + human group chat** | `room.py` — one ordered transcript every participant reads | ✅ |
| 2.1 Autonomous delegation | `orchestrator.py` — the Lead plans, matches capability tags, prefers the teammate with the better record on that family, and broadcasts the assignment. **Teammates can delegate too**: the `task_board` tool exposes `list` / `claim` / `complete` / `release` / `add`, so an agent can see the queue, take work from it, give it back, and put new work on it | ✅ Both halves. Until this round only the Lead could reach the board — the same defect class as the mailbox, recorded three times now. A test asserts every registered tool is either reachable from an agent's context or refused by its own declared policy, which is the guard against a fourth recurrence. Remaining limit: a hand-off goes on the queue (`owner=None`), so directed assignment still means `post_message` plus a claim |
| 2.1 Human-in-the-loop | `hitl.py` (channels + approval policy) + the `ask_user` tool; the `ambiguous_brief` task family cannot be passed without asking | ✅ the gate fails **closed**: if it cannot ask (no channel, or the sub-task's question budget is spent) an action that needs approval is refused rather than run |
| 2.2 Per-agent memory | `memory.py` — three layers, per-agent directory | ✅ |
| 2.2 Learning from success/failure | `evolution.py` + the feedback loop in `agent.py` | ✅ (mechanism proven; see the mock caveat below) |
| 2.2 Isolated workspace and filesystem | `workspace.py` path guard **plus** `sandbox.py` execution backends | ✅ with the default `guarded` (kernel path blacklist) or `docker`; the `subprocess` fallback does not confine reads, which a real-model escape demonstrated (§3.2) |
| 2.3 Internet search and retrieval | `tools.py::WebSearchTool` + pluggable backends (`FixtureSearchBackend`, `DuckDuckGoBackend`) | ✅ the live backend now parses the markup the endpoint actually serves, and the opt-in `AGENTEVO_LIVE_SEARCH=1` test passes against it |
| 2.3 File operations | `write_file`, `read_file`, `list_files`, `delete_file`, `search_files` | ✅ |
| 2.3 Writing, testing, executing code | `run_command`, `run_python`, both routed through the sandbox | ✅ |
| 2.3 Version control | `git` tool (`status`/`log`/`add`/`commit`/`push`, push gated on approval) | ✅ |
| 2.4 Plain-text only | enforced by the dev set's acceptance criteria and artifact extensions | ✅ |
| 2.5 Minimal UI | CLI (`demo/run_demo.py`, `harness/run_eval.py`, `harness/diagnostics.py`), and the project's capabilities exposed as a **DeepSeek Harness plugin** so the frontend is dsh's own | ✅ *both* the CLI and dsh's UI render the system. The project no longer ships a hand-rolled web frontend: an early standard-library workbench was retired in favour of dsh's (`integrations/dsh-plugin/`), because maintaining two frontends where one is worse is not a feature |
| 2.6 DeepSeek or HKGAI only | `llm.py` — DeepSeek over plain HTTP, no OpenAI SDK | ✅ |
| Evaluation harness (completion rate, execution time) | `metrics.py` + `harness/run_eval.py` + `report.py`, plus tool-call/retry/human-question counters | ✅ |
| Deliverable 2 (architecture document) | this file, plus `research/history/技术报告.md` | ✅ |
| Deliverable 3 (performance report) | `research/reports/report-real-guarded-noroom.md` (real model); `research/reports/report.md` is the mock/plumbing report | ✅ |
| Deliverable 1 (commit history) | repository history | ⚠️ see the note below |
| Deliverable 4 (week-13 presentation) | pending | ⬜ |

**Two caveats a grader should read as part of the table.**

First, the evolution mechanism is proven with a **deterministic mock model**. That
demonstrates that distillation, retrieval, prompt injection and the resulting
behaviour change all work and are measurable. It does *not* demonstrate that a
real model improves. Running the same ablation against DeepSeek is the single
highest-value next experiment.

Second, deliverable 1 requires commit history proving that **every** team member
contributed throughout the half-semester. This round was produced by one author
as a bootstrap, so that requirement is not yet satisfied and must be addressed
by genuine team contributions from here on.

## 3. Components

### 3.1 Isolation — `workspace.py`

Each agent owns a root directory. Every path a caller supplies is resolved with
`Path.resolve()` (which follows symlinks) and then checked for containment.
Absolute paths, `..` traversal, and symlink escapes raise `WorkspaceEscape` and
increment a per-workspace counter, which the report uses to show the guard
actually fired.

Containment is a check on *names*, so a hard link needs its own rule: it is a
second name for the same inode, and creating one needs no access to the target,
which let a `run_command` plant a link to the answer key inside the workspace
and then read it back through the file tools. A file whose `st_nlink` exceeds 1
is therefore refused by `read`/`write`/`append` and hidden from
`list`/`walk` — a workspace file is expected to have exactly one name.

The guard is intentionally *not* kernel-level: it defends against a
cooperative agent that misuses its tools, not against arbitrary hostile code.
Upgrading means replacing `_resolve` with a container-backed backend; the
public surface (`read`/`write`/`list`/`delete`) does not change.

### 3.2 Process isolation — `sandbox.py`

`workspace.py` guards paths; `sandbox.py` guards processes. The distinction
matters because a path guard cannot see `rm -rf ~`: that command never touches
the file API.

Three backends share one interface:

| Backend | Guarantee |
|---|---|
| `SeatbeltSandbox` (the default, selected by `guarded`) | runs under `sandbox-exec` with a profile that hides the home tree and the launch directory, then re-allows the agent's own workspace. Kernel-enforced and ~7 ms per call, but a blacklist rather than a whitelist |
| `SubprocessSandbox` | cwd pinned to the workspace, environment rebuilt from an allow-list, `HOME` redirected into the workspace, wall-clock timeout that kills the whole process group, 64 KB output cap, executable allow-list. **No filesystem boundary** — the fallback for hosts without `sandbox-exec` |
| `DockerSandbox` | the workspace bind-mounted at `/workspace`, `--network none`, `--read-only` root, `--memory`/`--cpus`/`--pids-limit` caps |

The container backend is verified by test rather than by assertion: inside it,
`ls /Users` reports *No such file or directory*, a TCP connection to `1.1.1.1:53`
fails, and a file written to `/workspace` appears on the host. The subprocess
backend is confinement by convention — it stops accidents and credential
leakage, not a determined attacker.

**This was not a theoretical caveat; it was exploited.** During the round-4
real-model evaluation an agent escaped its workspace with
`git rev-parse --show-toplevel`, read `src/agentevo/tasks.py` — which contains
the acceptance criteria for the task it was failing — and also read artefacts
left behind by earlier runs under `.eval-work/`. The path guard protects the
file tools; it does not protect `run_command`, and a shell is enough to walk
around it. Two paired tests now pin this down
(`test_the_subprocess_backend_confines_by_convention_not_by_kernel` and
`test_the_container_backend_refuses_the_same_escape`), and every conclusion in
this repository now states which backend it was measured on.

The default has since been raised from `subprocess` to `guarded`, which takes
the Seatbelt profile when the host offers one. Replaying the same three attacks
against it: reading `src/agentevo/tasks.py` fails with *Operation not
permitted*, `git rev-parse --show-toplevel` fails outright, and `.eval-work/`
is not listable — while ordinary work inside the workspace is untouched. The
`subprocess` backend is kept for hosts without `sandbox-exec` and for test
speed, and it now describes itself in `describe_backends()` as having no
filesystem boundary, which is what `harness/diagnostics.py` prints.

### 3.3 Coordination — `team.py`, `room.py`

State is an append-only JSONL event log; in-memory state is a projection
replayed at construction, so a restart restores the roster, the mailbox and the
board exactly.

* **Roster** — one Lead plus named teammates carrying capability tags.
* **Mailbox** — private half of requirement 2.1. `post_message` with a member
  name sends here; with `team` it broadcasts to the room instead, and a private
  send never falls back to a broadcast. A message to an idle or running member
  is delivered immediately (`accepted`); to an inactive or failed member it is
  queued and delivered when it wakes. Delivery and *reading* are separate
  steps: `inbox()` returns everything not yet acknowledged, and an agent
  acknowledges a message as it reads it, which is what makes each message
  consumed exactly once. Both `room_in_prompt` and `inbox_in_prompt` can be
  switched off so an experiment can hold these channels still.
* **Task board** — tasks carry dependency edges (a DAG) and an integer
  revision. Every mutation is compare-and-set: a caller passing a stale
  revision gets `StaleRevision` instead of silently overwriting a peer.
  `add_dependency` rejects any edge that would close a cycle.
* **Identity allocation** — a message's `msg-NNNN` and a task's `task-N` are
  derived from the log, so they are allocated inside the same lock that
  appends the event (`_commit_built`). Allocating outside it lets two
  processes compute the same next id and then lose one of the events at
  replay; the create path and the compare-and-set path now share the rule.

### 3.4 Memory — `memory.py`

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
floor  = clamp(3, family_attempts, 5)                # evidence this family can supply
status = "deprecated" if used_count >= floor and weight < 0.4 else "active"
```

Derivation rather than storage removes any possibility of the counters and the
files disagreeing. The retirement floor adapts to the family's sample size:
a fixed five was unreachable for a family attempted only four times, so bad
advice on the families with the least evidence to spare was the advice that
could never be retired. Three is the bottom because two failures are
indistinguishable from a coin.

**Retrieval** ranks active memory by `cosine_similarity × weight` over a
hand-written TF-IDF vectoriser, scoped to the task family. Candidates with zero
similarity are dropped: offering an unrelated lesson costs prompt tokens and
adds noise, so "no match" is a legitimate answer.

### 3.5 Evolution — `evolution.py`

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

### 3.6 Execution — `agent.py`, `orchestrator.py`, `tools.py`, `hitl.py`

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

### 3.7 Measurement — `metrics.py`, `report.py`

Two headline metrics are required by the assignment — **task completion rate**
and **execution time** — and two more are recorded because the project's claim
is about evolution: **tool calls** and **retries** should fall as memory
accumulates.

The report is generated from the run log, never hand-transcribed. It contains
the headline metrics, the evolution curve (grouped by attempt index and split
per run label), a per-family breakdown, the ablation comparison, failure modes
bucketed by cause, and the memory-evolution table.

### 3.8 Operations — `config.py`, `log.py`, `trace.py`, `export.py`, `health.py`

Everything above is about doing the work; this layer is about noticing when it
stops working. It exists because the only way to find out what a run had done
was to read the stores afterwards -- and a store is a record meant for replay,
not a log meant for watching.

| Module | Question it answers | Deliberate limit |
|---|---|---|
| `config.py` | what configuration is this process running with? | an unreadable yes/no value raises instead of falling back to the default — a silent default is how a live network check went unrun for several rounds |
| `log.py` | what happened, in a shape a machine can read? | one JSON object per line, level defaults to `warning`, so an unconfigured process writes almost nothing |
| `trace.py` | where did the time go? | spans nest and their stack is per thread; a shared stack would make one agent the parent of another's work |
| `export.py` | what are the numbers right now? | Prometheus text plus one `health` document, dependency-free |
| `health.py` | is this store usable? | exit `0` healthy, `2` damaged, `3` unreadable configuration — different problems, different owners |

`deploy/` carries the launchd and systemd units and says what is deliberately
absent: no container image, no metrics HTTP server, no log rotation, and no
alerting thresholds. This repository does not know what a healthy completion
rate is for a given task set, and guessing would produce alerts nobody trusts.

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

644 automated tests, run with `python -m pytest tests/ -p no:cacheprovider`.

Five layers, matching the plan:

(A sixth was added later: **mutation testing** — `harness/mutate.py` injects 52
deliberate defects into a throwaway copy and requires the suite to go red for
each. It answers "do these tests catch anything", which coverage cannot.)

1. **Unit** — the weight formula, TF-IDF retrieval, DAG validation, CAS
   conflicts, path refusal, reply parsing, every tool body, every sandbox
   backend, the human channels, and the approval policy.
2. **Property-based (Hypothesis)** — invariants rather than examples:
   * no generated relative path may resolve outside its workspace;
   * a task never ends up with an ambiguous owner under any sequence of
     claim/complete/release/cancel;
   * mail is never lost and never duplicated (send *N*, account for exactly *N*);
   * a lesson's weight is always inside `(0, 1)`;
   * a broadcast is never lost or reordered (post *N*, read exactly *N* in order).
3. **Integration** — team + memory + workspace + orchestrator acting together,
   and a second group covering HITL, the room, and the sandbox inside the agent
   loop.
4. **End-to-end** — the full 40-task dev set, determinism across two runs, and
   the ablation direction.
5. **Failure injection** — unparsable model replies, unknown tools, missing
   files, sandbox escapes, step-budget exhaustion, blocked and contended
   claims, oversized writes, mailbox and member limits, command timeouts,
   non-zero exits, and network egress from inside a container.

Defects these tests caught during development are worth recording, because they
are exactly the class the suite is meant to catch:

* a generic `TeamError` escaped from `claim` on a completed task (fixed by
  adding `TaskAlreadyDone`);
* cross-family lesson merging silently discarded one family's experience
  (fixed by scoping the dedup comparison to the family);
* `RoomMessage.as_dict` emitted its own `kind` key, which collided with the log
  event's `kind` discriminator and made every message rejected on replay (fixed
  by renaming it to `message_kind`);
* the sandbox's executable allow-list omitted `git`, so the version-control tool
  — an explicit requirement 2.3 capability — could never run;
* a refused `ask_user` call (no channel attached) was still counted as a
  question asked, inflating a governance metric.

## 7. Known limitations and next steps

| Limitation | Consequence | Next step |
|---|---|---|
| `run_command` walks around the path guard on hosts without `sandbox-exec` | A real-model agent read the answer key out of `src/agentevo/tasks.py` | macOS now defaults to the Seatbelt profile; **Linux still falls back to `subprocess`**, so add a `bwrap` backend there |
| The Seatbelt profile is a blacklist | It blocks the escape that happened but not every host path | Enumerate interpreter and library paths into a whitelist, or use the container |
| ~~The Seatbelt profile silently denied nothing for a temp-dir workspace~~ | The rule was emitted only when the workspace sat *inside* a denied tree, so the demo (which uses `mkdtemp`) and every pytest run got a profile with zero `deny` rules — `allow default` plus a workspace re-allow. The evaluation harness was unaffected: `.eval-work` is under both home and the launch directory, which is why the recorded rounds were protected | **Fixed** — the rule is emitted unconditionally and the workspace re-allow composes on top. Guarded by the `seatbelt-denies-only-when-nested` mutation |
| A hard link is not a path | The guard checked names, and a second name for an outside inode defeated it in one step | **Fixed** — files with `st_nlink > 1` are refused and hidden (see §3.1). Guarded by the `workspace-hardlink-guard` mutation |
| A timed-out container kept running | `_run_with_timeout` killed the `docker` *client*, which merely detached; the command kept writing to the mounted workspace after the harness reported it dead | **Fixed** — the container is named and `docker kill`/`rm -f` run on timeout. Guarded by the `docker-timeout-leaves-the-container-running` mutation |
| The MCP surface trusts its caller | `agent_id` came from a remote client and was joined to the store root unvalidated: `../peer` read another agent's memory, an absolute path created a store anywhere | **Fixed** — an id must be a plain name that resolves strictly inside the root |
| The group chat is an uncontrolled transfer channel | Agent A's broadcast reaches agent B's prompt, so an ablation that only toggles memory does not isolate distilled memory | `room_in_prompt=False` exists; make the safe value the default, and add the same switch for the mailbox |
| The step budget is a global constant | A family whose pass rate sits on the budget boundary makes the experiment measure the budget. This produced a spurious −22.5 pt result in round 4 | Raise the budget, or have the harness warn when a family's runs exhaust it |
| A capability can pass its tests without being reachable | The durable mailbox was implemented and fully tested for two rounds while no agent could send or read a private message, and `post_message`'s target was only a label | Each claimed capability needs an end-to-end path starting from a model tool call; library-only is "not wired", not "done" |
| Real-model baseline is now 100% at an adequate budget | Ceiling effect: completion rate cannot measure anything on this dev set | Re-calibrate task difficulty against the real model, targeting a 50–70% baseline |
| Mock model is deterministic by construction | The measured improvement demonstrates the *mechanism*, not that a real model learns | Done, across six rounds — and the honest answer is that only the `team_convention` family, under three simultaneous controls, gives an attributable result |
| ~~Agents could only run sequentially~~ | The task board's CAS was only ever exercised by a synthetic six-process test. A second review found the *create* path had the same class of bug the CAS fixed: `send`/`add_task` allocated `msg-NNNN`/`task-N` outside the lock, so six concurrent writers collided and five payloads were lost. Fixed — ids are now allocated inside the lock, and the cross-process test covers creates as well as claims | **Done** — `Orchestrator.run_specs(parallel=N)` schedules the DAG across a thread pool, one sub-task per agent at a time, and the three single-threaded-only write paths it depended on (`Room`'s sequence allocation, `Metrics`' deferred reset, `append_line`'s byte-level atomicity) were fixed and tested. **Measured cost of it being an experimental variable, not a speed knob:** with `distill_every=1` a four-wide run differed from the sequential one on 1 of 40 tasks and did not reproduce itself, because distillation lands mid-run and later tasks read it. So the default is 0, the harness never passes it, and a test asserts the default stays 0 |
| No cross-workspace merge | Several agents cannot co-edit one document | Add an aggregation step that collects artefacts by task id |
| Routing does not learn | Memory improves *how*, not *who* | Let `lessons` inform owner selection |
| ~~The prune threshold never fires on rare families~~ | A family attempted fewer than five times could never retire bad advice | **Done** — the floor adapts to the family's sample size (`evidence_floor`, 3–5). It is guarded by the `adaptive-retirement-floor` mutation, and §3.4 above documents the rule |
| Dev-set criteria are structural, not semantic | A well-formatted but wrong answer passes | Add an optional semantic check layer |
| Mutation testing is hand-written (52 mutations, all killed) | It covers behaviours I thought to attack, not the ones I did not | Attach an automatic generator (mutmut / cosmic-ray) and triage the equivalent mutants |
| ~~Mutation results were trustworthy~~ | The harness copied only `src/` and `tests/`, while the suite also loads `harness/calibrate.py` by path (and, at the time, imported `ui/`). The copy failed at collection, so **every** mutation was reported as killed for an unrelated reason, and nothing checked the starting point | **Fixed** — every tree the suite loads is copied and `check_baseline()` refuses to run against a suite that is already red. The first honest run found one survivor, which exposed both a weak test and an unfaithful mutation (see 技术报告 §16) |
| Independent review did not happen | Self-review has systematic blind spots. Sub-agents execute but receive no task text — reproduced twice, most recently with a one-line probe that asked for a fixed reply, which came back "I don't have a task yet" | Re-run the reviewer agents when task delivery works; see `research/history/审查说明书.md` §9 and 技术报告 §20b. **No claim in this repository rests on an independent review** |
| ~~No dsh plugin integration yet~~ | The system was standalone | **Done** — two paths: an MCP server (tools only) and a Cordis plugin (tools plus automatic prompt injection). A release-candidate host is a real risk, so the plugin declares the host surfaces it uses, probes them at activation, degrades with a message naming what is missing, and records the version it was verified against — a drift test compares that against `dsh --version`. Remaining limit: the probe guarantees it will not break *silently*, not that it will heal itself |
