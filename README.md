# agentevo · 多智能体协作与经验管理

MAIE5221 / ARIN5202 自然语言处理期末项目。用户给出目标，Lead 理解需求、分工并审阅成果。研究员、工程师和作者在各自的工作区完成任务。程序负责维持任务依赖、保留证据、组织交付。用户可以同时打开多个任务群，询问同一位成员在不同群分别完成了什么。

## 启动工作台

在仓库根目录使用 Python 3.11 或更高版本，并启动 Docker 的 Linux 引擎。首次运行时创建虚拟环境。Windows PowerShell 用 `.\.venv\Scripts\Activate.ps1` 激活，macOS/Linux 用 `source .venv/bin/activate`。

```shell
python -m venv .venv
# 激活环境后执行以下三行
python -m pip install -e ".[dev,real]"
docker build -t agentevo-sandbox:latest sandbox
python harness/run_groups.py
```

终端打印实际地址并打开本机网页。默认自动分配端口，`--root` 可指定数据目录，`--concurrent-groups` 默认是 4。工作台默认使用 DeepSeek `deepseek-flash`：Lead 开启最高档 thinking（`reasoning_effort=max`），Worker 显式关闭 thinking；`--backend hkgai` 可切回课程网关，`--demo` 使用确定性模型。DeepSeek Search/Fetch 在宿主执行，Docker 保持无网络；连续低信息工具调用会触发 no-progress 停止。主机负责模型调用，成员命令在各自工作区对应的 Linux 容器里运行。[模型配置](docs/deepseek-api.md) · [容器边界与超时](docs/docker-runtime.md)

默认每个 Goal 共享 **200 个 Worker model steps**。普通任务从 60 步开始，
复杂实现或验证任务最多可声明 80 步；任务验收通过后立即结束，未使用步数退回
Goal 预算池，供后续依赖或修复任务使用。200 是安全上限，不是每个 Agent 都拥有
200 步；30 分钟级的任务 deadline、no-progress 停止和工具级搜索/Fetch 上限仍然
生效。

### 在页面演示 Mid_Test

下面的命令会读取 Canvas 场景中的真实角色 prompt，创建对应群，并把指定任务预填到群里。启动后在工作台左侧点选 `Mid_Test 1 · Task 1`，检查四位成员，再点“开始任务”。

```shell
python harness/run_groups.py \
  --mid-test-scenario 1 \
  --mid-test-task 1 \
  --root .agentevo/showcase-mid-s1
```

`--mid-test-scenario` 可取 1、2、3，分别对应软件开发、新闻编辑部和证券基金团队。`--mid-test-task` 可取 1 或 2。任务运行时可查看“任务动态”“群文件”“待确认”“共享资产”和“上下文”页。没有 API 或需要提前彩排时加 `--demo`。

页面群当前只能安全启动一次，因此它适合课堂展示一个任务。Canvas 要求 Task 1 和 Task 2 在同一个团队及其上下文中连续执行，完整测评应使用：

```shell
python harness/run_mid_test.py \
  --only 1 \
  --work-dir .eval-work/ui-mid-s1 \
  --parallel 1
```

结果摘要位于 `.eval-work/ui-mid-s1/summary.json`，每道任务的计划、审阅、项目文件和交付物位于各自的 `metrics/goals/<run-id>/`。

`--max-steps` 现在表示整个 Goal 的共享预算，而不是每个任务各自的上限。
`--test-root` 可以直接指向解压目录、单个 package 目录或 Canvas ZIP；例如：

```shell
python harness/run_mid_test.py \
  --test-root /path/to/package8 \
  --work-dir .eval-work/package8 \
  --max-steps 200 \
  --parallel 1
```

## 共享 Capability Skill 库

`skills/` 保存经过审阅、可跨任务复用的 Capability Skill。为 DeepSeek 运行时
默认不自动同步或注入 Skill；需要对照实验时显式传入 `--skills`。每个 Skill 由
`manifest.json`、`SKILL.md`、评估案例和可选 variants 组成。工作台从
`origin/main` 的不可变 Git tree 同步 last-known-good 快照；每个新任务固定
一个 commit，运行中不会热切换。

