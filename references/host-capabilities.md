# 宿主目标与计划能力参考

按[执行协议](execution.md#宿主目标工具协议)先查当前会话的可用工具及定义。只读对应行，需要时查链接。下表是发现线索，不能代替运行回执。未列出的宿主按相同能力判断，不匹配产品名、版本号或自然语言来决定流转。

## 如何判断

- **目标**承载最终验收条件。能查询时先查询当前会话的目标，核对内容和状态，再复用或按授权创建，读回稳定标识和实际正文。只提供原生写入时按下文核实是否能用写入回执。更新时带上宿主支持的最新版本或修订号。只提供进度上报的接口不能用于创建。用户命令仅供人操作，已由用户启用的目标须有可核对状态，不能靠输出命令文本或另起会话代办。
- **计划**承载有序步骤。逐项工具先列出和读取，再按 ID 创建或更新；整表工具保留已有无关内容后提交完整列表。不能核实旧内容且可能覆盖时，按冲突处理。仅能生成方案、审批、分派子代理或启动后台任务不满足持续跟踪要求。无查询接口时保留实际成功事件、提交内容和最新可靠快照，不虚构 ID 或读回。
- **状态**按当前 schema 映射。内部 `pending / in_progress / done / blocked` 分别表示待开始、进行中、完成、受阻。外部完成值可能是 `completed`、`done` 或 `closed`。不支持受阻时保持未完成，在条目或摘要中说明原因。一个执行步骤通过不代表关联目标已验收。
- **共用任务列表**只用一份。已有独立 Goal 时，任务列表跟踪步骤。没有独立 Goal 且只有一套多步清单时，优先给步骤，目标在摘要或对话中独立验收。只有具备独立目标条目和回读能力、且不会占用唯一计划列表时，才按 `task_list` 跟踪目标。禁止重复创建或把步骤冒充目标。
- **核验**以当前账号、宿主形态、模型、工具权限为准。只有用户命令或界面线索时，继续查模型可调用的等效工具。确认不能操作才在对应路径转接。不可自行改全局配置、切模式、装插件或发起新会话。

## 适配索引

| 宿主 | 目标的查询、创建与更新 | 多步计划与回执注意事项 |
| --- | --- | --- |
| Claude Code | [用户命令 /goal](https://code.claude.com/docs/en/goal) 可查看和设置，重新设置会替换原目标。不要用模型生成命令代替用户操作。 | [TaskList、TaskGet、TaskCreate、TaskUpdate](https://code.claude.com/docs/en/tools-reference) 按 ID 操作。另一种配置提供 TodoWrite 整表。模型或配置可能隐藏工具，按需发现。EnterPlanMode 和 ExitPlanMode 用于规划和审批。 |
| CodeBuddy | [CLI /goal](https://www.codebuddy.cn/docs/cli/goal) 由用户设置或查看完成条件。 | [任务工具](https://www.codebuddy.cn/docs/cli/tools-reference) 查 TaskList、TaskGet，按 TaskCreate 返回 ID 用 TaskUpdate 更新，复查列表。 |
| Qoder | [CLI /goal](https://docs.qoder.com/cli/goal-reference) 可替换当前目标，先核对有效范围。 | [TodoWrite](https://docs.qoder.com/cli/sdk/references-python) 按工具定义维护清单，核对权限和返回事件。 |
| Codex | [Goal](https://developers.openai.com/cookbook/examples/codex/using_goals_in_codex) 在顶层 `goals` 命名空间或 Code Mode 工具目录按完整名称核查 `get_goal`、`create_goal`、`update_goal`，包括 `goals__` 前缀；当前宿主提供延迟加载入口时实际查找并加载 schema。能查先调用 `get_goal`，有匹配目标则复用，查无且有授权才调用 `create_goal`，再读回 threadId、objective、active。update_goal 只改允许的状态。同时核实 [Codex 原生写入工具](#codex-原生写入工具)和[其他原生入口](#其他原生入口)。一次搜索或配置开关只作线索。 | update_plan 提交完整 plan，每项 step、status，完成用 completed，最多一个 in_progress。成功返回空对象时保存调用及成功事件，见[回执](workflow-control.md#清单建立与同步)。 |
| Hermes | [用户命令 /goal show、/goal](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/goals.md) 核对当前会话，勿把后台看板当作当前目标。 | [todo](https://github.com/NousResearch/hermes-agent/blob/main/tools/todo_tool.py) 核对整表返回，支持时按 ID 合并，留意默认替换行为。 |
| Cursor | [用户命令 /goal](https://cursor.com/changelog/08-19-26) 指定长期目标，确认当前模式能否管理。 | [Agent To-do Lists](https://cursor.com/changelog/1-2) 查实际写入和更新接口，不能只凭面板推断成功。 |
| Gemini CLI | [/plan](https://geminicli.com/docs/cli/plan-mode/) 进入方案阶段，独立目标能力另查。 | [tracker_create_task、tracker_update_task](https://geminicli.com/docs/tools/tracker/) 等按 ID 跟踪，状态 open、in_progress、blocked、closed。旧版查 [write_todos](https://geminicli.com/docs/tools/todos/)。 |
| Antigravity | [用户命令 /goal](https://antigravity.google/docs/commands/goal/) 按具体客户端核实。 | [Task Groups](https://antigravity.google/docs/tools/) 查是否可持续维护步骤及取得更新结果，仅展示工作组不能证明已写入。 |
| OpenCode 1 | 先查当前版本和插件，不沿用第二代的目标命令。 | [todowrite](https://github.com/anomalyco/opencode/blob/v1.3.0/packages/opencode/src/tool/todo.ts) 整表写入，按实际可用的查询接口核对。 |
| OpenCode 2 | [自 v2.2.1 提供 /goal](https://opencode.ai/changelog?page=3)，区分用户命令与当前工具。 | [todowrite](https://opencode.ai/docs/config) 受 todo 开关控制，允许工具权限不证明已注册。 |
| ZCode | [用户命令 /goal](https://zcode.z.ai/cn/docs/goal) 按迭代显示目标和进度。 | 摘要面板可显示清单，需另查可调用的步骤更新工具及回执。 |
| Grok Build | [update_goal](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-tools/src/implementations/grok_build/update_goal/mod.rs) 可汇报进度，另查创建、读取和最终核验结果。 | [todo_write](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-tools/src/implementations/grok_build/todo/mod.rs) 核对实际工具版本及列表写入结果。 |
| Kimi Code | [用户命令 /goal](https://www.kimi.com/code/docs/kimi-code-cli/reference/slash-commands.html) 启动或管理持续目标。 | [SetTodoList](https://github.com/MoonshotAI/kimi-cli/blob/main/src/kimi_cli/tools/todo/__init__.py) 按 title、status 整表维护，完成用 done。 |
| Muse Code | [用户命令 /goal 与 update_goal](https://dev.meta.ai/docs/cookbook/goal-tracking) 分别用于设定和更新，完成需核对审计结果。 | 查实际清单工具。只有完成审计或执行方案时另行维护进度。 |
| Kiro | [CLI /goal](https://kiro.dev/docs/cli/chat/goal/) 核实客户端与版本。 | [todo_list](https://kiro.dev/docs/cli/experimental/todo-lists/) 部分版本需启用实验功能，核对实际创建与修改结果。 |
| DeepSeek Harness | [get_goal → create_goal → get_goal](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/goal/README.md)，update_goal 使用最新 goal_id、revision、action。自动续跑需另查。 | [todo_write](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/todo/README.md) 提交完整 todos，含 content、status，完成用 completed。核对会话事件。 |
| WorkBuddy | [任务栏](https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Task-Bar) 新建工作任务不等于当前会话目标，另查目标接口。 | [计划和任务清单事件](https://open.workbuddy.cn/docs/openapi) 可用于核对同一产物的变化，接收事件不等于有写权限。 |
| TRAE | [用户命令 /goal](https://docs.trae.cn/ide_built-in-workflows) 受智能体与工作模式限制。 | [/Plan、/Spec](https://docs.trae.cn/work_spec-and-plan?_lang=zh) 区分审批和实际可更新任务。已有 tasks.md 和 checklist.md 时按许可复用，不以方案生成代替进度更新。 |

## 其他原生入口

直接工具和延迟加载未能完成目标交接时，检查宿主是否另有受支持、已授权且能操作**当前会话**的接口。分别核实查询、复用、创建及后续更新。其他线程创建成功仅说明该环境具备能力。禁止另开线程代替当前任务、直接写宿主存储或绕过权限与写入保护。

### Codex 原生写入工具

实际目录可能提供 `codex_goals.set_goal`、`codex_goals.stop_goal`，包括 `mcp__codex_apps__codex_goals_set_goal`、`mcp__codex_apps__codex_goals_stop_goal` 等全名。按当前 schema 定位工具。已实测 `set_goal({"objective":"…"})` 在当前线程创建或替换目标并激活，成功的结构化业务回执是 `{"status":"active"}`。`stop_goal({"outcome":"complete"})` 返回 `{"status":"complete"}`。这两个回执没有 Goal ID 或正文。停止工具还可按实际 schema 标记受阻，禁止猜测状态。

能完成原生读回时走完整路径。确认当前会话的可用入口只支持本项写入时，按[回执模式](execution.md#原生目标回执模式)核实写入条件。缺查询入口时仍要发现创建工具；存在写入能力但结果未知、可能覆盖已有 Goal 或权限不足时，停在原生交接。

### Codex App Server

1. 本机允许调用时，按已安装版本的 [App Server 协议](https://developers.openai.com/codex/app-server/) 检查已有连接或受支持的本地代理。可在临时目录用 `codex app-server generate-json-schema --experimental --out <目录>` 查方法和参数。schema 存在不能证明当前连接可写。禁止探查私有套接字、改配置或抢占写入权。
2. 在允许的连接上完成 `initialize`、`initialized`，以宿主提供的当前线程 ID（如 `CODEX_THREAD_ID`）调用 `thread/read` 核对身份，再用 `thread/goal/get` 传 `threadId`。子代理尤其要排除继承父线程 ID 的情况。无法核实归属就不写。匹配的有效目标优先复用，冲突或未知时按[交接规则](execution.md#宿主目标工具协议)处理。
3. 仅在查空、当前线程授权明确且可安全写入时，用 `thread/goal/set` 传同一 `threadId`、确认后的 `objective` 和 `status: active`，按实际授权来源和 schema 填 `origin`，禁止把自动动作标为用户指令。set 可能替换目标，禁止盲写。独立调用 `thread/goal/get` 核对 `goal.threadId`、正文和状态；后续只在原流程允许时更新状态并读回。
4. 新启动的服务可能只能读取桌面活跃线程。遇到写入占用先读回，再核实原连接或受支持的代理能否完成操作，不重复 set，不停止原进程。只读成功、一次占用、代理暂时断连都不能单独证明无法创建。尚能恢复、工具仍在运行或写入结果未知时暂停交接。确认当前线程确无可用路径才按[降级预检](workflow-control.md#清单建立与同步)处理。
