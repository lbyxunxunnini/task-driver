#!/usr/bin/env python3
"""Validate a task-driver checkpoint.

The caller owns semantic interpretation and must supply evidence references.
This script cannot establish that a reference supports a claimed decision.
"""
import sys
sys.dont_write_bytecode = True

import argparse
from copy import deepcopy
import json
import os
import re
from pathlib import Path

PHASES = {'analysis', 'discussion', 'planning', 'goals', 'execution', 'verification', 'review'}
STATUSES = {'continue', 'wait_user', 'wait_tool', 'blocked', 'paused', 'complete'}
GATES = ('plan', 'goals', 'execution', 'subagents')
INTERRUPTION_STATUSES = STATUSES | {'cancelled'}
GOAL_KINDS = {'changed', 'associated'}
EVIDENCE_KINDS = ('tool', 'artifact', 'user')
EVIDENCE_FIELDS = ('source', 'subject', 'observed')
COMPLETION_BASES = {'evidence', 'user_requested'}
GOAL_TRACKING_MODES = ('host', 'markdown', 'conversation', 'unavailable')
HISTORICAL_GOAL_MODES = (*GOAL_TRACKING_MODES, 'plan')
GOAL_TRACKING_FALLBACK_MODES = ('markdown', 'conversation')
GOAL_HANDOFF_FIELDS = ('native_goal_request_source', 'native_goal_handoff',
                       'goal_fallback_receipt', 'goal_plan_start')
GOAL_SET_FIELDS = ('host_goal_verification', 'goal_set_check_receipt')
GOAL_WRITE_ACTIONS = ('set', 'stop', 'replace', 'delete', 'pause')
PLAN_TRACKING_MODES = ('plan', 'markdown', 'conversation')
STEP_STATUSES = {'pending', 'in_progress', 'done', 'blocked'}
AUTHORIZATION_GATES = ('execution', 'subagents')
GUIDANCE = {
    'present_incomplete_plan': (
        '必须先读取或复用本 skill 的 references/planning.md、references/goals.md 及 references/templates.md 的目标草案章节，'
        '再在正文交付标明缺口的讨论稿。禁止将讨论稿称为正式计划或请求执行。'
    ),
    'verify_plan_request': '必须先核对当前计划请求与已交付草案的实际对应关系，再更新状态。禁止重复提问或编造交付。',
    'present_plan': (
        '用户明确限制只展示其中一项时，禁止单独展示，必须说明同轮展示要求并等待用户调整范围。'
        '首次正式展示前，必须核实用户已对实际发出的收口问题明确作出肯定答复。'
        '必须先读取或复用本 skill 的 references/planning.md、references/goals.md 及 references/templates.md 的目标草案章节，'
        '在状态中登记拟展示的 plan.steps、goals.included 和 goal_scope_baseline，调用 final 检查实际正文及 plan_coverage 的 requirement_ids、step_ids 和 goal_ids。符合展示条件时必须一起展示正式计划和目标，二者同轮送达。'
        '展示不等于确认或执行授权。内容尚无有效确认时，禁止提供执行选项。'
        '用户明确本轮不执行时，必须将确认限定在尚缺的计划或目标内容。禁止问“是否按计划执行”或承诺“确认后就开始”。'
        '开始执行前，必须另行取得用户对已展示内容的明确执行授权。用户后续明确授权时，必须沿用有效确认继续，禁止重复询问。'
    ),
    'request_plan_transition': (
        '收口前必须从原始目标、最新完整要求和实际来源重查交付、验法与关键例外。发现可查缺口就查，仍有实质取舍就问；待决表为空和结构回执不能代替复盘。逐条说明已确认要求怎么做、怎么验。完成 semantic_review 后，'
        '必须以一个实际发出的收口问题结束回复，询问用户是否结束讨论并开始展示正式计划与验收目标。'
        '发出问题后必须等待用户答复。进入计划阶段前，必须取得用户针对该问题的明确肯定答复。'
        '即使用户已经给出完整方案、要求直接执行或要求展示计划，也必须完成这次收口问答。'
    ),
    'resolve_pending': (
        '先查可查事实，在委托范围内自行决定。只有用户掌握的事实可直接问。真实取舍要比较可行选项及各自影响，再给推荐和理由。数值可调时也要说明不同取值的后果，不能只解释推荐值的好处。可自由填写的值在正文开放提问，示例值不构成限定选项。真实方案选择才按适配规则展示，正文和选择器保持同序。'
        '旧待决清单的问法和建议只作线索；“继续”或确认其他细节不表示认可旧建议。先按入口、动作、状态拆分旧问题。'
        '按实际动作在项目资料内定位所有直接匹配的条款，读到结果判据，并沿同一入口查实际实现。已有明确结果的子项保留为正文前提。'
        '把已确定的规格与实现进度分开。现行条款已规定某阶段的结果或参数时，沿用该规定；旧清单说待定、对应阶段还没实现，均不是再问该结果的依据。'
        '同一处理路径未按状态分支时，沿用该路径给出的结果；上游尚未产生某状态、另一个结果没实现或概览没写，均不能把现有行为改为待定。'
        '同一现行条款给出本期做法并另列待定增强时，沿用本期做法，增强保留为不阻塞的待定项。'
        '先核对当前组其余子项，只用该组一条有效要求或明确待定条款里的剩余取舍重写问题，再按实际状态重新调用 next。'
        '只有用户或适用规则明确将该选择交给他人，才能以委托结束该子项。技术人员待确认可行性不能替代产品取舍；当前组仍有此类取舍时继续问本组。'
        '转到下一组前，用上一次 next 实际检查的状态作 previous。保留原组待决项编号和剩余取舍；有取消或拆分时，用实际依据说明原项的去向。'
        '仍有必须由用户决定的待决项时，必须完成 semantic_review，并以一个当前的具体问题结束最终回复。'
        '收到答复只更新其实际覆盖范围。没有下一问时从原始目标复盘所有重要结果及关键事实，再按新路由行动。'
        '禁止重问已决事项、编造问题或在仍有待决项时请求结束讨论。下轮若只暂停讨论，保留原待决和标题，停止业务推进，按暂停规则完成免问检查。'
    ),
    'check_coverage': ('从原始目标和最新完整要求逐项核对做法、验法、关键例外与实际来源。必须实际补查影响方案的事实。'
                       '确需用户决定的取舍登记为待决。只有复盘通过才提交 discussion_coverage 和 coverage_checked:true。'),
    'discussion_report': '先交付用户要求的已核实阶段结果，保留讨论和待决事项。后续计划才需要的答复不用重问。',
    'continue_local': '必须先完成已获授权的独立或局部动作，并保持原等待或受阻状态。禁止扩大用户限定的范围。',
    'local_complete': '必须交付局部结果并保留原任务恢复点。',
    'check_operation': (
        '必须在查询权限内只读核实原操作及回执。禁止将查询权限用于新操作或重试。结果未知时禁止重复执行有副作用的动作。'
    ),
    'handle_operation_failure': '原操作已失败且阻塞下一步。必须先按审查模块分类并保留失败证据。禁止重复执行或将局部任务标记为完成。',
    'verify_delivery': (
        '先核对本任务实际发出的最终正文与当前产物，只补缺失部分。核实后撤下 delivery_pending，'
        '按真实送达事件补齐交付和计划证据，再按完成门槛调用 next。禁止预写已交付或索取回复。'
    ),
    'sync_host_goal': (
        '业务已交付。先查同任务归属、最新授权、暂停与已有操作，禁止重建或重复写入。'
        '可读时核对每个当前目标，只补未完成项并读回。仅回执模式先过 goal-stop-check，再核实停止回执。'
        '无法安全同步时记录原因并保留恢复点。按实际结果更新原摘要，再跑 next，禁止为同步索取回复。'
    ),
    'complete': (
        '完成前必须逐项检查 goals.included，核对 evidence_map 中的实际来源、当前产物或运行及观察结果是否覆盖各自的通过条件。'
        '禁止将 excluded 计入完成。证据不足时必须保持未完成。'
    ),
    'repair_state': (
        '按 errors 指出的具体问题回查原始记录，只修正有依据的字段。来源未通过时先核对实际消息和编号。'
        '仅当旧目标缺少 included、excluded、evidence_map 或 goal_scope_baseline 时，才需补录对应缺项。'
        '若用户明确要求结束或完成但仍有未验证项，必须先设置 completion_basis:user_requested，记录用户来源、completion_report 和 unverified_goals，再重试。'
        '禁止将用户结束要求视为验收或宣称未验证项已经验证。'
    ),
    'handle_interruption': '必须优先处理当前临时请求，处理前必须核对用户与宿主授权。业务执行仍必须满足原有执行门槛。禁止扩大原任务授权。',
    'ask_return_to_main': '先交付临时结果，再单独询问返回问题，发出后等待明示。',
    'deliver_interruption_result': '用户已拒绝返回。只交付当前插问的结果或取消说明，实际送达后记录 result_delivery_source，保留原待答点并等待。',
    'reconcile_interruption': '必须核对临时结果、恢复点和最新要求。消息定位无法判序时，须从实际对话核实同意晚于拒绝。仅交付尚未送达的结果。hold_main 为真时保留主任务的暂停或本轮限定并停止；其余情况按恢复点续接。',
    'begin_execution': (
        '执行入口尚未通过。必须核对分析闭合、讨论闭合、编号步骤、计划与目标确认、执行授权、子代理设置和目标跟踪回执。'
        '开始业务动作前必须运行 begin 并取得 execution_receipt。'
    ),
    'start_step': ('必须从当前编号步骤开始。持有有效执行回执且任务类型和授权允许时，优先评估把已就绪的工作交给代理。'
                   '有依赖时须先核对前序结果，再串行交接。标记当前步骤完成前须取得实际结果和证据。禁止提前开始或勾选后续步骤。'),
    'continue_step': '必须继续当前进行中的编号步骤。进入下一步前必须完成该步骤并核对证据。',
    'step_blocked': '当前步骤受阻。必须先说明已完成部分、失败原因和是否影响后续步骤。禁止跳过该步骤。',
    'steps_complete': '所有编号步骤已完成。必须进入验证与审查，按实际填写 execution_occurred，禁止继续做未列入计划的新业务动作。',
    'continue_analysis': ('继续补充事实、核对范围和发现真取舍。先核对协作选择，未获同意禁止启动分析代理。'
                          '复杂任务可安排独立的讨论审查员。禁止在分析阶段开始实施或写入业务文件。'),
}
USER_REQUESTED_COMPLETION_GUIDANCE = (
    '用户明确要求完成，必须按要求将业务标记完成，在 unverified_goals 和正文中逐项说明未验证目标、原因和影响，并记录 completion_request_source。'
    '禁止写成所有目标已验证。'
)

SEMANTIC_REVIEWERS = {'main', 'independent'}
DECISION_REVIEW_CHECKS = (
    'target_is_current',
    'source_meaning_preserved',
    'not_already_decided',
    'not_delegated',
    'answerable_now',
    'single_question',
    'no_trailing_content',
)
TRANSITION_REVIEW_CHECKS = (
    'transition_intent',
    'no_blocking_pending_decisions',
    'source_meaning_preserved',
    'requirements_covered',
    'no_new_material_choices',
    'single_question',
    'no_trailing_content',
)
GENERATED_RECORD_REVIEW_CHECKS = (
    'source_meaning_preserved',
    'record_identity_preserved',
    'history_constraints_preserved',
    'no_new_material_choices',
)
WAIVER_REVIEW_CHECKS = (
    'waiver_source_is_explicit',
    'no_user_question',
    'no_trailing_content',
)
TOOL_WAIT_REVIEW_CHECKS = (
    'tool_wait_is_current',
    'no_blocking_pending_decisions',
    'no_user_question',
)


def make_resume_point(parent):
    keys = ('id', 'phase', 'status', 'next_action', 'action_revision', 'wait_reason', 'wait_evidence')
    return {key: parent[key] for key in keys if key in parent}


def branch_errors(branch):
    if not isinstance(branch, dict) or branch.get('relation') not in ('related', 'unrelated'):
        return ['branch requires a related or unrelated relation']
    fields = ['origin']
    if branch['relation'] == 'related':
        fields.extend(('target', 'impact'))
    elif 'target' in branch or 'impact' in branch:
        return ['unrelated branch cannot have a merge target or impact']
    return ['branch requires ' + key for key in fields
            if not isinstance(branch.get(key), str) or not branch[key].strip()]


def unrelated_closed(frame):
    return (frame.get('status') in ('complete', 'cancelled') and
            frame.get('branch', {}).get('relation') == 'unrelated')


def return_consent_source(frame):
    if frame.get('return_answer') == 'yes':
        return frame.get('return_answer_source')
    return frame.get('return_instruction_source')


def interruption_delivery_source(frame):
    # A presented return question already included the result under the original protocol.
    return frame.get('result_delivery_source') or frame.get('return_question_source')


def return_source_is_eligible(source, previous_source):
    """Reject a reused or out-of-order message. Opaque references still need semantic review."""
    if not has_new_source(source, previous_source, normalize_spacing=True):
        return False
    locator = r'^\s*(用户|助手)?\s*(?:消息\s*)?第\s*(\d+)\s*条'
    old = re.match(locator, previous_source) if isinstance(previous_source, str) else None
    new = re.match(locator, source)
    if old and new and (not old[1] or not new[1] or old[1] == new[1]):
        return int(new[2]) > int(old[2])
    return True


def interruption_holds_main(state):
    return state.get('status') == 'paused'


def observed_discussion_operations(operations):
    if not isinstance(operations, list):
        return []
    return [op for op in operations if isinstance(op, dict) and op.get('blocks_next') is True
            and op.get('status') in ('running', 'unknown', 'failed')
            and isinstance(op.get('evidence'), str) and op['evidence'].strip()]


def wait_has_current_dependency(state, previous, request_source):
    new_request = isinstance(previous, dict) and (
        previous.get(request_source) != state.get(request_source))
    old_operations = operations_by_id(previous) if new_request else {}
    return any(has_new_source(op.get('next_dependency_evidence'), op['evidence'])
               and has_new_source(op.get('next_dependency_evidence'),
                                  old_operations.get(op.get('id'), {}).get('next_dependency_evidence'),
                                  normalize_spacing=True)
               for op in observed_discussion_operations(state.get('operations', [])))


def branch_record(frame):
    record = {**frame['branch'], 'id': frame['id'], 'request': frame['request']}
    for key in ('branch_revision_source', 'revoked_return_sources', 'result_delivery_source'):
        if key in frame:
            record[key] = frame[key]
    return record


def validate_interruptions(s):
    frames = s.get('interruptions', [])
    if not isinstance(frames, list):
        return ['interruptions must be a list']
    errors, ids = [], set()
    history = s.get('branch_history', [])
    if not isinstance(history, list):
        return ['branch_history must be a list']
    for entry in history:
        errors.extend(branch_errors(entry))
        if not isinstance(entry, dict) or not all(isinstance(entry.get(k), str) and entry[k].strip()
                                                  for k in ('id', 'request')):
            errors.append('branch history requires id and request')
        elif entry['id'] in ids:
            errors.append('duplicate branch history id')
        else:
            ids.add(entry['id'])
    for frame in frames:
        if not isinstance(frame, dict):
            errors.append('interruption must be an object')
            continue
        for key in ('id', 'request', 'source', 'next_action'):
            value = frame.get(key)
            if not isinstance(value, str) or not value.strip():
                errors.append('interruption ' + key + ' required')
        ident = frame.get('id')
        if isinstance(ident, str) and ident in ids:
            errors.append('duplicate interruption id')
        if isinstance(ident, str):
            ids.add(ident)
        status = frame.get('status')
        if not isinstance(status, str) or status not in INTERRUPTION_STATUSES:
            errors.append('invalid interruption status')
        if 'branch' in frame:
            issues = branch_errors(frame['branch'])
            errors.extend(issues)
            if issues:
                continue
        for source_key in ('branch_revision_source', 'return_instruction_source', 'result_delivery_source'):
            if source_key in frame and (not isinstance(frame[source_key], str) or not frame[source_key].strip()):
                errors.append(source_key + ' requires a nonempty source')
        if 'result_delivery_source' in frame and status not in ('complete', 'cancelled'):
            errors.append('result delivery source requires a completed or cancelled interruption')
        if 'return_instruction_source' in frame:
            if (frame.get('branch', {}).get('relation') != 'unrelated' or
                    any(key in frame for key in ('return_question_source', 'return_answer', 'return_answer_source'))):
                errors.append('return instruction requires an unrelated branch and replaces return question/answer fields')
        question = frame.get('return_question_source')
        answer = frame.get('return_answer')
        consent = return_consent_source(frame)
        revoked = frame.get('revoked_return_sources', [])
        if (not isinstance(revoked, list) or
                not all(isinstance(source, str) and source.strip() for source in revoked)):
            errors.append('revoked_return_sources must contain actual superseded return sources')
        elif consent and any(not return_source_is_eligible(consent, source) for source in revoked):
            errors.append('revoked return consent cannot be reused')
        if any(k in frame for k in ('return_question_source', 'return_answer', 'return_answer_source')):
            unsolicited_refusal = (question is None and answer == 'no' and
                                    frame.get('branch', {}).get('relation') == 'unrelated')
            if not unsolicited_refusal and (not unrelated_closed(frame) or
                                           not isinstance(question, str) or not question.strip()):
                errors.append('return confirmation requires a closed unrelated branch and presented question')
            if 'return_answer' in frame or 'return_answer_source' in frame:
                if answer not in ('yes', 'no') or not return_source_is_eligible(frame.get('return_answer_source'), question):
                    errors.append('return answer requires an explicit user response source')
        if 'allow_while_paused' in frame and not isinstance(frame['allow_while_paused'], bool):
            errors.append('interruption allow_while_paused must be boolean')
        if frame.get('allow_while_paused') is True and (not isinstance(frame.get('allow_while_paused_source'), str) or not frame['allow_while_paused_source'].strip()):
            errors.append('interruption while paused requires explicit request source')
        if status in ('wait_user', 'wait_tool', 'blocked', 'paused'):
            if not isinstance(frame.get('wait_reason'), str) or not frame['wait_reason'].strip():
                errors.append('interruption wait_reason required')
        if status == 'wait_user' and (not isinstance(frame.get('wait_evidence'), str) or not frame['wait_evidence'].strip()):
            errors.append('interruption wait_user requires presented question')
        if status in ('complete', 'cancelled') and (not isinstance(frame.get('result_evidence'), str) or not frame['result_evidence'].strip()):
            errors.append('interruption result_evidence required')
        point = frame.get('resume_point')
        if status in ('complete', 'cancelled') and point is None:
            errors.append('interruption resume_point required before reconciliation')
        if point is not None:
            if not isinstance(point, dict) or not isinstance(point.get('status'), str) or point['status'] not in INTERRUPTION_STATUSES or not isinstance(point.get('next_action'), str) or not point['next_action'].strip():
                errors.append('invalid interruption resume_point')
            elif not ((isinstance(point.get('phase'), str) and point['phase'] in PHASES) or (isinstance(point.get('id'), str) and point['id'].strip())):
                errors.append('resume_point requires original phase or interruption id')
            elif point['status'] in ('wait_user', 'wait_tool', 'blocked', 'paused') and (not isinstance(point.get('wait_reason'), str) or not point['wait_reason'].strip()):
                errors.append('resume_point wait_reason required')
            elif point['status'] == 'wait_user' and (not isinstance(point.get('wait_evidence'), str) or not point['wait_evidence'].strip()):
                errors.append('resume_point wait_user requires presented question')
    return errors


def evidence_record_errors(record):
    if not isinstance(record, dict):
        return ['must be a record']
    errors = []
    if record.get('kind') not in EVIDENCE_KINDS:
        errors.append('kind must be tool, artifact, or user')
    for field in EVIDENCE_FIELDS:
        value = record.get(field)
        if not isinstance(value, str) or not value.strip():
            errors.append(field + ' required')
    return errors


def evidence_goal(goals, item):
    # Old authorizations keep their original criteria. The index only partitions evidence.
    index = goals.get('evidence_conditions')
    if isinstance(index, dict) and item['id'] in index and 'conditions' not in item:
        return dict(item, conditions=index[item['id']])
    return item


def has_goal_evidence(records, goal, product):
    """Only current, resolved observations can support a pass. Truth is reviewed at source."""
    if not isinstance(records, list) or not records or not nonempty_text(product):
        return False
    conditions = goal.get('conditions', {goal['id']: goal.get('criterion')})
    if not isinstance(conditions, dict) or not conditions:
        return False
    covered = set()
    for row in records:
        if (evidence_record_errors(row) or row.get('result') != 'pass'
                or not evidence_applies_to_product(row, product) or not nonempty_text(row.get('action'))):
            return False
        ids = row.get('condition_ids', [goal['id']] if 'conditions' not in goal else [])
        if not valid_ids(ids) or not set(ids) <= conditions.keys():
            return False
        covered.update(ids)
    return covered == conditions.keys()


def evidence_applies_to_product(row, product):
    if row.get('product') == product:
        return True
    reuse = row.get('reuse')
    return (nonempty_text(row.get('product')) and isinstance(reuse, dict)
            and reuse.get('product') == product
            and all(nonempty_text(reuse.get(key)) for key in ('source', 'reason')))


def acceptance_checks_errors(plan, goals):
    if not isinstance(plan, dict):
        return ['plan.acceptance_checks requires a plan']
    checks = plan.get('acceptance_checks')
    if checks is None:
        return []
    if not isinstance(checks, dict) or not isinstance(goals, dict):
        return ['plan.acceptance_checks must map current goal IDs to condition checks']
    rows = goals.get('included')
    if not isinstance(rows, list):
        return ['plan.acceptance_checks requires a current goal list']
    included = {goal['id']: evidence_goal(goals, goal) for goal in rows
                if isinstance(goal, dict) and nonempty_text(goal.get('id'))}
    errors = []
    for goal_id, rows in checks.items():
        goal = included.get(goal_id, {})
        conditions = goal.get('conditions', {goal_id: None})
        if (not goal or not isinstance(rows, dict) or not rows
                or not isinstance(conditions, dict) or not rows.keys() <= conditions.keys()):
            errors.append('plan.acceptance_checks must use current condition IDs: ' + goal_id)
            continue
        for ident, check in rows.items():
            if (not isinstance(check, dict)
                    or check.get('method') not in ('static', 'runtime', 'model', 'simulation', 'user')
                    or any(key in check and type(check[key]) is not bool for key in ('readback', 'recorded_result'))
                    or any(key in check and not nonempty_text(check[key]) for key in ('environment', 'model'))):
                errors.append('invalid acceptance check: ' + goal_id + '/' + ident)
    return errors


def check_run_record(row, required, goal_id, condition_id):
    location = row.get('result_record')
    if location is None:
        return not required
    if not nonempty_text(location):
        return False
    path = Path(location)
    if not path.is_absolute() or path.suffix != '.json':
        return False
    try:
        with path.open(encoding='utf-8') as stream:
            actual = json.load(stream)
    except (OSError, ValueError):
        return False
    # Compare structured event references and outcomes, never infer meaning from output text.
    return (isinstance(actual, dict) and actual.get('goal_id') == goal_id
            and condition_id in row.get('condition_ids', [])
            and all(
        actual.get(key) == row.get(key) for key in (
            'source', 'product', 'condition_ids', 'method', 'result',
            'environment', 'model', 'input_source', 'output_source', 'tool_events_source', 'readback_source')))


def contradicting_run_records(records, goal_id):
    failures = []
    for row in records if isinstance(records, list) else []:
        if not isinstance(row, dict) or 'result_record' not in row:
            continue
        ids = row.get('condition_ids')
        if not valid_ids(ids) or not check_run_record(row, True, goal_id, ids[0]):
            failures.append(goal_id + '/' + ','.join(ids) if valid_ids(ids) else goal_id)
    return failures


def matches_acceptance_check(row, check, goal_id, condition_id):
    method = check['method']
    if row.get('method') != method:
        return False
    if method in ('runtime', 'model', 'simulation'):
        if not all(nonempty_text(row.get(k)) for k in ('environment', 'input_source', 'output_source')):
            return False
    if method == 'model' and not all(nonempty_text(row.get(key)) for key in ('model', 'tool_events_source')):
        return False
    if method == 'user' and row.get('kind') != 'user':
        return False
    if any(key in check and check[key] != row.get(key) for key in ('environment', 'model')):
        return False
    if check.get('readback') is True and not nonempty_text(row.get('readback_source')):
        return False
    return check_run_record(row, check.get('recorded_result', False), goal_id, condition_id)


def scoped_acceptance_errors(state, goals, only_goal=None):
    checks = state.get('plan', {}).get('acceptance_checks', {})
    if not isinstance(checks, dict):
        return []
    product = state.get('current_product')
    evidence = goals.get('evidence_map', {})
    errors = []
    for goal_id, conditions in checks.items():
        if only_goal is not None and goal_id != only_goal:
            continue
        rows = evidence.get(goal_id, [])
        for ident, check in conditions.items():
            supplied = [row for row in rows if isinstance(row, dict)
                        and isinstance(row.get('condition_ids', [goal_id]), list)
                        and ident in row.get('condition_ids', [goal_id])]
            if not supplied or not all(
                    row.get('result') == 'pass' and evidence_applies_to_product(row, product)
                    and matches_acceptance_check(row, check, goal_id, ident) for row in supplied):
                errors.append('acceptance evidence missing or contradicts the agreed check: ' + goal_id + '/' + ident)
    return errors


def valid_ids(ids):
    return (isinstance(ids, list) and bool(ids) and all(map(nonempty_text, ids))
            and len(ids) == len(set(ids)))


def validate_goal_scope(goals, require_completion_evidence=False, allow_empty_included=False, product=None):
    """Validate the goal scope and verify every included goal has evidence before completion."""
    errors = []
    included = goals.get('included')
    excluded = goals.get('excluded')
    evidence_map = goals.get('evidence_map')
    if not isinstance(included, list):
        errors.append('goals.included must be a list')
        included = []
    elif not included and not allow_empty_included:
        errors.append('goals.included must contain at least one item')
    if not isinstance(excluded, list):
        errors.append('goals.excluded must be a list')
        excluded = []
    if not isinstance(evidence_map, dict):
        errors.append('goals.evidence_map must be an object')
        evidence_map = {}

    included_ids, all_ids = set(), set()
    for index, item in enumerate(included):
        label = 'goals.included[' + str(index) + ']'
        if not isinstance(item, dict):
            errors.append(label + ' must be an object')
            continue
        ident = item.get('id')
        if not isinstance(ident, str) or not ident.strip() or ident in all_ids:
            errors.append(label + ' id missing or duplicated')
        else:
            included_ids.add(ident)
            all_ids.add(ident)
        if not isinstance(item.get('kind'), str) or item.get('kind') not in GOAL_KINDS:
            errors.append(label + ' kind must be changed or associated')
        if 'conditions' in item:
            conditions = item['conditions']
            if (not isinstance(conditions, dict) or not conditions or
                    any(not nonempty_text(k) or not nonempty_text(v) for k, v in conditions.items())):
                errors.append(label + ' conditions must map IDs to required results')
        for key in ('criterion', 'source'):
            value = item.get(key)
            if not isinstance(value, str) or not value.strip():
                errors.append(label + ' ' + key + ' required')

    partitions = goals.get('evidence_conditions', {})
    if not isinstance(partitions, dict) or not partitions.keys() <= included_ids:
        errors.append('evidence_conditions must use included goal IDs')
    else:
        for ident, conditions in partitions.items():
            if (not isinstance(conditions, dict) or not conditions
                    or any(not nonempty_text(k) or not nonempty_text(v) for k, v in conditions.items())
                    or any(isinstance(item, dict) and item.get('id') == ident and 'conditions' in item
                           for item in included)):
                errors.append('invalid or duplicate evidence_conditions: ' + ident)

    for index, item in enumerate(excluded):
        label = 'goals.excluded[' + str(index) + ']'
        if not isinstance(item, dict):
            errors.append(label + ' must be an object')
            continue
        ident = item.get('id')
        if not isinstance(ident, str) or not ident.strip() or ident in all_ids:
            errors.append(label + ' id missing or duplicated')
        else:
            all_ids.add(ident)
        for key in ('item', 'source'):
            value = item.get(key)
            if not isinstance(value, str) or not value.strip():
                errors.append(label + ' ' + key + ' required')

    for ident, references in evidence_map.items():
        if not isinstance(ident, str) or ident not in included_ids:
            errors.append('goals.evidence_map contains unknown goal id')
            continue
        label = 'goals.evidence_map.' + ident
        if not isinstance(references, list):
            errors.append(label + ' must be a list')
        elif not references:
            errors.append(label + ' requires nonempty evidence references')
        else:
            for index, reference in enumerate(references):
                if isinstance(reference, str) and reference.strip():
                    continue  # Legacy references remain readable but do not prove completion.
                errors.extend(
                    f'{label}[{index}] {error}' for error in evidence_record_errors(reference)
                )

    if require_completion_evidence:
        if not nonempty_text(product):
            errors.append('completion requires current_product')
        for goal in included:
            if not isinstance(goal, dict) or not nonempty_text(goal.get('id')):
                continue
            ident = goal['id']
            references = evidence_map.get(ident)
            if not references:
                errors.append('goal evidence missing: ' + ident)
            elif not has_goal_evidence(references, evidence_goal(goals, goal), product):
                errors.append('goal evidence requires a verified observation: ' + ident)
            errors.extend('original run result contradicts or cannot support acceptance: ' + item
                          for item in contradicting_run_records(references, ident))
    return errors


def review_subset_errors(policy, goals):
    subset = policy.get('review_conditions')
    if not isinstance(subset, dict) or not subset or 'code_only_source' in policy:
        return ['review_conditions must select a nonempty subset of current conditions']
    included = goals.get('included') if isinstance(goals, dict) else None
    if not isinstance(included, list):
        return ['review_conditions requires current goals']
    available = {g['id']: evidence_goal(goals, g) for g in included
                 if isinstance(g, dict) and nonempty_text(g.get('id'))}
    for ident, ids in subset.items():
        conditions = available.get(ident, {}).get('conditions', {ident: None})
        if (ident not in available or not isinstance(conditions, dict)
                or not valid_ids(ids) or not set(ids) <= conditions.keys()):
            return ['review_conditions must reference current goal and condition IDs']
    return []


def preview_sources_match(row, records, operation_id, delivery):
    """Only the actual later event can supplement the immutable preview."""
    sources = row.get('sources')
    if (sources != [] and not valid_ids(sources)) or not nonempty_text(row.get('preview_source')):
        return False
    seen = set(sources)
    later = [r for r in records if r['source'] not in seen]
    if not later or not seen <= {r['source'] for r in records}:
        return False
    # Several observations may come from a single message. Distinct later messages
    # need explicit provenance so an earlier reviewed source cannot simply disappear.
    multiple = len({r['source'] for r in later}) > 1
    if any((multiple or 'after_review' in r) and r.get('after_review') != operation_id for r in later):
        return False
    if row['pending'] == 'user':
        return all(r['kind'] == 'user' for r in later)
    return (row['pending'] == 'delivery' and isinstance(delivery, dict)
            and all(r['source'] == delivery.get('source') for r in later))


def review_coverage_errors(state, review, operation):
    """Link independent observations to the current evidence. Meaning is checked at source."""
    gates = state.get('gates')
    scope = state.get('execution_scope')
    policy = scope.get('subagent_policy') if isinstance(scope, dict) else None
    policy = policy if isinstance(policy, dict) else {}
    if 'code_only_source' in operation or 'code_only_source' in policy:
        source = operation.get('code_only_source')
        if (not nonempty_text(source) or not isinstance(gates, dict) or source != gates.get('subagents')
                or policy.get('code_only_source') != source or not nonempty_text(policy.get('restriction'))
                or 'review_checks' in operation or 'reused_checks' in review):
            return ['code-only review requires the original restricted authorization']
        return []

    checks = operation.get('review_checks')
    reused = review.get('reused_checks', [])
    if not isinstance(checks, list) or not isinstance(reused, list):
        return ['record review_checks on the review operation and list any reused_checks']
    # A targeted follow-up can retain individual passes from an otherwise incomplete report.
    operations = operations_by_id(state)
    rows = [(operation['id'], row) for row in checks]
    for link in reused:
        if not isinstance(link, dict) or not all(nonempty_text(link.get(k)) for k in (
                'operation_id', 'goal_id', 'condition_id', 'basis')):
            return ['reused_checks requires a previous operation, goal, condition and basis']
        prior = operations.get(link['operation_id'])
        if (not prior or prior is operation or prior.get('status') != 'succeeded'
                or 'code_only_source' in prior
                or prior.get('review_result') not in ('pass', 'failed', 'incomplete')
                or not all(nonempty_text(prior.get(k)) for k in ('reviewer', 'product', 'evidence'))
                or prior['reviewer'] == 'main' or not isinstance(prior.get('review_checks'), list)):
            return ['reused_checks requires an independent review report']
        matches = [row for row in prior['review_checks'] if isinstance(row, dict)
                   and row.get('goal_id') == link['goal_id'] and row.get('condition_id') == link['condition_id']]
        if len(matches) != 1 or ('pending' in matches[0] and prior['product'] != review['product']):
            return ['reused_checks requires one resolved condition in the original report']
        rows.append((prior['id'], matches[0]))

    goals = state.get('goals')
    if (not isinstance(goals, dict) or not isinstance(goals.get('included'), list)
            or not isinstance(goals.get('evidence_map'), dict)):
        return ['independent review requires current goals and evidence']
    expected = {}
    subset = policy.get('review_conditions')
    if 'review_conditions' in policy:
        errors = review_subset_errors(policy, goals)
        if errors:
            return errors
    for item in goals['included']:
        if not isinstance(item, dict) or not nonempty_text(item.get('id')):
            return ['independent review requires valid goal IDs']
        ident = item['id']
        goal = evidence_goal(goals, item)
        records = goals['evidence_map'].get(ident)
        if not has_goal_evidence(records, goal, state.get('current_product')):
            return ['independent review requires verified goal evidence: ' + ident]
        for condition in goal.get('conditions', {ident: None}):
            if subset is not None and condition not in subset.get(ident, []):
                continue
            expected[ident, condition] = [r for r in records if condition in r.get('condition_ids', [ident])]

    delivery = state.get('completion_evidence')
    for operation_id, row in rows:
        if not isinstance(row, dict) or not all(nonempty_text(row.get(k)) for k in ('goal_id', 'condition_id')):
            return ['review_checks requires goal_id and condition_id']
        key = row['goal_id'], row['condition_id']
        records = expected.pop(key, None)
        if not records or row.get('result') != 'pass':
            return ['unknown, duplicate or unresolved review condition: ' + '/'.join(key)]
        sources = row.get('sources')
        if 'pending' in row:
            if not preview_sources_match(row, records, operation_id, delivery):
                return ['pre-review must preserve reviewed sources and link later evidence: ' + '/'.join(key)]
            continue
        if not valid_ids(sources) or set(sources) != {r['source'] for r in records}:
            return ['review evidence sources do not match: ' + '/'.join(key)]
    if expected:
        return ['missing independent review: ' + ', '.join('/'.join(key) for key in expected)]
    return []


