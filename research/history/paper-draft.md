# Interfaces, Not Agents: What Actually Changes Outcomes in Multi-Agent LLM Systems

> Research manuscript. The reported experiments retain their original models, tasks, controls and scoring protocols. The subsequent multi-group application and its integration tests are documented in the [architecture](../../docs/architecture.md) and [design history](../../docs/top-level-design.md).

> **中文摘要**：我们在一个可控的多智能体系统上做了五组实验，结论是三句话。
> （1）在**单 agent 做得了**的任务上，把 agent 从 1 个加到 3 个，完成率与成本都没有稳定变化——
> 修复后的三个步数预算点（1/2/3 步）上，团队相对优势的**符号并不稳定**（−、+、+），
> 三个点都在约 1 个标准误内；外部 HotpotQA 基准也复现了这个 null。
> （2）真正决定成败的是**接口**：结果写在任务板上还是聊天里、交接是不是结构化、
> 大文件是读进上下文还是交给代码——这三件事各自能改变 40% 的成本或 50% 的完成率。
> （3）**共享转录的收益来自"形状"而不是"内容"**：把消息替换成等长的废话，完成率几乎不变；
> 把结构也去掉，完成率回落到"没有转录"的水平。
> （4）**判分器本身也是接口**：同一批答案按严格子串判和按值匹配判，会差 6.2 个点；
> `Answer: Yes` 被判错成 `Answer: yes` 就能制造 12.5 点的"能力差异"。
> （5）**记忆的价值也在内容，不在"会学习"本身**：真经验比同结构假经验高 12–14 点，
> 但冻结真经验与继续学习只差 1.9 点（p=0.71）。
> 附带一条方法学结论：本项目的五条早期结论都被重复实验推翻，全部源于单次运行之间的比较。

**Draft status**: internal, 2026-10-19. Numbers are from a single model and a single task
set unless stated. Everything below is meant to be checked, not believed.

---

## Abstract

Multi-agent LLM systems are usually justified by a claim that several agents
outperform one. We test that claim on a system we control end to end — one
where team size, communication topology, workspace isolation, and tool access
are all separate knobs — and find that the claim does not survive contact with
repetition. Across three budgets on a fixed, solvable task set, a team of three
is statistically indistinguishable from a single agent in completion rate, and
the sign of the difference is not stable across budgets; an external benchmark
replicates the null. What *does* move outcomes by
large factors is the interface: where a result is stored, whether a handoff is
structured, and whether a large file is read into the context or processed by
code. We further show, with a four-arm placebo, that the apparent benefit of a
shared chat transcript comes from its *shape* rather than its content: a
transcript of the same length whose messages are replaced by filler performs
about as well, while removing the structure collapses performance to the
no-transcript baseline. A four-arm memory experiment separates content from
machinery: real lessons beat a structurally matched placebo by 13.8 points,
but freezing those lessons and disabling learning does just as well (+1.9,
p=0.71). A model-written memory reaches 76.2%; injecting its first lesson one
task earlier reaches 91.2%, while a hand-curated pair of the same model's
lessons reaches 98.8%. A preflight plan written at t=0, with no memory at all,
reaches 96.2% — most of the apparent memory benefit is the plan, not the
history. The bottleneck is selection and timing, not generation. We close with
a methodological warning: five of our
own earlier conclusions were overturned by repetition, all of them from
single-run comparisons in a system whose token cost varies by 10–20% run to run
with a tail reaching 20×. The fifth is the evaluation interface itself: a
case-sensitive rubric made `Answer: Yes` fail `Answer: yes`, and rescoring the
same artefacts by value cut the distributed arm's apparent penalty from 8.8 to
2.5 points.

---

## 1. Introduction

The multi-agent literature reports both gains and failures, and the failures
are increasingly well catalogued: minimal benchmark gains and a 14-mode failure
taxonomy [1], cascading errors [3], attribution that works for agents (53.5%)
but not steps (14.2%) [6], and collective reasoning that collapses when
information is distributed (30.1% for groups against 80.7% for a single agent
with complete information) [5].

What is missing is not another framework. It is a **controlled comparison**:
same tasks, same model, same budget, one variable at a time, repeated enough
times to see the signal through the noise. That is what this paper provides.
Our instrument is a multi-agent core in which the knobs are real:

