# Natural-language goals with Lead feedback

For the current architecture, see [top-level design](top-level-design.md).
The framework-managed protocol at the end of this document is the default;
earlier explicit-output and submission-manifest sections describe compatibility paths.

The new entry point accepts free text without `family` or `assignee` fields.
It uses HKGAI for the Lead and existing researcher/engineer/writer members.
The fixed task-set evaluation interface remains separate.

From the repository root on Windows:

```powershell
.\.venv\Scripts\python.exe harness/run_goal.py --goal "分别介绍准确率与召回率，再综合两份说明写一份比较报告" --parallel 3
```

For longer requirements and explicit UTF-8 text attachments:

```powershell
.\.venv\Scripts\python.exe harness/run_goal.py --goal-file requirements.txt --input comments.txt
```

On macOS use `.venv/bin/python` instead. Command execution needs Docker and the
image in [docker-runtime.md](docker-runtime.md). HKGAI credentials follow the
[API configuration](hkgai-api.md). Several model calls are made per task,
including reviews; the number of tasks and worker steps is bounded by
`--max-tasks` (default 12) and `--max-steps` (default 12). `--parallel` defaults
to 3 and is bounded to 1..16. Each invocation creates a new directory under
`.eval-work/goals`; existing runs are never cleared.

## Behavior

1. Lead receives the original goal, explicitly attached text, existing members'
   skill descriptions and available tool names. It proposes assignments,
   rationale, output files, acceptance criteria and dependencies. No user labels
   are required. If essential information is missing, the command prints the
   clarification question and exits with code 2 before creating board tasks.
   Resubmit the clarified goal to continue; interactive pause/resume is not in
   this stage.
2. Validate unique IDs, existing assignees, portable paths, nonempty deliverables
   and criteria, known dependencies and acyclicity. Topologically sort the graph.
   Malformed plans receive up to two repair attempts, then fail without execution.
3. Run ready tasks on existing members. Different members may execute concurrently;
   one member never runs two tasks at once. Only successfully verified dependencies
   unlock downstream tasks. Failed dependencies produce explicitly blocked records.
4. Output files must exist and be nonempty. Lead reviews their actual contents
   against task criteria and input evidence. Only accepted artifacts are copied
   to an immutable-per-run host snapshot and then to each downstream member's own
   input directory. Unique run/task path prefixes prevent prior outputs from
   silently satisfying new work. Members do not read each other's private roots.
5. A final review checks the original goal against all published results to catch
   omissions in the plan. Lead may add missing work after a failed final review.
   Unresolved failures prevent success. Exit code 0 means accepted, 1 means
   unsuccessful execution, and 2 means user attention is required.

Evidence is written beneath the run's `metrics/goals/<id>/` directory:
`plan.json`, `tasks.json`, `result.json` and `artifacts/<task>/<file>`.
Per-task review decisions are distinct from the final overall decision. The
task-board events and individual agent memories remain available as usual.

## Lead feedback and bounded replanning

The scheduler waits for completion events; it does not poll the model while
workers are busy. Task failure, review-detected decomposition problems, or failed
final acceptance trigger a Lead decision. Successful routine task completion
does not trigger a new planning call. Feedback is currently collected at task
completion/verification boundaries, not in the middle of a tool command.

On significant feedback, stop dispatching new work and let already-running
tasks finish. The Lead then chooses `keep`, `replan`, or `stop` with a reason.
All worker reviews and Lead decisions serialize access to the Lead model.
There are no concurrent model requests modifying the shared plan.

Anti-churn rules:

- `--max-replans` defaults to 2 (allowed 0..5). This bounds **decision attempts**,
  including keep, invalid proposals and stop; 0 disables this feature.
- Coalesce feedback while workers drain and deduplicate it within a plan version.
- Completed tasks and their verified outputs are immutable and reused.
- Reject identical/previous plans, explanation-only changes, unchanged retries
  of failed tasks, and removal of existing acceptance criteria from retained tasks.
- Validate every new graph before applying it. A failed/invalid decision leaves
  the existing plan in place; there is no unbounded repair loop during execution.
- New versions use distinct worker output paths. Superseded unfinished board
  entries are cancelled and replaced; completed entries retain their IDs.

The task count limit applies to each complete plan, including retained completed
tasks. With R allowed decisions and T tasks, at most (R+1)*T task attempts can be
dispatched. The final check still uses the original goal, even if Lead replaces
or removes an obsolete task. A `stop` decision returns `needs_attention`; there
is no automatic resume yet.

## User-visible updates

