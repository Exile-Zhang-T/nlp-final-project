# agentevo — Evolutionary Multi-Agent Collaboration Core

NLP 期末项目（MAIE5221 / ARIN5202）：一个**与任何 agent 框架解耦的 Python 多智能体核心**，端到端跑通"人类下任务 → 拆解委派 → 执行 → 汇总"，并自带记忆进化、双层隔离与评测 harness。

## 现在能做什么

- **团队协作**：Lead + 命名队友；持久邮箱（离线成员消息排队、恢复后送达）；带依赖关系与版本校验（CAS）的共享任务板
- **群聊 + 私聊两种拓扑**：`post_message` 的 `target="team"` 广播到共享转录，写成员名则走邮箱私聊——**两者互斥，私聊不会退化成广播**。agent 在每条子任务开始时读取并确认收件箱
- **实验控制**：`--no-room` / `--no-inbox` 可以按住这两条内容通道，`--sandbox docker` 换真实执行边界，`--repeats` 重复整轮，报告会自动警告"召回覆盖率过低"和"某个任务族被步数预算卡住"
- **交付汇总**：`--handover DIR` 把一次运行的全部产出物按 task id 分命名空间收集起来并生成 `manifest.md`——每 agent 独立目录是 2.2 的要求，但没有汇总层它就不是交付物
- **同能力轮转**：多个队友具备同一能力时轮流接手，而不是永远派给第一个；这也是"团队规模"这个变量能真正连上通信开销实验的前提
- **按能力委派**：Lead 按任务的 family 匹配队友的技能标签派活，并记录全过程
- **双层隔离**：① 工作区路径守卫（拒绝绝对路径、`..` 逃逸、符号链接逃逸）；② 执行沙箱三个后端——**`sandbox-exec` 内核路径黑名单（默认）**、子进程后端、**Docker 容器后端**（只挂载工作区、默认无网络、只读根文件系统、CPU/内存/PID 限额）。⚠️ 第①层只保护文件工具，`run_command` 会绕过它；第②层的黑名单能挡住真实发生过的逃逸，但仍是黑名单——见下面"做不到"第一条
- **完整工具集（作业 2.3 四类）**：联网检索 `web_search`、文件增删改查、**执行代码** `run_command` / `run_python`、**版本控制** `git`
- **Human-in-the-Loop**：agent 遇到歧义主动暂停提问；不可逆动作（如 `git push`）需要人类批准；每次问答写入审计日志
- **三层记忆**：`episodes.jsonl`（情景）→ 蒸馏 → `lessons.jsonl`（语义）+ `skills/*.md`（程序性），全部纯文本
- **进化机制**：TF-IDF 检索 → 注入 prompt → 用后回写成功/失败 → 定期蒸馏 → 低效经验按权重淘汰
- **评测 harness**：自动统计完成率、耗时、工具调用数、重试次数、提问次数、**记忆召回条目数与覆盖率**，并输出报告；支持"开/关记忆"消融对照，以及重复轮次、按任务族过滤、按住群聊通道、切换执行边界等实验控制
- **本地网页工作台**（`python ui/server.py`）：勾选任务、开关"允许查记忆"、换沙箱，点一次运行就能看着团队干活——左边是团队与任务板，中间是共享群聊和每个子任务的结果（含每次工具调用的真实输出），右边是各 agent 学到了什么、以及这一轮的指标。只用标准库实现，不引入任何依赖

### 网页工作台长什么样

```
┌───────────────────────────────────────────────────────────────────────┐
│ agentevo   目标[__________]  ☑允许查记忆  沙箱[guarded▾]  [运行]       │
├──────────────┬────────────────────────────┬───────────────────────────┤
│ 团队          │ 共享群聊（实时）             │ 记忆                       │
│  lead        │ [001] lead: goal received   │ researcher  3 次经历        │
│  engineer    │ [002] lead: delegating …    │  ▸ ls-0001 有效 权重 0.5   │
│  researcher  │ [004] researcher: done …    │ engineer    1 次经历        │
│  writer      │                             │                           │
├──────────────┤                             ├───────────────────────────┤
│ 任务板        │ 子任务结果                   │ 指标                       │
│  task-1 done │ ▸ dev-extract-03 success    │ 完成率 50.0% (2/4)         │
│  task-2 open │   召回 [] · 1 次工具         │ 召回过的运行 1/4           │
└──────────────┴────────────────────────────┴───────────────────────────┘
```

