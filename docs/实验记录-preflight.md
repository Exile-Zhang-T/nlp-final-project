# Preflight：开跑前一份好计划，几乎顶掉在线记忆

**日期**：2026-10-20　**模型**：`deepseek-flash`　**任务**：修复后的 dev set 前 8 个
**配置**：单 agent、2 步预算、`--no-room --fresh-workspace --no-memory`，每臂 80 次
**证据**：`docs/evidence-memory-preflight.runs.jsonl`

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
| 无计划（8 题 ×10 次） | 44/80（55.0%） |
| 无计划（同 5 次，40 个答案任务） | 21/40（52.5%） |
| preflight 未 grounded | 15/40（37.5%） |
| preflight grounded | 19/40（47.5%） |

未 grounded 的 planner 看到“documents”但没有文件名，建议用 `run_command` 搜索，
比 `list_files/read_file` 更差；加上“优先 list_files/read_file，run_command
只用于执行代码”的 grounding 后升到 47.5%，但仍低于同 40 次的 52.5% 和全 80 次的 55.0%。
grounded 与 ungrounded 的 +10pp 也不显著（z≈0.9）。

**结论：preflight 没有迁移。** 它擅长的是“短任务里的工具顺序”；遇到
多跳阅读推理，泛化计划没有超过无计划。Dev set 的 96.2% 不能外推成
“所有任务都该 preflight”；n=40 也不足以断言“坏计划一定更糟”。

## 六、边界

- 8 个任务、2 步预算、1 个模型；换成更长的任务，“计划”可能不够，仍然需要记忆。
- Preflight 的 note 是模型从任务描述生成的，不是人工写的；它没有看答案。
- 96.2% 是单次实验的点估计；D-model 的 98.8% 仍是上界。
- HotpotQA 只有 40 个答案任务/变体；37.5/47.5 与 55.0 的差距都在约 1 SE 内，
  但方向足以否证“preflight 普遍有益”。
