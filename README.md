# agentevo — Evolutionary Multi-Agent Collaboration Core

NLP 期末项目（MAIE5221 / ARIN5202）：一个**与任何 agent 框架解耦的 Python 多智能体核心**，端到端跑通"人类下任务 → 拆解委派 → 执行 → 汇总"，并自带记忆进化、双层隔离与评测 harness。

> **课程提交/答辩入口**：[SUBMISSION.md](SUBMISSION.md)。四个交付物、真实模型报告、验证命令和仍需团队补齐的 P0 项都在那一页；不要从 70 多份过程文档里自己找。

## 现在能做什么

- **团队协作**：Lead + 命名队友；持久邮箱（离线成员消息排队、恢复后送达）；带依赖关系与版本校验（CAS）的共享任务板
- **群聊 + 私聊两种拓扑**：`post_message` 的 `target="team"` 广播到共享转录，写成员名则走邮箱私聊——**两者互斥，私聊不会退化成广播**。agent 在每条子任务开始时读取并确认收件箱
- **实验控制**：`--no-room` / `--no-inbox` 可以按住这两条内容通道，`--sandbox docker` 使用统一容器执行边界，`--repeats` 重复整轮，报告会自动警告"召回覆盖率过低"和"某个任务族被步数预算卡住"
- **存储可靠性**：追加日志**耐久写入**（flush + fsync）、**容错读取**（坏行进 `.corrupt` 并计数、不静默吞）、**写入代价与历史无关**（实测 0.2 ms/次，改前 100→2000 条会从 0.42 涨到 8.81 ms）；`PYTHONPATH=src python -m agentevo.doctor` 可体检与修复
- **交付汇总**：`--handover DIR` 把一次运行中**成功任务**的完整产物快照按 task id 分命名空间收集起来并生成 `manifest.md`；partial/failure 产物需在 API 中显式 `include_failed=True`——每 agent 独立目录是 2.2 的要求，但没有汇总层它就不是交付物
- **同能力轮转**：多个队友具备同一能力时轮流接手，而不是永远派给第一个；这也是"团队规模"这个变量能真正连上通信开销实验的前提
- **按能力委派**：Lead 按任务的 family 匹配队友的技能标签派活，并记录全过程
- **双层隔离**：① 工作区路径守卫；② macOS / Windows 统一使用 Docker Linux 容器，只挂载指定工作区，默认无网络、只读根文件系统，并限制 CPU/内存/PID。每个 agent 的工作区复用独立容器；超时销毁对应容器，下次调用重建。消息和共享记忆留在宿主机。见 [容器边界与接口](docs/docker-runtime.md)。
- **完整工具集（作业 2.3 四类）**：联网检索 `web_search`、文件增删改查、**执行代码** `run_command` / `run_python`、**版本控制** `git`
- **Human-in-the-Loop**：agent 遇到歧义主动暂停提问；不可逆动作（如 `git push`）需要人类批准；每次问答写入审计日志
- **三层记忆**：`episodes.jsonl`（情景）→ 蒸馏 → `lessons.jsonl`（语义）+ `skills/*.md`（程序性），全部纯文本
- **进化机制**：TF-IDF 检索 → 注入 prompt → 用后回写成功/失败 → 定期蒸馏 → 低效经验按权重淘汰
- **评测 harness**：自动统计完成率、耗时、工具调用数、重试次数、提问次数、**记忆召回条目数与覆盖率**，并输出报告；支持"开/关记忆"消融对照，以及重复轮次、按任务族过滤、按住群聊通道、切换执行边界等实验控制
- **dsh 插件**（`integrations/dsh-plugin/`）：把进化记忆接进 DeepSeek Harness —— 团队在 dsh 自己的界面里讨论，**经验跨会话积累**。一条命令安装，见 [插件说明](integrations/dsh-plugin/README.md)

### 两个前端入口

1. **课程演示工作台（`ui/`）**：微信式三栏界面，左边是群聊与私信，中间是会话，
   右边是成员 / 任务板 / 共享资产 / 进化轨迹。它直接连同一份 `Scenario`，不是静态原型：
   发起目标会真的拆解、执行、验收；通过验收的流程会由 Curator 晋升为共享 Skill。
