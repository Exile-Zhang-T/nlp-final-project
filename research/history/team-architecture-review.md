# Team architecture review

**Implementation follow-up.** The workbench now supports group-scoped task intake, friend invitations during planning or replanning, exploration reminders and reuse of retry drafts. The observations below concern earlier Mid_Test latency measurements. [Execution protocol](../../docs/natural-language-goals.md) · [Structural rerun](../reports/mid-test-structural-2026-11-19.md)

The Mid_Test runs showed that increasing the step budget alone did not fix
long, apparently stalled tasks. A release worker had already registered its
package and called `finish_task`; the delay was in evidence review. The old
reviewer split oversized evidence into many 12k-character fragments and sent
them to the model serially. A single fragment could consume multiple
two-minute transport timeouts, so the task emitted no progress event for many
minutes even though it had not deadlocked.

## What mature open-source teams do

| Project | Useful design | What this project adopts |
| --- | --- | --- |
| [Magentic-One / AutoGen](https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/magentic-one.html) | A persistent Task Ledger plus a Progress Ledger; replan only after observed lack of progress. | Durable plans, versioned events, a progress ledger and stall-triggered replanning. |
| [CrewAI](https://docs.crewai.com/en/concepts/processes) | Sequential and hierarchical processes; a manager plans, delegates and validates rather than creating one agent per micro-step. | A Lead supervisors a bounded task DAG, merges adjacent work and keeps the team small. |
| [LangGraph multi-agent patterns](https://docs.langchain.com/oss/python/langchain/multi-agent/index) | Explicit routing and handoffs, durable state, bounded subagents and human-in-the-loop checkpoints. | Host-owned state, immutable artifact handoffs, review checkpoints and human escalation. |
| [MetaGPT](https://github.com/geekan/MetaGPT) | `Code = SOP(Team)`: role-specific procedures and structured intermediate products. | Role-aware plans, explicit acceptance criteria and typed artifacts instead of free-form agent chatter. |
| [ChatDev](https://github.com/OpenBMB/ChatDev) | Phase-based collaboration, incremental development and human review. | Shared group history plus explicit planning, execution, review and release phases. |

## Design decision

The target is not the largest possible agent team. It is a small hierarchical
team with host-enforced boundaries:

1. The Lead plans a small DAG and assigns one substantial task to one role.
2. Each worker keeps a workspace and registers immutable, content-addressed
   artifacts. Upstream artifacts can be reused directly with a package
   `target`; copying and filename aliases are not required.
3. A task has both a step budget and an optional cooperative wall-clock
   deadline. The deadline stops the next model/tool action; the HTTP client
   remains responsible for bounding an in-flight network request.
4. Evidence review receives a structured ledger: artifact identity, host
   execution records, dependency review results and user inputs. It does not
   replay already-approved dependency transcripts.
5. If review still needs lossless inspection, larger evidence fragments are
   processed in bounded batches and every batch emits progress. There is a
   hard fragment cap and a context budget.
6. Repeated identical failure triggers a substantive replan. Completed work is
   preserved, and review-passing artifacts can satisfy a task even if only the
   step counter was exhausted.

This separates deterministic control, model reasoning and acceptance evidence.
The next tuning target should be measured evidence size or model latency, not
another wholesale increase in agents or steps.
