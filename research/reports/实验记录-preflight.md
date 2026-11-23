# Preflight：开跑前一份好计划，几乎顶掉在线记忆

> 历史研究记录。以下数据与解释对应本文所列样本、模型和实验设置。当前工作台的分工、预算和验收流程见[执行协议](../../docs/natural-language-goals.md)，不同轮次的证据见[文档索引](../../docs/索引.md)。

**日期**：2026-10-20　**模型**：`deepseek-flash`　**任务**：修复后的 dev set 前 8 个
**配置**：单 agent、2 步预算、`--no-room --fresh-workspace --no-memory`，每臂 80 次
**证据**：`research/evidence/evidence-memory-preflight.runs.jsonl`

---

## 一、问题

记忆四臂和蒸馏器实验都指向一个反常现象：真经验有效，但“会学习”没有增量；
人工挑 2 条经验冻结在 t=0，能到 98.8%。那到底是“经验”值钱，还是
**“开跑前就知道该怎么做”**值钱？

Preflight 就是把这个假设做成最小实验：不让 agent 看任何历史 episode，
只让它在开跑前读一遍任务描述，写 2–3 句操作流程，然后注入系统提示。
没有记忆、没有学习、没有反馈。

## 二、三次迭代

| 变体 | 做法 | 完成 |
|---|---|---|
| preflight-single | 一份全局 note，覆盖两个族 | 68/80（85.0%） |
| preflight-split-v1 | 每族一份 note，但 planner 看到全部 task id，写了“for each task 01–04” | 68/80（85.0%） |
| **preflight-split-v2** | 每族一份 note，并明确“只针对当前一个任务，不要提其他 task id” | **77/80（96.2%）** |

### 为什么 v1 没赢

v1 的 note 修复了 note 族（40/40），却把 extract 从 38/40 打到 28/40：
planner 看到四个 extract 任务，写了“For each task dev-extract-01 through 04…”，
注入到单任务时让 agent 以为要一次做四个。**这不是模型能力问题，是提示词的所指对象错了。**

v2 的 note 变成：

> For the single assigned extraction task, call `read_file` on `source.md`, then
> call `write_file` to create `fields.txt` with one `key: value` line for each
> required field, using only values found in the source. Do not explore with
> `list_files` or add invented content.

## 三、和记忆四臂放在一起

| 臂 | 完成 | 有没有历史经验 |
|---|---|---|
| A 无记忆 | 68.1% | 无 |
| B 启发式记忆 | 71.9% | 有，会学习 |
| B-model（trigger 3） | 76.2% | 有，会学习 |
| B-model（trigger 1） | 91.2% | 有，任务 1 后开始学 |
| D-model（人工 2 条冻结） | 98.8% | 有，t=0 就有 |
| **Preflight v2（无记忆）** | **96.2%** | **无，只有开跑前的计划** |

**Preflight 没有存任何经验，却拿到了 D-model 的 97%。**
它把 A 到 D 的 30.6 点差距中的 28.1 点吃掉了；在线学习（B-t1）只有 91.2%。

逐任务看 v2：

| 任务 | 完成 |
|---|---|
| extract-01 | 8/10 |
| extract-02 | 10/10 |
| extract-03 | 10/10 |
| extract-04 | 9/10 |
| note-01..04 | 40/40 |

## 四、结论

1. 对短任务序列，**“记忆”的主要收益是 t=0 的操作计划**，不是跨任务积累。
2. 计划必须**按族分开、按单任务表述**；一份全局 note 会把一个族的坏建议带进另一个族。
3. 在线学习仍有价值（B-t1 91.2%），但它要先交一次学费；preflight 不用交。
4. 这是一个可以直接上线的功能：`--preflight`，每个任务族一次 LLM 调用，
   把结果缓存进配置即可；不需要 episode 存储、不需要向量库。

## 五、外部基准反例：HotpotQA

把同一套 preflight 放到 HotpotQA 的 8 题上（5 次，40 个答案任务）：

| 变体 | 完成 |
|---|---|
| 无计划（8 题 ×10 次，10 步） | 44/80（55.0%）* |
| 无计划（12 步，pooled：18/40 + 17/40） | **35/80（43.75%）** |
| preflight 未 grounded（12 步） | 15/40（37.5%） |
| preflight grounded（12 步） | 19/40（47.5%） |

\* 55.0% 是 10 步预算，不能与下面 12 步直接比；同预算 canonical 是 35/80=43.75%
（两个独立 40 次样本合并：18/40 与 17/40）。

