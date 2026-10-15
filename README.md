# agentevo — Evolutionary Multi-Agent Collaboration Core

NLP 期末项目（MAIE5221 / ARIN5202）：一个**与任何 agent 框架解耦的 Python 多智能体核心**，端到端跑通"人类下任务 → 拆解委派 → 执行 → 汇总"，并自带记忆进化、双层隔离与评测 harness。

## 现在能做什么

- **团队协作**：Lead + 命名队友；持久邮箱（离线成员消息排队、恢复后送达）；带依赖关系与版本校验（CAS）的共享任务板
- **群聊 + 私聊两种拓扑**：`post_message` 的 `target="team"` 广播到共享转录，写成员名则走邮箱私聊——**两者互斥，私聊不会退化成广播**。agent 在每条子任务开始时读取并确认收件箱
- **实验控制**：`--no-room` / `--no-inbox` 可以按住这两条内容通道，`--sandbox docker` 换真实执行边界，`--repeats` 重复整轮，报告会自动警告"召回覆盖率过低"和"某个任务族被步数预算卡住"
- **按能力委派**：Lead 按任务的 family 匹配队友的技能标签派活，并记录全过程
- **双层隔离**：① 工作区路径守卫（拒绝绝对路径、`..` 逃逸、符号链接逃逸）；② 执行沙箱——子进程后端（cwd 固定 + 环境变量白名单 + 超时杀进程组）与 **Docker 容器后端**（只挂载工作区、默认无网络、只读根文件系统、CPU/内存/PID 限额）。⚠️ **注意：第①层只保护文件工具，`run_command` 会绕过它**——见下面"做不到"第一条
- **完整工具集（作业 2.3 四类）**：联网检索 `web_search`、文件增删改查、**执行代码** `run_command` / `run_python`、**版本控制** `git`
- **Human-in-the-Loop**：agent 遇到歧义主动暂停提问；不可逆动作（如 `git push`）需要人类批准；每次问答写入审计日志
- **三层记忆**：`episodes.jsonl`（情景）→ 蒸馏 → `lessons.jsonl`（语义）+ `skills/*.md`（程序性），全部纯文本
- **进化机制**：TF-IDF 检索 → 注入 prompt → 用后回写成功/失败 → 定期蒸馏 → 低效经验按权重淘汰
- **评测 harness**：自动统计完成率、耗时、工具调用数、重试次数、提问次数、**记忆召回条目数与覆盖率**，并输出报告；支持"开/关记忆"消融对照，以及重复轮次、按任务族过滤、按住群聊通道、切换执行边界等实验控制

## 与 dsh 集成

记忆与进化已通过 **MCP server** 接进 DeepSeek Harness，并端到端验证：

```bash
python integrations/dsh/make_patch.py --out /tmp/agentevo-dsh.yml
dsh headless --patch /tmp/agentevo-dsh.yml "列出 mcp__agentevo__ 下的工具"
```

dsh 会把五个工具暴露成 `mcp__agentevo__memory_retrieve` 等。选 MCP 而非 Cordis 插件的原因、以及"验到了什么程度"的证据，见 [集成说明](integrations/dsh/README.md)。

## 现在**不**能做到的（明确边界）

- **只接了工具层，没替换 dsh 的 agent loop**（那需要 Cordis 插件，当前需求不要求）
- **⚠️ `run_command` 没有文件系统边界**。默认的子进程后端只钉住工作目录、洗掉环境变量、设超时；**它不限制进程能读什么文件**。真实模型评测中，一个 agent 用 `git rev-parse --show-toplevel` 找到仓库根目录，读到了 `src/agentevo/tasks.py`（答案就在里面）和别的运行留下的产物。结论性实验必须加 `--sandbox docker`。两条对称测试把这条限制钉住了（`tests/test_sandbox.py`）
- **"学习效果"只在受控条件下被证实了一部分**。干净可归因的结果只有一条：`team_convention` 家族里，两个"学生"任务关记忆 **0/4 通过**、开记忆 **4/4 通过**。至于"记忆让真实模型整体变强"——**未被证实**，因为步数预算给够之后两臂都是 100%，这套任务集测不出来
- 默认沙箱是子进程级"约定隔离"；容器后端已实现且是唯一的真实边界
- agent 顺序执行，因此任务板的 CAS 从未在真实并发竞争中触发
- 跨工作区的产物合并尚未实现（多 agent 协作编辑同一份文档会很吃力）
- 变异测试是**手写的 12 个变异**（`python harness/mutate.py`，现为 12/12 killed），覆盖的是我想得到的行为，不等于测试没有盲区
- 独立 agent 审查因工具链故障未能执行（见审查说明书第 9 节）

