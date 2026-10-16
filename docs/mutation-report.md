# Mutation report

Each row is a deliberate defect injected into a private copy of the
source tree. A row that is *killed* is a behaviour the suite defends;
a row that *survives* is a behaviour nothing checks.

- Mutations: 53
- Killed: 52
- Survived: 1
- Unusable anchors: 0

Mutation score: **98.1%**.

| Mutation | Target | Result | What a survivor would mean |
|---|---|---|---|
| `workspace-escape-guard` | `src/agentevo/workspace.py` | ✅ killed | `..` and symlink escapes stop being rejected (requirement 2.2) |
| `task-board-cas` | `src/agentevo/team.py` | ✅ killed | a stale revision silently overwrites a peer's update |
| `task-board-cross-process-reload` | `src/agentevo/team.py` | ✅ killed | the compare-and-set is decided on a stale projection, so every process believes it claimed the same task |
| `lesson-weight-formula` | `src/agentevo/memory.py` | ✅ killed | the smoothing that keeps pruning sane is no longer the documented one |
| `private-message-becomes-a-broadcast` | `src/agentevo/tools.py` | ✅ killed | POST_MESSAGE WITH A MEMBER NAME LEAKS TO EVERYONE (requirement 2.1) |
| `mailbox-cap` | `src/agentevo/team.py` | ✅ killed | a runaway sender can fill a peer's mailbox without limit |
| `sandbox-executable-allowlist` | `src/agentevo/sandbox.py` | ✅ killed | the subprocess backend runs any executable it is handed |
| `approval-gate` | `src/agentevo/hitl.py` | ✅ killed | irreversible actions run without asking the human |
| `approval-shell-patterns` | `src/agentevo/hitl.py` | ✅ killed | rm -rf and sudo go through the sandbox with no human approval, which is the hole the pattern list was added to close |
| `step-budget-bound` | `src/agentevo/agent.py` | ✅ killed | the step budget stops bounding a run |
| `stuck-guard-removed` | `src/agentevo/agent.py` | ✅ killed | the loop never notices an identical call failing over and over, which is the round-4 budget-burn failure mode |
| `tuning-top-k` | `src/agentevo/memory.py` | ✅ killed | retrieval offers fewer items than the documented default |
| `tuning-prune-min-uses` | `src/agentevo/memory.py` | ✅ killed | bad advice is effectively never retired |
| `adaptive-retirement-floor` | `src/agentevo/memory.py` | ✅ killed | the retirement rule becomes unreachable again for any family attempted fewer than five times |
| `routing-always-first-match` | `src/agentevo/orchestrator.py` | ✅ killed | an agent added to the team is never used, so team size stops being a variable the scaling experiment can move |
| `routing-ignores-the-record` | `src/agentevo/orchestrator.py` | ✅ killed | memory stops informing who does the work, so an agent that keeps failing a family keeps being handed it |
| `tuning-retrieval-weight-floor` | `src/agentevo/memory.py` | ✅ killed | deprecated-by-weight lessons are still offered to the model |
| `tuning-distillation-trigger` | `src/agentevo/evolution.py` | ✅ killed | distillation waits so long it never runs, so nothing is ever learned |
| `seatbelt-deny-rule-dropped` | `src/agentevo/sandbox.py` | ✅ killed | the DEFAULT backend stops hiding the repository, so the escape that prompted it comes back |
| `handover-forgets-vanished-artefacts` | `src/agentevo/handover.py` | ✅ killed | a run where every artefact was deleted reports 'nothing was produced', which is the distinction the manifest exists to keep |
| `search-parser-attribute-shape` | `src/agentevo/tools.py` | ✅ killed | the parser stops matching the markup the live endpoint serves, so every real query silently returns no results again |
| `approval-gate-fails-open` | `src/agentevo/agent.py` | ✅ killed | once the question budget is spent the approval step is skipped and an irreversible command runs with no human in the loop |
| `message-id-allocated-outside-the-lock` | `src/agentevo/team.py` | ✅ killed | every concurrent sender produces msg-0001, so the replay collapses distinct messages into one and the payloads are lost |
| `task-id-allocated-outside-the-lock` | `src/agentevo/team.py` | ✅ killed | every concurrent creator produces task-1, so distinct tasks collapse into one |
| `seatbelt-denies-only-when-nested` | `src/agentevo/sandbox.py` | ✅ killed | the profile is empty again for a workspace in a temp directory -- the demo and every pytest run -- so the blacklist stops existing |
| `workspace-hardlink-guard` | `src/agentevo/workspace.py` | ✅ killed | a hard link planted with run_command is read straight through the file tools again, which is the answer-key escape in one step |
| `mcp-agent-id-traversal` | `src/agentevo/mcp_server.py` | ✅ killed | an MCP client can name ../another-agent and read a peer's memory, or an absolute path and write a store anywhere on the host |
| `memory-lesson-id-outside-the-lock` | `src/agentevo/memory.py` | ✅ killed | two processes over one store both produce ls-0001, so a lesson is dropped at replay and feedback lands on the wrong statement |
| `docker-timeout-leaves-the-container-running` | `src/agentevo/sandbox.py` | ✅ killed | a timed-out command keeps running inside the container and keeps writing to the mounted workspace after the call returned |
| `ask-user-invents-a-human` | `src/agentevo/tools.py` | ✅ killed | an unattended ask_user reports ok with a canned 'human answered' line, and the run counts a consultation that never happened |
| `report-timing-caveat-on-duration` | `src/agentevo/report.py` | ✅ killed | a mock report that really spawned processes loses its timing caveat, which is exactly when the caveat is needed |
| `bridge-credits-a-skill-through-the-lesson-counter` | `src/agentevo/bridge.py` | ✅ killed | a recalled skill is credited through the lesson API, which raises UnknownLesson -- the crash an end-to-end dsh session found |
| `bridge-credits-on-retrieval` | `src/agentevo/bridge.py` | ✅ killed | retrieval claims success for advice it only offered, which makes every lesson look good forever and leaves pruning nothing to act on |
| `journal-skips-fsync` | `src/agentevo/journal.py` | ✅ killed | a completed append stays in the page cache, so a machine crash loses records the caller was told were written |
| `journal-does-not-heal-a-torn-tail` | `src/agentevo/journal.py` | ✅ killed | the next record is concatenated onto a half-written line and both become unreadable -- measured: the store accepted an episode and still reported the old count |
| `journal-refuses-to-load-a-bad-line` | `src/agentevo/journal.py` | ✅ killed | one unreadable line makes the whole store unloadable, which is the failure this module exists to prevent |
| `journal-ignores-file-replacement` | `src/agentevo/journal.py` | ✅ killed | a log replaced by a repair is patched instead of rebuilt, so the projection keeps records that are no longer on disk |
| `schema-keeps-a-derived-field` | `src/agentevo/schema.py` | ✅ killed | a stored copy of `weight` or `status` survives into the read model and quietly disagrees with the counters it was derived from |
| `schema-accepts-a-record-from-the-future` | `src/agentevo/schema.py` | ✅ killed | a store written by a newer build is read as though it were this one, which is the misreading the version exists to prevent |
| `journal-does-not-stamp-the-version` | `src/agentevo/journal.py` | ✅ killed | new records carry no version marker, so the next format change has no way to tell them apart from the ones before it |
| `parallel-ignores-dependencies` | `src/agentevo/orchestrator.py` | ✅ killed | a sub-task starts before the work it depends on has finished, so the plan is decoration and the task runs on missing input |
| `parallel-gives-every-task-its-own-agent-lock` | `src/agentevo/orchestrator.py` | ✅ killed | one agent can be handed two sub-tasks at once, writing both into its single workspace and interleaving two histories |
| `config-treats-an-unreadable-flag-as-false` | `src/agentevo/config.py` | ✅ killed | a misspelled yes/no setting silently selects the default, which is how a live network check went unrun while the tests stayed green |
| `log-writes-every-level` | `src/agentevo/log.py` | ✅ killed | the default configuration writes debug output for every run, so switching observability on changes the thing being observed |
| `health-ignores-records-from-a-newer-build` | `src/agentevo/export.py` | ✅ killed | a store this build cannot fully read reports as healthy, so a health check passes on data it is silently ignoring |
| `dsh-plugin-does-not-probe-the-host` | `integrations/dsh-plugin/lib/index.js` | ✅ killed | a host whose API moved activates without a word, and the only symptom is a prompt section that is quietly missing |
| `dsh-plugin-registers-into-a-missing-registry` | `integrations/dsh-plugin/lib/index.js` | ✅ killed | on a host without a tool registry the plugin throws instead of degrading, taking the whole session with it |
| `board-claim-ignores-the-existing-owner` | `src/agentevo/team.py` | ✅ killed | two agents both believe they own one task and both work on it; the board stops being a source of truth about who is doing what |
| `board-release-marks-the-task-done` | `src/agentevo/agent.py` | ✅ killed | giving work back is recorded as finishing it, so an unfinished task disappears from the board and nobody picks it up |
| `parallel-reads-the-attempt-counter-in-the-worker` | `src/agentevo/orchestrator.py` | ❌ **survived** | the recorded attempt number depends on how far the scheduler got rather than on which task ran, so the report's evolution curve groups by a number that never happened |
| `doctor-repairs-a-log-it-cannot-read` | `src/agentevo/doctor.py` | ✅ killed | --repair deletes the records it cannot interpret -- the newest lines in the store -- and reports the store as cleaned |
| `deploy-plist-is-not-well-formed-xml` | `deploy/com.agentevo.health.plist` | ✅ killed | the unit file stops being well-formed XML over an illegal comment, and `plutil -lint` accepts it anyway -- so which tool looks at the file decides whether it works |
| `deploy-timer-names-the-wrong-unit` | `deploy/agentevo-health.timer` | ✅ killed | the timer activates a unit that does not exist, so the schedule silently runs nothing |

## Survivors — these are the holes

**`parallel-reads-the-attempt-counter-in-the-worker`** survived. the recorded attempt number depends on how far the scheduler got rather than on which task ran, so the report's evolution curve groups by a number that never happened.

```diff
--- src/agentevo/orchestrator.py
-         ) -> StepResult:
-             try:
-                 return self._execute_step(
-                     step,
-                     spec,
-                     attempt_index=attempt_index,
+         ) -> StepResult:
+             try:
+                 return self._execute_step(
+                     step,
+                     spec,
+                     attempt_index=attempts[spec.family],
```

No test failed, so nothing in the suite depends on this behaviour. Either add a test or record why it does not matter.
