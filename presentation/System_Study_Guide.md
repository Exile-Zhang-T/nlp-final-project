# AgentEvo System Study Guide

这份文档用于从零建立系统心智模型。目标不是背代码，而是能够回答三个问题：

1. 用户的一句话怎样变成一组任务？
2. Agent 做出来的东西怎样变成可验证的交付？
3. 失败以后，为什么系统能够保留成果、找到问题并要求修复？

---

## 1. 一句话理解系统

AgentEvo 把一次复杂协作拆成六个连续阶段：

```text
Goal
  -> Task DAG
  -> Worker tool actions
  -> Artifact snapshots
  -> Acceptance review
  -> Assembled project
```

系统让模型负责“判断”，让 host 负责“记账、限制、传递和交付”。

这里的 host 指 Python 框架本身，不是另一个模型。模型可以提出计划、选择工具、写文件、提出完成声明；host 决定哪些动作合法、哪些结果真的被接收、哪个版本可以交给下游。

---

## 2. 五个核心对象

### Group

一个独立工作空间。每个 group 有自己的目标、成员、聊天、工作区、任务板和运行证据。

不同 group 可以同时运行。同一个长期身份可以参加不同 group，但一个 group 不会自动拥有另一个 group 的文件或完整上下文。

代码位置：

- [`GroupService`](../src/agentevo/groups.py:32)
- [`build_scenario`](../src/agentevo/scenario.py:223)

### Agent

一个执行身份，例如 lead、engineer、writer、researcher。

Agent 包含：

- 一个模型后端；
- 一个私有 workspace；
- 一个工具注册表；
- 一个 sandbox；
- 可检索的记忆；
- 群聊、私信和任务板入口。

代码位置：

- [`Agent`](../src/agentevo/agent.py:201)
- [`default_tools`](../src/agentevo/tools.py:943)

### Task

Lead 计划中的一个可执行工作单元：

```text
task_001
assignee
description
depends_on
deliverables
acceptance criteria
max_steps / deadline
```

Task 不是一段聊天。它是 host 保存的正式状态，有依赖关系，也会被 claim、complete 或 release。

### Artifact

Worker 提交的正式交付物，例如源码、测试、报告、HTML。

Host 在提交时保存不可变快照，并记录：

- artifact ID；
- 文件名和 package target；
- task、agent、plan version；
- revision；
- SHA-256；
- 是否来自某个 upstream artifact。

代码位置：

- [`ArtifactSession.submit`](../src/agentevo/artifacts.py:29)
- [`ArtifactSession.evidence`](../src/agentevo/artifacts.py:73)

### Review

Lead 对 artifact、实际执行记录和 acceptance criteria 的判断。

Review 不是看 worker 有没有说“我完成了”。它要看：

- 文件是否真的存在；
- 命令是否真的执行；
- 测试是否真的覆盖要求；
- 来源和结论是否一致；
- 最终项目能否从 clean root 运行。

---

## 3. 系统分层的正确顺序

理解代码时不要从单个函数开始。按下面的顺序看。

### Layer 1 — Entry and persistence

入口：

```bash
python harness/run_groups.py
```

它做四件事：

1. 创建 `GroupService`；
2. 创建 HTTP server；
3. 解析 `--backend deepseek/hkgai`，生成每个角色的模型；
4. 打开 workbench。

`GroupService` 用 SQLite 保存：

- 群；
- 成员；
- 消息；
- 审批问题；
- 文件索引；
- 群共享资产；
- 个人跨群工作履历。

代码入口：

- [`harness/run_groups.py`](../harness/run_groups.py:59)
- [`GroupService`](../src/agentevo/groups.py:32)

### 现场演示 Mid_Test

真实工作台：

```bash
python harness/run_groups.py \
  --mid-test-scenario 1 \
  --mid-test-task 1 \
  --root .agentevo/showcase-mid-s1
```

这条命令会做四件事：

1. 从 `test_sets/Mid_Test` 读取场景 1 的角色 prompt；
2. 把 Technical Lead 的 prompt 注入页面固定的 `lead` 身份；
3. 把 `dev`、`qa`、`release` 安装为可选成员；
4. 创建一个已经包含 Task 1 的待启动群。

页面中只需要选择该群并点“开始任务”。演示时依次查看：

| Page | What to show |
|---|---|
| 任务动态 | Lead 拆分任务、依赖、负责人、复核和重规划 |
| 群文件 | 输入、工具日志、中间产物和最终项目 |
| 待确认 | Agent 是否真的向人类询问关键假设 |
| 共享资产 | 成功任务被提炼出的 Skill 和 lesson |
| 上下文 | 每个身份实际携带的上下文策略与历史记录 |

