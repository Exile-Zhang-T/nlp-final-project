# AgentEvo — 5 分钟 presentation script

## 已确认要求

- 每队 5 分钟，之后 30 秒切换。
- 通常没有 Q&A。
- 团队 presentation order：34 / 41。
- 所有学生线下在教室出席；全体加入同一个 Zoom，由自己的电脑共享屏幕。
- 助教会在轮到前三个 slot 时发 in-class task link。
- in-class task 数据格式类似 Mid_Test，但不会涉及 web search；现场只需要展示结果。

## Slide 1 — 封面（10 秒）

> 我们做的是 AgentEvo，一个多智能体协作与可验证交付系统。今天用五分钟讲方法、mid-test、现场测试，以及我们最后学到的教训。

## Slide 2 — 系统结构（55 秒）

> 用户从工作台建群并发送目标。Lead 只决定任务图：负责人、依赖和验收条件。Host 验证 DAG、并发调度，并把上游的已验收 artifact 交给下游。每个 worker 在自己的 workspace 里调用工具；命令在 Docker 边界内执行。完成后，host 保存 artifact 快照、执行记录和依赖。只有 review 通过，项目才会被组装、运行 integration checks 并交付。模型负责判断，host 负责状态和交付。

## Slide 3 — 控制平面（55 秒）

> 三个接口最重要。执行侧，每个 agent 有独立 workspace，通信走群聊、私信和任务板。证据侧，artifact 是带 hash、revision 和来源的正式对象，不靠聊天里的文件名猜。修复侧，验收返回结构化 findings，失败任务会转化成带依赖的 repair task，修改后必须重新注册。原始验收标准不会被静默削弱。

## Slide 4 — Mid-test（60 秒）

> 这里我不把不同条件混成一个漂亮数字。11 月 19 日的 HKGAI 结构优化运行把六个 Canvas task 全部跑通。换成 DeepSeek 后，最新三路首目标是 2/3：newsroom 和 securities 通过，software 仍卡在证据真实性。全修复链还暴露出 fact-check 没有真正应用到正文的问题。结论是：搜索已经不是主瓶颈，长任务闭合、引用一致性和预算才是。样本小，这不是完整 benchmark。

## Slide 5 — In-class test（60 秒）

> in-class task 开始后，我只看四个证据。第一，任务图是否按依赖执行；第二，worker 是否有真实命令和工具结果；第三，artifact 是否有 hash、revision 和 provenance；第四，AC review 与 integration 是否都通过。任何一步缺失，系统就报告 failure 或 needs_attention，不会因为 agent 说“完成”而算成功。

若 in-class run 正在运行：

> 现在显示的是这次 in-class run 的任务状态和已登记 artifact。我们先不打断它，继续看最终 gate。

若 in-class run 已结束：

> 这次结果是 [PASS/FAIL]。对应证据在 [task graph / hash / integration / review]；如果失败，这里是系统报告的具体 finding，而不是隐藏成 partial success。

## Slide 6 — Reflection（50 秒）

> 我们最初以为增加 agent 就会更强，但受控实验没有稳定收益。真正改变结果的是接口：结果写在聊天还是任务板、artifact 是否结构化、评分器是否一致、长任务是否被拆开。我们学到了三点：第一，agent 数量不是质量；第二，严格核验会抓出真实缺陷；第三，失败证据只有在 gate 很严格时才有价值。下一步不是盲目增加 agent，而是更细的 acceptance matrix 和确定性 repair checks。

## 结束句（5 秒）

> 这是我们的系统，也是我们认为多智能体真正有价值的地方：不是让更多模型聊天，而是让协作结果可验证、可追踪、可修复。

## 现场前检查

1. 提前打开 `python harness/run_groups.py` 的工作台和浏览器。
2. 确保 Docker Linux 引擎运行，镜像 `agentevo-sandbox:latest` 可用。
3. 准备 DeepSeek 凭据；如果 API 不稳定，保留 `--backend hkgai` 或已保存的成功 run 作为对照。
4. in-class link 到达后，目标消息发进群，按“开始任务”并保持任务动态可见。
5. 不现场安装依赖，不临场改代码。
