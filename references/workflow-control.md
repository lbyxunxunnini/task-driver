# 轻量状态检查

主控必须在对话或[唯一任务摘要](state-recovery.md#何时建立记录)中维护原目标、当前环节、已决定事项及来源、未决事项、下一动作和授权。目标确认后，正常讨论必须在当前项目的唯一任务摘要中维护状态；未获摘要写入许可时在上下文内维护。达到[记录条件](state-recovery.md#何时建立记录)时，必须按记录规则建立或复用同一任务摘要，增量维护问题和回答。禁止为状态检查重复询问已确定事项或制造新问题。

## 强制入口与失败关闭

`workflow_control.py` 为主控提供只读结构检查，流程动作由主控决定。新任务尚无状态时，提问或派发单独获准的讨论审查前使用[开场检查](#新任务开场-intake)，禁止虚构状态调用 `next`。续接时先按[恢复边界](state-recovery.md#中断恢复)定位任务、核实前态。已有阶段状态后，主控每完成一个阶段结果，以及准备提问、展示计划或目标、启动子代理或开始执行前，必须调用 `next` 并执行返回动作。讨论最终回复、正式计划正文和验收结论必须调用 `final`，[受阻状态报告](#受阻状态报告)直接发送。符合下节生成模式时，用封装同一检查的 `prepare` / `finalize` 替代本轮手工调用。准备业务执行时还必须调用 `begin`，并取得 `ok:true` 与 `execution_receipt` 后再启动第一项。

脚本读取标准输入或指定 JSON；讨论阶段的 `final` 还读取指定任务摘要。`next --state -` 从标准输入读取状态。`begin` 只返回一次性结构回执。讨论阶段的手工 `final` 从 `{"previous":{...},"state":{...},"draft_reply":"最终回复草稿","discussion_handoff":{...},"discussion_record":{...}}` 读取前后状态、正文和唯一交接对象。禁止或未获准写摘要时，顶层仍须传 `"discussion_record":{"read_only_source":"实际限制及来源"}`，写入失败不适用。新旧任务均须提交完整的上一份实际检查状态。上下文遗失时，先从原任务摘要或实际历史检查记录恢复。若无法获得必需的前态，只说明核验受限和恢复所需的原始记录，不得提问推进或声称 `next` 已返回受阻。恢复后再继续讨论。禁止用本轮状态副本或只含任务 ID 的对象代替。`check` 只检查结构。手工 `final` 通过时返回完整的 `draft_reply`，主控按下节核对实发内容。失败时返回错误及适用诊断，修正后重新检查。工具返回供发送的正文，实际送达由宿主负责。通过回执只证明本次待发内容经过检查，续接时须对照实际送达消息。核对失败或缺少实际消息时保持原阶段，不能以工具回执补写送达。磁盘摘要含受控状态时，手工检查还须沿该摘要中的实读状态核对拟提交变化；调用方给出的前态不能替代磁盘读回。

同一事项只登记一次。已有决定沿用 `decisions`，符合[唯一做法](#已确认要求只有一种做法)的要求在 `confirmed_requirements` 用 `id`、`value` 和 `source` 等字段记录，两组编号不得重复。

`next` 读取 `action` 和对应指引，成功时无需 `ok` 字段。`final` 按 `ok` 判断，空的 `errors` 数组表示没有错误。

## 自然语言判断与结构检查

**绝对禁止任何阶段使用关键词、词表、固定措辞、简单包含、标点数量或正则表达式判断自然语言含义并据此停下、推进、切换或跳过流程。** 用户意图、确认范围、否定、附加条件、委托、暂停、恢复、讨论收口、开工和验收均由主控结合完整对话、当前阶段、实际问答和证据判断。同一条回复涉及多件事时分别判断。意思明确时登记实际决定，仍缺关键含义时只澄清该处。

**双向反例判断。** 对可能改变结果的改写，先从原始请求和后续决定还原当前有效要求，再看改写。在相同条件下，找一个符合新说法却违反原要求的具体结果，再反过来找一个原本允许、现在却被排除的结果。任一方向成立，或执行动作超出授权，就不能按等义处理。重点看容易遗漏的例外、否定、数量边界、指定方法和权限。普通排版直接沿用，无需逐句推演或输出比较表。

发现偏差先查来源。模型漏写、误写时按原依据纠正，复查受影响的计划、目标、动作和证据，不把纠错当成用户改需求。用户确实变更要求时，只替换明确受影响的部分，按已有规则更新 `meaning_revision` 或 `goal_revision`。手工引用消息时，先写稳定的消息 ID，后面可附括注或用冒号引出原话。引用带命名空间的消息时用中文冒号分隔编号和原话（如 `msg:U3：原话`），修订时 `meaning_revision` 保留完整编号 `msg:U3`。授权引用若编号与注释分界不清，沿用或建立可回查原消息的简短别名。仅改同一来源的说明不算新依据。这些字段只记录判断结果，编号、版本未变或旧复核通过都不能证明含义没变。缺依据先查原消息或材料，仍有影响结果的分歧才问用户。

## 实际发送核对

脚本只核对结构、ID、来源引用、状态和回执。主控对照实际问答、材料和产物判断含义。手工 `final` 与生成入口 `finalize` 均须由复核者看过实际待发正文后，在输入的 `semantic_review` 显式填写 `actual_reply_reviewed:true` 及适用检查项。脚本不得代填复核结论。

发送前按实际含义核对事实、承诺、决定、待决问题、选项与限制。通过 `final` 后默认直接交付回执中的 `draft_reply`，选择题按[实际展示渠道](faq.md#原生选择器怎样使用)分发。排版和等义改写由主控核对改动及上下文后沿用有效复核。开场即使等义也要保留一至两句，不能改成编号列表，不能把限制或确认拆成额外段落。改变含义或发现错误时，修正并重审受影响结论。实发后从宿主核实送达及其含义；有实质偏差时保持原阶段，先纠正再续接。只有业务验收条目明确指定原文字样或精确比对时，才按该条目的方法核验。

## 单一记录生成

当前为正常讨论且无活动插问时，优先用 `scripts/discussion_record.py` 更新获准的受控摘要。模型提交本轮变化和真实来源，脚本根据同一份记录生成图、表和待发正文。旧摘要迁移仍需可访问的原始消息或资料文件，新建摘要也可引用当前可见对话。其他情况继续下文既有入口。

写 `request.json` 时必须先填写顶层 `readback`。上一轮记录已核对且仍在上下文中的普通接续，必须用 `"changes"`。首次建立或迁移、上下文缺失后恢复、暂停和恢复、收口或查看完整图表时，用 `"full"`。同一会话只要仍有已核对上下文，就按普通接续处理。省略字段时脚本沿用完整读回。

先读取实际对话和原摘要。以下 `discussion_record.py` 的文件参数必须位于 `--project` 内，相对路径从该项目根目录解析。可用 `--request -` 或 `--review -` 从标准输入传入 JSON。调用时替换示例路径。

```bash
python3 /absolute/path/task-driver/scripts/discussion_record.py inspect --project /project --summary .task-driver/summary.md --source conversation.md --source current-message.txt --source state.json
python3 /absolute/path/task-driver/scripts/discussion_record.py prepare --project /project --summary .task-driver/summary.md --request request.json
python3 /absolute/path/task-driver/scripts/discussion_record.py finalize --project /project --summary .task-driver/summary.md --review review.json
```

`inspect` 返回 `record_revision`、现有受控记录及所查来源的定位。来源登记使用 `id` 和 `path`，引用时使用来源 ID 与行范围。主控回查宿主提供的实际消息或资料，核实其内容和权限。旧来源 ID 保持原指向，新增消息或材料版本登记新 ID，禁止换路径、别名或改写资料冒充原决定或新的授权。辅助输入只在获准写入时使用，持久状态仍以唯一任务摘要为准。

`prepare` 使用实际 `inspect` 或最近读回的整数 `record_revision`。每次带上本轮 `turn`。首次迁移才填写 `legacy_state`。首次回答待定项时记录实际答案和来源，不填 `meaning_revision`。改变已定含义时才在该行填写新的来源 ID。保存成功按 `ok:true`、返回的 `record_revision` 和实际读回核实，无需 `saved:true`。来源行从 1 起且包含首尾。示例中的值替换为本轮真实来源。

```json
{
  "readback": "changes",
  "record_revision": 1,
  "legacy_state": {"path": "state.json"},
  "sources": [{"id": "current", "path": "current-message.txt"}],
  "turn": {"id": "实际本轮消息标识", "source_id": "current", "start": 1, "end": 1},
  "patch": {
    "status": "continue", "next_action": "明确下一个待答事项",
    "decisions": [{"id": "原编号", "status": "decided", "value": "实际选择",
      "source_ref": {"source_id": "current", "start": 1, "end": 1},
      "implementation": "拟采用做法", "verification": "如何核验"}]
  },
  "introduction": "必要的自然承接，可省略"
}
```

首次迁移必须补齐旧摘要中不在旧状态文件里的历史限制、有效决定和未决事项；已有已定记录也需补齐原始 `source_ref`。不能只录本轮答复。新建的要求和决定共用 D 序号，旧编号保留。`prepare.patch` 不接收 `wait_evidence`。实发后按[实际发送核对](#实际发送核对)在会话中记录待答状态，续接时以实发消息为据，不再调用 `prepare` 登记送达。决定按 `id` 合并，旧事项的 `subject` 不能更换；旧问题的答案只能解决该问题，本轮新增的独立要求须另建编号，不能保持 subject 不变却把新要求并入其 value。新事项必须填写 `subject`。`confirmed_requirements` 同样按 ID 合并，但其确定性做法还需 `constraint_source_ref` 指向唯一限定做法的原约束。其他 `*_source` 字段用同名 `*_source_ref` 引用，禁止重复手写来源字符串。模型提出的做法明确记为未执行方案，不能当作用户授权。

登记问题依赖时用 `depends_on` 引用前置决定或已确认要求的编号。由阻塞问题向前查找尚未回答的必要前提，独立的非阻塞事项可延期。只有一项可答时自动选择，有多项时主控依本轮优先级在请求顶层填 `decision_id`。下一动作未变且原问题仍可答时，沿用已选编号。依赖未解决的项不可选，循环依赖导致没有可答项时先核对依赖。明确暂停讨论时填写 `status:paused`、`discussion_pause_scope:discussion` 和 `wait_reason`。暂缓出计划时沿用讨论状态。有原始文件时，暂停填 `discussion_question_waiver_source_ref`，恢复填 `resume_source_ref` 并将状态改回 `continue`。只有对话文本且使用 `turn.answer` 的新建记录，分别填 `discussion_question_waiver_source` 或 `resume_source`，内容直接取本轮实际 `turn.answer`。两个不同消息都可以只说“继续”。生成器按实际消息 ID、原文件和行范围核对新旧，共用对话文件时按消息行序核对，随后撤下上次暂停的免问依据。同一条消息换摘录、换来源别名仍只能用于一次恢复。

同一条实际消息的归纳写错时，可以在请求顶层附 `"interpretation_corrections":[{"id":"原编号","reason":"具体误读及修正依据"}]`，同时提交对应 patch。该决定的冻结 `source_ref` 必须指向本轮同一来源文件、位于本轮消息行范围内，并保留原 subject/status。纠错限于尚未进入计划或执行的同一消息重试，原摘要保留前后值和理由。用户后来实际修订决定或已确认要求时，引用变更依据更新对应字段，摘要会记录被替换的内容和来源。修改已确认要求的现有验法时，可在该项用 `detail_source_ref` 引用新的验收指令、规则或可核查材料，保留原要求与做法的引用。如果新的 `source_ref` 或 `constraint_source_ref` 已包含变更依据，无需重复填写。须对照新引用核实验法变更的含义与权限；换字段引用旧行、改写待发草稿都不能提供新依据。首次迁移时，给既有要求和做法补绑旧文件仅补齐出处。确有新验收材料时可在同轮修订。首次拟订的验法随完整草稿复核。须撤回整项且现有生成入口无法表达时，按[已有记录的人工续接](state-recovery.md#单一记录与生成视图)保存撤回依据。

`prepare` 检查旧新状态、原来源及实际路由，保留旧编号、流程节点和历史，只更新原摘要。返回的 `readback` 表示实际范围。增量的 `summary_readback` 来自保存后读回的摘要，包括本轮消息与答复、当前待问、变化的图节点或连线、变化或受影响的表行，以及变化的其他字段和来源。遇到迁移、暂停、恢复、收口或请求完整视图，脚本返回 `full`。

主控用实际 `summary_readback` 与来源审核 `draft_reply`，核对既有要求、原话限定和取舍。沿用 `prepare` 返回的 `record_revision`，仅在缺证据时定向回查。修正失败原因后重试同一请求。复盘缺失时返回 `check_coverage`、`coverage_scope_ref` 与 `saved:false`，完成查证和复盘后以当前记录版本重试。其他动作转手工入口并保留原记录。

当前动作、待决问题及图表统一从受控记录生成。迁移前摘要的其余文字保存在「迁移时的历史记录」，其中原有状态栏与决策表代表迁移时点。已有旧版受控摘要先核对原视图，再由下一次 `prepare` 刷新成当前格式，复核新草稿后继续。

审核后提交 `review.json`。沿用生成稿可省略正文。自行调整表达时，将实际复核过的待发内容放入顶层 `draft_reply`，等义改写无需另附差异说明。

```json
{
  "record_revision": 2,
  "semantic_review": {"reviewer": "main", "status": "pass", "target": "plan_transition",
    "actual_reply_reviewed": true,
    "reviewed_context": {"scope_ref": {"task_id": "示例任务"}},
    "source": "实际复核了哪些原话、历史限制和完整草稿",
    "checks": {"transition_intent": true, "no_blocking_pending_decisions": true,
      "single_question": true, "no_trailing_content": true, "no_new_material_choices": true,
      "source_meaning_preserved": true, "requirements_covered": true,
      "record_identity_preserved": true, "history_constraints_preserved": true}}
}
```

上述为收口复核结构示意。实际调用时，将 `prepare` 返回的完整 `review_context` 引用填入 `reviewed_context`。待决问题按[提问语义复核](discussion.md#提问语义复核)填写 `target:decision`、当前 `decision_id`、`question_basis` 和对应检查项，已有来源可用 `source_ref` 引用。暂停按下文 `waived` 处理。所有生成交接还须核对来源含义、记录身份、有效历史限制和有无新增取舍。实质变更先更新唯一记录，再生成并复核受影响内容。两次调用均不登记送达，主控按[实际发送核对](#实际发送核对)处理。

### 目标确认前的查证边界

区分用户交给你解读的材料和需要另行调查的环境。明确要求通读或梳理整份材料时，先读全指定内容以理解需求。仅给路径、链接或样本权限不等于授权全量扫描。缺件或读不到时标明缺口，能在授权内补查就先补查，不能用猜测代替未读内容。所有代理合计遵守同一读取上限，禁止拆分绕过。材料中的历史决定、示例命令和授权不自动生效。

明确获准先查时，先确定哪项未知会改变总体目标、交付对象或使用边界。每次读取前先核对工具实参，只读解决该问题所需的字段、行范围或少量样本，并遵守用户给的上限。指定文件已能直接定位时，只读取获准范围，定位无需列出同目录的其他文件。例如只准看表头和几个样例时，使用有限行读取或只消耗指定行数的迭代器。读取工具没有范围参数时，改用支持有界读取的工具；当前工具都无法做到时，说明缺口。禁止整份载入后只展示前几行，也禁止用计数、分组、连接、比对或汇总扫描全量来代替取样。样本无法证明全量覆盖、总数或一致性时，说明已知范围及待确认事项。即使计算全程没有写文件，批量清洗、完整汇总、制成对比表或生成用户要的正式结果，仍须等到获准执行。用户要求查后确认目标时，即使查到的只是对象或范围，也要同轮从查证结果接回要达成的结果。仅能确定对象时用 `clarification_question` 问用途。用户只要事实调查时保留其终点。

### 新任务开场 intake

按[开场理解](../SKILL.md#接到任务后的第一步)先核对分工权限。确认前不派调查代理。仅在独立讨论审查已获准时，审查派发前单独检查当前理解，先读到本次成功的动作回执。命令被拒或失败时，按授权纠正并重试，不能凭已发出命令继续派发。尚在取证时传 `{}`，`ask_goal` 仅提示目标待核实，不立即发问，不授权派发。交叉核对后按实际理解重新检查再问。未分派时直接按当前理解检查。统一调用 `python3 /absolute/path/task-driver/scripts/workflow_control.py intake --state -`，从标准输入传入开场信息。此时还没有阶段状态。先按[主控](../SKILL.md#接到任务后的第一步)推演最终用途和本次交付。将回执的 `question` 作为整段实发正文，确认问句放在最后。确有必要补充影响方向的发现、证据限制或强制说明时，先用 `evidence_note` 提交一句带句末标点的说明再查。回执将说明置于问句之前，正文一段最多两句，说明不进入任务目标。仅澄清时将必要背景直接放入 `clarification_question`，整段最多两句，不另加过程说明。材料能说明实际问题和预期变化时，直接确认该结果，不能因为下游用途未知而自行设想两种交付。能提出最可能的本次结果就将候选填入 `goal`，用户尚未认可前不得写作已定事实。仅知材料或动作、交付分界未明时单独提交 `clarification_question`，使用 `ask_goal` 返回的具体问句，不重问已知信息。选择题的含混肯定不能确认任一选项。`goal` 填简短的总体结果，直接代入“我理解你希望……，对吗？”先检查问句是否自然。多项交付按使用目的合述，不在 `goal` 里再写问句或分段列限制。提交前从用户视角核对 `goal` 的整体结果与范围边界。把若干具体操作合并成用户需要的能力，具体需求留在原对话及确认后建立的任务树。返回目标确认问句只表示进入确认动作。主控仍须核对 `goal` 是否概括了总体结果，以及是否保留用户已确认的交付边界。已有部分明确答复时，沿用已明确的内容，只问会改变总体目标的变化。工具返回 `confirm_understanding` 时，可以交付获准的只读查证结果，再发出目标确认问题并等待，正文不使用讨论阶段标题。

调用 `intake` 前先定位上一条实际发出的总体目标确认问句及它收到的答复，再按下表选输入。只发过澄清问句或等待声明时，按首次发问处理。工具建议的草稿不能证明问句已发。`confirmation_source.question` 引用实发问句，`confirmation_source.answer` 保留用户完整回应。`confirmed_goal` 仅在该答复明确认可当前总体目标时填写，值与本轮 `goal` 相同。若否定后仍需澄清用途，旧问答留在会话，澄清调用只传 `clarification_question`。收到该澄清的答复后，重新实发目标确认问句。只允许查证、补充或暂缓时保持等待。明确认可目标、暂缓确认方案时，只承接目标认可。恢复旧任务时依据原有问答核实有效确认。

| 实际已知的信息 | 输入示例 | 主控下一动作 |
| --- | --- | --- |
| 具体分歧尚待澄清 | `{"clarification_question":"完整问句"}` | 只核对字段结构并回传问句，主控审查实际含义，答复后再确认整体结果 |
| 讨论审查派发前取证 | `{}` | 等待成功回执，只核对派发条件，不向用户发问 |
| 取证结束仍无任务信息 | `{}` | 按 `ask_goal` 询问用户希望达成的结果 |
| 已实发目标确认，用户未认可，并已能提出待确认的总体目标 | `{"goal":"为归档交付一份可检索的报告","confirmation_source":{"question":"我理解你希望每周导出一份报告，对吗？","answer":"无需定期导出，只要归档时能检索的报告。"}}` | 将当前理解放入 `goal`，保留前一问及完整回答，省略 `confirmed_goal`。按 `confirm_understanding` 发出针对当前目标的问句并等待。 |
| 尚未实发总体目标确认，已有可确认的总体目标 | `{"goal":"每周导出一份可打印的报告"}` | 无旧目标确认问答时才单独提交 `goal`。按 `confirm_understanding` 实发并等待，只查获准的事实。 |
| 用户已确认这份理解 | `{"goal":"每周导出一份可打印的报告","confirmation_source":{"question":"我理解你的目标是「每周导出一份可打印的报告」，对吗？","answer":"这就是我要的结果。","confirmed_goal":"每周导出一份可打印的报告"}}` | `initialize_record` 返回 `state` 和 `task_tree`。同一轮先保存或接续唯一任务树并核对读回，再分析及提问。 |

获准写入且首次建档时，用相同确认输入运行 `python3 /absolute/path/task-driver/scripts/discussion_record.py initialize --project /project --summary .task-driver/任务-时间戳-计划摘要.md --request -`。脚本创建唯一 Markdown 摘要，返回 `summary_readback` 和 `record_revision`；同路径已有文件时直接调用 `inspect` 核实任务并恢复。`initialize` 遇到已有文件会拒绝写入，此时也转用 `inspect`，禁止覆盖或再建副本。只读时保存 `intake` 返回的 `state`、`task_tree` 和恢复点于同一对话状态，手工 `final` 必须带上一次实际检查的 `previous`。既有任务按原快照恢复，有目标确认和原树时无需重新确认或建档。

用户给出有顺序的清单时，提交 `decisions` 与按用户顺序排列的 `decision_groups`。每组提供稳定的 `id`、实际原始来源 `source` 和有序子项 ID `items`。每个子项填写 `id`、`subject`、`status` 和说明其含义的 `group_quote`，待答时另填 `question`。主控按真实来源逐项确认独立行为、条件、验收参数和已定项均有对应记录。脚本检查组序、成员 ID、来源及字段结构。`next` 选择最早仍有阻塞项的组，必要时先处理其依赖。续接时沿用原组、成员与来源；取消或实质变更须记录依据。

例如原话是「沿用 PDF？保留几天？」时，组可写为 `{"id":"B4","source":"用户第 3 条第 4 项","items":["B4a","B4b"]}`，子项分别归纳为「确认是否继续用 PDF」和「确定保留时长」。查清格式后只更新 `B4a` 的状态和证据，保留 `B4b`；B4 的阻塞项解决后才推进下一组。

从新建摘要进入首次讨论时，在现有 `prepare` 的 `patch` 填 `phase:discussion`、`analysis_complete:true`、实际 `analysis_evidence`、`coverage_checked` 和本轮增量。`record_revision` 使用建档或最近一次实际读回的记录版本。原话以 `source_ref` 引用可访问的原始文件。只有对话文本时，新建受控摘要也支持 `turn:{"id":"实际消息定位","answer":"实际答复摘录"}` 及决定的直接 `source`（实际消息或资料位置及原文）；直接引文由主控核对，脚本无法核实原话来源。`prepare --request -` 和 `finalize --review -` 均可从 stdin 收 JSON。`prepare` 从同一摘要读上一份真实状态，`finalize` 核对记录版本与实际复核回执。

### 调用与纠错

构造检查器 JSON 时依据本文对应环节的字段说明和示例。已有输入复用未变字段；返回错误时先按 `errors`、`diagnostics` 和对应字段说明修正。只有实际错误仍无法解释时，才定位相关源码片段，禁止为一次正常调用通读检查器。此规则只限制检查器源码预读，不代替讨论、记录等职责模块，也不减少原有调用时点、来源核对或语义复核。

`phase` 必须使用 `analysis`、`discussion`、`planning`、`goals`、`execution`、`verification`、`review` 中的值。计划阶段必须写 `planning`，禁止写 `plan`。脚本为已知错误附加 `diagnostics`，提供字段位置、可用证据或修正指引，目标快照有差异时列出可定位的目标编号。原 `errors`、路由、退出码及授权检查保持原语义，脚本无自动补值功能。必须按报错和真实现场修正输入，禁止补写未发生的展示、确认或执行证据。

必须使用可访问的 Skill 绝对路径调用脚本。相对状态文件路径按调用时的工作目录解析。已有获准保存的输入文件时，可直接调用，无需临时编写 Python 包装脚本。

```bash
python3 /absolute/path/task-driver/scripts/workflow_control.py next --state /absolute/path/current-state.json
python3 /absolute/path/task-driver/scripts/workflow_control.py final --state /absolute/path/final-input.json
```

示例路径必须替换为实际位置。目标展示后进入执行、验证、审查或完成时，`current-state.json` 要同时提供 `previous` 和 `state`，或按下节提交带前态的增量。无需[跨轮状态核对](#跨轮状态核对)时才可单独传当前状态。`final-input.json` 必须使用完整的回复输入结构，需要跨轮检查时必须附上 `previous`。无需持久记录时优先用宿主支持的标准输入传递同一 JSON（`--state -`）。使用 `--json` 前必须确认输入较短且能够正确引用。禁止将长正文拼成多层 Shell 转义，或为调用强行新建记录文件。工具拒绝时必须说明实际限制，禁止换用其他写法绕过拒绝。任何调用方式都必须遵守 `next`、`final`、`begin` 原有执行时点和失败关闭要求。

### 复用已有状态

普通讨论和授权更新使用最近一次实际受检状态作为 `previous`。以本轮新状态重查成功后，后续核对使用这次通过的快照。首次开工和续签使用[执行前态规则](#首次执行的确认顺序)指定的快照。

恢复时已有同一任务在本次变化前的最后一份有效完整状态，可以将其作为 `check`、`next`、`begin` 或 `final` 的 `previous`，只提交实际变化。可用 `--previous-state` 读取获准保存的完整状态文件，也可在输入中提供 `previous` 快照对象。增量输入必须使用由变更对象组成的数组 `changes`，禁止同时提交完整 `state`。下面的输入适用于 `wait_tool` 等待的唯一操作已成功返回的情况。

```bash
python3 /absolute/path/task-driver/scripts/workflow_control.py next \
  --previous-state /absolute/path/verified-state.json --state -
```

```json
{
  "changes": [
    {"path": ["operations", 0, "status"], "value": "succeeded"},
    {"path": ["operations", 0, "evidence"], "value": "实际操作回执的位置"},
    {"path": ["status"], "value": "continue"},
    {"path": ["next_action"], "value": "核对原操作返回的结果"},
    {"path": ["wait_reason"], "remove": true}
  ]
}
```

`path` 必须从顶层开始，使用字段名和从 0 开始的列表下标。必须先核对下标对应的实际步骤或操作 ID。设置或替换指定位置的值必须用 `value`，删除已存在的对象字段必须用 `remove:true`，增删列表条目必须替换整个列表。变化按顺序应用，中间路径必须已存在。`final` 必须在输入外层提供 `draft_reply`。讨论阶段还必须在同一层提供 `discussion_handoff`。

脚本先验证旧快照结构，再用合成后的完整状态执行原有跨轮、执行回执和回复检查。必须复用仍有效的来源和观察，据实更新受影响的来源、旧等待依据或失效回执，显式移除需要清除的字段。需要读取合成结果时可加 `--emit-state`，调用方必须按原规则处理成功输出的 `state`。`begin` 返回的 `state` 是实际检查过的执行前状态，新回执另行返回，必须按[回执记录规则](#首次执行的确认顺序)保存。脚本只读。缺少有效快照时必须传入完整状态，禁止为使用增量模式重造“已验证”快照。

### 首次从讨论转入计划

讨论收口必须遵守[主控入口](../SKILL.md#接到任务后的第一步)。状态检查记录该流程实际发生的事件，并按以下规则填写输入和处理返回结果。

1. 普通问题按当前依据和依赖核对。影响本题的事实先查，再用 `decision` 交接，整体覆盖可以尚未完成。收到答复只更新实际覆盖项，继续可做的工作。觉得没有下一问时，回到原始目标和最新完整要求复盘全局。仍有待决项时禁止请求结束讨论。用户明确要求草案且正文仍有缺口时，可按当前计划请求交付标明缺口的讨论稿，并遵守[讨论最终回复](#讨论最终回复)的交接要求。
2. 复盘覆盖通过且没有必要待决项时，使用当前 `next` 或 `prepare` 返回的结构引用 `coverage_scope_ref`，提交 `coverage_checked:true` 与 `discussion_coverage:{scope_ref,source,findings}`。`source` 和 `findings` 都填非空文本。`source` 指向实际原始要求和后续来源，`findings` 可用多行文本逐项写明重要结果如何交付和验收、关键例外和待查处置。目标、适用要求、决定或关键材料变化时重查受影响证据，再取得当前范围引用。只在状态基线中登记会改变计划的事实来源，等待和普通回合不使覆盖失效。证据齐备时 `next` 返回 `request_plan_transition`。 首次发送这道问题前，当前状态保持 `continue`，`next_action` 记录待发送的收口问题；不得预填该问题的 `wait_evidence` 或 `discussion_closure_question_source`。`final` 成功后直接发送已核对的正文，不在发送前追加一次“已送达”的状态写入。必须用 `plan_transition` 实际询问用户是否结束讨论并开始展示正式计划和验收目标，发出后必须停在讨论阶段等待答复（`phase:discussion`、`status:wait_user`，`wait_reason` 说明正在等哪个决定）。`wait_evidence` 和 `discussion_closure_question_source` 必须引用同一个实际发出的问题。等待期间必须沿原状态续接，插问答完可回到同一个收口问题。开场要求计划、要求直接实施、回答单项或补充材料时，必须仅更新对应意图或讨论内容，禁止登记为收口答复。
3. 必须取得用户针对这道收口问题的明确肯定答复，并核对范围与决定仍然有效，再记 `discussion_closed:true`。`discussion_closure_question_source` 必须指向实际发出的问题，`discussion_closure_source` 必须指向用户对该问题的肯定答复，两者必须来自不同消息。用户继续讨论或新信息使原问题失效时，必须立即清除旧收口问题和待答引用，处理受影响事项，并按当前范围重新收口。主控必须对照对话核对问题是否实际发出、答复是否同意当前范围，脚本只核对结构。
4. 调用 `next` 时必须同时传入问题发出后的实际待答状态 `previous` 和收到答复后的实际 `state`，两者可从上下文恢复。检查器核对待答问题的引用及前后影响方案的决定。首次展示必须有有效的收口问答。取得 `present_plan` 后必须进入 `planning`，并在同轮展示正式计划和验收目标。禁止在收口确认前展示正式计划或验收目标或开始执行。展示后仍必须另行取得针对已展示内容的[执行确认](#首次执行的确认顺序)。旧计划需要补齐目标时，`previous` 必须保留实际展示过的旧计划及来源。明确暂停、任务到此结束或已有结果满足任务时，必须按[相应交接](#讨论最终回复)处理。

首次展示正式计划前，即使草稿已写好，`plan.presented` 也必须保持 `false`，目标也必须保持未展示。必须使用真实状态调用 `next`，取得 `present_plan` 并按[正式计划正文检查](#正式计划正文检查)校验后再发送正文。禁止将即将发送的“本轮最终正文”填为已发生的 `evidence` 或 `wait_evidence`。首次计划和目标实际送达后，按[退场规则](subagents.md#讨论审查员)关闭讨论审查员。登记已送达的计划及目标时，从 `state` 移除活动的 `discussion_reviewer`，以新的 `discussion_reviewer_change_source` 引用实际退出依据。下例是用户已明确肯定收口且正式计划仍未发出时的 `state`。必须用实际决定和消息来源替换示例，禁止把空决定列表当作自动闭合。

```json
{"task_id":"当前任务","phase":"discussion","status":"continue","next_action":"核对收口答复后展示正式计划和验收目标","decisions":[],"plan":{"presented":false},"coverage_checked":true,"plan_requested":false,"discussion_closed":true,"discussion_closure_question_source":"实际发出的收口问题消息","discussion_closure_source":"用户肯定答复的消息","gates":{"plan":null,"goals":null,"execution":null,"subagents":null}}
```

必须在正文实际发出后，才按可核实的送达事件或下一轮对话记录更新展示来源。宿主发送正文后无法再调用工具时，必须保留待同步，并在下一次自然续接时补齐，禁止额外索取用户回复。修订旧计划时必须保留真实历史和版本对应，禁止清空 `presented` 或删除来源来绕过变更核对，禁止把尚未发出的新增内容写成已展示。

脚本未运行、执行失败、输入不完整或结果无法解析时，必须停在当前阶段，按[主控失败处理](../SKILL.md#不可短路主控)记录状态并停止执行、子代理和交付动作。禁止自行把字段填为已通过。主模型可在明确说明限制后按主控规则人工核对讨论和只读调查，禁止以人工核对继续上述已停止的动作。

### 状态字段

状态必须包含 `task_id`、`phase`、`status`、`next_action`、`decisions`、`plan`、`coverage_checked`、`plan_requested` 和 `gates`，执行前必须另有 `goals`。`wait_user`、`wait_tool`、`blocked` 和 `paused` 均须在 `wait_reason` 写明实际原因。

决定项必须记录稳定 `id`、主题 `subject` 和 `status`。`decided` 和 `delegated` 必须有实际决定 `value`。这两类和 `excluded` 都必须有 `source`。生成入口会自动展开来源。手工调用 `next` 时，前后快照都要按原文件和行范围把 `source_ref` 展开成含消息编号和原话的 `source`（如 `U3：原话`，变更引用的 `meaning_revision` 填 `U3`），不能直接传入 `inspect` 读回的原始记录。已获委托而模型尚未作出决定时，必须保持 `pending` 并保留委托来源，由模型落实。`pending` 可省略 `value`。用户只回答一部分时，必须仅更新实际覆盖的决定。填写前必须核对对话和材料，无法恢复的事实必须保留未知，禁止猜测。

计划与目标的 `presented` 和 `evidence` 必须指向实际展示对应内容的消息。旧表列有目标、验收结果已送达，都不能单独证明此前展示过计划和目标。首次同轮正式展示时，计划与目标必须共享同一个 `presentation_id`。局部调整必须分别保留原展示和增量展示的可追溯引用，禁止把未展示过完整原文的增量当作首次完整展示。准备草稿前可以省略 `goals`。正式送检（含补齐）必须传拟展示的 `plan.steps` 和 `goals.included`，不得提前标记已展示。进入执行时必须填写 `goals`，如 `{"presented":true,"evidence":"实际目标展示来源","presentation_id":"计划展示消息"}`。除下述免计划收口外，`goals.presented:true` 必须对应 `plan.presented:true`。禁止仅展示目标或拆轮首次展示两者。除该例外外，`plan.presented:false` 而目标已展示属于结构错误，必须回到计划展示处理。

`plan_required:false` 必须仅用于无需进入正式计划阶段的收口，如已有结果满足任务。该例外缺少计划展示时，`plan_waiver_source` 必须记录“已有结果满足任务”的实际来源。已有计划但展示记录缺失时，保留原任务并追查原记录，不能改用免计划收口。`plan_requested` 必须记录当前待处理的明确计划请求，用于跟踪草案及交付。计划请求与授权必须分别保留来源。收到「讨论完给我计划」时，必须记为后续交付要求，当前仍按[收口规则](#首次从讨论转入计划)推进。

`plan_request_source` 必须使用能唯一标识该次请求的实际消息引用。同一请求的草案已实际交付时，`plan.draft_for_request` 必须填写完全相同的请求引用。有依据确认旧草案不对应当前请求时，`plan.draft_not_for_request` 必须填写当前请求引用，禁止编造无法恢复的旧请求来源。新草案实际交付后，必须更新草案证据和 `draft_for_request`，并清除对应的 `draft_not_for_request`。禁止预记交付。引用差异可能来自书写方式，未确认关系时脚本返回 `verify_plan_request`。必须先核对对话再更新，禁止推定已送达或重复提问。确实无法判断时必须保留未知，禁止假称已核实。

编号计划必须写入 `plan.steps`。每项必须有稳定 `id`、`action` 和 `status`，状态必须使用 `pending`、`in_progress`、`done`、`blocked` 中的值。`done` 必须有实际证据，`blocked` 必须说明原因。必须按列表顺序推进，禁止以重排改变推进顺序。一个计划最多允许一个进行中步骤，前项未完成时禁止将后项标为 `done`、`in_progress` 或 `blocked`。默认收口时全部步骤必须为 `done`。

跨执行、验证、审查阶段也必须按同一顺序推进，禁止从 pending 直接跳到 done。全部步骤为 `done` 时，`next` 返回 `steps_complete`。主控必须进入验证与审查，禁止继续用 `next_action` 做未列入计划的新业务动作。

业务执行入口须有 `analysis_complete`、`analysis_evidence`、`discussion_closed`、`discussion_closure_source`、`execution_scope`、`execution_begun` 和 `execution_receipt`。执行范围记录 `allowed_paths`、`step_actions`、授权来源 `source` 与 `subagent_policy`。新范围的 `allowed_actions` 使用获准步骤 ID，`step_actions` 以步骤 ID 为键。脚本检查 ID 关联；映射中的动作说明可自然表述，由主控核对其含义和权限。旧 `execution_scope` 缺 `step_actions` 时，主控对照原授权语义核对 `allowed_actions`，通过后在范围内填 `actions_reviewed:true`。策略记录执行分派 `execution: as_needed | disabled`、独立复核 `review: enabled | disabled` 和适用的 `restriction`。App、H5 的执行分派保持 `disabled`。独审范围受限时，在 `subagent_policy` 记录真实 `restriction`。仅授权代码审查时填 `code_only_source` 对应 `gates.subagents`。只准复核部分验收条件时用 `review_conditions` 映射目标 ID 到获准条件 ID 列表，只列获准项。两种限定互斥，均由开工回执绑定限制原文、范围和选择来源。不得从一般只读要求推断用户禁止证据核对。仅改变独立复核时更新 `gates.subagents`，沿用有效业务授权。执行范围实质变更必须使用新的 `execution_scope.source`，含分派权限的实质变化。

步骤增删、重排或动作含义变化时，记录 `plan_revision_source`。要求、决定、计划步骤或验收目标的含义变化时，在对应行的 `meaning_revision` 填新来源 ID。任务目标实质变更时更新状态的 `goal_revision` 为新来源 ID。等义表述沿用原版本、有效复核、进度和授权。执行开始后改变范围或跟踪方式时还须记录 `execution_reset_source`，将 `execution_begun` 恢复为 `false` 并按本节重新运行 `begin`。

### 首次执行的确认顺序

授权选项先在 `continue` 下送检，实际发出后才登记 `wait_user`。计划及目标内容已确认、进入授权环节后，检查主线 `wait_user` 必须带实际 `previous`，含插问或临时范围解除时。缺前态先恢复。当前仅限只读、局部任务或限制范围时不进入开工选项交接，单态结构检查不证明授权或历史变更。解除限制或更新选择须核实原始等待和真实前态，禁止先加限制跳过检查再当成有效授权。真实等待时用 `next` 保持等待，不重发。从内容确认转入授权、只答一项或全部答完时，都要清除已失效的等待并重算下一步。已实际补问的等待须引用新问题。

计划与验收目标已实际展示且内容确认齐备时，`next` 返回 `authorization_missing` 和 `authorization_options`。两项都缺时展示三个实际可选方向，只缺开工或复核时只询问该项。复核待发选项时，确认开工项覆盖完整计划直至交付。采用宿主目标时必须明示复用或创建目标；已有有效降级确认时按实际跟踪方式展示。只补复核设置时沿用原执行授权。将本轮 `draft_reply` 和顶层 `semantic_review` 传给 `final`，注明 `reviewer`（主控自检用 `main`，真实独立复核用 `independent`）、复核依据 `source`，通过后填 `status:pass`、`actual_reply_reviewed:true`。复核 `target:authorization_options`、`authorization_options` 与 `next` 返回的选项清单一致，以及 `checks.options_match_text` 和 `checks.authorization_boundary_preserved`。仅在适用规则强制独审且仍缺复核选择时，核对正文已说明缺少独审证据只能交付阶段结果，再填写 `checks.required_review_completion_limit`。适用规则强制独审时，从确认该规则起把来源记在状态顶层 `independent_review_required_source`，仅列入需求清单不足以传递该限制。调用 `begin` 时把同一来源带入 `execution_scope.independent_review_required_source`，开工前核实回执已保留。完成前仍须核对实际独立审查证据。

首次 `begin` 必须提供 `authorization_evidence`，以 `execution` 和 `subagents` 为键。每项填写 `source`（与对应 `gates` 一致的实际用户消息定位）、`answer`（完整用户回应）及模型根据上下文判定的 `decision`。明确授权当前展示版本且允许现在开工时，`execution.decision` 填 `start`，复核分别用 `enabled`、`disabled` 或 `delegated`。用户用数字回答时回查实际已发选项和附加条件后按同样方式判断。只回答一项时继续询问仍缺的决定，两项确实来自同一条消息时共用同一来源，完整答复只在 `execution.answer` 保存一次，`subagents` 保留来源和决定。主控核实该消息确实支持两项决定及全部限制，有冲突时不得开工。首次与续签均核对同样的证据字段。旧快照可指向已有且仍适用的原问答，缺字段从原问答补齐。只有实际证据不足时才补问缺项。

首次 `begin` 的 `previous` 必须使用用户同意执行前的实际展示状态（`planning` 或 `goals`），其中计划和目标必须已实际送达。该快照须通过前态结构检查，缺失授权记录或其他必需字段时先恢复。必须通过现有对话状态保留或从可见消息恢复该快照，直至获得执行回执。当前状态的计划步骤、目标范围和展示来源必须对应同一版本。`gates.execution` 必须引用展示后用户明确同意启动的实际消息。禁止把开场请求、讨论收口答复或助手展示消息登记为执行确认，禁止用同一个当前状态填写 `previous` 和 `state`。无法核实历史时，必须按当前阶段补齐实际展示或执行确认。本轮仍限定只看方案或只读时，禁止签发执行回执。`scope_limited`、`local_only_read_only`、`read_only` 如填写须为布尔值，当前任一为真均阻止开工、续签、受阻时推进业务动作和正常推进执行步骤，仍允许只读验证与审查。核实用户解除限制后再更新当前状态，保留历史原态。

变更计划、要求或目标并沿用部分确认时，从首次登记变更（含等待状态）起在 `impact_review.retained` 列出继续有效的 gates 键名，在 `impact_review.reason` 说明实际影响和保留依据。不能沿用已受影响的确认。更改执行范围时，即使原编号步骤不变，也必须先在修订计划中展示范围变更，再取得针对新范围的执行确认。展示和授权分别引用新事件。不能拿此前的内容确认、旧展示或旧开工消息续签，给旧编号换注释也不行。仅更换目标跟踪载体，且计划、目标和执行范围均未变化时，续接可以复用更换前已取得的有效执行确认。

`execution_receipt` 是实际 `begin` 返回的结构化引用，只保存 ID、版本引用、授权来源、权限及跟踪引用等结构字段。首次或重新开工成功后，下一次 `next` 的 `previous` 使用本次 `begin --emit-state` 返回的 `state`（尚未登记回执）。在它的副本中填入 `execution_begun:true` 与新回执作为当前状态。计划、目标、权限、确认或跟踪方式实质变化时，按实际前态重新运行 `begin`。旧版回执须依据原 `begin`、原确认与实际宿主来源补录后恢复，同一授权仍有效时沿用。证据不足时按既有执行入口补齐，禁止凭旧回执外观补造授权或进度。

旧任务开工回执已为对象、当时选项确实限制独审却未建立范围索引时，先从原始选项和实际选择恢复上述 `subagent_policy` 限制。用下述 `recover-receipt` 入口保留原回执，`recovery` 除原有字段还需 `original_option_source`（实际旧选项来源）和 `selection_source`（原 `gates.subagents`）。在原执行中状态补录，使用返回状态继续，保留 `review_scope_recovery` 和原始依据。只能补录当时已有的限制，禁止据新报告倒推，禁止覆盖已绑定的限制或修改其他授权。原授权无此限制时必须按原范围复核。

旧版字符串回执恢复使用 `workflow_control.py recover-receipt --state -`。顶层只有 `state` 和 `recovery`，宿主复核属于 `state.host_review`。传 `{"state":旧执行状态,"recovery":{"task_id":"原任务 ID","begin_source":"原开工回执位置","grant_and_progress_verified":true}}`。先回查原开工记录、当前授权范围、已做步骤和对应产物，补录原答复、动作核对及宿主读回。仅确认授权和进度仍适用时才填 true。保留原始记录，用返回的 `state` 接续原位置，暂停、等待、失败仍按原状态处理。变更范围须另走变更流程。缺少原开工证据时不得自行补发。

首次 `begin` 禁止提交已完成或进行中的步骤。重新 `begin` 时，必须使用变更前最后一份有效执行快照作为 `previous`，保留原回执供核验，并在当前状态填写新的有效授权与重置来源。禁止沿用旧回执执行。继承进度前，必须核实原执行有效且属于同一任务，并按原步骤 ID 核对动作含义、状态与证据是否仍然适用。还必须反向核对原已完成步骤，编号和动作未变时禁止退回待办，即使计划展示来源已更新。原操作仍在运行或结果未知时，必须先核实原操作并保留同一操作的结果回执。必须取得新执行回执后从剩余或进行中步骤继续，禁止清零已完成部分。

执行阶段使用 `local_only:true` 时，必须另填 `local_only_source`，保留用户明确授权的局部动作来源。持有执行回执后若仅授权局部核对既有证据，须同时提供上述局部来源和只读标记，不能沿用原步骤写入。旧宿主目标失效后仍需核对既有证据时，只读核对必须标记 `local_only_read_only:true`。禁止借局部动作绕过步骤和完成门槛。

### 分析阶段协作检查

目标确认并建树读回后，主控在分析态顶层填 `analysis_collaboration`，如 `{"complex":true,"reason":"多个入口共用状态且存在相反约束","capability":"subagents","decision":"pending"}`。能力按现场填 `swarm`、`subagents` 或 `none`。分析态 `next` 返回 `analysis_mode`。`assess` 是补判，`solo` 由主控自行分析，`ask` 只发协作询问，`swarm` 或 `subagents` 才按[协作规则](subagents.md#并行分析与交叉验证)启动。

- 实际发问后，用已检查的分析态作 `previous`，填 `status:wait_user`、`wait_reason`，在顶层 `wait_evidence` 与协作项的 `question` 引用同一条实发问题。先用 `next` 读回等待。摘要可写时也可用 `prepare` 保存此分析态，按正常规则提供 `record_revision`、`turn` 和 `patch`，读取返回的 `state` 和摘要。此时不生成讨论正文。
- 收到明确回复时以等待态作 `previous`，清除顶层等待，协作项保留 `question`，补 `goal`（当前目标）和 `source`（实际用户答复），已有 `goal_revision` 时一并保留。将 `decision` 改为 `enabled` 或 `disabled`，先在分析态检查。后续同一方式、目标和确认记录可按真实前态沿用。目标或方式改变时重新判断，需协作则重新发问等待。脚本核对记录及关联，实际送达和答复语义仍由主控核实。
- 新建任务离开分析时，必须传最近已核对的分析前态，并保留同一份已处理的协作记录。简单目标或没有代理能力也要保留判断，由主控独立推进。正在等待、记录缺失或直接跳到讨论都须先恢复原态。已在讨论或后续阶段的旧任务沿用原记录。

禁止把 `next_action` 写成业务写入。执行前的查证按当前环节继续。旧状态中的 `local_only`、`local_done` 和 `scope_limited` 不构成讨论停止条件。读取旧记录时清理无效的停止标记及其来源，按现有决定和权限重算下一步。

### 目标回读与转接

独立登记 `goal_tracking_mode: host | markdown | conversation`、`plan_tracking_mode: plan | markdown | conversation` 和稳定的 `goal_tracking_source`。两路都在本地时使用同一载体。所有模式都要有 `goals.local_goal_id`。宿主或用户确认的方式保留 `goal_tracking_confirmation_source`。宿主必须有实际的非空文本 `goal_tracking_host_receipt`。完整路径另填实际 `goal_tracking_host_id` 和真实正文 `goal_tracking_host_readback`。结构化回执可用原始 JSON 文本保存。原生写入回执按[写入前预检及回执](#原生目标写入前预检及回执)登记。本地目标必须有`goal_tracking_fallback_reason` 和 `goal_tracking_fallback_evidence`。符合[无损转接条件](execution.md#宿主目标工具协议)时用 `tracking_transfer` 代替新增确认，分别填目标的 `from_mode`、`to_mode` 和计划的 `from_plan`、`to_plan`（首次从 host 和 plan 起算，未变化的一路填相同值）、`reason:unsupported|unavailable|restricted`、实际告知位置 `notice`、同一事件记录中的通知序号 `notice_index` 与首次转接序号 `transfer_index`（按原消息和工具事件发生顺序从零计，通知必须在前，对话跟踪以实际展示为转接）、原 ID 与进度证据的保存位置 `preserved_state`、`lossless:true` 和 `conflicts:[]`。每次切换用新的真实通知，按同一份事件记录核对时序和原授权，禁止以缺授权或不可确定的结果转接。跟踪方式为 `unavailable` 时禁止进入执行。仅换载体沿用业务授权并按上文续签。

完整读回的 `host` 模式按真实工具设置 `goal_tracking_host_kind: aggregate | task_list`。将创建、查询或更新实际返回的宿主 ID 与正文保存到 `goal_tracking_host_readback`（如 `[{"host_id":"实际 ID","objective":"实际读回正文"}]`）。任务列表 ID 各不相同，主宿主 ID 对应其中一项。每次实际读回后主控都逐项对照已确认的验收条件，填写顶层 `host_review` 的 `mapping`、`result`、`differences` 和 `conflicts`。映射是宿主 ID 到目标 ID 数组，聚合一条覆盖全部，列表每条对应一个目标。`differences` 用非空字符串概括实际差异，无差异也如实说明。等义填 `result:equivalent` 和 `conflicts:[]`；发现冲突时记录依据并先处理，禁止按等义推进。实际读回保留于原字段，复核只记映射和结论。旧记录从真实返回补录，不为补录重建目标。

旧宿主目标已有替代记录但无法同步时，按当前范围核对既有结果、执行只读审查和业务收尾。范围变化使原回执失效时，保留原 `begin` 的有效授权引用 `prior_execution_authorization`，核实同一任务及原操作来源。不得据旧授权开始写入或派发执行代理。任务列表的替代例外仅适用于与实际旧目标含义一致且有替代记录的条目，使用 `replacement_goal_ids` 指向现行验收项，纯删除使用空数组；其余条目仍逐项复核。

主控须语义核对每个 `independent_action` 确属当前授权，并显式填写顶层 `independent_action_reviewed:true`。等待用户或工具时，只能采取 `read_only_scope.allowed_actions` 覆盖的只读动作，并标记 `independent_action_read_only:true`。非只读独立动作须满足执行入口、当前授权和有效回执，`independent_step_id` 必须是当前可执行步骤 ID。

进入验证或审查时必须按事实显式填 `execution_occurred`。已实施填 `true`，仅取得 begin 不代表已实施。若 `execution_occurred:false`，必须显式设置 `read_only:true`。缺少该标记时必须按执行入口未完成处理，禁止借已有结果直接写报告或业务产物。

### 清单建立与同步

按[宿主目标工具协议](execution.md#宿主目标工具协议)先核对授权、冲突和实际能力。目标与计划均可用时保留各自的回执，不以一项替代另一项。用户清除目标后保留 `goal_deleted_source`，只有新的明确重建请求才能填写 `goal_recreate_source` 并恢复 host。再次删除时将上次重建请求的消息出处顺序追加到 `goal_recreate_history`，清空当前重建来源，续接保留历史，不能重复使用。转接不替代创建授权。执行前另交以下两项。先核实并记录，再通知、建立、读回，最后 `begin`。按同一事件序列从零编号，禁止用假序号占位。

1. 顶层 `tracking_checks` 依次列实际未能使用的能力。目标非 host 列 host，计划非 plan 列 plan，任一路使用对话或双原生但不能持久化时再列 markdown。无需降级且已持久化填空数组。用户明确限制某一路时按 restricted 引用原要求，不把缺少授权当作限制。每项填 `mode`、真实操作或约束出处 `source`、具体原因 `reason`、`result:unsupported|restricted|unavailable`、事件序号 `index`。同一份能力清单能证明多项时可同序，但必须分别评估；最后一项早于自动转接通知。Markdown 受限须有实际写入限制或失败依据。可修复错误先处理，缺授权、未知结果不能列作不可用。
2. 顶层 `tracking_receipt` 填计划载体 `mode`（等于 `plan_tracking_mode`）、实际更新或展示位置 `source`、事件序号 `index` 和核实后的 `readback`。首次回执不得早于转接。同载体进度变化须用严格递增的事件序号及新的实际事件出处，保留原转接顺序和稳定的 `goal_tracking_source`。原载体、授权及结构未变时不重复开工。旧版单路记录如保留有效的结构化开工回执，可按旧格式证明此前进度，不得用它代替本次检查。旧版 host 补齐原生计划和缺失的本地 ID 时保留目标授权和原回执，重新 begin。旧版 markdown、conversation 的原计划载体就是该模式，未换载体时保留原转接记录，按当时来源补齐计划字段。切换时按原实际载体填写 from_plan 并重新告知。旧任务缺证时从实际记录补齐，不能虚构历史，必要时重新检查并同步当前进度。

用户指定原生 Goal 时，从实际消息登记 `native_goal_request_source`，续接保留。完整读回路径在首次同步 Plan 前登记 `native_goal_handoff`：`query_source`、`query_index`、`query_result: matched | empty`，`action: reuse | create`、`action_source`、`action_index`，`readback_source`、`readback_index` 和 `status: active`。同一次查询已经读回匹配且处于执行中的目标时，复用和读回可引用同一事件。创建必须在查无目标之后，创建后的独立读回必须在 Plan 前。切换时保留失效交接证据到原记录，只把当前路径的有效交接写入当前状态。

提交指定原生 Goal 的交接或新的本地降级回执时，`goal_plan_start` 的 `index` 和 `source` 必须引用本次交接中的首次计划同步，即使它早于 Goal 就绪也须如实登记。发生降级转接时同时保留首次告知的 `notice_index`。转接必须早于首次原生 Plan 同步，两路在同一个本地载体同时建立时可用同一事件。后续 Plan 更新只更新当前 `tracking_receipt`，连续使用同一目标载体时沿用原 `goal_plan_start`，禁止用后来的清单同步覆盖首次事件。

首次或改用本地目标载体，先为 host 检查填 `goal_evidence`，引用实际事件。按原因选择一种形式：

- `kind: discovery` 对应 `unsupported`。`inventory` 和 `inventory_index` 引用按名称、命名空间和 schema 核过的当前实际工具目录。`discovery` 填 `result: no_matching_tool | no_discovery_entry` 及随后独立核实的 `source`、`index`。有延迟加载或专用发现入口时实际尝试，确认不存在该入口时引用实际宿主说明或配置。禁止把一次搜索登记到两处。
- `kind: operation` 对应 `unavailable | restricted`。填实际失败的 `operation: query | reuse | create`、`receipt`、`operation_index`，再填 `followup` 的 `result: unavailable | restricted`、`source`、`index`，引用随后实际读回、按 schema 恢复或核实其它原生路径的结果。状态未知、已有目标冲突或仍能恢复时暂停。
- `kind: restriction` 对应 `restricted`。宿主限制须覆盖原生目标管理，填 `authority: host` 和 `scope: native_goal_unavailable`。用户明确排除原生目标时填 `authority: user` 和 `scope: native_goal_disallowed`。`restriction` 引用实际适用的限制。只有单项操作受限时先实际核实其余路径；未获创建授权时单独等待授权。

新降级的取证要求（预检和新开工均核对）：

- discovery 和 operation 在 `goal_evidence` 填当前会话标识 `context_id` 及 `routes`。后者按 `direct`、`deferred`、`alternate` 分别记录直接工具、延迟发现、[其他原生入口](host-capabilities.md#其他原生入口)。每项填同一 `context_id`、实际 `event_id`、不晚于 host 检查的 `index`、`result: absent | restricted | unavailable`（无入口、确认受限、调用失败并经核实不可用）。各路引用须不同，同一宿主输出覆盖多路时分别定位到对应结果。同类多入口逐一核对后引用汇总事件。任一可用就走原生，未知、仍可恢复或缺证时停在交接。
- discovery 的前两项事件分别对应目录和发现序号，引用不同事件。实际调用失败走 operation，`operation_event_id` 和操作序号对应失败项，`followup` 补同一 `context_id`、独立 `event_id` 及 `goal_state: empty | not_reusable`，不得复用任何失败事件，在所有失败之后核实无目标或确认无法复用且无冲突。仅查空不能证明不能创建。
- restriction 中宿主明确限制整项能力时附当前 `context_id` 和宿主 `event_id`，单个入口缺席或失败不能当作整项限制。用户明确禁止时引用原消息，无需尝试被禁止的操作。Codex 提供 `CODEX_THREAD_ID` 时，预检和首次开工会将其与 `context_id` 对照；其他环境使用可定位当前会话的真实标识。事件标识可用可定位的真实回执位置，禁止用自行编写的结论替代。脚本只核对结构、关联和顺序，主控必须回查对应原始输出及适用范围。

先传 `task_id`、`goals.local_goal_id`、拟用 `goal_tracking_mode`、实际 `tracking_checks` 和本次预检的 `goal_fallback_check_index` 到 `python3 scripts/workflow_control.py goal-fallback-check --state -`。指定原生载体时同时传 `native_goal_request_source` 和 `goal_fallback_authorization_source`，后者引用用户已有的条件降级许可或本次明确答复。仅授权实施或创建目标不能替代指定载体的变更许可。保留实际返回的 `goal_fallback_receipt`；主控仍须回查真实事件和用户许可，才可告知、转接及同步执行计划。新的本地 Goal 跟踪必须把同一回执交给 `begin`。旧任务如持有有效开工回执且目标载体、ID 和实际降级依据沿用，续签兼容旧格式。

将当前状态传给 `python3 scripts/workflow_control.py tracking-draft --state -`。返回 `checklist` 和规范化 `draft`，后者含 `local_goal_id`、按原序的 `steps`（id、action、status 和已有 reason、evidence、meaning_revision）、按目标 ID 索引验收条件的 `targets`。只使用安全证据引用。草稿不证明实际送达。核实真实载体及实际进度后按此结构填 `readback`，不把清单勾选当作目标验收。所有模式开工前都要实际展示完整的 `checklist`，将实发正文填入 `tracking_receipt.message`，回查真实送达位置。任一路使用对话时，后续每次同步也需提供实发正文。各模式另有以下要求。

- `plan` 另填 `tool_receipt`，填实际成功回执文本。工具成功只返回空对象时保留 `tool_receipt: {}` 和 `success: true`，按 source 回查实际提交的完整列表和成功事件。不能独立查询时明确说明，不能将内部快照称作宿主读回。
- 任一路为 `markdown` 或双原生且能持久化时，在原有受控摘要执行下列命令，标准输入为 `{"record_revision":当前整数版本,"state":当前状态对象}`。先用 `inspect` 核对任务与版本。原生计划仍要保留其工具回执，不能把摘要写入当作原生更新。摘要与执行状态的 `task_id` 必须一致，不得回退未变的已完成步骤。调整已完成内容先核实计划修订来源，旧证据保留在 `progress_history`。命令在同一版本保存主状态和派生清单，沿用并发保护。首次同步时，摘要尚停在讨论的，传入实际已送达计划与目标的上一受检快照 `previous`。得到 `begin` 回执后，用 `progress` 写回回执再领取第一步。旧摘要若主状态与清单冲突，`inspect` 返回 `repair_state`。从同一任务的原始检查事件找回与清单一致、仍有效的 `recovered_state`，并用 `recovery_source` 引用实际来源。恢复后照常续接，不按清单反推授权或验收。将返回的绝对路径 `summary`、新版本 `revision`、`readback` 并入本次实际检查事件的回执，并展示 `checklist`。续接时 `inspect.tracking_sync` 返回磁盘已有的最新读回字段，可结合实际写入回执恢复。主状态中的跟踪回执是写入时已经可核实的事件，不能当成最新写入回执。旧手工摘要按原流程先无损迁移，禁止另建副本。当前开工与检查会复读磁盘，历史状态按当时的回执核对。
- `conversation` 另填 `message`，引用实际发出且包含完整 `checklist` 的正文原文，在对话内同步保留编号目标、状态、证据与恢复点。未实际展示不能用拟发正文替代。

```bash
python3 scripts/discussion_record.py progress --project /project --summary .task-driver/原计划摘要.md --request -
```

步骤、受阻原因、验收目标或步骤证据变化后，先在同一载体同步再检查当前状态。恢复时先核对原清单和最新可用能力。换载体遵守上节转接及续签条件。脚本检查结构、时序和读回一致性，宿主事件真伪、授权及实际含义由模型回查原始记录。

### 原生目标写入前预检及回执

只在[原生目标回执模式](execution.md#原生目标回执模式)适用时填写 `goal_tracking_mode:host` 和 `host_goal_verification:receipt_only`。保留完整的 `goals.included` 和稳定的 `goals.local_goal_id`。沿用通常的讨论收口、计划目标展示、开工与复核授权。以实际消息登记 `native_goal_request_source` 和 `goal_tracking_confirmation_source`。

1. 在 `native_goal_handoff` 填 `context_id`、实际拟提交的 `objective`（`host-draft` 的聚合原文，包含正式和已补录的必要验收条件）、`schema_source`、`readback_unavailable_source` 和 `authorization_index`。会话标识来自当前宿主，Codex 进程提供 `CODEX_THREAD_ID` 时与其一致。schema 引用当前 set 工具定义，无法读回的证据引用已核实的可用入口及其结果。
2. 填 `write_guard:{kind,source,index}`，其中 `kind` 为 `fresh_thread`、`verified_empty` 或 `replacement_authorized`。分别引用实际新建无目标线程的凭据、当前目标为空的可靠证据、明确替换现有目标的用户许可。索引采用原会话实际事件顺序。先从原记录和宿主核实没有仍在运行或结果未知的旧写入。填写 `check_index`，调用 `python3 scripts/workflow_control.py goal-set-check --state -`，提交 `{"state":拟写入状态,"previous":取得执行确认前的实际检查点}`，保存实际返回的 `goal_set_check_receipt`。续签采用实际上一份有效开工状态及新授权，不得反推或重造前态。预检须早于写入，不能用之后的检查补签。保留预检及实际调用的来源，为中断后查证提供依据。
3. 通过预检后按当前 schema 提交这段 `objective`。补 `action_source`、`action_index` 和实际返回的 `receipt_source`、`receipt_index`。在 `goal_tracking_host_receipt` 保存工具原始结构化业务返回的 JSON 文本，只有确认成功的 `{"status":"active"}` 可以进入下一步。缺少独立查询时省略 `goal_tracking_host_id`、`goal_tracking_host_readback` 和 `host_review`。禁止把线程 ID、本地 ID、请求正文或回执伪装成这些字段。
4. 活跃回执早于 `goal_plan_start` 所引用的首次 Plan 同步，随后按原步骤登记两路回执并调用 `begin`。开工回执绑定原生写入证据。续接沿用同一线程、原生回执和首次同步事件；后续 Plan 更新只变更当前计划回执。写入结果不明先查证，不能以本地降级、再次 set 或重新签发预检掩盖未知结果。仅有调用、报错、超时或返回事件位置仍属于结果未确认。任何挂起的原生操作均在现有 `operations` 中保留原事件，并登记 `host_goal_action:set|stop|replace|delete|pause`、`context_id` 和 `index`。移除已解决的旧 set 交接前，操作须保留其调用来源、状态、结果证据和随后独立核实的 `goal_followup_source`、`goal_followup_index`。观察到后续替换、删除或暂停时记录对应动作和证据，续接保留已确认的结果。用户删除仍保留 `goal_deleted_source`。禁止把这些变化当作继续写入或停止当前宿主 Goal 的许可。

### 原生目标完成同步

仅最终正文能交付且发送后无法再用工具时，发送前在原执行恢复点记 `delivery_pending:true`。续接由 `next` 返回 `verify_delivery` 时按[完成同步](state-recovery.md#完成同步)先核实送达。待核实期间不能登记业务完成。

`status:complete` 只表示业务完成。宿主模式另记 `host_goal_completion:pending|unavailable|complete`。通过业务检查后，pending（含普通读回旧记录缺字段）由 `next` 返回 `sync_host_goal`。先核实同一任务、现行授权、目标归属及已有操作，未知结果先查，禁止重复写入。只有实交且验收全部通过才能更新。只补当前仍未完成项，已有成功依据直接核实。按实际结果更新原记录并再次调用 `next`。脚本不调用宿主工具。

- 完整读回模式在最后计划同步后查询当前目标，按原映射核对每个 ID 与正文，在 `goal_tracking_host_readback` 各行保留实际状态（宿主等价完成态统一记为 `complete`，保留原始来源）。全部完成才标记完成，并填 `host_goal_completion_readback`，包含本次 `task_id`、`delivery`（本次 completion_evidence 原值）、独立读回事件 `source`、晚于 tracking_receipt 的 `index` 和 `statuses`（每个宿主 ID 到实际状态的映射）。创建事件、计划同步和送达事件均不能充当完成读回。
- 仅回执模式按下节核实成功回执，不要求独立查询。已取得预检或已发出操作时先核实所处步骤，禁止重复停止。
- 已删除且未获重建授权、目标已失效、带缺口结束时保留原证据，禁止关闭目标。其他确实无法安全同步的情形记 `unavailable` 和 `host_goal_unavailable_source`（实际限制及恢复条件）。`next` 返回业务 complete 时仍须核对返回的 `host_goal_completion`，只有该字段为 complete 才能报告宿主同步完成。目标内容的 `host_goal_sync` 不证明完成状态。

只读、局部或范围受限时不得停止目标。业务已完成但写入受限时，`next` 返回业务 complete 和宿主 pending，恢复权限后再检查。已确认同步成功后发生删除、替换或暂停时，保留原完成记录与成功凭证，另记后续事件，按 `next` 返回的 unavailable 报告当前状态。不得在目标变更后首次补报旧目标完成。使用受控摘要时，通过 `progress` 保存送达标记、同步结果、凭证、当前限制和目标操作事件。续接读回同版状态，禁止仅替换旧快照的版本号。仅保存收尾字段时更新摘要版本，沿用未改变的计划同步事件，不虚构新的计划操作。

### 原生目标停止前预检及回执

原生回执模式完成时，用 `host_goal_completion:pending|unavailable|complete` 记录实际宿主状态。本案验收通过、已实际交付并确认目标归属后，按现有完成口径提交 `status:complete`、`host_goal_completion:pending`、`goal_stop_context_source`（本线程和当前目标归属依据）与晚于最后 Plan 同步的实际 `goal_stop_check_index`，调用 `python3 scripts/workflow_control.py goal-stop-check --state -`。只有取得成功回执才能按实际 schema 调用停止工具。调用前把预检回执保留于 `goal_stop_check_receipt`。

只有实际收到 `{"status":"complete"}`，才将 `host_goal_completion` 改为 `complete`，并填 `native_goal_stop_receipt` 的 `context_id`、`action_source`、`action_index`、`receipt_source`、`receipt_index` 和原始结构化业务 `result`。原始创建回执仍为 active。失败、未知或无法安全操作时保留真实操作记录与 pending 或 unavailable，分别交付实际业务和宿主状态。已删除或已被替换时禁止继续操作旧宿主目标，既有成果仍可依原授权做只读验收或如实收尾。

### 暂停与目标状态

`discussion_question_waiver_source` 必须记录明确暂停或任务结束的实际来源。进入暂停须引用新的明确暂停消息，与旧的范围或免问来源区分。暂停整个讨论时同时填写 `status:paused`、`discussion_pause_scope:discussion` 和 `wait_reason`。暂停期间保留原操作及其结果状态。目标确认前暂停直接停在原处，不建树。主线暂停且有插问时，以 `next` 的实际动作决定处理、等待、对账或保持暂停，不绕过插问恢复主线。已进入讨论且无插问、仅暂停讨论时，`waived` 只免提问。停止业务推进，保留原待决和讨论标题，手工模式用真实前态核对 `next` 的 `paused` 动作，再以 `waived` 交接送检 `final`。生成模式沿用完整读回和生成检查。明确禁止工具或要求停止全部操作时立即遵守，不声称已完成未执行的检查。旧的局部交付标记不得用于免问。

`goals` 必须仅保留当前有效目标。目标变化时，`superseded_goals` 必须保存旧目标原文、`host_id`、新范围来源及 `superseded_by`，禁止把已取代的目标标作当前目标。`host_goal_sync` 必须据实际同步情况记录 `synced`、`stale` 或 `unavailable`，并满足下述宿主 ID 约束。完成时可同时报告业务已验收和宿主目标 `stale/unavailable`。

本地跟踪或原生回执模式下没有可用宿主目标 ID 时，`superseded_goals` 的 `host_id` 可省略、为空或为 `null`，但必须提供稳定的 `local_goal_id`。当前 `goals` 也必须记录同名的稳定 `local_goal_id`。有真实宿主目标时，必须优先保留 `host_id`。禁止伪造宿主 ID。

`host_goal_sync` 为 `synced` 或 `stale` 时，必须仍有非空宿主 `host_id`。无宿主目标时省略或填 `null`。只有已登记被替代目标且无法同步时才用 `unavailable`。回执模式原目标没有宿主 ID 时，被替代且无法同步使用 `unavailable`；原回执不能支持 `synced` 或带宿主 ID 的 `stale`。禁止声称宿主目标已同步。

目标展示时，`goals.included` 必须仅包含 `kind:changed`（改动直接结果）或 `kind:associated`（直接关联结果），每项必须有 `id`、`criterion` 和 `source`。`goals.excluded` 每项必须有 `id`、`item` 和用户 `source`。`goals.evidence_map` 必须按当前 `included` 的 `id` 保存[证据记录](verification.md#执行验证)列表。例如 `{"G1":[{"kind":"tool","source":"本次测试原始输出或可回查工具事件","subject":"实际被测构建或版本","action":"实际输入和操作","observed":"明确输入下的实际断言结果","product":"当前构建标识","result":"pass"}]}`。旧字符串引用可用作查证线索，必须从实际来源核对并补录，禁止只换格式。默认完成时，每个 `included` 必须有结构化证据。完成前按[实际交付](verification.md#执行验证)记录 `current_product` 及 `completion_evidence` 的 kind、source、product。按用户要求结束且缺少该记录时，相关目标必须列入未验证。禁止在 `evidence_map` 中使用 `excluded` 或未知 ID。证据来源、测试覆盖及版本的真实性和适用性必须由验证和审查核对。

`goal_scope_baseline` 必须保存最后一次已确认目标的 `included` 与 `excluded` 快照。初次展示时，必须建立与当前目标一致的基线。目标临时为 `presented:false` 时必须保留旧快照。用户变更范围、取得实际来源并记录 `superseded_goals` 后，必须把基线更新为新范围。跨轮核对必须遵守[跨轮状态核对](#跨轮状态核对)。

需要正式计划的任务必须确认计划和验收目标，并至少到达验证阶段才可完成。缩小交付范围时按新目标核对这条链路。完成时默认必须使用 `completion_basis:evidence`。用户明确要求结束且仍有未验证 `included` 时，必须使用 `completion_basis:user_requested`，填写 `completion_request_source` 和 `completion_report`（`verified_goal_ids`、`unverified_goal_ids`），在 `unverified_goals` 中逐项记录 `id`、`item`、`reason` 和 `impact`。若仍有未完成步骤，还必须在 `unverified_plan_steps` 中逐项记录 `id`、`action`、`reason` 和 `impact`，并如实报告“业务已按用户要求收口”及仍未验证的内容。用户要求变更目标时，必须先更新 `included` 和 `excluded`，记录新目标的实际来源，并保留 `superseded_goals`，禁止直接沿用旧目标完成。旧目标缺少新字段时，脚本返回 `repair_state`，必须先[迁移目标结构](state-recovery.md#引用与展开)，禁止省略 `goals` 后完成。

以下是结构示意，必须按实际对话填写。禁止把示例当作已有决定。

必须在 `gates.execution` 记录执行范围依据，在既有 `gates.subagents` 记录用户选择开启、不启用、限定用途或明确委托模型决定独立复核的实际消息来源。旧状态必须核对原话及当时选项的实际范围。旧选项「不开启子代理」按执行分派与独立复核均关闭承接；「仅允许执行代理」保留原工作边界并关闭独立复核；「仅审查」关闭执行分派并按原范围复核。旧版普通开启按当时实际说明承接，再应用当前任务类型的限制。旧回执缺 `subagent_policy` 且原权限未变时可续用，必须先按原话还原限制，禁止套用新默认而扩权。需要改变实际权限时，按本节保留原证据并重新取得有效回执。缺字段时，必须先从可用对话或记录补查，禁止从执行授权推定独立复核设置。仍无法确认时必须保持缺失，执行前必须按主控询问。对运行中或结果未知的原操作进行只读核实时，可在缺少这两项依据的情况下继续。来源内容是否支持设置必须由主控核对。

```json
{"task_id":"当前任务","phase":"analysis","status":"continue","next_action":"分析当前请求","decisions":[],"plan":{"presented":false},"coverage_checked":false,"plan_requested":false,"gates":{"plan":null,"goals":null,"execution":null,"subagents":null}}
```

## 正式计划正文检查

必须按[计划覆盖核对](planning.md#正式计划的覆盖核对)整理本次展示所依据的必要行为，用 `final` 检查实际待发送的正文。首次展示正式计划时，必须使用 `planning` 阶段、尚未展示的当前状态和可核实的 `previous`。已展示后补齐或修订时，必须在 `planning` 或 `goals` 阶段沿用原展示记录及现有权限。正式修订必须在 `final` 输入中标明 `formal_plan:true`。首次展示、旧计划补齐和正式修订都必须提交 `plan_coverage`，普通内容确认无需提供。执行受阻且本轮专门补齐旧计划和目标时，必须按 `next` 返回的 `plan_supplement` 处理。一般独立查询必须沿用原分流。暂停、有阻塞待决项或仍依赖原操作时，必须先处理当前下一动作。禁止在正文送达前标记为已展示。

首次送检时，含 `goals.included/excluded` 的 `state` 同时填写相同范围的 `goal_scope_baseline:{included,excluded}`。两个 `presented` 字段保持 `false`。在现有 `state`、`previous` 和 `draft_reply` 外加入 `plan_coverage`，逐项记录原始 `source`、可复现的 `trigger`、可观察的 `expected`，并关联非空编号数组 `requirement_ids`、`step_ids`、`goal_ids`。使用原要求编号，覆盖所有有效 confirmed_requirements、步骤与目标，旧记录缺号时先按真实来源建立对应。修订时沿用未变部分的关联，用户只需看变化。主控把整份计划和验收正文与来源逐项对照，核对条件、动作、结果、否定及适用边界。有缺项或反向承诺时先修正文。传顶层 `semantic_review`，填写 `target:formal_plan`、`reviewer`、实际复核依据 `source`，复核通过后填 `status:pass` 和 `actual_reply_reviewed:true`，确认 `checks.coverage_complete`、`checks.conditions_and_results_match` 以及 `checks.no_scope_drift`。脚本检查清单字段和复核回执；正文可按实际业务自然表述。

## 交付正文检查

在验证或审查阶段提交验收结论时，`final` 自动复用现有验收目标、证据映射、执行进度与审查要求。主控回查报告各项结论的原始输入、输出及必要状态读回，再送实际待发正文。顶层 `semantic_review` 采用 `target:acceptance`，用 `actual_reply_reviewed:true` 和 `checks.actual_evidence_checked`、`checks.claims_match_scope` 记录已核实的判断，并填写当前 `product` 与按目标索引的实际 `evidence_sources`。取得 `acceptance:passed` 后发送审核过的正文，实际送达后才登记完成。计划已将最后一步明确登记为 `plan.delivery_step_id` 且实际投递已开始时，可传同一 `delivery_step_id`，实际投递后再写 done。执行中的阶段报告、受阻或等待报告，以及用户明确要求带缺口结束的正文，核对 `checks.claims_match_scope` 与 `checks.no_acceptance_claim`，对应 `acceptance:not_passed`。用户明确要求带缺口结束时沿用 `user_requested`。

已确认计划对某些条件约定特定取证方式时，可在原 `plan.acceptance_checks` 按目标 ID 和条件 ID 记录，例如 `{"G1":{"C1":{"method":"model","readback":true,"recorded_result":true}}}`。单条件默认用目标 ID。沿用已展示、已认定的必要条件。 `method` 支持 `static`、`runtime`、`model`、`simulation`、`user`，需要时附约定的 `environment` 或 `model` 标识。已有计划继续沿用原验收条件、证据映射和授权。续接旧执行步骤时，使用实际上一检查点或同一摘要读回。

运行或模拟证据在现有条目中引用实际 `environment`、`input_source`、`output_source`，模型行为同时登记实际 `model` 和 `tool_events_source`。要求状态读回时填写 `readback_source`。自动化用例可令运行器输出实际 JSON 结果，以绝对路径 `result_record` 引用，由检查器复读对应条件、来源、版本、方法和原始通过或失败。该 JSON 含原证据条目的事件字段及 `goal_id`，需显式 `condition_ids`。约定 `recorded_result:true` 时必须提供这份运行结果。能够判定的失败直接使用运行器结果，其余由主控查阅原始证据判断含义。复用未受影响证据时保留原 `product`，补 `reuse:{product,source,reason}` 引用当前产物、实读依据及影响判断。

## 受阻状态报告

讨论中 `next` 返回 `blocked`，且客观条件使本轮无法再调查、交付或取得有用的用户决定时，按[记录规则](state-recovery.md#变化与保存时机)在原任务摘要保存阻塞原因、当前阶段、恢复条件和下次先查的事项。已有生成记录且生成入口无法接收当前状态时，沿用[已有记录的人工续接](state-recovery.md#单一记录与生成视图)。无摘要写入许可时在对话内保留。保留未决事项、授权及原操作标识，首次阻塞或情况有实质变化时直接报告，无需调用 `final`、追问或更改阶段。下次续接时按[中断恢复](state-recovery.md#中断恢复)读取原记录并重新核实条件。

## 讨论最终回复

先完成当前可做的调查和交付。确需现在取得用户决定，或事实和取舍全部核对后可询问是否结束讨论时，才以相应问题结束当轮回复。阶段结果交付和真实等待使用下列对应交接类型。

以下展示讨论阶段最终回复的本轮字段。实际调用还必须提交 `previous` 和顶层 `discussion_record`。前者取上一份完整的已检查状态。后者按[读回规则](#讨论摘要读回与正文展示)填写，未获准写摘要时用 `{"read_only_source":"实际权限限制及来源"}`。缺项或没有 `ok:true` 时先纠正再查，不能直接发出草稿。提交讨论交接时必须标明真实讨论阶段。其他阶段只有按插问路径交接时才使用 `discussion_handoff`。`semantic_review` 只表示语义复核契约已填写，不证明复核者真的独立或判断正确。

```json
{"state":{"task_id":"当前任务","phase":"discussion","status":"continue","next_action":"询问当前必要事项","decisions":[{"id":"D1","subject":"当前取舍","status":"pending","question":"当前取舍上你希望采用方案 A，还是方案 B？"}],"plan":{"presented":false},"coverage_checked":true,"plan_requested":false,"gates":{"plan":null,"goals":null,"execution":null,"subagents":null}},"discussion_record":{"project":"/work/report","summary":".task-driver/周报-计划摘要.md","turn_id":"用户第 3 条","answer":"先导出 PDF。"},"draft_reply":"分析结果如下。\n\n当前取舍上你希望采用方案 A，还是方案 B？","discussion_handoff":{"kind":"decision","decision_id":"D1","semantic_review":{"reviewer":"main","status":"pass","target":"decision","decision_id":"D1","source":"主控按当前对话复核","actual_reply_reviewed":true,"question_basis":{"behavior_scope":"从歌曲入口恢复已有编辑记录","source":"原始需求第 2 节","observed_behavior":{"scope":"从歌曲入口恢复已有编辑记录","result":null,"implementation":{"unavailable_reason":"这是新入口设计，当前尚无该入口的实现"}},"decision_trigger":{"kind":"unresolved_requirement","source":"需求第 2 节明确将恢复入口列为待定"},"requirement_source":"用户要求中断后恢复编辑进度","remaining_choice":"尚未规定从哪个入口恢复，选择将改变恢复到的进度"},"checks":{"target_is_current":true,"source_meaning_preserved":true,"not_already_decided":true,"not_delegated":true,"answerable_now":true,"single_question":true,"no_trailing_content":true}}}}
```

`discussion_handoff.kind` 必须使用下列值之一。

- `discussion_report` 只用于用户明确要求先交阶段结果，且本轮范围截止于该报告。用户缩小讨论范围或要求回到原议题时，沿原待决处理当前取舍，不能凭范围说明登记报告请求。本轮能查的关键事实先查，能交付时保留以后才用到的待决项，直接交付当前结果。状态保持 `discussion/continue`，用 `discussion_report_source`（附实际消息定位）、`discussion_report_result` 和 `next_action` 记录本次要求、实际结果与续接点。若必须先回答才能完成当前报告，用 `discussion_report_dependency_id` 引用该项待决。按它的真实前置依赖选出当前可答问题，后续计划的原顺序和待决项留在原记录中。取得可交付结果时移除该字段。确需等待工具时，用实际操作回执和 `next_dependency_evidence` 说明该结果对本次报告的影响，先处理当前还能完成的工作。复核 `result_delivered`、`stage_limit_preserved`、`no_available_work`（本轮阶段交付）和 `no_user_question`。
- `discussion_report_ref` 是当前报告请求的来源 ID。实际发送后，保存实际消息定位 `discussion_report_delivery_source`，并用对应的请求来源 ID 填写 `discussion_report_delivery_ref`。生成或通过审核均不代表送达。请求或结果变化时清除活动送达字段；解除阶段限制时清除活动报告字段并接回主线。每次清理都保留 `discussion_report_delivery_history`，用实际发送消息定位关联对应请求来源 ID。同一发送消息不能证明后续请求已交付。旧记录缺来源关联时回查实际消息及结果后补录，无法核实则保留未知。

- `decision` 用于存在阻塞计划的 `pending` 决定时。该决定必须填写 `question`，`decision_id` 必须对应其中一项。必须通过 `semantic_review` 核对正文问题实际对应当前待决项，并按[提问语义复核](discussion.md#提问语义复核)填写 `question_basis`。用适合当前对话的等义问题。需要在当前可行方案中作选择时，按[宿主适配](faq.md#原生选择器怎样使用)决定交付渠道。待决项缺少显式问题、语义复核目标不一致或复核未通过时，校验失败。`next` 返回 `present_incomplete_plan`，或计划请求仍有缺口时，正文还必须交付绑定当前 `plan_request_source` 的缺口草案，语义复核必须填写 `incomplete_plan_delivered:true`。只问问题时计划请求仍待交付。
- 新任务首次收口前，逐项对照原始请求、用户答复和已有记录，为 `decided`、已落实的 `delegated` 和 `excluded` 填写 `implementation` 和 `verification`。排除项说明如何守住并验证边界。保留原编号、值和来源。正文逐项说明实际做法、怎么验，并以一个实际询问是否结束讨论且转入计划和验收目标的问题收口。
- 通过语义复核确认 `checks.requirements_covered`、`checks.source_meaning_preserved` 和 `checks.no_new_material_choices`。按实际的来源和条件判断正文是否覆盖做法及验法。`discussion_handoff.approach_basis` 以 `decision_id` 指向主控自检所依据的一条实际做法，用 `source_quote` 说明所据来源及其限定，由主控回查实际记录。用实际提案和回答理解简答确认，用授权对象和范围理解委托。只要求比较资料时不能把某方案记作已认可。
- 主控自检与获授权的独立只读复核均允许逐项说明以外的正文自然措辞。复核者须先读原始请求、答复、调研和完整待发正文，再比对决定及依据，漏项或新增未经决定或委托的实质选择须退回；不得仅为补充正常说明而派发独立代理。等待已发出的同一收口问题时沿用原记录；旧执行恢复无需补写首次收口字段。
- 首次提出收口时，`discussion_handoff.choice_basis` 必须覆盖原请求和待发方案中的实质选择。已决定、已落实委托及已排除的记录都须引用，每项以 `decision_id` 和用 `choice` 概括该记录中的实际选择。决定来源必须支持采用该做法，范围或调研指令只支持其自身。排除项缺少原值时引用其主题，来源只支持排除本项。没有已决记录且确无实质选择时，用只含 `no_material_choice_reason` 的对象说明理由，并按下文提供已确认要求和限制做法的证据。空记录和单独一句理由无法通过新任务首次收口。检查器只验证引用及结构，语义由主控核对。恢复等待同一收口答复时复用原核对。
- `plan_transition` 用于已核对覆盖、没有阻塞计划的待决项，且本轮计划尚未展示时。`next` 必须已返回 `request_plan_transition`。重开讨论时必须保留旧展示来源。最后一条非空正文必须是一个问题，该问题必须符合[收口要求](#首次从讨论转入计划)，语义复核必须核对过渡意图。两种复核方式均保留上文的可校验摘要，并按同一规则核对补充说明。
- `return_to_main` 仅用于 `next` 返回 `ask_return_to_main` 时，按下文[插问的结果与返回](#插问的结果与返回)复核本轮结果及返回问题。
- 无关插问按下文[插问的结果与返回](#插问的结果与返回)交付时，可凭用户对返回主线的明确拒绝使用 `waived`。其余 `waived` 用于明确暂停或任务结束，状态分别为 `paused` 或 `complete`。必须填写实际来源及 `semantic_review`。真实暂停恢复后清除旧免问依据。原话只限制某动作却被误记为讨论暂停时，保留实际前态，以 `discussion_pause_correction:{source,reason}` 引用原暂停来源与误判原因，清除无效免问依据并继续。对实际暂停须遵守用户最新指令。
- `tool_wait` 用于必须等原工具结果且本轮没有可先处理的待决、活动插问或可继续独立的工作。核实原操作后，读回原受检状态，用实际观察更新当前状态，先以 `next` 确认当前状态及路由同为 `wait_tool`，再按本类型送检 `final`。阶段报告按上文核对本次报告的依赖。普通讨论须核对所有阻塞当前讨论的待决。引用实际工具观测，有登记操作时沿用其 `evidence`，未登记时在 `wait_evidence` 引用可查的工具事件。若还欠本轮计划草案，只有实际查询确实阻塞草案时才能等待，并在该操作的 `next_dependency_evidence` 写明依赖依据。请求首次到达或变更时重新核对草案是否可带缺口先交付，旧依赖不能代替对当前请求的判断。正文必须说明实际等待原因与续接点，禁止提问。整体覆盖可以尚未完成。可报告尚在运行或结果未知的原操作。阻塞操作明确失败时必须先分类。必须保留原阶段、授权及操作标识，结果返回后必须重新核对状态并续接。禁止把等待记为用户暂停或目标完成。

### 已确认要求只有一种做法

用户已经确认要什么，适用约束又唯一限定了怎么做时，把这一行放在 `state.confirmed_requirements`。每项沿用同一任务记录的稳定编号：`source` 摘录用户确认的要求（能支持 `value` 的实际含义），`constraint_source` 摘录用户指定或现行规则限定的唯一做法（确实唯一限定 `implementation`）。`verification` 须能对回本项的依据，可用 `detail_source` 补充。主控须核查原文确实只允许该做法。“参考文档提到某方案”本身不能证明唯一性。例如：

```json
{"id":"D1","value":"交付周报","source":"用户第 2 条：交付周报","implementation":"导出 PDF","constraint_source":"归档规范第 4 条：只能导出 PDF","verification":"打开文件核对页数","detail_source":"归档检查第 2 项：打开文件核对页数"}
```

当全部要求都走这条路径时，保持 `decisions:[]`，照常逐项说明并问收口，无需虚构 `approach_basis`。两种复核方式均检查正文；空决定不能用来附加建议。有实质取舍的行仍按决定记录和 `choice_basis` 核对，主控自检沿用已选做法的溯源要求。沿用摘要唯一编号。普通续接也要按编号对照上一快照。收到 `resolve_pending` 后重算并更换当前问题时，下一次 `next` 或 `final` 传入上一次实际检查的状态作为 `previous`。待决组中仍需选择的子项须保留；已查清的部分另记下来。当前阻塞讨论的待决项确需取消或拆分时，在 `removed_decisions[id]` 引用实际处置依据；仅推迟到本次计划之后时，保留原编号，用 `detail_source` 引用同一取舍的延期依据。撤回已确认要求时在 `removed_decisions[id]` 引用用户实际撤回的来源，修改要求引用新的要求来源，改变唯一做法引用新的约束依据，修改验法引用能支持它的新证据。检查原有授权受影响的部分；收口问答之间发生实质变化时重新收口。

### 讨论摘要读回与正文展示

每次发出正常讨论回复前，更新摘要前必须读取或复用[记录模块的图表更新方法](state-recovery.md#同一份任务文档中的图与表)，按该方法增量更新同项目唯一任务摘要；本文只规定检查输入，不能代替编号和局部编辑规则。 表格已引用当前决定编号时，`final` 会检查图中是否仍有对应节点，缺失须恢复原节点，不能删除表格引用来绕过。随后将实际路径和本轮匹配字段交给 `final` 读回检查；无状态变化时只更新本轮标识和必要续接信息，不重写图表。在 `discussion_record.readback_ranges` 中指定需要核对的行范围，如 `[[12,18],[30,32]]`（从 1 起、含首尾），`final` 从同一次读取返回 `discussion_readback` 的实际磁盘片段与行号。首建或迁移核对图表；普通修改核对变更项及受影响内容；无状态变化时只核对本轮标识。主控审阅这些片段及上下文后再发正文，无需另做一次同内容读回；缺少实际片段或等价的保存后核对证据时，不能把 `ok:true` 当作语义核对完成。仅在失败或需要定位问题时使用下列命令单独诊断。相对摘要路径以项目目录为基准，绝对路径也须解析到项目内。摘要中维护一个 fenced Mermaid `flowchart TD`、一个标有“当前位置”的节点和一份有数据行的四列表（你确认的要求、当前做法或待决问题、怎么验、状态）。

```bash
python3 scripts/workflow_control.py record-check --project "$project" --summary "$summary" --turn-id "$turn_id" --answer "$answer"
```

从实际会话取得本轮消息定位，`discussion_record.answer` 和摘要“本轮答复”填写该条用户消息的原文摘录，首次方案讨论取本轮目标确认。此处的“答复”指用户的答复，不是助手待发正文或对用户意图的概括；只可省略无关片段、将换行折为空格，必须保留否定、条件、对象与范围。助手的解释和决定摘要留在对应记录，不放进原话字段。没有宿主消息 ID 时使用同一会话中的用户消息序号。摘要正文就地替换以下两行，历史答复留在决定记录。禁止从旧文件反推本轮期望值。

```text
本轮消息：用户第 3 条
本轮答复：先导出 PDF。
```

在 `final` 的输入顶层（与 `state` 或 `changes` 同级）传入以下对象。每次调用直接读回磁盘，匹配当前两行；文件缺失、跨项目、结构无效或本轮不符时返回 `ok:false`。旧快照可继续恢复，首次新讨论回复必须补录实际摘要。用户、项目规则或宿主禁止写入，或按[记录许可](state-recovery.md#何时建立记录)尚无持久写入许可时，传 `"discussion_record":{"read_only_source":"实际限制或许可缺口及其来源"}` 并在上下文维护。写入失败不能使用只读例外。人工续接和只读模式均须从实际较早的工具回执、已保存记录或实际问答确认原决定、待决组和来源，再独立构造当前变化。禁止用本轮草稿或当前状态补写 `previous`，即使它有同名标题或自称来自上轮。持久记录须在覆盖前读回；只读续接须从实际回执和原问答取证。证据仍缺且会改变待决项或授权时，按原处的具体缺项修复或询问。

```json
{"discussion_record":{"project":"/work/report","summary":".task-driver/周报-计划摘要.md","turn_id":"用户第 3 条","answer":"先导出 PDF。"}}
```

讨论正文默认只展示业务内容，逐项收口保留每条要求、做法和验法，最后单独询问是否结束讨论。用户明确要看图或表时，`discussion_handoff.overview_request_source` 摘录该请求，只展示对应部分。主控负责核实来源和语义，旧图表送达记录不参与判定。

需要提问的讨论回复，最后一条非空正文必须是一个问题。主控按实际语义核对是否只向用户提出当前必要的问题，以及问题后有无追加内容。脚本核对 `next` 的动作、复核字段和引用。禁止借最终问题或免问类型绕过活动插问、未完成覆盖检查、阻塞操作或其他尚未接回的事项。报告原操作仍在等待时，必须满足 `tool_wait` 的全部条件。即使当前无需提问，也必须传入实际待发的非空字符串 `draft_reply`。

`semantic_review` 必须填写 `reviewer`（`main` 或 `independent`）、与交接类型一致的 `target` 和实际 `source`。把 `status` 标为 `pass` 前，语义检查必须已实际通过。`independent` 还必须填写实际 `review_id` 和 `authorization_source`。独立复核不可用或未获授权时，必须由主控自检，填写 `main` 并保留自检限制。

检查项必须与交接类型对应。`decision` 必须填写 `target_is_current`、`source_meaning_preserved`（逐条核对完整正文的现状与已定规则）、`not_already_decided`、`not_delegated`、`answerable_now`、`single_question`、`no_trailing_content`，计划请求仍有缺口时必须另填 `incomplete_plan_delivered`。`plan_transition` 必须填写 `transition_intent`、`no_blocking_pending_decisions`、`source_meaning_preserved`、`requirements_covered`、`no_new_material_choices`、`single_question`、`no_trailing_content`。`waived` 必须填写 `waiver_source_is_explicit`、`no_user_question`、`no_trailing_content`。`tool_wait` 必须填写 `tool_wait_is_current`、`no_blocking_pending_decisions`、`no_user_question`，来源必须引用实际工具观察，禁止引用用户暂停。脚本只核对字段、状态和交接动作。问题是否扣题、是否重复、是否可回答，以及复核来源是否真实，必须由主控核对。

局部结果必须在同轮交付并接回相关议题。等待用户时实际提出下一项必要问题，或在核对通过后提出讨论收口问题。

保留原受检快照，另据实发正文在原记录中更新等待信息，不逆改送检前态。若宿主发送即结束回合，下一轮先核实实际送达与问题内容。只有确实发出且等待用户的问题，才能以原受检快照为 `previous`，把实际等待作为当前状态用 `next` 读回，再以读回的状态为前态处理新消息。授权选择同理。上述主线登记不适用于插问内的问题，插问与返回提问按下节保留在对应插问记录中。仅登记历史事实，不重发问题，不把当前回答提前写进上一状态。已有记录时直接复用。禁止工具、叫停全部操作时立即停止。实际提出讨论问题后才登记 `status:wait_user`。同时填写 `wait_reason` 说明正在等哪个决定，以及 `wait_evidence` 引用实发问题。具体决定还用 `wait_decision_id` 指向原树节点；收口问题使用 `discussion_closure_question_source` 引用同一实发问题。已有答案或被实际来源解决时，清除旧等待字段并重算下一步。明确暂停继续保留暂停；问题未解决则保留原节点。补充要求或交付文档后，必须把最新回答与局部结果合入原任务，以实际上一状态重跑 `next`，并用 `final` 或生成入口检查同一条续接回复。

### 插问恢复点

插入请求必须用 `interruptions` 数组记录，原阶段和状态必须保留在原字段。必须先以原状态调用 `next`。临时事项必须填写 `id`、`request`、用户消息 `source`、`status:continue` 和 `next_action`。必须等待脚本返回，保存 `resume_point` 的结构关联后再调用临时事项工具，禁止并行。恢复点按 ID、原环节、状态、`action_revision` 和等待依据建立结构关联。实质更换下一动作时，用新来源 ID 更新 `action_revision`。插问诉求或分支影响实质变化时，用新来源 ID 更新对应条目的 `meaning_revision`，并补录实际来源及适用的 `branch_revision_source`。禁止仅因插问把原待答问题记为已答。嵌套插入必须按顺序追加，禁止覆盖未完成事项。

临时事项受阻时必须填写 `blocked` 和 `wait_reason`，脚本返回 `wait_interruption`。等待用户时必须另填已实际展示问题的 `wait_evidence`。用户明确取消时必须记 `cancelled` 与实际用户来源。用户要求继续且权限允许时，必须记 `continue`。按[自然语言判断与结构检查](#自然语言判断与结构检查)核对用户的实际意思。完成用 `status:complete`，取消用 `status:cancelled`，并填写实际结果或取消依据 `result_evidence`，连同已保存的 `resume_point` 再调用 `next`。直接推进当前问题的信息更新主干，需单独处理的插问才在 `branch` 记录来源节点 `origin` 和 `relation`。有关联时用 `related`，补充受影响节点 `target` 和实际影响 `impact`；完全无关时用 `unrelated`。新证据要求修正 `relation`、`target` 或 `impact` 时，在该临时事项顶层的 `branch_revision_source` 填新事实及修正依据，须区别于上次依据，并保留原编号、`origin` 和 `resume_point`。改成相关分支时移除失效的返回字段；改成无关分支时移除 `target` 和 `impact`，按新归属核对返回条件，不能继承旧同意。归档时保留修正依据。

#### 插问的结果与返回

无关事项完成或取消后，先核对最新用户指令。主任务明确保持暂停时，`next` 返回带 `hold_main:true` 的 `reconcile_interruption`。交付结果或说明取消后停止。讨论阶段沿用 `waived`，复核完整待发正文确已写出结果或取消情况后，才填写 `semantic_review.checks.result_delivered:true`。这项复核检查正文内容，实际送达另据真实会话记录。按现有字段记录暂停及实际来源，保持原任务状态、待答点和授权。先用这个实际状态核对，再归档分支；若在归档时做 `final`，同时传入归档前的 `previous`。已经实际交付过结果而本轮归档时，复核 `no_duplicate_interruption_result`。这次归档不表示同意恢复。仍待交付的正式计划继续走原有展示门槛。

相关插问完成后按原恢复点接回主线，遵守当前暂停和授权，不填返回指令或返回问答字段。

仅对无关插问，允许返回时可用临时事项顶层的 `return_instruction_source` 记录用户“完成后继续”的实际来源，等事项完成或取消后恢复。没有返回决定时，按 `ask_return_to_main` 交付结果并询问是否回到原待答点，填写 `discussion_handoff.kind:return_to_main`，用同名 `semantic_review.target` 及 `actual_reply_reviewed:true` 确认 `result_delivered`、`target_is_current`、`single_question`、`no_trailing_content`；发出后填 `return_question_source`，收到答复填 `return_answer:yes/no` 与 `return_answer_source`。用户在返回提问前主动说暂不返回时，记录 `no` 及其来源。插问结果尚未送达时，`next` 返回 `deliver_interruption_result`，只发送结果或取消说明；使用 `waived` 核对 `result_delivered`，在 `semantic_review` 显式确认 `actual_reply_reviewed:true`。实际送达后在该插问填写 `result_delivery_source`，继续 `wait_interruption`，保留主任务待答点与授权。已有随结果送出的返回提问时，沿用 `return_question_source` 作为送达记录。 交付、登记送达和返回各自只改变插问状态。同一条消息也回答主线问题时，先按原话更新实际覆盖的决定，再使用该快照处理插问。结果已送达且仍在等待时，另有独立用户消息决定主线事项，可用 `check` 单独登记，在对应行引用本轮消息定位和有效原话；复用 `discussion_record` 的 `turn_id`、`answer` 及既有摘要或只读记录许可，插问帧保持原样。已有实际问答的，用户稍后主动同意也沿用原问题，把答复更新为 `yes` 并引用拒绝之后的新消息。没有发过返回问题的，之后的新主动指令仍用 `return_instruction_source`，移除已失效的答复字段。

主动指令与返回问答字段互斥。新的拒绝或暂停使之前的同意失效时，撤下原同意，把它的原来源追加到该插问的 `revoked_return_sources`，以后增量保留；首次没有撤销事件时可省略。恢复时传入实际前一快照，核实后来同意的消息确实发生在拒绝之后。检查器核对已撤销的来源和可比较的消息序号。同一用户答复的“用户第 19 条”“第 19 条”等写法指向同一编号。宿主提供其他文本定位时，由主控对照原消息核实先后；文本不等本身不足以证明是新答复。只解除插问的暂停不能解除主任务暂停。移除插问时把分支记录追加到 `branch_history`。每条记录将 `branch` 内的字段（含 `origin`、`relation`）与插问的 `id`、`request` 放在同一层，不再嵌套 `branch`。同时保留已有的 `branch_revision_source`、`revoked_return_sources` 和 `result_delivery_source`。归档后保留历史原样。后来才随主线问题送达的结果，按[实际发送核对](#实际发送核对)记在会话中，用 `wait_evidence` 引用实发问题，不回填已归档条目。有实际返回同意时，使用 `reconcile_interruption` 返回的原恢复点续接，只交付尚未送达的结果，只更新受新信息影响的决定。恢复点缺失时先查对话或摘要。

原任务明确暂停时，处理临时事项前必须确认用户另行要求该事项且未暂停全部工作，再填写 `allow_while_paused:true` 和实际用户消息 `allow_while_paused_source`。接回后原任务必须保持暂停。临时事项被用户暂停后恢复时必须提供 `resume_source`。原状态存在结构或执行门槛错误时，必须在恢复原任务前处理 `original_state_errors`。独立且获准的临时请求可继续。恢复时无需传两份完整状态，已有 `previous` 时仍可用于原有跨轮检查。脚本只读并返回结果。记录和授权必须取自实际来源。

操作正在运行或结果未知时，可用 `operations` 保存其 `id`、实际 `reference`、`status`、`side_effect` 和 `blocks_next`。`blocks_next` 和 `blocks_completion` 必须分别对应实际下一动作和最终完成的依赖。`side_effect` 用于判断结果未知时能否安全重试。同一操作必须沿用原标识及引用。`check_operation` 仅核实原操作，在查询权限内可进行，即使后续执行许可缺失。必须处理已有结构错误，查明后继续或重试仍必须有有效授权。`blocks_next:true` 的操作已失败时，脚本先返回 `handle_operation_failure`。禁止用等待状态遮蔽失败。

### 复核覆盖记录

在[结论承接](review.md#结论承接)指定的实际复核操作上登记 `review_checks`。授权内每个目标的每个必要条件独立一行，单条件未拆编号时用目标 ID 作条件 ID。只登记报告实际覆盖的部分。独审受限时不得向代理发送范围外证据，明示未独审部分。主控仍须核对全部条件。示例为一项已核实的条件：

```json
{"goal_id":"G1","condition_id":"C1","sources":["运行记录第 6 行"],"result":"pass"}
```

- `sources` 是当前 `goals.evidence_map` 中该条件所有有效证据的准确来源，须定位到具体运行或观察，替换证据时更换来源。共用证据可以跨条件引用。逐项结论为 `pass`、`failed` 或 `incomplete`。缺失、错配、重复、旧证据或未解决项不得正常完成。脚本只核对关联，模型必须实际查阅证据并判断。报告与已记录的检查不可覆盖。
- 定向复审时，当前操作只填本轮检查。沿用的条件在 `independent_review_evidence.reused_checks` 逐项填 `operation_id`、`goal_id`、`condition_id` 和 `basis`，引用原报告已通过的那一项并说明对当前版本仍有效的依据。原报告有其他缺口不抹去已核实项。除下述预审后的实际事件，新增或变化的证据必须独立复核。
- 仅当内容已预审通过、还差后续用户验收或交付时，该行的 `pass` 只指内容，另记 `preview_source` 和该条件待补的事件类型 `pending:user` 或 `pending:delivery`。`sources` 保留全部已审来源，包括已取得的用户反馈。没有其他已审来源时可为空。同一反馈可包含多条观察。同一条件后续收到多条不同反馈时，逐条在对应的 `goals.evidence_map` 证据记录中以 `after_review` 指向实际预审操作 ID。必须核对原始时间顺序，不得把早已取得的反馈改记为后到。定向复审中该行可在同版、待补事件已取得后复用。主控核对后续同版用户反馈或实际送达凭据并记入证据，不能声称该事件经过独审。未到、失败或产物变化仍走原缺口处理。
- 仅当用户或原选项确实将复审限为代码时，保留 `subagent_policy.restriction` 的实际限制，复审操作以 `code_only_source` 引用对应 `gates.subagents`，不填逐项复审。旧记录回查当时选项、授权与原报告，缺字段不代表仅审代码。旧报告确有结论而缺少结构化索引时，仅允许从原报告一次补录实际覆盖，登记 `coverage_recovery_source` 指向同一操作的 `evidence`。禁止覆盖原记录，凭空补结论或用此路径改变新任务权限。报告不能自行声明授权例外。主控的全部验收证据仍为必需。关闭、受限、强制复核及不可用接管继续遵守[原授权](../SKILL.md#展示与确认策略)和[审查要求](review.md#独立复核要求)。

### 操作结果与依赖

更新操作结果或依赖时，必须提交实际 `previous`，也可使用已有有效快照的增量输入。结果或完成依赖有新观察时，必须更新 `evidence`。若证据来源地址未变，可保留 `evidence`，并必须用可核对的新结果位置、版本或观测记录填写 `evidence_revision`。新旧状态使用的来源和版本必须分别对应当时的实际观察。

只读操作尚无结果，而新证据表明实际下一动作可独立推进时，必须在 `next_dependency_evidence` 记录该证据，更新 `blocks_next` 并保留原操作。下一动作变化后，必须按实际依赖重新核对。必须单独核对完成依赖，解除 `blocks_completion` 必须遵守[恢复规则](state-recovery.md#中断恢复)。有副作用且结果未知时，必须保留原有阻塞，已获准的独立工作可按下一段推进。失败结果必须按异常处理。检查器核对相邻状态的证据引用。主控必须核查证据来源和较早记录，确认标识属于本次实际观察，且能证明相应结果、处置或依赖变化。

主控必须在[独立动作与授权限制](../SKILL.md#不可短路主控)内按脚本返回的下一动作推进。独立动作须按[授权核对](#目标回读与转接)登记模型复核和适用步骤 ID。等待时只可返回授权内的只读动作，或在查询权限内核实不依赖等待事项的原操作。处于执行环节且主任务状态为 `blocked` 时，可能产生业务副作用的动作必须是现有计划中首个未完成且当前可执行的步骤，已有有效 `execution_receipt`、完整 `gates` 和执行范围，并且没有依赖未解决的操作或本轮写入限制，才能返回 `continue_local`。返回 `continue_local` 时必须保留原阻塞原因。未填 `independent_action`，且计划已展示、目标未展示、本轮不限于局部时，必须核对当前范围及确认依据。允许补齐时必须按[正式计划正文检查](#正式计划正文检查)同轮展示计划和目标，禁止把路由当作授权。临时事项受阻时必须保持等待。

讨论中的待决项、收口问答与首次正式展示必须遵守[收口规则](#首次从讨论转入计划)，有无计划请求均适用。确有缺口且用户请求草案时，可交付标明缺口的讨论稿。用户明确限定本轮只展示计划或验收目标其中一项时，必须说明两者必须同轮展示，并等待用户调整限定。禁止用旧草案的待核实状态阻拦已满足条件的正式展示。计划展示后的执行确认必须遵守[首次执行的确认顺序](#首次执行的确认顺序)。

执行中准备继续实际操作时，覆盖尚未核对或仍有影响方案的待决项，必须先按脚本提示修正状态并处理缺口。已完成的本轮局部动作可按限定收口。有 `running` 或 `unknown` 且 `blocks_next:true` 的操作时，必须先核实。操作失败时，脚本返回 `handle_operation_failure`，必须先分类处理。有此类阻塞操作时，必须先核实该操作已成功，再进入 `local_complete`。必须遵从用户暂停或本轮范围限定。结果未知且可能有副作用时必须先核实原操作，禁止盲目重试。

### 跨轮状态核对

目标展示后进入执行、验证、审查或完成时，必须传入 `{"previous":上一状态,"state":当前状态}`，核对当前范围与上一快照及实际变化。缺少上一状态时，脚本返回 `repair_state`，禁止将新目标直接送入 `next` 或 `check` 当作已通过。计划请求撤回、暂停恢复或决定变化等其他情况，需要跨轮检查时也必须传入实际上一状态。此时输出 `scope: structure_and_changes`。`decided`、`delegated` 和 `excluded` 的变更及删除，必须核对来源和继续使用原授权的影响。同一事项在有效委托内调整实际决定时，可复用原来源，并必须在现有 `impact_review.reason` 说明委托范围及影响，无需另索授权。若本次计划已在上一状态实际交付、本轮才清除请求，`plan_request_delivery_source` 必须指向本次实际交付。禁止用旧计划冒充新请求的交付。

`scope: structure_only` 表示结构检查。主控仍须核对来源真实性、决定含义、问题覆盖和实际送达。`discussion_scope(state)` 返回结构范围引用，用于 `discussion_coverage.scope_ref` 和输出的 `coverage_scope_ref`。有固定讨论审查员时，登记 `discussion_reviewer:{agent_id,authorization_source}`，将当前 `next` 或 `prepare` 返回的结构引用 `review_context` 填进 `semantic_review.reviewed_context`。问题、依据或待审范围实质变化时更新引用并重审受影响项。独立复核附真实 `agent_id`、`review_id` 和 `authorization_source`，分析阶段沿用同一审查员。用户撤销、宿主须换人或展示后退场时记录 `discussion_reviewer_change_source`，执行状态不得保留活动讨论审查员。审查员不可用时用 `reviewer:main` 和实际 `fallback_evidence` 按同等标准检查。证据无法核实须保留未知。