没有模型凭据时，在命令后加 `--demo`，界面和协作流程可演示，但模型输出是确定性替身。

### 步数预算

系统不再把一个固定的 20 步预算同时套给所有任务：

| 层级 | 默认值 | 行为 |
|---|---:|---|
| Goal 共享硬上限 | 200 | 所有 Worker 任务与修复共用 |
| 普通任务 | 60 | Lead 可省略 `max_steps` |
| 复杂实现/验证 | 最高 80 | 仅在任务确实复杂时设置 |

任务通过验收后立即停止，剩余步数退回 Goal 预算池。预算耗尽只意味着 Goal 无法
继续启动后续任务，不会把未完成结果误报成成功。no-progress、任务 deadline、
web search/Fetch 和输出分块限制仍然独立生效。

页面群只能安全启动一次，不能把 Canvas 的 Task 1 和 Task 2 当作同一群的连续轮次。完整两任务测评应由 `harness/run_mid_test.py` 在同一 Scenario 中运行；页面用于展示执行过程和检查其状态。

### Layer 2 — Shared and private communication

系统有四种通信路径：

| Path | Visibility | Purpose |
|---|---|---|
| Group chat | Everyone in the group | Shared discussion |
| Mention | Everyone can see it | Ask a named agent to answer |
| Private message | Human and that identity | Personal follow-up |
| Task board | Team control plane | Structured task state and dependency |

最重要的区别：

- Chat 是 stream；
- Task board 是 state。

聊天记录会截断或丢语义，任务板保存明确的 status、owner、deps 和 result。复杂交接不能依赖“大家刚才在群里说过”。

### Layer 3 — Goal planning

Lead 接收 goal，输出任务图。Host 再做 validate：

- task ID 唯一；
- assignee 必须存在；
- dependency 必须存在；
- 禁止 self dependency；
- 禁止 cycle；
- acceptance 不能为空；
- 路径必须合法；
- repair 不能悄悄降低原 acceptance。

代码位置：

- [`validate_plan`](../src/agentevo/goals.py:190)
- [`validate_revision`](../src/agentevo/goals.py:434)

### Layer 4 — Scheduling

调度规则：

- 没有未完成 dependency 的 task 才可以运行；
- 不同 owner 可以并发；
- 同一个 owner 在同一个 group 内一次只做一项；
- dependency failure 会 block downstream；
- significant feedback 会暂停新 task，等待当前 task drain。

核心循环在：

- [`_run_goal`](../src/agentevo/goals.py:710)

### Layer 5 — Worker execution

每个 worker 收到结构化 request：

- original goal；
- task description；
- acceptance 和 `task_XXX:AC-NN` matrix；
- input files；
- upstream artifact catalog；
- output或artifact contract。

然后 `Agent.run()` 进入 bounded loop：

```text
model
  -> one action
  -> validate action
  -> execute tool
  -> append tool result
  -> update progress / failure counters
  -> repeat or finish
```

代码位置：

- [`Agent.run`](../src/agentevo/agent.py:302)
- [`Agent._ask`](../src/agentevo/agent.py:809)
- [`Agent._execute`](../src/agentevo/agent.py:1040)

### Layer 6 — Evidence and review

Task 结束后，host 执行 verify callback：

- 读取 worker 登记的 artifacts；
- 检查 hash 和 snapshot；
- 对文本或代码运行形式检查；
- 组装 review evidence；
- 把 execution evidence、dependency ledger 和 acceptance matrix 一起交给 review。

如果 review 失败，可以产生：

- task failure；
- structured findings；
- repair task；
- human attention；
- final failure。

### Layer 7 — Project assembly

所有子任务成功后，Lead 提交 `assemble_project`：

- 选择 artifact IDs；
- 映射到 project-relative destinations；
- 提交 run instructions；
- 提交最多三条 integration checks。

Host 创建 clean candidate directory，把选定 artifact 写入，然后用 Docker 从 project root 运行 checks。

代码位置：

- [`ASSEMBLY` schema](../src/agentevo/project.py:13)
- [`assemble`](../src/agentevo/project.py:44)
- [`publish`](../src/agentevo/project.py:88)

Check 失败、缺失源代码或 check 反过来修改 source，都不能发布。

### Layer 8 — Experience

每个 attempt 被记录为 episode。经验分三层：

1. Episodes：实际做过什么；
2. Lessons：从相似任务总结的可复用规则；
3. Skills：重复成功后才形成的步骤模板。

代码位置：