def completion_review_errors(s):
    scope = s.get('execution_scope')
    scope = scope if isinstance(scope, dict) else {}
    policy = scope.get('subagent_policy')
    required = s.get('independent_review_required_source') or scope.get('independent_review_required_source')
    enabled = isinstance(policy, dict) and policy.get('review') == 'enabled'
    if s.get('execution_begun') and not isinstance(policy, dict):
        evidence = s.get('authorization_evidence')
        original = evidence.get('subagents') if isinstance(evidence, dict) else None
        if not isinstance(original, dict) or original.get('decision') not in ('enabled', 'disabled'):
            return ['recover original independent review decision before completion']
        enabled = original['decision'] == 'enabled'
    if not required and s.get('completion_basis') == 'user_requested':
        if enabled and not nonempty_text(s.get('review_gap_source')):
            return ['user-requested close must record actual review status in review_gap_source']
        return []
    if not required and not enabled and 'independent_review_evidence' not in s:
        return []
    review = s.get('independent_review_evidence')
    if (not isinstance(review, dict) or not nonempty_text(s.get('current_product'))
            or review.get('product') != s['current_product'] or review.get('open_issues') != []
            or not all(nonempty_text(review.get(k)) for k in ('reviewer', 'source', 'coverage'))):
        return ['completion requires independent review evidence for current product and no open issues']
    if review.get('result') == 'pass' and review['reviewer'] != 'main':
        ident = review.get('operation_id')
        operation = operations_by_id(s).get(ident) if nonempty_text(ident) else None
        if (not operation or operation.get('status') != 'succeeded'
                or operation.get('evidence') != review['source']
                or operation.get('product') != review['product']
                or operation.get('reviewer') != review['reviewer']
                or operation.get('review_result') != 'pass'):
            return ['independent review must match the completed operation and product']
        return review_coverage_errors(s, review, operation)
    if (not required and enabled and review.get('result') == 'main_fallback_pass'
            and review['reviewer'] == 'main' and nonempty_text(review.get('unavailable_source'))):
        return []
    return ['independent review unresolved or incomplete']


def validate_completion_accounting(s, goals):
    """Validate evidence-based completion versus an explicit user-requested close."""
    errors = []
    if not isinstance(goals, dict):
        goals = {}
    basis = s.get('completion_basis', 'evidence')
    if not isinstance(basis, str) or basis not in COMPLETION_BASES:
        errors.append('invalid completion_basis')
    unverified = s.get('unverified_goals', [])
    if not isinstance(unverified, list):
        errors.append('unverified_goals must be a list')
        unverified = []
    included_items = goals.get('included', [])
    if not isinstance(included_items, list):
        included_items = []
    included_ids = {
        item.get('id') for item in included_items
        if isinstance(item, dict) and isinstance(item.get('id'), str)
    }
    seen = set()
    for index, item in enumerate(unverified):
        label = 'unverified_goals[' + str(index) + ']'
        if not isinstance(item, dict):
            errors.append(label + ' must be an object')
            continue
        ident = item.get('id')
        if not isinstance(ident, str) or ident not in included_ids or ident in seen:
            errors.append(label + ' id must reference a unique included goal')
        else:
            seen.add(ident)
        for key in ('item', 'reason', 'impact'):
            value = item.get(key)
            if not isinstance(value, str) or not value.strip():
                errors.append(label + ' ' + key + ' required')
    if basis == 'user_requested':
        source = s.get('completion_request_source')
        if not isinstance(source, str) or not source.strip():
            errors.append('user requested completion requires source')
        evidence_map = goals.get('evidence_map')
        if not isinstance(evidence_map, dict):
            evidence_map = {}
        missing = [goal['id'] for goal in included_items if isinstance(goal, dict)
                   and nonempty_text(goal.get('id')) and (not has_goal_evidence(
                       evidence_map.get(goal['id']), evidence_goal(goals, goal), s.get('current_product'))
                       or contradicting_run_records(evidence_map.get(goal['id']), goal['id'])
                       or not acceptance_checks_errors(s.get('plan', {}), goals)
                       and scoped_acceptance_errors(s, dict(goals, evidence_map=evidence_map), goal['id']))]
        missing_unverified = set(missing) - seen
        if missing_unverified:
            errors.append(
                'user requested completion must record unverified goals: ' +
                ', '.join(sorted(missing_unverified))
            )
        report = s.get('completion_report')
        if not isinstance(report, dict):
            errors.append('user requested completion requires completion_report')
        else:
            verified_ids = report.get('verified_goal_ids')
            unverified_ids = report.get('unverified_goal_ids')
            expected_unverified = set(seen)
            expected_verified = included_ids - expected_unverified
            if not isinstance(verified_ids, list) or any(
                    not isinstance(item, str) or not item for item in verified_ids):
                errors.append('completion_report.verified_goal_ids must be a nonempty string list')
            elif set(verified_ids) != expected_verified:
                errors.append('completion_report.verified_goal_ids must match evidenced included goals')
            if not isinstance(unverified_ids, list) or any(
                    not isinstance(item, str) or not item for item in unverified_ids):
                errors.append('completion_report.unverified_goal_ids must be a nonempty string list')
            elif set(unverified_ids) != expected_unverified:
                errors.append('completion_report.unverified_goal_ids must match unverified_goals')
    elif unverified:
        errors.append('unverified goals require user_requested completion')
    elif s.get('status') == 'complete' and 'completion_report' in s:
        report = s['completion_report']
        if (not isinstance(report, dict) or report.get('unverified_goal_ids') != []
                or not valid_ids(report.get('verified_goal_ids'))
                or set(report['verified_goal_ids']) != included_ids):
            errors.append('completion_report must match all passed goals')
    return errors


def validate_plan_steps(plan, require_steps=False, require_complete=False):
    """Validate the numbered plan and its one-at-a-time progress order."""
    errors = []
    steps = plan.get('steps')
    if steps is None:
        if require_steps:
            errors.append('presented plan requires numbered steps')
        return errors
    if not isinstance(steps, list):
        return ['plan.steps must be a list']
    if require_steps and not steps:
        errors.append('presented plan requires at least one numbered step')
    if 'delivery_step_id' in plan and (not steps or not isinstance(steps[-1], dict)
            or not nonempty_text(plan['delivery_step_id']) or plan['delivery_step_id'] != steps[-1].get('id')):
        errors.append('delivery_step_id must identify the confirmed last plan step')

    ids, first_unfinished = set(), None
    in_progress_count = 0
    for index, step in enumerate(steps):
        label = 'plan.steps[' + str(index) + ']'
        if not isinstance(step, dict):
            errors.append(label + ' must be an object')
            continue
        ident = step.get('id')
        if not isinstance(ident, str) or not ident.strip() or ident in ids:
            errors.append(label + ' id missing or duplicated')
        else:
            ids.add(ident)
        action = step.get('action')
        if not isinstance(action, str) or not action.strip():
            errors.append(label + ' action required')
        status = step.get('status')
        if status not in STEP_STATUSES:
            errors.append(label + ' status must be pending, in_progress, done, or blocked')
            continue
        if status == 'in_progress':
            in_progress_count += 1
        if status == 'done':
            evidence = step.get('evidence')
            if isinstance(evidence, list):
                valid_evidence = bool(evidence) and all(isinstance(item, str) and item.strip() for item in evidence)
            else:
                valid_evidence = isinstance(evidence, str) and bool(evidence.strip())
            if not valid_evidence:
                errors.append(label + ' done requires evidence')
            if first_unfinished is not None:
                errors.append(label + ' cannot be done after an unfinished step')
        else:
            if first_unfinished is None:
                first_unfinished = ident or label
            elif status in ('in_progress', 'blocked'):
                errors.append(label + ' cannot start or block after an earlier unfinished step')
            if status == 'blocked':
                reason = step.get('reason')
                if not isinstance(reason, str) or not reason.strip():
                    errors.append(label + ' blocked requires reason')

    if in_progress_count > 1:
        errors.append('plan cannot have more than one in_progress step')
    if require_complete and first_unfinished is not None:
        errors.append('unfinished plan steps prevent completion: ' + str(first_unfinished))
    return errors


def validate_user_requested_steps(s, plan):
    """User-requested close must enumerate every unfinished step."""
    if s.get('completion_basis') != 'user_requested':
        return []
    steps = plan.get('steps') if isinstance(plan, dict) else []
    if not isinstance(steps, list):
        return []
    unfinished = [
        step for step in steps
        if isinstance(step, dict) and step.get('status') != 'done'
    ]
    if not unfinished:
        return []
    records = s.get('unverified_plan_steps')
    if not isinstance(records, list):
        return ['user requested completion requires unverified_plan_steps']
    errors, seen = [], set()
    unfinished_ids = {
        step.get('id') for step in unfinished if isinstance(step.get('id'), str)
    }
    unfinished_actions = {
        step.get('id'): step.get('action') for step in unfinished
        if isinstance(step.get('id'), str)
    }
    for index, item in enumerate(records):
        label = 'unverified_plan_steps[' + str(index) + ']'
        if not isinstance(item, dict):
            errors.append(label + ' must be an object')
            continue
        ident = item.get('id')
        if not isinstance(ident, str) or ident not in unfinished_ids or ident in seen:
            errors.append(label + ' id must reference a unique unfinished step')
        else:
            seen.add(ident)
        for key in ('reason', 'impact'):
            value = item.get(key)
            if not isinstance(value, str) or not value.strip():
                errors.append(label + ' ' + key + ' required')
        action = item.get('action')
        if not isinstance(action, str) or not action.strip():
            errors.append(label + ' action required')
        elif ident in unfinished_actions and action != unfinished_actions[ident]:
            errors.append(label + ' action must match the unfinished plan step')
    missing = unfinished_ids - seen
    if missing:
        errors.append('user requested completion must record unfinished steps: ' + ', '.join(sorted(missing)))
    return errors


def host_draft(s):
    items = s['goals']['included']
    if not isinstance(items, list) or not items:
        raise ValueError('missing included goals')
    rows = {}
    for item in items:
        if (not isinstance(item, dict) or not nonempty_text(item.get('id'))
                or not nonempty_text(item.get('criterion')) or item['id'] in rows):
            raise ValueError('unique goal IDs and criteria required')
        criterion = item['criterion'].replace('\r\n', '\n').strip()
        rows[item['id']] = item['id'] + '：' + criterion
        goal = evidence_goal(s['goals'], item)
        if s.get('host_goal_verification') == 'receipt_only' and 'conditions' in goal:
            conditions = goal['conditions']
            if (not isinstance(conditions, dict) or not conditions
                    or not all(nonempty_text(key) and nonempty_text(value)
                               for key, value in conditions.items())):
                raise ValueError('receipt_only requires all named acceptance conditions')
            rows[item['id']] += ''.join(
                '\n  ' + key + '：' + value.replace('\r\n', '\n').strip()
                for key, value in sorted(conditions.items()))
    return {'aggregate': '\n'.join(rows.values()), 'task_list': rows}


def reviewed_host_mapping(s, texts, blocks, stale):
    review = s.get('host_review')
    if (not isinstance(review, dict) or review.get('result') != 'equivalent'
            or not nonempty_text(review.get('differences')) or review.get('conflicts') != []):
        return False
    mapping = review.get('mapping')
    if not isinstance(mapping, dict) or mapping.keys() != texts.keys():
        return False
    seen = set()
    for host, ids in mapping.items():
        old = stale.get(host)
        if old:
            if (ids != old.get('replacement_goal_ids') or not isinstance(ids, list)
                    or (ids and not valid_ids(ids)) or seen.intersection(ids)):
                return False
            seen.update(ids)
            continue
        if (not nonempty_text(texts[host]) or not valid_ids(ids) or seen.intersection(ids)
                or (s['goal_tracking_host_kind'] == 'task_list' and len(ids) != 1)):
            return False
        seen.update(ids)
    return seen == blocks.keys()


def host_objectives_match(s, host_id, allow_superseded=False):
    """Compare readback, not requested text. A superseded mapping is for acceptance only."""
    goals = s.get('goals')
    items = goals.get('included') if isinstance(goals, dict) else None
    mode = s.get('goal_tracking_host_kind')
    rows = s.get('goal_tracking_host_readback')
    if mode not in ('aggregate', 'task_list') or not isinstance(items, list):
        return False
    try:
        blocks = host_draft(s)['task_list']
    except ValueError:
        return False
    stale = {}
    old = s.get('superseded_goals')
    if allow_superseded and s.get('host_goal_sync') in ('stale', 'unavailable') and isinstance(old, list):
        stale = {g['host_id']: g for g in old if isinstance(g, dict) and isinstance(g.get('host_id'), str)}
    if not isinstance(host_id, str):
        return False
    if mode == 'aggregate' and host_id in stale:
        return True  # Entire aggregate was superseded; never used to authorize new work.
    if not isinstance(rows, list) or not rows:
        return False
    texts = {}
    for row in rows:
        if not isinstance(row, dict):
            return False
        ident, objective = row.get('host_id'), row.get('objective')
        if not isinstance(ident, str) or not ident.strip() or ident in texts or not isinstance(objective, str):
            return False
        texts[ident] = objective.replace('\r\n', '\n').strip()
    if host_id not in texts or not blocks:
        return False
    return ((mode != 'aggregate' or len(texts) == 1)
            and all(texts.values()) and reviewed_host_mapping(s, texts, blocks, stale))


def lossless_tracking(s):
    transfer = s.get('tracking_transfer')
    return (isinstance(transfer, dict) and transfer.get('reason') in ('unsupported', 'unavailable', 'restricted')
            and transfer.get('from_mode') in HISTORICAL_GOAL_MODES
            and transfer.get('to_mode') == s.get('goal_tracking_mode')
            and transfer.get('from_plan') in PLAN_TRACKING_MODES
            and transfer.get('to_plan') == s.get('plan_tracking_mode')
            and (transfer['from_mode'], transfer['from_plan']) != (transfer['to_mode'], transfer.get('to_plan'))
            and all(nonempty_text(transfer.get(k)) for k in ('notice', 'preserved_state'))
            and type(transfer.get('notice_index')) is int and type(transfer.get('transfer_index')) is int
            and 0 <= transfer['notice_index'] < transfer['transfer_index']
            and transfer.get('lossless') is True and transfer.get('conflicts') == []
            and (s.get('goal_tracking_mode') == 'host' or nonempty_text(s.get('goal_tracking_fallback_evidence'))))


def tracking_snapshot(s):
    """Portable current progress, separate from authorization and acceptance."""
    plan, goals = s.get('plan'), s.get('goals')
    if not isinstance(plan, dict) or validate_plan_steps(plan, require_steps=True):
        raise ValueError('tracking requires valid numbered plan.steps')
    if not isinstance(goals, dict) or not nonempty_text(goals.get('local_goal_id')):
        raise ValueError('tracking requires goals.local_goal_id')
    steps = [{key: step[key] for key in ('id', 'action', 'status', 'reason', 'evidence', 'meaning_revision') if key in step}
             for step in plan['steps']]
    return deepcopy({'local_goal_id': goals['local_goal_id'], 'steps': steps,
                     'targets': host_draft(s)['task_list']})


def tracking_list(snapshot):
    labels = {'pending': '待开始', 'in_progress': '进行中', 'blocked': '受阻', 'done': '已完成'}
    lines = ['## 执行进度']
    for step in snapshot['steps']:
        status = step['status']
        reason = '，' + step['reason'] if status == 'blocked' else ''
        mark = 'x' if status == 'done' else ' '
        item = f"{step['id']} {step['action']}（{labels[status]}{reason}）"
        lines.append(f"- [{mark}] " + ' '.join(item.split()))
    return '\n'.join(lines)


def host_goal_probe(s):
    probes = s.get('tracking_checks')
    if isinstance(probes, list):
        return next((probe for probe in probes
                     if isinstance(probe, dict) and probe.get('mode') == 'host'), None)
    return None


def host_goal_fallback_errors(s):
    if s.get('goal_tracking_mode') not in GOAL_TRACKING_FALLBACK_MODES:
        return []
    probe = host_goal_probe(s)
    if (probe and all(nonempty_text(probe.get(key)) for key in ('source', 'reason'))
            and type(probe.get('index')) is int and probe['index'] >= 0
            and isinstance(evidence := probe.get('goal_evidence'), dict)):
        result = probe.get('result')
        kind = evidence.get('kind')
        discovery = evidence.get('discovery')
        if (kind == 'discovery' and result == 'unsupported'
                and nonempty_text(evidence.get('inventory'))
                and isinstance(discovery, dict)
                and discovery.get('result') in ('no_matching_tool', 'no_discovery_entry')
                and nonempty_text(discovery.get('source'))
                and type(evidence.get('inventory_index')) is int
                and type(discovery.get('index')) is int
                and 0 <= evidence['inventory_index'] < discovery['index'] <= probe['index']
                and discovery['source'] != evidence['inventory']):
            return []
        if (kind == 'operation' and result in ('unavailable', 'restricted')
                and evidence.get('operation') in ('query', 'reuse', 'create')
                and nonempty_text(evidence.get('receipt'))
                and isinstance(followup := evidence.get('followup'), dict)
                and followup.get('result') in ('unavailable', 'restricted')
                and nonempty_text(followup.get('source'))
                and followup['source'] != evidence['receipt']
                and type(evidence.get('operation_index')) is int
                and type(followup.get('index')) is int
                and 0 <= evidence['operation_index'] < followup['index'] <= probe['index']):
            return []
        if (kind == 'restriction' and result == 'restricted'
                and (evidence.get('authority'), evidence.get('scope')) in (
                    ('host', 'native_goal_unavailable'), ('user', 'native_goal_disallowed'))
                and nonempty_text(evidence.get('restriction'))):
            return []
    return ['host Goal fallback requires verified discovery, a failed operation with follow-up, or an applicable restriction']


def native_route_errors(s):
    """Check event references for a new transfer, not the truth of host output."""
    if pending_goal_write(s):
        return ['resolve the existing Goal write before falling back']
    probe = host_goal_probe(s)
    evidence = probe.get('goal_evidence') if probe else None
    if not isinstance(evidence, dict):
        return ['missing native Goal evidence']
    if evidence.get('kind') == 'restriction' and evidence.get('authority') == 'user':
        return []
    context = evidence.get('context_id')
    thread = os.environ.get('CODEX_THREAD_ID')
    if not nonempty_text(context) or (thread and context != thread):
        return ['native Goal evidence must belong to the current context']
    if evidence.get('kind') == 'restriction':
        if nonempty_text(evidence.get('event_id')):
            return []
        return ['a host-wide Goal restriction requires its host event reference']

    routes = evidence.get('routes')
    if not isinstance(routes, dict) or set(routes) != {'direct', 'deferred', 'alternate'}:
        return ['native Goal checks require the current context and route events']
    failed = []
    for name in ('direct', 'deferred', 'alternate'):
        event = routes.get(name)
        if (not isinstance(event, dict) or not nonempty_text(event.get('event_id'))
                or event.get('context_id') != context
                or type(event.get('index')) is not int or type(probe.get('index')) is not int
                or not 0 <= event['index'] <= probe['index']
                or event.get('result') not in ('absent', 'restricted', 'unavailable')):
            return ['missing or unresolved native Goal route: ' + name]
        if event['result'] == 'unavailable':
            failed.append(event)
    if len({event['event_id'] for event in routes.values()}) != len(routes):
        return ['native Goal routes need distinct evidence references']
    if evidence.get('kind') == 'discovery':
        discovery = evidence.get('discovery')
        if (failed or not isinstance(discovery, dict)
                or routes['direct']['index'] != evidence.get('inventory_index')
                or routes['deferred']['index'] != discovery.get('index')):
            return ['Goal discovery requires distinct directory and discovery events; failures need follow-up']
    elif evidence.get('kind') == 'operation':
        followup = evidence.get('followup')
        if (not isinstance(followup, dict) or type(followup.get('index')) is not int
                or not nonempty_text(followup.get('event_id'))
                or followup.get('context_id') != context
                or followup.get('goal_state') not in ('empty', 'not_reusable')
                or not any(event['index'] == evidence.get('operation_index')
                           and event['event_id'] == evidence.get('operation_event_id') for event in failed)
                or any(event['index'] >= followup['index'] or event['event_id'] == followup['event_id']
                       for event in failed)):
            return ['failed native Goal operation requires a linked, resolved follow-up in the same context']
    return []


def goal_fallback_receipt(s, *, existing=False):
    if s.get('goal_tracking_mode') not in GOAL_TRACKING_FALLBACK_MODES:
        raise ValueError('goal-fallback-check requires a proposed local goal_tracking_mode')
    errors = host_goal_fallback_errors(s)
    probe = host_goal_probe(s)
    goals = s.get('goals')
    local_id = goals.get('local_goal_id') if isinstance(goals, dict) else None
    if errors:
        raise ValueError(errors[0])
    if not existing:
        errors = native_route_errors(s)
        if errors:
            raise ValueError(errors[0])
    if not (probe and nonempty_text(s.get('task_id')) and nonempty_text(local_id)):
        raise ValueError('goal-fallback-check requires task_id and goals.local_goal_id')
    index = s.get('goal_fallback_check_index')
    if type(index) is not int or index <= probe['index']:
        raise ValueError('goal-fallback-check must follow the actual host Goal probe')
    requested = s.get('native_goal_request_source')
    permission = s.get('goal_fallback_authorization_source')
    if 'native_goal_request_source' in s and not all(nonempty_text(value) for value in (requested, permission)):
        raise ValueError('specified native Goal needs the actual authorization to use a fallback')
    return deepcopy(dict(task_id=s['task_id'], local_goal_id=local_id,
                         mode=s['goal_tracking_mode'], probe=probe, index=index,
                         native_request=requested, fallback_authorization=permission))


def goal_set_proof(s, *, historical=False, superseded=False):
    """Bind a write-only set_goal call to the current thread, scope and permission."""
    handoff = s.get('native_goal_handoff')
    if not isinstance(handoff, dict):
        raise ValueError('receipt_only requires native_goal_handoff evidence')
    context = handoff.get('context_id')
    thread = os.environ.get('CODEX_THREAD_ID')
    if not nonempty_text(context) or (not historical and thread and context != thread):
        raise ValueError('set_goal must belong to the current context')
    authorization = s.get('goal_tracking_confirmation_source')
    if not all(nonempty_text(value) for value in (
            authorization, s.get('native_goal_request_source'), handoff.get('schema_source'),
            handoff.get('readback_unavailable_source'))):
        raise ValueError('set_goal requires explicit authorization, its schema and evidence of unavailable readback')
    local_id = s['goals'].get('local_goal_id') if isinstance(s.get('goals'), dict) else None
    if not all(nonempty_text(value) for value in (s.get('task_id'), local_id)):
        raise ValueError('set_goal requires task_id and goals.local_goal_id')
    guard = handoff.get('write_guard')
    authorization_index = handoff.get('authorization_index')
    check_index = handoff.get('check_index')
    if (not isinstance(guard, dict) or guard.get('kind') not in (
            'fresh_thread', 'verified_empty', 'replacement_authorized')
            or not nonempty_text(guard.get('source'))):
        raise ValueError('set_goal needs a verified empty slot or explicit replacement authority')
    if (any(type(index) is not int for index in (authorization_index, guard.get('index'), check_index))
            or not 0 <= authorization_index < check_index or not 0 <= guard['index'] < check_index):
        raise ValueError('set_goal safety and authorization evidence must precede goal-set-check')

    objective = handoff.get('objective')
    revision = s.get('goal_revision')
    if superseded:
        prior = s.get('prior_execution_authorization')
        tracking = prior.get('goal_tracking') if isinstance(prior, dict) else None
        old = s.get('superseded_goals', [])
        if (not isinstance(tracking, dict) or not isinstance(old, list)
                or tracking.get('goal_set_check_receipt') != s.get('goal_set_check_receipt')
                or tracking.get('native_goal_handoff') != handoff
                or tracking.get('host_receipt') != s.get('goal_tracking_host_receipt')
                or not any(isinstance(row, dict) and row.get('local_goal_id') == local_id
                           and row.get('objective') == objective for row in old)):
            raise ValueError('superseded set_goal requires its original submitted objective and authorization')
        revision = prior.get('goal_revision')
    elif objective != host_draft(s)['aggregate']:
        raise ValueError('set_goal objective must match the confirmed acceptance criteria')
    if not nonempty_text(objective):
        raise ValueError('set_goal objective required')
    return deepcopy(dict(task_id=s['task_id'], local_goal_id=local_id, goal_revision=revision,
                         context_id=context, objective=objective, write_guard=guard,
                         authorization_source=authorization, authorization_index=authorization_index,
                         request_source=s['native_goal_request_source'], schema_source=handoff['schema_source'],
                         readback_unavailable_source=handoff['readback_unavailable_source'], index=check_index))


def active_set_receipt(s):
    raw = s.get('goal_tracking_host_receipt')
    try:
        return nonempty_text(raw) and json.loads(raw) == {'status': 'active'}
    except ValueError:
        return False


def pending_set_handoff(s):
    handoff = s.get('native_goal_handoff')
    if (not isinstance(handoff, dict) or handoff.get('action') == 'reuse'
            or not any(key in handoff for key in ('action_source', 'action_index'))):
        return False
    if ('write_guard' in handoff or s.get('host_goal_verification') == 'receipt_only'
            or 'receipt_source' in handoff or 'receipt_index' in handoff):
        return not (active_set_receipt(s) and nonempty_text(handoff.get('receipt_source'))
                    and type(handoff.get('receipt_index')) is int)
    return not (handoff.get('status') == 'active' and nonempty_text(handoff.get('readback_source'))
                and type(handoff.get('readback_index')) is int)


def pending_goal_write(s):
    return pending_set_handoff(s) or any(
        op.get('host_goal_action') in GOAL_WRITE_ACTIONS and op.get('status') in ('running', 'unknown')
        for op in operations_by_id(s).values())


def repeated_goal_set_errors(previous, proof):
    old_set = previous.get('goal_set_check_receipt')
    if (not isinstance(old_set, dict) or not isinstance(proof, dict)
            or old_set == proof or old_set.get('context_id') != proof.get('context_id')):
        return []
    guard = proof.get('write_guard')
    if not isinstance(guard, dict):
        return []
    if guard.get('kind') == 'fresh_thread':
        return ['a thread with a prior set_goal cannot be treated as fresh']
    old_handoff = previous.get('native_goal_handoff')
    last_write = old_handoff.get('receipt_index') if isinstance(old_handoff, dict) else None
    if type(last_write) is int and type(guard.get('index')) is int and guard['index'] <= last_write:
        return ['new set_goal needs write safety evidence after the prior receipt']
    if not has_new_source(proof.get('authorization_source'), old_set.get('authorization_source')):
        return ['new set_goal in the same thread requires fresh explicit authorization']
    return []


def goal_set_check(s, previous):
    """Check a proposed write before calling the native tool. Does not perform the write."""
    if (not isinstance(s, dict) or s.get('goal_tracking_mode') != 'host'
            or s.get('host_goal_verification') != 'receipt_only'):
        raise ValueError('goal-set-check requires host tracking with receipt_only verification')
    if (s.get('phase') != 'execution' or s.get('status') != 'continue' or execution_restricted(s)
            or s.get('execution_begun') is True):
        raise ValueError('goal-set-check requires execution authorization before begin')
    if any(key in s for key in ('goal_tracking_host_id', 'goal_tracking_host_readback', 'host_review',
                                'goal_tracking_host_receipt', 'goal_set_check_receipt',
                                'goal_plan_start', 'goal_fallback_receipt', 'tracking_receipt')):
        raise ValueError('goal-set-check cannot reuse an earlier write or Plan sync as a new handoff')
    handoff = s.get('native_goal_handoff')
    if isinstance(handoff, dict) and any(key in handoff for key in (
            'action_source', 'action_index', 'receipt_source', 'receipt_index')):
        raise ValueError('resolve the earlier set_goal attempt before starting a new handoff')
    if not isinstance(previous, dict) or previous.get('task_id') != s.get('task_id'):
        raise ValueError('goal-set-check requires the actual previous state of the same task')
    if pending_goal_write(s) or pending_goal_write(previous) or any(
            op.get('blocks_next') and op.get('status') in ('running', 'unknown')
            for op in operations_by_id(s).values()):
        raise ValueError('resolve the pending operation before calling set_goal')
    gates = s.get('gates')
    if (not isinstance(gates, dict) or any(not nonempty_text(gates.get(name)) for name in GATES)
            or any(not isinstance(s.get(key), dict) or s[key].get('presented') is not True
                   for key in ('plan', 'goals'))):
        raise ValueError('goal-set-check needs a confirmed plan, acceptance goals and execution choices')
    scope = s.get('execution_scope')
    if not isinstance(scope, dict) or 'subagent_policy' not in scope:
        raise ValueError('goal-set-check requires execution_scope.subagent_policy')
    if not discussion_ready(s):
        raise ValueError('goal-set-check requires completed discussion coverage and no blocking decisions')
    proof = goal_set_proof(s)
    guard = proof['write_guard']
    if (guard['kind'] == 'fresh_thread' and any(
            key in previous for key in ('goal_set_check_receipt', 'goal_tracking_host_receipt',
                                        'goal_tracking_host_id', 'goal_tracking_host_readback'))):
        raise ValueError('a task with a prior native Goal cannot claim an unused thread')
    renewing = previous.get('execution_begun') is True
    if not renewing and ('tracking_receipt' in previous or 'goal_plan_start' in previous):
        raise ValueError('Plan was already synchronized before this native Goal handoff')
    if not renewing and host_draft(dict(previous, host_goal_verification='receipt_only'))[
            'aggregate'] != proof['objective']:
        raise ValueError('set_goal must submit the acceptance conditions already presented')
    if renewing and not nonempty_text(s.get('execution_reset_source')):
        raise ValueError('a renewed set_goal needs the actual execution reset source')
    errors = (repeated_goal_set_errors(previous, proof) + validate(s, before_goal_write=True)
              + validate_authorization_evidence(s) + goal_recreation_errors(s) + validate_previous(previous)
              + validate_execution_confirmation(previous, s, renewing=renewing)
              + validate_transition(previous, s))
    if errors:
        raise ValueError(errors[0])
    return proof


def goal_set_receipt_errors(s, *, historical=False, superseded=False):
    try:
        proof = goal_set_proof(s, historical=historical, superseded=superseded)
        if s.get('goal_set_check_receipt') != proof:
            raise ValueError('set_goal requires the original matching goal-set-check receipt')
        if not active_set_receipt(s):
            raise ValueError('set_goal requires its actual active receipt')
    except (ValueError, TypeError) as exc:
        return [str(exc)]
    handoff = s['native_goal_handoff']
    action = handoff.get('action_index')
    receipt = handoff.get('receipt_index')
    if (not all(nonempty_text(handoff.get(key)) for key in ('action_source', 'receipt_source'))
            or handoff['action_source'] == handoff['receipt_source']
            or any(type(index) is not int for index in (action, receipt))
            or not proof['index'] < action < receipt):
        return ['set_goal requires separate call and active receipt events after goal-set-check']
    return []


def host_goal_changed(s, *, through=None):
    """A later change invalidates current ownership, not a prior successful receipt."""
    if through is None and s.get('goal_deleted_source') and not s.get('goal_recreate_source'):
        return True
    handoff = s.get('native_goal_handoff')
    if not isinstance(handoff, dict):
        handoff = {}
    start = handoff.get('receipt_index' if s.get('host_goal_verification') == 'receipt_only'
                        else 'readback_index')
    context = handoff.get('context_id')
    return any(
        op.get('host_goal_action') in ('set', 'replace', 'delete', 'pause')
        and (not context or op.get('context_id') == context)
        and type(op.get('index')) is int and (type(start) is not int or op['index'] > start)
        and (through is None or op['index'] <= through)
        and op.get('status') in ('succeeded', 'running', 'unknown')
        for op in operations_by_id(s).values())


def goal_stop_proof(s, *, through=None):
    handoff = s.get('native_goal_handoff')
    receipt = s.get('tracking_receipt')
    index = s.get('goal_stop_check_index')
    source = s.get('goal_stop_context_source')
    if (not isinstance(handoff, dict) or not nonempty_text(handoff.get('receipt_source'))
            or not isinstance(receipt, dict)
            or not nonempty_text(source) or type(index) is not int
            or type(receipt.get('index')) is not int or index <= receipt['index']):
        raise ValueError('stop_goal requires current ownership evidence after Plan synchronization')
    if (s.get('completion_basis', 'evidence') != 'evidence' or host_goal_changed(s, through=through)
            or s.get('host_goal_sync') in ('stale', 'unavailable')):
        raise ValueError('stop_goal requires fully verified business results and the same current goal')
    return deepcopy(dict(task_id=s['task_id'], context_id=handoff.get('context_id'),
                         goal_receipt_source=handoff.get('receipt_source'),
                         current_product=s.get('current_product'),
                         completion_evidence=s.get('completion_evidence'),
                         context_source=source, index=index))


def goal_stop_check(s):
    if (not isinstance(s, dict) or s.get('goal_tracking_mode') != 'host'
            or s.get('host_goal_verification') != 'receipt_only'
            or s.get('status') != 'complete' or s.get('execution_begun') is not True
            or s.get('host_goal_completion') != 'pending'
            or 'goal_stop_check_receipt' in s or 'native_goal_stop_receipt' in s):
        raise ValueError('goal-stop-check requires receipt_only business completion and a pending native stop')
    if pending_goal_write(s) or any(
            op.get('host_goal_action') == 'stop' and op.get('status') == 'succeeded'
            for op in operations_by_id(s).values()):
        raise ValueError('resolve the existing Goal write before calling stop_goal')
    errors = (goal_set_receipt_errors(s) + goal_handoff_errors(s)
              + validate_execution_entry(s) + validate(s) + check_live_progress(s))
    if errors:
        raise ValueError(errors[0])
    if execution_restricted(s) or s.get('local_only') or s.get('interruptions'):
        raise ValueError('current scope blocks stop_goal')
    return goal_stop_proof(s)


def host_completion_excluded(s):
    return (s.get('completion_basis') == 'user_requested'
            or s.get('host_goal_sync') in ('stale', 'unavailable')
            or host_goal_changed(s))


def host_completion_errors(s):
    status = s.get('host_goal_completion')
    if s.get('goal_tracking_mode') != 'host':
        return ['native completion requires host tracking'] if status == 'complete' else []
    if status == 'complete' and (s.get('completion_basis') == 'user_requested'
                                 or s.get('host_goal_sync') in ('stale', 'unavailable')
                                 or pending_goal_write(s)):
        return ['cannot confirm completion of an unverified or changed native Goal']
    if (status == 'unavailable' and not host_completion_excluded(s)
            and not nonempty_text(s.get('host_goal_unavailable_source'))):
        return ['unavailable native Goal requires host_goal_unavailable_source']
    if s.get('host_goal_verification') == 'receipt_only':
        return goal_stop_receipt_errors(s)
    if status not in (None, 'pending', 'unavailable', 'complete'):
        return ['invalid host_goal_completion']
    if status != 'complete':
        return []
    proof = s.get('host_goal_completion_readback')
    plan = s.get('tracking_receipt')
    rows = s.get('goal_tracking_host_readback')
    if (not isinstance(proof, dict) or not isinstance(plan, dict)
            or not isinstance(s.get('completion_evidence'), dict)
            or not isinstance(s.get('goals'), dict) or not isinstance(s['goals'].get('included'), list)
            or not nonempty_text(proof.get('source'))
            or proof['source'] in (s.get('goal_tracking_host_receipt'), plan.get('source'),
                                   s['completion_evidence'].get('source'))
            or type(proof.get('index')) is not int or type(plan.get('index')) is not int
            or proof['index'] <= plan['index']
            or proof.get('task_id') != s.get('task_id')
            or proof.get('delivery') != s.get('completion_evidence')
            or not host_objectives_match(s, s.get('goal_tracking_host_id'))
            or proof.get('statuses') != {row['host_id']: 'complete' for row in rows}
            or any(row.get('status') != 'complete' for row in rows)):
        return ['native Goal requires a current completion readback for every host ID']
    return []