2. **dsh 插件（`integrations/dsh-plugin/`）**：团队讨论发生在 DeepSeek Harness 自己的界面里，
   本项目的记忆跨会话补进去。两条入口共用同一套核心与文本记忆。

微信式工作台只依赖标准库，默认使用确定性 demo 模型（无需 API key）：

```bash
python ui/server.py --port 8765
# 打开 http://127.0.0.1:8765/
```

需要真实模型时加 `--real`（读取本地 `hkgai.local.json`，该文件已被 `.gitignore` 排除；
从 `hkgai.local.example.json` 复制后再填自己的 key）。真实模式会向同一群聊写入计划、
任务状态与 HITL 问题。

资产库里的共享技能/教训可以人工标记“有效 / 无效”；每次判断都会更新权重，连续失败会
把经验退役，而不是让一条坏经验永久留在 prompt 里。

右侧成员面板里的“查看上下文预览”会按角色展示：系统给了它什么任务、召回了哪些
共享资产、群聊窗口最多保留多少字符。Worker 的窗口显著小于固定专家，便于答辩时
说明“空白 Worker 不是把整个项目史一起继承”。

晋升的 Skill 不是一句抽象总结：它会记录这次实际成功的工具调用序列、第一份输出的样例和
来源 episode，便于另一个角色判断“这条经验到底怎么做过、证据在哪”。

## 与 dsh 集成

dsh 里已经有一套多智能体团队（Lead + teammate + 持久邮箱 + 共享任务板 + 前端 UI，随桌面应用
装在本机）。它明确写着不支持"每个 teammate 独立工作目录"，也**没有跨会话记忆**——后者正是这
个插件补的：

```bash
# 演示/脚本化的 profile（dsh 团队 + 本项目记忆，幂等）
python integrations/dsh-plugin/make_demo_profile.py
dsh --profile demo "Spawn a teammate named 'scribe' and ask it to call agentevo_stats."

# 桌面应用：插件已装进 desktop profile，下次打开应用即生效


装完之后 dsh 里的模型会拿到四个工具（`agentevo_recall` / `record` / `distill` / `stats`），
并且**在会话开头自动收到与当前任务相关的历史经验**。已验证：模型能逐字引用注入的内容，也能召回
另一个 agent 学到的经验。设计与踩过的坑见 [插件说明](integrations/dsh-plugin/README.md)。

另一条入口是 **MCP server**（同一份记忆，给任何 MCP 宿主用）：

```bash
python integrations/dsh/make_patch.py --out /tmp/agentevo-dsh.yml
dsh headless --patch /tmp/agentevo-dsh.yml "列出 mcp__agentevo__ 下的工具"
```

dsh 会把五个工具暴露成 `mcp__agentevo__memory_retrieve` 等。两条路**共用 `~/.agentevo` 这一份存储**：从哪个门进来，记忆都是同一份。MCP 侧的证据见 [集成说明](integrations/dsh/README.md)。

## 现在**不**能做到的（明确边界）

- **插件接的是 dsh 的工具层与系统提示词，没有替换 dsh 的 agent loop**。团队编排仍然用 dsh 自带的 agent-team，本项目补的是记忆与进化；要替换循环得改 dsh 自己的 agent 组件，那不是这个插件要做的事
- **运行代码需要 Docker**：默认沙箱为 `docker`，旧 `auto` / `guarded` 配置也统一指向 Docker，不再退回宿主机执行。macOS 和 Windows 均需运行 Docker Linux 引擎，并先构建沙箱镜像。旧评测报告中的 Seatbelt 性能数据不代表当前 Docker 实现。
- **"学习效果"只在受控条件下被证实了一部分**。干净可归因的结果只有一条：`team_convention` 家族里，两个"学生"任务关记忆 **0/4 通过**、开记忆 **4/4 通过**。至于"记忆让真实模型整体变强"——**未被证实**，因为步数预算给够之后两臂都是 100%，这套任务集测不出来
- 容器后端已实现，但**默认不用它**（每条命令起一个容器太慢）；默认是 macOS 的 `sandbox-exec` 路径黑名单，在 Linux 上会退回没有边界的 `subprocess`
- **默认顺序执行；`parallel` 是实验变量，不是速度开关**。`Orchestrator.run_specs(parallel=N)` 已实现并测过（4 个任务、模型每次 sleep 0.08s：0.64s → 0.32s，且断言参与线程数 ≥ 2）。但并行会改变蒸馏发生的时机：默认实验设置下 40 个任务里有 1 个结果不同，而且并行重复跑不能复现自己。所以默认是 0，harness 不传它；任务板的并发保护另测过（8 线程 / 6 进程同时抢一个任务，都恰好 1 个赢家）
- 跨工作区的产物**只汇总不合并**：`--handover` 会从每个任务结束时保存的不可变快照中按任务收集成功产出并生成清单，但两个 agent 改了同一份文档的两个副本时，它不会自动合并——谁覆盖谁是个语义问题，文件操作回答不了
- 变异测试是**手写的 52 个变异**（`python harness/mutate.py`，现为 52/52 killed），覆盖的是我想得到的行为，不等于测试没有盲区。**而且它自己曾经长期失效**：脚本只复制 `src/` 和 `tests/`，套件却还依赖 `harness/` 和 `ui/`，副本在收集阶段就报错，于是每个变异都被记成 killed。现在脚本先跑一遍未变异的基线，不绿就拒绝执行——从 `test_calibrate.py` 加入的那轮起、到修好之前，所有"全部 killed"都不可信
- 独立 agent 审查只**部分**完成（3 个审查 agent 里只有 1 个收到任务简报）。它查出的 6 条已逐条处置；第二轮人工复查又发现 4 条（真实搜索后端其实是坏的、跨进程新建 id 会撞、审批在配额用完后会放行、一个死参数），也一并修了——见 [独立审查报告](docs/独立审查报告.md)

## 快速开始

```bash
conda activate agentevo     # Python 3.12 + pytest + hypothesis + httpx