- [`AgentMemory`](../src/agentevo/memory.py:256)
- [`Evolver`](../src/agentevo/evolution.py:88)

关键边界：

- 本系统有经验蒸馏和检索；
- 它不是自动改代码、自动改模型权重；
- 不是“运行一次就变聪明”的 recursive self-improvement。

---

## 4. 一次 goal 的完整 trace

假设用户输入：

> Build a small internal room-booking web app with tests and a usage guide.

### Step 1 — Enter the product

用户打开 workbench，建 group，发送目标，点击 Start。

结果：

- `GroupService` 保存 goal 和来源消息；
- group state 从 `created` 变 `queued`；
- 后台线程开始执行。

### Step 2 — Build a group runtime

`GroupService._run()` 调用 `build_scenario()`，建立：

- Team；
- workspaces；
- Agents；
- Room；
- memory；
- evolver；
- sandbox；
- model wrappers。

模型会经过 `RecoveringModel`。它只重试未完成的 API call，不重复已经执行的 tool。

### Step 3 — Lead plans

Lead 输出一个 DAG，例如：

```text
task_001 build app + tests + docs
task_002 independently verify app
task_002 depends_on task_001
```

Host 不接受自由文本计划，只接受结构化 JSON，并通过 schema、members、dependencies 和 cycles 检查。

### Step 4 — Scheduler dispatches

`task_001` 就绪，分配给 dev。
`task_002` 还不能运行，因为 `task_001` 未完成。

### Step 5 — Worker uses tools

Dev 可能执行：

```text
write_file
append_file
run_command
run_python
submit_artifact
finish_task
```

每次只允许一个动作。长文件必须分块，web search / fetch 也有每 task 上限。

### Step 6 — Artifact handoff

Dev 提交 `app.py`、`tests/test_app.py`、`README.md`。

Host：

- 保存 snapshot；
- 计算 hash；
- 记录 task、agent 和 revision；
- 只有 review 通过的 task 才把这组 artifact 交给 QA。

### Step 7 — Independent review

QA 不复制 dev 的 workspace。它收到：

- accepted artifacts；
- startup命令；
- acceptance matrix；
- execution evidence；
- dependency ledger。

QA 运行真实测试和 HTTP checks，再登记 verification report。

### Step 8 — Final assembly

Lead 选择最终项目需要的 artifact IDs，并指定 destination。

Host：

1. 创建 clean project；
2. 写入 artifacts；
3. 从 root 执行 checks；
4. 检查文件没有被 check 修改；
5. 最终 review；
6. publish `output/project/`、`manifest.json` 和 `RUN.md`。

---

## 5. 为什么系统不是“几个模型聊天”

几个模型在群里聊天不能保证：

- 谁负责什么；
- 哪个任务依赖哪个任务；
- 一个 worker 说的文件到底在哪里；
- 下游拿到的是哪个版本；
- 测试是否真的执行；
- 失败的任务有没有被误当成完成；
- 最终交付是否真的可运行。

AgentEvo 的差异化在 control plane：

| Model does | Host does |
|---|---|
| plans | validates the plan |
| chooses tools | enforces tool policy |
| writes content | snapshots artifact |
| claims completion | checks evidence |
| proposes repair | preserves dependencies and versions |
| suggests project assembly | runs clean integration checks |

展示时可以把这句话记住：

> Reliability comes from interfaces, not the number of agents.

---

## 6. 六个 slide 的讲法与系统知识的对应关系

### Slide 1 — Cover

只说：

> We built a multi-agent system that turns one goal into a verified, runnable delivery.

不要在这里讲课程背景，也不要逐个介绍架构模块。

### Slide 2 — How a goal becomes a runnable delivery

这张 slide 对应一次完整主链：

```text
Web/Group
-> Lead plan
-> DAG scheduler
-> Worker loop
-> Review/deliver
```

讲的时候按箭头走一遍，再补一句：

> The model decides; the host owns state and evidence.

### Slide 3 — Interfaces define reliability

这张 slide 解释“为什么这样设计”：

- Execution：workspace、Docker、communication；
- Evidence：artifact、hash、revision、provenance；
- Repair：findings、dependent repair task、re-registration。

一句话：

> An artifact is a sealed package, not a filename mentioned in chat.

### Slide 4 — Mid-test

先讲条件，再讲数字：

1. HKGAI structural run：6/6；
2. DeepSeek first-goal：2/3；
3. full repair path：1/4。

然后讲判断：

> Search is not the main bottleneck anymore. Task closure and evidence consistency are.

不要说这些是小样本结果之外的普适结论。