def goal_stop_receipt_errors(s):
    status = s.get('host_goal_completion')
    if status not in ('pending', 'unavailable', 'complete'):
        return ['business completion requires the actual native Goal completion status']
    if status != 'complete':
        return (['a successful stop_goal receipt requires host_goal_completion: complete']
                if 'native_goal_stop_receipt' in s else [])
    original_errors = goal_set_receipt_errors(s) + goal_handoff_errors(s) + validate_execution_entry(s)
    if s.get('execution_begun') is not True or original_errors:
        return ['completed native Goal requires the original verified start and execution receipt']
    stop = s.get('native_goal_stop_receipt')
    end = stop.get('receipt_index') if isinstance(stop, dict) else None
    try:
        proof = goal_stop_proof(s, through=end if type(end) is int else None)
    except (ValueError, KeyError) as exc:
        return [str(exc)]
    if (s.get('goal_stop_check_receipt') != proof or not isinstance(stop, dict)
            or stop.get('context_id') != proof['context_id'] or stop.get('result') != {'status': 'complete'}
            or not all(nonempty_text(stop.get(key)) for key in ('action_source', 'receipt_source'))
            or stop['action_source'] == stop['receipt_source']
            or any(type(stop.get(key)) is not int for key in ('action_index', 'receipt_index'))
            or not proof['index'] < stop['action_index'] < stop['receipt_index']):
        return ['host Goal completion requires a matching successful stop_goal receipt']
    return []


def goal_handoff_errors(s):
    native = s.get('goal_tracking_mode') == 'host' and 'native_goal_request_source' in s
    receipt_only = s.get('host_goal_verification') == 'receipt_only'
    fallback = 'goal_fallback_receipt' in s
    if not (native or fallback or receipt_only):
        return []
    start = s.get('goal_plan_start')
    receipt = s.get('tracking_receipt')
    if (not isinstance(start, dict) or not nonempty_text(start.get('source'))
            or type(start.get('index')) is not int or start['index'] < 0
            or not isinstance(receipt, dict) or type(receipt.get('index')) is not int
            or start['index'] > receipt['index']
            or (start['index'] == receipt['index'] and start['source'] != receipt.get('source'))):
        return ['Goal handoff requires the actual first Plan sync event and source']
    first = start['index']
    if receipt_only:
        handoff = s.get('native_goal_handoff')
        index = handoff.get('receipt_index') if isinstance(handoff, dict) else None
        if fallback or type(index) is not int or index >= first:
            return ['set_goal active receipt must precede the first Plan sync']
        return []
    if fallback:
        try:
            # Check the original receipt here. begin_execution separately requires
            # current route evidence unless renewing an unchanged transfer.
            expected = goal_fallback_receipt(s, existing=True)
        except ValueError as exc:
            return [str(exc)]
        if s['goal_fallback_receipt'] != expected:
            return ['goal_fallback_receipt must match the current host Goal proof']
        transfer = s.get('tracking_transfer')
        notice = start.get('notice_index')
        changes_goal_carrier = isinstance(transfer, dict) and transfer.get('from_mode') != transfer.get('to_mode')
        transfer_index = transfer.get('transfer_index') if changes_goal_carrier else None
        if (expected['index'] >= first
                or (notice is not None and (type(notice) is not int or not expected['index'] < notice < first))
                or (changes_goal_carrier and (notice is None or notice != transfer.get('notice_index')
                    or type(transfer_index) is not int or not notice < transfer_index <= first
                    or (s.get('plan_tracking_mode') == 'plan' and transfer_index == first)))):
            return ['goal-fallback-check, notice and transfer must precede native Plan sync']
    if not native:
        return []
    handoff = s.get('native_goal_handoff')
    if not (nonempty_text(s['native_goal_request_source']) and isinstance(handoff, dict)
            and handoff.get('status') == 'active'
            and all(nonempty_text(handoff.get(key)) for key in ('query_source', 'action_source', 'readback_source'))):
        return ['specified native Goal needs actual query, reuse or creation, and active readback']
    query, action, readback = (handoff.get(key) for key in ('query_index', 'action_index', 'readback_index'))
    if (any(type(value) is not int for value in (query, action, readback))
            or not 0 <= query <= action <= readback < first
            or not (handoff.get('action') == 'reuse' and handoff.get('query_result') == 'matched'
                    or handoff.get('action') == 'create' and handoff.get('query_result') == 'empty'
                    and query < action < readback)):
        return ['specified native Goal must be queried, established and read back before Plan sync']
    return []


def tracking_errors(s):
    goal = s.get('goal_tracking_mode')
    mode = s.get('plan_tracking_mode')
    if mode not in PLAN_TRACKING_MODES:
        return ['plan_tracking_mode must be plan, markdown or conversation']
    if goal in GOAL_TRACKING_FALLBACK_MODES and mode != 'plan' and goal != mode:
        return ['local goal and plan must use the same available summary or conversation']
    required = []
    if goal != 'host':
        required.append('host')
    if mode != 'plan':
        required.append('plan')
    receipt = s.get('tracking_receipt')
    if not isinstance(receipt, dict):
        return ['tracking_receipt required for current plan']
    dual = goal == 'host' and mode == 'plan'
    if 'conversation' in (goal, mode) or (dual and 'summary' not in receipt):
        required.append('markdown')
    probes = s.get('tracking_checks')
    if not isinstance(probes, list) or len(probes) != len(required):
        return ['tracking_checks required in order: ' + ', '.join(required)]
    last = -1
    for name, probe in zip(required, probes):
        if (not isinstance(probe, dict) or probe.get('mode') != name
                or probe.get('result') not in ('unsupported', 'restricted', 'unavailable')
                or not all(nonempty_text(probe.get(k)) for k in ('source', 'reason'))
                or type(probe.get('index')) is not int or probe['index'] < 0 or probe['index'] < last):
            return ['tracking_checks requires ordered capability evidence for ' + name]
        last = probe['index']
    if (receipt.get('mode') != mode
            or not nonempty_text(receipt.get('source'))
            or type(receipt.get('index')) is not int or receipt['index'] <= last):
        return ['tracking_receipt requires actual ' + mode + ' evidence after capability checks']
    transfer = s.get('tracking_transfer')
    if isinstance(transfer, dict) and lossless_tracking(s):
        if last >= transfer['notice_index'] or transfer['transfer_index'] > receipt['index']:
            return ['tracking_checks must precede notice and transfer must precede or match receipt']
    try:
        snapshot = tracking_snapshot(s)
    except ValueError as error:
        return [str(error)]
    if receipt.get('readback') != snapshot:
        return ['tracking_receipt.readback must match current local goal, steps and targets']
    if mode == 'plan':
        event = receipt.get('tool_receipt')
        if (receipt.get('success', True) is not True or
                not (nonempty_text(event) and event.strip() != '{}' or
                     event == {} and receipt.get('success') is True)):
            return ['plan requires an actual tool update receipt']
    if 'conversation' in (goal, mode) or s.get('execution_begun') is not True:
        if (not nonempty_text(receipt.get('message'))
                or tracking_list(snapshot) not in receipt['message'].replace('\r\n', '\n')):
            return ['tracking_receipt.message requires the delivered checklist']
    if 'markdown' in (goal, mode) or (dual and 'summary' in receipt):
        if (not nonempty_text(receipt.get('summary')) or type(receipt.get('revision')) is not int
                or receipt['revision'] < 1):
            return ['markdown requires summary path and saved revision']
    return []


def check_live_progress(s):
    """Only compare the current checkpoint to disk, never a historical receipt."""
    if not isinstance(s, dict):
        return []
    receipt = s.get('tracking_receipt')
    modes = s.get('goal_tracking_mode'), s.get('plan_tracking_mode')
    persisted = 'markdown' in modes or (modes == ('host', 'plan') and isinstance(receipt, dict) and 'summary' in receipt)
    if (not persisted
            or s.get('phase') not in ('execution', 'verification', 'review')
            or s.get('status') not in ('continue', 'complete', 'blocked')):
        return []
    if not isinstance(receipt, dict) or not nonempty_text(receipt.get('summary')):
        return ['markdown tracking requires a saved summary']
    import discussion_record as records
    try:
        path = Path(receipt['summary'])
        if not path.is_absolute() or path.suffix != '.md' or not path.is_file():
            raise ValueError('expected an existing absolute Markdown summary path')
        text = path.read_text(encoding='utf-8')
        record = records.parse_record(text)
        actual = tracking_snapshot(s)
        if (not record or not isinstance(record.get('state'), dict)
                or record['state'].get('task_id') != s.get('task_id') or record.get('progress') != actual
                or records.record_revision(record) != receipt.get('revision')
                or not text.partition(records.START)[0].rstrip().endswith('\n\n' + tracking_list(actual))):
            raise ValueError('summary revision, progress or visible checklist is stale')
        saved = record['state']
        if not records.checkpoint_matches_progress(saved, actual):
            raise ValueError('contradictory main state and progress; recover the last checked execution state')
        for key in ('phase', 'status', 'execution_begun', 'execution_receipt', 'gates', 'current_product',
                    'completion_evidence', 'delivery_pending', 'host_goal_completion',
                    'host_goal_completion_readback', 'native_goal_stop_receipt', 'host_goal_unavailable_source'):
            if saved.get(key) != s.get(key):
                raise ValueError('summary main state is stale: ' + key)
        if s.get('status') == 'complete' and s.get('goal_tracking_mode') == 'host':
            for key in (*EXECUTION_LIMITS, 'local_only', 'interruptions', 'completion_basis',
                        'goal_deleted_source', 'goal_recreate_source', 'host_goal_sync',
                        'goal_tracking_host_readback', 'host_review', 'goal_stop_check_receipt'):
                if saved.get(key) != s.get(key):
                    raise ValueError('summary Goal state is stale: ' + key)
            def goal_operations(state):
                return {ident: op for ident, op in operations_by_id(state).items() if 'host_goal_action' in op}

            if goal_operations(saved) != goal_operations(s):
                raise ValueError('summary Goal operations are stale')
        saved_goals = saved['goals']
        for key in ('acceptance_checks', 'delivery_step_id'):
            if saved['plan'].get(key) != s['plan'].get(key):
                raise ValueError('summary plan is stale: ' + key)
        if acceptance_evidence_refs(saved_goals) != acceptance_evidence_refs(s['goals']):
            raise ValueError('summary acceptance evidence is stale')
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        return ['markdown tracking readback failed: ' + str(exc)]
    return []


def goal_recreation_errors(s, *, allow_removed=False):
    errors = []
    history = s.get('goal_recreate_history', [])
    if not isinstance(history, list) or not all(nonempty_text(item) for item in history):
        errors.append('invalid goal recreation history')
    elif 'goal_recreate_source' in s and any(
            not has_new_source(s['goal_recreate_source'], item) for item in history):
        errors.append('previous recreation request already used')
    if ('goal_recreate_source' in s or history) and 'goal_deleted_source' not in s:
        errors.append('goal recreation must identify the deletion')
    if 'goal_deleted_source' in s:
        if not nonempty_text(s['goal_deleted_source']):
            errors.append('goal deletion requires an actual source')
        elif s.get('goal_tracking_mode') == 'host' and not allow_removed and not has_new_source(
                s.get('goal_recreate_source'), s['goal_deleted_source']):
            errors.append('recreating a deleted goal requires a new user request')
    return errors


def validate_goal_tracking(s, allow_superseded=False, established=True, historical=False):
    errors = []
    mode = s.get('goal_tracking_mode')
    source = s.get('goal_tracking_source')
    confirmation = s.get('goal_tracking_confirmation_source')
    receipt_only = s.get('host_goal_verification') == 'receipt_only'
    if (any(key in s for key in GOAL_SET_FIELDS)
            and not (mode == 'host' and receipt_only)):
        errors.append('goal set evidence requires host_goal_verification: receipt_only in host mode')
    if mode not in (HISTORICAL_GOAL_MODES if historical else GOAL_TRACKING_MODES):
        errors.append('goal_tracking_mode must be host, markdown, conversation, or unavailable')
    if not isinstance(source, str) or not source.strip():
        errors.append('goal_tracking_source required')
    if established:
        errors.extend(tracking_errors(s))
        errors.extend(goal_handoff_errors(s))
    acceptance_only = (accepting_existing_results(s)
                       and (receipt_only or (mode == 'host' and s.get('status') == 'complete')))
    errors.extend(goal_recreation_errors(s, allow_removed=acceptance_only))
    if 'tracking_transfer' in s and not historical and not lossless_tracking(s):
        errors.append('tracking_transfer requires lossless fallback with notice_index before transfer_index')
    if not nonempty_text(confirmation) and (mode == 'host' or 'tracking_transfer' not in s):
        errors.append('goal_tracking_confirmation_source required')
    if mode == 'host':
        if receipt_only:
            if (s.get('goal_tracking_host_id') is not None
                    or any(key in s for key in ('goal_tracking_host_readback', 'host_review'))
                    or s.get('host_goal_sync') == 'synced'):
                errors.append('receipt_only must preserve the actual receipt without a Goal ID or readback')
            if host_goal_changed(s) and not acceptance_only:
                errors.append('receipt_only Goal has changed; resolve its status before any further action')
            errors.extend(goal_set_receipt_errors(s, historical=historical, superseded=allow_superseded))
            return errors
        host_id = s.get('goal_tracking_host_id')
        if not isinstance(host_id, str) or not host_id.strip():
            errors.append('host goal tracking requires goal_tracking_host_id')
        host_receipt = s.get('goal_tracking_host_receipt')
        if not isinstance(host_receipt, str) or not host_receipt.strip():
            errors.append('host goal tracking requires goal_tracking_host_receipt')
        if not host_objectives_match(s, host_id, allow_superseded):
            errors.append('host goal readback must match confirmed goal IDs and criteria; check host_review mapping, result, differences (nonempty text) and conflicts against the actual readback')

    elif mode in GOAL_TRACKING_FALLBACK_MODES or (historical and mode == 'plan'):
        if not historical and pending_goal_write(s):
            errors.append('resolve the existing Goal write before falling back')
        reason = s.get('goal_tracking_fallback_reason')
        evidence = s.get('goal_tracking_fallback_evidence')
        if not isinstance(reason, str) or not reason.strip():
            errors.append('fallback goal tracking requires goal_tracking_fallback_reason')
        if not isinstance(evidence, str) or not evidence.strip():
            errors.append('fallback goal tracking requires goal_tracking_fallback_evidence')
        goals = s.get('goals')
        local_goal_id = goals.get('local_goal_id') if isinstance(goals, dict) else None
        if not isinstance(local_goal_id, str) or not local_goal_id.strip():
            errors.append('fallback goal tracking requires goals.local_goal_id')
    elif mode == 'unavailable':
        errors.append('unavailable goal tracking cannot enter execution')
    return errors


def pending_authorizations(state, *, include_limited=False):
    """Return missing choices, or None outside an active authorization handoff."""
    if (state.get('phase') not in ('planning', 'goals')
            or (not include_limited and any(state.get(key) for key in ('scope_limited', 'local_only', 'local_only_read_only', 'read_only')))
            or not all(isinstance(state.get(key), dict) for key in ('plan', 'goals', 'gates'))):
        return None
    gates = state['gates']
    if all(state[key].get('presented') is True and gates.get(key) for key in ('plan', 'goals')):
        return tuple(key for key in AUTHORIZATION_GATES if not gates.get(key))
    return None


def authorization_options(state, missing):
    if 'execution' not in missing:
        return ['开启独立复审', '不开启独立复审'] if 'subagents' in missing else []

    tracking = '复用或创建任务目标'
    if state.get('goal_tracking_mode') in GOAL_TRACKING_FALLBACK_MODES and not validate_goal_tracking(state, established=False):
        tracking = '按已确认方式跟踪目标'
    execute = f'执行完整计划至交付，{tracking}'
    if 'subagents' in missing:
        return [f'{execute}，开启独立复审', f'{execute}，不开启独立复审', '不执行，继续讨论']
    return [execute, '暂不执行']


def accepting_existing_results(s):
    return (s.get('execution_begun') is True and not s.get('interruptions')
            and not s.get('independent_action')
            and (not s.get('local_only') or (s.get('local_only_read_only') is True
                 and isinstance(s.get('local_only_source'), str) and s['local_only_source'].strip()))
            and (s.get('status') == 'complete' or
                 (s.get('phase') in ('verification', 'review') and s.get('read_only') is True)))


def accepting_superseded(s):
    """Never offer an execution, repair, local action or new grant under an old scope."""
    return (s.get('goal_tracking_mode') == 'host' and s.get('host_goal_sync') in ('stale', 'unavailable')
            and accepting_existing_results(s))


EXECUTION_LIMITS = ('scope_limited', 'local_only_read_only', 'read_only')


def execution_restricted(s):
    return any(s.get(key, False) is not False for key in EXECUTION_LIMITS)


def validate_execution_entry(s):
    """Require explicit closure and a bounded mutation scope before execution."""
    errors = []
    local_check = (s.get('local_only') is True and s.get('local_only_read_only') is True
                   and nonempty_text(s.get('local_only_source')) and s.get('execution_begun') is True)
    if (s.get('phase') == 'execution' and execution_restricted(s)
            and s.get('status') == 'continue' and not local_check):
        errors.append('current scope limit blocks execution steps')
    if s.get('analysis_complete') is not True:
        errors.append('analysis_complete must be true before execution')
    if not isinstance(s.get('analysis_evidence'), str) or not s['analysis_evidence'].strip():
        errors.append('analysis_evidence required before execution')
    if s.get('discussion_closed') is not True:
        errors.append('discussion_closed must be true before execution')
    if (not isinstance(s.get('discussion_closure_source'), str) or
            not s['discussion_closure_source'].strip()):
        errors.append('discussion_closure_source required before execution')

    scope = s.get('execution_scope')
    if not isinstance(scope, dict):
        errors.append('execution_scope required before execution')
    else:
        allowed_paths = scope.get('allowed_paths')
        allowed_actions = scope.get('allowed_actions')
        if (not isinstance(allowed_paths, list) or not allowed_paths or
                any(not isinstance(path, str) or not path.strip() for path in allowed_paths)):
            errors.append('execution_scope.allowed_paths requires nonempty paths')
        if (not isinstance(allowed_actions, list) or not allowed_actions or
                any(not isinstance(action, str) or not action.strip() for action in allowed_actions)):
            errors.append('execution_scope.allowed_actions requires nonempty actions')
        else:
            steps = s.get('plan', {}).get('steps', []) if isinstance(s.get('plan'), dict) else []
            binding = scope.get('step_actions')
            if 'step_actions' in scope and (not isinstance(binding, dict) or not isinstance(steps, list)
                    or not all(isinstance(x, dict) and nonempty_text(x.get('id')) for x in steps)
                    or set(binding) != {x['id'] for x in steps}
                    or not all(nonempty_text(value) for value in binding.values())
                    or set(binding) != set(allowed_actions)):
                errors.append('step_actions must bind each allowed step ID to its confirmed action')
            elif 'step_actions' not in scope and scope.get('actions_reviewed') is not True:
                errors.append('review legacy allowed_actions against the authorized steps and record actions_reviewed')
        if (not isinstance(scope.get('source'), str) or
                not scope['source'].strip()):
            errors.append('execution_scope.source required')
        if 'subagent_policy' in scope:
            policy = scope['subagent_policy']
            if (not isinstance(policy, dict) or
                    policy.get('execution') not in ('as_needed', 'disabled') or
                    policy.get('review') not in ('enabled', 'disabled')):
                errors.append('execution_scope.subagent_policy requires execution and review modes')
            elif ('restriction' in policy and
                  (not isinstance(policy['restriction'], str) or not policy['restriction'].strip())):
                errors.append('execution_scope.subagent_policy.restriction must be nonempty text')
            elif 'code_only_source' in policy and (
                    policy['review'] != 'enabled' or not nonempty_text(policy.get('restriction'))
                    or not nonempty_text(policy['code_only_source']) or not isinstance(s.get('gates'), dict)
                    or policy['code_only_source'] != s['gates'].get('subagents')):
                errors.append('code-only policy must reference the restricted independent review choice')
            if isinstance(policy, dict) and 'review_conditions' in policy:
                if policy.get('review') != 'enabled' or not nonempty_text(policy.get('restriction')):
                    errors.append('limited review requires an enabled policy and its restriction')
                errors.extend(review_subset_errors(policy, s.get('goals')))
        required_review = scope.get('independent_review_required_source')
        if 'independent_review_required_source' in scope and (
                not isinstance(required_review, str) or not required_review.strip()):
            errors.append('required independent review needs an applicable rule source')
    if s.get('execution_begun') is True:
        receipt = s.get('execution_receipt')
        if not receipt:
            errors.append('execution_begun requires execution_receipt')
        elif receipt != execution_receipt(s):
            prior = s.get('prior_execution_authorization')
            superseded = (accepting_superseded(s) and isinstance(prior, dict) and isinstance(receipt, dict)
                          and prior.get('task_id') == s.get('task_id')
                          and (receipt == prior or 'confirmed_actions' not in prior and prior == {
                              key: value for key, value in receipt.items()
                              if key not in ('confirmed_actions', 'acceptance_checks', 'delivery_step_id')}))
            if not (superseded or host_acceptance_after_deletion(s, receipt)):
                errors.append('execution_receipt does not match current authorization')
    elif 'execution_begun' in s and not isinstance(s.get('execution_begun'), bool):
        errors.append('execution_begun must be boolean')
    return errors


def goal_refs(goals):
    """Only stable item identifiers, partitions and declared changes belong to the grant."""
    refs = {}
    for key in ('included', 'excluded'):
        rows = goals.get(key)
        refs[key] = {
            row['id']: {'kind': row.get('kind'), 'revision': row.get('meaning_revision'),
                        'conditions': sorted(row['conditions']) if isinstance(row.get('conditions'), dict) else []}
            for row in (rows if isinstance(rows, list) else [])
            if isinstance(row, dict) and nonempty_text(row.get('id'))
        }
    return refs


def scope_refs(scope):
    if not isinstance(scope, dict):
        return {}
    policy = scope.get('subagent_policy')
    policy = policy if isinstance(policy, dict) else {}
    modes = {k: policy.get(k) for k in ('execution', 'review')} if policy else {}
    if 'code_only_source' in policy or 'review_conditions' in policy:
        modes.update({k: deepcopy(policy[k]) for k in ('code_only_source', 'review_conditions', 'restriction')
                      if k in policy})
    paths = scope.get('allowed_paths')
    return {
        'allowed_paths': sorted(p for p in paths if isinstance(p, str)) if isinstance(paths, list) else [],
        'source': scope.get('source'),
        'independent_review_required_source': scope.get('independent_review_required_source'),
        'subagent_policy': modes,
    }


def execution_authorization_payload(s):
    plan = s.get('plan') if isinstance(s.get('plan'), dict) else {}
    goals = s.get('goals') if isinstance(s.get('goals'), dict) else {}
    steps = plan.get('steps') if isinstance(plan.get('steps'), list) else []
    gates = s.get('gates')
    return {
        'task_id': s.get('task_id'),
        'goal_revision': s.get('goal_revision'),
        'discussion_closure_source': s.get('discussion_closure_source'),
        'plan': {
            'evidence': plan.get('evidence'),
            'presentation_id': plan.get('presentation_id'),
            'steps': [{'id': step.get('id'), 'revision': step.get('meaning_revision')}
                      for step in steps if isinstance(step, dict)],
        },
        'goals': {
            'evidence': goals.get('evidence'),
            'presentation_id': goals.get('presentation_id'),
            'local_goal_id': goals.get('local_goal_id'),
            **goal_refs(goals),
        },
        'gates': {k: gates.get(k) for k in GATES} if isinstance(gates, dict) else {},
        'goal_tracking': {
            **{k: s.get('goal_tracking_' + k) for k in
               ('mode', 'source', 'confirmation_source', 'host_id', 'host_receipt')},
            **{k: deepcopy(s[k]) for k in (
                'plan_tracking_mode', 'goal_deleted_source', 'goal_recreate_source', 'goal_recreate_history',
                *GOAL_HANDOFF_FIELDS, *GOAL_SET_FIELDS) if k in s},
        },
        'execution_scope': scope_refs(s.get('execution_scope')),
    }


def plan_actions(plan):
    steps = plan.get('steps') if isinstance(plan, dict) else None
    return {step['id']: step.get('action') for step in steps
            if isinstance(step, dict) and nonempty_text(step.get('id'))} if isinstance(steps, list) else {}


def execution_receipt(s, *, bind_plan=False):
    receipt = execution_authorization_payload(s)
    prior = s.get('execution_receipt')
    if bind_plan or isinstance(prior, dict) and 'confirmed_actions' in prior:
        receipt['confirmed_actions'] = plan_actions(s.get('plan'))
        for key in ('acceptance_checks', 'delivery_step_id'):
            if key in s['plan']:
                receipt[key] = deepcopy(s['plan'][key])
    return receipt


def execution_plan_change(state, previous=None):
    if (not isinstance(state, dict) or state.get('phase') != 'execution'
            or state.get('status') != 'continue' or state.get('interruptions')
            or execution_restricted(state) or state.get('execution_begun') is not True):
        return None
    receipt = state.get('execution_receipt')
    if not isinstance(receipt, dict):
        return None
    plan = state.get('plan')
    if not isinstance(plan, dict):
        return None
    agreed = receipt.get('confirmed_actions')
    confirmed_checks = receipt.get('acceptance_checks')
    if isinstance(previous, dict) and previous.get('task_id') == state.get('task_id'):
        previous_plan = previous.get('plan')
        if (isinstance(previous_plan, dict) and previous.get('phase') in ('execution', 'verification', 'review')
                and (previous.get('execution_begun') is True or previous.get('status') == 'continue')):
            prior_receipt = previous.get('execution_receipt')
            prior_receipt = prior_receipt if isinstance(prior_receipt, dict) else {}
            agreed = prior_receipt.get('confirmed_actions', plan_actions(previous_plan))
            confirmed_checks = prior_receipt.get('acceptance_checks', previous_plan.get('acceptance_checks'))
        elif agreed is None:
            agreed = plan_actions(previous_plan)
    if not isinstance(agreed, dict) or not agreed:
        return None
    proposed = plan_actions(plan)
    changes = [{'step_id': ident, 'confirmed': agreed.get(ident), 'proposed': proposed.get(ident)}
               for ident in dict.fromkeys([*agreed, *proposed]) if agreed.get(ident) != proposed.get(ident)]
    checks_changed = confirmed_checks != plan.get('acceptance_checks')
    prior_plan = previous.get('plan') if isinstance(previous, dict) else None
    delivery_before = (prior_plan.get('delivery_step_id') if isinstance(prior_plan, dict)
                       and previous.get('task_id') == state.get('task_id') else receipt.get('delivery_step_id'))
    delivery_changed = delivery_before != plan.get('delivery_step_id')
    if not changes and not checks_changed and not delivery_changed:
        return None
    return {
        'action': 'confirm_plan_change', 'changed_steps': changes,
        **({'acceptance_checks_change': {'confirmed': confirmed_checks, 'proposed': plan.get('acceptance_checks')}}
           if checks_changed else {}),
        **({'delivery_step_change': {'confirmed': delivery_before, 'proposed': plan.get('delivery_step_id')}}
           if delivery_changed else {}),
        'instruction': ('先核对变化是否影响已确认做法。仅改写措辞时，恢复原执行记录并继续。'
                        '有实质变化时暂停受影响动作，向用户说明原做法、拟改做法、原因和影响，'
                        '实际取得明确同意后按局部计划修订重新开工。用户选择原方案时沿用原授权。')
    }


def host_acceptance_after_deletion(s, receipt):
    if (s.get('goal_tracking_mode') != 'host' or not accepting_existing_results(s)
            or (s.get('host_goal_verification') != 'receipt_only' and s.get('status') != 'complete')
            or not nonempty_text(s.get('goal_deleted_source')) or 'goal_recreate_source' in s):
        return False
    expected = execution_receipt(s)
    expected['goal_tracking'].pop('goal_deleted_source')
    return receipt == expected or (accepting_superseded(s) and isinstance(receipt, dict)
                                   and receipt == s.get('prior_execution_authorization')
                                   and receipt.get('goal_tracking') == expected['goal_tracking'])


def independent_action_allowed(s):
    """Allow read-only work while waiting and the current authorized step when blocked."""
    if s.get('independent_action_read_only') is True:
        scope = s.get('read_only_scope')
        action = s.get('independent_action')
        if not isinstance(scope, dict) or not isinstance(action, str):
            return False
        allowed_actions = scope.get('allowed_actions')
        source = scope.get('source')
        return (
            isinstance(allowed_actions, list) and
            isinstance(source, str) and bool(source.strip()) and
            bool(allowed_actions) and s.get('independent_action_reviewed') is True
        )
    if (s.get('status') != 'blocked' or s.get('phase') != 'execution'
            or execution_restricted(s)):
        return False
    if not (
        s.get('analysis_complete') is True and
        isinstance(s.get('analysis_evidence'), str) and s['analysis_evidence'].strip() and
        s.get('discussion_closed') is True and
        isinstance(s.get('discussion_closure_source'), str) and s['discussion_closure_source'].strip() and
        isinstance(s.get('plan'), dict) and s['plan'].get('presented') is True and
        isinstance(s.get('goals'), dict) and s['goals'].get('presented') is True and
        isinstance(s.get('execution_scope'), dict) and
        s.get('execution_begun') is True and
        isinstance(s.get('execution_receipt'), dict) and
        s['execution_receipt'] == execution_receipt(s)
    ):
        return False
    gates = s.get('gates')
    if not isinstance(gates, dict) or any(not gates.get(name) for name in GATES):
        return False
    if not discussion_ready(s) or validate_execution_entry(s) or validate_goal_tracking(s):
        return False
    if any(op['blocks_next'] and op['status'] in ('running', 'unknown', 'failed')
           for op in s.get('operations', [])):
        return False
    action = s.get('independent_action')
    step = next((step for step in s['plan']['steps'] if step['status'] != 'done'), None)
    return (step is not None and step['status'] in ('pending', 'in_progress')
            and nonempty_text(action) and s.get('independent_action_reviewed') is True
            and s.get('independent_step_id') == step['id'])


def goal_scope_requires_previous(s):
    if not isinstance(s, dict):
        return False
    goals = s.get('goals')
    if not isinstance(goals, dict) or goals.get('presented') is not True:
        return False
    if not isinstance(goals.get('included'), list) and not isinstance(goals.get('excluded'), list):
        return False
    return s.get('status') == 'complete' or s.get('phase') in ('execution', 'verification', 'review')



def analysis_intake(state):
    intake = state.get('task_intake')
    return intake if isinstance(intake, dict) else {}


def requires_analysis_choice(state):
    return analysis_intake(state).get('collaboration_required') is True


def analysis_choice_scope(state, choice):
    return (state.get('goal', analysis_intake(state).get('goal')),
            state.get('goal_revision'), choice['capability'])


def analysis_mode(state):
    """Route a model-assessed goal using structured evidence, not user prose."""
    if 'analysis_collaboration' not in state:
        return 'assess'
    choice = state['analysis_collaboration']
    if (not isinstance(choice, dict) or not isinstance(choice.get('complex'), bool)
            or not nonempty_text(choice.get('reason'))
            or choice.get('capability') not in ('swarm', 'subagents', 'none')
            or choice.get('decision') not in ('pending', 'enabled', 'disabled')):
        raise ValueError('analysis_collaboration requires complex, reason, capability and decision')
    decision = choice['decision']
    active = state.get('phase') == 'analysis'
    needs_choice = choice['complex'] and choice['capability'] != 'none'
    if decision != 'pending' and not nonempty_text(choice.get('source')):
        raise ValueError('analysis collaboration decision requires a user source')
    if (active or requires_analysis_choice(state)) and decision != 'pending':
        if not needs_choice or not nonempty_text(choice.get('question')) or not nonempty_text(choice.get('goal')):
            raise ValueError('analysis collaboration answer requires the actual permission question, goal and mode')
        if active:
            goal, revision, _ = analysis_choice_scope(state, choice)
            if choice['goal'] != goal or choice.get('goal_revision') != revision:
                raise ValueError('analysis collaboration answer must match the current goal and revision')
    if not needs_choice:
        return 'solo'
    if not analysis_intake(state):
        raise ValueError('recover confirmed task_intake before collaborative analysis')
    if decision == 'disabled':
        return 'solo'
    return 'ask' if decision == 'pending' else choice['capability']


def validate_analysis_transition(previous, current):
    """Bind a fresh reply to the actual preceding analysis wait, or reuse its exact record."""
    old = previous.get('analysis_collaboration')
    new = current.get('analysis_collaboration')
    in_analysis = current.get('phase') == 'analysis'
    if requires_analysis_choice(previous) and not requires_analysis_choice(current):
        return ['retain the requirement to assess analysis collaboration']
    if requires_analysis_choice(current) and previous.get('phase') == 'analysis' and not in_analysis:
        if (previous.get('status') != 'continue' or not isinstance(old, dict)
                or new != old or validate(previous)):
            return ['enter discussion from a checked analysis state with its collaboration assessment']
        if analysis_mode(previous) in ('assess', 'ask'):
            return ['resolve analysis collaboration before leaving analysis']
        if analysis_choice_scope(previous, old) != analysis_choice_scope(current, new):
            return ['reassess collaboration after changing the confirmed goal']
    if (in_analysis and current.get('status') == 'wait_user' and isinstance(new, dict)
            and new.get('decision') == 'pending' and new.get('complex') is True
            and new.get('capability') in ('swarm', 'subagents')):
        question = new.get('question')
        assessment = {key: value for key, value in new.items() if key != 'question'}
        if (previous.get('phase') != 'analysis' or previous.get('status') not in ('continue', 'wait_user', 'paused')
                or not isinstance(old, dict) or validate(previous)
                or assessment != {key: value for key, value in old.items() if key != 'question'}
                or analysis_choice_scope(previous, old) != analysis_choice_scope(current, new)
                or not nonempty_text(question) or question != current.get('wait_evidence')):
            return ['analysis collaboration wait requires the previously checked choice']
    if not in_analysis or not isinstance(new, dict) or new.get('decision') not in ('enabled', 'disabled'):
        return []
    if (previous.get('phase') == 'analysis' and isinstance(old, dict)
            and old.get('capability') in ('swarm', 'subagents')
            and new.get('capability') == old.get('capability')
            and analysis_choice_scope(previous, old) == analysis_choice_scope(current, new)):
        if old == new and not validate(previous):
            return []
        question = new.get('question')
        source = new.get('source')
        intake = analysis_intake(current)
        if (previous.get('status') == 'wait_user' and old.get('complex') is True
                and old.get('decision') == 'pending' and not previous.get('interruptions')
                and current.get('status') == 'continue'
                and nonempty_text(question) and question == old.get('question') == previous.get('wait_evidence')
                and not validate(previous)
                and fresh_message(source, question)
                and fresh_message(source, intake.get('confirmation_source'))
                and return_source_is_eligible(source, intake.get('confirmation_source'))):
            return []
    return ['analysis collaboration answer requires the matching prior wait for this goal and mode']


ANALYSIS_ACTIONS = {
    'assess': '主控判断目标复杂度，填 analysis_collaboration 后重查。本次不派发。',
    'ask': '只问是否开启本次只读协作，说明实际方式和资源代价。实发后等待，禁止派发。',
    'solo': '主控独立分析并查找反证，不派发分析代理。',
    'swarm': '核对实际同意范围后用原生蜂巢分工、交换反证，主控综合。',
    'subagents': '核对实际同意范围后用普通子代理按不同维度独立取证，再交换质疑，主控综合。',
}


def validate_previous(s):
    # Old receipts may establish historical progress only. The current snapshot
    # still needs actual checks and a fresh readback before work can continue.
    legacy = (isinstance(s, dict) and s.get('execution_begun') is True
              and 'plan_tracking_mode' not in s
              and isinstance(s.get('execution_receipt'), dict))
    errors = validate(s, historical_fallback=legacy)
    if not legacy:
        return errors
    # Check the old single carrier without altering the signed authorization.
    mode = s.get('goal_tracking_mode')
    if mode not in PLAN_TRACKING_MODES:
        if 'tracking_transfer' in s:
            errors.append('legacy host cannot claim a fallback transfer')
        return errors
    snapshot = dict(s, plan_tracking_mode=mode)
    transfer = s.get('tracking_transfer')
    if 'tracking_transfer' in s:
        if isinstance(transfer, dict):
            snapshot['tracking_transfer'] = dict(transfer, from_plan=mode, to_plan=mode)
        if not lossless_tracking(snapshot):
            errors.append('invalid historical tracking transfer')
    if mode == 'markdown' or 'tracking_checks' in s or 'tracking_receipt' in s:
        errors.extend(tracking_errors(snapshot))
    return errors