# 可选但推荐：让 `python -m agentevo.…` 直接可用。
# 不装也能跑，但下面每一条都要写成 `PYTHONPATH=src python -m agentevo.…`，
# 因为 `src/` 布局下解释器默认找不到这个包（pytest 有 conftest 兜着，命令行没有）。
pip install -e .

# 执行代码前：启动 Docker Desktop（Linux 容器），构建统一运行镜像
docker build -t agentevo-sandbox:latest sandbox

# 1. 先看这台机器实际具备哪些能力
python harness/diagnostics.py

# 2. 跑一遍演示，看完整故事（离线、确定性）
python demo/run_demo.py

# 2b. 微信式本地工作台（群聊/私信/任务/资产/进化；默认 demo 模型）
python ui/server.py --port 8765

# 2c. 想用 dsh 自己的前端，装插件（见 integrations/dsh-plugin/README.md）

# 3. 跑完整测试套件（728 个用例；容器相关用例视环境跳过）
python -m pytest tests/ -p no:cacheprovider

# 4. 跑完整开发集评测并生成 mock/plumbing 报告（真实性能看第 7 步）
python harness/run_eval.py --out docs/report.md

# 5. 跑消融对照（记忆开/关，mock 管道验证）
python harness/run_eval.py --ablation --out docs/report.md

# 6. 用容器沙箱重跑一遍（真实隔离边界）
python harness/run_eval.py --ablation --sandbox docker --out docs/report-docker.md

# 6b. 验证测试套件自身有没有用（先跑 CI 同款子集；完整 52 个约 20–30 分钟）
python harness/mutate.py -k journal --out /tmp/mutation-journal.md
# 完整报告：python harness/mutate.py --out docs/mutation-report.md

# 6c. 看看哪些任务真的有区分度（只读日志，不花钱、不联网）
python harness/calibrate.py --out docs/calibration.md

# 6d. 跑"难度仪器"那一组（9 个故意做难的任务，默认不参与评测）
python harness/run_eval.py --backend deepseek --dev-set hard --max-steps 20 \
  --repeats 3 --out docs/report-real-hard.md

# 6e. 把产出物汇总到一个目录（含 manifest，按 task id 分命名空间）
python harness/run_eval.py --limit 12 --handover /tmp/handover --out docs/report.md

# 6f. 量一下群聊开销怎么随团队规模变化（纯离线，秒级）
python harness/scaling.py --out docs/scaling.md

# 6g. 体检与运维（第 7 步之前先确认存储是好的）
PYTHONPATH=src python -m agentevo.health --root ~/.agentevo      # 0 健康 / 2 数据坏 / 3 配置错
PYTHONPATH=src python -m agentevo.health --root ~/.agentevo --prometheus   # 给监控抓的格式
PYTHONPATH=src python -m agentevo.doctor --root ~/.agentevo --migrate      # 把旧格式日志升到 v2