默认勾的就是 `data_extraction` 那个族——前两个任务失败、第三个成功并蒸馏出一条经验、第四个**召回它**并直接通过。**开关一次"允许查记忆"，第四步的结果就会变**，这是整个项目的主张，现在点一下就能看见。

**它的边界**（同样的诚实口径）：只绑定 `127.0.0.1`、没有任何认证，是个本机工作台不是服务；人类通道是脚本化的（每问自动答 yes，页面会如实标出来）；一次运行最多 12 个任务——这些都在 `ui/server.py` 顶部写明。

## 与 dsh 集成

记忆与进化已通过 **MCP server** 接进 DeepSeek Harness，并端到端验证：

```bash
python integrations/dsh/make_patch.py --out /tmp/agentevo-dsh.yml
dsh headless --patch /tmp/agentevo-dsh.yml "列出 mcp__agentevo__ 下的工具"
```

dsh 会把五个工具暴露成 `mcp__agentevo__memory_retrieve` 等。选 MCP 而非 Cordis 插件的原因、以及"验到了什么程度"的证据，见 [集成说明](integrations/dsh/README.md)。

## 现在**不**能做到的（明确边界）

- **只接了工具层，没替换 dsh 的 agent loop**（那需要 Cordis 插件，当前需求不要求）
- **⚠️ 沙箱边界是"够用"而不是"完整"**。默认的 `guarded` 走 macOS `sandbox-exec`，已能挡住真实发生过的逃逸（读源码答案、读别的运行的产物、`git rev-parse`），代价约 7 ms/次；但它是**黑名单**，不在名单里的路径（如 `/etc/passwd`）仍可读。**Linux 上 `guarded` 会退回没有边界的 `subprocess`**——这是已知缺口。要完整边界请用 `--sandbox docker`。相关测试在 `tests/test_sandbox.py`
- **"学习效果"只在受控条件下被证实了一部分**。干净可归因的结果只有一条：`team_convention` 家族里，两个"学生"任务关记忆 **0/4 通过**、开记忆 **4/4 通过**。至于"记忆让真实模型整体变强"——**未被证实**，因为步数预算给够之后两臂都是 100%，这套任务集测不出来
- 容器后端已实现，但**默认不用它**（每条命令起一个容器太慢）；默认是 macOS 的 `sandbox-exec` 路径黑名单，在 Linux 上会退回没有边界的 `subprocess`
- **agent 仍然是顺序执行的**。任务板本身的并发保护已经测过（8 线程 / 6 进程同时抢一个任务，都恰好 1 个赢家），但**没有任何一条执行路径真的并行跑过 agent**——并行会牵出工作区、记忆、人类通道的并发问题
- 跨工作区的产物**只汇总不合并**：`--handover` 会把各工作区的产出按任务收集起来并生成清单，但两个 agent 改了同一份文档的两个副本时，它不会自动合并——谁覆盖谁是个语义问题，文件操作回答不了
- 变异测试是**手写的 33 个变异**（`python harness/mutate.py`，现为 33/33 killed），覆盖的是我想得到的行为，不等于测试没有盲区。**而且它自己曾经长期失效**：脚本只复制 `src/` 和 `tests/`，套件却还依赖 `harness/` 和 `ui/`，副本在收集阶段就报错，于是每个变异都被记成 killed。现在脚本先跑一遍未变异的基线，不绿就拒绝执行——从 `test_calibrate.py` 加入的那轮起、到修好之前，所有"全部 killed"都不可信
- 独立 agent 审查只**部分**完成（3 个审查 agent 里只有 1 个收到任务简报）。它查出的 6 条已逐条处置；第二轮人工复查又发现 4 条（真实搜索后端其实是坏的、跨进程新建 id 会撞、审批在配额用完后会放行、一个死参数），也一并修了——见 [独立审查报告](docs/独立审查报告.md)

## 快速开始

