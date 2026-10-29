# Natural-language goals (stage 1)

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
   omissions in the plan. Any failed/blocked task or failed final review prevents
   overall success. Exit code 0 means accepted, 1 means unsuccessful execution.

Evidence is written beneath the run's `metrics/goals/<id>/` directory:
`plan.json`, `tasks.json`, `result.json` and `artifacts/<task>/<file>`.
Per-task review decisions are distinct from the final overall decision. The
task-board events and individual agent memories remain available as usual.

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

This is stage 1: no new members, automatic skill acquisition, replanning, restart
recovery or automatic task retry. The planner still makes fallible semantic
decisions. Structural checks are deterministic; substantive acceptance uses LLM
review of evidence and can be wrong. This is not a universal program-test runner:
when a task requires runnable code, request tests and execution evidence explicitly.
Generated test claims alone are not independent proof of correctness. Input and
review payload budgets are 100,000 characters each; oversized review evidence
fails rather than being silently truncated.