The same notifications are sent to the project's shared Room as Lead messages,
printed immediately by the CLI (`flush=True`), and persisted in `events.jsonl`.
They show task starts/results, waiting, decision reasons, budget exhaustion and
versioned changes (added/removed/changed IDs, new owners and dependencies).
`plan.json` holds the latest plan; `plan-vN.json` and `tasks-vN.json` preserve
prior plans and execution evidence when a change is applied.

Python callers can pass `on_event=callback` to `scenario.run_goal`. Each event
includes sequence, UTC timestamp, kind, version and message plus relevant task
details. Observer exceptions cannot abort a run, and callbacks receive detached
data. Keep callbacks short/nonblocking. The optional `ui/server.py` workbench
streams these callbacks and reads the same Room/events; it is a local observer,
not a second execution engine.

## Python interface

```python
from agentevo import HKGAILLM, build_scenario

with build_scenario(".eval-work/my-goal", clean=False,
                    lead_llm=HKGAILLM(),
                    llm_factory=lambda name: HKGAILLM()) as scenario:
    result = scenario.run_goal("Write a comparison report", parallel=3,
                               inputs={"source.txt": "explicit source text"})
```

Use a dedicated scenario per concurrently submitted goal. Inputs are name-to-text
maps, not arbitrary host paths. The CLI reads only attachments explicitly named
by the caller. Browsing is disabled in this entry point; requests requiring
unavailable sources/tools must be clarified or fail verification, not fabricate
results. Model output cannot grant network access or new tools.

## Scope and limits

There is no restart recovery or blind automatic retry. Lead may retry corrected work through a validated new plan.
The planner still makes fallible semantic
decisions. Structural checks are deterministic; substantive acceptance uses LLM
review of evidence and can be wrong. This is not a universal program-test runner:
when a task requires runnable code, request tests and execution evidence explicitly.
Generated test claims alone are not independent proof of correctness. Input and
review payload budgets are 100,000 characters each; oversized review evidence
fails rather than being silently truncated.


## Human-approved skills and dynamic teams

Initial plans and replanning decisions may include one `team_change` object:

```json
{"action":"create","agent":"analyst","reason":"Need data analysis",
 "skill":"analysis","procedure":"Read input, calculate totals, verify, write report."}
```

Use `add_skill` for an existing member. Procedures must explain concrete steps,
inputs, outputs and checks. New agents and all new procedures require explicit
human approval (conservatively including small additions); loading existing
memory does not ask again. This is procedural guidance, not model training or
proof of expertise. Procedures stay in the member's own memory and are included
in its instructions; existing feedback mechanisms can evaluate their use later.

The Lead posts the exact proposal in the Room, then the human channel asks for
`yes`/`no`. An interactive CLI attaches ConsoleChannel automatically. Noninteractive
runs, missing responses, empty responses and refusal do not authorize changes.
Initial approval issues return a clarification request; during execution they
return `needs_attention`. Resubmit with an available human channel to proceed.
Approval decisions are recorded in `human/capability-approvals.jsonl`.

Changes apply only before execution or after current workers drain. Completed
work stays unchanged. A revised graph is validated against proposed membership
before asking for approval. Each plan allows at most one capability proposal;
the existing replanning budget and team member cap prevent unlimited expansion.

New agents reuse the scenario's model factory and tool/security configuration,
but have separate model clients, workspaces and memory. They join the Room,
scheduler and evolution registry. No proposal can grant tools, network access
or Git push rights. Creation failure stops that proposal; it is not permission
to silently choose an unapproved alternative. The Room records messages;
interactive terminal runs use the HumanChannel interface and the optional UI
workbench renders pending decisions as approval cards.

### Output paths and root backups

Task-scoped `goal_runs/<run>/v<version>/<task>/outputs/...` files are the
canonical deliverables. The host mirrors them to the same relative filenames
under the member workspace root for convenient backup access. If a worker writes
only a root filename, the host imports it only when it was created or changed
since that task started; an untouched backup cannot satisfy a new task. Canonical
files win if both locations differ. Root backups represent the latest task using
that filename; published per-task snapshots retain earlier accepted versions.
Only verified published snapshots are copied to dependent tasks. Input paths and
output paths in the worker request are relative to the workspace root, not to a
per-task working directory. `goal_runs` is reserved and cannot be an output name.

Replanning receives original member capability tags as well as learned skills.
Its instructions identify structured failures as authoritative over worker claims;
keeping a plan does not retry a failed task or unblock its dependents.

### Diagnostic logging