```bash
conda activate agentevo     # Python 3.12 + pytest + hypothesis + httpx

# 1. 先看这台机器实际具备哪些能力
python harness/diagnostics.py

# 2. 跑一遍演示，看完整故事（离线、确定性）
python demo/run_demo.py

# 2b. 想要界面的话，开一个本地网页工作台（无需额外依赖）
python ui/server.py            # 然后打开它打印出来的 http://127.0.0.1:8765/

# 3. 跑测试套件（453 个用例）
python -m pytest tests/ -p no:cacheprovider

# 4. 跑完整开发集评测并生成报告
python harness/run_eval.py --out docs/report.md

# 5. 跑消融对照（记忆开/关）——证明进化有效的关键实验
python harness/run_eval.py --ablation --out docs/report.md

# 6. 用容器沙箱重跑一遍（真实隔离边界）
python harness/run_eval.py --ablation --sandbox docker --out docs/report-docker.md

# 6b. 验证测试套件自身有没有用（约 40 秒）
python harness/mutate.py --out docs/mutation-report.md

# 6c. 看看哪些任务真的有区分度（只读日志，不花钱、不联网）
python harness/calibrate.py --out docs/calibration.md

# 6d. 跑"难度仪器"那一组（9 个故意做难的任务，默认不参与评测）
python harness/run_eval.py --backend deepseek --dev-set hard --max-steps 20 \
  --repeats 3 --out docs/report-real-hard.md

# 6e. 把产出物汇总到一个目录（含 manifest，按 task id 分命名空间）
python harness/run_eval.py --limit 12 --handover /tmp/handover --out docs/report.md

# 6f. 量一下群聊开销怎么随团队规模变化（纯离线，秒级）
python harness/scaling.py --out docs/scaling.md

# 7. 用真实 DeepSeek 模型跑一遍（需要 API key，约 15 分钟）
export DEEPSEEK_API_KEY=...     # 从不写入仓库
python harness/run_eval.py --backend deepseek --ablation --out docs/report-real.md

# 8. 唯一一条可以放心归因的实验：容器沙箱 + 群聊不注入 + 步数给够（约 15 分钟）
python harness/run_eval.py --backend deepseek --sandbox docker --ablation \
  --families team_convention --no-room --max-steps 20 --repeats 2 \
  --out docs/report-real-docker-noroom.md
```

## 实验结果：六轮真实模型消融，以及每一轮暴露出的失真

| 轮次 | 条件 | memory OFF | memory ON | 查清楚之后 |
|---|---|---|---|---|
| 1–3 | 12 步，26→35 任务 | 96.2% / 96.7% / 91.4% | 100% / 100% / 97.1% | 增益都不能归因于记忆，属于噪声 |
| **4** | 12 步，40 任务 | **100.0%** | **77.5%** | 记忆"变差 22.5 分"？→ 真正起作用的是**步数预算** |
| **4（重跑）** | 相同的 12 步配置 | 82.5% | 90.0% | **符号翻转成 +7.5 pt** ——同一配置重跑一次结论就反了，说明那个 −22.5 是抢预算时的随机抖动 |
| **5** | **20 步**，40 任务 | **100.0%** | **100.0%** | 预算一提，"变差"消失。这套任务对强模型没有区分度 |
| **6** | 20 步 + 容器沙箱 + 群聊不注入 | 60.0% | **90.0%** | 两个"学生"任务 **0/4 → 4/4**，这才是干净的可归因结果 |
| **7** | 20 步 + **默认沙箱** + 群聊不注入 | 60.0% | **100.0%** | 换成新默认后端重跑，结论一致；探针上 **0/4 → 4/4** |

**还有一个必须一起看的数字**：把 397 次真实模型运行按任务统计（`python harness/calibrate.py --min-runs 3`），**49 个任务里 42 个每次都通过，真正有区分度的只有 2 个**——而且这两个就是 `team_convention` 里"跨 agent 传递隐含约定"的那两个学生任务。另有 5 个"看起来有差异"的被单独归类为偶发（单次失手或模型吐出非法 JSON）。完整表在 `docs/calibration.md`，可以用上面那条命令逐字复现。

（不带 `--min-runs` 时默认门槛是 4 次运行，于是 9 个只采了 3 次的任务会被判成 `thin`，输出变成 `ceiling 34 / noise 4 / thin 9`。这是同一批数据的另一种切法，不是矛盾——但 `calibration.md` 里那张表是 `--min-runs 3` 生成的。）