def validate(s, *, historical_fallback=False, before_goal_write=False, before_plan_sync=False):
    errors = []
    if not isinstance(s, dict):
        return ['checkpoint must be an object']
    errors.extend(validate_interruptions(s))
    if not isinstance(s.get('task_id'), str) or not s['task_id'].strip():
        errors.append('task_id required')
    if not isinstance(s.get('phase'), str) or s['phase'] not in PHASES:
        errors.append('invalid phase')
    if not isinstance(s.get('status'), str) or s['status'] not in STATUSES:
        errors.append('invalid status')
    if not isinstance(s.get('next_action'), str) or not s['next_action'].strip():
        errors.append('next_action required')
    items = s.get('decisions')
    if not isinstance(items, list):
        errors.append('decisions must be a list')
        items = []
    ids = set()
    for item in items:
        if not isinstance(item, dict):
            errors.append('decision must be an object')
            continue
        ident, status = item.get('id'), item.get('status')
        if not isinstance(ident, str) or not ident.strip() or ident in ids:
            errors.append('decision id missing or duplicated')
        else:
            ids.add(ident)
        if status not in ('pending', 'decided', 'delegated', 'excluded'):
            errors.append('invalid decision status')
        if not isinstance(item.get('subject'), str) or not item['subject'].strip():
            errors.append('decision subject required')
        if status != 'pending' and (not isinstance(item.get('source'), str) or not item['source'].strip()):
            errors.append('resolved decision requires source')
        if status in ('decided', 'delegated') and (not isinstance(item.get('value'), str) or not item['value'].strip()):
            errors.append(status + ' item requires its actual value')
        if status == 'pending' and (item.get('blocks_plan') is False or item.get('blocks_completion') is False):
            if not isinstance(item.get('nonblocking_reason'), str) or not item['nonblocking_reason'].strip():
                errors.append('nonblocking pending decision requires reason')
    if (requires_analysis_choice(s) and s.get('phase') != 'analysis' and 'analysis_collaboration' not in s):
        errors.append('discussion requires the recorded analysis collaboration assessment')
    if 'analysis_collaboration' in s:
        try:
            mode = analysis_mode(s)
            if mode == 'ask' and s.get('phase') != 'analysis':
                errors.append('resolve analysis collaboration before leaving analysis')
        except ValueError as exc:
            errors.append(str(exc))
    if 'task_intake' in s:
        entry = s['task_intake']
        if (not isinstance(entry, dict)
                or set(entry) - {'goal', 'confirmation_source', 'confirmation_question', 'collaboration_required'}
                or not all(nonempty_text(entry.get(key)) for key in ('goal', 'confirmation_source'))
                or ('confirmation_question' in entry and not nonempty_text(entry['confirmation_question']))
                or ('collaboration_required' in entry and entry['collaboration_required'] is not True)):
            errors.append('task_intake requires the confirmed goal and its confirmation source')
        if any(isinstance(ident, str) and (not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]*', ident)
                or ident in ('goal', 'review', 'close', 'intake_analysis') or ident.startswith('group_'))
                for ident in ids):
            errors.append('task tree requires stable decision ids distinct from workflow nodes')
    errors.extend(validate_decision_groups(s.get('decision_groups', []), items))
    requirements = s.get('confirmed_requirements', [])
    if not isinstance(requirements, list):
        errors.append('confirmed_requirements must be a list of records')
    else:
        for row in requirements:
            if not isinstance(row, dict):
                errors.append('confirmed requirement must be an object')
                continue
            ident = row.get('id')
            if not isinstance(ident, str) or not ident.strip() or ident in ids:
                errors.append('confirmed requirement id missing or duplicated')
            else:
                ids.add(ident)
            if not all(isinstance(row.get(k), str) and row[k].strip() for k in ('value', 'source')):
                errors.append('confirmed requirement needs its value and source')
    plan = s.get('plan')
    if not isinstance(plan, dict) or not isinstance(plan.get('presented'), bool):
        errors.append('plan.presented must be true or false')
        plan = {}
    elif plan['presented'] and (not isinstance(plan.get('evidence'), str) or not plan['evidence'].strip()):
        errors.append('presented plan requires evidence')
    errors.extend(validate_plan_steps(plan, require_steps=plan.get('presented') is True))
    goals = s.get('goals')
    completion_basis = s.get('completion_basis', 'evidence')
    if goals is not None:
        if not isinstance(goals, dict) or not isinstance(goals.get('presented'), bool):
            errors.append('goals.presented must be true or false')
        elif goals['presented'] and (not isinstance(goals.get('evidence'), str) or not goals['evidence'].strip()):
            errors.append('presented goals require evidence')
        if (isinstance(goals, dict) and goals.get('presented') is True and
                plan.get('presented') is not True and s.get('plan_required', True) is not False):
            errors.append('goals cannot be presented without plan')
        if (isinstance(goals, dict) and goals.get('presented') is True and
                plan.get('presented') is True):
            plan_id = plan.get('presentation_id')
            goals_id = goals.get('presentation_id')
            if (not isinstance(plan_id, str) or not plan_id.strip() or
                    not isinstance(goals_id, str) or not goals_id.strip() or
                    plan_id != goals_id):
                errors.append('plan and goals require shared presentation_id')
        if isinstance(goals, dict):
            goal_status = goals.get('status')
            if goal_status not in (None, 'active', 'superseded'):
                errors.append('invalid goal status')
            elif goal_status == 'superseded':
                if (not isinstance(goals.get('source'), str) or not goals['source'].strip() or
                        not isinstance(goals.get('superseded_by'), str) or not goals['superseded_by'].strip()):
                    errors.append('superseded goals require source and superseded_by')
            if isinstance(goals.get('local_goal_id'), str) and not goals['local_goal_id'].strip():
                errors.append('goals.local_goal_id cannot be empty')
            elif 'local_goal_id' in goals and not isinstance(goals.get('local_goal_id'), str):
                errors.append('goals.local_goal_id must be a string')
            if (goals.get('presented') is True or
                    any(key in goals for key in (
                        'included', 'excluded', 'evidence_map', 'evidence', 'presentation_id'))):
                errors.extend(validate_goal_scope(
                    goals,
                    product=s.get('current_product'),
                    require_completion_evidence=(
                        s.get('status') == 'complete' and
                        completion_basis != 'user_requested'
                    ),
                    allow_empty_included=(
                        s.get('status') == 'complete' and
                        completion_basis == 'user_requested'
                    ),
                ))
                check_errors = acceptance_checks_errors(plan, goals)
                errors.extend(check_errors)
                if not errors and s.get('status') == 'complete' and completion_basis != 'user_requested':
                    errors.extend(scoped_acceptance_errors(s, goals))
                scope_was_presented = (
                    goals.get('presented') is True or
                    any(key in goals for key in (
                        'included', 'excluded', 'evidence_map', 'evidence', 'presentation_id'))
                )
                if scope_was_presented:
                    baseline = s.get('goal_scope_baseline')
                    if not isinstance(baseline, dict):
                        errors.append('goal_scope_baseline required for a presented or hidden goal')
                    elif goal_refs(baseline) != goal_refs(goals):
                        errors.append('goal_scope_baseline must match current included/excluded')
            errors.extend(validate_completion_accounting(s, goals))
    superseded_goals = s.get('superseded_goals', [])
    if not isinstance(superseded_goals, list):
        errors.append('superseded_goals must be a list')
    else:
        for item in superseded_goals:
            if not isinstance(item, dict):
                errors.append('superseded goal must be an object')
                continue
            for key in ('objective', 'source', 'superseded_by'):
                if not isinstance(item.get(key), str) or not item[key].strip():
                    errors.append('superseded goal ' + key + ' required')
            host_id = item.get('host_id')
            local_goal_id = item.get('local_goal_id')
            if host_id is not None and not isinstance(host_id, str):
                errors.append('superseded goal host_id must be a string or null')
            if local_goal_id is not None and not isinstance(local_goal_id, str):
                errors.append('superseded goal local_goal_id must be a string or null')
            if not ((isinstance(host_id, str) and host_id.strip()) or
                    (isinstance(local_goal_id, str) and local_goal_id.strip())):
                errors.append('superseded goal requires host_id or local_goal_id')
    host_goal_sync = s.get('host_goal_sync')
    if host_goal_sync not in (None, 'synced', 'stale', 'unavailable'):
        errors.append('invalid host goal sync status')
    elif host_goal_sync in ('stale', 'unavailable') and not superseded_goals:
        errors.append('stale or unavailable host goal requires superseded_goals')
    if host_goal_sync in ('synced', 'stale'):
        has_host_id = any(
            isinstance(item, dict) and isinstance(item.get('host_id'), str) and item['host_id'].strip()
            for item in superseded_goals
        )
        if not has_host_id:
            errors.append('host goal sync requires a nonempty host_id')
        if s.get('host_goal_verification') == 'receipt_only':
            errors.append('superseded receipt_only Goal without a host ID uses host_goal_sync: unavailable')
    if 'draft_presented' in plan and not isinstance(plan['draft_presented'], bool):
        errors.append('plan.draft_presented must be true or false')
    elif plan.get('draft_presented') is True and (not isinstance(plan.get('draft_evidence'), str) or not plan['draft_evidence'].strip()):
        errors.append('presented draft requires evidence')
    for key in ('draft_for_request', 'draft_not_for_request'):
        if key in plan:
            if not isinstance(plan[key], str) or not plan[key].strip():
                errors.append(key + ' must be a nonempty reference')
            elif plan.get('draft_presented') is not True:
                errors.append(key + ' requires presented draft')
    if plan.get('draft_for_request') and plan.get('draft_for_request') == plan.get('draft_not_for_request'):
        errors.append('draft request references conflict')
    plan_required = s.get('plan_required', True)
    if not isinstance(plan_required, bool):
        errors.append('plan_required must be true or false')
    elif not plan_required and (not isinstance(s.get('plan_waiver_source'), str) or not s['plan_waiver_source'].strip()):
        errors.append('plan waiver requires source')
    if (plan_required is False and
            (s.get('phase') == 'execution' or
             (s.get('phase') in ('verification', 'review') and
              s.get('execution_occurred') is not False))):
        errors.append('plan cannot be waived for execution or later')
    if s.get('phase') == 'planning' and plan_required is False and plan.get('presented') is not True:
        errors.append('plan cannot be waived in planning stage')
    if (s.get('phase') == 'goals' or (plan_required is not False and s.get('phase') in ('execution', 'verification', 'review'))) and plan.get('presented') is not True:
        errors.append('plan must be presented before goals or execution')
    if not isinstance(s.get('coverage_checked'), bool):
        errors.append('coverage_checked must be true or false')
    for key in ('discussion_report_source', 'discussion_report_result', 'discussion_report_delivery_source'):
        if key in s and not nonempty_text(s[key]):
            errors.append(key + ' requires actual evidence')
    if 'discussion_report_dependency_id' in s and (
            not nonempty_text(s['discussion_report_dependency_id'])
            or not s.get('discussion_report_source') or s.get('discussion_report_result')):
        errors.append('report dependency requires a current incomplete discussion report and a decision ID')
    if s.get('discussion_report_delivery_source') and not s.get('discussion_report_result'):
        errors.append('discussion report delivery requires its actual result')
    if 'discussion_report_delivery_ref' in s and not has_discussion_report_delivery(s):
        errors.append('discussion report delivery must match the current request and result')
    delivery_history = s.get('discussion_report_delivery_history', {})
    if not isinstance(delivery_history, dict) or any(
            not nonempty_text(source) or not nonempty_text(request)
            for source, request in delivery_history.items()):
        errors.append('discussion report delivery history must map actual message sources to request IDs')
    elif s.get('discussion_report_delivery_source'):
        delivery_source = s['discussion_report_delivery_source']
        if delivery_source in delivery_history and delivery_history[delivery_source] != discussion_report_ref(s):
            errors.append('a delivery source already belongs to a different discussion report')
    if s.get('discussion_report_result') and not s.get('discussion_report_source'):
        errors.append('discussion report result requires the current user request')
    if 'goal_revision' in s and not nonempty_text(s['goal_revision']):
        errors.append('goal_revision requires a source ID')
    for group in ('decisions', 'confirmed_requirements'):
        rows = s.get(group)
        if isinstance(rows, list) and any(isinstance(row, dict) and 'meaning_revision' in row
                                           and not nonempty_text(row['meaning_revision']) for row in rows):
            errors.append(group + ' meaning_revision requires a source ID')
    if (s.get('discussion_report_result') and not s.get('discussion_report_delivery_source')
            and s.get('status') == 'wait_user'):
        errors.append('deliver the requested discussion report before waiting on a later decision')
    if s.get('discussion_report_source') and (s.get('phase') != 'discussion' or s.get('status') == 'paused'
                                               or discussion_transition_confirmed(s)):
        errors.append('a discussion report keeps discussion open; it is neither pause nor confirmed closure')
    if 'discussion_reviewer' in s:
        reviewer = s['discussion_reviewer']
        if not isinstance(reviewer, dict) or any(not nonempty_text(reviewer.get(key)) for key in
                                                ('agent_id', 'authorization_source')):
            errors.append('discussion reviewer requires the actual agent and applicable authorization')
        goals = s.get('goals')
        plan_and_goals_delivered = (plan.get('presented') is True and isinstance(goals, dict)
                                    and goals.get('presented') is True)
        if (s.get('phase') in ('execution', 'verification', 'review') or
                s.get('phase') in ('planning', 'goals') and plan_and_goals_delivered):
            errors.append('close the discussion reviewer after delivering the plan and goals; remove it before execution')
    if not isinstance(s.get('plan_requested'), bool):
        errors.append('plan_requested must be true or false')
    elif s['plan_requested']:
        if plan_required is False:
            errors.append('active plan request conflicts with waiver')
        if not isinstance(s.get('plan_request_source'), str) or not s['plan_request_source'].strip():
            errors.append('active plan request requires source')
    for key in ('local_only', 'local_done'):
        if key in s and not isinstance(s[key], bool):
            errors.append(key + ' must be true or false')
    if s.get('local_only') is True and s.get('phase') == 'execution':
        if (not isinstance(s.get('local_only_source'), str) or
                not s['local_only_source'].strip()):
            errors.append('local_only execution requires local_only_source')
    if s.get('local_only') is True and s.get('phase') in ('analysis', 'discussion', 'planning', 'goals'):
        if (not isinstance(s.get('local_only_source'), str) or
                not s['local_only_source'].strip()):
            errors.append('local_only before execution requires local_only_source')
        if s.get('local_only_read_only') is not True:
            errors.append('local_only before execution must be read-only')
    if s.get('local_only') is True and s.get('local_done') is True:
        steps = s.get('plan', {}).get('steps', []) if isinstance(s.get('plan'), dict) else []
        if (isinstance(steps, list) and
                any(isinstance(step, dict) and step.get('status') != 'done' for step in steps)):
            errors.append('local_done cannot bypass unfinished plan steps')
    if 'independent_action_read_only' in s and not isinstance(s.get('independent_action_read_only'), bool):
        errors.append('independent_action_read_only must be boolean')
    if (s.get('independent_action_read_only') is True and
            isinstance(s.get('independent_action'), str) and s['independent_action'].strip()):
        read_only_scope = s.get('read_only_scope')
        if not isinstance(read_only_scope, dict):
            errors.append('read-only independent action requires read_only_scope')
        else:
            allowed_actions = read_only_scope.get('allowed_actions')
            action = s.get('independent_action')
            if (not isinstance(allowed_actions, list) or not allowed_actions or
                    any(not isinstance(item, str) or not item.strip() for item in allowed_actions)):
                errors.append('read_only_scope.allowed_actions requires nonempty actions')
            elif s.get('independent_action_reviewed') is not True:
                errors.append('review independent_action against read_only_scope.allowed_actions')
            if not isinstance(read_only_scope.get('source'), str) or not read_only_scope['source'].strip():
                errors.append('read_only_scope.source required')
    gates = s.get('gates')
    if not isinstance(gates, dict):
        errors.append('gates must be an object')
        gates = {}
    for name in GATES:
        value = gates.get(name)
        if value is not None and (not isinstance(value, str) or not value.strip()):
            errors.append(name + ' evidence must be a nonempty reference or null')
    phase = s.get('phase')
    if phase in ('verification', 'review') and not isinstance(s.get('execution_occurred'), bool):
        errors.append('execution_occurred must be explicitly true or false')
    if phase in ('verification', 'review') and s.get('execution_occurred') is False and s.get('read_only') is not True:
        errors.append('verification/review without execution requires read_only:true')
    for flag in EXECUTION_LIMITS:
        if flag in s and not isinstance(s[flag], bool):
            errors.append(flag + ' must be boolean')
    if s.get('status') in ('wait_user', 'wait_tool', 'blocked', 'paused'):
        reason = s.get('wait_reason')
        if not isinstance(reason, str) or not reason.strip():
            errors.append('wait_reason required')
    if s.get('status') == 'wait_user' and (not isinstance(s.get('wait_evidence'), str) or not s['wait_evidence'].strip()):
        errors.append('wait_user requires reference to already presented question')
    if 'wait_decision_id' in s:
        waiting = next((item for item in items if isinstance(item, dict) and
                        item.get('id') == s['wait_decision_id']), None)
        if phase != 'discussion' or s.get('status') != 'wait_user' or not waiting:
            errors.append('wait_decision_id requires a current discussion wait and a recorded decision')
        elif waiting.get('status') != 'pending':
            errors.append('discussion wait is obsolete: update the next action from the resolved decision')
        elif not isinstance(waiting.get('question'), str) or not waiting['question'].strip():
            errors.append('waiting decision must retain its actual question')
    if phase == 'discussion' and discussion_transition_waiting(s) and discussion_transition_confirmed(s):
        errors.append('confirmed discussion closure cannot be presented as waiting for its answer')
    waiver = s.get('discussion_question_waiver_source')
    if waiver is not None and (not isinstance(waiver, str) or not waiver.strip()):
        errors.append('discussion question waiver requires source')
    operations = s.get('operations', [])
    if not isinstance(operations, list):
        errors.append('operations must be a list')
        operations = []
    operation_ids, operation_refs = set(), set()
    for op in operations:
        if not isinstance(op, dict):
            errors.append('operation must be an object')
            continue
        for key, used in (('id', operation_ids), ('reference', operation_refs)):
            value = op.get(key)
            if not isinstance(value, str) or not value.strip() or value in used:
                errors.append('operation ' + key + ' missing or duplicated')
            else:
                used.add(value)
        if op.get('status') not in ('running', 'unknown', 'failed', 'succeeded'):
            errors.append('invalid operation status')
        if 'host_goal_action' in op and (
                op['host_goal_action'] not in GOAL_WRITE_ACTIONS or not nonempty_text(op.get('context_id'))
                or type(op.get('index')) is not int or op['index'] < 0):
            errors.append('Goal write operation requires an action, context and actual event index')
        for key in ('side_effect', 'blocks_next'):
            if not isinstance(op.get(key), bool):
                errors.append('operation ' + key + ' must be boolean')
        for key in ('blocks_completion', 'independent_of_wait'):
            if key in op and not isinstance(op[key], bool):
                errors.append('operation ' + key + ' must be boolean')
        evidence = op.get('evidence')
        if op.get('status') in ('failed', 'succeeded') and (not isinstance(evidence, str) or not evidence.strip()):
            errors.append('operation result requires evidence')
        for key in ('evidence_revision', 'next_dependency_evidence'):
            if key in op and (not isinstance(op[key], str) or not op[key].strip()):
                errors.append('operation ' + key + ' must be nonempty text')
        if 'evidence_revision' in op and (not isinstance(evidence, str) or not evidence.strip()):
            errors.append('operation evidence_revision requires evidence')
        if op.get('status') in ('running', 'unknown') and op.get('blocks_completion') is False and (not isinstance(op.get('completion_unblock_reason'), str) or not op['completion_unblock_reason'].strip()):
            errors.append('nonblocking operation requires reason')
    if (phase == 'discussion' and s.get('status') == 'wait_tool'
            and not observed_discussion_operations(operations)
            and any(not has_new_source(s.get('wait_evidence'), s.get(key), normalize_spacing=True)
                    for key in ('wait_reason', 'discussion_closure_question_source'))):
        errors.append('discussion tool wait requires an actual tool observation')
    checking_operation = any(isinstance(op, dict) and op.get('blocks_next') is True and op.get('status') in ('unknown', 'running') for op in operations)
    independent_checks = any(isinstance(op, dict) and op.get('status') in ('unknown', 'running') and
                             op.get('independent_of_wait') is True for op in operations)
    querying_operation = (((checking_operation and s.get('status') == 'continue') or
                           (independent_checks and s.get('status') in ('wait_user', 'wait_tool'))) and not s.get('interruptions') and
                          not (s.get('local_only') is True and s.get('local_done') is True))
    needs_execution_gates = phase == 'execution' or (phase in ('verification', 'review') and s.get('execution_occurred') is not False)
    if (needs_execution_gates and not historical_fallback and s.get('status') == 'blocked'
            and s.get('execution_begun') is True):
        errors.extend(tracking_errors(s))
    if needs_execution_gates:
        if plan_required is False and plan.get('presented') is not True:
            errors.append('plan must be presented before execution')
        if not isinstance(goals, dict) or goals.get('presented') is not True:
            errors.append('goals must be presented before execution')
        if s.get('status') in ('continue', 'complete') and not querying_operation:
            if not before_goal_write:
                errors.extend(validate_goal_tracking(s, allow_superseded=accepting_superseded(s),
                                                     established=not historical_fallback and not before_plan_sync,
                                                     historical=historical_fallback))
            errors.extend(validate_execution_entry(s))
            errors.extend(validate_plan_steps(
                plan,
                require_steps=True,
                require_complete=(
                    s.get('status') == 'complete' and
                    completion_basis != 'user_requested'
                ),
            ))
            if phase in ('verification', 'review') and s.get('execution_begun') is not True:
                errors.append('verification or review of executed work requires execution begin')
        for name in GATES:
            if not gates.get(name) and not (name in ('execution', 'subagents') and querying_operation):
                errors.append(name + ' evidence required for execution or later')
        if s.get('status') == 'complete':
            if s.get('execution_begun') is not True:
                errors.append('execution_begun must be true before completion')
            if not isinstance(s.get('execution_receipt'), dict):
                errors.append('completion requires execution_receipt')
    if phase == 'execution' and s.get('status') == 'continue' and not checking_operation and not (s.get('local_only') is True and s.get('local_done') is True):
        if s.get('coverage_checked') is not True:
            errors.append('discussion coverage must be checked before execution')
        if any(isinstance(item, dict) and item.get('status') == 'pending' and item.get('blocks_plan', True) is not False for item in items):
            errors.append('pending decisions prevent execution')
    if s.get('status') == 'complete':
        if s.get('delivery_pending') is True:
            errors.append('verify the actual delivery before marking business complete')
        errors.extend(completion_review_errors(s))
        errors.extend(host_completion_errors(s))
        if any(isinstance(op, dict) and op.get('blocks_completion', True) is not False and
               op.get('status') in ('unknown', 'running', 'failed')
               for op in operations):
            errors.append('unresolved operation prevents completion')
        if plan_required is not False and plan.get('presented') is not True:
            errors.append('required plan must be presented before completion')
        if plan_required is not False and not needs_execution_gates:
            if phase in ('analysis', 'discussion', 'planning', 'goals'):
                errors.append('planned task must reach verification before completion')
            if not gates.get('plan') or not gates.get('goals'):
                errors.append('plan and goal confirmation required before completion')
        if not isinstance(goals, dict) or goals.get('presented') is not True:
            errors.append('required goals must be presented before completion')
        if isinstance(goals, dict) and goals.get('status') == 'superseded':
            errors.append('superseded goals cannot be used for completion')
        if plan_required is not False and s.get('phase') in ('discussion', 'planning') and s.get('coverage_checked') is not True:
            errors.append('coverage check required before completion')
        if any(i.get('status') == 'pending' and i.get('blocks_completion', True) is not False for i in items if isinstance(i, dict)):
            errors.append('pending decisions prevent completion')
        delivery = s.get('completion_evidence')
        if (not isinstance(delivery, dict) or not nonempty_text(delivery.get('source'))
                or delivery.get('kind') not in ('message', 'channel', 'accessible_file')
                or not nonempty_text(delivery.get('product')) or delivery['product'] != s.get('current_product')):
            errors.append('completion evidence required')
        if (s.get('phase') in ('execution', 'verification', 'review') and
                (plan_required is not False or s.get('execution_occurred') is not False) and
                completion_basis != 'user_requested'):
            errors.extend(validate_plan_steps(plan, require_steps=True, require_complete=True))
        if completion_basis == 'user_requested':
            errors.extend(validate_user_requested_steps(s, plan))
    return errors


def operations_by_id(state):
    operations = state.get('operations', [])
    if not isinstance(operations, list):
        return {}
    return {op['id']: op for op in operations
            if isinstance(op, dict) and isinstance(op.get('id'), str)}


def has_new_source(value, previous, *, normalize_spacing=False):
    if not isinstance(value, str):
        return False
    previous = previous if isinstance(previous, str) else ''
    if normalize_spacing:
        value = ''.join(value.split())
        previous = ''.join(previous.split())
    return bool(value.strip()) and value.strip() != previous.strip()


def validate_operation_transition(previous, current, confirmed_scope_change):
    errors = []
    current_operations = operations_by_id(current)
    if pending_set_handoff(previous):
        old_handoff = previous['native_goal_handoff']
        handoff = current.get('native_goal_handoff')
        retains_call = isinstance(handoff, dict) and all(
            handoff.get(key) == old_handoff.get(key)
            for key in ('context_id', 'action_source', 'action_index'))
        resolved = any(
            op.get('host_goal_action') == 'set'
            and op.get('reference') == old_handoff.get('action_source')
            and op.get('context_id') == old_handoff.get('context_id')
            and op.get('index') == old_handoff.get('action_index')
            and op.get('status') in ('succeeded', 'failed') and nonempty_text(op.get('evidence'))
            and nonempty_text(op.get('goal_followup_source'))
            and op['goal_followup_source'] not in (op.get('reference'), op.get('evidence'))
            and type(op.get('goal_followup_index')) is int
            and type(op.get('index')) is int and op['goal_followup_index'] > op['index']
            for op in current_operations.values())
        if not (retains_call or resolved):
            errors.append('preserve the unresolved native set_goal call until its result is evidenced')
    for ident, old in operations_by_id(previous).items():
        if 'host_goal_action' in old:
            observed = current_operations.get(ident)
            if (not observed or any(observed.get(key) != old[key] for key in ('host_goal_action', 'context_id', 'index')
                                    if key in old)
                    or observed.get('reference') != old.get('reference')
                    or old.get('status') == 'succeeded' and any(
                        observed.get(key) != old.get(key) for key in ('evidence', 'status'))):
                errors.append('retain the recorded Goal operation and result: ' + ident)
        if old.get('status') == 'succeeded' and 'review_result' in old:
            observed = current_operations.get(ident)
            fixed = ('reference', 'status', 'evidence', 'product', 'reviewer', 'review_result')
            coverage = ('review_checks', 'code_only_source', 'coverage_recovery_source')
            # Legacy reports may be indexed once from their original source, never rewritten.
            recovering = (observed and not any(k in old for k in coverage)
                          and nonempty_text(old.get('evidence'))
                          and observed.get('coverage_recovery_source') == old['evidence']
                          and ('review_checks' in observed) != ('code_only_source' in observed))
            if not observed or any(observed.get(k) != old.get(k) for k in (
                    fixed if recovering else fixed + coverage)):
                errors.append('retain the recorded review result: ' + ident)
        pending = old.get('status') in ('running', 'unknown')
        blocking = old.get('blocks_next') or old.get('blocks_completion', True)
        if not (pending and old.get('side_effect') or
                (pending or old.get('status') == 'failed') and blocking):
            continue
        observed = current_operations.get(ident)
        if observed is None or observed.get('reference') != old.get('reference'):
            problem = 'unresolved' if pending else 'blocking failed'
            errors.append(problem + ' operation must keep its id and reference: ' + ident)
            continue
        if old.get('side_effect') is True and observed.get('side_effect') is False:
            errors.append('unresolved operation cannot discard its side effect: ' + ident)
        new_status = observed.get('status')
        fresh_evidence = (has_new_source(observed.get('evidence'), old.get('evidence')) or
                          has_new_source(observed.get('evidence_revision'), old.get('evidence_revision'),
                                         normalize_spacing=True))
        if new_status in ('succeeded', 'failed') and new_status != old.get('status') and not fresh_evidence:
            errors.append('operation result requires new evidence: ' + ident)
        if new_status == 'succeeded':
            continue
        handled_failure = old.get('status') == new_status == 'failed' and fresh_evidence
        read_only_pending = (new_status in ('running', 'unknown') and
                             old.get('side_effect') is False and observed.get('side_effect') is False)
        next_is_independent = (pending and read_only_pending and
                               has_new_source(observed.get('next_dependency_evidence'),
                                              old.get('next_dependency_evidence'), normalize_spacing=True))
        if (old.get('blocks_next') is True and observed.get('blocks_next') is False and
                not (handled_failure or next_is_independent)):
            errors.append('unresolved operation cannot stop blocking next: ' + ident)
        if old.get('blocks_completion', True) and observed.get('blocks_completion') is False:
            observed_scope = read_only_pending and fresh_evidence
            if not (confirmed_scope_change or observed_scope or handled_failure):
                errors.append('unresolved operation cannot stop blocking completion without scope evidence: ' + ident)
    return errors


def resume_ref(point):
    return tuple(point.get(k) for k in ('id', 'phase', 'status', 'action_revision', 'wait_evidence')) if isinstance(point, dict) else None


def branch_refs(history):
    return [(row.get('id'), row.get('origin'), row.get('relation'), row.get('target'),
             row.get('branch_revision_source'), row.get('result_delivery_source'), row.get('revoked_return_sources'))
            for row in history if isinstance(row, dict)]


def held_task(state):
    """Protect the return point and permissions without freezing display text."""
    view = dict(state)
    for key in ('next_action', 'goal', 'wait_reason'):
        view.pop(key, None)
    grant = execution_authorization_payload(state)
    for key in ('execution_scope', 'plan', 'goals'):
        if key in state:
            view[key] = grant[key]
    if isinstance(state.get('plan'), dict):
        view['progress'] = structural_rows(state['plan'].get('steps'), ('status', 'evidence'))
    if isinstance(state.get('goal_scope_baseline'), dict):
        view['goal_scope_baseline'] = goal_refs(state['goal_scope_baseline'])
    for key in ('decisions', 'confirmed_requirements'):
        if key in state:
            view[key] = structural_rows(state[key], ('status', 'source', 'meaning_revision', 'blocks_plan'))
    return view


def separate_waiting_update(previous, current, frame, record):
    """Bind a separate main-task fact update to a later user turn while return remains refused."""
    if not isinstance(record, dict):
        return False
    turn, answer = record.get('turn_id'), record.get('answer')
    if not all(isinstance(v, str) and v.strip() for v in (turn, answer)):
        return False
    for key in ('source', 'return_answer_source', 'return_question_source', 'result_delivery_source'):
        prior = frame.get(key)
        if prior and (cites_source_id(prior, turn)
                      or not return_source_is_eligible(turn, prior)):
            return False
    removed = current.get('removed_decisions', {})
    if not isinstance(removed, dict):
        return False
    changes = []
    for group in ('decisions', 'confirmed_requirements'):
        for rows in (previous.get(group, []), current.get(group, [])):
            if not isinstance(rows, list) or any(not isinstance(row, dict) or
                                                 not isinstance(row.get('id'), str) for row in rows):
                return False
        old = {row['id']: row for row in previous.get(group, [])}
        new = {row['id']: row for row in current.get(group, [])}
        for ident in old.keys() | new.keys():
            if (ident in old and ident in new and all(old[ident].get(k) == new[ident].get(k)
                    for k in ('status', 'source', 'constraint_source', 'detail_source', 'meaning_revision'))):
                continue
            before = old.get(ident, {})
            if ident not in new:
                sources = [removed.get(ident)]
            else:
                sources = [new[ident].get(key) for key in ('source', 'constraint_source', 'detail_source')
                           if new[ident].get(key) != before.get(key)]
            changes.append(any(cites_source_id(source, turn) for source in sources))
    if not changes or not all(changes):
        return False
    # For a disk-backed main update, match the same turn and answer that normal final uses.
    if 'read_only_source' in record:
        check_final_record({'read_only_source': record['read_only_source']})
    else:
        check_final_record(record, current.get('branch_history', []))
    return True


def validate_branch_handoff(previous, current, old_frames, new_frames, main_record):
    # Pushing or popping a child is that child's handoff. An inactive ancestor does not own it.
    active = []
    if old_frames and len(old_frames) >= len(new_frames):
        active.append(old_frames[-1])
    if new_frames and len(new_frames) >= len(old_frames):
        active.append(new_frames[-1])
    if not any(frame.get('branch', {}).get('relation') == 'unrelated' and
               (frame.get('return_answer') == 'no' or frame.get('result_delivery_source')) for frame in active):
        # Ordinary returns keep their prior behavior. Return consent alone cannot create an authorization.
        consent = {return_consent_source(frame) for frame in active if unrelated_closed(frame)}
        old_gates, new_gates = previous.get('gates'), current.get('gates')
        if consent and isinstance(old_gates, dict) and isinstance(new_gates, dict):
            for key, source in new_gates.items():
                if isinstance(source, str) and source in consent and old_gates.get(key) != source:
                    return ['interruption return consent cannot itself authorize the main task']
        return []
    before_main, after_main = held_task(previous), held_task(current)
    changes = {key for key in before_main.keys() | after_main.keys() if before_main.get(key) != after_main.get(key)}
    changes -= {'interruptions', 'branch_history'}
    if interruption_holds_main(previous) or interruption_holds_main(current):
        changes -= {'scope_limited', 'scope_limited_source', 'local_only', 'local_only_source', 'local_done',
                    'discussion_question_waiver_source'}
        if 'paused' in (previous.get('status'), current.get('status')):
            changes -= {'status', 'wait_reason', 'wait_evidence', 'resume_source', 'discussion_pause_scope'}
    for before, after in zip(old_frames, new_frames[:-1]):
        if resume_ref(before) != resume_ref(after):
            return ['delivering an interruption result must preserve its parent interruption']
    if not changes:
        return []
    if (changes <= {'decisions', 'confirmed_requirements', 'removed_decisions', 'impact_review'}
            and old_frames == new_frames and new_frames and unrelated_closed(new_frames[-1])
            and interruption_delivery_source(new_frames[-1]) and new_frames[-1].get('return_answer') == 'no'
            and separate_waiting_update(previous, current, new_frames[-1], main_record)):
        return []
    return ['interruption handoff must preserve the main task; record independent user changes separately: '
            + ', '.join(sorted(changes))]


