# dsh-plugin-agentevo

把本项目的**进化记忆**接进 [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness)（dsh）。
装完之后，dsh 里的多智能体讨论会**跨会话积累经验**——这是 dsh 自带的 agent team 没有的能力。

---

## 为什么是插件，而不是继续用自建的网页 UI

dsh **自带一套多智能体团队**：Lead + 具名 teammate、持久邮箱、共享任务板，以及一套前端 UI
（`dsh-experimental-agent-team` + `dsh-experimental-client-ui-agent-team`，已随桌面应用一起装在
本机）。自建一个网页前端去复刻它是重复劳动，而且做得更差。

但 dsh 自带的团队有两处**明确写着不支持**的东西，恰好是本项目花时间做的事：

| dsh agent-team 的原文 | 本项目对应的能力 |
|---|---|
| "The Team Lead and all teammates **share the same working directory and filesystem**" | 每 agent 独立工作区 + 路径守卫 + 沙箱 |
| "当 teammate 需要**独立工作目录**…时请不要选择——这些都不受支持" | 同上 |
| （没有跨会话记忆） | 三层记忆：episode → 蒸馏 → lesson/skill，带检索、反馈、淘汰 |

所以这个插件补的是**记忆与进化**：让 dsh 的团队讨论结果不只留在当次会话里，而是变成下一次的起点。

于是本项目的自建网页 UI（`ui/`）**已删除**——同一件事只该有一个前端，而那个前端是 dsh 的。
（需要的话可以从 git 历史恢复。）

---

## 安装

插件是 dsh 的"组合包"（profile bundle）：一个声明了 `dsh.bundle.patch` 的 npm 包。
dsh 的插件管理器**支持从本地绝对路径安装**，所以不需要发布到 npm。

```bash
DSH="/Applications/DeepSeek Harness.app/Contents/Resources/runtime/cli/bin/dsh"
P="/Users/zhangjintong/HKUST/nlp-final-project/integrations/dsh-plugin"

# 装进你要用的 profile
"$DSH" plugin --profile web add "$P"

# 确认它进入了组合（会看到 # == dsh-plugin-agentevo 那一段）
"$DSH" --profile web --dump-config | grep -A4 agentevo
```

装完启动：

```bash
"$DSH" --profile web          # 浏览器 UI，会自动打开
"$DSH" --profile headless "…" # 一次性任务，用于脚本/验证
```

### 桌面应用（大多数人用的那个）

`desktop` profile 由应用独占管理：**命令行不能启动它**（`dsh --profile desktop` 会被拒绝），
但**安装可以**——`dsh plugin --profile desktop add <路径>` 是有效的，我实测过。装完
`package.json` 里会多出：

```json
"dependencies": { "dsh-plugin-agentevo": "link:/…/integrations/dsh-plugin" },
"dsh": { "profile": { "bundles": [ …, "dsh-plugin-agentevo" ] } }
```

**生效时机**：该 profile 的 HMR 配置是 `root: []`（不监视任何目录），所以**如果应用正开着，改动
要等下次启动才生效**；如果它没在跑，直接打开就是新的组合。也可以改用应用里侧边栏的**插件**页
安装/启用（同样接受本地路径）。

### 想脚本化地用（比如现场演示）

桌面应用那个 profile 命令行启动不了。所以另建一个 CLI 拥有的 profile，它把 dsh 的团队和我们的
插件组合在一起：

```bash
python integrations/dsh-plugin/make_demo_profile.py     # 幂等
dsh --profile demo "Spawn a teammate named 'scribe' and ask it to call agentevo_stats."
dsh --profile demo --no-open --port 8765                # 或者起 Web UI
```

它的 bundles 是 `dsh-base` + `dsh-headless` + `dsh-experimental-agent-team-profile` +
`dsh-plugin-agentevo`——也就是**团队是 dsh 的、记忆是本项目的、前端是 dsh 的**。

重启后可以这样确认它真的加载了：让模型"调用 agentevo_stats 并把原始 JSON 贴出来"。
如果启动时出现 `dsh: warning: N entry did not activate`，说明没加载成功——那是个需要修的问题，
不要将就。

---

## 它给了 dsh 什么

四个工具，以及**一条自动注入**。

| 工具 | 作用 |
|---|---|
| `agentevo_recall` | 按任务族召回经验（含"这条经验成功率多少"） |
| `agentevo_record` | 记下这次尝试的结果 |
| `agentevo_distill` | 把若干次尝试蒸馏成可复用的经验；证据不足时会**拒绝并说明原因** |
| `agentevo_stats` | 看团队学到了什么（episode 数、活跃/已淘汰经验、技能） |
| `agentevo_feedback` | 报告某一条召回的经验**到底对不对**——这是淘汰机制唯一的输入 |

### 一条经验什么时候算"用过"

这是设计上最需要说清楚的一点，而且**第一版做错了**。

第一版在**召回时**就给每条经验记一次"成功"，理由是"淘汰规则需要用量数据"。
这是在一个把"不谎报证据"当作核心价值的系统里**说了一句不成立的话**：**被提供过不等于有用过**。
如果每次召回都记成功，所有经验都会永远看起来很好——**恰好把淘汰机制废掉**，而淘汰是这个项目自称
最有价值的工程部分。

