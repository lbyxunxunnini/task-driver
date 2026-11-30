# WorkBuddy 宿主能力核对清单

格式模板，不定义流程。首次在 WorkBuddy 运行或宿主能力、安装路径变化时填写；判定规则和降级条件以 [WorkBuddy 适配](../references/workbuddy-host.md) 为准。只记录实际观察到的工具与回执，禁止推测。

```text
核对来源：{当前会话工具列表 / schema 查询 / 实际调用返回 / 宿主说明，附消息来源}
技能包根目录：{实际安装路径；无法定位时写“未知”，禁止猜测绝对路径}
脚本入口：scripts/workflow_control.py、scripts/discussion_record.py（相对上述根目录）

目标/任务工具：
- 实际工具名称与 schema 来源：
- 可查询 / 可复用 / 可创建 / 可更新：{逐项写“是/否”及依据}
- 宿主 ID 与读回正文来源：{未取得时留空}
- 不可用时：证据 {工具列表或错误原文}；是否已向用户说明并征求降级同意：{是/否及消息来源}
- 采用的 goal_tracking_mode：{host | plan | conversation | unavailable}，local_goal_id：

原生选择器：
- 当前会话是否开放可用工具：{是/否及依据}
- 调用参数来源：{schema；未调用时写“未调用”}
- 降级：{正文编号选项；附实际交付消息来源}

子代理：
- 宿主是否支持并能成功启动：{是/否及依据}
- 不支持时：主线程接回范围、未独立复核的说明与 reviewer: main 来源：

记录位置：{当前项目 .task-driver/ 的绝对路径，或“上下文维护 + 恢复限制说明”}
```
