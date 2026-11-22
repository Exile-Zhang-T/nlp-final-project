# agentevo — 多智能体协作与经验管理

NLP 期末项目（MAIE5221 / ARIN5202）。当前主流程是：**自然语言目标 → Lead 规划任务图 → 人类确认团队变更 → 成员并行执行 → 登记成果 → Lead 验收与有限重规划 → 汇总交付**。

智能体负责理解、创作与判断；框架负责可靠执行、通信、存储和状态管理。项目提供多群服务接口和本地网页工作台，支持群聊、群内 @、私信与个人工作记忆。

## 当前能力

- **自然语言规划**：Lead 接入模型，提出子目标、依赖、分工、交付内容和完成条件；框架生成稳定任务编号，校验任务图和成员引用。
- **按任务动态预算**：Lead 可为单个任务设置 `max_steps` 和 `context`（群聊字符、记忆 top-k），框架限制在安全上限内；简单审阅可以收紧，实现/端到端验证可以放宽，未指定时使用场景默认。
- **审阅预算独立**：验收证据默认 160k 字符，可通过 `review_context_chars` 调整，避免 Agent 步数足够时仍被审阅证据预算卡住。
- **并行协作**：不同任务群可并发，同一个长期身份可参加多个群；群内按依赖调度，每位成员在该群同时只执行一个子任务。
- **动态建队**：支持补充技能与新增成员，应用团队变更前请求人类确认；没有可用的人类通道时不会自动批准。
- **反馈闭环**：Lead 根据执行和验收反馈决定是否调整计划；等待期间不持续调用模型，重规划次数有上限。
- **框架托管成果**：成员调用 `submit_artifact` 登记成果；框架保存快照、版本与来源，按任务图提供已验收的上游成果，并生成交付目录和清单。
- **两层通信**：群聊和私聊保留消息历史；短文本内联，长文本保存为不可变附件，按需分段读取。验收上下文另行组织和去重，历史事件不会被删除。
- **结构化接口**：HKGAI 使用原生工具调用；独立 JSON Schema 校验字段和类型。结构合法不代表任务完成，业务验收另行进行。
- **跨平台执行**：macOS、Windows 统一使用 Docker Linux 容器，每个工作区复用独立容器；消息、记忆和登记成果由宿主机管理。
- **可追踪日志**：保存计划版本、执行事件、模型请求/回复、工具结果和异常；长日志字段以附件保存。经验观察接口为后续改进研究留出扩展位置。

完整职责与数据流见 [顶层设计](docs/top-level-design.md)，执行协议细节见 [自然语言任务](docs/natural-language-goals.md)。

## 共享 Capability Skill 库

`skills/` 是团队共享的 canonical registry。一个 Capability 只有一个目录：

```text
skills/<domain>/<capability>/
  SKILL.md
  manifest.json
  evals/cases.json
  variants/
```

具体任务生成的 Project Playbook 继续留在本地群组记忆中，不会自动进入
`skills/`。模型或工具差异放进 `variants/`，不能拆成多个重复的全局 Skill。

工作台在服务启动、新任务同步窗口和用户点击“同步 Skill”时读取
`origin/main` 的不可变 Git tree，并原子更新本地 last-known-good 缓存。新任务
开始时会固定 registry commit；运行中的任务不会热切换 Skill。Git 或校验失败时
继续使用上次成功快照；没有快照时明确以“无 canonical Skill”状态运行。

```bash
# 校验仓库中的 Skill
PYTHONPATH=src /opt/homebrew/anaconda3/envs/agentevo/bin/python \
  harness/skills_admin.py validate --root .

# 手动同步工作台缓存
PYTHONPATH=src /opt/homebrew/anaconda3/envs/agentevo/bin/python \
  harness/skills_sync.py sync --repo . --cache .agentevo/skill-library

# 查看相似 Capability
PYTHONPATH=src /opt/homebrew/anaconda3/envs/agentevo/bin/python \
  harness/skills_admin.py find-duplicates --root .
```

合并通过 PR 完成。候选合并版必须覆盖原 Skill 的评估案例，并声明至少一项有证据
的改进，由组员审阅后才能进入 `main`。运行反馈写入本地
`skill-library/feedback.jsonl`，不会修改 canonical 文件。