- **team size** — N agents, each with every skill, so capability is held constant;
- **communication** — a shared room, a point-to-point mailbox, a task board,
  each with an independent on/off and a *placebo* mode;
- **isolation** — one workspace per agent, plus the ability to plant an input in
  someone else's workspace;
- **budget** — a per-task step and token ceiling that is logged for every run.

**Contributions.**

1. A repeated, budget-swept comparison of one agent against three, which is null
   in both directions (§4.1).
2. A demonstration that coordination *can* be made to work when the data is
   forced apart — and a trace of exactly how it fails when it cannot (§4.2).
3. A four-arm placebo that separates the *content* of a shared transcript from
   its *shape* (§4.3).
4. A negative optimisation result: shortening what the model reads does not save
   money; changing what it does does (§4.4).
5. A methodological finding that we consider the most reproducible of the six:
   single-run comparisons in this class of system are not evidence (§4.5).
6. A measurement result: the evaluation rubric is itself an interface. Exact
   substring scoring made `Answer: Yes` fail `Answer: yes`; value-level
   rescoring of the same artefacts cut the distributed penalty from 8.8 to 2.5
   points (§4.7).
7. A four-arm memory result: real experience beats a structurally matched
   placebo by 13.8 points, while freezing the same lessons and disabling
   learning is statistically indistinguishable from the full loop (+1.9,
   p=0.71). The content is doing the work, not the evolution; a curated pair
   of the same model's lessons reaches 98.8%, and injecting the first lesson
   one task earlier already reaches 91.2%. A memory-free preflight plan at t=0
   reaches 96.2%, locating most of the effect in planning, not storage (§4.8).

---

## 2. Related work

**Do more agents help?** MAST analysed 1,600+ traces across seven frameworks and
found that performance gains on popular benchmarks are often minimal,
attributing failures to system design, inter-agent misalignment, and task
verification [1]. Our result is consistent and adds a controlled, repeated
measurement on a system where team size is the only variable.

**Why do they fail?** Cascading errors are the dominant mechanism in agentic
architectures [3]; fault-injection studies find that *topology* matters as much
as model strength, with iterative closed-loop designs neutralising over 40% of
faults that collapse linear pipelines [4]. Our §4.2 is a concrete instance: the
same topologies differ only in whether results travel through a chat window or a
task board.

**Distributed information.** HiddenBench isolates collective reasoning under
distributed information and finds groups at 30.1% against 80.7% for a single
agent holding everything [5], worsening with group size. Our map-reduce
experiment (§4.2) is a partial counter-example: when each agent publishes a
small, fixed-format result, a 12-way fan-in succeeds — until the transport
truncates.

**Attribution.** Identifying the failing agent is roughly possible (53.5%),
identifying the failing step is not (14.2%) [6]; counterfactual replay improves
the latter [7]. This is why we instrument every run with step counts, tokens,
and a per-task outcome rather than relying on post-hoc reading.

**Measurement validity.** A synthesis of 27 benchmark and audit papers finds
that failures compound nonlinearly with task length and that additional
scaffolding does not consistently improve reliability [8]. Our four-arm placebo
(§4.3) is a direct measurement of one such scaffolding effect.

---

## 3. System

`agentevo` is a Python multi-agent core with a Lead that decomposes a goal, a
task board with compare-and-set revisions, one isolated workspace per agent, a
durable mailbox, a shared room, and a three-layer memory (episodes → distilled
lessons/skills → retirement). Every run records completion, wall-clock time,
tool calls, retries, and — since this work — prompt and completion tokens.

Two properties make it usable as an instrument rather than a demo:

* **Every capability is reachable from a model action.** A test asserts that
  each registered tool is either supplied by the agent's context or refused by
  its own declared policy, after three separate capabilities turned out to be
  implemented but unreachable.
* **The store is a record, not a log.** Append-only JSONL with a schema version,
  torn-tail healing, quarantine of unreadable lines, and an operator-facing
  doctor. Experiments survive crashes; 643 tests and 52 hand-written mutations
  guard the behaviour.

---

## 4. Experiments

All experiments use the same 8-task dev subset (4 note-taking, 4
data-extraction), `deepseek-flash`, retrieval disabled, and a fresh workspace per
task unless stated.

