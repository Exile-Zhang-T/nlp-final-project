# agentevo — 多智能体协作与经验管理

NLP 期末项目（MAIE5221 / ARIN5202）。当前主流程是：**自然语言目标 → Lead 规划任务图 → 人类确认团队变更 → 成员并行执行 → 登记成果 → Lead 验收与有限重规划 → 汇总交付**。

智能体负责理解、创作与判断；框架负责可靠执行、通信、存储和状态管理。项目提供 Python API、命令行入口，以及一个消费同一套目标/成果协议的微信式本地工作台（`ui/`）。

## 当前能力

- **自然语言规划**：Lead 接入模型，提出子目标、依赖、分工、交付内容和完成条件；框架生成稳定任务编号，校验任务图和成员引用。
- **并行协作**：按依赖调度不同成员，同一成员同时只执行一个任务。默认 researcher、engineer、writer；能力标签、程序性技能和记忆影响分工与执行。
- **动态建队**：支持补充技能与新增成员，应用团队变更前请求人类确认；没有可用的人类通道时不会自动批准。
- **反馈闭环**：Lead 根据执行和验收反馈决定是否调整计划；等待期间不持续调用模型，重规划次数有上限。
- **框架托管成果**：成员调用 `submit_artifact` 登记成果；框架保存快照、版本与来源，按任务图提供已验收的上游成果，并生成交付目录和清单。
- **两层通信**：群聊和私聊保留消息历史；短文本内联，长文本保存为不可变附件，按需分段读取。验收上下文另行组织和去重，历史事件不会被删除。
- **结构化接口**：HKGAI 使用原生工具调用；独立 JSON Schema 校验字段和类型。结构合法不代表任务完成，业务验收另行进行。
- **跨平台执行**：macOS、Windows 统一使用 Docker Linux 容器，每个工作区复用独立容器；消息、记忆和登记成果由宿主机管理。
- **可追踪日志**：保存计划版本、执行事件、模型请求/回复、工具结果和异常；长日志字段以附件保存。经验观察接口为后续改进研究留出扩展位置。

完整职责与数据流见 [顶层设计](docs/top-level-design.md)，执行协议细节见 [自然语言任务](docs/natural-language-goals.md)。

## 微信式工作台

`ui/` 是这条目标流程的演示与观察层，不是另一套后端：群聊、私信、成员、任务、文件和资产都由同一个 `Scenario` 产出。页面会订阅 `run_goal(on_event=...)`，并把 `submit_artifact` 登记的成果显示为带语义标题的文件卡片。

```bash
python ui/server.py --port 8765
# 打开 http://127.0.0.1:8765/
```

默认是确定性 demo 模型，不需要 API key；目标执行仍需要 Docker。要使用新版后端的 HKGAI 原生工具调用和真实成果登记，加 `--real`。

成员面板区分固定角色和任务级 Worker。固定角色有更宽的上下文窗口；Worker 只接收任务、必要输入、少量共享资产和短群聊窗口。“查看上下文预览”会展示角色策略、最近任务、召回资产和实际群聊窗口大小。通过执行与验收的 Skill 会写入共享资产，后续固定角色和 Worker 都可检索；资产卡片可以人工标记有效/无效，负面反馈累计后会退役。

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
python harness/run_goal.py --goal "实现一个仅用 Python 标准库的文本词频统计工具，提供测试和中文使用说明。先分析需求，再编写与验证，最后汇总成果。" --parallel 3 --max-steps 20
```

复杂任务建议写入 UTF-8 文件；输入附件目前为文本文件：

```bash
python harness/run_goal.py --goal-file tasks/my-goal.txt --input demo/input.txt --parallel 3 --max-steps 20 --max-replans 2
```

上述第二条命令的文件需自行准备。终端会显示规划、分配、执行和验收事件；需要人类确认时会暂停等待输入。非交互运行无法自动批准团队变更。需要完整聊天式体验时使用上面的 `ui/server.py`。

每次运行创建独立目录，默认位于 `.eval-work/goals/<时间-随机编号>/`。终端末尾的 `Evidence` 指向该次目标的证据目录：

| 位置 | 内容 |
| --- | --- |
| `metrics/goals/<目标编号>/` | 计划、任务结果、事件及最终结果 |
| 该目录的 `registry/` | 登记历史与成果快照 |
| 该目录的 `delivery/<任务编号>/` | 已通过子任务验收的交付文件 |
| 该目录的 `delivery/manifest.json` | 框架生成的总清单 |
| 该目录的 `experience.jsonl` | 任务经验观察事件 |
| `diagnostics/<诊断编号>/` | 模型调用、工具执行和异常日志及附件 |

存在交付文件不等于整个目标成功，应以 `result.json` 的最终状态为准。命令退出码：`0` 成功、`1` 失败、`2` 需要处理或无法开始。

## 代码结构

```text
src/agentevo/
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
  supervisor.py     固定角色、Worker 与共享 Skill 晋升/反馈
ui/                 微信式本地工作台（前端 + 标准库 HTTP 适配层）
harness/             真实目标入口、评测与诊断脚本
sandbox/             执行容器镜像
integrations/        dsh 记忆插件与 MCP 集成
tests/              自动化回归测试
docs/               设计、实验报告与历史记录
```

`orchestrator.py` 和 `harness/run_eval.py` 仍提供基于任务族的评测路径；不要把其能力标签路由与 `run_goal.py` 的模型规划混为一谈。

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
