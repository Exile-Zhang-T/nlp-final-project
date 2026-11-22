# 把 agentevo 的记忆接进 dsh

此目录提供外部宿主的记忆工具。要运行课程项目的多群协作、任务规划和验收，请使用[本地工作台](../../README.md)。同仓库还提供 [dsh 插件](../dsh-plugin/README.md)。

这份目录让 **DeepSeek Harness（dsh）** 能使用 agentevo 的记忆与进化能力。

## 为什么是 MCP 而不是 Cordis 插件

方案书里写的是"在 dsh 之上开发插件"。插件有两条实现路径：

| 路径 | 语言 | 优势 | 劣势 |
|---|---|---|---|
| **Cordis 插件** | TypeScript | 能深度介入 dsh 内部（替换 agent loop、挂载 UI 等） | 要把记忆与进化用 TS 重写一遍，与已有的 Python 实现分叉成两套 |
| **MCP server**（本方案） | Python（复用现有代码） | dsh 装的有 `dsh-mcp-client`；MCP 是跨供应商标准，同一份 server 也能给 Claude Code / Codex 用；记忆层的测试继续有效 | 只能提供"工具"这一层能力，无法替换 dsh 的内部组件 |

**选 MCP 的理由**：本项目需要的外部能力恰好就是"工具"——dsh 自己已经有文件、shell、沙箱、会话，缺的只是"跨会话、能筛选的经验"。用 MCP 只暴露这一层，比把整个记忆层翻译成 TypeScript 更小、更可验证，也不会让两套实现漂移。

如果之后需要**替换 dsh 的 agent loop 或 UI**，那才必须写 Cordis 插件。**当前需求不需要。**

## 暴露了哪些工具

dsh 会把每个工具命名为 `mcp__<serverName>__<tool>`：

| dsh 中的工具名 | 作用 |
|---|---|
| `mcp__agentevo__memory_retrieve` | 任务开始前召回相关的经验与技能 |
| `mcp__agentevo__memory_record_episode` | 任务结束后记录这次执行 |
| `mcp__agentevo__memory_feedback` | 报告召回的经验是否真的有用（这是淘汰机制的数据来源） |
| `mcp__agentevo__evolution_distill` | 把一个任务族的经历蒸馏成经验与技能 |
| `mcp__agentevo__memory_stats` | 查看某个 agent 学了多少 |

**刻意不暴露的**：文件工具与沙箱。dsh 自己已经有更完整的一套；再暴露一份只会产生两个互相冲突的"工作区"概念。

## 怎么挂载

```bash
# 1. 生成配置（需要绝对路径，所以不能是静态文件）
python integrations/dsh/make_patch.py --out /tmp/agentevo-dsh.yml

# 2. 用 overlay 启动 dsh
dsh web --patch /tmp/agentevo-dsh.yml

# 或者只跑一个任务验证
dsh headless --patch /tmp/agentevo-dsh.yml "列出 mcp__agentevo__ 下的工具"
```

想让它长期生效：

```bash
# 只对一个 profile 生效
python integrations/dsh/make_patch.py --install --profile web

# 对本机所有 profile 生效
python integrations/dsh/make_patch.py --install
```

`--install` **不会覆盖**已存在的 `cordis.patch.yml`（那里面可能有别人的 patch），会提示你手工合并或加 `--force`。

## 已验证到什么程度

**① 协议符合性**——用官方 MCP Python SDK（`mcp` 包）作为客户端，握手、`tools/list`、五次工具调用全部成功。测试见 `tests/test_mcp_server.py::test_official_sdk_client_can_drive_the_server`。

**② dsh 真的挂上了**——`dsh --dump-config` 显示组合后的配置树里有：

```yaml
- id: memory-agentevo
  name: '@deepseek-ai/dsh-mcp-client'
    serverName: agentevo
    command: /opt/homebrew/anaconda3/envs/agentevo/bin/python3.12
      - agentevo.mcp_server
      - /Users/zhangjintong/.agentevo/memory
```

**③ 端到端跑通**——先用 MCP server 直接写入 3 条 episode 并蒸馏出一条经验，然后让 `dsh headless` 去读。模型的回答逐字引用了写入的数据：

```
**mcp__agentevo__memory_stats (agent_id dsh_check):**
{"agent_id": "dsh_check", "episodes": 3, "lessons_total": 1, "lessons_active": 1,
 "lessons_deprecated": 0, "skills_total": 0, "families": ["note_taking"]}

**mcp__agentevo__memory_retrieve (...):**
[lesson ls-0001] score=0.051 (sim 0.103 x weight 0.500)
  For note_taking tasks, the sequence write_file succeeded in 1 of 3 attempts.
```

这条链路是完整的：**agentevo 写入 → dsh 的 MCP 客户端启动 server → 模型发现工具 → 模型调用 → 数据返回给模型**。

## 注意事项

- **记忆目录**默认 `~/.agentevo/memory`，一个 agent 一个子目录。用 `--memory-root` 改。
- dsh 的 stdio 桥会在启动子进程前**剥离看起来像凭据的环境变量**。agentevo 的 MCP server 不需要任何凭据，所以不受影响。
- dsh 处于开发者预览阶段，本集成测试于 `@deepseek-ai/dsh@0.2.0-rc.2`，`0.2.1-rc.2` 上重跑通过。接口若变更，`--dump-config` 是最快的排查入口。