### 4.1 Team size, swept over budget

The dev set is a ceiling for this model at the default budget (100%), so we
lowered the step budget to create headroom.

**The first version of this sweep was invalid.** Four of the eight tasks were
`data_extraction` tasks that asked for metadata without seeding a source file.
At three steps the model correctly looked for the source and failed (0/20 at
the task level); at ten steps it could invent `key: value` pairs and pass
(20/20). That is a task-validity bug, not a capability difference. We fixed the
tasks (each now seeds `source.md`, and `tests/test_task_solvability.py` rejects
an extraction task without its input) and re-ran the sweep on the fixed set.

| steps | single agent | team of three | Δ (team−single) | SE | p |
|---|---|---|---|---|---|
| 1 | 23/80 (28.7%) | 20/80 (25.0%) | **−3.8** | 7.0 | 0.59 |
| 2 | 109/160 (68.1%) | 59/80 (73.8%) | **+5.6** | 6.2 | 0.36 |
| 3 | 75/80 (93.8%) | 77/80 (96.2%) | **+2.5** | 3.4 | 0.47 |

The sign flips once across the three budgets (−, +, +), all three differences
are within about one standard error, and none is significant. The fixed set has
a narrow informative window:
one step is near the floor, three near the ceiling, and two is the only
mid-point. This is a weaker sweep than the pre-fix one, but it is measured on
tasks that are actually solvable. The external HotpotQA replication (§4.6) is
now the stronger evidence for the null; the old 3/5/7/10/14 curve remains in
`research/reports/实验记录-E1-正式.md` as a pre-fix artefact and is not cited here.

### 4.2 Forced distribution: coordination can work, and how it breaks

We built a map-reduce task from a public dataset (Olist, 1,200 sampled orders):
each shard agent holds a disjoint set of rows and publishes a single number; a
combiner holds no data at all and must add the published values.

**Scaling the fan-in.**

| shards | agents | shard tasks | combiner | room messages |
|---|---|---|---|---|
| 2 | 3 | 2/2 | pass | 14 |
| 5 | 6 | 5/5 | pass | 26 |
| 7 | 8 | 7/7 | pass | 34 |
| 10 | 11 | 10/10 | pass | 46 |
| 12 | 13 | 12/12 | **2/5 runs** | 52 |

At twelve shards **every shard computed correctly in all five runs (60/60) and
only the combiner was unreliable: it succeeded twice in five.** It is not a
cliff but a probability — which is worse for a system that has to work every
time. When it failed, its own message in the room says why:

> "my visible room history only contained shards 3-12 (sum 148772.60); postings
> for shard [1 and 2] …"

The true total was 159,965.51. It then looked for the missing data in its
workspace and on the board, asked the two shards to re-post (they had finished),
asked the human (no channel; refused by design), and **wrote the answer anyway
and completed the task**.

**The fix.** Tasks now carry a structured result: `task_board action=result`
publishes named fields, only the owner may write them, and the board listing
shows them. On the same 12-shard task the combiner went from **2/5 to 5/5**
(and the shard tasks stayed at 60/60 in both arms), with a three-call trace:
list the board, sum with code, re-read the answer.

With five runs per arm the difference is not significant on its own
(Fisher exact, p ≈ 0.17). What makes it worth reporting is the mechanism: the
failures are *only* in recombination, they are visible in the transcript, and
moving the value out of the transcript removes them in every run so far.

This is the paper's cleanest positive result: **chat is a stream and results are
state**; a fan-in that depends on a 20-message window will lose data, and moving
the result onto the board fixes it without changing the agents.

### 4.3 What a shared transcript actually does: four arms

Turning the chat off changes two things at once — the information and the number
of tokens. We therefore added two placebo arms of identical length: one that
keeps the transcript's shape with meaningless content, and one with no structure
at all.

| arm | completion | median tokens/task |
|---|---|---|
| room on (real content, structured) | **51/56 (91.1%)** | 12,980 |
| **structured sham** (same length, no content) | **36/40 (90.0%)** | **7,019** |
| blank block (same length, no structure) | 31/40 (77.5%) | 8,488 |
| room off | 23/40 (57.5%) | 6,558 |