现在的规则：

- **召回不写任何东西**（有测试钉住：调用前后存储逐字节相同）；
- **记信用发生在 `record` 的时候**——那时结果真的知道了。插件会把这轮会话被提供过的条目 id
  一并带过去，`record` 拿这次尝试的成败给它们记信用；
- 模型如果**明确知道**某条经验把自己带偏了，可以调 `agentevo_feedback` 记一次负反馈。

另外，**技能和 lesson 走不同的计数器**（`record_skill_outcome` vs `record_feedback`）。用错会抛
`UnknownLesson`——这个 bug 就是端到端跑 dsh 时被抓到的：一次召回同时返回了 lesson 和 skill，
而当时只对 lesson 的那条路径做过验证。现在测试里专门有一条覆盖"技能被正确计信用"。

**自动注入**：会话的第一条用户消息被当作"任务"，插件在后台为它召回相关经验，并作为系统提示词的
一段注入。模型不需要记得去查。

**并且经验是共享的**：一个 agent（比如 `researcher`）学到的约定，另一个 agent（比如 `writer`）
也能召回——dsh 自带的团队没有这条路径。

记忆存在 `~/.agentevo/memory/<agent>/`，和已有的 **MCP 集成共用同一份存储**（两个入口，一份记忆）。

---

## 已验证到什么程度

以下是**实际跑出来**的，不是设计意图：

**① 工具真的被调用**（`dsh --profile headless`，真实模型）：

```
$ dsh --profile headless "Call the tool agentevo_record exactly once with
  family=\"dsh_check\", task=\"first attempt\", outcome=\"success\" … Then call
  agentevo_stats. Reply with the raw JSON verbatim."
{"ok":true,"agents":[{"agent_id":"lead","episodes":1,…,"families":["dsh_check"]},…],
 "root":"/Users/zhangjintong/.agentevo"}
```

**② 召回真的返回了经验**：

```
$ dsh --profile headless "Call agentevo_recall with family=\"note_taking\" …
  reply with ONLY the text field of the first recalled item, verbatim."
For note_taking tasks, the sequence write_file succeeded in 1 of 3 attempts.
```

**③ 自动注入真的进了提示词**——问了模型一句"你的指令里有没有关于过往任务的背景经验"，
它逐字引用了注入的内容：

```
**Yes** — background experience about past tasks did appear in my instructions.
Quoted verbatim:

> Relevant experience from past tasks:
> - [Lesson ls-0001] (score 0.093) For note_taking tasks, the sequence
>   write_file -> read_file -> write_file succeeded in 1 of 3 attempts, while
>   write_file failed 2 time(s); prefer the former.
```

**④ 跨 agent 学习**：`researcher` 经历 3 次尝试（2 失败 1 成功）后蒸馏出的经验，
以 `writer` 身份召回得到，`store` 字段是 `shared`。测试见
`tests/test_e2e.py::test_the_bridge_runs_the_whole_evolution_loop`。

---

## 设计上的取舍（以及踩过的坑）

### 为什么插件**不 import 任何 `@deepseek-ai/*`**

第一版用了 `defineTool` 和 `schemastery`，结果装完启动时只得到一句没有解释的失败：

```
dsh: warning: 1 entry did not activate
agentevo-bridge (dsh-plugin-agentevo): failed to import
```

原因：按**路径**安装的插件，它的 import 也从那个路径解析，而 dsh 的包不在那里。
换 npm 上的同名包也不行——版本线不同（`@deepseek-ai/dsh-tools` 是 `0.0.1-rc.1`，
本机运行时是 `0.2.0-rc.2`），那是版本错配而不是修复。

后来读源码发现 `defineTool` 只是构造一个**普通对象**，而 `tools.register` 只要求
`name` + `output.{schema,render}` + `execute`。所以现在直接构造那个对象，
**插件零依赖**——一个不 import 任何东西的插件不会再因为这件事挂掉。

同理，`Config` 也**故意不导出**：Cordis 会拿 `Config["~standard"].validate` 校验，
普通对象会让它在 loader 深处抛 `Cannot read properties of undefined (reading 'validate')`；
而不导出 `Config` 时它是 `if (!runtime.Config) return config`，配置原样传入——正是这里要的。

### 为什么逻辑留在 Python

三层记忆、检索、蒸馏、淘汰都已经在 `src/agentevo/` 里，而且有测试。用 TypeScript 再写一遍
会分叉成两套会漂移的实现——这个项目已经吃过好几次"同一件事存在两处、彼此不一致"的亏。

所以插件每次调用**起一个 Python 进程**（`python -m agentevo.bridge`，JSON 进 JSON 出）。
一次调用约 100ms，一个会话几次，不在热路径上；换来的是没有生命周期可写错。等真的量到瓶颈再改连接复用。

### 怎么防"dsh 升级把插件打哑"