## 微信式工作台

官方工作台仍由 `harness/run_groups.py` 启动，但 `src/agentevo/workbench.html` 已改成微信式协作界面：
左侧是任务群和私信，右侧是聊天、群文件、待确认、任务动态、共享资产和上下文。它使用
`GroupService` 的持久身份、多群并发、审批和断线恢复，不另起一套 Scenario 服务。

```bash
python harness/run_groups.py --root .agentevo --concurrent-groups 4 --port 8765
# 打开 http://127.0.0.1:8765/
```

没有 API key 时可用 `--demo` 启动确定性模型，仍然走完整的群服务、任务调度和成果登记协议。

每个群自动带一个任务级空白 Worker；Lead 和固定角色有独立的上下文策略，Worker 默认只拿
短群聊窗口、必要输入和少量共享资产。通过执行与验收的 Skill/Lesson 会进入群资产库，后续
固定角色和 Worker 都能检索；资产卡片可以标记有效/无效，累计失败后退役。右侧“上下文”
展示长期身份、个人工作记录和当前群共享资产。

## 快速开始

需要 Python 3.11+、已启动的 Docker Linux 引擎（Windows/macOS 可使用 Docker Desktop）。在仓库根目录运行：

```powershell
# Windows PowerShell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,real]"
docker build -t agentevo-sandbox:latest sandbox
```

```bash
# macOS
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev,real]'
docker build -t agentevo-sandbox:latest sandbox
```

自然语言入口使用 HKGAI，默认模型为 `t2_hkgai-v3_fp8_1m_e7`，地址为 `https://api1.hkgai.net/v1`。凭据可从项目的 `hkgai.local.json` 读取，也可用 `HKGAI_API_KEY` 覆盖；模型和地址分别可通过 `HKGAI_MODEL`、`HKGAI_BASE_URL` 设置。文档不重复展示密钥。

```bash
python harness/run_groups.py
```

浏览器打开 `http://127.0.0.1:8765/`。点击“创建任务群”，填写目标，选择成员或让 Lead 选择；可以先上传输入文件，再点击“开始任务”。多个群可以同时工作。旧 `harness/run_goal.py` 已移除。

```bash
python harness/run_groups.py --root .agentevo --concurrent-groups 4 --port 8765
```

群内直接发言由 Lead 回应；群内 @指定成员回应但仍全群可见；点击侧栏成员进入独立私信。私信可以查询该成员在不同群中的工作履历。成员新增和能力变更在群的“待确认”页处理，普通聊天不能代替审批。

新数据按 `.agentevo/groups/<群ID>/` 组织。群文件页包含输入、日志、中间成果和最终项目；以下路径均位于对应群目录内：

| 位置 | 内容 |
| --- | --- |
| `metrics/goals/<目标编号>/` | 计划、任务结果、事件及最终结果 |
| 该目录的 `registry/` | 登记历史与成果快照 |
| 该目录的 `delivery/<任务编号>/` | 已通过子任务验收的交付文件 |
| 该目录的 `delivery/manifest.json` | 框架生成的总清单 |
| 该目录的 `experience.jsonl` | 任务经验观察事件 |
| `diagnostics/<诊断编号>/` | 模型调用、工具执行和异常日志及附件 |

存在交付文件不等于整个目标成功，应以群状态和 `result.json` 为准。临时 API 断线自动等待并重连，不重跑已完成工具；程序进程崩溃后的自动工作流重放尚未实现，旧运行会标记 interrupted。

## 代码结构

```text
src/agentevo/
  groups.py         长期身份、个人履历、多群服务、私信和群文件
  recovery.py       API 断线等待与续接
  web.py / workbench.html 本地网页接口与工作台
  scenario.py       场景组装、默认成员与资源生命周期
  goals.py          自然语言规划、DAG 调度、反馈、验收
  agent.py          单个成员的模型与工具循环
  capabilities.py   技能补充、动态建队、人类审批
  artifacts.py      成果登记、快照、来源与交付
  room.py / team.py 群聊、邮箱、成员与任务板
  attachments.py    长消息附件、上下文组织与分段读取
  llm.py / native.py 模型连接与原生工具调用
  protocol.py       独立结构与类型校验
  tools.py          工具注册和执行接口
  sandbox.py        Docker 执行边界与容器复用
  memory.py / evolution.py 记忆检索、反馈与蒸馏
  diagnostics.py    诊断日志
  experience.py     经验观察扩展接口
harness/             真实目标入口、评测与诊断脚本
sandbox/             执行容器镜像
integrations/        dsh 记忆插件与 MCP 集成
tests/              自动化回归测试
docs/               设计、实验报告与历史记录
```