Every `Scenario.run_goal` invocation creates
`<base>/diagnostics/<diagnostic-run-id>/diagnostics.jsonl` **before planning**.
This includes rejected plans that never create a goal evidence directory.
Entries have UTC timestamps and a diagnostic run ID. Worker entries also carry
task ID, agent and plan version. Model request/response pairs share a call ID;
requests include full messages and responses preserve raw model text. Review
entries identify the requirement being checked. The final entry links to the
ordinary goal evidence directory.

Recorded events cover planning and repair attempts, member model calls, tool
starts/results (arguments, output and errors), task boundaries, reviews,
replanning, and uncaught run failures. Caught planning, action parsing, tool,
worker and review exceptions preserve the exception type, message and Python
traceback. No traceback locals or HTTP authorization headers are captured.
Credential-shaped fields, bearer values and sk-prefixed keys are redacted.
Logs contain task inputs and generated content; keep them local when sharing
bug reports. `.eval-work` remains ignored by Git.

This is application-level logging, not a raw HTTP packet log: individual retries
inside the model transport and outputs already truncated by tools are not
reconstructed. It does not retroactively recover earlier missing replies.
Log writes are durable and failures are surfaced rather than silently dropping
diagnostics. Logging does not automatically turn review errors into success or
add new model retries.

### Evidence-based review and bounded recovery

Workers expose host-collected tool invocations to verification (actual arguments,
outputs and success/error flags). These records are retained in task results and
passed to final review and dependent-task review, separately from agent claims.
Command results include the process exit status produced by the execution layer.
Review still evaluates coverage and requirements; a model assertion is not proof.

A worker may supplement the planned files using the exact `submission_manifest`
path supplied in its request. This is a JSON array of at most 20 portable filenames
relative to that task's `outputs` directory, e.g. `["smoke_test.py"]`. Files must
exist there, pass workspace guards and stay within the evidence budget. Required
outputs remain mandatory. Only accepted snapshots go to downstream workers;
root backups do not substitute for undeclared files in other tasks.

Reviews return `status: passed|failed|error` plus the compatible boolean `passed`.
Malformed replies or call failures receive at most three review attempts, without
rerunning workers. Exhaustion yields `needs_attention`; it does not trigger task
replanning. Business-level rejection still enters bounded replanning.

Replanning accepts `updates: [{"id":"task_id", "description":"...",
"outputs":["extra.py"], "acceptance":["additional requirement"]}]` as an
alternative to a full tasks array. The host preserves all original requirements
and required outputs for retained tasks. Existing criteria keep their position;
review labels them `<task>:AC-01`, etc. Successful tasks remain immutable.
`request_human` requires both `question` and `blocking_reason`; legacy `stop`
requires the same fields and never means successful completion. Success is
computed only after all tasks and final review pass.

### Native API protocol and independent validation

HKGAI now defaults to native function calls (`tools`, `tool_choice=required`,
`parallel_tool_calls=false`) for worker actions. Only one recognized function
with schema-valid arguments is accepted; zero/multiple calls are rejected before
any execution. `finish_task` is a separate function, not a claimed tool result.
The adapter rebuilds the conversation's tool-call / `role=tool` result pairs
from host-executed actions. Ordinary text/DSML is not interpreted as native calls.
`HKGAILLM(native_tools=False)` explicitly selects the legacy text action mode;
there is no silent fallback when native parsing fails.

Lead planning, review and replanning use `response_format: json_schema` on HKGAI.
`protocol.py` independently uses JSON Schema Draft 2020-12 to validate structure,
required fields, nested argument types and allowed extra fields without coercion.
It rejects duplicate keys, non-JSON numbers, multiple JSON documents and string
booleans. This layer does not decide whether facts are correct, files satisfy a
goal or a plan is sensible: existing semantic validators and acceptance retain
those responsibilities. Custom native tools must expose a `parameters` schema.

A live course gateway probe accepted both native tools and JSON Schema. The
requested `t2_hkgai-v3_fp8_1m_e7` was reported by the server as
`t2_hkgai-v3_fp8_1m_e10`; native logs preserve requested and served models plus
request IDs. Capability support is not a guarantee that every response is valid,
so local validation and bounded correction remain mandatory.

Previously workers were prompted to emit one JSON action in ordinary assistant
text. Some responses instead contained several hypothetical actions or DSML
markup. That was a model/protocol mismatch, not evidence that those actions had
executed. The new adapter never treats invented success text as a tool result.

### Message history and model-context layers