# 6h. 验证浏览器插件真的能装载（含残缺宿主的两条降级路径）
node integrations/dsh-plugin/test/activate.mjs        # 20/20

# 7. 用真实 DeepSeek 模型跑一遍（需要 API key，约 15 分钟）
export DEEPSEEK_API_KEY=...     # 从不写入仓库
python harness/run_eval.py --backend deepseek --ablation --out docs/report-real.md

# 8. 唯一一条可以放心归因的实验：容器沙箱 + 群聊不注入 + 步数给够（约 15 分钟）
python harness/run_eval.py --backend deepseek --sandbox docker --ablation \
  --families team_convention --no-room --max-steps 20 --repeats 2 \
  --out docs/report-real-docker-noroom.md
```

## 实验结果：七轮真实模型消融，以及每一轮暴露出的失真（第 4 轮含一次重跑）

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

这七轮顺带查出**两个真实缺陷**（详见 [技术报告](docs/技术报告.md) 第 18 节后半段）：

1. **群聊是一条未受控的跨 agent 传输通道。** agent 会把结论广播到群里，而群聊记录被注入每个人的提示词——所以那个我以为"隔离"的任务族，其实没有隔离。已加 `--no-room` 开关和两条对称测试。
2. **`run_command` 完全没有文件系统边界。** 见上面"做不到"第一条。已加测试钉住，结论性实验改用容器。

**诚实的一句话**：这个项目能证明的是"**机制是通的，且在受控条件下能把一个约定从教师传到学生**"；**还没有**证明"记忆让真实模型整体变强"。要证明后者，需要一套按真实模型校准过难度、且答案无法从工作区或源码推断的任务集——那是下一步。

## 目录结构

```
src/agentevo/       核心库
  workspace.py        每 agent 独立工作区 + 路径守卫
  sandbox.py          执行沙箱（子进程 / seatbelt / Docker 容器）
  tools.py            工具注册表 + 12 个工具
  team.py             名册 / 持久邮箱 / 任务板
  room.py             群聊拓扑（共享转录）
  memory.py           三层记忆 + 检索 + 淘汰规则
  evolution.py        蒸馏与经验合并
  bridge.py           给 dsh 插件用的 JSON 桥（复用同一份记忆）
  handover.py         把各工作区的产出汇总成一个交付目录 + 清单
  agent.py            单 agent 执行循环
  orchestrator.py     Lead：拆解、委派、汇总
  hitl.py             人类通道 + 审批策略
  scenario.py         把以上模块装配成可运行系统
  metrics.py          指标记录与聚合
  report.py           Markdown 报告生成
  schema.py           日志格式版本与迁移
  config.py           环境变量集中读取与校验
  log.py              结构化日志（默认不写）
  trace.py            可嵌套的耗时 span
  export.py           Prometheus 文本 + health 文档
  health.py           给 supervisor 调的体检入口
  mock.py             确定性的模型替身
  llm.py              LLM 接口（Scripted / Rule / DeepSeek）
  tasks.py            任务集、判定标准、外部任务集读取
harness/            评测入口 + 能力诊断 + 变异测试 + 校准 + scaling
demo/               端到端演示
deploy/             launchd / systemd 单元与运维说明
integrations/       dsh 插件（含 Node 侧的激活测试）
tests/              测试套件（728 个用例）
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
- [**课程提交总览**](SUBMISSION.md) — 四个交付物、主报告、演示与 P0 检查清单
- [方案书](docs/方案书.md) — 目标、里程碑、分工
- [自进化机制设计](docs/自进化机制设计.md) — 记忆 schema 与进化算法
- [系统架构文档](docs/architecture.md) — 交付物 2
- [**真实模型评测报告**](docs/report-real-guarded-noroom.md) — 交付物 3 的主报告（`docs/report.md` 是 mock 管道验证，不是最终性能报告）
- [外部基准 pilot](docs/实验记录-外部基准.md) — 2WikiMultiHopQA / MuSiQue / GSM8K 各 8 题，验证 `--tasks` 外部任务入口
- [**审查说明书**](docs/审查说明书.md) — 给非工程背景读者的逐步验证指南