def validate_step_transition(old_plan, new_plan, revision_source, *, both_executing):
    errors = []
    old_steps = old_plan.get('steps') if isinstance(old_plan, dict) and isinstance(old_plan.get('steps'), list) else []
    new_steps = new_plan.get('steps') if isinstance(new_plan, dict) and isinstance(new_plan.get('steps'), list) else []
    old_steps_by_id = {
        step.get('id'): step for step in old_steps
        if isinstance(step, dict) and isinstance(step.get('id'), str)
    }
    new_steps_by_id = {
        step.get('id'): step for step in new_steps
        if isinstance(step, dict) and isinstance(step.get('id'), str)
    }
    old_step_order = [step.get('id') for step in old_steps if isinstance(step, dict)]
    new_step_order = [step.get('id') for step in new_steps if isinstance(step, dict)]
    for ident in set(old_steps_by_id) & set(new_steps_by_id):
        old_step, new_step = old_steps_by_id[ident], new_steps_by_id[ident]
        if (old_step.get('status') == 'done' and
                old_step.get('meaning_revision') == new_step.get('meaning_revision') and
                new_step.get('status') != 'done'):
            errors.append('completed plan step cannot change status')
    same_plan_identity = (
        isinstance(old_plan, dict) and isinstance(new_plan, dict) and
        old_plan.get('evidence') == new_plan.get('evidence') and
        both_executing
    )
    if same_plan_identity and (old_steps_by_id or new_steps_by_id):
        if set(old_steps_by_id) != set(new_steps_by_id):
            errors.append('plan step ids cannot change without a new plan')
        if old_step_order != new_step_order:
            errors.append('plan step order cannot change')
        for ident in set(old_steps_by_id) & set(new_steps_by_id):
            old_step, new_step = old_steps_by_id[ident], new_steps_by_id[ident]
            if old_step.get('meaning_revision') != new_step.get('meaning_revision'):
                errors.append('plan step action cannot change without a new plan')
            old_status, new_status = old_step.get('status'), new_step.get('status')
            if old_status == new_status:
                continue
            if new_status == 'done' and old_status != 'in_progress':
                errors.append('plan step can become done only from in_progress')
            elif new_status == 'in_progress' and old_status not in ('pending', 'blocked'):
                errors.append('plan step can start only from pending or blocked')
        if (set(old_steps_by_id) != set(new_steps_by_id) or
                any(old_steps_by_id.get(ident, {}).get('meaning_revision') != new_steps_by_id.get(ident, {}).get('meaning_revision')
                    for ident in set(old_steps_by_id) & set(new_steps_by_id))):
            if (not isinstance(revision_source, str) or
                    not revision_source.strip()):
                errors.append('changed plan steps require plan_revision_source')
    if (not same_plan_identity and isinstance(old_plan, dict) and old_plan.get('presented') is True and
            (old_steps_by_id or new_steps_by_id) and
            (old_step_order != new_step_order or
             any(old_steps_by_id.get(ident, {}).get('meaning_revision') != new_steps_by_id.get(ident, {}).get('meaning_revision')
                 for ident in set(old_steps_by_id) | set(new_steps_by_id)))):
        if (not isinstance(revision_source, str) or
                not revision_source.strip()):
            errors.append('changed plan steps require plan_revision_source')
    return errors


def validate_transition(previous, current, *, verified_corrections=(), verified_resume=False,
                        verified_verifications=None, main_record=None, before_plan_sync=False):
    """Check explicit changes when both snapshots are available; never infer intent."""
    if not isinstance(previous, dict) or not isinstance(current, dict):
        return ['previous and current states must be objects']
    errors = []
    if previous.get('task_id') != current.get('task_id'):
        errors.append('task id changed')
    if (isinstance(previous.get('task_intake'), dict) and
            (not isinstance(current.get('task_intake'), dict) or
             current['task_intake'].get('confirmation_source') != previous['task_intake'].get('confirmation_source'))):
        errors.append('retain the original task intake confirmation')
    errors.extend(validate_analysis_transition(previous, current))
    old_groups, new_groups = previous.get('decision_groups', []), current.get('decision_groups', [])
    if (isinstance(old_groups, list) and old_groups and isinstance(previous.get('decisions'), list)
            and not validate_decision_groups(old_groups, previous['decisions'])):
        if (not isinstance(new_groups, list) or len(new_groups) < len(old_groups)
                or any(not isinstance(new, dict) or old['id'] != new.get('id') or old['items'] != new.get('items')
                       for old, new in zip(old_groups, new_groups))):
            errors.append('retain the original ordered decision groups and their source items')
        before = {row['id']: row for row in previous['decisions']
                  if isinstance(row, dict) and isinstance(row.get('id'), str)}
        current_items = current.get('decisions', [])
        after = {row['id']: row for row in current_items
                 if isinstance(row, dict) and isinstance(row.get('id'), str)} if isinstance(current_items, list) else {}
        for group in old_groups:
            for ident in group.get('items', []):
                old, new = before.get(ident, {}), after.get(ident, {})
                if not new or not nonempty_text(new.get('group_quote')):
                    errors.append('retain the original decision group item: ' + ident)
                if (old.get('status') == 'pending' and new.get('status') in ('decided', 'delegated', 'excluded')
                        and not has_new_source(new.get('source'), old.get('source'))):
                    errors.append('resolving an ordered pending item requires new evidence: ' + ident)
    old_scope = previous.get('execution_scope')
    new_scope = current.get('execution_scope')
    old_required = previous.get('independent_review_required_source') or (
        old_scope.get('independent_review_required_source') if isinstance(old_scope, dict) else None)
    new_required = current.get('independent_review_required_source') or (
        new_scope.get('independent_review_required_source') if isinstance(new_scope, dict) else None)
    if old_required and not new_required:
        errors.append('retain the applicable mandatory review requirement')
    previous_goals = previous.get('goals')
    if isinstance(previous_goals, dict) and (
            previous_goals.get('presented') is True or
            any(key in previous_goals for key in (
                'included', 'excluded', 'evidence_map', 'evidence', 'presentation_id'))):
        previous_baseline = previous.get('goal_scope_baseline')
        if not isinstance(previous_baseline, dict):
            errors.append('goal_scope_baseline required for previous goal state')
        elif goal_refs(previous_baseline) != goal_refs(previous_goals):
            errors.append('previous goal_scope_baseline must match previous included/excluded')
    old_frames, new_frames = previous.get('interruptions', []), current.get('interruptions', [])
    if not isinstance(old_frames, list) or not isinstance(new_frames, list):
        errors.append('interruptions must be lists for comparison')
    elif validate_interruptions(previous) or validate_interruptions(current):
        errors.append('invalid interruption for comparison')
    else:
        old_ids = [frame['id'] for frame in old_frames]
        new_ids = [frame['id'] for frame in new_frames]
        common = min(len(old_ids), len(new_ids))
        if old_ids[:common] != new_ids[:common]:
            errors.append('interruption order changed or active request was replaced')
        if len(new_ids) < len(old_ids):
            if len(old_ids) - len(new_ids) != 1:
                errors.append('resume one interruption at a time')
            elif old_frames[-1]['status'] not in ('complete', 'cancelled'):
                errors.append('cannot resume before interruption completes or is cancelled')
        history = list(previous.get('branch_history', []))
        if len(new_ids) + 1 == len(old_ids):
            closed = old_frames[-1]
            if 'branch' in closed:
                history.append(branch_record(closed))
            if unrelated_closed(closed):
                parent = new_frames[-1] if new_frames else current
                if interruption_holds_main(previous):
                    prior_parent = old_frames[-2] if new_frames else previous
                    held_fields = ('scope_limited', 'scope_limited_source', 'local_only', 'local_only_source',
                                   'local_done', 'discussion_question_waiver_source', 'discussion_pause_scope',
                                   'gates', 'execution_scope',
                                   'plan', 'goals', 'decisions', 'confirmed_requirements')
                    if (resume_ref(previous) != resume_ref(current) or
                            resume_ref(prior_parent) != resume_ref(parent) or
                            any(held_task(previous).get(key) != held_task(current).get(key) for key in held_fields)):
                        errors.append('archiving a held interruption must preserve the main task and its scope')
                elif not return_consent_source(closed) or resume_ref(parent) != resume_ref(closed['resume_point']):
                    errors.append('return requires explicit agreement and the original pending point')
        if branch_refs(current.get('branch_history', [])) != branch_refs(history):
            errors.append('preserve branch history and archive the reconciled branch')
        if any('return_answer' in frame and not (
                frame['return_answer'] == 'no' and 'return_question_source' not in frame)
                for frame in new_frames[common:]):
            errors.append('return answer requires a preceding interruption with a presented question')
        errors.extend(validate_branch_handoff(previous, current, old_frames, new_frames, main_record))
        for old, new in zip(old_frames[:common], new_frames[:common]):
            if old['id'] != new['id']:
                continue
            branch_changed = False
            if 'branch' in old:
                branch = new.get('branch', {})
                if not branch or old['branch']['origin'] != branch.get('origin'):
                    errors.append('recorded branch must retain its origin')
                branch_changed = any(old['branch'].get(key) != branch.get(key)
                                     for key in ('relation', 'target', 'meaning_revision'))
                if branch_changed and not has_new_source(
                        new.get('branch_revision_source'), old.get('branch_revision_source')):
                    errors.append('branch changes require fresh revision evidence')
                if old.get('branch_revision_source') and not new.get('branch_revision_source'):
                    errors.append('preserve the recorded branch revision source')
            instruction_changed = (new.get('return_instruction_source') is not None and
                                   new.get('return_instruction_source') != old.get('return_instruction_source'))
            old_consent = return_consent_source(old)
            newly_held = not interruption_holds_main(previous) and interruption_holds_main(current)
            if newly_held and old_consent and old_consent == return_consent_source(new):
                errors.append('a new pause or turn limit invalidates earlier return consent')
            revoked = list(old.get('revoked_return_sources', []))
            if old_consent and old_consent != return_consent_source(new) and old_consent not in revoked:
                revoked.append(old_consent)
            if new.get('revoked_return_sources', []) != revoked:
                errors.append('preserve superseded return consent in revoked_return_sources')
            if instruction_changed:
                if old.get('return_answer') == 'no' and old.get('return_question_source'):
                    errors.append('after a refusal, update the answer to the original return question')
                if not all(return_source_is_eligible(new['return_instruction_source'], source)
                           for source in (old_consent, old.get('return_answer_source'))):
                    errors.append('return instruction requires a fresh user source')
            clearing_return = (new.get('return_answer') is None and
                               (instruction_changed or newly_held and old_consent or branch_changed and
                                new.get('branch', {}).get('relation') == 'related'))
            answer_changed = any(old.get(key) != new.get(key) for key in ('return_answer', 'return_answer_source'))
            if (old.get('return_answer') and not clearing_return and
                    old.get('return_question_source') != new.get('return_question_source')):
                errors.append('preserve the original return question when updating its answer')
            if answer_changed and not clearing_return:
                unsolicited_no = new.get('return_answer') == 'no' and not old.get('return_question_source')
                if ((not old.get('return_question_source') and not unsolicited_no) or
                        old.get('return_question_source') != new.get('return_question_source') or
                        not return_source_is_eligible(new.get('return_answer_source'), old.get('return_answer_source')) or
                        not return_source_is_eligible(new.get('return_answer_source'), old_consent)):
                    errors.append('return answer requires the preceding question and a fresh reply')
            if old.get('meaning_revision') != new.get('meaning_revision') and old['source'] == new['source']:
                errors.append('changed interruption request requires new source')
            if old.get('resume_point') is not None and resume_ref(old.get('resume_point')) != resume_ref(new.get('resume_point')):
                errors.append('saved interruption resume_point cannot change')
            if old.get('result_delivery_source') and old['result_delivery_source'] != new.get('result_delivery_source'):
                errors.append('preserve the actual interruption result delivery source')
            if (interruption_delivery_source(new) and unrelated_closed(old)
                    and old.get('result_evidence') != new.get('result_evidence')):
                errors.append('a delivered interruption result must retain its result evidence')
            if old['status'] == 'paused' and new['status'] not in ('paused', 'cancelled'):
                if not has_new_source(new.get('resume_source'), old.get('resume_source')):
                    errors.append('resuming paused interruption requires source')
            if old['status'] in ('complete', 'cancelled') and new['status'] != old['status']:
                errors.append('completed interruption cannot change status')
    old_plan, new_plan = previous.get('plan'), current.get('plan')
    old_plan_unshown = isinstance(old_plan, dict) and old_plan.get('presented') is False
    old_plan_shown = isinstance(old_plan, dict) and old_plan.get('presented') is True
    new_plan_unshown = isinstance(new_plan, dict) and new_plan.get('presented') is False
    new_plan_shown = isinstance(new_plan, dict) and new_plan.get('presented') is True
    first_display = not old_plan_shown and new_plan_shown
    if first_display and not old_plan_unshown:
        errors.append('formal plan display requires the preceding discussion or presentation state')
    revision_source = current.get('plan_revision_source')
    if (old_plan_shown and new_plan_unshown and
            (not isinstance(revision_source, str) or not revision_source.strip() or
             revision_source == previous.get('plan_revision_source'))):
        errors.append('a previously presented formal plan must retain its presentation state without a revision source')
    old_goals_shown = isinstance(previous_goals, dict) and previous_goals.get('presented') is True
    entered_planning = (previous.get('phase') == 'discussion' and current.get('phase') == 'planning' and
                        (not old_plan_shown or old_goals_shown))
    confirmed = discussion_transition_confirmed(current)
    if (first_display or entered_planning) and (not confirmed or not discussion_ready(current)):
        errors.append('first formal plan presentation requires confirmed discussion transition')
    if first_display:
        new_goals = current.get('goals')
        if not isinstance(new_goals, dict) or new_goals.get('presented') is not True:
            errors.append('first formal plan and goals must be presented together')
    current_goals = current.get('goals')
    old_reviewer = previous.get('discussion_reviewer')
    if (isinstance(old_reviewer, dict) and previous.get('phase') in ('analysis', 'discussion', 'planning', 'goals')
            and old_reviewer != current.get('discussion_reviewer')
            and not has_new_source(current.get('discussion_reviewer_change_source'),
                                   previous.get('discussion_reviewer_change_source'))):
        errors.append('changing the assigned discussion reviewer requires a current source')
    delivery_source = current.get('discussion_report_delivery_source')
    if (nonempty_text(delivery_source) and
            delivery_source == previous.get('discussion_report_delivery_source') and
            discussion_report_ref(previous) != discussion_report_ref(current)):
        errors.append('a changed discussion report requires its own delivery source')
    required_delivery_history = discussion_report_delivery_history(previous, current)
    if required_delivery_history:
        current_history = current.get('discussion_report_delivery_history', {})
        if not isinstance(current_history, dict) or any(
                current_history.get(source) != request for source, request in required_delivery_history.items()):
            errors.append('keep historical discussion report delivery sources when continuing')
    reopening_discussion = (current.get('phase') == 'discussion' and
                            new_plan_shown and
                            isinstance(current_goals, dict) and current_goals.get('presented') is True)
    discussion_changed = discussion_scope(previous) != discussion_scope(current)
    discussion_changed |= bool(verified_corrections)
    old_closure_question = previous.get('discussion_closure_question_source')
    if (previous.get('phase') == 'discussion' and not discussion_transition_confirmed(previous)
            and not confirmed and old_closure_question
            and old_closure_question == current.get('discussion_closure_question_source')
            and (discussion_changed or not discussion_ready(current))):
        errors.append('discussion transition must be reconfirmed after a material change')
    if (new_plan_unshown or first_display or entered_planning or reopening_discussion) and confirmed:
        follows_confirmed_discussion = (old_plan_unshown or
                                        (old_plan_shown and new_plan_shown and
                                         previous.get('phase') == 'discussion' and
                                         previous.get('status') == 'continue'))
        same_closure = (follows_confirmed_discussion and discussion_transition_confirmed(previous) and
                        all(previous.get(key) == current.get(key) for key in
                            ('discussion_closure_question_source', 'discussion_closure_source')))
        waiting_for_question = (previous.get('phase') == 'discussion' and
                                discussion_transition_waiting(previous) and
                                previous.get('wait_evidence') == current.get('discussion_closure_question_source'))
        if not (same_closure or waiting_for_question):
            errors.append('discussion transition answer must match the preceding question')
        if not discussion_ready(previous) or not discussion_ready(current) or discussion_changed:
            errors.append('discussion transition must be reconfirmed after a material change')
    delivered = (isinstance(new_plan, dict) and new_plan.get('presented') is True and
                 (not isinstance(old_plan, dict) or old_plan.get('presented') is not True or
                  old_plan.get('evidence') != new_plan.get('evidence')))
    delivery_source = current.get('plan_request_delivery_source')
    if isinstance(delivery_source, str) and delivery_source.strip() and isinstance(new_plan, dict) and new_plan.get('presented') is True:
        delivered = True
    if previous.get('plan_requested') is True and current.get('plan_requested') is False and not delivered:
        source = current.get('plan_request_change_source')
        if not isinstance(source, str) or not source.strip():
            errors.append('withdrawing plan request requires source')
    if previous.get('status') == 'paused' and current.get('status') != 'paused':
        if (not verified_resume and not corrects_discussion_pause(previous, current)
                and not has_new_source(current.get('resume_source'), previous.get('resume_source'))):
            errors.append('resuming paused task requires source')
    if (previous.get('status') == current.get('status') == 'wait_user'
            and previous.get('phase') in ('planning', 'goals')
            and pending_authorizations(current, include_limited=True) is not None
            and isinstance(previous.get('gates'), dict)):
        # A temporary scope or interruption does not erase the main question's history.
        if (any(bool(previous['gates'].get(key)) != bool(current['gates'].get(key)) for key in GATES)
                and not has_new_source(current.get('wait_evidence'), previous.get('wait_evidence'), normalize_spacing=True)):
            errors.append('authorization choices changed: clear the old wait or cite the new question')
    if (previous.get('phase') == current.get('phase') == 'discussion'
            and previous.get('status') == 'continue' and current.get('status') == 'wait_user'
            and not current.get('interruptions') and not discussion_transition_waiting(current)
            and not current.get('wait_decision_id')
            and isinstance(current.get('decisions'), list)
            and any(isinstance(row, dict) and row.get('status') == 'pending'
                    and row.get('blocks_plan', True) is not False for row in current['decisions'])):
        errors.append('new discussion decision wait requires wait_decision_id')
    if (previous.get('phase') == current.get('phase') == 'discussion'
            and previous.get('status') == current.get('status') == 'wait_user'
            and previous.get('wait_evidence') == current.get('wait_evidence')):
        old_wait_id = previous.get('wait_decision_id')
        if old_wait_id and any(isinstance(row, dict) and row.get('id') == old_wait_id
                               and row.get('status') != 'pending'
                               for row in current.get('decisions', [])):
            errors.append('discussion wait is obsolete: update the next action from the resolved decision')
    if (current.get('phase') == 'discussion' and current.get('status') == 'wait_tool'
            and previous.get('status') == 'wait_user'
            and not observed_discussion_operations(current.get('operations', []))
            and not has_new_source(current.get('wait_evidence'), previous.get('wait_evidence'), normalize_spacing=True)):
        errors.append('discussion tool wait cannot reuse a user question as tool evidence')
    if (current.get('phase') == 'discussion' and current.get('status') == 'wait_tool'
            and current.get('plan_requested') is True and isinstance(new_plan, dict)
            and current.get('plan_request_source') != previous.get('plan_request_source')
            and pending_plan_request_action(current)
            and not current_discussion_report(current)
            and not wait_has_current_dependency(current, previous, 'plan_request_source')):
        errors.append('new plan request requires current evidence before waiting for its draft')
    old_waiver = previous.get('discussion_question_waiver_source')
    new_waiver = current.get('discussion_question_waiver_source')
    left_local_only = previous.get('local_only') is True and current.get('local_only') is not True
    if (current.get('phase') == 'discussion' and current.get('status') == 'paused'
            and previous.get('status') != 'paused'
            and any(not has_new_source(new_waiver, source, normalize_spacing=True)
                    for source in (old_waiver, previous.get('scope_limited_source'), previous.get('local_only_source')))):
        errors.append('pausing discussion requires a new explicit pause source')
    if (current.get('phase') == 'discussion' and current.get('status') == 'paused'
            and previous.get('status') != 'paused' and current.get('discussion_pause_scope') != 'discussion'):
        errors.append('pausing discussion requires an assessment that the user explicitly paused discussion itself')
    if (old_waiver and new_waiver == old_waiver and current.get('status') != 'paused'
            and (previous.get('status') == 'paused' or left_local_only)):
        errors.append('discussion question waiver cannot persist across resume')
    changed = previous.get('goal_revision') != current.get('goal_revision') or bool(verified_corrections)
    if previous.get('goal_revision') is not None and not nonempty_text(current.get('goal_revision')):
        errors.append('retain goal_revision or record the new goal revision source')
    removals = current.get('removed_decisions', {})
    previous_removals = previous.get('removed_decisions', {})
    if not isinstance(removals, dict) or not isinstance(previous_removals, dict):
        return errors + ['removed decisions must be an object']
    for group in ('decisions', 'confirmed_requirements'):
        before, after = previous.get(group, []), current.get(group, [])
        if not isinstance(before, list) or not isinstance(after, list):
            return errors + [group + ' must be lists for comparison']
        by_id = {row['id']: row for row in after if isinstance(row, dict) and isinstance(row.get('id'), str)}
        if group == 'confirmed_requirements':
            prior_ids = {row['id'] for row in before if isinstance(row, dict) and isinstance(row.get('id'), str)}
            changed |= bool(by_id.keys() - prior_ids)
        for old in before:
            if not isinstance(old, dict) or not isinstance(old.get('id'), str):
                continue
            ident = old['id']
            item = by_id.get(ident)
            revised = item is not None and old.get('meaning_revision') != item.get('meaning_revision')
            if revised and not nonempty_text(item.get('meaning_revision')):
                errors.append('retain meaning_revision or record the new revision source: ' + ident)
            if group == 'decisions' and old.get('status') == 'pending':
                if (previous.get('phase') == current.get('phase') == 'discussion'
                        and old.get('blocks_plan') is not False):
                    if item is None and not has_new_source(removals.get(ident), previous_removals.get(ident)):
                        errors.append('removed pending decision requires the source that resolved or replaced it: ' + ident)
                    elif (item is not None and item.get('status') == 'pending'
                          and item.get('blocks_plan') is False
                          and (not has_new_source(item.get('detail_source'), old.get('detail_source'))
                               or item.get('deferral_basis') not in ('user_limit', 'no_current_dependency'))):
                        errors.append('deferring a pending decision requires supporting evidence: ' + ident)
                continue
            if group == 'decisions' and old.get('status') not in ('decided', 'delegated', 'excluded'):
                continue
            if item is None:
                changed = True
                withdrawal = removals.get(ident)
                if not (has_new_source(withdrawal, old.get('source')) and
                        has_new_source(withdrawal, previous_removals.get(ident))):
                    errors.append('removed decision requires source' if group == 'decisions'
                                  else 'removed confirmed requirement requires withdrawal source: ' + ident)
                continue
            if group == 'confirmed_requirements':
                if revised:
                    changed = True
                    sources = ('source', 'constraint_source', 'detail_source')
                    if verified_verifications is not None:
                        fresh = ident in verified_verifications
                    else:
                        prior_sources = [old.get(key) for key in sources]
                        fresh = any(newly_cited(source, item.get('meaning_revision'), prior_sources)
                                    for source in (item.get(key) for key in sources))
                    if not fresh:
                        errors.append(f'changed confirmed requirement {ident} requires fresh supporting evidence')
                continue
            if revised or old.get('status') != item.get('status'):
                changed = True
                source = item.get('source')
                source_changed = has_new_source(source, old.get('source'))
                if revised and verified_verifications is None:
                    source_changed = newly_cited(source, item.get('meaning_revision'),
                                                 (old.get('source'), old.get('detail_source')))
                if item.get('status') != 'pending' and not source_changed:
                    review = current.get('impact_review')
                    within_delegation = (old.get('status') == item.get('status') == 'delegated' and
                                         bool(item.get('source')) and
                                         newly_cited(item.get('detail_source'), item.get('meaning_revision'),
                                                     (old.get('source'), old.get('detail_source'))) and
                                         isinstance(review, dict) and isinstance(review.get('reason'), str) and
                                         bool(review['reason'].strip()))
                    if (not within_delegation and ident not in verified_corrections
                            and ident not in (verified_verifications or ())):
                        errors.append('changed decision requires new source')
    old_plan, new_plan = previous.get('plan'), current.get('plan')
    if isinstance(old_plan, dict) and isinstance(new_plan, dict) and old_plan.get('presented') is True and new_plan.get('presented') is True and old_plan.get('evidence') != new_plan.get('evidence'):
        changed = True
        if (not isinstance(current.get('plan_revision_source'), str) or
                not current['plan_revision_source'].strip()):
            errors.append('changed plan evidence requires plan_revision_source')
        elif current.get('plan_revision_source') == previous.get('plan_revision_source'):
            errors.append('changed plan evidence requires a new plan_revision_source')
    old_execution_begun = previous.get('execution_begun') is True
    new_execution_begun = current.get('execution_begun') is True
    previous_plan_fields = old_plan if isinstance(old_plan, dict) else {}
    current_plan_fields = new_plan if isinstance(new_plan, dict) else {}
    previous_authorization = execution_authorization_payload(previous)
    current_authorization = execution_authorization_payload(current)
    if (new_execution_begun and not old_execution_begun and
            (previous.get('phase') != 'execution' or previous.get('status') != 'continue' or
             previous_authorization != current_authorization or plan_actions(old_plan) != plan_actions(new_plan)
             or any(previous_plan_fields.get(key) != current_plan_fields.get(key)
                    for key in ('acceptance_checks', 'delivery_step_id')))):
        errors.append('starting execution requires the matching state used for begin')
    if old_execution_begun and not new_execution_begun:
        if (not isinstance(current.get('execution_reset_source'), str) or
                not current['execution_reset_source'].strip()):
            errors.append('stopping begun execution requires execution_reset_source')
    old_receipt = previous.get('execution_receipt')
    new_receipt = current.get('execution_receipt')
    if (old_execution_begun and new_execution_begun and isinstance(old_receipt, dict)
            and 'confirmed_actions' in old_receipt and (
                not isinstance(new_receipt, dict) or any(
                    old_receipt.get(key) != new_receipt.get(key)
                    for key in ('confirmed_actions', 'acceptance_checks', 'delivery_step_id')))):
        errors.append('keep the confirmed plan and acceptance bindings until an authorized new begin')
    if (old_execution_begun and new_execution_begun
            and any(previous_plan_fields.get(key) != current_plan_fields.get(key)
                    for key in ('acceptance_checks', 'delivery_step_id'))):
        errors.append('changes to acceptance or delivery steps require the confirmed plan revision')
    if (old_execution_begun and new_execution_begun and
            current.get('execution_receipt') != previous.get('execution_receipt') and
            current.get('execution_receipt') == execution_receipt(current) and
            previous_authorization != current_authorization):
        errors.append('changed execution authorization requires stopping and a new begin')
    old_scope = previous_authorization['execution_scope']
    new_scope = current_authorization['execution_scope']
    if old_scope != new_scope:
        if old_execution_begun and not new_execution_begun and not current.get('execution_reset_source'):
            errors.append('changed execution_scope requires execution_reset_source')
        if old_execution_begun and new_execution_begun:
            errors.append('changed execution_scope requires stopping and a new begin')
        if isinstance(old_scope, dict) and isinstance(new_scope, dict):
            old_boundary = {key: value for key, value in old_scope.items() if key not in ('subagent_policy', 'source')}
            new_boundary = {key: value for key, value in new_scope.items() if key not in ('subagent_policy', 'source')}
            old_policy, new_policy = old_scope.get('subagent_policy'), new_scope.get('subagent_policy')
            if (old_boundary != new_boundary and
                    not fresh_message(new_scope.get('source'), old_scope.get('source'))):
                errors.append('changed execution_scope requires a new source')
            if isinstance(old_policy, dict) and isinstance(new_policy, dict):
                if old_policy.get('execution') != new_policy.get('execution'):
                    if not fresh_message(new_scope.get('source'), old_scope.get('source')):
                        errors.append('changed execution delegation requires a new execution scope source')
                if any(old_policy.get(key) != new_policy.get(key) for key in (
                        'review', 'code_only_source', 'review_conditions', 'restriction')):
                    old_gates, new_gates = previous.get('gates'), current.get('gates')
                    old_review_source = old_gates.get('subagents') if isinstance(old_gates, dict) else None
                    new_review_source = new_gates.get('subagents') if isinstance(new_gates, dict) else None
                    if not fresh_message(new_review_source, old_review_source):
                        errors.append('changed independent review requires a new review source')
        if old_execution_begun and current.get('execution_receipt') == previous.get('execution_receipt'):
            errors.append('changed execution_scope requires a new execution_receipt')
    old_tracking = (previous_authorization['goals']['local_goal_id'], previous_authorization['goal_tracking'])
    new_tracking = (current_authorization['goals']['local_goal_id'], current_authorization['goal_tracking'])
    transfer = current.get('tracking_transfer')
    history = previous.get('goal_recreate_history', [])
    if previous.get('goal_recreate_source'):
        if previous.get('goal_deleted_source') != current.get('goal_deleted_source'):
            if isinstance(history, list):
                history = history + [previous['goal_recreate_source']]
        elif current.get('goal_recreate_source') != previous['goal_recreate_source']:
            errors.append('preserve recreation request for this deletion')
    if current.get('goal_recreate_history', []) != history:
        errors.append('preserve prior recreation requests across recovery')
    if previous.get('goal_deleted_source') and current.get('goal_deleted_source') != previous['goal_deleted_source']:
        if not has_new_source(current.get('goal_deleted_source'), previous['goal_deleted_source']):
            errors.append('preserve user deletion across recovery')
    old_mode = previous.get('goal_tracking_mode')
    old_carrier = previous.get('plan_tracking_mode', old_mode if old_mode in PLAN_TRACKING_MODES else 'plan')
    same_carriers = (old_mode, old_carrier) == (current.get('goal_tracking_mode'), current.get('plan_tracking_mode'))
    legacy = old_execution_begun and 'plan_tracking_mode' not in previous
    old_set = previous.get('goal_set_check_receipt')
    new_set = current.get('goal_set_check_receipt')
    errors.extend(repeated_goal_set_errors(previous, new_set))
    if (current.get('host_goal_completion') == 'complete' and host_goal_changed(current)
            and previous.get('host_goal_completion') != 'complete'):
        errors.append('cannot first claim native completion after the Goal changed')
    if (previous.get('host_goal_completion') == 'complete' and old_set == new_set
            and (old_set is not None or (old_tracking == new_tracking
                 and previous.get('completion_evidence') == current.get('completion_evidence')))
            and any(previous.get(key) != current.get(key) for key in (
                'host_goal_completion', 'goal_stop_check_receipt', 'native_goal_stop_receipt',
                'host_goal_completion_readback'))):
        errors.append('preserve the completed native Goal and its stop receipt')
    if (old_execution_begun and 'goal_plan_start' in previous
            and old_mode == current.get('goal_tracking_mode')
            and old_tracking[0] == new_tracking[0]
            and previous.get('goal_tracking_host_id') == current.get('goal_tracking_host_id')
            and old_set == new_set
            and previous['goal_plan_start'] != current.get('goal_plan_start')):
        errors.append('preserve the original first Plan sync for the same Goal tracking')
    prior = previous.get('tracking_transfer')
    if legacy and same_carriers and isinstance(transfer, dict) and old_mode in GOAL_TRACKING_FALLBACK_MODES:
        if {k: v for k, v in transfer.items() if k not in ('from_plan', 'to_plan')} != prior:
            errors.append('preserve original transfer when migrating unchanged local tracking')
    if isinstance(transfer, dict) and old_execution_begun and not same_carriers:
        if (transfer.get('from_mode') != old_mode
                or transfer.get('from_plan') != old_carrier
                or (isinstance(prior, dict) and prior.get('notice') == transfer.get('notice'))):
            errors.append('tracking_transfer requires a fresh notice from the previous mode')
    old_receipt = previous.get('tracking_receipt')
    new_receipt = current.get('tracking_receipt')
    if (not before_plan_sync and old_execution_begun and current.get('plan_tracking_mode') in PLAN_TRACKING_MODES
            and old_carrier == current.get('plan_tracking_mode')
            and isinstance(old_receipt, dict) and isinstance(new_receipt, dict)
            and old_receipt.get('readback') != new_receipt.get('readback')):
        if (type(old_receipt.get('index')) is not int or type(new_receipt.get('index')) is not int
                or new_receipt['index'] <= old_receipt['index']
                or new_receipt.get('source') == old_receipt.get('source')):
            errors.append('changed progress requires a newer tracking event and source')
    acceptance_after_deletion = host_acceptance_after_deletion(
        current, previous.get('execution_receipt', previous_authorization))
    if old_tracking != new_tracking and not acceptance_after_deletion:
        if old_execution_begun and not new_execution_begun and not current.get('execution_reset_source'):
            errors.append('changed goal tracking requires execution_reset_source')
        if old_execution_begun and new_execution_begun:
            errors.append('changed goal tracking requires stopping and a new begin')
        if (old_execution_begun and previous.get('goal_tracking_mode') != 'host'
                and current.get('goal_tracking_mode') == 'host'
                and not nonempty_text(current.get('goal_tracking_confirmation_source'))):
            errors.append('switching to host requires the actual goal authorization source')
        added_keys = new_tracking[1].keys() - old_tracking[1].keys()
        compatible_keys = set(GOAL_HANDOFF_FIELDS) | ({'plan_tracking_mode'} if legacy else set())
        adding_tracking_fields = (
            same_carriers and (old_tracking[0] == new_tracking[0]
                              or (legacy and old_mode == 'host' and old_tracking[0] is None))
            and bool(added_keys) and added_keys <= compatible_keys
            and old_tracking[1] == {k: v for k, v in new_tracking[1].items() if k not in added_keys}
        )
        if (not adding_tracking_fields and 'tracking_transfer' not in current and previous.get('goal_tracking_confirmation_source') ==
                current.get('goal_tracking_confirmation_source')):
            errors.append('changed goal tracking requires a new confirmation source')
        if old_execution_begun and current.get('execution_receipt') == previous.get('execution_receipt'):
            errors.append('changed goal tracking requires a new execution_receipt')
    errors.extend(validate_step_transition(
        old_plan, new_plan, current.get('plan_revision_source'),
        both_executing=all(item.get('phase') in ('execution', 'verification', 'review')
                           for item in (previous, current))))
    old_goals, new_goals = previous.get('goals'), current.get('goals')
    if (isinstance(old_plan, dict) and old_plan.get('presented') is True and
            (not isinstance(old_goals, dict) or old_goals.get('presented') is not True) and
            isinstance(new_goals, dict) and new_goals.get('presented') is True):
        plan_id = new_plan.get('presentation_id') if isinstance(new_plan, dict) else None
        goals_id = new_goals.get('presentation_id')
        if (not isinstance(plan_id, str) or not plan_id.strip() or
                not isinstance(goals_id, str) or not goals_id.strip() or
                plan_id != goals_id):
            errors.append('plan and goals must be presented with a shared presentation_id')
    old_scope = None
    new_scope = None
    old_baseline_scope = None
    new_baseline_scope = None
    if isinstance(old_goals, dict):
        old_scope = goal_refs(old_goals)
    if isinstance(new_goals, dict):
        new_scope = goal_refs(new_goals)
    old_baseline = previous.get('goal_scope_baseline')
    new_baseline = current.get('goal_scope_baseline')
    if isinstance(old_baseline, dict):
        old_baseline_scope = goal_refs(old_baseline)
    if isinstance(new_baseline, dict):
        new_baseline_scope = goal_refs(new_baseline)
    baseline_changed = (
        isinstance(old_baseline, dict) and
        old_baseline_scope != new_baseline_scope
    )
    goal_scope_changed = (
        (isinstance(old_goals, dict) and old_goals.get('presented') is True and
         (not isinstance(new_goals, dict) or old_scope != new_scope)) or
        baseline_changed
    )
    goal_evidence_changed = (
        isinstance(old_goals, dict) and isinstance(new_goals, dict) and
        old_goals.get('presented') is True and new_goals.get('presented') is True and
        old_goals.get('evidence') != new_goals.get('evidence')
    )
    old_local_goal_id = old_goals.get('local_goal_id') if isinstance(old_goals, dict) else None
    new_local_goal_id = new_goals.get('local_goal_id') if isinstance(new_goals, dict) else None
    goal_identity_changed = (
        isinstance(old_local_goal_id, str) and old_local_goal_id.strip() and
        (not isinstance(new_local_goal_id, str) or not new_local_goal_id.strip() or
         old_local_goal_id != new_local_goal_id)
    )
    if not goal_scope_changed and isinstance(old_goals, dict) and isinstance(new_goals, dict):
        before = old_goals.get('evidence_conditions')
        after = new_goals.get('evidence_conditions')
        if isinstance(before, dict) and any(
                not isinstance(after, dict) or not isinstance(after.get(k), dict)
                or not isinstance(v, dict) or after[k].keys() != v.keys()
                or (current.get('host_goal_verification') == 'receipt_only' and after[k] != v)
                for k, v in before.items()):
            errors.append('retain recovered evidence conditions for unchanged goals')
    if goal_scope_changed or goal_evidence_changed or goal_identity_changed:
        changed = True
        old_gates, new_gates = previous.get('gates'), current.get('gates')
        if (isinstance(old_gates, dict) and isinstance(new_gates, dict) and
                (not new_gates.get('goals') or
                 not fresh_message(new_gates.get('goals'), old_gates.get('goals')))):
            errors.append('changed goals require current goal confirmation source')
        if not current.get('superseded_goals') and current.get('host_goal_sync') not in ('stale', 'unavailable'):
            errors.append('changed goals require superseded_goals or stale host goal record')
    old_gates, new_gates = previous.get('gates'), current.get('gates')
    if changed and isinstance(old_gates, dict) and isinstance(new_gates, dict):
        retained = {name for name in GATES if old_gates.get(name) and old_gates.get(name) == new_gates.get(name)}
        if retained:
            review = current.get('impact_review')
            if not isinstance(review, dict) or not isinstance(review.get('reason'), str) or not review['reason'].strip() or not isinstance(review.get('retained'), list) or not all(isinstance(name, str) for name in review['retained']) or not retained.issubset(set(review['retained'])):
                errors.append('changed scope requires reviewing retained authorizations')
    if isinstance(old_plan, dict) and isinstance(new_plan, dict) and old_plan.get('presented') is True and new_plan.get('presented') is False:
        old_gates, new_gates = previous.get('gates'), current.get('gates')
        if isinstance(old_gates, dict) and isinstance(new_gates, dict):
            for name in ('plan', 'execution'):
                if old_gates.get(name) and old_gates.get(name) == new_gates.get(name):
                    errors.append('changed plan requires reviewing old ' + name + ' authorization')
    if goal_scope_changed or goal_evidence_changed:
        if isinstance(old_gates, dict) and isinstance(new_gates, dict):
            for name in ('goals', 'execution'):
                if old_gates.get(name) and old_gates.get(name) == new_gates.get(name):
                    errors.append('changed goals require reviewing old ' + name + ' authorization')
    confirmed_scope_change = (goal_scope_changed and isinstance(old_gates, dict) and
                              isinstance(new_gates, dict) and
                              fresh_message(new_gates.get('goals'), old_gates.get('goals')))
    errors.extend(validate_operation_transition(previous, current, confirmed_scope_change))
    return errors