Persistent room and private-message histories now inline short text (up to 2048
characters) and store longer text in immutable SHA-256-addressed UTF-8 attachments.
Each message retains its sender, recipient (private messages), ID and timestamp;
repeated content shares a blob but does not merge message events. Rendered history
shows a preview and message ID, not the full long body. `read_message` reads at
most 8192 characters per call with offset/length and full-size metadata. Room
reads require membership; private reads are restricted to sender and recipient,
even after inbox acknowledgement. Human posts use the same room storage.
Attachments are not collaborative documents and cannot be edited via this API.
Historical logs without attachments remain readable. In-memory rooms without a
log path retain their existing in-memory behavior. Attachments have an 8 MiB cap;
configured message/envelope and mailbox limits still apply.

Diagnostics also externalize long text fields (over 8192 characters) after
redaction. `text_attachment` resolves under the diagnostic run's `attachments`
directory; raw replies and full exception traces remain recoverable there.

Review context is separate from history. Long/repeated strings in input files,
outputs and actual execution records are packed once with content references.
The budget counts Unicode JSON characters (`ensure_ascii=False`), not escaped
Chinese sequences. If unique evidence still exceeds the 80000-character context
budget, every attachment is inspected in 12000-character fragments and linked
observations are assembled for final review. Fragments include offsets; failures
or exceeding 64 chunks stop review rather than silently dropping material. This
is model-assisted evidence assessment, not a formal proof of complete semantic
coverage. Full blobs are retained for audit. The task's acceptance requirements
and execution events remain separate; deduplication never deletes past events.

Regression: the archived dynamic-team failure from 20261106-194645 had 153406
escaped characters; deduplicated Unicode context was 44774 characters with 13
unique text blobs. Re-review of those unchanged artifacts via HKGAI passed and
is saved under `.eval-work/attachment-validation`. This does not rewrite the
original run's `needs_attention` result or claim a new full team execution.

### Legacy explicit-output mode: upstream references and final packaging

`depends_on` defines direct upstream tasks. Workers receive an
`upstream_artifacts` catalog containing only accepted snapshots from those tasks.
`outputs` declares new local deliverables. A submission manifest may contain
local filenames and references such as
`{"task":"engineer_classifier","artifact":"classifier.py","as":"classifier.py"}`.
The host resolves references from the accepted snapshot, copies them into this
task's outputs and root backup, and records provenance in the task result. It
never trusts a worker-modified copy in inputs as the source. Unrelated tasks,
missing files, ambiguous names and destination collisions are rejected.

For older filename-only manifests, a missing local file can resolve to exactly
one matching direct-upstream artifact; multiple matches require an explicit
reference. Agents no longer need to copy input files merely to package them.

Output and submission names use letters (including Chinese), digits, underscore,
hyphen and dot, with slash-separated directories, maximum 240 characters.
Whitespace and sentence punctuation are rejected: instructions belong in task
descriptions, not the outputs array. This restriction validates naming syntax,
not whether every syntactically valid filename is semantically sensible.

### Framework-managed tasks and deliverables (current default planning protocol)

Lead now plans with temporary task `key`s, descriptions, assignees, dependencies,
semantic `deliverables` and acceptance criteria. The host replaces keys with
stable task IDs and owns the DAG. Existing task IDs survive replanning; newly
added keyed tasks receive host IDs. Legacy explicit-output plans remain supported
for old harnesses/tests but are no longer the default planning instruction.

Members use `submit_artifact(title, content=..., format=...)` for documents or
`submit_artifact(title, path=...)` to register existing workspace code/test files.
Exactly one source is required. The framework assigns opaque artifact IDs, stores
immutable snapshots outside worker mounts, records hash/author/task/plan version,
and retains every registration revision. Re-registering a title selects its
latest version for submission. Editing the original file does not change a
registered snapshot. Members must re-register after editing. Tools do not imply
acceptance: only successful execution plus Lead review publishes deliverables.

Dependent tasks receive a catalog of accepted direct-upstream artifact IDs and
materialized inputs. `submit_artifact(title, upstream_id=...)` includes an accepted
upstream snapshot without copying files or constructing a manifest. Workers do
not write submission.json in managed mode. Host delivery is organized under
`metrics/goals/<run>/delivery/<task>/`, with generated manifests in `_manifests`
and a run-wide manifest.json. Registry snapshots and registration history reside
in `registry/`. Same-filename conflicts must be resolved explicitly; source
provenance is retained on copied references.

`experience.jsonl` records observation-only task outcome events with agent, task,
plan version, review, artifact catalog and diagnostic-run reference.
`run_goal(on_experience=...)` accepts an optional observer; it receives a copied
payload and cannot mutate the task result. Observer errors are logged, not used
to fail tasks. `experience.ExperienceSink` is the extension seam for future
recursive improvement research. No automatic self-modification is enabled.
Future proposals should carry evidence, a baseline version, independent
validation and human approval before applying substantial capability changes.