这是这个插件**唯一无法靠测试消除**的风险：dsh 是候选发布版（写这段时本机是 `0.2.1-rc.2`，
上一轮是 `0.2.0-rc.2`——**它自己在我们没动它的情况下升级了一次**，正是下面那条测试先报出来的），
候选发布版可以随时改接口，
而插件出新问题的症状是**没有任何提示**——提示词里少一段，没人会把它和"昨天升了个版本"联系起来。

能做的三件事，都做了：

**① 用到的宿主接口写在一张清单上，并在激活前逐个探测。** `lib/index.js` 里的 `HOST_API`
列出全部四个接口（`on`、`tools.register`、`systemPrompt.variable`、`systemPrompt.section`）。
`probeHost(ctx)` 在 `apply` 一开始就检查它们存不存在，**缺哪个就少用哪个**：
`systemPrompt` 没了照样注册工具，工具注册表没了照样注入提示词，并且**无条件**打一行
`console.warn`，点名缺的是哪个接口、现在什么开着什么关着、以及可以改用 MCP。
（不是 debug 开关后面——被开关挡住的警告不是警告。）

**② 记录"我们验证过哪个版本"。** `VERIFIED_DSH = "0.2.2-rc.3"`。`test/activate.mjs`
在这个版本上 20/20 通过；该版本缺少 `systemPrompt.variable` / `systemPrompt.section`，
插件按设计降级为 tools-only（工具仍可用，自动提示词注入关闭）。有测试会去跑
`dsh --version` 并和这个字符串比对；**版本对不上就是红测试**，而不是一个需要猜的谜。
（2026-10-18 这条测试第一次自己响：宿主从 `0.2.0-rc.2` 升到了 `0.2.1-rc.2`。
重新验证后确认插件在新宿主上照常挂载、四个接口都在、20 条激活检查全绿，才把常量改上去。）
（本机没装 dsh 时这条测试会 skip——诚实地说明"没验证"，而不是假装通过。）

**③ 真的把插件跑起来，包括"宿主残缺"的两条路。** 浏览器插件没有 Python 侧的替身，
所以有一个 Node 脚本干这件事：

```bash
node integrations/dsh-plugin/test/activate.mjs      # 18 项，全绿才 0 退出
```

它搭一个最小宿主、调 `apply`，然后检查：五个工具都注册了、每个工具的
`name`/`output.{schema,render}`/`execute` 形状对（**这正是"没激活"最常见的成因**）、
提示词变量与两段 section 进去了、session 钩子挂上了、`apply` 返回了 disposer；
再跑两个残缺宿主（没有 `systemPrompt`、没有 `tools`）确认**降级而不是崩**；
最后把 `python` 指到一个不存在的解释器，确认**返回 `{ok:false,error:...}` 而不是抛异常**
（工具抛异常会把整个会话带走）。

另外还有一道**静态**防线：测试会扫描源码里所有 `ctx.<某个接口>` 的用法，
凡是不在 `HOST_API` 里的就报错。多伸手摸一个接口在今天能用，在删掉它的那个版本就会哑掉。

**谁能替掉谁**：即使这三条全失效，插件真的加载不了，**记忆本身不会丢**——
MCP 那条路提供同样的工具、读同一份存储。插件只是"让 dsh 的团队也会用记忆"，不是记忆的前置条件。

### 已知边界

- **自动注入从第二步才生效。** 第一次组装发生在任务文本存在之前，而同步钩子里不能 await 子进程。
  只有一步的任务因此自动看不到经验——所以插件同时注入一段策略，让模型自己先调 `agentevo_recall`。
- **注入是按文本相似度全局召回的**，没有 dsh 的"任务族"概念。任务族是模型在调用工具时自己起的名字。
- **`AGENTEVO_DEBUG=1`** 会打印召回细节（事件、key、命中内容），排查时用。
- 插件记录的是**结果与经验**，不是 dsh 内部的完整工具轨迹；后者 dsh 自己已经有记录。
- **宿主接口变了只能降级，不能自动修好。** `probeHost` 保证插件不会崩、并且会说明缺了什么，
  但"新接口长什么样"只有读过新版本 dsh 才知道——那时候要改的是 `HOST_API` 和 `apply` 里对应的那一处。

### 一条提醒：存储里已经有验证时留下的数据

我验证这个插件时是**真跑**的，所以 `~/.agentevo/memory/` 里有几条真实记录（`lead`、`scribe`、
以及更早 MCP 集成验证留下的 `dsh_check`）。它们是真的经验，不是假数据，但也不是你做的工作。
想从干净状态开始：

```bash
python -m agentevo.bridge <<< '{"op":"stats"}'   # 先看有什么
mv ~/.agentevo ~/.agentevo.bak                   # 或者整个挪走（可恢复）
```

---

## 文件

| 文件 | 作用 |
|---|---|
| `cordis.patch.yml` | 组合包层：把插件插进 dsh 的加载器 |
| `lib/index.js` | Cordis 插件：注册工具、自动召回、注入提示词 |
| `lib/bridge.js` | 找 Python 与 checkout、每次调用起一个进程 |
| `../../src/agentevo/bridge.py` | **逻辑在这边**，与 MCP server 共用同一份存储 |