def structural_rows(rows, fields):
    return {
        row['id']: {field: row.get(field) for field in fields}
        for row in (rows if isinstance(rows, list) else [])
        if isinstance(row, dict) and nonempty_text(row.get('id'))
    }


def discussion_ready(s):
    return (s.get('coverage_checked') is True and isinstance(s.get('decisions'), list) and
            not any(isinstance(row, dict) and row.get('status') == 'pending'
                    and row.get('blocks_plan') is not False for row in s['decisions']))


def discussion_scope(state):
    fields = ('task_id', 'goal_revision', 'discussion_scope_source')
    scope = {key: state.get(key) for key in fields}
    groups = state.get('decision_groups')
    scope['decision_groups'] = [
        {key: group.get(key) for key in ('id', 'items', 'source')}
        for group in (groups if isinstance(groups, list) else []) if isinstance(group, dict)
    ]
    scope['confirmed_requirements'] = structural_rows(
        state.get('confirmed_requirements'), ('meaning_revision',))
    scope['decisions'] = structural_rows(
        state.get('decisions'), ('status', 'meaning_revision', 'depends_on', 'blocks_plan', 'deferral_basis'))
    for row in scope['decisions'].values():
        row['blocks_plan'] = row['blocks_plan'] is not False
        row['depends_on'] = row['depends_on'] or []
    return scope


def has_discussion_coverage(state):
    review = state.get('discussion_coverage')
    return (state.get('coverage_checked') is True and isinstance(review, dict)
            and review.get('scope_ref') == discussion_scope(state)
            and nonempty_text(review.get('source'))
            and nonempty_text(review.get('findings')))


def nonempty_text(value):
    return isinstance(value, str) and bool(value.strip())


def acceptance_evidence_refs(goals):
    fields = ('kind', 'source', 'product', 'result', 'condition_ids', 'result_record', 'reuse', 'input_source',
              'output_source', 'tool_events_source', 'readback_source', 'model', 'method', 'environment',
              'after_review')
    return {ident: [{key: row.get(key) for key in fields} if isinstance(row, dict) else row for row in rows]
            for ident, rows in (goals.get('evidence_map') or {}).items()}


def message_locator(reference, *, explicit_id=False):
    """A qualified ID uses a full-width colon before the quote."""
    if not nonempty_text(reference):
        return ''
    head, quoted, _ = reference.strip().partition('：')
    for delimiter in '([（【':
        head = head.partition(delimiter)[0]
    if not (quoted or explicit_id):
        head = head.partition(':')[0]
    return head.strip()


def cites_source_id(reference, ident):
    locator = message_locator(ident, explicit_id=True)
    if not locator or not nonempty_text(reference):
        return False
    reference = reference.strip()
    if not reference.startswith(locator):
        return False
    tail = reference[len(locator):].lstrip()
    return not tail or tail[0] in ':：([（【'


def fresh_message(reference, previous):
    current = message_locator(reference)
    old = message_locator(previous)
    return (has_new_source(current, old, normalize_spacing=True)
            and not cites_source_id(current, old) and not cites_source_id(old, current))


def newly_cited(reference, ident, previous):
    return cites_source_id(reference, ident) and not any(
        cites_source_id(old, ident) or cites_source_id(ident, message_locator(old))
        for old in previous)


def discussion_report_ref(state):
    return state.get('discussion_report_source')


def discussion_report_delivery_history(previous, current):
    history = previous.get('discussion_report_delivery_history', {})
    history = dict(history) if isinstance(history, dict) else {}
    old_source = previous.get('discussion_report_delivery_source')
    if nonempty_text(old_source):
        old_request = discussion_report_ref(previous)
        if (old_request != discussion_report_ref(current) or
                old_source != current.get('discussion_report_delivery_source')):
            history.setdefault(old_source, old_request)
    return history


def has_discussion_report_delivery(state):
    return (nonempty_text(state.get('discussion_report_delivery_source'))
            and nonempty_text(state.get('discussion_report_source'))
            and nonempty_text(state.get('discussion_report_result'))
            and state.get('discussion_report_delivery_ref') == discussion_report_ref(state))


def current_discussion_report(state):
    return (state.get('phase') == 'discussion' and nonempty_text(state.get('discussion_report_source'))
            and not has_discussion_report_delivery(state))


def corrects_discussion_pause(previous, current):
    correction = current.get('discussion_pause_correction')
    return (previous.get('phase') == current.get('phase') == 'discussion'
            and previous.get('status') == 'paused' and current.get('status') == 'continue'
            and isinstance(correction, dict) and nonempty_text(correction.get('reason'))
            and nonempty_text(correction.get('source'))
            and correction.get('source') == previous.get('discussion_question_waiver_source')
            and not current.get('discussion_question_waiver_source'))


def discussion_review_context(state):
    fields = ('phase', 'status', 'action_revision', 'wait_evidence', 'wait_decision_id',
              'discussion_report_source', 'discussion_report_dependency_id',
              'discussion_report_delivery_source', 'discussion_report_delivery_ref',
              'discussion_question_waiver_source', 'discussion_pause_scope',
              'discussion_closure_question_source', 'discussion_closure_source', 'plan_request_source',
              'plan_revision_source')
    context = {field: state.get(field) for field in fields}
    context['scope_ref'] = discussion_scope(state)
    context['coverage_current'] = has_discussion_coverage(state)
    coverage = state.get('discussion_coverage')
    context['coverage_source'] = coverage.get('source') if isinstance(coverage, dict) else None
    context['report_ready'] = nonempty_text(state.get('discussion_report_result'))
    context['operations'] = structural_rows(
        state.get('operations'), ('reference', 'status', 'evidence', 'blocks_next', 'independent_of_wait'))
    context['interruptions'] = structural_rows(
        state.get('interruptions'), ('status', 'return_question_source', 'return_answer', 'result_delivery_source'))
    context['interruption_order'] = list(context['interruptions'])
    plan, goals = state.get('plan'), state.get('goals')
    if isinstance(plan, dict):
        context['plan'] = {key: plan.get(key) for key in
                           ('presented', 'presentation_id', 'evidence', 'draft_presented', 'draft_for_request')}
        context['plan']['steps'] = structural_rows(plan.get('steps'), ('status', 'meaning_revision'))
        context['plan']['step_order'] = list(context['plan']['steps'])
    if isinstance(goals, dict):
        context['goals'] = {key: goals.get(key) for key in ('presented', 'presentation_id', 'evidence')}
        for key in ('included', 'excluded'):
            context['goals'][key] = structural_rows(goals.get(key), ('meaning_revision',))
    return context


def validate_decision_groups(groups, decisions):
    if not isinstance(groups, list):
        return ['decision_groups must be an ordered list']
    by_id = {row['id']: row for row in decisions if isinstance(row, dict) and isinstance(row.get('id'), str)}
    seen_groups, seen_items = set(), set()
    for group in groups:
        if not isinstance(group, dict) or set(group) != {'id', 'source', 'items'}:
            return ['each decision group needs id, source and items']
        ident, source, items = group['id'], group['source'], group['items']
        if (not isinstance(ident, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]*', ident)
                or ident in seen_groups or not isinstance(source, str) or not source.strip()
                or not isinstance(items, list) or not items
                or any(not isinstance(item, str) or item not in by_id for item in items)):
            return ['invalid decision group or missing source item']
        seen_groups.add(ident)
        if len(set(items)) != len(items) or seen_items.intersection(items):
            return ['a decision may appear only once in ordered groups']
        seen_items.update(items)
        excerpts = [by_id[item].get('group_quote') for item in items]
        if any(not nonempty_text(quote) for quote in excerpts):
            return ['decision group items must cover the complete source in order: ' + ident]
    return []


def ready_discussion_questions(state):
    """Find unanswered prerequisites of blocking questions, in stable record order."""
    decisions = state.get('decisions', [])
    by_id = {row['id']: row for row in decisions}
    confirmed = {row['id'] for row in state.get('confirmed_requirements', [])}
    group_order = {}
    if current_discussion_report(state):
        dependency = state.get('discussion_report_dependency_id')
        if dependency is None:
            return []
        if not nonempty_text(dependency) or dependency not in by_id or by_id[dependency]['status'] != 'pending':
            raise ValueError('report dependency must be a pending decision')
        needed = [dependency]
    else:
        needed = [row['id'] for row in decisions
                  if row['status'] == 'pending' and row.get('blocks_plan') is not False]
        for group in state.get('decision_groups', []):
            earlier = [ident for ident in group['items'] if ident in needed]
            if earlier:
                needed = earlier
                group_order = {ident: index for index, ident in enumerate(earlier)}
                break
    visited, ready = set(), set()
    while needed:
        ident = needed.pop()
        if ident in visited:
            continue
        visited.add(ident)
        dependencies = by_id[ident].get('depends_on', [])
        if not isinstance(dependencies, list) or any(
                not isinstance(key, str) or (key not in by_id and key not in confirmed) for key in dependencies):
            raise ValueError('depends_on must reference existing discussion records: ' + ident)
        waiting = [key for key in dependencies if key in by_id and by_id[key]['status'] == 'pending']
        if waiting:
            needed.extend(waiting)
        else:
            ready.add(ident)
    rows = [row for row in decisions if row['id'] in ready]
    return sorted(rows, key=lambda row: group_order.get(row['id'], len(group_order))) if group_order else rows


def discussion_transition_waiting(s):
    source = s.get('discussion_closure_question_source')
    return (s.get('status') == 'wait_user' and
            isinstance(source, str) and bool(source.strip()) and s.get('wait_evidence') == source)


def discussion_transition_confirmed(s):
    question = s.get('discussion_closure_question_source')
    answer = s.get('discussion_closure_source')
    return (s.get('discussion_closed') is True and
            isinstance(question, str) and isinstance(answer, str) and
            bool(question.strip()) and bool(answer.strip()) and
            question.strip() != answer.strip())


def pending_plan_request_action(s):
    """Distinguish a delivered draft for this request from an older draft."""
    if not s['plan_requested'] or s['plan']['presented']:
        return None
    plan = s['plan']
    if not plan.get('draft_presented', False):
        return 'present_incomplete_plan'
    request = s['plan_request_source']
    if plan.get('draft_for_request') == request:
        return None
    if plan.get('draft_not_for_request') == request:
        return 'present_incomplete_plan'
    return 'verify_plan_request'


def missing_goal_presentation(s):
    goals = s.get('goals')
    return s['plan']['presented'] is True and (
        not isinstance(goals, dict) or goals.get('presented') is not True
    )


def route(s, *, historical_view=False):
    """Return the next required category based on supplied facts, not model prose."""
    errors = validate(s)
    if not historical_view:
        errors.extend(check_live_progress(s))
    frames = s.get('interruptions', []) if isinstance(s, dict) else []
    if isinstance(frames, list) and frames:
        frame_errors = validate_interruptions(s)
        if frame_errors:
            if s.get('status') == 'paused':
                return {'action': 'paused', 'reason': s.get('wait_reason'), 'errors': errors}
            return {'action': 'repair_state', 'errors': frame_errors}
        frame = frames[-1]
        if (s.get('status') == 'paused' and frame['status'] == 'continue' and
                (frame.get('allow_while_paused') is not True or 'wait_reason required' in errors)):
            return {'action': 'paused', 'reason': s.get('wait_reason'), 'errors': errors}
        result = {'interruption_id': frame['id']}
        if frame['status'] == 'continue':
            parent = frames[-2] if len(frames) > 1 else s
            result.update(action='handle_interruption', next_action=frame['next_action'],
                          resume_point=frame.get('resume_point', make_resume_point(parent)))
        elif unrelated_closed(frame) and not interruption_holds_main(s) and not return_consent_source(frame):
            point = frame['resume_point']
            if frame.get('return_answer') == 'no' and not interruption_delivery_source(frame):
                result.update(action='deliver_interruption_result', outcome=frame['status'],
                              result_evidence=frame['result_evidence'])
            elif frame.get('return_question_source') or frame.get('return_answer') == 'no':
                result.update(action='wait_interruption', status='wait_user',
                              reason='等待用户明确同意返回，保留原待答点')
            else:
                pending = point['next_action']
                destination = frames[-2]['request'] if len(frames) > 1 else '原任务'
                result.update(action='ask_return_to_main',
                              question=f'是否回到{destination}，继续「{pending}」？')
        elif frame['status'] in ('complete', 'cancelled'):
            result.update(action='reconcile_interruption', outcome=frame['status'],
                          result_evidence=frame['result_evidence'],
                          resume_to=frames[-2]['id'] if len(frames) > 1 else s.get('task_id'),
                          resume_point=frame['resume_point'])
            if interruption_delivery_source(frame):
                result['result_delivery_source'] = interruption_delivery_source(frame)
            if unrelated_closed(frame) and interruption_holds_main(s):
                result['hold_main'] = True
        else:
            result.update(action='wait_interruption', status=frame['status'], reason=frame['wait_reason'])
        original_errors = validate(dict(s, interruptions=[]))
        if original_errors:
            result['original_state_errors'] = original_errors
        return result
    if isinstance(s, dict) and s.get('status') == 'paused':
        return {'action': 'paused', 'reason': s.get('wait_reason'), 'errors': errors}
    plan_change = execution_plan_change(s)
    if plan_change:
        return plan_change
    if errors:
        return {'action': 'repair_state', 'errors': errors}
    if current_discussion_report(s) and s.get('discussion_report_delivery_source'):
        return {'action': 'repair_state', 'discussion_report_ref': discussion_report_ref(s),
                'errors': ['bind the verified delivery to this report or clear the unverified delivery source']}
    status = s['status']
    independent = s.get('independent_action')
    if (status == 'blocked' and isinstance(independent, str) and independent.strip() and
            independent_action_allowed(s)):
        return {'action': 'continue_local', 'next_action': independent, 'blocked_reason': s['wait_reason']}
    if (status == 'blocked' and s['phase'] in ('planning', 'goals') and
            missing_goal_presentation(s) and
            s.get('local_only') is not True):
        return {'action': 'continue_local', 'plan_supplement': True,
                'next_action': '必须先核对计划确认、待决事项及当前展示范围，再按结果行动。允许时一起展示计划和目标，否则必须处理缺口或等待。',
                'blocked_reason': s['wait_reason']}
    if status in ('wait_user', 'wait_tool'):
        for operation in s.get('operations', []):
            if (isinstance(operation, dict) and operation.get('blocks_next') is True and
                    operation.get('status') == 'failed'):
                return {'action': 'handle_operation_failure',
                        'reference': operation.get('reference')}
    if status == 'complete' and s.get('goal_tracking_mode') == 'host':
        completion = s.get('host_goal_completion') or 'pending'
        if host_completion_excluded(s):
            completion = 'unavailable'
        if completion == 'pending' and (execution_restricted(s) or s.get('local_only')):
            return {'action': 'complete', 'business_status': 'complete',
                    'host_goal_completion': 'pending', 'reason': 'current scope blocks Goal writes'}
        return {'action': 'sync_host_goal' if completion == 'pending' else 'complete',
                'business_status': 'complete', 'host_goal_completion': completion,
                'reason': s.get('host_goal_unavailable_source') if completion == 'unavailable' else None}
    if status != 'continue':
        result = {'action': status, 'reason': s.get('wait_reason')}
        if status in ('wait_user', 'wait_tool'):
            gates = s.get('gates', {})
            needs_execution_gates = (s['phase'] == 'execution' or
                                     (s['phase'] in ('verification', 'review') and s.get('execution_occurred') is not False))
            if (s.get('independent_action') and
                    (not needs_execution_gates or
                     (gates.get('execution') and gates.get('subagents'))) and
                    independent_action_allowed(s)):
                result['independent_action'] = s['independent_action']
            checks = [op.get('reference') for op in s.get('operations', []) if isinstance(op, dict) and op.get('status') in ('running', 'unknown') and op.get('independent_of_wait') is True]
            if checks:
                result['independent_checks'] = checks
        return result
    checking_operation = any(
        isinstance(operation, dict) and operation.get('blocks_next') is True and
        operation.get('status') in ('unknown', 'running')
        for operation in s.get('operations', [])
    )
    for operation in s.get('operations', []):
        if not isinstance(operation, dict) or operation.get('blocks_next') is not True:
            continue
        if operation.get('status') in ('unknown', 'running'):
            return {'action': 'check_operation', 'reference': operation.get('reference')}
        if operation.get('status') == 'failed':
            return {'action': 'handle_operation_failure', 'reference': operation.get('reference')}
    if (s.get('delivery_pending') is True and s.get('execution_begun') is True
            and s['phase'] in ('execution', 'verification', 'review') and not s.get('local_only')
            and not accepting_superseded(s)):
        return {'action': 'verify_delivery'}
    if accepting_superseded(s):
        if s.get('local_only') and s.get('local_done'):
            return {'action': 'local_complete' if s.get('coverage_checked') else 'check_coverage'}
        return {'action': 'continue_local' if s.get('local_only') else 'continue_current_phase',
                'next_action': '必须将只读核对限定在本轮范围内的既有证据。开始新业务动作前必须另行满足有效的执行入口条件。'}
    if (s['phase'] == 'execution' and s.get('status') == 'continue' and
            not checking_operation and s.get('execution_begun') is not True):
        return {'action': 'begin_execution', 'next_action': '必须取得执行入口回执后再继续'}
    if (s['phase'] == 'execution' and s.get('status') == 'continue' and
            not s.get('local_only')):
        steps = s.get('plan', {}).get('steps', [])
        if isinstance(steps, list):
            current = next((step for step in steps if isinstance(step, dict) and step.get('status') == 'in_progress'), None)
            if current is not None:
                return {'action': 'continue_step', 'step_id': current.get('id'),
                        'next_action': current.get('action')}
            blocked = next((step for step in steps if isinstance(step, dict) and step.get('status') == 'blocked'), None)
            if blocked is not None:
                return {'action': 'step_blocked', 'step_id': blocked.get('id'),
                        'reason': blocked.get('reason')}
            pending = next((step for step in steps if isinstance(step, dict) and step.get('status') == 'pending'), None)
            if pending is not None:
                return {'action': 'start_step', 'step_id': pending.get('id'),
                        'next_action': pending.get('action')}
            if (not s.get('local_only') and steps and
                    all(isinstance(step, dict) and step.get('status') == 'done' for step in steps)):
                return {'action': 'steps_complete', 'next_action': '必须进入验证与审查'}
    if s.get('local_only') and s['phase'] in ('execution', 'verification', 'review'):
        if s.get('local_done'):
            return {'action': 'local_complete' if s.get('coverage_checked') else 'check_coverage'}
        steps = s.get('plan', {}).get('steps', [])
        if (steps and all(isinstance(step, dict) and step.get('status') == 'done' for step in steps)):
            return {'action': 'steps_complete', 'next_action': '必须进入验证与审查'}
        if execution_restricted(s):
            return {'action': 'continue_local', 'next_action': '仅核对本轮明确授权的既有证据，不得推进业务步骤。'}
        return {'action': 'continue_local', 'next_action': s['next_action']}
    if s['phase'] in ('discussion', 'planning', 'goals'):
        discussion = s['phase'] == 'discussion'
        reporting = discussion and nonempty_text(s.get('discussion_report_source'))
        if current_discussion_report(s):
            if nonempty_text(s.get('discussion_report_result')):
                return {'action': 'discussion_report', 'next_action': s['next_action'],
                        'discussion_report_ref': discussion_report_ref(s)}
            if independent_action_allowed(s):
                return {'action': 'continue_local', 'next_action': s['independent_action']}
            dependency_id = s.get('discussion_report_dependency_id')
            if dependency_id is None:
                return {'action': 'continue_analysis', 'next_action': s['next_action']}
            try:
                dependency = next(iter(ready_discussion_questions(s)), None)
            except ValueError as exc:
                return {'action': 'repair_state', 'errors': [str(exc)]}
            if dependency is None:
                return {'action': 'repair_state', 'errors': ['report dependency has no ready pending decision']}
            return {'action': 'resolve_pending', 'next_action': dependency.get('question') or dependency['subject'],
                    'decision_id': dependency['id']}
        if not discussion and not s['coverage_checked']:
            action = pending_plan_request_action(s)
            if action:
                return {'action': action}
            return {'action': 'check_coverage'}
        if any(i.get('status') == 'pending' and i.get('blocks_plan', True) is not False for i in s['decisions']):
            action = None if reporting else pending_plan_request_action(s)
            if action:
                return {'action': action}
            if s.get('decision_groups'):
                try:
                    questions = ready_discussion_questions(s)
                except ValueError as exc:
                    return {'action': 'repair_state', 'errors': [str(exc)]}
                if not questions:
                    return {'action': 'repair_state', 'errors': ['no ready question in the current decision group']}
                row = questions[0]
                return {'action': 'resolve_pending', 'next_action': row.get('question') or row['subject'],
                        'decision_id': row['id']}
            return {'action': 'resolve_pending', 'next_action': s['next_action']}
        if reporting:
            return {'action': 'continue_current_phase', 'next_action': s['next_action']}
        if s['coverage_checked'] and missing_goal_presentation(s):
            return {'action': 'present_plan'}
        new_closure = discussion and not discussion_transition_confirmed(s) and s.get('plan_required', True)
        stale_review = isinstance(s.get('discussion_coverage'), dict) and not has_discussion_coverage(s)
        if (not s['coverage_checked'] or (new_closure and not historical_view and not has_discussion_coverage(s))
                or (stale_review and not historical_view and not s['plan']['presented'])):
            action = pending_plan_request_action(s)
            if action:
                return {'action': action}
            return {'action': 'check_coverage', 'coverage_scope_ref': discussion_scope(s)}
        if s.get('plan_required', True) and (s['phase'] == 'discussion' or not s['plan']['presented']):
            return {'action': ('present_plan' if discussion_transition_confirmed(s)
                               else 'request_plan_transition')}
    if s['phase'] == 'analysis':
        mode = analysis_mode(s)
        return {'action': 'continue_analysis', 'analysis_mode': mode,
                'next_action': ANALYSIS_ACTIONS[mode]}
    result = {'action': 'continue_current_phase', 'next_action': s['next_action']}
    missing = pending_authorizations(s)
    if missing is not None:
        result['authorization_missing'] = list(missing)
        result['authorization_options'] = authorization_options(s, missing)
    return result


def recover_receipt(state, recovery):
    """Reindex a documented earlier start without advancing any step or authorizing a change."""
    if (not isinstance(state, dict) or state.get('execution_begun') is not True
            or state.get('phase') not in ('execution', 'verification', 'review')
            or not isinstance(recovery, dict) or not nonempty_text(recovery.get('begin_source'))
            or recovery.get('task_id') != state.get('task_id')
            or recovery.get('grant_and_progress_verified') is not True):
        return {'ok': False, 'errors': ['recover the original start, authorization and progress from records']}
    receipt = state.get('execution_receipt')
    if isinstance(receipt, dict):
        # Index a documented restriction from a pre-index grant. No other grant field may change.
        original = execution_receipt(state)
        modes = original['execution_scope'].get('subagent_policy', {})
        if (not nonempty_text(recovery.get('original_option_source'))
                or not nonempty_text(recovery.get('selection_source'))
                or recovery['selection_source'] != original['gates'].get('subagents')
                or not ('review_conditions' in modes or 'code_only_source' in modes)):
            return {'ok': False, 'errors': ['recover the original restricted review option and selection']}
        for name in ('review_conditions', 'code_only_source', 'restriction'):
            modes.pop(name, None)
        if original != receipt:
            return {'ok': False, 'errors': ['cannot change the existing execution grant during recovery']}
        state = dict(state, review_scope_recovery=deepcopy(recovery))
    elif not nonempty_text(receipt):
        return {'ok': False, 'errors': ['missing original start receipt']}
    restored = dict(state, execution_receipt=execution_receipt(state))
    errors = validate(restored) + check_live_progress(restored)
    if not errors:
        errors.extend(validate_authorization_evidence(restored))
    if errors:
        return {'ok': False, 'errors': errors}
    return {'ok': True, 'state': restored, 'begin_source': recovery['begin_source']}


def begin_execution(s, previous=None):
    """Return the one-time execution receipt only after the full entry gate passes."""
    if not isinstance(s, dict):
        return {'ok': False, 'errors': ['checkpoint must be an object']}
    errors = validate(s) + check_live_progress(s)
    scope = s.get('execution_scope')
    if isinstance(scope, dict) and 'subagent_policy' not in scope:
        errors.append('begin requires execution_scope.subagent_policy')
    required_review = (s.get('independent_review_required_source') or
                       (previous.get('independent_review_required_source')
                        if isinstance(previous, dict) else None))
    if required_review and (not isinstance(scope, dict) or
                            scope.get('independent_review_required_source') != required_review):
        errors.append('begin must carry the applicable independent review requirement into execution_scope')
    if previous is None:
        errors.append('previous state required for execution begin')
    if previous is not None:
        errors.extend(validate_transition(previous, s))
    if s.get('phase') != 'execution':
        errors.append('begin requires phase execution')
    if s.get('status') != 'continue':
        errors.append('begin requires status continue')
    if s.get('execution_begun') is True:
        errors.append('execution already begun; reuse the existing receipt or start a new task')
    if execution_restricted(s):
        errors.append('begin is blocked by the current scope limit')
    renewing = isinstance(previous, dict) and previous.get('execution_begun') is True
    if renewing:
        renewing = (
            previous.get('phase') in ('execution', 'verification', 'review') and
            previous.get('status') != 'complete' and not validate_previous(previous) and
            previous.get('execution_receipt') == execution_receipt(previous) and
            has_new_source(s.get('execution_reset_source'), None)
        )
        if not renewing:
            errors.append('renewed begin requires a valid previous execution and reset source')
        else:
            errors.extend(validate_execution_confirmation(previous, s, renewing=True))
    elif isinstance(previous, dict):
        errors.extend('invalid previous state: ' + error for error in validate_previous(previous))
        errors.extend(validate_execution_confirmation(previous, s, renewing=False))
    if (isinstance(previous, dict) and 'native_goal_request_source' in previous
            and not nonempty_text(s.get('native_goal_request_source'))):
        errors.append('preserve the actual native Goal request across execution handoff')
    if (isinstance(previous, dict) and not renewing
            and s.get('host_goal_verification') == 'receipt_only'):
        start = s.get('goal_plan_start')
        earlier = previous.get('goal_plan_start', previous.get('tracking_receipt'))
        if (isinstance(start, dict) and isinstance(earlier, dict)
                and type(start.get('index')) is int and type(earlier.get('index')) is int
                and (earlier['index'] < start['index'] or (
                    earlier['index'] == start['index'] and earlier.get('source') != start.get('source')))):
            errors.append('receipt_only cannot replace a recorded earlier first Plan sync')
    unchanged_fallback = (
        renewing
        and previous.get('goal_tracking_mode') == s.get('goal_tracking_mode')
        and previous.get('goal_tracking_source') == s.get('goal_tracking_source')
        and previous['execution_receipt']['goals']['local_goal_id'] == execution_receipt(s)['goals']['local_goal_id']
        and previous.get('goal_tracking_fallback_evidence') == s.get('goal_tracking_fallback_evidence')
        and previous.get('native_goal_request_source') == s.get('native_goal_request_source')
        and previous.get('goal_fallback_receipt') == s.get('goal_fallback_receipt')
    )
    if s.get('goal_tracking_mode') in GOAL_TRACKING_FALLBACK_MODES and not unchanged_fallback:
        if 'goal_fallback_receipt' not in s:
            errors.append('new local Goal tracking requires a goal-fallback-check receipt')
        else:
            errors.extend(native_route_errors(s))
    if isinstance(s.get('gates'), dict):
        errors.extend(validate_authorization_evidence(s))
    plan = s.get('plan')
    steps = plan.get('steps', []) if isinstance(plan, dict) else []
    if not isinstance(steps, list):
        steps = []
    progressed = [step for step in steps if isinstance(step, dict) and
                  step.get('status') in ('done', 'in_progress')]
    if progressed:
        if not renewing:
            errors.append('begin with progressed steps requires a valid previous execution and reset source')
        else:
            old_steps = {step['id']: step for step in previous['plan']['steps']}
            for step in progressed:
                old = old_steps.get(step.get('id'), {})
                if (old.get('meaning_revision') != step.get('meaning_revision') or
                        old.get('action') != step.get('action') or
                        old.get('status') != step.get('status') or
                        old.get('evidence') != step.get('evidence')):
                    errors.append('renewed begin must preserve evidenced progress: ' + str(step.get('id')))
    if not errors:
        routed = route(s)
        if routed.get('action') != 'begin_execution':
            errors.append('begin blocked by next action: ' + str(routed.get('action')))
    if errors:
        return {'ok': False, 'action': 'repair_state', 'errors': errors}
    return {
        'ok': True,
        'action': 'begin_execution',
        'execution_receipt': execution_receipt(s, bind_plan=True),
        'step_ids': [
            step.get('id') for step in s.get('plan', {}).get('steps', [])
            if isinstance(step, dict)
        ],
        'scope': 'structure_only',
    }


def validate_execution_confirmation(previous, current, *, renewing):
    """Require the already displayed content followed by a separate user decision."""
    if not renewing and (previous.get('phase') not in ('planning', 'goals') or
            any(not isinstance(previous.get(key), dict) or
                previous[key].get('presented') is not True for key in ('plan', 'goals'))):
        return ['first begin requires a previous state with plan and goals already presented']
    old = execution_authorization_payload(previous)
    new = execution_authorization_payload(current)
    # A local tracking ID can first be assigned after the user authorizes execution.
    del old['goals']['local_goal_id']
    del new['goals']['local_goal_id']
    errors = []
    changed_content = [key for key in ('plan', 'goals') if old[key] != new[key]]
    previous_plan = previous.get('plan') if isinstance(previous.get('plan'), dict) else {}
    current_plan = current.get('plan') if isinstance(current.get('plan'), dict) else {}
    if (plan_actions(previous_plan) != plan_actions(current_plan)
            or any(previous_plan.get(key) != current_plan.get(key) for key in ('acceptance_checks', 'delivery_step_id'))):
        if 'plan' not in changed_content:
            changed_content.append('plan')
    if not renewing and changed_content:
        errors.append('first begin requires the same plan and goals as previously presented')
    if renewing:
        for key in changed_content:
            if not fresh_message(new[key]['evidence'], old[key]['evidence']):
                errors.append('renewed begin requires new presentation evidence for changed ' + key)
        changed_scope = old['execution_scope']['allowed_paths'] != new['execution_scope']['allowed_paths']
        if not changed_scope and not changed_content:
            return errors
        if changed_scope and 'plan' not in changed_content:
            errors.append('renewed begin requires new plan presentation for changed execution scope')
    old_gates = old['gates'] if isinstance(old['gates'], dict) else {}
    new_gates = new['gates'] if isinstance(new['gates'], dict) else {}
    earlier_sources = [*old_gates.values(), previous.get('plan_request_source'),
                       previous.get('discussion_closure_source'), old['execution_scope'].get('source')]
    earlier_sources.extend(snapshot[key][field] for snapshot in (old, new)
                           for key in ('plan', 'goals') for field in ('evidence', 'presentation_id'))
    if any(not fresh_message(new_gates.get('execution'), source)
           for source in earlier_sources):
        errors.append('begin requires a new user execution confirmation after presentation')
    return errors


def validate_authorization_evidence(state):
    gates = state['gates']
    evidence = state.get('authorization_evidence')
    scope = state.get('execution_scope')
    policy = scope.get('subagent_policy') if isinstance(scope, dict) else {}
    review = policy.get('review') if isinstance(policy, dict) else None
    if evidence is None:
        evidence = {}
    if not isinstance(evidence, dict) or evidence.keys() - set(AUTHORIZATION_GATES):
        return ['begin requires authorization_evidence for execution and independent review']
    errors = []
    for gate in AUTHORIZATION_GATES:
        entry = evidence.get(gate)
        shared = gate == 'subagents' and gates.get('execution') == gates.get('subagents')
        if (not isinstance(entry, dict) or not (set(entry) == {'source', 'answer', 'decision'}
                or shared and set(entry) == {'source', 'decision'})
                or any(not isinstance(value, str) or not value.strip() for value in entry.values())
                or entry['source'] != gates.get(gate)):
            errors.append(gate + ' requires the actual user answer and its assessed decision bound to the gate source')
            continue
        allowed = ('start',) if gate == 'execution' else (review, 'delegated')
        if entry['decision'] not in allowed:
            errors.append(gate + ' assessment does not authorize the recorded action')
    return errors


def review_matches_draft(reply, review):
    return (nonempty_text(reply) and isinstance(review, dict)
            and review.get('actual_reply_reviewed') is True)


