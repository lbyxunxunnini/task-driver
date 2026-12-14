"""Read-only projections of workflow-control.md. Never edit a task or issue a grant."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

DOCUMENT = Path(__file__).resolve().parents[1] / 'references' / 'workflow-control.md'
# Re-audit dependencies before accepting a new edition. Unknown editions use full text.
EDITION = '2321eb7f526ba65d73025a0d0665899a7273889bb8575a1397dadc3f21b3d1ec'
STARTS = (
    '# 轻量状态检查', '## 单一记录生成', '### 目标确认前的查证边界',
    '### 调用与纠错', '### 复用已有状态', '### 首次从讨论转入计划',
    '### 状态字段', '### 首次执行的确认顺序', '### 暂停与目标状态',
    '## 正式计划正文检查', '## 受阻状态报告', '## 讨论最终回复',
    '### 已确认要求只有一种做法', '### 讨论摘要读回与正文展示',
    '插入请求必须用 `interruptions`', '操作正在运行或结果未知时，可用 `operations`', '### 跨轮状态核对',
)
ALL = frozenset(range(1, 18))
BASE = {1, 4}
STATE = BASE | {7, 8, 9, 17}  # R08 also constrains analysis, read-only work and waiting.
DISCUSSION = STATE | {2, 6, 12, 13, 14}
PLAN = STATE | {6, 10}
WORK = STATE | {16}
GROUPS = {
    'intake': BASE | {3}, 'analysis': STATE | {3}, 'discussion': DISCUSSION,
    'planning': PLAN, 'goals': PLAN, 'execution': WORK, 'verification': WORK,
    'review': WORK, 'recover': STATE | {5, 16}, 'interrupt': DISCUSSION | {15, 16},
    'operation': STATE | {16}, 'blocked': STATE | {11}, 'pause': STATE | {15, 16},
    'full': ALL,
}
ACTIONS = {
    **dict.fromkeys(('ask_goal', 'confirm_understanding'), GROUPS['intake']),
    'initialize_record': GROUPS['analysis'] | {2},
    'continue_analysis': GROUPS['analysis'],
    **dict.fromkeys(('resolve_pending', 'discussion_report', 'request_plan_transition',
                     'continue_discussion'), DISCUSSION),
    **dict.fromkeys(('present_plan', 'present_incomplete_plan', 'verify_plan_request'), PLAN),
    **dict.fromkeys(('begin_execution', 'continue_step', 'start_step', 'steps_complete',
                     'local_complete', 'continue_local', 'check_operation'), WORK),
    **dict.fromkeys(('handle_operation_failure', 'step_blocked', 'blocked'), WORK | {11}),
    **dict.fromkeys(('handle_interruption', 'deliver_interruption_result', 'wait_interruption',
                     'ask_return_to_main', 'reconcile_interruption'), GROUPS['interrupt'] | {11}),
    'paused': GROUPS['pause'], 'complete': WORK, 'repair_state': ALL,
    'check_coverage': STATE, 'continue_current_phase': STATE,
    'wait_tool': WORK, 'wait_user': WORK,
}


def split_document(text):
    lines = text.splitlines(keepends=True)
    offsets = []
    for marker in STARTS:
        matches = [i for i, line in enumerate(lines) if line.startswith(marker)]
        if len(matches) != 1:
            return None
        offsets.append(matches[0])
    if offsets[0] or offsets != sorted(set(offsets)) or len(offsets) != len(ALL):
        return None
    return {i + 1: ''.join(lines[start:end]) for i, (start, end) in
            enumerate(zip(offsets, offsets[1:] + [len(lines)]))}


def select(mode, result, state):
    if result.get('ok') is False or result.get('errors') or result.get('original_state_errors'):
        return ALL
    action = result.get('action')
    if action is not None and action not in ACTIONS:
        return ALL
    if mode == 'intake':
        return ACTIONS.get(action, ALL)
    if mode == 'initialize':
        return GROUPS['analysis'] | {2}
    if mode in ('inspect', 'prepare', 'finalize', 'record-check'):
        return DISCUSSION | {5, 11, 15, 16} | ACTIONS.get(action, set())
    if mode not in ('next', 'check', 'begin', 'final') or not isinstance(state, dict):
        return ALL
    phase = state.get('phase')
    if phase not in ('analysis', 'discussion', 'planning', 'goals', 'execution', 'verification', 'review'):
        return ALL
    if mode == 'next' and not action:
        return ALL
    needed = GROUPS[phase] | ACTIONS.get(action, set())
    if state.get('operations') or state.get('status') in ('wait_user', 'wait_tool'):
        needed |= {16}
    if state.get('interruptions') or state.get('branch_history'):
        needed |= GROUPS['interrupt']
    if state.get('status') == 'blocked':
        needed |= {11}
    if state.get('status') == 'paused':
        needed |= GROUPS['pause']
    if state.get('plan_requested') or result.get('plan_supplement'):
        needed |= PLAN
    return needed


def add_options(parser):
    parser.add_argument('--rules', action='store_true', help='Append applicable workflow text')
    parser.add_argument('--rules-refresh', action='store_true',
                        help='Return applicable text without reusing any --rules-held sections')
    parser.add_argument('--rules-held', help='Reuse only fully retained text from this context')
    parser.add_argument('--rules-extra', action='append', default=[], choices=sorted(GROUPS))


def load(args):
    if not (args.rules or args.rules_held or args.rules_extra or args.rules_refresh):
        return None
    text = DOCUMENT.read_text(encoding='utf-8')
    if not text.strip():
        raise ValueError('workflow-control.md is empty')
    digest = hashlib.sha256(text.encode()).hexdigest()
    sections = split_document(text)
    if sections is None or digest != EDITION:
        return {'full': text, 'sha256': digest}
    return {'sections': sections, 'sha256': digest}


def project(document, args, needed):
    digest = document['sha256']
    if 'full' in document or needed == ALL or 'full' in args.rules_extra:
        text = document['full'] if 'full' in document else ''.join(document['sections'].values())
        return {'mode': 'full', 'sha256': digest, 'content': text}
    for group in args.rules_extra:
        needed = needed | GROUPS[group]
    held = set()
    if args.rules_held and not args.rules_refresh:
        prefix, _, ids = args.rules_held.partition(':')
        if prefix == digest and set(ids.split(',')) <= {str(i) for i in ALL}:
            held = set(map(int, ids.split(',')))
    added = sorted(needed - held)
    return {'mode': 'sections', 'required': sorted(needed), 'included': added,
            'content': ''.join(document['sections'][i] for i in added),
            # Prefix-truncated tool output must not advertise complete delivery.
            'reuse': digest + ':' + ','.join(map(str, sorted(held | needed)))}


# Only exact validator outputs are eligible. These hints explain a failed check,
# never a transition. Changed wording or a second diagnostic falls back to ALL.
RECORD_REPAIRS = {
    ('finalize', 'review must address the complete generated draft'): (
        BASE | {2, 14}, '核对同一版 prepare 的完整正文，重新复核后使用对应 draft_sha256。禁止仅替换哈希或直接发送。'),
    ('finalize', 'caller must supply its actual semantic_review; it is never generated'): (
        BASE | {2, 12, 14}, '核对完整正文、实际来源与交接类型后提供真实 semantic_review，不得预填通过。'),
}
AUTH_ERRORS = {
    'begin requires authorization_evidence for execution and independent review',
    'execution requires the actual user answer and its assessed decision bound to the gate source',
    'subagents requires the actual user answer and its assessed decision bound to the gate source',
}


def repair_rules(mode, result, state, previous):
    errors = result.get('errors')
    if (not isinstance(errors, list) or len(errors) != 1 or not isinstance(errors[0], str)
            or result.get('original_state_errors') or result.get('ok') is True):
        return None
    error = errors[0]
    if not isinstance(state, dict):
        return None
    if mode == 'finalize':
        if (state.get('phase') != 'discussion' or state.get('status') != 'continue'
                or result.get('ok') is not False or 'action' in result):
            return None
        snapshots = (state,)
    elif isinstance(previous, dict):
        snapshots = (state, previous)
    else:
        return None
    for snapshot in snapshots:
        if (snapshot.get('status') not in ('continue', 'complete') or snapshot.get('interruptions')
                or snapshot.get('operations') or snapshot.get('branch_history')
                or snapshot.get('resume_source') or snapshot.get('discussion_pause_scope')
                or snapshot.get('discussion_pause_correction') or snapshot.get('discussion_report_source')):
            return None
    if mode == 'finalize':
        if state.get('plan_requested'):
            return None
        return RECORD_REPAIRS.get((mode, error))
    if mode == 'begin' and result.get('action') == 'repair_state' and error in AUTH_ERRORS:
        if state.get('phase') == 'execution' and previous.get('phase') in ('planning', 'goals'):
            return WORK, '禁止开工。按实际展示版本、用户完整答复和授权范围核对 authorization_evidence，缺少授权时不得补造。'
    if ((mode == 'check' and result.get('ok') is False and 'action' not in result)
            or (mode == 'next' and result.get('action') == 'repair_state')):
        if state.get('phase') in ('execution', 'verification', 'review') and state.get('status') == 'complete':
            goals = state.get('goals')
            included = goals.get('included') if isinstance(goals, dict) else None
            if isinstance(included, list):
                for goal in included:
                    ident = goal.get('id') if isinstance(goal, dict) else None
                    if isinstance(ident, str) and error in ('goal evidence missing: ' + ident,
                                                          'goal evidence requires a verified observation: ' + ident):
                        return WORK, '按报错目标和验证模块核实当前产物的实际观察，补齐 evidence_map。缺少证据不得宣称通过。'
    return None


def attach(document, args, result, state=None, previous=None, delta=False, *, validate_snapshot=None):
    if document is None:
        return result
    repair = repair_rules(args.mode, result, state, previous)
    if repair:
        # Transitions do not imply a well-formed previous checkpoint. This
        # second validation only controls the projection, never the CLI result.
        snapshot = state if args.mode == 'finalize' else previous
        try:
            if validate_snapshot is None or validate_snapshot(snapshot):
                repair = None
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            repair = None
    needed = repair[0] if repair else select(args.mode, result, state)
    if repair and args.mode != 'finalize':
        needed = needed | select('check', {}, state)
    if previous is not None:
        needed = needed | select('check', {}, previous)
    if delta or getattr(args, 'previous_state', None):
        needed = needed | GROUPS['recover']
    projection = project(document, args, needed)
    if repair and projection['mode'] == 'sections':
        projection['repair_hint'] = repair[1]
    return {**result, 'workflow_rules': projection}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('groups', nargs='+', choices=sorted(GROUPS))
    add_options(parser)
    args = parser.parse_args()
    args.rules = True
    try:
        required = set().union(*(GROUPS[group] for group in args.groups))
        print(json.dumps(project(load(args), args, required), ensure_ascii=False))
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
