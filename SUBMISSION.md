# 课程提交总览

**课程**：MAIE5221 / ARIN5202 (L1) — Natural Language Processing  
**项目**：Evolutionary Multi-Agent Collaboration System (`agentevo`)  
**用途**：给评审/答辩的第一入口。过程文档很多，这一页只回答"交什么、看哪里、怎么验证、还差什么"。

---

## 1. 四个交付物

| # | 交付物                               | 位置                                                                         | 状态           |
| - | --------------------------------- | -------------------------------------------------------------------------- | ------------ |
| 1 | GitHub 仓库 + commit 历史截图           | 本仓库；截图待补                                                                   | ⚠️ 见 §4 的 P0 |
| 2 | System Architecture Document      | [`docs/architecture.md`](docs/architecture.md)                             | ✅            |
| 3 | Test Results & Performance Report | [`docs/report-real-guarded-noroom.md`](docs/report-real-guarded-noroom.md) | ✅ 真实模型主报告    |
| 4 | 第 13 周现场展示                        | [`docs/演示脚本.md`](docs/演示脚本.md)                                             | ✅ 脚本；录屏待补    |

> `docs/report.md` 是 mock 后端的管道验证报告，**不是**交付物 3 的性能报告。它的耗时接近 0，只说明工具链能跑通。

---

## 2. 一句话结论

系统已经端到端跑通：Lead 拆解、按能力委派、每个 agent 独立工作区与记忆、群聊/私聊/任务板三种协作通道、HITL、沙箱、12 个工具和自动评测 harness 都有实现与测试。

研究上最干净的一条正面结果是：`team_convention` 的两个"学生"任务，关记忆 **0/4** 通过，开记忆 **4/4** 通过；同时，真实模型的整体消融显示"会学习"相对"冻结真经验"只有 **+1.9 点（p=0.71）**，所以本项目把记忆的价值定位为**内容 + 注入时机**，而不是"只要加一个进化环就会变强"。

第二组主线结果是接口效应：结果放在聊天窗口还是任务板、转录有没有结构、判分器是否归一化、计划在什么时候进入 prompt，都会改变几十个点。论文草稿 [docs/paper-draft.md](docs/paper-draft.md) 把这些串成"Interfaces, Not Agents"。

课程演示新增一个微信式本地工作台（`ui/`）：群聊与私聊共享同一份运行状态，右侧可看成员、任务板、共享技能资产与进化轨迹。团队在固定专家之外可按需启用空白 Worker；通过“执行 + 审查”的成功流程会写入共享 Skill，之后任何角色都能召回。

外部基准 pilot 也跑通了：GSM8K test 8/8、2WikiMultiHopQA dev 8/8，但两者在 12 步下已是天花板；MuSiQue validation 第一组 5/8（62.5%），配对重判 run 为 strict 6/8、value-level 7/8，3 repeats pooled strict 17/24（70.8%）、value-level 21/24（87.5%），是三个里唯一有头部空间的。它们仍只是小样本 pilot，见 [docs/实验记录-外部基准.md](docs/实验记录-外部基准.md)，不要当成 full benchmark。

---

## 3. 三分钟验证

```bash
conda activate agentevo

# 1. 工程与测试
python -m pytest tests/ -p no:cacheprovider
# 期望：727 passed, 1 skipped（Docker/可选后端齐备时；缺少容器依赖会转为跳过）

# 2. 论文数字从证据重算
python harness/verify_paper_numbers.py
# 期望：72/72 claims reproduced（脚本会拒绝重复 claim 标签）

# 3. 外部基准 pilot 数字
python harness/verify_external_pilot.py
# 期望：6/6 external pilot checks reproduced

# 4. 端到端演示（离线、确定性）
python demo/run_demo.py
# 期望：最后打印 Task Completion Rate、耗时、工具调用数与产物目录

# 5. 微信式工作台（群聊/私聊/任务/资产/进化）
python ui/server.py --port 8765
# 打开 http://127.0.0.1:8765/；默认 demo 模型，无需 API key
```

真实模型实验需要 `DEEPSEEK_API_KEY`；每条结论的证据文件在 `docs/evidence-*.runs.jsonl`，汇总在 [`docs/探索状态.md`](docs/探索状态.md)。

---

## 4. P0：提交前必须由团队处理

这些不是代码问题，不能由脚本代劳：

- [ ] **每位成员用自己的 GitHub 账号留下真实 commit**。当前 `git shortlog` 只有 1 个作者，且集中在 2026-10-15 至 10-20；作业明确要求 3–4 人持续贡献，并对"最后集中上传"有重罚条款。
- [ ] 如果实际是单人项目，**先向老师/TA 书面确认是否允许**，不要用补 commit 的方式伪装成多人。
- [ ] 生成并提交 `git log --graph` / `git shortlog -sne` 截图；确认截图里的作者与本项目分工表一致。
- [ ] 确认课程对 AI 辅助的声明要求；在报告中写清 AI 参与范围与人工验证方式。
- [ ] 确认评审能访问仓库（私有仓库需加 collaborator，或按课程要求公开）。
- [ ] 录一段 3–5 分钟的备用演示视频；现场优先跑录屏里验证过的命令，dsh 启动失败时切到 `python demo/run_demo.py`。

---

## 5. 答辩时不要把这三件事说反

1. **先说机制能跑，再说边界。** 主演示用 `team_convention` 的 0/4 → 4/4；不要把"multi-agent 没用"放在开场。
2. **"没有检测到稳定差异"不等于"证明没有差异"。** 团队规模实验是 null result，样本量不足以排除 5–10 个点的真实差异；论文里已经这么写，口头也别说过头。
3. **preflight 的 96.2% / 98.8% 是 in-sample。** HotpotQA 和第二模型没有复现同样的增益；这是边界，不是普适定律。第二个模型的 50/80 vs 50/80 主要是 router 边界检查，不是 preflight 的独立疗效试验。

---

## 6. 推荐阅读顺序

1. 本页 → 2. [`docs/architecture.md`](docs/architecture.md) → 3. [`docs/report-real-guarded-noroom.md`](docs/report-real-guarded-noroom.md) → 4. [`docs/paper-draft.md`](docs/paper-draft.md) → 5. [`docs/演示脚本.md`](docs/演示脚本.md)。

历史实验记录和审查记录保留在 `docs/`，用于回答"这个数字怎么来的"，不需要按顺序读。
