# agentevo — Evolutionary Multi-Agent Collaboration Core

NLP 期末项目（MAIE5221 / ARIN5202）的第一轮实现：一个**与任何 agent 框架解耦的 Python 多智能体核心**，能在本地端到端跑通"人类下任务 → 拆解委派 → 执行 → 汇总"，并自带记忆进化、每 agent 独立工作区与评测 harness。

## 现在能做什么

- **团队协作**：Lead + 命名队友；持久邮箱（离线成员消息排队、恢复后送达）；带依赖关系与版本校验（CAS）的共享任务板
- **按能力委派**：Lead 按任务的 family 匹配队友的技能标签派活，并记录全过程
- **独立工作区**：每个 agent 一个目录，所有文件操作经过路径守卫；绝对路径、`..` 逃逸、符号链接逃逸都会被拒绝并计数
- **三层记忆**：`episodes.jsonl`（情景）→ 蒸馏 → `lessons.jsonl`（语义）+ `skills/*.md`（程序性），全部纯文本
- **进化机制**：TF-IDF 检索 → 注入 prompt → 用后回写成功/失败 → 定期蒸馏 → 低效经验按权重淘汰
- **评测 harness**：自动统计完成率、耗时、工具调用数、重试次数，并输出报告；支持"开/关记忆"消融对照

## 现在**不**能做什么（明确边界）

- 尚未接入 dsh 插件（下一轮）
- 尚未实现 git 提交推送工具（作业 2.3 的最后一项）
- 沙箱是**进程内路径守卫**，不是内核级隔离
- 默认使用 mock 模型；真实延迟评测需要配置 API key

## 快速开始

```bash
conda activate agentevo     # Python 3.12 + pytest + hypothesis + httpx

# 1. 跑一遍演示，看完整故事（离线、确定性）
python demo/run_demo.py

# 2. 跑测试套件
python -m pytest tests/ -q

# 3. 跑完整开发集评测并生成报告
python harness/run_eval.py --out docs/report.md

# 4. 跑消融对照（内存开/关），这是证明进化有效的关键实验
python harness/run_eval.py --ablation --out docs/report.md
```

## 目录结构

```
src/agentevo/       核心库
  workspace.py        每 agent 独立工作区 + 路径守卫
  team.py             名册 / 持久邮箱 / 任务板
  memory.py           三层记忆 + 检索 + 淘汰规则
  evolution.py        蒸馏与经验合并
  agent.py            单 agent 执行循环（工具、重试、沙箱）
  orchestrator.py     Lead：拆解、委派、汇总
  scenario.py         把以上模块装配成可运行系统
  metrics.py          指标记录与聚合
  report.py           Markdown 报告生成
  mock.py             确定性的模型替身
  llm.py              LLM 接口（Scripted / Rule / DeepSeek）
harness/            评测入口
demo/               端到端演示
tests/              测试套件（154 个用例）
tasks/dev-set/      开发任务集（20 个任务）
docs/               方案书、架构文档、审查说明书、评测报告
```

## 切换到真实模型

```bash
export DEEPSEEK_API_KEY=...     # 从不写入仓库
python harness/run_eval.py --backend deepseek --out docs/report-real.md
```

作业约束 2.6 禁止 OpenAI/Anthropic，因此真实后端直接走 DeepSeek 的 HTTP 接口，**不经过 OpenAI SDK**。

## 参考文档

- [方案书](docs/方案书.md) — 目标、里程碑、分工
- [自进化机制设计](docs/自进化机制设计.md) — 记忆 schema 与进化算法
- [系统架构文档](docs/architecture.md) — 交付物 2
- [评测报告](docs/report.md) — 交付物 3
- [**审查说明书**](docs/审查说明书.md) — 给非工程背景的读者的逐步验证指南