def validate_acceptance_final(state, reply, payload):
    """Check final acceptance by phase, including historical plans using the original evidence map."""
    phase = state.get('phase')
    if phase not in ('execution', 'verification', 'review'):
        return [], None
    if phase == 'execution' and state.get('status') == 'complete':
        return ['send the acceptance report from verification or review'], 'not_passed'
    review = payload.get('semantic_review')
    stage_only = (phase == 'execution' or state.get('status') not in ('continue', 'complete')
                  or state.get('completion_basis') == 'user_requested')
    checks = ('claims_match_scope', 'no_acceptance_claim') if stage_only else (
        'actual_evidence_checked', 'claims_match_scope')
    errors = validate_semantic_review(review, 'acceptance', extra_checks=checks)
    if not review_matches_draft(reply, review):
        errors.append('acceptance review must cover the actual report')
    if stage_only:
        if state.get('completion_basis') == 'user_requested' and state.get('status') != 'complete':
            errors.append('early close requires its actual completion report')
        return errors, 'not_passed'
    goals = state.get('goals')
    if not isinstance(goals, dict) or goals.get('presented') is not True:
        return errors + ['acceptance requires the presented goals'], 'not_passed'
    errors.extend(validate_goal_scope(goals, require_completion_evidence=True, product=state.get('current_product')))
    if not errors:
        errors.extend(scoped_acceptance_errors(state, goals))
        sources = {ident: sorted({row['source'] for row in rows})
                   for ident, rows in goals['evidence_map'].items()}
        if review.get('product') != state.get('current_product') or review.get('evidence_sources') != sources:
            errors.append('acceptance review must cite the current product and checked evidence sources')
    if any(op.get('blocks_completion', True) is not False and op.get('status') in ('unknown', 'running', 'failed')
           for op in operations_by_id(state).values()):
        errors.append('unresolved operation prevents acceptance')
    if any(row.get('status') == 'pending' and row.get('blocks_completion', True) is not False
           for row in state.get('decisions', [])):
        errors.append('pending decision prevents acceptance')
    errors.extend(completion_review_errors(state))
    if state.get('execution_occurred') or state.get('plan_required', True):
        plan = state['plan']
        delivery_step = payload.get('delivery_step_id')
        require_steps = True
        if delivery_step is not None:
            steps = plan.get('steps', [])
            if (delivery_step != plan.get('delivery_step_id') or not steps
                    or steps[-1]['id'] != delivery_step or steps[-1]['status'] != 'in_progress'):
                errors.append('only the in-progress final delivery step may await actual sending')
            else:
                plan = dict(plan, steps=steps[:-1])
                plan.pop('delivery_step_id')
                require_steps = False
        errors.extend(validate_plan_steps(plan, require_steps=require_steps, require_complete=True))
    return errors, 'not_passed' if errors else 'passed'


def discussion_reviewer_errors(state, review):
    reviewer = state.get('discussion_reviewer')
    if not isinstance(reviewer, dict) or not isinstance(review, dict):
        return []
    if review.get('reviewed_context') != discussion_review_context(state):
        return ['discussion reviewer must address the current state and next action']
    if review.get('reviewer') == 'independent':
        if (review.get('agent_id') != reviewer.get('agent_id')
                or review.get('authorization_source') != reviewer.get('authorization_source')):
            return ['discussion review must identify the assigned agent and its authorization']
    elif not nonempty_text(review.get('fallback_evidence')):
        return ['document why the assigned discussion reviewer could not review this action']
    return []


def validate_plan_final(state, reply, payload, routed):
    explicit = payload.get('formal_plan') is True or 'plan_coverage' in payload
    phase = state.get('phase') if isinstance(state, dict) else None
    if phase not in ('planning', 'goals'):
        return ['formal plan draft requires planning or goals phase'] if explicit else []

    action = routed['action']
    supplement = routed.get('plan_supplement') is True
    if action != 'present_plan' and not supplement and not explicit:
        if action == 'wait_user' and pending_authorizations(state):
            return ['check authorization options before sending with status continue, then register the actual wait']
        options = routed.get('authorization_options', [])
        if not options:
            return []
        review = payload.get('semantic_review')
        if not review_matches_draft(reply, review):
            return ['authorization options review must bind the complete reply']
        if review.get('authorization_options') != options:
            return ['authorization options review must cover the actual missing gates']
        scope = state.get('execution_scope') or {}
        required = (state.get('independent_review_required_source') or
                    scope.get('independent_review_required_source'))
        checks = ('options_match_text', 'authorization_boundary_preserved')
        if 'subagents' in routed['authorization_missing'] and required:
            checks += ('required_review_completion_limit',)
        return validate_semantic_review(review, 'authorization_options', extra_checks=checks)
    revision = (action == 'continue_current_phase' and state['plan']['presented'] is True and
                not missing_goal_presentation(state))
    if not (action == 'present_plan' or supplement or revision):
        return ['formal plan draft conflicts with next action: ' + action]
    if supplement and (not discussion_ready(state) or any(
            op.get('blocks_next') is True and op['status'] in ('running', 'unknown', 'failed')
            for op in state.get('operations', []))):
        return ['formal plan supplement has pending decisions, unchecked coverage, or a blocking operation']
    requirements = payload.get('plan_coverage')
    review = payload.get('semantic_review')
    errors = validate_plan_coverage(requirements, state)
    if action == 'present_plan' and not state['plan']['presented']:
        errors.extend(discussion_reviewer_errors(state, review))
    if not review_matches_draft(reply, review):
        return errors + ['formal plan review must bind the complete reply']
    return errors + validate_semantic_review(
        review, 'formal_plan', extra_checks=('coverage_complete', 'conditions_and_results_match', 'no_scope_drift'))


def validate_plan_coverage(requirements, state):
    if not isinstance(requirements, list) or not requirements:
        return ['formal plan requires a nonempty plan_coverage list']
    steps, goals, sources = set(), set(), set()
    for index, row in enumerate(requirements):
        if (not isinstance(row, dict) or not all(nonempty_text(row.get(k)) for k in ('source', 'trigger', 'expected'))
                or not valid_ids(row.get('step_ids')) or not valid_ids(row.get('goal_ids'))
                or not valid_ids(row.get('requirement_ids'))):
            return [f'plan_coverage[{index}] requires source, trigger, expected and linked requirement_ids, step_ids, goal_ids']
        steps.update(row['step_ids'])
        goals.update(row['goal_ids'])
        sources.update(row['requirement_ids'])
    errors = []
    for key, field, linked in (('plan', 'steps', steps), ('goals', 'included', goals)):
        obj = state.get(key)
        rows = obj.get(field) if isinstance(obj, dict) else None
        if not isinstance(rows, list) or not rows:
            errors.append('formal plan requires proposed ' + key + '.' + field)
        elif linked != {r['id'] for r in rows if isinstance(r, dict) and nonempty_text(r.get('id'))}:
            errors.append('plan_coverage must match ' + key + '.' + field)
    for item in state.get('confirmed_requirements') or []:
        if isinstance(item, dict) and nonempty_text(item.get('id')) and item['id'] not in sources:
            errors.append('plan_coverage missing requirement ' + item['id'])
    return errors


def has_file_reference(reference):
    path, line, quote = (reference.get(key) for key in ('path', 'line', 'quote'))
    if not (isinstance(path, str) and Path(path).is_absolute() and type(line) is int and line > 0
            and isinstance(quote, str) and quote.strip() and len(quote.splitlines()) == 1):
        return False
    try:
        source_path = Path(path)
        if source_path.is_file():
            with source_path.open(encoding='utf-8') as source:
                for number, _ in enumerate(source, 1):
                    if number == line:
                        return True
    except (OSError, UnicodeError, ValueError):
        pass
    return False


def question_basis_errors(basis):
    required = ('behavior_scope', 'source', 'requirement_source', 'remaining_choice')
    if not isinstance(basis, dict) or any(
            not isinstance(basis.get(key), str) or not basis[key].strip() for key in required):
        return ['discussion decision requires question_basis with behavior_scope, source, requirement_source, and remaining_choice']
    observed = basis.get('observed_behavior')
    if (not isinstance(observed, dict) or not nonempty_text(observed.get('scope'))
            or ('scope_id' in basis or 'scope_id' in observed)
            and (not nonempty_text(basis.get('scope_id')) or observed.get('scope_id') != basis['scope_id'])):
        return ['question_basis observation must identify the same entry, action, and state']
    trigger = basis.get('decision_trigger')
    if (not isinstance(trigger, dict) or trigger.get('kind') not in
            ('unresolved_requirement', 'conflicting_sources', 'requested_change')
            or not isinstance(trigger.get('source'), str) or not trigger['source'].strip()):
        return ['question_basis requires a decision_trigger supported by unresolved requirement, conflicting sources, or requested change']
    if trigger['kind'] == 'conflicting_sources':
        references = trigger.get('conflict_sources')
        if (not isinstance(references, list) or len(references) != 2
                or any(not nonempty_text(source) for source in references)
                or references[0].strip() == references[1].strip()):
            return ['question_basis conflict requires two distinct directly applicable source references']
    if 'evidence' in observed:
        evidence = observed['evidence']
        if (not isinstance(evidence, dict) or evidence.get('kind') not in ('tool', 'user_record')
                or not nonempty_text(evidence.get('source')) or not nonempty_text(observed.get('result'))
                or 'implementation' in observed):
            return ['question_basis observed evidence requires an actual tool or user record and its result']
        return []
    implementation = observed.get('implementation')
    if not isinstance(implementation, dict):
        return ['question_basis requires a direct implementation reference or reason it is unavailable or inapplicable']
    if set(implementation) == {'unavailable_reason'}:
        reason = implementation['unavailable_reason']
        if 'result' not in observed or observed['result'] is not None:
            return ['question_basis unavailable implementation requires result:null; cite the implementation for any observed result and ask only about the remaining independent choice']
        return [] if isinstance(reason, str) and reason.strip() else ['question_basis implementation reason is empty']
    if not isinstance(observed.get('result'), str) or not observed['result'].strip():
        return ['question_basis observation requires an actual result']
    implementation_kind = implementation.get('kind')
    if implementation_kind not in ('implemented', 'incomplete', 'reference'):
        return ['question_basis implementation kind must be implemented, incomplete, or reference']
    if trigger['kind'] == 'unresolved_requirement':
        if implementation_kind == 'implemented' and not nonempty_text(trigger.get('open_choice_source')):
            return ['question_basis current implementation does not establish a new choice; carry the observed result forward and ask the next unresolved item unless a source conflicts on the same behavior or explicitly requests changing it']
        if implementation_kind == 'incomplete':
            if not nonempty_text(observed.get('gap')):
                return ['question_basis incomplete implementation requires the agreed result missing from this same entry and state']
            reference = observed.get('gap_requirement')
            if not isinstance(reference, dict):
                return ['question_basis incomplete implementation requires a direct quote of the same-entry requirement not met']
            if set(reference) == {'user_quote'}:
                grounded = isinstance(reference['user_quote'], str) and bool(reference['user_quote'].strip())
            else:
                implementation_path = implementation.get('path')
                grounded = (has_file_reference(reference)
                            and (reference['line'] != implementation.get('line')
                                 or not isinstance(implementation_path, str)
                                 or Path(reference['path']).resolve() != Path(implementation_path).resolve()))
            if not grounded:
                return ['question_basis incomplete implementation requires a direct quote of the same-entry requirement not met']
    return [] if has_file_reference(implementation) else [
        'question_basis implementation requires an existing file and line']


def validate_semantic_review(review, kind, decision_id=None, extra_checks=()):
    """Validate the semantic review contract; the review itself stays human/model-owned."""
    if not isinstance(review, dict):
        return ['discussion semantic review required']
    errors = []
    if review.get('reviewer') not in SEMANTIC_REVIEWERS:
        errors.append('discussion semantic review reviewer must be main or independent')
    elif review.get('reviewer') == 'independent':
        for key in ('review_id', 'authorization_source'):
            value = review.get(key)
            if not isinstance(value, str) or not value.strip():
                errors.append('discussion semantic review independent ' + key + ' required')
    if review.get('status') != 'pass':
        errors.append('discussion semantic review did not pass')
    source = review.get('source')
    if not isinstance(source, str) or not source.strip():
        errors.append('discussion semantic review requires source')
    if review.get('target') != kind:
        errors.append('discussion semantic review target must match handoff kind')
    if kind == 'decision' and review.get('decision_id') != decision_id:
        errors.append('discussion semantic review decision_id must match handoff')
    if kind == 'decision':
        errors.extend(question_basis_errors(review.get('question_basis')))
    checks = review.get('checks')
    if not isinstance(checks, dict):
        errors.append('discussion semantic review checks must be an object')
        return errors
    required = {
        'decision': DECISION_REVIEW_CHECKS,
        'plan_transition': TRANSITION_REVIEW_CHECKS,
        'waived': WAIVER_REVIEW_CHECKS,
        'tool_wait': TOOL_WAIT_REVIEW_CHECKS,
        'discussion_report': ('result_delivered', 'stage_limit_preserved', 'no_available_work', 'no_user_question'),
    }.get(kind, ())
    for name in dict.fromkeys((*required, *extra_checks)):
        if checks.get(name) is not True:
            errors.append('discussion semantic review check failed: ' + name)
    return errors


def validate_choice_basis(basis, decisions):
    resolved = {item['id'] for item in decisions
                if isinstance(item, dict) and isinstance(item.get('id'), str)
                and item.get('status') in ('decided', 'delegated', 'excluded') and item.get('source')}
    if not resolved and isinstance(basis, dict) and set(basis) == {'no_material_choice_reason'}:
        reason = basis['no_material_choice_reason']
        if isinstance(reason, str) and reason.strip():
            return []
    if not isinstance(basis, list) or not basis:
        return ['plan transition requires choice_basis for material choices or a reason none exist']
    cited = set()
    for item in basis:
        if not isinstance(item, dict) or not isinstance(item.get('choice'), str) or not item['choice'].strip():
            return ['choice_basis requires a specific choice']
        ident = item.get('decision_id')
        if not isinstance(ident, str) or ident not in resolved or ident in cited:
            return ['choice_basis requires a resolved decision with a source']
        cited.add(ident)
    if cited != resolved:
        return ['choice_basis must cover all resolved decisions']
    return []


def mermaid_text(value):
    return ''.join(char if char.isalnum() or char == ' ' else f'#{ord(char)};' for char in value)


def closure_overview(rows, decisions, history=()):
    """Render the discussion path, its resolved questions, and the requirement table."""
    graph = ['讨论图', '```mermaid', 'flowchart TD',
             'goal["目标确认"] --> discuss["讨论取舍"]']
    table = ['要求表', '| 你确认的要求 | 当前做法或待决问题 | 怎么验 | 状态 |',
             '| --- | --- | --- | --- |']
    statuses = {'confirmed': '已确认', 'decided': '已决定', 'delegated': '已落实委托', 'excluded': '已排除'}
    nodes = {row['id']: f'q{i}' for i, row in enumerate(decisions, 1) if 'id' in row}
    parent = 'discuss'
    for index, decision in enumerate(decisions, 1):
        subject = mermaid_text(decision['subject'])
        graph.append(f'{parent} --> q{index}["{subject}（{statuses[decision["status"]]}）"]')
        parent = f'q{index}'
    graph.extend([f'{parent} --> review["逐项核对"]',
                  'review --> wait["等待收口（当前位置：等待用户同意）"]',
                  'wait -->|用户同意后| plan["计划目标"]'])
    for index, entry in enumerate(history, 1):
        origin = nodes.get(entry['origin'], entry['origin'])
        label = mermaid_text(entry['request'])
        if entry['relation'] == 'unrelated':
            label += '（无意义分支（与当前目标无关））'
            graph.append(f'b{index}["{label}"]')
        else:
            graph.append(f'{origin} -.-> b{index}["{label}"]')
            target = nodes.get(entry['target'], entry['target'])
            graph.append(f'b{index} -->|"{mermaid_text(entry["impact"])}"| {target}')
    graph.append('```')
    for _, label, action, check, status, _ in rows:
        cells = [label, action, check, statuses[status]]
        table.append('| ' + ' | '.join(cell.replace('|', r'\|') for cell in cells) + ' |')
    return graph + table


def validate_closure_reply(reply, handoff, state, recorded_graph=None, *, verified_sources=None,
                           recorded_table=None):
    """Check the records and overview structure supporting the semantic review."""
    review = handoff.get('semantic_review')
    if not isinstance(review, dict):
        return ['closure requires a semantic review']
    decisions = state.get('decisions', [])
    requirements = state.get('confirmed_requirements', [])
    if not isinstance(requirements, list) or not all(isinstance(row, dict) for row in requirements):
        return ['confirmed_requirements must be a list of records']
    resolved = [row for row in decisions if isinstance(row, dict)
                and row.get('status') in ('decided', 'delegated', 'excluded')]
    items = [(row, 'confirmed') for row in requirements] + [(row, row['status']) for row in resolved]
    plan = state.get('plan')
    plan_presented = isinstance(plan, dict) and plan.get('presented') is True
    overview = bool(handoff.get('overview_request_source')) or contains_internal_overview(reply, recorded_graph)
    strict = review.get('reviewer') == 'main' or overview or bool(requirements and not resolved)
    if not items and (strict or not plan_presented):
        return ['first closure requires sourced confirmed requirements or resolved decisions']

    rows = []
    identifiers = set()
    for item, status in items:
        ident = item.get('id')
        value = item.get('value') or item.get('subject')
        action, check = item.get('implementation'), item.get('verification')
        if not all(isinstance(part, str) and part.strip() and len(part.splitlines()) == 1
                   for part in (ident, value, action, check)):
            return ['closure requires an id, requirement, implementation and verification on each record']
        if ident in identifiers:
            return ['closure record ids must be unique']
        identifiers.add(ident)
        # Only the file-backed renderer supplies this map, after resolving and
        # checking immutable source references. CLI JSON cannot enable this path.
        bound = verified_sources.get(ident) if verified_sources is not None else None
        if verified_sources is not None and (
                not isinstance(bound, dict) or bound.get('source') != item.get('source')):
            return ['generated record requires verified original sources for every item']
        if status == 'confirmed':
            constraint = item.get('constraint_source')
            if bound is not None and bound.get('constraint_source') != constraint:
                return ['generated requirement requires its verified original constraint']
            if not all(isinstance(part, str) and part.strip() for part in (item.get('source'), constraint)):
                return ['confirmed requirement needs its original source and implementation constraint']
        dependencies = item.get('depends_on', [])
        if overview and (not re.fullmatch(r'[\w.-]+', ident) or not isinstance(dependencies, list)
                         or not all(isinstance(key, str) and key != ident for key in dependencies)):
            return ['overview needs stable ids and a list of prerequisite record ids']
        label = value
        if 'business_context' in item:
            context = item['business_context']
            if not isinstance(context, str) or not context.strip() or len(context.splitlines()) != 1:
                return ['business_context requires one distinguishing context line']
            label = f'{value}（{context}）'
        rows.append((ident, label, action, check, status, dependencies))

    if overview:
        body = [line.strip() for line in reply.splitlines() if line.strip()]
        if any(key not in identifiers for row in rows for key in row[-1]):
            return ['overview dependency must reference a displayed requirement']
        if any(not isinstance(row.get('subject'), str) or not row['subject'].strip() for row in resolved):
            return ['discussion graph branches require a decision subject']
        if any(not re.fullmatch(r' {0,3}```(?:mermaid)?[ \t]*', line)
               for line in reply.splitlines() if line.strip() in ('```mermaid', '```')):
            return ['discussion graph requires a Markdown fenced Mermaid block']
        history = state.get('branch_history', [])
        graph_nodes = {row['id'] for row in resolved} | {'discuss', 'review'}
        if any(entry['origin'] not in graph_nodes or entry.get('target', 'review') not in graph_nodes
               for entry in history):
            if recorded_graph is None:
                return ['branch history must reference displayed discussion nodes']
            try:
                check_archived_branches(recorded_graph, history)
            except ValueError as error:
                return [str(error)]
        prefix = closure_overview(rows, resolved, history)
        table_start = prefix.index('要求表')
        table = prefix[table_start:]
        graph = prefix[:table_start]
        if recorded_graph is not None:
            graph = ['讨论图', '```mermaid', *(line.strip() for line in recorded_graph.splitlines() if line.strip()), '```']
        if recorded_table is not None:
            table = ['要求表', *recorded_table.splitlines()]
        # Locate each whole block rather than assuming the overview starts the reply.
        # Explanations remain in body for the full-draft semantic review below.
        spans = []
        for title, marker, block in (
                ('讨论图', '```mermaid', graph[1:]),
                ('要求表', table[1], table[1:])):
            starts = [index for index, line in enumerate(body)
                      if line == marker or title == '要求表' and table_cells(line) == REQUIREMENT_COLUMNS]
            if len(starts) > 1 or body.count(title) > 1 or (title in body and not starts):
                return ['task overview requires one complete block of each requested kind']
            if not starts:
                continue
            start = starts[0]
            if title == '讨论图':
                end = next((index + 1 for index in range(start + 1, len(body))
                            if body[index] == '```'), len(body))
            else:
                end = start + 1
                while end < len(body) and body[end].startswith('|'):
                    end += 1
            shown = body[start:end]
            if title == '讨论图':
                matches = (len(shown) >= 3 and shown[-1] == '```'
                           and discussion_graph_structure(shown[1:-1]) == discussion_graph_structure(block[1:-1]))
            else:
                actual_rows = [table_cells(line) for line in shown[1:]]
                expected_rows = [table_cells(line) for line in block[1:]]
                matches = (len(actual_rows) == len(expected_rows) and bool(actual_rows)
                           and len(actual_rows[0]) == 4
                           and all(re.fullmatch(r':?-{3,}:?', cell) for cell in actual_rows[0])
                           and all(len(actual) == 4 and all(actual) and actual[-1] == expected[-1]
                                   for actual, expected in zip(actual_rows[1:], expected_rows[1:])))
            if not matches:
                return ['task overview must show the graph and table from the same closure records']
            if start and body[start - 1] == title:
                start -= 1
            spans.append((start, end))
        if not spans:
            return ['task overview requires a complete graph or requirement table']
        remaining = [re.sub(r'^(?:>[ \t]*)+', '', line) for index, line in enumerate(body)
                     if not any(start <= index < end for start, end in spans)]
        if (any(line in ('讨论图', '要求表') for line in remaining)
                or contains_internal_overview('\n'.join(remaining), recorded_graph)):
            return ['task overview contains an unmatched graph or table']
    if review.get('reviewer') == 'independent' or (
            requirements and all(row['status'] == 'excluded' for row in resolved)):
        return []
    return validate_selected_approach(handoff.get('approach_basis'), resolved)


def validate_selected_approach(approach, decisions):
    """Verify a material choice against the original decision evidence."""
    if not isinstance(approach, dict):
        return ['self-reviewed closure requires approach_basis for the actual solution']
    decision = next((item for item in decisions if isinstance(item, dict)
                     and item.get('id') == approach.get('decision_id')
                     and item.get('status') in ('decided', 'delegated')), None)
    if (not decision or not nonempty_text(approach.get('source_quote'))
            or not nonempty_text(decision.get('source'))
            or ('source' in approach and approach['source'] != decision['source'])):
        return ['approach_basis must cite the selected approach and its source quotation']
    return []


def validate_discussion_final(s, reply, handoff, recorded_graph=None, *, verified_sources=None,
                              recorded_table=None, previous=None):
    """Validate a discussion question, explicit pause, completion, or actual tool wait."""
    if not isinstance(s, dict):
        return []
    if s.get('phase') == 'discussion' and isinstance(reply, str) and contains_internal_overview(reply, recorded_graph):
        source = handoff.get('overview_request_source') if isinstance(handoff, dict) else None
        if not isinstance(source, str) or not source.strip():
            return ['showing the discussion diagram or requirement table requires an explicit user request']
    frames = s.get('interruptions')
    old_frames = previous.get('interruptions', []) if isinstance(previous, dict) else []
    # The CLI validates the adjacent transition before accepting an archived result.
    held_frame = frames[-1] if isinstance(frames, list) and frames else None
    archived = old_frames[-1] if old_frames and len(old_frames) == len(frames or []) + 1 else None
    if archived and not interruption_delivery_source(archived):
        held_frame = archived
    if isinstance(held_frame, dict) and unrelated_closed(held_frame) and (
            interruption_holds_main(s) or held_frame.get('return_answer') == 'no'):
        if interruption_delivery_source(held_frame):
            return ['interruption result already delivered; wait for explicit return consent']
        if not isinstance(handoff, dict) or handoff.get('kind') != 'waived':
            return ['held task requires the waived handoff for its interruption result']
        if held_frame.get('return_answer') != 'no' and not s.get('discussion_question_waiver_source'):
            return ['discussion question waiver requires source']
        review = handoff.get('semantic_review')
        if not review_matches_draft(reply, review):
            return ['interruption result review must bind the complete result-only reply']
        return validate_semantic_review(review, 'waived', extra_checks=('result_delivered',))
    if isinstance(frames, list) and frames and not validate_interruptions(s) and unrelated_closed(frames[-1]):
        action = route(s)
        if action['action'] == 'ask_return_to_main':
            if not isinstance(handoff, dict) or handoff.get('kind') != 'return_to_main':
                return ['return question requires the return_to_main handoff']
            review = handoff.get('semantic_review')
            if not review_matches_draft(reply, review):
                return ['return question review must bind the complete reply']
            return validate_semantic_review(review, 'return_to_main',
                                            extra_checks=('result_delivered', 'target_is_current',
                                                          'single_question', 'no_trailing_content'))
        if action['action'] == 'wait_interruption':
            return ['wait for explicit return consent before a main-task handoff']
    if s.get('phase') == 'planning' and discussion_transition_waiting(s):
        return ['first formal plan presentation requires confirmed discussion transition']
    if (s.get('phase') == 'planning' and s.get('plan_required', True) and
            isinstance(s.get('plan'), dict) and s['plan'].get('presented') is False and
            route(s).get('action') != 'present_plan'):
        return ['first formal plan presentation requires confirmed discussion transition']
    if s.get('phase') != 'discussion':
        if handoff is not None:
            return ['discussion handoff requires the discussion phase or a current interruption']
        return []
    if not isinstance(handoff, dict):
        return ['discussion final requires discussion_handoff']
    if not isinstance(reply, str) or not reply.strip():
        return ['discussion final reply required']
    blocking_operations = [
        operation.get('reference', operation.get('id', 'unknown'))
        for operation in s.get('operations', [])
        if isinstance(operation, dict)
        and operation.get('status') in ('running', 'unknown', 'failed')
        and operation.get('blocks_next') is True
    ]
    kind = handoff.get('kind')
    pausing = kind == 'waived' and s.get('status') == 'paused'
    if blocking_operations and not pausing and (kind != 'tool_wait' or any(
            isinstance(operation, dict) and operation.get('blocks_next') is True and
            operation.get('status') == 'failed' for operation in s.get('operations', []))):
        return ['discussion final blocked by unresolved operation: ' + ', '.join(blocking_operations)]
    if kind not in ('decision', 'plan_transition', 'waived', 'tool_wait', 'discussion_report'):
        return ['discussion_handoff.kind must be decision, plan_transition, waived, tool_wait, or discussion_report']
    waiver = s.get('discussion_question_waiver_source')
    routed = route(s)
    route_action = routed.get('action')
    extra_review_checks = (
        ('incomplete_plan_delivered',)
        if (kind == 'decision' and s.get('plan_requested') is True and
            not s.get('discussion_report_source') and
            not (isinstance(s.get('plan'), dict) and s['plan'].get('presented') is True))
        else ()
    )
    if verified_sources is not None:
        extra_review_checks += GENERATED_RECORD_REVIEW_CHECKS
    if archived and unrelated_closed(archived) and interruption_delivery_source(archived):
        extra_review_checks += ('no_duplicate_interruption_result',)
    if not review_matches_draft(reply, handoff.get('semantic_review')):
        return ['discussion review must bind the complete reply']
    review_errors = validate_semantic_review(
        handoff.get('semantic_review'), kind, handoff.get('decision_id'),
        extra_checks=extra_review_checks,
    )
    review_errors.extend(discussion_reviewer_errors(s, handoff.get('semantic_review')))
    if kind == 'discussion_report':
        if route_action != 'discussion_report':
            return review_errors + ['discussion report requires a current scoped result ready for delivery']
        return review_errors
    if kind == 'tool_wait':
        if s.get('status') != 'wait_tool' or routed.get('action') != 'wait_tool':
            return review_errors + ['discussion tool wait requires the current wait_tool route']
        reporting = current_discussion_report(s)
        if reporting:
            try:
                if s.get('discussion_report_result') or ready_discussion_questions(s):
                    review_errors.append('discussion report tool wait cannot bypass available report work')
            except ValueError as exc:
                review_errors.append(str(exc))
            if not wait_has_current_dependency(s, previous, 'discussion_report_source'):
                review_errors.append('discussion report tool wait requires a current observed report dependency')
        elif any(isinstance(item, dict) and item.get('status') == 'pending' and
                 item.get('blocks_plan', True) is not False for item in s.get('decisions', [])):
            review_errors.append('discussion tool wait cannot bypass pending decisions')
        needs_plan_draft = (not reporting and pending_plan_request_action(s)
                            and not wait_has_current_dependency(s, previous, 'plan_request_source'))
        if routed.get('independent_action') or routed.get('independent_checks') or needs_plan_draft:
            review_errors.append('discussion tool wait cannot bypass available work or a pending plan request')
        return review_errors
    if kind == 'waived':
        if not isinstance(waiver, str) or not waiver.strip():
            return ['discussion question waiver requires source']
        if s.get('status') not in ('paused', 'complete'):
            return ['discussion question waiver only applies to pause or completed task']
        if route_action != s['status']:
            review_errors.append('discussion question waiver conflicts with next action: ' + str(route_action))
        if (s.get('status') == 'paused' and isinstance(previous, dict) and previous.get('status') != 'paused'
                and s.get('discussion_pause_scope') != 'discussion'):
            review_errors.append('waived cannot convert a limit on one action into discussion pause')
        return review_errors
    if s.get('status') in ('paused', 'complete'):
        return ['discussion final while paused or complete requires handoff kind waived']

    errors = list(review_errors)
    if route_action == 'present_incomplete_plan':
        plan = s.get('plan')
        if not isinstance(plan, dict) or plan.get('draft_presented') is not True:
            errors.append('discussion final must deliver the incomplete plan draft')
        elif plan.get('draft_for_request') != s.get('plan_request_source'):
            errors.append('discussion final must tie the incomplete plan draft to the current request')

    pending = [item for item in s.get('decisions', [])
               if isinstance(item, dict) and item.get('status') == 'pending'
               and item.get('blocks_plan', True) is not False]
    if kind == 'decision':
        if not pending and not current_discussion_report(s):
            errors.append('discussion decision handoff requires a blocking pending decision')
        if route_action not in ('resolve_pending', 'present_incomplete_plan', 'wait_user', 'wait_tool', 'blocked'):
            errors.append('discussion decision handoff conflicts with next action: ' + str(route_action))
        decision_id = handoff.get('decision_id')
        if routed.get('decision_id') is not None and decision_id != routed['decision_id']:
            errors.append('use the next decision selected from the recorded group: ' + routed['decision_id'])
        try:
            candidates = ready_discussion_questions(s)
        except ValueError as exc:
            return errors + [str(exc)]
        decision = next((item for item in candidates if item['id'] == decision_id), None)
        if decision is None:
            errors.append('discussion decision handoff requires a matching pending decision_id')
        else:
            expected_question = decision.get('question')
            if not isinstance(expected_question, str) or not expected_question.strip():
                errors.append('discussion decision handoff requires the pending decision question')
    elif kind == 'plan_transition':
        if pending:
            errors.append('discussion plan transition cannot bypass pending decisions')
        waiting_for_answer = route_action == 'wait_user' and discussion_transition_waiting(s)
        if not has_discussion_coverage(s):
            if not waiting_for_answer:
                errors.append('new discussion closure requires a current coverage review grounded in the original scope')
            elif isinstance(s.get('discussion_coverage'), dict):
                errors.append('discussion transition must be reconfirmed after a material change')
        if not waiting_for_answer:
            errors.extend(validate_closure_reply(reply, handoff, s, recorded_graph,
                                                 verified_sources=verified_sources, recorded_table=recorded_table))
            errors.extend(validate_choice_basis(handoff.get('choice_basis'), s.get('decisions', [])))
        if waiting_for_answer and (routed.get('independent_action') or routed.get('independent_checks')):
            errors.append('discussion plan transition cannot bypass available independent work')
        if route_action != 'request_plan_transition' and not waiting_for_answer:
            errors.append('discussion plan transition conflicts with next action: ' + str(route_action))
    return errors


