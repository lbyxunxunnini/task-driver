# WorkBuddy 宿主适配

本模块只定义 WorkBuddy 运行时的能力映射、路径解析和打包边界，不改变主控的阶段、授权、确认与完成门槛。适用于在 WorkBuddy 中通过市场安装或本地导入的 `task-driver` 技能。

用户须明确调用任务驱动。适用场景见[适用范围](../SKILL.md#适用范围)。简单问答、常规汇总和低风险小改动使用 WorkBuddy 的常规对话。

## 文档已确认的能力

- 技能从市场安装后可在对话中调用；技能包结构为 `SKILL.md` 加可选的 `references/`、`scripts/`、`templates/`。
- `SKILL.md` 使用 YAML frontmatter 加 Markdown 正文；必填字段见根目录 frontmatter。
- `references/` 用于补充知识，模型按主控路由读取；本协议的 Markdown 链接随包分发，仍按链接读取。
- `scripts/` 中的运行脚本由 Bash 工具执行，脚本只依赖 Python 标准库。
- ZIP 包通过 WorkBuddy 开放平台提交，解析失败时按[技能基础结构与子资源目录说明](https://open.workbuddy.cn/docs/skill)定位。技能市场的「添加技能 → 创建技能」另有对话创建入口。

WorkBuddy 公开文档未说明目标/任务工具、原生选择器、子代理、后台任务、hooks 或斜杠命令是否可用。这些能力一律按「待核实」处理，禁止凭技能本身的存在推定宿主支持。

## 首次核对

1. 检查当前会话实际开放的工具列表与 schema，只记录实际存在的工具名称、调用模式和 schema 来源。
2. 按[脚本与记录路径](#脚本与记录路径)核对技能包根目录及脚本可用性。
3. 把核对结果写入当前任务记录或对话上下文：工具名称、schema 来源、脚本根目录、对应消息来源。

## 目标与任务跟踪

- 宿主提供可查询、创建和更新的目标或任务工具，且能取得真实 ID 与读回正文时，按[宿主目标工具协议](execution.md#宿主目标工具协议)走宿主路径。
- 工具未提供、schema 无法取得，或宿主限制导致不能复用和创建时：记录实际证据（工具列表、调用错误原文、宿主说明），向用户说明并征求是否接受 `plan` 或 `conversation` 编号跟踪；取得用户确认后才写入 `goal_tracking_mode`、`local_goal_id` 和降级原因。
- 宿主要求明确同意创建且缺少该同意时，保持等待并只询问创建许可。权限缺口不能当成工具不可用。
- `goal_tracking_mode=unavailable` 时禁止进入业务执行。
- 禁止把「模型不确定」「文档没写」或本地检查脚本失败当作宿主工具不可用的证据。

## 原生选择器

- 当前会话确有可用的选择或交互工具时，才按[原生选择器](faq.md#原生选择器怎样使用)调用，禁止猜参数或冒称已弹窗。
- 工具不可用、非交互或调用失败时，必须直接在最终正文给出编号选项；关闭、预选和超时都不是用户回答，更不是执行授权。

## 子代理与独立复核

- 宿主实际支持并能成功启动代理时，按[子代理管理](subagents.md)和[独立复核要求](review.md#独立复核要求)执行。
- 宿主不支持或启动失败时，主线程必须先核实原代理状态，再接回实现、验证与审查；独立复核按同一模块安全降级为 `reviewer: main`，说明未独立复核及原因，禁止冒称独立复核通过。

## 脚本与记录路径

- 从宿主提供的安装位置解析实际技能包根目录，核对两份 Python 脚本及解释器可用。开场 `intake`、讨论 `next` / `final` / `record-check`、开工 `begin` 和任务记录 `initialize` / `inspect` / `prepare` / `finalize` 都按[调用示例](workflow-control.md)用该根目录定位脚本。调用时工作目录可以保留为业务项目。
- 无法定位或运行必要脚本时，按[强制入口与失败关闭](workflow-control.md#强制入口与失败关闭)记录实际阻塞并停止依赖该检查的动作。
- 获准持久记录时，任务摘要写入业务项目的 `.task-driver/`。项目或宿主禁止写入时，按[记录模块](state-recovery.md)在对话上下文维护同一任务树及上一份有效状态，继续使用所需的只读检查，并说明恢复限制。

## 打包边界

- 交付 zip 只含 `SKILL.md`、`references/`、`scripts/` 中的运行脚本和 `templates/`。本地规则、任务记录、测试、发布元数据与演示不进包。
- 构建命令：`bash scripts/build-workbuddy-package.sh`，输出 `dist/task-driver-workbuddy-<version>.zip`。
- 本地开发检查仍使用 `scripts/check-contracts.sh`、`scripts/release_checks/metadata.sh` 和 `tests/workflow-control/`；这些文件不在 WorkBuddy 包内。