**我按这个结论试着造过三次更难的题，三次都没做成**（详见 [技术报告](docs/技术报告.md) 第 18 节）：叠加 5–6 条显式约束（12/12 通过）、把格式藏进一个没点名的样例文件（3/3 通过）、再藏规则（修掉我自己写错的一条断言之后，27 次运行通过 26 次）。结论是一条负向规律：**明写的要求强模型几乎不会漏，从样例归纳格式它也做得到**。这 9 个新任务因此保留为**仪器**（`--dev-set hard`，默认不参与评测），而不是"难题集"。

**从第四轮起**每一轮都在报告里留了原始日志（`docs/report-real*.md` / `.runs.jsonl`），包括那次看起来"记忆有害"的第四轮（`docs/report-real-budget12.*`）——**没有删，也没有改**。前三轮（26/30/35 个任务）当时只把数字写进了表格，原始日志没有落到仓库里，所以那三行属于文档自述、**无法在本地复核**，这一点技术报告里也承认了。

这六轮顺带查出**两个真实缺陷**（详见 [技术报告](docs/技术报告.md) 第 18 节后半段）：

1. **群聊是一条未受控的跨 agent 传输通道。** agent 会把结论广播到群里，而群聊记录被注入每个人的提示词——所以那个我以为"隔离"的任务族，其实没有隔离。已加 `--no-room` 开关和两条对称测试。
2. **`run_command` 完全没有文件系统边界。** 见上面"做不到"第一条。已加测试钉住，结论性实验改用容器。

**诚实的一句话**：这个项目能证明的是"**机制是通的，且在受控条件下能把一个约定从教师传到学生**"；**还没有**证明"记忆让真实模型整体变强"。要证明后者，需要一套按真实模型校准过难度、且答案无法从工作区或源码推断的任务集——那是下一步。

## 目录结构

```
src/agentevo/       核心库
  workspace.py        每 agent 独立工作区 + 路径守卫
  sandbox.py          执行沙箱（子进程 / seatbelt / Docker 容器）
  tools.py            工具注册表 + 11 个工具
  team.py             名册 / 持久邮箱 / 任务板
  room.py             群聊拓扑（共享转录）
  memory.py           三层记忆 + 检索 + 淘汰规则
  evolution.py        蒸馏与经验合并
  handover.py         把各工作区的产出汇总成一个交付目录 + 清单
  agent.py            单 agent 执行循环
  orchestrator.py     Lead：拆解、委派、汇总
  hitl.py             人类通道 + 审批策略
  scenario.py         把以上模块装配成可运行系统
  metrics.py          指标记录与聚合
  report.py           Markdown 报告生成
  mock.py             确定性的模型替身
  llm.py              LLM 接口（Scripted / Rule / DeepSeek）
  tasks.py            任务集、判定标准、外部任务集读取
harness/            评测入口 + 能力诊断 + 变异测试 + 校准 + scaling
demo/               端到端演示
ui/                 本地网页工作台（stdlib http.server + 一张静态页）
tests/              测试套件（453 个用例）
tasks/dev-set/      开发任务集（40 个核心任务 / 12 个族，另有 9 个"难度仪器"）
docs/               技术报告、方案书、架构文档、审查说明书、评测报告
```

## 切换到真实模型

```bash
export DEEPSEEK_API_KEY=...     # 从不写入仓库
python harness/run_eval.py --backend deepseek --out docs/report-real.md
```

作业约束 2.6 禁止 OpenAI/Anthropic，因此真实后端直接走 DeepSeek 的 HTTP 接口，**不经过 OpenAI SDK**。

## 参考文档

- [**技术报告**](docs/技术报告.md) — 每个技术点的做法、理由、替代方案与业界对照
- [方案书](docs/方案书.md) — 目标、里程碑、分工
- [自进化机制设计](docs/自进化机制设计.md) — 记忆 schema 与进化算法
- [系统架构文档](docs/architecture.md) — 交付物 2
- [评测报告](docs/report.md) — 交付物 3
- [**审查说明书**](docs/审查说明书.md) — 给非工程背景读者的逐步验证指南
