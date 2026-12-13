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


def attach(document, args, result, state=None, previous=None, delta=False):
    if document is None:
        return result
    needed = select(args.mode, result, state)
    if previous is not None:
        needed = needed | select('check', {}, previous)
    if delta or getattr(args, 'previous_state', None):
        needed = needed | GROUPS['recover']
    return {**result, 'workflow_rules': project(document, args, needed)}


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