未 grounded 的 planner 看到“documents”但没有文件名，建议用 `run_command` 搜索；
grounding 后升到 47.5%，但与同预算 no-plan 的 43.75% 差异 +3.75pp（z≈0.4），
ungrounded 的 −6.25pp 也在 1 SE 内（z≈0.7）。grounded 与 ungrounded 的 +10pp 同样不显著（z≈0.9）。

**结论：preflight 没有迁移。** 它擅长的是“短任务里的工具顺序”；遇到
多跳阅读推理，泛化计划没有超过同预算无计划。Dev set 的 96.2% 不能外推成
“所有任务都该 preflight”；n=40 也不足以断言“坏计划一定更糟”。

## 六、边界

- 8 个任务、2 步预算、1 个模型；换成更长的任务，“计划”可能不够，仍然需要记忆。
- Preflight 的 note 是模型从任务描述生成的，不是人工写的；它没有看答案。
- 96.2% 是单次实验的点估计；D-model 的 98.8% 仍是上界。
- HotpotQA 只有 40 个答案任务/变体；同预算 no-plan 45.0%、grounded 47.5%、
  ungrounded 37.5%，差异都在约 1 SE 内，不能据此断言“preflight 普遍有益”。

## 七、Router + 同日对照

上面的 HotpotQA 37.5/47.5 来自不同批次/预算；下面补同预算的 no-plan 对照，
并加了一个模型 router：先判断任务族是 `tool_sequence` 还是 `reasoning`，
只对前者生成 preflight。

| 设置 | 完成 | 说明 |
|---|---|---|
| dev no-plan（同日） | 28/40（70.0%） | 对照 |
| **dev preflight-auto** | **37/40（92.5%）** | 两个族都被分到 `tool_sequence` |
| HotpotQA no-plan（12 步，pooled） | **35/80（43.75%）** | 两个独立 40 次样本：18/40 + 17/40 |
| HotpotQA preflight-auto | 15/40（37.5%） | router 分到 `reasoning`，**没有注入 note** |

- Dev：+22.5 点，约 2.7 SE（p≈0.007），是真实增益；
- HotpotQA：37.5% vs 43.75%，−6.25 点，约 0.7 SE；router 跳过 preflight 后没有额外伤害；
- 同 12 步的两个 no-plan 样本是 18/40（45.0%）和 17/40（42.5%），合并 35/80=43.75%；
  早先的 55.0% 是 **10 步**，不可直接比。

**结论：router 规则可以上线**——短工具序列任务用 preflight，多跳阅读任务跳过。

## 八、第二个模型：没有复现

用 `deepseek-chat` 先跑了 2 次 pilot，又补到 10 次（80 次/臂）：

| 设置 | no-plan | preflight-auto |
|---|---|---|
| dev set，2 步 | 16/16（100%） | 16/16（100%） |
| hard set，5 步 | 10/16（62.5%） | 10/16（62.5%） |
| **hard set，5 步，10 次** | **50/80（62.5%）** | **50/80（62.5%）** |

dev set 对 `deepseek-chat` 是天花板，根本没有可测空间；hard set 有 62.5% 的
headroom，但 router 只对 `constraint_stack` 生成 preflight（`implicit_standard`
被判为 reasoning），两臂仍然一模一样。

**补到 80 次/臂后仍然完全相同：50/80 vs 50/80，10 次重复每次都是 62.5%。**
这不是小样本噪声，而是明确的模型依赖：preflight 在 flash 的短任务上有增益，
在 `deepseek-chat` 的 hard set 上完全没有。下一步是把 hard set 的 router
判定逐族检查，并在更多模型上测。

## 九、Kaggle SMS pilot

从 Kaggle 的 SMS Spam Collection 抽了 10 条短信，做 4 个客观计数/最长消息任务
（读 `msg_01.md`…`msg_10.md`，输出一行 `Answer:`）。3 步预算、3 次重复
（12 次/臂）：

| 变体 | 完成 |
|---|---|
| no-plan | 8/12（66.7%） |
| preflight-auto | 6/12（50.0%） |

router 把 `sms_reasoning` 判为 `reasoning`，**没有注入 note**；两臂差异是
重复间波动（no-plan 75/100/25，preflight 75/0/75），n=12 不能下结论。
它的价值是第三个外部任务族的 router 行为检查：多消息计数被判为 reasoning，
没有误用 preflight。