Worker 按 task family、工具、模型和 TF-IDF 相关性生成 Skill 短名单。若最高分
与次高分差距过大，低相关 Skill 会被过滤，避免 `write`、`report` 等通用词把
无关流程注入 prompt。选中的 Skill 只提供经验指导，不能授予工具权限或覆盖系统
安全规则。

```shell
python harness/skills_admin.py validate --root .
python harness/skills_admin.py find-duplicates --root .
python harness/skills_sync.py sync --repo . --cache .agentevo/skill-library
```

重复 Skill 的合并只能生成 draft：必须保留所有来源评估案例，声明至少一项带证据
的改进，并由组员审阅后才能进入 `main`。

## 从一句话到可运行的交付

1. **建群。** 群名可选，Lead 自动加入。手选 writer 和 researcher 就带这两位；留空默认加入 engineer、writer、researcher。自动群名显示成员和包含用户的人数。
2. **发送任务。** 例如“做一个仅用 Python 标准库的词频统计工具，提供测试和中文说明”。直接发或 @Lead 都可以；也可直接发送一份 UTF-8 任务附件。Lead 区分任务和普通讨论。页面出现目标后点“开始任务”。
3. **协作。** Lead 提出子目标、负责人、依赖和验收条件。框架验证任务图，按依赖并行调度。缺少工程能力时，Lead 可在规划或重规划阶段邀请好友 engineer。邀请复用已有身份；创建新身份或补充技能需要在“待确认”页明确答复。
4. **查看进展。** 群聊和“任务动态”显示分工、反馈和计划变更。群内 @ 对全群可见，只有被提及者回应。私信只在用户和该成员之间可见。运行中还可以发送参考附件，接收者按需读取原文。[通信与个人履历](docs/multi-group-design.md)
5. **领取成果。** 成员声明要交付的成果，框架登记快照与来源。Lead 给出最终项目的路径映射和集成检查；框架组装项目、执行检查并结合最终审阅判定状态。成功后群内出现给人类的交付通知。

默认数据目录为 `.agentevo/`。在群文件里查看日志、输入和交付，或进入 `groups/<群ID>/metrics/goals/<运行ID>/`。其中 `delivery/` 保存子任务验收成果，`output/project/` 是成功发布的最终项目，`output/RUN.md` 和 `output/manifest.json` 分别是运行说明和来源清单。Linux 容器中的集成检查只覆盖实际执行的路径，交付代码在 Windows 原生环境中的兼容性需另行验证。

新版工作台的“日志”页集中查看聊天和附件处理诊断；单个群的执行证据仍可在群文件页查看。[日志位置对照](docs/索引.md)

## 三条代码路径

| 要了解的行为 | 入口与实现 |
| --- | --- |
| 人类建群、聊天、审批和查看文件 | `harness/run_groups.py` → `web.py` / `workbench.html` → `groups.py`；SQLite 保存群、身份、消息和工作履历 |
| 群内规划、交接、复核与交付 | `scenario.py` 组装群执行环境；`goals.py` 调度；`capabilities.py` 管理团队变更；`agent.py` 执行工具；`artifacts.py` 和 `project.py` 登记和组装成果 |
| 研究与对照实验 | `harness/run_eval.py` 支持预定义任务族与消融；`harness/run_mid_test.py` 驱动指定场景；`integrations/` 提供面向 dsh 的可选记忆插件和 MCP 接口 |

核心模块位于 `src/agentevo/`。临时断连时重试尚未完成的模型请求；已执行工具和已登记成果继续保留。主服务进程退出后的恢复边界、角色经验如何使用，以及哪些结论需要实验证据，见[顶层设计与迭代记录](docs/top-level-design.md)。

## 验证与阅读

```shell
python -m pytest tests/test_group_web.py tests/test_groups.py tests/test_group_interaction.py tests/test_chat_files.py tests/test_capabilities.py tests/test_goals.py
```

工作台回归使用可控模型验证行为。真实 HKGAI 和 Docker 的六道样例结果记录于 [11 月 19 日结构优化实验](research/reports/mid-test-structural-2026-11-19.md)，统计口径限于那次运行。论文、基准报告和预注册均保留各自的实验条件。[文档索引](docs/索引.md) · [课程提交总览](SUBMISSION.md) · [现场演示](docs/演示脚本.md)