That ladder suggests structure alone is the driver. It is not: a fifth arm that
keeps the structure but truncates each body to a single character
(`--compact-room 1`, 30/40 = 75.0%) lands with the *unstructured* blank block
rather than with the structured filler. So there are two factors, not one:

|  | no structure | structure (`[seq] sender:`) |
|---|---|---|
| **short** | room off — 57.5% | truncated — **75.0%** |
| **full length** | blank filler — 77.5% | filler — **90.0%**, real content — 91.1% |

| factor | contribution |
|---|---|
| structure only (short) | **+17.5** |
| volume only (unstructured) | **+20.0** |
| both | **+32.5** |
| real semantics, on top of both | **+1.1** |

**A full-size, turn-structured block is worth about thirty-two points; the
meaning of its contents is worth about one.** That is a sharper statement than
"format matters": it is *format plus volume* that matters, and semantics that
does not — which is also why an on/off ablation of a communication channel is
measuring the scaffold.

**A sixth arm rejects the "progress signal" explanation.** The structured
filler used above said "no new information; continuing", which could still
suggest that work is advancing. We therefore added a stalled transcript with
the same participants, sequence prefixes, and length, but every line says
`blocked; no change; waiting for input; no new result.` It completes
**40/40 (100%)**, versus 36/40 (90.0%) for the structured filler and 23/40
(57.5%) with the room off. The trajectory says why: stalled uses **2.2 tool
calls and 4.6 s** on average, against **5.15 calls and 13.2 s** for the
structured filler. The frame does not carry task information; it changes the
agent's **action policy** from "keep exploring" to "read once and write the
artifact". The content that matters is not a progress signal but a stop/act
signal. (The 40/40 point estimate is higher than the filler's 90%, but the
comparison is only 4 tasks; the safe claim is "no harm", not "stalled is
better".)

**Replication on a second model.** On a local 27B (Qwen3.8-27B via an
OpenAI-compatible server, 8 tasks), real content gave 16/24 (66.7%) and the
structured filler gave 18/24 (75.0%). The difference is inside the noise for
those counts and the sign is reversed, so the replication says only what it can:
**removing the content did not hurt the 27B either.** It does not say filler is
better. The local model is 6–10× slower, which is why its counts are smaller.

Two consequences. Methodologically, on/off ablations of communication measure
the scaffold, not the content, and any claim about "coordination" that lacks
this control is uninterpretable. Practically, the tokens a real transcript costs
are not buying information in the way they appear to be.

### 4.4 A failed optimisation, and what it corrected

If shape matters and content does not, shortening the content should save money.
It does not: truncating each line to 40 characters gave a *higher* median
(12,752 vs 11,974) and lower completion (20/24).

Reordering every arm by "is the text real" gives the actual pattern: real text
(full or truncated) costs ~12k, filler costs ~7k, nothing costs ~6.5k. **Cost
tracks whether the text is real, because real text changes what the agent
does** — it reads and tries more. This also explains why a hard cap on
`read_file` behaves the way it does: it does not show the model less text, it
changes the strategy to "write code" instead of "paste the file".

That cap, however, is a guardrail rather than an optimisation: with three arms
(cap off, cap off plus an instruction, cap on) each repeated four times, the
medians were 9,373 / 10,130 / 10,876 — indistinguishable. The cap bounds the
tail (max 19,900 → 14,234), it does not move the mean. **Guardrails prevent
falls; they do not raise average speed.**

### 4.5 What we got wrong, and how

Three conclusions from earlier in this project were overturned by repetition:

| claim | what repetition showed |
|---|---|
| a team of three is 41% cheaper | noise; the ranges overlap completely |
| capping `read_file` saves 6× | one outlier compared against one ordinary run |
| truncating the transcript saves money | it costs more and completes less |

All three were single-run comparisons. In this system, per-task token cost has a
run-to-run spread of roughly ±10–20% and a tail that reaches 20×. **Under that
distribution a single comparison carries no information, even when the
mechanism seems obvious.** We report medians and tails, and we now require
repetition before a comparison is written down.

### 4.6 An external benchmark says the same thing

Every task up to here was written by us. HotpotQA is not: the questions and the
gold answers come from the dataset, each question needs two of ten documents,
and the answers are short enough to check exactly. We built eight tasks from the
`distractor` validation split with `harness/make_hotpot_tasks.py`; the documents
are seeded as `doc_01.md … doc_10.md` and the agent must write `Answer: <x>`.

**Baseline.** The hosted model scores 5/8 (62.5%) on single-agent runs, and the
whole eight-task set takes 49 seconds — an order of magnitude cheaper to run
than our own extraction tasks.

| arm | strict completion | value-level completion | median tokens | mean calls |
|---|---|---|---|---|
| single agent | 44/80 (**55.0%**) | 60/80 (**75.0%**) | 9,133 | 6.3 |
| team of three | 38/80 (**47.5%**) | 54/80 (**67.5%**) | 9,472 | 6.3 |

Ten repetitions each. The team is 7.5 points *worse*, about 0.9 standard
errors — not significant, and the direction is negative. The value-level score
is also 7.5 points worse, so this null is not an artefact of rubric casing.
Per-repetition scores overlap almost completely (single 38–62%, team 38–62%).

So the null replicates on tasks we did not write. What this experiment still
does **not** test is collaboration: all ten documents are in one workspace, so
the team is just three agents answering different questions. That is the
topology control, not the coordination one — and the coordination experiment is
the obvious next step (§7).

### 4.7 Forced distribution, on the same benchmark

Take the same eight questions and split each one's ten documents across three
agents, four/three/three. A fourth agent holds **no documents at all** and must
answer from what its teammates published on the task board — a digest field,
written as a structured result.

| arm | documents | strict completion | value-level completion |
|---|---|---|---|
| centralized | all ten in one workspace | **44/80 (55.0%)** | **60/80 (75.0%)** |
| **distributed** | 10 ÷ 3 agents, digests only | **37/80 (46.2%)** | **58/80 (72.5%)** |

Ten repetitions, 80 answer tasks per arm. The shard agents did their jobs:
236/240 completed. Four of the eighty answer tasks (5.0%) were **blocked
outright** because a shard had not finished, so its dependency never cleared —
a cascade, visible in the log as a refused claim rather than a wrong answer.

Under the strict rubric, splitting the work and handing it over as structured
digests costs **8.8 points** (about 1.1 standard errors). Under value-level
scoring it costs **2.5 points** (about 0.4 standard errors). The difference
between those numbers is the evaluation interface, not the model:

- Q1's gold string is `Answer: yes`; all ten single-agent runs wrote
  `Answer: Yes`, and all ten were marked partial. That one casing mismatch is
  worth 12.5 points on its own.
- Q4's gold string is `Answer: no`; nine of ten distributed runs wrote
  `Answer: No`. Strict scoring gives the distributed arm 1/10 on Q4; value-level
  scoring gives it 10/10.
- Q8's gold string is `Answer: 3,677 seated`; models often write `Answer: 3,677`
  or `Answer: 4,000 (3,677 seated)`. Value matching rescues the second form, not
  the first, so 72.5% is still a lower bound.

**The five-repeat estimate in the previous draft (21/40 = 52.5%, a 2.5-point
gap) did not replicate.** With ten repeats the strict point estimate moved to
46.2%, a gap of 8.8 points. Forty answer tasks were not enough to distinguish a
2.5-point effect from zero; this is the fifth conclusion in the project that a
larger sample overturned.

Compare the distributed board handoff with §4.2, where the same kind of fan-in
over a chat window lost the combiner most of its inputs at twelve shards:

| transport of the handoff | what the reader gets | cost |
|---|---|---|
| chat window (20 messages) | whatever survived truncation | combiner 2/5 vs 5/5 on the board |
| structured result on the board | everything published, in full | 8.8 strict / 2.5 value vs centralized |

That is the paper's practical claim in one row: **distribution is affordable;
the transport is what makes it expensive — and the rubric is part of the
transport.**

### 4.8 Memory: content, timing, and specificity

The course project's stated core is self-evolution, so we ran a four-arm
memory experiment rather than assuming the loop works. All arms use one agent,
the first eight dev tasks (four note-taking, four extraction), a two-step
budget, no room transcript, and 160 runs per arm (two batches of ten repeats).

| arm | what is in the prompt | learns? | completion |
|---|---|---|---|
| A no memory | nothing | no | 109/160 (**68.1%**) |
| B real memory | retrieved real lessons | yes | 115/160 (**71.9%**) |
| C placebo | same shape/length, no actionable content | no | 93/160 (**58.1%**) |
| D frozen real | B's lessons, injected from the start | no | 112/160 (**70.0%**) |

The content contrast is real: B−C = **+13.8 points** (z=2.61, p=0.009) and
D−C = **+11.9 points** (z=2.23, p=0.026). The learning contrast is not:
B−D = **+1.9 points** (z=0.37, p=0.71), and B−A is only +3.8 points
(p=0.46). A plausible-but-empty experience block is if anything worse than no
block (A−C = 10.0 points, p=0.063): more text alone does not help, and may
hurt. C is even slightly longer than D, so the harm is not a brevity effect;
we did not run an equal-length placebo and therefore cannot separate length
from content as the cause.

The mechanism is visible in the logs. B triggers retrieval in only **35 of
160** runs, almost all on the fourth attempt of a family: the evolver requires
three episodes in a family before it will create a lesson, so a four-attempt
family can only use its lesson on the last attempt. Lowering the trigger to
one raises retrieval to 42/80 but lowers completion to 67.5%, i.e. more recall
is not more useful. The extract lesson itself is actionable
(`read_file -> write_file`, preferred over `list_files -> read_file`); the
note lesson (`write_file succeeded in 3 of 3 attempts`) is close to a
tautology.

**A second distiller makes the selection problem sharper.** Replacing the
tool-sequence template with a model-written condition-action lesson (one per
pass) raises B to 76.2% (61/80). Lowering the distillation trigger from three
episodes to one raises it to **91.2% (73/80)**: the first lesson is available
after task 1 instead of task 3. Top-1 retrieval is 75.0%, and automatic
consolidation of paraphrases is worse at 68.8%. When we hand-pick two of the
*same model's* lessons and freeze them in the prompt, the arm reaches
**98.8% (79/80)**. The per-task trace is the mechanism: with trigger 3 the
learned arm improves from 3/10 on extract-01 to 9/10 on extract-04; with
trigger 1 it is 7/10, 8/10, 9/10, 9/10; the frozen arm is 10/10 from the first
attempt. The remaining 7.6-point gap is exactly the one attempt for which no
lesson exists yet. The model can write the right lesson; the loop cannot
choose it, compress it, or deliver it at t=0. For short task sequences, a
small curated prior at t=0 is worth more than online distillation.

**The strongest version of that claim needs no memory at all.** We asked the
same model, before the run, to read the task descriptions and write a 2–3
sentence procedure *per family* (note-taking vs extraction), then injected the
relevant procedure into every task. There are no episodes, no lessons, no
feedback, and no retrieval. This **preflight** arm reaches **96.2% (77/80)**,
within noise of the hand-curated 98.8% and above every learned-memory arm. A
global (non-family) preflight is only 85.0%, and a per-family version whose
procedure says "for each task 01–04" is also 85.0%: the plan has to be
family-specific and must refer to one task at a time. The mechanism is now
clear: on short tasks, "memory" is mostly a **planning interface**. Store the
plan if you like, but do not attribute its effect to the storage.

**Preflight is not universal.** On the external HotpotQA set the grounded plan
reached **47.5% (19/40)** and the ungrounded one **37.5% (15/40)**. At the same
12-step budget the no-plan baseline scored **43.75% (35/80, pooling two
independent 40-run samples)**, so neither variant beat no-plan (grounded
+3.75 pp, z≈0.4; ungrounded −6.25 pp, z≈0.7). The dev-set gain did not
transfer. (The 55.0% (44/80) baseline in the HotpotQA section was collected at
a 10-step budget and is not directly comparable to these 12-step runs.)

**A router makes the choice usable.** We asked the model to label each family
as `tool_sequence` or `reasoning` and generated a preflight plan only for the
former. It routed both dev families to `tool_sequence` and HotpotQA to
`reasoning`. Same-day controls: dev rises from 70.0% (28/40) to **92.5%**
(37/40, +22.5 points, about 2.7 SE, p≈0.007), while HotpotQA is 43.75% (35/80)
without a plan and 37.5% (15/40) with the router skipping the plan (within
noise). The no-plan rate varies by about 2.5 points between independent 40-run
samples, so the external comparisons use the pooled 12-step estimate.

**These dev-set numbers are tuned, not out-of-sample.** The preflight prompt,
the hand-picked D lessons, and the trigger choice were all developed on the
same eight tasks; 96.2% and 98.8% are in-sample point estimates, and HotpotQA
is the only external check — where the plan did not transfer. The claim is
that the interface matters on this task family, not that 96% generalises.

**A second model confirms the router boundary, not a preflight gain.** On
`deepseek-chat`, the dev set is at ceiling (16/16 both with and without a plan
at two steps), and on the hard set at five steps both arms score exactly
**50/80 (62.5%)**. The router sends the failing family (`implicit_standard`) to
`reasoning` and skips preflight there, so this is a router-boundary check, not
an independent test of whether preflight would help on that family. It should
not be cited as evidence that preflight fails on `deepseek-chat`; 80 runs per
arm confirm the boundary, not a universal model law.

**A Kaggle SMS pilot points the same way.** Four objective counting/longest-message
tasks over 10 SMS documents were routed to `reasoning`; at three steps the
no-plan arm is 8/12 (66.7%) and the router-skipped arm is 6/12 (50.0%). With
only 12 runs per arm the difference is not interpretable, but the router did
not inject a preflight plan into a task family where it did not belong.

**The practical reading:** memory content is another interface. On short
tool-sequencing tasks, write a per-family plan at t=0 and skip online memory;
on multi-hop reading tasks, skip preflight and use task-specific reasoning.
A task router can make that choice, and same-day controls are mandatory because
the absolute baseline shifts with the step budget and between runs. The current evolver
has not demonstrated an increment over a frozen plan; the next target is
failure-aware, condition-action memory with t=0 injection.

---

## 5. Threats to validity

- **One model, one task set.** Everything except §4.2 uses eight tasks and
  `deepseek-flash`. A weaker local model (27B) drops to 50–75% but is 10× slower
  and was only run a handful of times; a local MoE could not emit the action
  protocol at all (empty replies after spending its budget on reasoning).
- **Budget-shaped difficulty.** The headroom in §4.1 is created by lowering the
  step budget, so failures are efficiency failures. A different difficulty
  manipulation (task content) may behave differently.
- **Small n in §4.2 and §4.3.** The fan-in scaling is one run per configuration;
  the four-arm placebo is three per arm.
- **Structural information is not zero information.** The sham keeps the
  participant list and `[seq] sender:` prefixes, which convey who is present and
  how much has happened. Perhaps more importantly, the "stalled" arm still
  contains a semantic stop/act cue ("blocked; no change; waiting"), so it is
  not a content-free control. §4.3 therefore separates *content* from
  *metadata and action cues*, not "information" from "nothing"; the safe claim
  for stalled is "no harm", not "content is irrelevant".
- **The evaluator is structural.** Task completion is checked by rules on
  artefact contents, not by a human judging quality.
- **The evaluator is part of the treatment.** Exact substring matching made
  `Answer: Yes` fail `Answer: yes` and gave Q4 to the distributed arm at 1/10
  instead of 10/10. The value-level rescoring is post hoc and still leaves
  `3,677` vs `3,677 seated` unresolved. Absolute rates are therefore lower
  bounds; the safer comparison is between arms scored by the same rubric.
- **A task-solvability bug in the dev set.** Until 2026-10-19 the four
  `data_extraction` tasks asked for metadata without seeding a source file. A
  real model correctly asked where the source was and hit the step budget.
  Those tasks are fixed and a unit test now rejects any extraction task that
  does not seed the keys it asks for. E1 numbers that include this family are
  therefore lower bounds and should be rerun before publication; the memory
  experiment in §4.8 uses the fixed set.

---

## 6. Discussion

The results point at a different question than the one the field usually asks.
"How many agents?" turns out to be nearly inert on tasks a single agent can do.
"Where does the result live, and in what shape?" changes outcomes by tens of
percent. If that generalises, the practical guidance is:

1. **Do not add agents to make a task more accurate.** Add them when a single
   agent cannot reach the resources — data behind different owners, different
   credentials, or genuine parallelism.
2. **Make the handoff a state, not a message.** A result on a board survives
   scale; a result in a 20-message window does not.
3. **Hold the format constant when you claim an effect.** A transcript's shape
   is enough to move completion by 30 points on its own.
4. **Report distributions, not points.** The tail is where the cost lives and
   where single runs mislead.

---

## 7. What this draft still lacks

Written down so the next round has targets rather than a feeling:

- **Replication on a second model** for §4.1 and §4.3. The local 27B is the
  obvious candidate; it is slow but free.
- **More repeats in §4.2** — five per configuration would put error bars on the
  fan-in cliff; §4.3 already has 40–56 runs per arm.
- **A task family where a team should win by construction** and does: the
  map-reduce task is one, but it is ours; an external benchmark (GAIA-style,
  or a distributed variant of a public dataset) would be stronger.
- **Human evaluation** of artefact quality, to check that "completion" is not
  measuring formatting compliance. The value-level rescoring is a start, but it
  still cannot decide whether `3,677` is an acceptable answer to "how many are
  seated?" when the gold says `3,677 seated`.
- **A task-independent short-answer scorer** (normalisation + token F1 or an
  LLM judge with a fixed rubric), so the next benchmark does not inherit the
  `Answer:` prefix and casing problem.
- **A second memory distiller.** §4.8 shows the content helps but the current
  evolver does not beat a frozen copy. The next iteration should learn from
  failures (the current code skips a family with zero successes), write
  condition-action lessons instead of "tool X succeeded", and inject a
  family's lesson on its first attempt rather than waiting for TF-IDF to
  match.
- **A second interface variable**: we tested result storage and read limits;
  message ordering and tool descriptions are untested.

---

## References

1. Cemri et al. (2025). *Why Do Multi-Agent LLM Systems Fail?* arXiv.
2. Reid et al. (2025). *Risk Analysis Techniques for Governed LLM-based Multi-Agent Systems.* arXiv.
3. Zhu et al. (2025). *Where LLM Agents Fail and How They can Learn From Failures.* arXiv.
4. Jia et al. (2026). *MAS-FIRE: Fault Injection and Reliability Evaluation for LLM-Based Multi-Agent Systems.* arXiv.
5. Li et al. (2025). *Systematic Failures in Collective Reasoning under Distributed Information in Multi-Agent LLMs.*
6. Zhang et al. (2025). *Which Agent Causes Task Failures and When?*
7. Zhang et al. (2025). *AgenTracer: Who Is Inducing Failure in the LLM Agentic Systems?* arXiv.
8. Albayaydh et al. (2026). *Beyond the Leaderboard: A Synthesis of Tool-Use, Planning, and Reasoning Failures in LLM Agents.* arXiv.
9. Huang et al. (2026). *When Agents Fail to Act: A Diagnostic Framework for Tool Invocation Reliability.* ICAIBD.
10. Qi et al. (2026). *Beyond Individual Intelligence: Surveying Collaboration, Failure Attribution, and Self-Evolution in LLM-based Multi-Agent Systems.* arXiv.

---

## Appendix: reproduction

```bash
# §4.1  the sweep (one cell)
python harness/run_eval.py --backend deepseek --model deepseek-flash \
  --limit 8 --team-size 3 --no-memory --fresh-workspace --max-steps 5 \
  --out /tmp/sweep.md --work-dir /tmp/sweep

# §4.2  the distributed map-reduce set (12 shards)
python harness/make_dataset_tasks.py --data /tmp/kaggle-cache --rows 1200 \
  --mode distributed --shards 12 --structured --out /tmp/dist.json
python harness/run_eval.py --backend deepseek --tasks /tmp/dist.json \
  --team-size 13 --max-steps 12 --out /tmp/dist.md --work-dir /tmp/dist

# §4.3  the four-arm placebo
python harness/run_eval.py ... --sham-room      # structured filler
python harness/run_eval.py ... --blank-room     # no structure at all
python harness/run_eval.py ... --no-room        # nothing

# §4.4  the guardrail
AGENTEVO_MAX_READ_BYTES=10000000 python harness/run_eval.py ...   # cap off
python harness/run_eval.py ...                                    # cap on
```