### Slide 5 — In-class test

现场只需要引导观众看四个 gate：

1. 任务图和依赖；
2. 真实 command/tool output；
3. artifact hash/revision；
4. acceptance review + integration + delivery。

如果有人问“这是不是 agent 自己说成功”，回答：

> No. Review uses host-recorded execution evidence and accepted snapshots.

### Slide 6 — Reflection

核心不是“agent 数量”，而是：

- topology；
- structured state；
- acceptance interface；
- evaluation rubric；
- task decomposition；
- budget。

最后一句：

> We need better interfaces and narrower tasks, not more agents.

---

## 7. 必须能回答的技术问题

### “你们的 multi-agent 和普通 workflow 有什么区别？”

Lead 不是执行固定 DAG，而是根据自然语言目标和当前 roster 生成计划。执行中还可以根据证据进行 bounded replanning。与此同时，host 仍然负责验证、状态、artifact 和交付。

### “Agent 的独立性体现在哪里？”

- 独立 identity；
- 独立 workspace；
- 独立上下文；
- 独立工具执行记录；
- 同一 owner 在 group 内串行。

限制是：当前所有角色通常使用同一个 base model，所以这是“role and context independence”，不是“different trained models”。

### “记忆怎样工作？”

每次任务形成 episode。成功经验经过重复和去重后变成 lesson；满足重复成功条件后可能形成 skill。以后按 task family 和文本相似度检索，并只注入短名单。

### “怎样防止错误交付？”

四层：

1. schema validation；
2. tool policy / sandbox；
3. artifact snapshot；
4. independent review + clean integration check。

### “失败怎么办？”

Host 不重跑已成功 task。它保存 records，Review 返回 findings，Lead 受预算约束地 replan。新 repair task 会继承依赖和原验收义务。

### “API 断了怎么办？”

`RecoveringModel` 对 transient network/408/429/5xx 错误做指数退避，只重试未完成的 model call。已经执行的 tool 不会重放。

### “为什么需要 Docker？”

Docker 提供 execution boundary：私有 workspace mount、read-only root、资源限制、默认无网络。Search/Fetch 在 host 侧执行，避免给整个 container 任意联网能力。

### “为什么任务板比群聊可靠？”

因为 group chat 是有窗口、可能被截断的 stream；task board 是带 revision 的 state。下游需要的是可解析的 result/artifact，而不是一句“我发在群里了”。

---

## 8. 最容易讲错的四件事

1. **不要说“multi-agent 一定比 single-agent 强”。** 实验显示在单 agent 能完成的任务上，team size 没有稳定收益。
2. **不要把 6/6 和 DeepSeek 2/3 混成一个成功率。** 它们使用不同模型、运行条件和任务范围。
3. **不要说系统会自动 self-improve 代码。** 当前能做 experience distillation 和 retrieval，不会自动改 framework source。
4. **不要说 QA 通过就是 source 正确。** Review 检查证据覆盖，但任何测试只证明它覆盖的行为。

---

## 9. 30–60 分钟学习路径

### 0–10 min：跑一遍

```bash
python harness/run_groups.py --demo
```

观察：

- group created；
- task sender；
- Lead plan；
- task started / finished；
- artifact；
- project delivered。

### 10–25 min：读主链

按顺序只看这些函数：

1. `harness/run_groups.py::main`
2. `groups.py::GroupService.start`
3. `groups.py::GroupService._run`
4. `scenario.py::build_scenario`
5. `goals.py::_run_goal`
6. `goals.py::execute_task`
7. `agent.py::Agent.run`
8. `artifacts.py::ArtifactSession.submit`
9. `project.py::assemble`

### 25–35 min：理解接口

把下面五个词写成自己的解释：

- task graph；
- artifact snapshot；
- dependency handoff；
- acceptance matrix；
- integration check。

### 35–45 min：对着 slide 讲一遍

每张 slide 只说一个点：

- 2：完整链路；
- 3：三个接口；
- 4：任务闭合；
- 5：四个 gate；
- 6：interface > headcount。

### 45–55 min：做 contingency rehearsal

练习两句话：

- 如果 in-class task 还在运行：我展示 task graph、artifact 和 review。
- 如果 API 挂掉：切到已保存的 run，解释同一套证据链。

---

## 10. 最终心智模型

如果只记住一段话，记这个：

> AgentEvo is a model-driven planning system wrapped in a host-owned execution and evidence layer. The Lead proposes a DAG, workers use tools inside isolated workspaces, the host snapshots artifacts and records execution, independent review checks acceptance, and project assembly runs the final integration tests before delivery.