## 快速开始

```bash
conda activate agentevo     # Python 3.12 + pytest + hypothesis + httpx

# 1. 先看这台机器实际具备哪些能力
python harness/diagnostics.py

# 2. 跑一遍演示，看完整故事（离线、确定性）
python demo/run_demo.py

# 3. 跑测试套件（347 个用例）
python -m pytest tests/ -p no:cacheprovider

# 4. 跑完整开发集评测并生成报告
python harness/run_eval.py --out docs/report.md

# 5. 跑消融对照（记忆开/关）——证明进化有效的关键实验
python harness/run_eval.py --ablation --out docs/report.md

# 6. 用容器沙箱重跑一遍（真实隔离边界）
python harness/run_eval.py --ablation --sandbox docker --out docs/report-docker.md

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
| **4** | 12 步，40 任务 | **100.0%** | **77.5%** | 记忆"变差 22.5 分"？→ 9 次失败里 8 次**记忆一条都没注入**；真正起作用的是**步数预算** |
| **5** | **20 步**，40 任务 | **100.0%** | **100.0%** | 预算一提，"变差"消失。这套任务对强模型没有区分度 |
| **6** | 20 步 + 容器沙箱 + 群聊不注入 | 60.0% | **90.0%** | 两个"学生"任务 **0/4 → 4/4**，这才是干净的可归因结果 |

每一轮都在报告里留了原始日志（`docs/report-real*.md` / `.runs.jsonl`），包括那次看起来"记忆有害"的第四轮（`docs/report-real-budget12.*`）——**没有删，也没有改**。

这六轮顺带查出**两个真实缺陷**（详见 [技术报告](docs/技术报告.md) 第 18 节后半段）：

1. **群聊是一条未受控的跨 agent 传输通道。** agent 会把结论广播到群里，而群聊记录被注入每个人的提示词——所以那个我以为"隔离"的任务族，其实没有隔离。已加 `--no-room` 开关和两条对称测试。
2. **`run_command` 完全没有文件系统边界。** 见上面"做不到"第一条。已加测试钉住，结论性实验改用容器。

**诚实的一句话**：这个项目能证明的是"**机制是通的，且在受控条件下能把一个约定从教师传到学生**"；**还没有**证明"记忆让真实模型整体变强"。要证明后者，需要一套按真实模型校准过难度、且答案无法从工作区或源码推断的任务集——那是下一步。

## 目录结构

```
src/agentevo/       核心库
  workspace.py        每 agent 独立工作区 + 路径守卫
  sandbox.py          执行沙箱（子进程 / Docker 容器）
  tools.py            工具注册表 + 11 个工具
  team.py             名册 / 持久邮箱 / 任务板
  room.py             群聊拓扑（共享转录）
  memory.py           三层记忆 + 检索 + 淘汰规则
  evolution.py        蒸馏与经验合并
  agent.py            单 agent 执行循环
  orchestrator.py     Lead：拆解、委派、汇总
  hitl.py             人类通道 + 审批策略
  scenario.py         把以上模块装配成可运行系统
  metrics.py          指标记录与聚合
  report.py           Markdown 报告生成
  mock.py             确定性的模型替身
  llm.py              LLM 接口（Scripted / Rule / DeepSeek）
harness/            评测入口 + 能力诊断
demo/               端到端演示
tests/              测试套件（347 个用例）
tasks/dev-set/      开发任务集（26 个任务 / 9 个族）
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