`orchestrator.py` 和 `harness/run_eval.py` 仍提供基于任务族的评测路径；不要把其能力标签路由与多群服务中的模型规划混为一谈。

## 验证与实验

```bash
# 当前改动的主要回归
python -m pytest tests/test_artifacts.py tests/test_attachments.py tests/test_goals.py tests/test_capabilities.py tests/test_agent.py tests/test_room.py tests/test_team.py tests/test_diagnostics.py tests/test_protocol.py
# 完整测试（部分测试受本机 Docker/环境影响）
python -m pytest tests/
# 离线评测与记忆消融
python harness/run_eval.py --ablation --out docs/report.md
```

2026-11-07 的本地真实 HKGAI + Docker 动态建队演示完成了 6 个子任务：人类批准新增 QA 成员、研究与开发并行、测试、报告和最终验收。运行标识 `20261107-010512-42738786`，目标标识 `ba525ea393954ff0ab1283a1942db7ea`。该记录位于本地 `.eval-work`，不随 clone 分发；它证明该次端到端流程跑通，不代表所有任务都会成功。

历史实验及归因限制见 [技术报告](docs/技术报告.md)、[校准报告](docs/calibration.md)；这些旧实验不等同于当前版本的性能基准。课程交付材料见 [SUBMISSION.md](SUBMISSION.md)，其中历史描述应结合当前设计阅读。

## 与 DeepSeek Harness 的关系及边界

[记忆插件](integrations/dsh-plugin/README.md) 和 [MCP 集成](integrations/dsh/README.md) 用于向外部宿主提供记忆能力。它们不等于把本项目的任务图、动态建队、成果登记和验收流程接入 dsh 界面；主流程可独立运行。

目前成果登记主要处理 UTF-8 文本，文件名冲突需显式解决，不自动合并不同成员修改的文件。模型仍可能规划冗余任务或作出错误判断；Schema 只保证结构。长证据的模型辅助分段审阅也不是形式化证明。当前有记忆检索与蒸馏机制，但没有证明模型整体能力持续提升；`ExperienceSink` 仅用于观察，尚未实现自动 Recursive Self-Improvement。


## 最终项目组装与集成验证

当前自然语言托管流程在子任务完成后，由 Lead 通过结构化 `assemble_project` 操作提交已登记成果 ID、项目相对路径映射、集成检查命令和运行说明。框架解析并校验该操作，按映射组装独立候选目录；不直接扫描或复制成员工作区的所有文件。历史显式输出评测路径保持兼容。

检查在独立 Docker 环境中从候选项目根目录执行，默认无网络。包含代码的交付必须提供检查；Lead 的最终审阅还需确认依赖文件完整、检查覆盖跨模块调用及真实端到端场景。零退出码本身不能证明检查充分。检查不得修改正式源文件，测试缓存不纳入交付。失败结果进入有限重规划反馈，不发布正式项目。

集成检查及最终验收通过后，框架在目标证据目录下发布 `output/project/`，并写入 `output/manifest.json` 和 `output/RUN.md`。群聊收到 `@human` 的交付位置通知，事件类型为 `project_delivered`。`delivery/` 仍保留按任务组织的审计成果，`integration/` 保存候选目录与检查记录。当前的 @human 是持久群聊文本及事件提及字段，不是操作系统弹窗。

集成检查证明所覆盖的组合行为，不能保证任意输入、任意机器或未覆盖依赖均能工作。运行镜像未包含的依赖需要明确准备，不能将执行环境缺失误报为交付成功。


## 多群并发入口

`GroupService` 区分长期身份、个人工作记忆和群内执行上下文。同一个 engineer 记得自己参与过 A、B，但不会把两群的指令和代码混在一起。网页工作台是当前交互入口；服务接口、数据边界及恢复范围见 [多群架构](docs/multi-group-design.md)。
