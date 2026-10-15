# agentevo — Evolutionary Multi-Agent Collaboration Core

NLP 期末项目（MAIE5221 / ARIN5202）：一个**与任何 agent 框架解耦的 Python 多智能体核心**，端到端跑通"人类下任务 → 拆解委派 → 执行 → 汇总"，并自带记忆进化、双层隔离与评测 harness。

## 现在能做什么

- **团队协作**：Lead + 命名队友；持久邮箱（离线成员消息排队、恢复后送达）；带依赖关系与版本校验（CAS）的共享任务板
- **群聊拓扑**：多 agent 与人类共享同一份有序转录，Lead 的委派与完成都广播在其中
- **按能力委派**：Lead 按任务的 family 匹配队友的技能标签派活，并记录全过程
- **双层隔离**：① 工作区路径守卫（拒绝绝对路径、`..` 逃逸、符号链接逃逸）；② 执行沙箱——子进程后端（cwd 固定 + 环境变量白名单 + 超时杀进程组）与 **Docker 容器后端**（只挂载工作区、默认无网络、只读根文件系统、CPU/内存/PID 限额）
- **完整工具集（作业 2.3 四类）**：联网检索 `web_search`、文件增删改查、**执行代码** `run_command` / `run_python`、**版本控制** `git`
- **Human-in-the-Loop**：agent 遇到歧义主动暂停提问；不可逆动作（如 `git push`）需要人类批准；每次问答写入审计日志
- **三层记忆**：`episodes.jsonl`（情景）→ 蒸馏 → `lessons.jsonl`（语义）+ `skills/*.md`（程序性），全部纯文本
- **进化机制**：TF-IDF 检索 → 注入 prompt → 用后回写成功/失败 → 定期蒸馏 → 低效经验按权重淘汰
- **评测 harness**：自动统计完成率、耗时、工具调用数、重试次数、提问次数，并输出报告；支持"开/关记忆"消融对照

## 与 dsh 集成

记忆与进化已通过 **MCP server** 接进 DeepSeek Harness，并端到端验证：

```bash
python integrations/dsh/make_patch.py --out /tmp/agentevo-dsh.yml
dsh headless --patch /tmp/agentevo-dsh.yml "列出 mcp__agentevo__ 下的工具"
```

dsh 会把五个工具暴露成 `mcp__agentevo__memory_retrieve` 等。选 MCP 而非 Cordis 插件的原因、以及"验到了什么程度"的证据，见 [集成说明](integrations/dsh/README.md)。

## 现在**不**能做到的（明确边界）

- **只接了工具层，没替换 dsh 的 agent loop**（那需要 Cordis 插件，当前需求不要求）
- **"学习效果"由确定性 mock 模型证明，未经真实大模型验证**——机制可测，但"真实模型也会变强"尚未证实
- 默认沙箱是子进程级"约定隔离"；容器后端已实现但默认关闭（评测要跑上百次，容器启动会主导耗时）
- agent 顺序执行，因此任务板的 CAS 从未在真实并发竞争中触发
- 跨工作区的产物合并尚未实现（多 agent 协作编辑同一份文档会很吃力）
- 尚未做变异测试；独立 agent 审查也因工具链故障未能执行（见审查说明书第 9 节）

## 快速开始

```bash
conda activate agentevo     # Python 3.12 + pytest + hypothesis + httpx

# 1. 先看这台机器实际具备哪些能力
python harness/diagnostics.py

# 2. 跑一遍演示，看完整故事（离线、确定性）
python demo/run_demo.py

# 3. 跑测试套件（283 个用例）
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
```

## 实验结果（35 个任务，消融：记忆开/关）

| 配置 | 总完成率 | 记忆增益 | 平均耗时 |
|---|---|---|---|
| mock + 子进程沙箱 | 75.7% | +14.29 pt | 0.0036 s |
| mock + 容器沙箱 | 75.7% | +14.29 pt | — |
| **真实 DeepSeek** | **94.3%** | **+5.71 pt** | **11.36 s** |

**但真实模型那 +5.71 点不能归因于记忆。** 逐条比对 70 次运行，两组只有 2 个任务不同：一个是模型偶发的 JSON 格式错误，另一个是两边都耗尽了步数预算、只有一边在耗尽前产出了合规文件——**两条都与记忆无关**。

这轮实验真正的产出是三条关于实验设计的结论（详见 [技术报告](docs/技术报告.md) 第 18 节）：

1. **mock 会系统性夸大记忆收益**——mock 里查记忆零成本，真实模型平均多花 1.8 秒。
2. **任务难度必须按真实模型校准**，否则天花板效应让效果无法测量。
3. **精心设计的"难题"未必难**：模型根本不会去猜摘要，它直接跑代码——能难住它的是"不知道要什么"，不是"算不出来"。

**最大的缺口**：agent 的工作区是持久的，它能读到自己以前的产出，所以文件系统本身已经在充当记忆。要隔离蒸馏记忆的贡献，任务必须满足"正确答案无法从工作区历史文件推断"——这个条件本轮的实验设计还没有满足。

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
tests/              测试套件（283 个用例）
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