STATE_REPAIR_HINTS = {
    'discussion semantic review check failed: source_meaning_preserved': (
        'discussion_handoff.semantic_review.checks.source_meaning_preserved',
        '逐条核对完整正文中关于现状或已定规则的结论，再检查末句。按结论里的入口、动作、状态和结果回查直接依据。'
        '相邻入口、其他实现或先前建议不能支持当前结论。先改正文和不适用的引用，再确认此项。'),
    'question_basis current implementation does not establish a new choice; carry the observed result forward and ask the next unresolved item unless a source conflicts on the same behavior or explicitly requests changing it': (
        'discussion_handoff.semantic_review.question_basis',
        '保留已观察到的行为。没有新的同入口直接证据，禁止把拟新增功能改成观察范围或改报实现不可用后重问同一个取舍。'
        '有可验收的本期做法时，额外增强保留为非阻塞。仍有实际交付取舍要引用现行开放条件。再核对同组和原始目标，可查缺口继续查。'),
    'question_basis incomplete implementation requires a direct quote of the same-entry requirement not met': (
        'discussion_handoff.semantic_review.question_basis.observed_behavior.gap_requirement',
        '先指出按现有路径运行会违反哪条针对同一入口和状态的验收。引用该条要求的原文和定位，或用户明确要求的原话。'
        '没有该依据时沿用现有行为，并优先核对当前组真正待定的另一项。'),
    'question_basis unavailable implementation requires result:null; cite the implementation for any observed result and ask only about the remaining independent choice': (
        'discussion_handoff.semantic_review.question_basis',
        '先重做问题：同一旧编号里查到实际结果的入口要分开保留，禁止用未实现的替代分支抹掉已观察到的结果。'
        '定位明确待定的直接条款或仍交付不了的已约定结果。只用这一项更新待答记录和正文，再运行检查。'),
    'first formal plan presentation requires confirmed discussion transition': (
        'discussion_closure_question_source', '必须保持讨论阶段，按收口条件核对实际发出的问题和用户对该问题的明确肯定答复。'
        '满足收口条件但尚未提问时，必须先实际询问。已问但尚无明确肯定答复时，禁止进入计划阶段。未答时必须等待。'
        '必须引用实际发出的问题和实际收到的对应答复。'),
    'discussion transition answer must match the preceding question': (
        'discussion_closure_question_source', '必须引用上一讨论状态中实际待答的收口问题，以及用户本次对该问题的明确肯定答复。'),
    'discussion transition must be reconfirmed after a material change': (
        'discussion_closed', '必须接回讨论并核对变化影响。原收口答复只覆盖原决定，禁止用于本次收口。当前方案谈妥后必须重新询问是否结束讨论，并等待对应的明确肯定答复。'),
    'formal plan display requires the preceding discussion or presentation state': (
        'previous', '首次展示必须传入实际发出收口问题后的待答状态。补齐旧计划的目标时，必须传入有真实展示来源的旧状态。'),
    'a previously presented formal plan must retain its presentation state without a revision source': (
        'plan.presented', '必须保留真实的旧计划和展示来源。用户确实要求撤换旧计划时，'
        '必须保留前态并引用实际修订消息，再按影响核对旧确认。'),
    'execution_scope.source required': (
        'execution_scope.source', '必须引用用户明确授权本次执行范围的消息。只有计划或目标内容确认时，必须保持未授权状态。'),
    'goal_scope_baseline required for previous goal state': (
        'previous.goal_scope_baseline', '必须从上一轮目标快照恢复当时的 included 和 excluded。'
        '若手上的 previous 并非那一轮快照，必须先核对记录。禁止用当前目标填旧快照。'),
    'changed goals require superseded_goals or stale host goal record': (
        'goals', '必须对照上一状态的目标、展示来源及目标标识。仅有取证进展时，必须将目标字段的变更限定在 evidence_map。'
        '目标确实变更时，必须按实际范围和确认来源记录替代关系，并按现场填写宿主同步状态。'),
    'wait_user requires reference to already presented question': (
        'wait_evidence', '必须引用已经实际发出的那道待答问题。拟发问题必须先走提问交接，禁止在问题发出前记为等待用户。'),
    'resuming paused task requires source': (
        'resume_source', '先核对原话是否确实暂停讨论。若仅限制收口或执行，引用原暂停来源和误判原因纠正状态，无须向用户索取恢复。真实暂停才核对实际恢复指令。'),
    'tracking_transfer requires lossless fallback with notice_index before transfer_index': (
        'tracking_transfer', '从实际消息及操作序列核实告知、切换顺序和状态保留情况。缺记录先补查，禁止编造序号或重复索取原授权。'),
    'changed goal tracking requires a new confirmation source': (
        'goal_tracking_confirmation_source', '必须核对当前目标跟踪方式是否实际变更。未变时必须沿用有效设置。'
        '无损切换记录 tracking_transfer 和真实能力证据，涉及损失或变更先取得决定。'),
    'plan step action cannot change without a new plan': (
        'plan.steps', '必须核对动作变化对应的计划修订。只有状态或证据变化时，必须沿用原动作。'
        '动作确实变更时，必须用实际修订来源更新计划，并保留未受影响的步骤进度。'),
    'discussion review must bind the complete reply': (
        'discussion_handoff.semantic_review.actual_reply_reviewed',
        '按实际证据语义复核完整 draft_reply，再填 actual_reply_reviewed:true。正文实质变化时重新复核受影响内容。'),
    'discussion semantic review check failed: requirements_covered': (
        'discussion_handoff.semantic_review.checks.requirements_covered',
        '逐项对照已确认要求、做法和验法。补齐遗漏或修正正文，再语义复核。'),
    'approach_basis must cite the selected approach and its source quotation': (
        'discussion_handoff.approach_basis.source_quote',
        'decision_id 必须指向已决定或已落实委托的记录，复核者须核对 source_quote 与记录来源的含义。'
        '若 source 仅保存用户原话的一段，引用这一段，不能改用未保存在其中的整条消息。'
        '不得编造或扩写用户来源来通过检查。'),
    'self-reviewed closure requires approach_basis for the actual solution': (
        'discussion_handoff.approach_basis', '必须是单个对象 {decision_id, source_quote}，不是数组。'
        'choice_basis 才是覆盖各项选择的数组。approach_basis 选实际采用做法的一条记录，'
        '填写其 decision_id 与原决定来源摘录 source_quote。'
        '采用依据必须覆盖做法与委托范围，不能用调研事实冒充采用决定。'),
    'completion evidence required': (
        'completion_evidence', '必须用 kind、source 和对应 current_product 的 product 引用已发生的交付事件。仍待在回复中交付的内容，必须先实际交付，再按实际事件同步。'),
}


def changed_goal_ids(previous, current):
    if not isinstance(previous, dict) or not isinstance(current, dict):
        return []

    def items_by_id(record):
        if not isinstance(record, dict):
            return {}
        return {
            item['id']: (group, item.get('kind'), item.get('meaning_revision'))
            for group in ('included', 'excluded')
            for item in (record.get(group) if isinstance(record.get(group), list) else [])
            if isinstance(item, dict) and isinstance(item.get('id'), str)
        }

    affected = set()
    for field in ('goals', 'goal_scope_baseline'):
        before_record, after_record = previous.get(field), current.get(field)
        if not isinstance(before_record, dict) or not isinstance(after_record, dict):
            continue
        before, after = items_by_id(before_record), items_by_id(after_record)
        affected.update(ident for ident in before.keys() | after.keys()
                        if before.get(ident) != after.get(ident))
    return sorted(affected)


def add_error_diagnostics(result, state, previous=None):
    """Explain selected input errors without changing validation or routing."""
    diagnostics = []
    errors = [(error, 'errors') for error in result.get('errors', [])]
    errors += [(error, 'original_state_errors') for error in result.get('original_state_errors', [])]
    for error, source in errors:
        detail = None
        if error == 'invalid phase':
            detail = {
                'field': 'phase',
                'actual': state.get('phase') if isinstance(state, dict) else None,
                'allowed': sorted(PHASES),
                'hint': '必须按实际环节填写合法值。禁止为修正字段而自动转换或推进阶段。',
            }
        elif error in ('presented plan requires evidence', 'presented goals require evidence'):
            field = 'plan' if error == 'presented plan requires evidence' else 'goals'
            detail = {
                'field': field + '.evidence',
                'hint': '准备展示不等于已经展示。展示来源必须引用实际交付的可核实消息。'
                        '尚未展示时必须保留真实状态，按 next 返回动作展示。禁止填未来回复来通过检查。'
                        '已经展示时必须恢复其真实来源，禁止为绕过检查改成未展示。',
            }
        elif error.startswith(('removed pending decision requires the source that resolved or replaced it: ',
                               'deferring a pending decision requires supporting evidence: ')):
            detail = {
                'field': 'decisions',
                'record_id': error.rsplit(': ', 1)[1],
                'hint': '对回原待决组及来源。已查清的行为作为事实继续沿用，同组剩余取舍保留并优先问。'
                        '确需取消、拆分或延后时，引用明确用户指示、委托或直接条款，记录原项去向。',
            }
        elif error in STATE_REPAIR_HINTS:
            field, hint = STATE_REPAIR_HINTS[error]
            detail = {'field': field, 'hint': hint}
            if error == 'changed goals require superseded_goals or stale host goal record':
                affected = changed_goal_ids(previous, state)
                if affected:
                    detail['changed_goal_ids'] = affected
        if detail is not None:
            if source == 'original_state_errors':
                detail['error_source'] = source
            diagnostics.append(detail)
    if diagnostics:
        result['diagnostics'] = diagnostics


def apply_state_changes(previous, changes):
    """Expand changes against a valid snapshot before running normal checks."""
    errors = validate_previous(previous)
    if errors:
        raise ValueError('invalid previous state: ' + '; '.join(errors))
    if not isinstance(changes, list):
        raise ValueError('changes must be a list')
    state = deepcopy(previous)
    for index, change in enumerate(changes, 1):
        label = f'change {index}'
        if not isinstance(change, dict):
            raise ValueError(label + ' must be an object')
        setting = set(change) == {'path', 'value'}
        removing = set(change) == {'path', 'remove'} and change['remove'] is True
        if not (setting or removing):
            raise ValueError(label + ' requires path and either value or remove:true')
        path = change['path']
        if not isinstance(path, list) or not path:
            raise ValueError(label + ' requires a nonempty path')
        parent = state
        for depth, key in enumerate(path):
            last = depth == len(path) - 1
            if isinstance(parent, dict) and isinstance(key, str):
                if last and setting:
                    parent[key] = deepcopy(change['value'])
                elif key not in parent:
                    raise ValueError(f'{label} path does not exist at {path[:depth + 1]!r}')
                elif last:
                    del parent[key]
                else:
                    parent = parent[key]
            elif isinstance(parent, list) and type(key) is int and 0 <= key < len(parent):
                if not last:
                    parent = parent[key]
                elif setting:
                    parent[key] = deepcopy(change['value'])
                else:
                    raise ValueError(label + ' must replace the list to remove an element')
            else:
                raise ValueError(f'{label} invalid path at {path[:depth + 1]!r}')
    return state


def goal_confirmation_question(goal):
    statement = goal.rstrip()
    if statement.endswith('。'):
        statement = statement[:-1]
    return f'我理解你的目标是「{statement}」，对吗？'


def intake(payload):
    """Route a new request before a workflow checkpoint exists."""
    if isinstance(payload, dict) and 'clarification_question' in payload:
        question = payload['clarification_question']
        if len(payload) != 1 or not nonempty_text(question):
            raise ValueError('clarification_question requires a single nonempty question field')
        return {'action': 'ask_goal', 'question': question,
                'instruction': '若材料足以推断实际需求，改用 goal 确认。选项须各有独立证据。用户未明确要材料整理成果时，禁止把整理材料列为目标或备选。证据不足时开放问用途。确须澄清才发送 question，含必要背景共一段最多两句，不加分工过程。答复后用 goal 确认整体结果，不建树。'}
    if not isinstance(payload, dict) or payload.keys() - {'goal', 'evidence_note', 'confirmation_source', 'task_id', 'decisions', 'decision_groups'}:
        raise ValueError('intake accepts goal, evidence_note, confirmation_source and initial task record fields')
    if 'evidence_note' in payload and 'goal' not in payload:
        raise ValueError('evidence_note requires goal')
    for field in payload.keys() & {'goal', 'task_id', 'evidence_note'}:
        value = payload[field]
        if not isinstance(value, str) or not value.strip():
            raise ValueError('intake requires nonempty text for ' + field)
    if 'confirmation_source' not in payload and payload.keys() & {'task_id', 'decisions', 'decision_groups'}:
        raise ValueError('initial task record requires goal confirmation')
    if 'goal' not in payload:
        if 'confirmation_source' in payload:
            raise ValueError('intake confirmation requires the goal it confirms')
        return {'action': 'ask_goal', 'question': '你希望用这个结果解决什么问题？',
                'instruction': '尚未确认目标。派发前核对时先不发问，此回执不授予权限。先从获准材料核对实际需求和反证，能推断结果时用 goal 确认。没有任务信息时只问想解决什么。已有线索时单独提交 clarification_question，核对具体用途或交付分界的完整问句后再问，禁止预设产物。'
                               '取得答案后用新理解提交 goal 并实际询问是否准确。澄清问答或等待声明不能替代整体目标确认。'}
    waiting = {
        'action': 'confirm_understanding',
        'instruction': ('只确认实际结果，不建树、不出方案。用户未明确要材料整理成果时，先排除整理材料这一目标，再核对用途、各项交付和关键限制。'
                        '核对句中每个主体做的事、数量及范围。原文没说谁做就不补人选，材料数量不能推成人数。若有无据限定、只确认查证或夹带参数，修正 goal 再查。'
                        '以下 question 已含确认，作为完整正文发送，不再另写前言、列表或追问。'
                        '必要的证据限制用 evidence_note 补入后重查。整条实发一段最多两句，不复述样本细节或分工过程。收到答复按完整语义核实是否认可。'),
        'question': payload.get('evidence_note', '').strip() + goal_confirmation_question(payload['goal']),
    }
    if 'confirmation_source' not in payload:
        return waiting
    source = payload['confirmation_source']
    if (not isinstance(source, dict) or source.keys() - {'question', 'answer', 'confirmed_goal'}
            or any(not isinstance(source.get(key), str) or not source[key].strip()
                   for key in ('question', 'answer'))):
        raise ValueError('intake confirmation_source requires the actual question and full user answer')
    if source.get('confirmed_goal') != payload['goal']:
        waiting['instruction'] = ('本次答复未确认最新目标。交付要求或时限变化不等于确认。'
                                  '已暂停就停止，否则只确认尚未认可的结果，不能用附带声明提前给建议。'
                                  + waiting['instruction'])
        return waiting
    if source['question'].strip() == source['answer'].strip():
        raise ValueError('intake requires a separate user answer to the presented question')
    state = {'task_id': payload.get('task_id', payload['goal']), 'goal': payload['goal'],
             'phase': 'analysis', 'status': 'continue',
             'task_intake': {'goal': payload['goal'], 'confirmation_question': source['question'],
                             'confirmation_source': source['answer'], 'collaboration_required': True},
             'next_action': '核对目标相关事实和待决事项', 'coverage_checked': False, 'plan_requested': False,
             'decisions': payload.get('decisions', []), 'decision_groups': payload.get('decision_groups', []),
             'plan': {'presented': False}, 'gates': dict.fromkeys(GATES)}
    errors = validate(state)
    if errors:
        raise ValueError('; '.join(errors))
    from discussion_record import generate_graph
    return {'action': 'initialize_record', 'state': state,
            'task_tree': generate_graph('flowchart TD', state, 'intake', None),
            'instruction': '先把实际目标问句与完整用户答复对回。查证许可、暂停计划或局部确认都不能代替总体目标认可。'
                           '确已认可时，同轮创建或续用唯一任务摘要，读回任务树。'
                           '首次讨论前把原始要求逐项对回树。已定结果与限制带来源写到 confirmed_requirements 或已决节点，待决项记 decisions，勿只录问题。'
                           '主控判断复杂度。在 analysis 状态填 analysis_collaboration，调用 next 核对。复杂目标有可用代理时，先单独询问是否开启并等待。'
                           '限制写入时在对话中保留返回的状态及树，按同一规则继续。'}


REQUIREMENT_COLUMNS = ['你确认的要求', '当前做法或待决问题', '怎么验', '状态']


def fenced_markdown(lines):
    blocks, prose = [], []
    fence = None
    for line in lines:
        if fence:
            if re.fullmatch(r' {0,3}' + fence[0] + '{' + str(len(fence)) + r',}[ \t]*', line):
                blocks.append((info.strip().lower(), content))
                fence = None
            else:
                content.append(line)
            continue
        opener = re.fullmatch(r' {0,3}(`{3,}|~{3,})(.*)', line)
        if opener:
            fence, info = opener.groups()
            content = []
            prose.append('')
        else:
            prose.append(line)
    return blocks, prose, fence is None


def contains_internal_overview(reply, recorded_graph=None):
    # Recognize the internal view by its machine structure.
    text = re.sub(r'(?m)^[ \t]*(?:>[ \t]*)+', '', reply)
    blocks, prose, _ = fenced_markdown(text.splitlines())
    if any(table_cells(line) == REQUIREMENT_COLUMNS for line in prose):
        return True
    for info, lines in blocks:
        if info != 'mermaid':
            continue
        graph = '\n'.join(line for line in lines if not line.lstrip().startswith('%%')).strip()
        if recorded_graph and discussion_graph_structure(graph.splitlines()) == discussion_graph_structure(recorded_graph.splitlines()):
            return True
        if not re.match(r'^(?:flowchart|graph)\s+(?:TD|TB|LR|RL|BT)\b', graph):
            continue
        syntax = re.sub(r'"[^"\n]*"', '', graph)
        node_ids = set(re.findall(r'(?<![\w-])([A-Za-z][\w-]*)\s*\[', syntax))
        if {'goal', 'review'} <= node_ids and ('close' in node_ids or {'wait', 'plan'} <= node_ids):
            return True
    return False


def has_main_edge(graph):
    # Remove labels before matching endpoints so arrows in business wording are never edges.
    syntax = re.sub(r'"[^"\n]*"', '', graph)
    syntax = re.sub(r'\[[^\]\n]*\]|\([^()\n]*\)|\{[^}\n]*\}|\|[^|\n]*\|', '', syntax)
    return any(edge[1] != edge[2] for edge in re.finditer(
        r'([\w-]+)[ \t]*-->[ \t]*([\w-]+)', syntax))


def table_cells(line):
    return [cell.strip() for cell in re.split(r'(?<!\\)\|', line.strip().strip('|'))]


def read_discussion_record(record, *, readback=None, decision_ids=(), saved_checkpoint=None):
    fields = ('project', 'summary', 'turn_id', 'answer')
    if not isinstance(record, dict) or not all(
            isinstance(record.get(k), str) and record[k].strip() for k in fields):
        raise ValueError('discussion_record requires project, summary, turn_id and answer')
    root = Path(record['project']).resolve(strict=True)
    path = (root / record['summary']).resolve(strict=True)
    if not root.is_dir() or root not in path.parents or path.suffix.lower() != '.md' or not path.is_file():
        raise ValueError('summary must be a Markdown file within the current project')
    lines = path.read_text(encoding='utf-8').splitlines()
    ranges = record.get('readback_ranges', [])
    if not isinstance(ranges, list) or any(
            not isinstance(span, list) or len(span) != 2 or
            any(type(value) is not int for value in span) or
            not (1 <= span[0] <= span[1] <= len(lines)) for span in ranges):
        raise ValueError('readback_ranges requires inclusive integer line ranges within the summary')
    blocks, prose, complete = fenced_markdown(lines)
    graphs = [content for info, content in blocks if info == 'mermaid']
    if not complete or len(graphs) != 1:
        raise ValueError('summary requires one complete Mermaid discussion tree')
    graph = '\n'.join(line for line in graphs[0] if not line.lstrip().startswith('%%')).strip()
    if (not re.match(r'^flowchart\s+TD\s*$', graph.split('\n')[0]) or not has_main_edge(graph)
            or graph.count('当前位置') != 1 or not re.search(r'[\[({][^\]})\n]*当前位置[^\]})\n]*[\]})]', graph)):
        raise ValueError('discussion tree requires flowchart TD, a main path and one current node')
    headers = [i for i, line in enumerate(prose) if table_cells(line) == REQUIREMENT_COLUMNS]
    if len(headers) != 1:
        raise ValueError('summary requires one current four-column requirement table')
    start = headers[0]
    separator = table_cells(prose[start + 1]) if start + 1 < len(prose) else []
    if len(separator) != 4 or not all(re.fullmatch(r':?-{3,}:?', cell) for cell in separator):
        raise ValueError('invalid requirement table separator')
    referenced_decisions = set()
    index = start + 2
    while index < len(prose) and '|' in prose[index]:
        cells = table_cells(prose[index])
        if len(cells) != 4 or not all(cells):
            raise ValueError('each requirement row needs four nonempty cells')
        for ident in decision_ids:
            if re.search(r'(?<![\w-])' + re.escape(ident) + r'(?![\w-])', prose[index]):
                referenced_decisions.add(ident)
        index += 1
    if index == start + 2:
        raise ValueError('requirement table needs a current row')
    missing_nodes = sorted(ident for ident in referenced_decisions
                           if not re.search(r'(?<![\w-])' + re.escape(ident) + r'\s*[\[({]', graph))
    if missing_nodes:
        raise ValueError('requirement table references missing graph decision nodes: ' + ', '.join(missing_nodes))
    turn_ids = [line.removeprefix('本轮消息：').strip() for line in prose if line.startswith('本轮消息：')]
    if turn_ids != [record['turn_id']]:
        raise ValueError('missing, duplicate or stale turn_id in summary')
    answers = [line.removeprefix('本轮答复：').strip() for line in prose if line.startswith('本轮答复：')]
    if len(answers) != 1 or not answers[0]:
        raise ValueError('missing or duplicate answer in summary')
    if readback is not None:
        readback.extend({'start': start, 'end': end, 'text': '\n'.join(lines[start - 1:end])}
                        for start, end in ranges)
    if saved_checkpoint is not None:
        from discussion_record import checked_sources, materialize, parse_record
        canonical = parse_record('\n'.join(lines))
        if canonical is not None:
            original_sources = checked_sources(root, canonical['sources'], path)
            saved_checkpoint.update(materialize(canonical, original_sources))
    return graph


def discussion_graph_parts(lines):
    node_label = re.compile(r'([\w-]+)\[("[^"]*"|[^\]]*)\]')
    connection = re.compile(
        r'(?<![\w-])(?=([\w-]+)\s*(?:-->|-\.->|-\.[ \t]+[^<>\n|]+?[ \t]+\.->)'
        r'\s*(?:\|([^|]*)\|\s*)?([\w-]+))')
    nodes = set()
    edges = {}
    for line in lines:
        # Parse joins outside node captions, including chained joins on one line.
        nodes.update(label[1] for label in node_label.finditer(line))
        outline = node_label.sub(r'\1', line)
        for source, caption, target in connection.findall(outline):
            edges[source, target] = caption.strip('"')
    return nodes, edges


def discussion_graph_structure(lines):
    content = [line.strip() for line in lines if line.strip() and not line.lstrip().startswith('%%')]
    nodes, edges = discussion_graph_parts(content[1:])
    extensions = [line.split(maxsplit=1)[0] for line in content[1:]
                  if not any(discussion_graph_parts([line]))]
    return (content[0].split() if content else [], nodes, set(edges), extensions)


def check_archived_branches(graph, history):
    """Check the recorded branch joins against the Markdown that will survive recovery."""
    if not history:
        return
    nodes, edges = discussion_graph_parts(graph.splitlines())
    neighbors = {}
    for source, target in edges:
        neighbors.setdefault(source, set()).add(target)
        neighbors.setdefault(target, set()).add(source)
    for entry in history:
        branch = entry['id']
        origin = entry['origin']
        if branch not in nodes or origin not in nodes:
            raise ValueError('archived branch and its original discussion node must remain in the tree')
        if entry['relation'] == 'related':
            target = entry['target']
            if (origin, branch) not in edges or not nonempty_text(edges.get((branch, target))):
                raise ValueError('archived related branch requires its original fork, merge and impact')
        else:
            # A detached conversation can have several connected steps of its own.
            reached = {branch}
            frontier = [branch]
            while frontier:
                node = frontier.pop()
                unvisited = neighbors.get(node, set()) - reached
                reached.update(unvisited)
                frontier.extend(unvisited)
            if origin in reached:
                raise ValueError('an unrelated branch must remain disconnected from the main path')


def check_final_record(record, history=(), *, readback=None, decision_ids=(), saved_checkpoint=None):
    if record is None:
        raise ValueError('Missing top-level discussion_record. For disk records supply project, summary, '
                         'turn_id and answer. Only when writing is prohibited or not authorized, supply '
                         'discussion_record.read_only_source with the actual restriction. '
                         'A write failure does not qualify. Correct and rerun final before sending.')
    if isinstance(record, dict) and 'read_only_source' in record and 'readback_ranges' in record:
        raise ValueError('readback_ranges requires a disk-backed discussion record')
    if isinstance(record, dict) and set(record) == {'read_only_source'}:
        source = record['read_only_source']
        if isinstance(source, str) and source.strip():
            return
        raise ValueError('read_only_source requires the actual restriction or missing write permission')
    graph = read_discussion_record(record, readback=readback, decision_ids=decision_ids,
                                   saved_checkpoint=saved_checkpoint)
    check_archived_branches(graph, history)
    return graph


def main():
    parser = argparse.ArgumentParser(description='Inspect workflow state or use record-check --help for a summary.',
        epilog='JSON 输入示例见 references/workflow-control.md。先按当前阶段调用，再按返回错误定位问题。')
    modes = ('recover-receipt', 'host-draft', 'goal-set-check', 'goal-stop-check', 'goal-fallback-check',
             'tracking-draft',
             'intake', 'check', 'next', 'begin', 'final')
    if sys.argv[1:2] == ['record-check']:
        parser.prog += ' record-check'
        for flag in ('--project', '--summary', '--turn-id', '--answer'):
            parser.add_argument(flag, required=True)
        try:
            read_discussion_record(vars(parser.parse_args(sys.argv[2:])))
        except (OSError, RuntimeError, ValueError) as exc:
            print(json.dumps({'ok': False, 'errors': [str(exc)]}, ensure_ascii=False))
            return 1
        print(json.dumps({'ok': True}))
        return 0
    parser.add_argument('mode', choices=modes)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--state')
    source.add_argument('--json', dest='inline_json')
    parser.add_argument('--previous-state', help='Read the previous checkpoint from a JSON file for changes input')
    parser.add_argument('--emit-state', action='store_true', help='Include the checked current state on success')
    args = parser.parse_args()
    try:
        if args.inline_json is not None:
            payload = json.loads(args.inline_json)
        elif args.state == '-':
            payload = json.load(sys.stdin)
        else:
            with open(args.state, encoding='utf-8') as f:
                payload = json.load(f)

        if args.mode == 'recover-receipt':
            if not isinstance(payload, dict) or set(payload) != {'state', 'recovery'} or args.previous_state:
                raise ValueError('recover-receipt requires the original state and recovery evidence only')
            result = recover_receipt(payload['state'], payload['recovery'])
            print(json.dumps(result, ensure_ascii=False))
            return 0 if result['ok'] else 1

        if args.mode == 'goal-set-check':
            if args.previous_state or args.emit_state:
                raise ValueError('goal-set-check only accepts the proposed write state')
            if not isinstance(payload, dict) or set(payload) != {'state', 'previous'}:
                raise ValueError('goal-set-check requires the proposed state and actual previous checkpoint')
            receipt = goal_set_check(payload['state'], payload['previous'])
            print(json.dumps({'ok': True, 'goal_set_check_receipt': receipt}, ensure_ascii=False))
            return 0

        if args.mode == 'goal-stop-check':
            if args.previous_state or args.emit_state:
                raise ValueError('goal-stop-check only accepts the verified business completion state')
            receipt = goal_stop_check(payload)
            print(json.dumps({'ok': True, 'goal_stop_check_receipt': receipt}, ensure_ascii=False))
            return 0

        if args.mode == 'goal-fallback-check':
            if not isinstance(payload, dict):
                raise ValueError('goal-fallback-check requires a state object')
            receipt = goal_fallback_receipt(payload)
            print(json.dumps({'ok': True, 'goal_fallback_receipt': receipt}, ensure_ascii=False))
            return 0

        if args.mode == 'tracking-draft':
            if not isinstance(payload, dict):
                raise ValueError('tracking-draft requires a state object')
            snapshot = tracking_snapshot(payload)
            print(json.dumps({'draft': snapshot, 'checklist': tracking_list(snapshot)}, ensure_ascii=False))
            return 0

        if args.mode == 'host-draft':
            if not isinstance(payload, dict) or not isinstance(payload.get('goals'), dict) or 'included' not in payload['goals']:
                raise ValueError('host-draft requires goals.included')
            print(json.dumps(host_draft(payload), ensure_ascii=False))
            return 0

        if args.mode == 'intake':
            if args.previous_state or args.emit_state:
                raise ValueError('intake does not consume or emit workflow checkpoints')
            print(json.dumps(intake(payload), ensure_ascii=False))
            return 0

        if (isinstance(payload, dict) and 'changes' in payload and
                ('task_id' not in payload or 'state' in payload or 'previous' in payload)):
            if 'state' in payload or (args.previous_state is not None and 'previous' in payload):
                raise ValueError('changes require one previous state and no current state')
            if args.previous_state is not None:
                with open(args.previous_state, encoding='utf-8') as f:
                    previous = json.load(f)
            else:
                previous = payload.get('previous')
            if not isinstance(previous, dict):
                raise ValueError('changes require a previous checkpoint object')
            state = apply_state_changes(previous, payload['changes'])
            payload = {**payload, 'previous': previous, 'state': state}
        elif args.previous_state is not None:
            raise ValueError('--previous-state requires changes input')

        if args.mode == 'final':
            if not isinstance(payload, dict) or not isinstance(payload.get('state'), dict):
                raise ValueError('final requires {"state":{...},"draft_reply":"..."}')
            state = payload['state']
            draft_reply = payload.get('draft_reply')
            if not isinstance(draft_reply, str):
                raise ValueError('final requires a string draft_reply')
            discussion_handoff = payload.get('discussion_handoff')
            previous = payload.get('previous')
        else:
            previous = payload.get('previous') if isinstance(payload, dict) else None
            state = payload.get('state') if isinstance(payload, dict) and 'state' in payload else payload
            draft_reply = None
            discussion_handoff = None
        if args.mode == 'begin':
            result = begin_execution(state, previous)
            add_error_diagnostics(result, state, previous)
            if args.emit_state and result.get('ok'):
                result['state'] = state
            print(json.dumps(result, ensure_ascii=False))
            return 0 if result.get('ok') else 1
        previous_required = (
            previous is None and
            goal_scope_requires_previous(state)
        )
        errors = validate(state) + check_live_progress(state)
        if args.mode == 'final' and state.get('phase') == 'discussion':
            if previous is None:
                errors.append('discussion handoff requires the previously checked task state')
            elif validate(previous):
                errors.append('discussion handoff previous task state is invalid')
        if previous_required:
            errors.append('previous state required for goal scope validation')
        transition_errors = []
        if previous is None and isinstance(state, dict):
            choice = state.get('analysis_collaboration')
            if (state.get('phase') == 'analysis' and isinstance(choice, dict)
                    and choice.get('decision') in ('enabled', 'disabled')):
                transition_errors.append('previous state required for an analysis collaboration answer')
            elif (state.get('phase') == 'analysis' and state.get('status') == 'wait_user'
                  and isinstance(choice, dict) and choice.get('decision') == 'pending'
                  and choice.get('complex') is True and choice.get('capability') in ('swarm', 'subagents')):
                transition_errors.append('previous state required for an analysis collaboration wait')
            elif requires_analysis_choice(state) and state.get('phase') == 'discussion':
                transition_errors.append('previous state required for analysis collaboration handoff')
        authorization_wait = (isinstance(state, dict) and state.get('status') == 'wait_user'
                              and pending_authorizations(state) is not None)
        if authorization_wait and previous is None:
            transition_errors.append('authorization wait requires the previous task state')
        elif authorization_wait and validate_previous(previous):
            transition_errors.append('authorization wait requires a valid previous task state')
        elif previous is not None:
            main_record = payload.get('discussion_record') if args.mode == 'check' else None
            transition_errors = validate_transition(previous, state, main_record=main_record)
        routed = route(state) if args.mode in ('next', 'final') else None
        if not errors and routed is not None and routed.get('action') == 'present_plan':
            plan = state['plan']
            old_plan = previous.get('plan') if isinstance(previous, dict) else None
            if (not isinstance(old_plan, dict) or not isinstance(old_plan.get('presented'), bool) or
                    (plan.get('presented') is True and
                     (old_plan.get('presented') is not True or old_plan.get('evidence') != plan.get('evidence')))):
                transition_errors.append('formal plan display requires the preceding discussion or presentation state')
        errors.extend(transition_errors)
        if args.mode == 'final':
            discussion_readback = []
            if not errors:
                recorded_graph = None
                if state.get('phase') == 'discussion':
                    saved_checkpoint = {}
                    recorded_graph = check_final_record(
                        payload.get('discussion_record'), state.get('branch_history', []),
                        readback=discussion_readback, decision_ids=[item['id'] for item in state.get('decisions', [])],
                        saved_checkpoint=saved_checkpoint)
                    if saved_checkpoint:
                        errors.extend(validate_transition(saved_checkpoint, state))
                errors.extend(validate_discussion_final(state, draft_reply, discussion_handoff, recorded_graph,
                                                       previous=previous))
            errors.extend(validate_plan_final(state, draft_reply, payload, routed))
            result = {'ok': not errors, 'errors': errors}
            if not errors:
                acceptance_errors, verdict = validate_acceptance_final(state, draft_reply, payload)
                errors.extend(acceptance_errors)
                result['ok'] = not errors
                if verdict is not None:
                    result['acceptance'] = verdict
            if not errors and 'readback_ranges' in (payload.get('discussion_record') or {}):
                result['discussion_readback'] = discussion_readback
        elif args.mode == 'next':
            result = routed
            if previous_required:
                result = {'action': 'repair_state', 'errors': errors}
        else:
            result = {'ok': not errors, 'errors': errors}
        if transition_errors and isinstance(state, dict):
            is_paused = result.get('action') == 'paused' or (result.get('action') == 'wait_interruption' and result.get('status') == 'paused')
            if args.mode == 'next' and is_paused:
                result['errors'] = errors
            else:
                result = {'action': 'repair_state', 'errors': errors} if args.mode == 'next' else {'ok': False, 'errors': errors}
        if (args.mode == 'next' and result.get('action') in ('start_step', 'continue_step')
                and 'confirmed_actions' not in (state.get('execution_receipt') or {})
                and previous is None and not (state.get('tracking_receipt') or {}).get('summary')):
            errors.append('resume a legacy execution step from its actual previous checkpoint')
            result = {'action': 'repair_state', 'errors': errors}
        if args.mode == 'next' and (change := execution_plan_change(state, previous)):
            result = change
        if (result.get('action') == 'complete' and
                isinstance(state, dict) and
                state.get('completion_basis') == 'user_requested'):
            result['instruction'] = USER_REQUESTED_COMPLETION_GUIDANCE
        elif result.get('authorization_options'):
            result['instruction'] = ('按缺少的选择说明范围，涉及独立复核时说明资源代价。按宿主要求排列选项，使用 request_user_input_async 时推荐项排第一，正文同序。推荐项本身写明推荐和简短理由。'
                                     '先用实际待发稿检查 final，发出后才登记等待。')
        elif (result.get('action') == 'paused' and not errors and state.get('phase') == 'discussion'
              and not state.get('interruptions')):
            result['instruction'] = '仅暂停讨论时保留待决点和讨论标题，用 waived 检查 final 或走生成入口，不追问。叫停全部操作时立即停止。'
        elif result.get('analysis_mode'):
            result['instruction'] = result['next_action'] + '仅限分析，不授权实施、写入或收尾复核。'
        elif result.get('action') in GUIDANCE:
            result['instruction'] = GUIDANCE[result['action']]
        if args.mode == 'next' and not errors and state.get('phase') in ('discussion', 'planning'):
            result.setdefault('coverage_scope_ref', discussion_scope(state))
            if state.get('discussion_reviewer'):
                result['review_context'] = discussion_review_context(state)
        if args.mode == 'final':
            result['scope'] = 'structure_and_changes_and_reply' if previous is not None else 'structure_and_reply'
            if result['ok']:
                result['draft_reply'] = draft_reply
                if state.get('phase') == 'discussion' or routed.get('authorization_options'):
                    result['instruction'] = '直接交付已复核的 draft_reply。避免二次撰写。实质修改先重审。'
                    kind = discussion_handoff.get('kind') if isinstance(discussion_handoff, dict) else None
                    if (not state.get('interruptions') and
                            (kind in ('decision', 'plan_transition') or routed.get('authorization_options'))):
                        result['instruction'] += ('主线问题仅实发后依据真实消息登记等待。发送即结束回合时，'
                                                  '下轮先将原受检状态作为 previous，补录实际等待并以 next 读回，再核对回答。')
                        result['instruction'] += '填写 wait_reason 和引用实发问题的 wait_evidence。'
                        if kind == 'decision':
                            result['instruction'] += '用 wait_decision_id 指向原决定。'
                        elif kind == 'plan_transition':
                            result['instruction'] += '用 discussion_closure_question_source 引用收口问题。'
                    elif kind == 'return_to_main':
                        result['instruction'] += '实发后在当前插问内登记 return_question_source，保留原主线等待。'
                if routed.get('action') == 'discussion_report':
                    result['discussion_report_ref'] = routed['discussion_report_ref']
        else:
            result['scope'] = 'structure_and_changes' if previous is not None else 'structure_only'
        add_error_diagnostics(result, state, previous)
        if (args.emit_state and not errors and not result.get('original_state_errors')
                and result.get('action') != 'confirm_plan_change'):
            result['state'] = state
            if args.mode == 'next' and 'task_intake' in state and state.get('phase') in ('analysis', 'discussion'):
                from discussion_record import generate_graph
                target = result.get('decision_id')
                if not target and result['action'] == 'resolve_pending':
                    target = next((row['id'] for row in ready_discussion_questions(state)
                                   if row.get('question') == state['next_action']), None)
                kind = ('decision' if target else
                        {'request_plan_transition': 'plan_transition', 'paused': 'waived'}.get(result['action'], 'intake'))
                result['task_tree'] = generate_graph('flowchart TD', state, kind, target)
        print(json.dumps(result, ensure_ascii=False))
        safe_actions = ('paused', 'handle_interruption', 'wait_interruption', 'deliver_interruption_result',
                        'reconcile_interruption', 'confirm_plan_change')
        return bool(errors) and result.get('action') not in safe_actions
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        print(json.dumps({'ok': False, 'errors': [str(exc)]}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(main())
