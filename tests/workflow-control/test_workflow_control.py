import copy
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / 'scripts/workflow_control.py'
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location('workflow_control', SCRIPT)
controller = importlib.util.module_from_spec(spec)
spec.loader.exec_module(controller)


def report_requirement():
    return {'id': 'R1', 'value': '交付周报', 'source': '用户第 2 条：交付周报',
            'implementation': '导出 PDF', 'constraint_source': '归档规范第 4 条：只能导出 PDF',
            'verification': '打开文件核对页数', 'detail_source': '归档检查第 2 项：打开文件核对页数'}


REPORT_SUMMARY = '交付周报：导出 PDF，核验时打开文件核对页数。'
CLOSURE_QUESTION = '是否结束讨论并开始展示正式计划和验收目标？'


DISCUSSION_GRAPH = [
    '讨论图',
    '```mermaid',
    'flowchart TD',
    'goal["目标确认"] --> discuss["讨论取舍"]',
    'discuss --> review["逐项核对"]',
    'review --> wait["等待收口（当前位置：等待用户同意）"]',
    'wait -->|用户同意后| plan["计划目标"]',
]


READ_ONLY_RECORD = {'read_only_source': '用户要求本次只读，不写任务摘要'}


def delivery_event(source):
    return dict(kind='message', source=source, product='构建1')


def observed_evidence(source='测试工具原始输出'):
    return {'kind': 'tool', 'source': source, 'subject': '样例构建 1',
            'action': '运行样例输入', 'product': '构建1', 'result': 'pass',
            'observed': '样例输入返回了约定结果'}


def before_execution_confirmation(current):
    previous = copy.deepcopy(current)
    previous['phase'] = 'goals'
    previous['gates']['execution'] = None
    previous.pop('execution_scope', None)
    return previous


def reviewed_coverage(checkpoint):
    checkpoint['discussion_coverage'] = {
        'scope_ref': controller.discussion_scope(checkpoint),
        'source': '测试中主控复盘了原始目标和当前来源',
        'findings': '已对照本用例逐项要求、实现路径、例外和验法',
    }
    return checkpoint


def state(**updates):
    value = {'task_id': 'task-a', 'phase': 'discussion', 'status': 'continue',
             'next_action': '继续讨论未决事项', 'decisions': [{'id': 'd1', 'subject': '范围', 'status': 'pending'}],
             'gates': {'plan': None, 'goals': None, 'execution': None, 'subagents': None},
             'plan': {'presented': False}, 'coverage_checked': True, 'plan_requested': True, 'plan_request_source': '用户明确要求计划'}
    value.update(updates)
    if value['status'] == 'complete':
        value.setdefault('current_product', '构建1')
        if isinstance(value.get('completion_evidence'), str):
            value['completion_evidence'] = delivery_event(value['completion_evidence'])
    if 'gates' in updates and 'subagents' not in value['gates']:
        value['gates'] = dict(value['gates'], subagents='测试中的用户明确选择')
    if isinstance(value.get('goals'), dict) and value['goals'].get('presented') is True:
        value['goals'] = dict(value['goals'])
        value['goals'].setdefault('included', [{
            'id': 'G1',
            'kind': 'changed',
            'criterion': '测试约定的目标',
            'source': '测试需求',
        }])
        value['goals'].setdefault('excluded', [])
        value['goals'].setdefault('evidence_map', {'G1': [observed_evidence()]})
        value.setdefault('goal_scope_baseline', {
            'included': copy.deepcopy(value['goals']['included']),
            'excluded': copy.deepcopy(value['goals']['excluded']),
        })
    if (isinstance(value.get('plan'), dict) and isinstance(value.get('goals'), dict) and
            value['plan'].get('presented') is True and value['goals'].get('presented') is True):
        shared = (value['plan'].get('presentation_id') or
                  value['goals'].get('presentation_id') or
                  value['plan'].get('evidence'))
        if isinstance(shared, str) and shared.strip():
            value['plan'] = dict(value['plan'], presentation_id=shared)
            value['goals'] = dict(value['goals'], presentation_id=shared)
    if isinstance(value.get('plan'), dict) and value['plan'].get('presented') is True:
        value['plan'] = dict(value['plan'])
        value['plan'].setdefault('steps', [{
            'id': 'S1',
            'action': '测试计划步骤',
            'status': 'done' if value.get('phase') in ('execution', 'verification', 'review') else 'pending',
            'evidence': '测试步骤结果' if value.get('phase') in ('execution', 'verification', 'review') else None,
        }])
    if (value.get('status') == 'complete' and isinstance(value.get('goals'), dict) and
            value['goals'].get('presented') is True):
        included = value['goals'].get('included', [])
        included_ids = [
            item.get('id') for item in included
            if isinstance(item, dict) and isinstance(item.get('id'), str)
        ] if isinstance(included, list) else []
        evidence_map = value['goals'].get('evidence_map')
        evidence_map = evidence_map if isinstance(evidence_map, dict) else {}
        unverified_ids = {
            item.get('id') for item in value.get('unverified_goals', [])
            if isinstance(item, dict) and isinstance(item.get('id'), str)
        }
        value.setdefault('completion_report', {
            'verified_goal_ids': [ident for ident in included_ids if evidence_map.get(ident) and ident not in unverified_ids],
            'unverified_goal_ids': [ident for ident in included_ids if ident in unverified_ids],
        })
    if value.get('phase') in ('execution', 'verification', 'review'):
        value.setdefault('analysis_complete', True)
        value.setdefault('analysis_evidence', '测试分析结果')
        value.setdefault('discussion_closed', True)
        value.setdefault('discussion_closure_source', '测试讨论闭合')
        value.setdefault('execution_scope', {
            'allowed_paths': ['test'],
            'allowed_actions': ['测试计划步骤'],
            'source': '测试执行授权',
        })
        if isinstance(value['execution_scope'], dict):
            value['execution_scope'].setdefault('actions_reviewed', True)
            value['execution_scope'].setdefault('subagent_policy', {
                'execution': 'disabled', 'review': 'disabled',
            })
        if 'authorization_evidence' not in value:
            authorization_fixture(value)
        value.setdefault('execution_begun', True)
        value.setdefault('execution_receipt', 'test-execution-receipt')
        value.setdefault('goal_tracking_mode', 'conversation')
        value.setdefault('goal_tracking_source', '测试计划工具条目')
        value.setdefault('goal_tracking_confirmation_source', '测试用户确认跟踪方式')
        value.setdefault('goal_tracking_fallback_reason', '测试宿主无 Goal 工具')
        value.setdefault('goal_tracking_fallback_evidence', '测试工具能力证据')
        if isinstance(value.get('goals'), dict):
            value['goals'].setdefault('local_goal_id', 'local:test')
    tracking_fixture(value)
    if value.get('phase') in ('verification', 'review') and value.get('execution_occurred') is False:
        value.setdefault('read_only', True)
    if value.get('local_only') is True:
        value.setdefault('local_only_source', '用户明确要求本轮局部任务')
        if value.get('phase') != 'execution':
            value.setdefault('local_only_read_only', True)
    if value.get('execution_begun') is True and value.get('execution_receipt') in (None, 'test-execution-receipt'):
        value['execution_receipt'] = controller.execution_receipt(value)
    if (value.get('status') == 'complete' and
            value.get('completion_basis') == 'user_requested' and
            isinstance(value.get('plan'), dict)):
        steps = value['plan'].get('steps')
        if isinstance(steps, list):
            unfinished = [step for step in steps if isinstance(step, dict) and step.get('status') != 'done']
            if unfinished:
                value.setdefault('unverified_plan_steps', [{
                    'id': step.get('id'),
                    'action': step.get('action'),
                    'reason': '测试未完成',
                    'impact': '测试范围未覆盖',
                } for step in unfinished])
    return reviewed_coverage(value) if value['coverage_checked'] else value


DISCUSSION_QUESTION = '助手发出的讨论收口问题'


def wait_for_discussion_transition(s):
    return dict(s, phase='discussion', status='wait_user', wait_reason='等待用户收口答复',
                wait_evidence=DISCUSSION_QUESTION,
                discussion_closure_question_source=DISCUSSION_QUESTION)


def confirm_discussion_transition(s):
    s.update(
        discussion_closed=True,
        discussion_closure_question_source=DISCUSSION_QUESTION,
        discussion_closure_source='用户答复同意展示计划和目标',
    )
    return s


def tracking_fixture(s):
    goal = s.get('goal_tracking_mode')
    if goal not in ('host', 'markdown', 'conversation'):
        return
    try:
        readback = controller.tracking_snapshot(s)
    except ValueError:
        return  # Some negative cases deliberately omit the plan or goals.
    mode = s.setdefault('plan_tracking_mode', 'plan')
    checks = ([] if goal == 'host' else ['host']) + ([] if mode == 'plan' else ['plan'])
    if 'conversation' in (goal, mode) or (goal, mode) == ('host', 'plan'):
        checks.append('markdown')
    s['tracking_checks'] = [dict(mode=name, source='工具及权限查询', result='restricted',
                                 reason='当前环境受限', index=0)
                            for name in checks]
    if goal != 'host':
        s['tracking_checks'][0]['goal_evidence'] = dict(
            kind='restriction', authority='host', scope='native_goal_unavailable',
            context_id=os.environ.get('CODEX_THREAD_ID') or 'T1', event_id='host-capabilities-1',
            restriction='测试宿主声明不支持独立目标管理')
        s['goal_fallback_check_index'] = 1
        s['goal_fallback_receipt'] = controller.goal_fallback_receipt(s)
    else:
        s.pop('goal_fallback_check_index', None)
        s.pop('goal_fallback_receipt', None)
        if 'native_goal_request_source' not in s:
            s.pop('goal_plan_start', None)
    index = s.get('tracking_receipt', {}).get('index', 3) + 1
    s['tracking_receipt'] = dict(mode=mode, source=f'实际更新或展示 #{index}', index=index,
                                 readback=readback, message=controller.tracking_list(readback))
    if mode == 'plan':
        s['tracking_receipt']['tool_receipt'] = '计划工具更新成功'
    if goal != 'host':
        s.setdefault('goal_plan_start', dict(index=index, source=s['tracking_receipt']['source']))
        if isinstance(s.get('tracking_transfer'), dict) and 'notice_index' not in s['goal_plan_start']:
            s['goal_plan_start']['notice_index'] = s['tracking_transfer']['notice_index']


def refresh_execution(s):
    """Recompute the receipt after a test changes an authorization field."""
    if s.get('phase') in ('execution', 'verification', 'review'):
        if isinstance(s.get('goals'), dict):
            if s.get('goal_tracking_mode') in ('plan', 'conversation'):
                s['goals'].setdefault('local_goal_id', 'local:test')
        tracking_fixture(s)
        if s.get('execution_begun') is True:
            s['execution_receipt'] = controller.execution_receipt(s)
    return s


def semantic_review(kind, decision_id=None, reviewer='main', status='pass', checks=None):
    defaults = {
        'decision': {
            'target_is_current': True,
            'source_meaning_preserved': True,
            'not_already_decided': True,
            'not_delegated': True,
            'answerable_now': True,
            'single_question': True,
            'no_trailing_content': True,
            'incomplete_plan_delivered': True,
        },
        'plan_transition': {
            'transition_intent': True,
            'source_meaning_preserved': True,
            'requirements_covered': True,
            'no_new_material_choices': True,
            'no_blocking_pending_decisions': True,
            'single_question': True,
            'no_trailing_content': True,
        },
        'waived': {
            'waiver_source_is_explicit': True,
            'no_user_question': True,
            'no_trailing_content': True,
        },
        'tool_wait': {
            'tool_wait_is_current': True,
            'no_blocking_pending_decisions': True,
            'no_user_question': True,
        },
        'discussion_report': {
            'result_delivered': True,
            'stage_limit_preserved': True,
            'no_available_work': True,
            'no_user_question': True,
        },
    }
    result = {
        'reviewer': reviewer,
        'status': status,
        'target': kind,
        'source': '测试语义复核',
        'checks': dict(defaults[kind] if checks is None else checks),
    }
    if decision_id is not None:
        result['decision_id'] = decision_id
        result['question_basis'] = {
            'behavior_scope': '从第二个入口恢复已有编辑记录',
            'source': '原始需求第 2 节',
            'observed_behavior': {
                'scope': '从第二个入口恢复已有编辑记录',
                'result': None,
                'implementation': {'unavailable_reason': '测试中的第二个入口是新设计，尚未实现'},
            },
            'decision_trigger': {'kind': 'unresolved_requirement', 'source': '需求仅规定第一个入口'},
            'requirement_source': '用户要求中断后可恢复进度',
            'remaining_choice': '是否允许从第二个入口恢复，影响用户恢复编辑的方式',
        }
    if reviewer == 'independent':
        result['review_id'] = 'review-test'
        result['authorization_source'] = '测试授权'
    return result


def handoff(kind, decision_id=None, review=None, **review_updates):
    value = {'kind': kind}
    if decision_id is not None:
        value['decision_id'] = decision_id
    if kind == 'plan_transition':
        value['choice_basis'] = {'no_material_choice_reason': '此用例的交付和执行方式均已限定'}
    if kind == 'plan_transition':
        review_updates.setdefault('reviewer', 'independent')
    value['semantic_review'] = review or semantic_review(kind, decision_id, **review_updates)
    return value


def bind_review(reply, review):
    result = copy.deepcopy(review)
    result.setdefault('actual_reply_reviewed', True)
    return result


def final_payload(payload):
    result = copy.deepcopy(payload)
    review = (result.get('discussion_handoff') or {}).get('semantic_review')
    if isinstance(result.get('draft_reply'), str) and isinstance(review, dict):
        result['discussion_handoff']['semantic_review'] = bind_review(result['draft_reply'], review)
    return result


def discussion_errors(checkpoint, reply, handoff, **kwargs):
    payload = final_payload({'draft_reply': reply, 'discussion_handoff': handoff})
    return controller.validate_discussion_final(checkpoint, reply, payload['discussion_handoff'], **kwargs)


def plan_review(reply, **checks):
    return bind_review(reply, {'reviewer': 'main', 'status': 'pass', 'target': 'formal_plan',
                               'source': '测试复核完整计划与原始要求',
                               'checks': {'coverage_complete': True, 'conditions_and_results_match': True,
                                          'no_scope_drift': True, **checks}})


def authorization_review(reply, options, **checks):
    return bind_review(reply, {'reviewer': 'main', 'status': 'pass', 'target': 'authorization_options',
                               'source': '测试对照实际选项和完整正文', 'authorization_options': options,
                               'checks': {'options_match_text': True, 'authorization_boundary_preserved': True,
                                          **checks}})


def authorization_fixture(checkpoint):
    gates = checkpoint.get('gates', {})
    review = checkpoint.get('execution_scope', {}).get('subagent_policy', {}).get('review', 'disabled')
    for gate, decision in (('execution', 'start'), ('subagents', review)):
        if gates.get(gate):
            checkpoint.setdefault('authorization_evidence', {})[gate] = {
                'source': gates[gate], 'answer': '测试用户选定授权和收尾复核', 'decision': decision,
            }
    return checkpoint


def interruption(**updates):
    frame = {'id':'temp-1', 'request':'查找官网证据', 'source':'用户新请求',
             'status':'continue', 'next_action':'查询官网'}
    frame.update(updates)
    return frame


class AssuranceTests(unittest.TestCase):
    def completed(self):
        return state(phase='execution', status='complete', decisions=[],
                     plan={'presented': True, 'evidence': '计划'},
                     goals={'presented': True, 'evidence': '目标'},
                     gates=dict(plan='确认计划', goals='确认目标', execution='开工', subagents='不复核'),
                     completion_evidence='交付记录')

    def test_condition_coverage_product_and_failure(self):
        s = self.completed()
        g = s['goals']
        g['included'][0]['conditions'] = {'A': '能打开', 'B': '可保存'}
        s['goal_scope_baseline']['included'] = copy.deepcopy(g['included'])
        refresh_execution(s)
        row = g['evidence_map']['G1'][0]
        for ids in (None, ['A'], ['A', 'B', 'extra'], ['A', 'B', 'B']):
            row['condition_ids'] = ids
            self.assertEqual('repair_state', controller.route(s)['action'])
        row['condition_ids'] = ['A', 'B']
        self.assertEqual('complete', controller.route(s)['action'])
        for change in (dict(result='failed'), dict(result='unverified'), dict(product='旧版'),
                       dict(action=''), dict(result=None)):
            g['evidence_map']['G1'] = [row, dict(row, **change)]
            self.assertEqual('repair_state', controller.route(s)['action'])
        s.update(completion_basis='user_requested', completion_request_source='用户要求收尾')
        self.assertIn('user requested completion must record unverified goals: G1', controller.validate(s))

    def test_review_required_and_enabled(self):
        s = self.completed()
        scope = s['execution_scope']
        scope['subagent_policy']['review'] = 'enabled'
        authorization_fixture(s)
        refresh_execution(s)
        self.assertEqual('repair_state', controller.route(s)['action'])
        review = dict(reviewer='独立审查者', source='报告', coverage='变更及关联代码',
                      product='构建1', open_issues=[], result='pass')
        for change in (dict(result='failed'), dict(result='incomplete'), dict(open_issues=['P1']),
                       dict(reviewer='main'), dict(product='旧版'), dict(coverage='')):
            s['independent_review_evidence'] = dict(review, **change)
            self.assertEqual('repair_state', controller.route(s)['action'])
        s['independent_review_evidence'] = dict(review, reviewer='main', result='main_fallback_pass',
                                                unavailable_source='宿主不可用回执')
        self.assertEqual('complete', controller.route(s)['action'])
        scope['independent_review_required_source'] = '项目规定'
        refresh_execution(s)
        self.assertEqual('repair_state', controller.route(s)['action'])
        s['independent_review_evidence'] = dict(review, operation_id='rev')
        self.assertEqual('repair_state', controller.route(s)['action'])
        s['operations'] = [dict(id='rev', reference='工具', status='succeeded', evidence='报告',
                                side_effect=False, blocks_next=True, reviewer='独立审查者',
                                product='构建1', review_result='pass',
                                review_checks=[dict(goal_id='G1', condition_id='G1',
                                                    sources=['测试工具原始输出'], result='pass')])]
        self.assertEqual('complete', controller.route(s)['action'])
        old = copy.deepcopy(s)
        s['independent_review_evidence']['source'] = '旧版失败报告'
        self.assertEqual('repair_state', controller.route(s)['action'])
        s['operations'][0]['evidence'] = '旧版失败报告'
        self.assertIn('retain the recorded review result: rev', controller.validate_transition(old, s))

    def reviewed(self):
        s = self.completed()
        s['gates']['subagents'] = '确认独立审查'
        s['execution_scope']['subagent_policy']['review'] = 'enabled'
        authorization_fixture(s)
        g = s['goals']
        g['included'][0]['conditions'] = {'A': '能打开', 'B': '可保存'}
        g['evidence_map']['G1'] = [dict(observed_evidence(k), condition_ids=[k]) for k in ('A', 'B')]
        s['goal_scope_baseline']['included'] = copy.deepcopy(g['included'])
        refresh_execution(s)
        s['independent_review_evidence'] = dict(operation_id='rev', reviewer='审查员', product='构建1',
                                                source='原报告', coverage='打开和保存', open_issues=[], result='pass')
        s['operations'] = [dict(id='rev', reference='调用', status='succeeded', evidence='原报告',
                                side_effect=False, blocks_next=True, reviewer='审查员', product='构建1',
                                review_result='pass', review_checks=[
                                    dict(goal_id='G1', condition_id=k, sources=[k], result='pass')
                                    for k in ('A', 'B')])]
        return s

    def test_review_each_condition_and_source(self):
        s = self.reviewed()
        self.assertEqual('complete', controller.route(s)['action'])
        op = s['operations'][0]
        first, second = op.pop('review_checks')
        self.assertEqual('repair_state', controller.route(s)['action'])
        for rows in ([], [first], [first, first], [first, second, second],
                     [first, dict(second, goal_id='G2')], [first, dict(second, condition_id='C')],
                     [first, dict(second, sources=['A'])], [first, dict(second, sources=['B','B'])],
                     [first, dict(second, result='incomplete')], [first, dict(second, result='failed')]):
            with self.subTest(rows=rows):
                op['review_checks'] = rows
                self.assertEqual('repair_state', controller.route(s)['action'])
        op['review_checks'] = [first, second]
        old = copy.deepcopy(s)
        s['goals']['evidence_map']['G1'][1]['source'] = '补证'
        self.assertEqual('repair_state', controller.route(s)['action'])
        second['sources'] = ['补证']
        self.assertIn('retain the recorded review result: rev', controller.validate_transition(old, s))

    def test_targeted_review_reuses_only_resolved_checks(self):
        s = self.reviewed()
        op = s['operations'][0]
        first, second = op['review_checks']
        s['operations'].append(dict(op, id='original', reference='第一轮调用', review_result='incomplete', evidence='第一轮',
                                    review_checks=[first, dict(second, result='incomplete')]))
        op['review_checks'] = [second]
        link = dict(operation_id='original', goal_id='G1', condition_id='A', basis='同版仅补保存证据')
        s['independent_review_evidence']['reused_checks'] = [link]
        self.assertEqual('complete', controller.route(s)['action'])
        for change in (dict(basis=''), dict(operation_id='rev'), dict(operation_id='missing')):
            s['independent_review_evidence']['reused_checks'] = [dict(link, **change)]
            self.assertEqual('repair_state', controller.route(s)['action'])
        op['review_checks'] = [first]
        s['independent_review_evidence']['reused_checks'] = [dict(link, condition_id='B')]
        self.assertEqual('repair_state', controller.route(s)['action'])

    def test_content_preview_needs_actual_deferred_event(self):
        for event in ('user', 'delivery'):
            s = self.reviewed()
            check = s['operations'][0]['review_checks'][1]
            check.update(sources=[], pending=event, preview_source='已审待交付内容')
            self.assertEqual('repair_state', controller.route(s)['action'])
            record = s['goals']['evidence_map']['G1'][1]
            if event == 'user':
                record.update(kind='user', source='当前用户回复')
            else:
                record.update(source=s['completion_evidence']['source'])
            self.assertEqual('complete', controller.route(s)['action'])
            record['product'] = '旧版'
            self.assertEqual('repair_state', controller.route(s)['action'])

    def test_explicit_code_only_preserves_main_evidence_requirement(self):
        s = self.reviewed()
        op = s['operations'][0]
        del op['review_checks']
        op['code_only_source'] = s['gates']['subagents']
        self.assertEqual('repair_state', controller.route(s)['action'])
        policy = s['execution_scope']['subagent_policy']
        policy['restriction'] = '只读'
        self.assertEqual('repair_state', controller.route(s)['action'])
        policy.update(restriction='原选项仅审代码', code_only_source=s['gates']['subagents'])
        self.assertEqual('repair_state', controller.route(s)['action'])
        refresh_execution(s)
        self.assertEqual('complete', controller.route(s)['action'])
        s['goals']['evidence_map']['G1'].pop()
        self.assertEqual('repair_state', controller.route(s)['action'])

    def test_review_report_cannot_restrict_its_own_authorization(self):
        s = self.reviewed()
        op = s['operations'][0]
        op.pop('review_checks')
        op.update(code_only_source=s['gates']['subagents'], original_option_source='未关联选项',
                  coverage_recovery_source=op['evidence'])
        self.assertEqual('repair_state', controller.route(s)['action'])
        policy = s['execution_scope']['subagent_policy']
        policy.update(code_only_source=s['gates']['subagents'], restriction='仅审代码')
        refresh_execution(s)
        self.assertEqual('complete', controller.route(s)['action'])
        policy['restriction'] = '只审证据'
        self.assertEqual('repair_state', controller.route(s)['action'])

    def test_review_subset_requires_bound_conditions_and_all_main_evidence(self):
        s = self.reviewed()
        policy = s['execution_scope']['subagent_policy']
        policy.update(restriction='只授权 A', review_conditions={'G1': ['A']})
        refresh_execution(s)
        self.assertEqual('repair_state', controller.route(s)['action'])
        s['operations'][0]['review_checks'].pop()
        self.assertEqual('complete', controller.route(s)['action'])
        for invalid in ({}, {'G1': []}, {'G1': ['C']}, {'G2': ['A']}, {'G1': ['A', 'A']}):
            bad = copy.deepcopy(s)
            bad['execution_scope']['subagent_policy']['review_conditions'] = invalid
            refresh_execution(bad)
            self.assertEqual('repair_state', controller.route(bad)['action'])
        s['goals']['evidence_map']['G1'].pop()
        self.assertEqual('repair_state', controller.route(s)['action'])

    def test_preview_retains_existing_user_observations_on_targeted_followup(self):
        s = self.reviewed()
        op = s['operations'][0]
        a, b = op['review_checks']
        a.update(pending='user', preview_source='预审内容')
        records = s['goals']['evidence_map']['G1']
        records[0]['kind'] = 'user'
        records.append(dict(records[0], source='后到反馈'))
        self.assertEqual('complete', controller.route(s)['action'])
        a['sources'] = []
        self.assertEqual('repair_state', controller.route(s)['action'])
        a['sources'] = ['A']
        s['operations'].append(dict(op, id='first', reference='初审', evidence='初审报告',
                                    review_result='incomplete', review_checks=[a, dict(b, result='incomplete')]))
        op['review_checks'] = [b]
        s['independent_review_evidence']['reused_checks'] = [
            dict(operation_id='first', goal_id='G1', condition_id='A', basis='同版用户验收已收到')]
        self.assertEqual('complete', controller.route(s)['action'])
        records.pop()
        self.assertEqual('repair_state', controller.route(s)['action'])

    def test_multiple_observations_after_same_preview(self):
        s = self.reviewed()
        row = s['operations'][0]['review_checks'][0]
        row.update(pending='user', preview_source='预审内容', sources=[])
        records = s['goals']['evidence_map']['G1']
        records[0].update(kind='user', source='反馈1')
        records.append(dict(records[0], observed='第二项观察'))
        self.assertEqual('complete', controller.route(s)['action'])
        records[0]['after_review'] = 'rev'
        records[-1].update(source='反馈2', after_review='rev')
        self.assertEqual('complete', controller.route(s)['action'])
        for change in (dict(after_review='wrong'), dict(kind='tool'), dict(product='旧版')):
            bad = copy.deepcopy(s)
            bad['goals']['evidence_map']['G1'][-1].update(change)
            self.assertEqual('repair_state', controller.route(bad)['action'])

    def test_existing_report_can_be_indexed_once_at_original_source(self):
        for code_only in (True, False):
            s = self.reviewed()
            op = s['operations'][0]
            checks = op.pop('review_checks')
            if code_only:
                s['execution_scope']['subagent_policy'].update(
                    code_only_source=s['gates']['subagents'], restriction='旧选项第1项仅审代码')
                proof = dict(task_id=s['task_id'], begin_source='原开工', grant_and_progress_verified=True,
                             original_option_source='旧选项第1项', selection_source=s['gates']['subagents'])
                previous = dict(s, status='continue', phase='review', execution_occurred=True)
                for bad in (dict(proof, selection_source='其他授权'), dict(proof, original_option_source='')):
                    self.assertFalse(controller.recover_receipt(previous, bad)['ok'])
                result = controller.recover_receipt(previous, proof)
                self.assertTrue(result['ok'], result)
                self.assertFalse(controller.recover_receipt(result['state'], proof)['ok'])
                s['execution_receipt'] = result['state']['execution_receipt']
            old = copy.deepcopy(s)
            if code_only:
                op.update(code_only_source=s['gates']['subagents'])
            else:
                op.update(review_checks=checks)
            op['coverage_recovery_source'] = '无关来源'
            self.assertIn('retain the recorded review result: rev', controller.validate_transition(old, s))
            op['coverage_recovery_source'] = op['evidence']
            self.assertEqual([], controller.validate_transition(old, s))
            self.assertEqual('complete', controller.route(s)['action'])
            recovered = copy.deepcopy(s)
            op['coverage_recovery_source'] = '覆盖历史'
            self.assertIn('retain the recorded review result: rev', controller.validate_transition(recovered, s))

    def test_legacy_conditions_and_shared_observation_require_both_checks(self):
        s = self.reviewed()
        g = s['goals']
        g['evidence_conditions'] = {'G1': g['included'][0].pop('conditions')}
        s['goal_scope_baseline']['included'] = copy.deepcopy(g['included'])
        refresh_execution(s)
        g['evidence_map']['G1'] = [dict(observed_evidence('共用记录'), condition_ids=['A', 'B'])]
        checks = s['operations'][0]['review_checks']
        for check in checks:
            check['sources'] = ['共用记录']
        self.assertEqual('complete', controller.route(s)['action'])
        checks.pop()
        self.assertEqual('repair_state', controller.route(s)['action'])

    def test_review_requirement_and_user_close(self):
        s = self.completed()
        old = dict(s, independent_review_required_source='必须独审')
        self.assertTrue(any('mandatory review' in e for e in controller.validate_transition(old, s)))
        s['execution_scope']['subagent_policy']['review'] = 'enabled'
        authorization_fixture(s)
        refresh_execution(s)
        s.update(completion_basis='user_requested', completion_request_source='到这里结束')
        self.assertEqual('repair_state', controller.route(s)['action'])
        s['review_gap_source'] = '已告知未独审'
        self.assertEqual('complete', controller.route(s)['action'])
        s['independent_review_required_source'] = '必须独审'
        self.assertEqual('repair_state', controller.route(s)['action'])

    def test_legacy_goal_condition_recovery(self):
        s = self.completed()
        old = copy.deepcopy(s)
        s['goals']['evidence_conditions'] = {'G1':{'A':'表头','B':'行数'}}
        row = s['goals']['evidence_map']['G1'][0]
        row['condition_ids'] = ['A']
        self.assertEqual('repair_state', controller.route(s)['action'])
        row['condition_ids'].append('B')
        self.assertEqual('complete', controller.route(s)['action'])
        self.assertEqual([], controller.validate_transition(old, s))
        self.assertTrue(controller.validate_transition(s, old))
        self.assertEqual(controller.execution_receipt(s), old['execution_receipt'])

    def test_coverage_links_and_wording(self):
        s = self.completed()
        s['confirmed_requirements'] = [{'id': 'R1'}, {'id': 'R2'}]
        row = dict(source='已确认要求', trigger='提交', expected='有回执',
                   requirement_ids=['R1'], step_ids=['S1'], goal_ids=['G1'])
        self.assertIn('plan_coverage missing requirement R2', controller.validate_plan_coverage([row], s))
        row['requirement_ids'].append('R2')
        self.assertEqual([], controller.validate_plan_coverage([row], s))
        for field in ('step_ids', 'goal_ids'):
            self.assertTrue(controller.validate_plan_coverage([dict(row, **{field:['other']})], s))
        review = plan_review('提交后获取回执。')
        self.assertTrue(controller.review_matches_draft('提交后获取回执', review))
        for invalid in (False, None, 1):
            self.assertFalse(controller.review_matches_draft('提交后获取回执',
                                                             dict(review, actual_reply_reviewed=invalid)))

    def test_delivery_event_and_cross_phase_progress(self):
        s = self.completed()
        for invalid in ('生成日志', dict(kind='artifact', source='写文件', product='构建1'),
                        dict(delivery_event('旧交付'), product='旧版')):
            candidate = dict(s, completion_evidence=invalid)
            self.assertIn('completion evidence required', controller.validate(candidate))
        previous = copy.deepcopy(s)
        previous.update(status='continue', phase='verification', execution_occurred=True)
        previous['plan']['steps'][0].update(status='pending', evidence=None)
        current = dict(s, phase='review', execution_occurred=True)
        self.assertIn('plan step can become done only from in_progress',
                      controller.validate_transition(previous, current))
        previous['plan']['steps'][0]['status'] = 'in_progress'
        self.assertEqual([], controller.validate_transition(previous, current))

    def test_action_id_binding(self):
        s = self.completed()
        s['execution_scope'].update(allowed_actions=['S1'], step_actions={'S1':'测试计划步骤'})
        refresh_execution(s)
        self.assertEqual([], controller.validate(s))
        old = copy.deepcopy(s)
        s['plan']['steps'][0]['action'] = '测试计划步骤。'
        s['goals']['included'][0]['criterion'] += '。'
        tracking_fixture(s)
        self.assertEqual([], controller.validate_transition(old, s))
        self.assertEqual([], controller.validate(s))
        s['plan']['steps'][0].update(action='替换业务动作', meaning_revision='新的操作要求')
        self.assertTrue(controller.validate_transition(old, s))
        self.assertTrue(controller.validate(s))
        s['execution_scope']['step_actions'] = {'other': '替换业务动作'}
        self.assertTrue(any('step_actions' in e for e in controller.validate(s)))

    def test_host_equivalence_binds_actual_rows_and_goals(self):
        items = [dict(id='G1',criterion='打开'), dict(id='G2',criterion='保存')]
        s = dict(goals=dict(included=items))
        self.assertEqual('G1：打开\nG2：保存', controller.host_draft(s)['aggregate'])
        for kind, mapping in [('aggregate', {'h':['G1','G2']}), ('task_list', {'h':['G1'], 'j':['G2']})]:
            rows = [dict(host_id=k, objective='任务 '+','.join(ids)) for k, ids in mapping.items()]
            s.update(goal_tracking_host_kind=kind, goal_tracking_host_readback=rows)
            s['host_review'] = dict(result='equivalent', differences='任务标题', mapping=mapping, conflicts=[])
            # Use actual equivalent descriptions, not an ID-only summary.
            for row in rows:
                row['objective'] = '任务 ' + '、'.join(controller.host_draft(s)['task_list'][i] for i in mapping[row['host_id']])
            original = rows[0]['objective']
            self.assertTrue(controller.host_objectives_match(s, 'h'))
            rows[0]['objective'] += '不保存'
            s['host_review']['result'] = 'conflict'
            self.assertFalse(controller.host_objectives_match(s, 'h'))
            rows[0]['objective'] = original
            s['host_review']['result'] = 'equivalent'
            s['host_review']['conflicts'] = ['额外限制']
            self.assertFalse(controller.host_objectives_match(s, 'h'))
            s['host_review']['conflicts'] = []
            mapping['h'] = ['G2']
            self.assertFalse(controller.host_objectives_match(s, 'h'))


class ControlTests(unittest.TestCase):
    def test_subagent_policy_modes_are_distinct_and_bound_to_execution_receipt(self):
        s = state(phase='execution', decisions=[],
                  plan={'presented': True, 'evidence': '计划消息'},
                  goals={'presented': True, 'evidence': '目标消息'},
                  gates={'plan': '计划确认', 'goals': '目标确认', 'execution': '执行确认'})
        scope = s['execution_scope']
        scope.pop('subagent_policy')
        refresh_execution(s)
        self.assertFalse(controller.validate(s))
        missing = copy.deepcopy(s)
        missing['execution_begun'] = False
        missing.pop('execution_receipt')
        result = controller.begin_execution(missing, before_execution_confirmation(missing))
        self.assertIn('begin requires execution_scope.subagent_policy', result['errors'])
        scope['subagent_policy'] = {'execution': 'as_needed', 'review': 'disabled'}
        self.assertIn('execution_receipt does not match current authorization', controller.validate(s))
        refresh_execution(s)
        self.assertFalse(controller.validate(s))
        scope['subagent_policy']['review'] = 'enabled'
        self.assertIn('execution_receipt does not match current authorization', controller.validate(s))
        refresh_execution(s)
        self.assertFalse(controller.validate(s))
        scope['subagent_policy']['execution'] = 'invalid'
        self.assertIn('execution_scope.subagent_policy requires execution and review modes',
                      controller.validate(s))

    def test_execution_requires_scope_and_subagent_evidence(self):
        s = state(phase='execution', decisions=[], plan={'presented': True, 'evidence': '计划消息'},
                  goals={'presented': True, 'evidence': '目标消息'},
                  gates={'plan': '用户第 2 轮', 'goals': '用户第 2 轮', 'execution': None})
        self.assertIn('execution evidence required for execution or later', controller.validate(s))
        s['gates']['execution'] = '用户第 2 轮'
        refresh_execution(s)
        self.assertEqual([], controller.validate(s))
        s['gates'].pop('subagents')
        self.assertIn('subagents evidence required for execution or later', controller.validate(s))
        s['gates']['subagents'] = '用户选择不启用子代理'
        refresh_execution(s)
        self.assertEqual([], controller.validate(s))

    def test_read_only_operation_check_does_not_require_subagent_setting(self):
        s = state(phase='execution', decisions=[], plan={'presented': True, 'evidence': '计划消息'},
                  goals={'presented': True, 'evidence': '目标消息'},
                  gates={'plan': '计划确认', 'goals': '目标确认', 'execution': None, 'subagents': None},
                  operations=[{'id': 'op1', 'reference': '原作业', 'status': 'unknown',
                               'side_effect': True, 'blocks_next': True}])
        self.assertEqual('check_operation', controller.route(s)['action'])

    def test_waiting_read_only_check_does_not_release_business_write(self):
        s = state(phase='execution', status='wait_tool', wait_reason='等待原作业', decisions=[],
                  plan={'presented': True, 'evidence': '计划消息'},
                  goals={'presented': True, 'evidence': '目标消息'},
                  gates={'plan': '计划确认', 'goals': '目标确认', 'execution': None, 'subagents': None},
                  independent_action='修改业务文件',
                  operations=[{'id': 'op1', 'reference': '原作业', 'status': 'unknown',
                               'side_effect': True, 'blocks_next': False, 'independent_of_wait': True}])
        result = controller.route(s)
        self.assertEqual('wait_tool', result['action'])
        self.assertEqual(['原作业'], result['independent_checks'])
        self.assertNotIn('independent_action', result)
        s['gates'].update(execution='用户授权范围', subagents='用户选择不开启')
        s['plan']['steps'][0]['action'] = '修改业务文件'
        s['execution_scope']['allowed_actions'] = ['修改业务文件']
        refresh_execution(s)
        for status in ('wait_tool', 'wait_user'):
            with self.subTest(status=status):
                s.update(status=status, wait_evidence='已发出的等待问题')
                result = controller.route(s)
                self.assertEqual(status, result['action'])
                self.assertEqual(['原作业'], result['independent_checks'])
                self.assertNotIn('independent_action', result)

    def test_read_only_verification_keeps_independent_action_without_execution_gates(self):
        s = state(phase='verification', status='wait_user', wait_reason='等待设备反馈',
                  wait_evidence='已展示验收问题', execution_occurred=False, decisions=[],
                  plan={'presented': True, 'evidence': '计划消息'},
                  independent_action='只读核对现有材料',
                  independent_action_read_only=True, independent_action_reviewed=True,
                  read_only_scope={'allowed_actions': ['只读核对现有材料'], 'source': '用户只读要求'},
                  gates={'plan': None, 'goals': None, 'execution': None, 'subagents': None})
        self.assertEqual('只读核对现有材料', controller.route(s)['independent_action'])

    def test_partial_and_duplicate_decisions(self):
        s = state(status='wait_user', wait_reason='等待验收决定', wait_evidence='上一条消息的验收问题', decisions=[{'id': '1', 'subject': '范围', 'status': 'decided', 'value': '用户选定范围', 'source': '用户第 2 轮'},
                                                  {'id': '2', 'subject': '验收', 'status': 'pending'}])
        self.assertEqual([], controller.validate(s))
        s['decisions'][1]['id'] = '1'
        self.assertIn('decision id missing or duplicated', controller.validate(s))

    def test_delegation_requires_a_decision_before_closure_or_execution(self):
        s = state(decisions=[{'id':'d1', 'subject':'备份策略', 'status':'delegated', 'source':'用户委托'}])
        self.assertEqual('repair_state', controller.route(s)['action'])
        self.assertIn('delegated item requires its actual value', controller.validate(s))
        s['decisions'][0]['status'] = 'pending'
        s['plan_requested'] = False
        self.assertEqual('resolve_pending', controller.route(s)['action'])
        s['decisions'][0].update(status='delegated', value='保留一份可恢复备份')
        s['plan_requested'] = True
        reviewed_coverage(s)
        self.assertEqual('request_plan_transition', controller.route(s)['action'])
        self.assertEqual('present_plan', controller.route(confirm_discussion_transition(s))['action'])
        s.update(phase='execution', plan={'presented':True, 'evidence':'计划', 'presentation_id':'委托展示'},
                 goals={'presented':True, 'evidence':'目标', 'presentation_id':'委托展示',
                        'included':[{'id':'G1','kind':'changed','criterion':'委托目标','source':'用户委托'}],
                        'excluded':[], 'evidence_map':{'G1':['委托验证']}},
                 goal_scope_baseline={'included':[{'id':'G1','kind':'changed','criterion':'委托目标','source':'用户委托'}],
                                      'excluded':[]},
                 gates={'plan':'委托方案', 'goals':'委托目标', 'execution':'执行授权', 'subagents':'用户选择不开启'})
        s['plan']['steps'] = [{'id':'S1','action':'完成委托步骤','status':'done','evidence':'委托结果'}]
        s.update(analysis_complete=True, analysis_evidence='委托分析',
                 discussion_closed=True, discussion_closure_source='委托讨论闭合',
                 execution_scope={'actions_reviewed':True,'allowed_paths':['test'],'allowed_actions':['完成委托步骤'],'source':'委托执行范围'},
                 execution_begun=True, execution_receipt='委托执行回执',
                 goal_tracking_mode='conversation', goal_tracking_source='委托计划条目',
                 goal_tracking_confirmation_source='用户委托跟踪方式',
                 goal_tracking_fallback_reason='宿主无 Goal 工具',
                 goal_tracking_fallback_evidence='委托工具能力证据')
        refresh_execution(s)
        self.assertEqual('steps_complete', controller.route(s)['action'])
        s['decisions'][0].pop('value')
        self.assertEqual('repair_state', controller.route(s)['action'])

    def test_waiting_requires_a_previously_presented_question(self):
        s = state(status='wait_user', wait_reason='等待回答')
        self.assertIn('wait_user requires reference to already presented question', controller.validate(s))
        self.assertEqual('repair_state', controller.route(s)['action'])

    def test_wait_for_authorization_and_deferred_item(self):
        self.assertEqual([], controller.validate(state(status='wait_user', wait_reason='等待执行许可', wait_evidence='上一条消息的执行许可问题', decisions=[])))
        s = state(status='complete', completion_evidence='交付回执', plan_required=False, plan_requested=False,
                  plan_waiver_source='已有成果满足用户目标',
                  goals={'presented': True, 'evidence': '已完成结果',
                         'included': [{'id':'G1','kind':'changed','criterion':'结果已交付','source':'用户目标'}],
                         'excluded': [], 'evidence_map': {'G1': [observed_evidence('交付回执')]}},
                  decisions=[{'id':'later','subject':'后续事项','status':'pending','blocks_completion':False,'nonblocking_reason':'用户同意延期且不影响本次目标'}])
        self.assertEqual([], controller.validate(s))

    def test_unpresented_plan_advances_only_after_discussion_is_ready(self):
        s = state()
        self.assertEqual('present_incomplete_plan', controller.route(s)['action'])
        s['plan'].update(draft_presented=True, draft_evidence='上一轮已发送草案', draft_for_request=s['plan_request_source'])
        self.assertEqual('resolve_pending', controller.route(s)['action'])
        s['decisions'][0].update(status='decided', value='用户选定范围', source='用户回答')
        reviewed_coverage(s)
        self.assertEqual('request_plan_transition', controller.route(s)['action'])
        s['plan_requested'] = False
        self.assertEqual('request_plan_transition', controller.route(s)['action'])
        self.assertEqual('present_plan', controller.route(confirm_discussion_transition(s))['action'])
        s.update(status='paused', wait_reason='用户暂停')
        self.assertEqual('paused', controller.route(s)['action'])

    def test_plan_request_with_pending_decision_requires_incomplete_plan_draft(self):
        s = state(decisions=[{
            'id': 'd1',
            'subject': '存储方案',
            'status': 'pending',
            'question': '你希望采用方案 A 还是方案 B？',
        }])
        self.assertEqual('present_incomplete_plan', controller.route(s)['action'])
        self.assertIn(
            'discussion final must deliver the incomplete plan draft',
            discussion_errors(
                s,
                '分析完成。\n\n你希望采用方案 A 还是方案 B？',
                handoff('decision', 'd1'),
            ),
        )
        s['plan'].update(
            draft_presented=True,
            draft_evidence='本轮已交付的缺口草案',
            draft_for_request=s['plan_request_source'],
        )
        missing_review = handoff('decision', 'd1')
        missing_review['semantic_review']['checks']['incomplete_plan_delivered'] = False
        self.assertIn(
            'discussion semantic review check failed: incomplete_plan_delivered',
            discussion_errors(
                s,
                '带缺口的讨论稿：先确认存储方案。\n\n你希望采用方案 A 还是方案 B？',
                missing_review,
            ),
        )
        self.assertEqual([], discussion_errors(
            s,
            '带缺口的讨论稿：先确认存储方案。\n\n你希望采用方案 A 还是方案 B？',
            handoff('decision', 'd1'),
        ))

    def test_discussion_after_an_answer_routes_to_next_question_or_closure(self):
        answered = {'id': 'd1', 'subject': '当前选择', 'status': 'decided', 'value': '已选择', 'source': '用户回答'}
        pending = {'id': 'd2', 'subject': '下一事项', 'status': 'pending'}
        s = state(plan_requested=False, decisions=[answered, pending], next_action='讨论下一事项')
        self.assertEqual('resolve_pending', controller.route(s)['action'])
        s['decisions'] = [answered]
        reviewed_coverage(s)
        self.assertEqual('request_plan_transition', controller.route(s)['action'])
        s.update(plan_requested=True, plan_request_source='用户要求计划')
        self.assertEqual('request_plan_transition', controller.route(s)['action'])
        s.update(status='wait_user', wait_reason='等待用户决定', wait_evidence='已展示的问题')
        self.assertEqual('wait_user', controller.route(s)['action'])

    def test_first_plan_requires_distinct_question_and_answer_sources(self):
        s = state(decisions=[], confirmed_requirements=[report_requirement()], plan_request_source='尽可能优化整个项目')
        self.assertEqual('request_plan_transition', controller.route(s)['action'])
        self.assertEqual([], discussion_errors(
            s, REPORT_SUMMARY + '\n' + CLOSURE_QUESTION, handoff('plan_transition')))

        s['discussion_closure_question_source'] = '助手已发出的收口问题'
        s.update(status='wait_user', wait_reason='等待收口答复',
                 wait_evidence=s['discussion_closure_question_source'])
        self.assertEqual('wait_user', controller.route(s)['action'])

        s.update(status='continue', phase='planning')
        s.update(discussion_closed=True, discussion_closure_source=s['discussion_closure_question_source'])
        self.assertEqual('request_plan_transition', controller.route(s)['action'])
        self.assertIn('first formal plan presentation requires confirmed discussion transition',
                      discussion_errors(s, '正式计划', None))

        s['discussion_closure_source'] = '用户答复：可以，继续'
        self.assertEqual('present_plan', controller.route(s)['action'])
        s.update(coverage_checked=False, plan_requested=False)
        self.assertEqual('check_coverage', controller.route(s)['action'])

    def test_discussion_transition_rejects_stale_question_or_changed_scope(self):
        decision = {'id': 'd1', 'subject': '平台', 'status': 'decided',
                    'value': 'Android', 'source': '用户选 Android'}
        previous = wait_for_discussion_transition(state(decisions=[decision]))
        current = confirm_discussion_transition(dict(previous, status='continue'))
        self.assertEqual([], controller.validate_transition(previous, current))
        current['decisions'] = [dict(decision, blocks_plan=True)]
        self.assertEqual([], controller.validate_transition(previous, current))
        current['discussion_closure_question_source'] = '另一次收口问题'
        self.assertIn('discussion transition answer must match the preceding question',
                      controller.validate_transition(previous, current))
        current = confirm_discussion_transition(dict(previous, status='continue', decisions=[
            dict(decision, value='Android 和 iOS', source='用户第 9 条：增加 iOS', meaning_revision='用户第 9 条'),
        ]))
        self.assertIn('discussion transition must be reconfirmed after a material change',
                      controller.validate_transition(previous, current))

    def test_active_plan_only_scope_survives_the_required_discussion_wait(self):
        initial = state(decisions=[], scope_limited=True,
                        scope_limited_source='用户只要计划和目标')
        waiting = wait_for_discussion_transition(initial)
        self.assertEqual([], controller.validate_transition(initial, waiting))
        tool_wait = dict(initial, status='wait_tool', wait_reason='等待核对材料')
        self.assertEqual([], controller.validate_transition(initial, tool_wait))
        self.assertEqual([], controller.validate_transition(tool_wait, initial))
        current = confirm_discussion_transition(dict(waiting, status='continue', phase='planning'))
        self.assertEqual([], controller.validate_transition(waiting, current))

    def test_narrowed_goal_requires_a_newly_presented_closure_question(self):
        original = wait_for_discussion_transition(state(
            goal='交付 PDF 和 Word', decisions=[], confirmed_requirements=[report_requirement()]))
        same_goal = dict(original, goal='交付 PDF 与 Word')
        self.assertEqual([], controller.validate_transition(original, same_goal))
        narrowed = dict(original, goal='只交付 PDF', goal_revision='用户第 6 条')
        error = 'discussion transition must be reconfirmed after a material change'
        self.assertIn(error, controller.validate_transition(original, narrowed))
        waiting_for_material = dict(narrowed, status='wait_tool', wait_reason='还要核对 PDF 的样本',
                                    wait_evidence='工具回执：样本查询已开始')
        self.assertIn(error, controller.validate_transition(original, waiting_for_material))
        waiting_for_material.pop('discussion_closure_question_source')
        self.assertEqual([], controller.validate_transition(original, waiting_for_material))
        no_old_handoff = dict(narrowed, status='continue')
        for key in ('wait_evidence', 'discussion_closure_question_source'):
            no_old_handoff.pop(key)
        self.assertEqual([], controller.validate_transition(original, no_old_handoff))
        reviewed_coverage(no_old_handoff)
        self.assertEqual('request_plan_transition', controller.route(no_old_handoff)['action'])

    def test_pending_discussion_transition_can_resume_after_an_interruption(self):
        s = wait_for_discussion_transition(state(decisions=[]))
        reply = '保留链接的意思是沿用原地址。\n\n是否结束讨论并展示计划和目标？'
        self.assertEqual([], discussion_errors(s, reply, handoff('plan_transition')))
        s['operations'] = [{'id': 'probe', 'reference': '已发查询', 'status': 'running',
                            'side_effect': False, 'blocks_next': False, 'independent_of_wait': True}]
        self.assertIn('discussion plan transition cannot bypass available independent work',
                      discussion_errors(s, reply, handoff('plan_transition')))
        s.pop('operations')
        s['wait_evidence'] = '另一个问题'
        self.assertIn('discussion plan transition conflicts with next action: wait_user',
                      discussion_errors(s, reply, handoff('plan_transition')))

    def test_confirmed_discussion_closure_cannot_be_asked_again_after_an_interruption(self):
        confirmed = confirm_discussion_transition(state(decisions=[]))
        repeated = wait_for_discussion_transition(confirmed)
        error = 'confirmed discussion closure cannot be presented as waiting for its answer'
        self.assertIn(error, controller.validate(repeated))
        self.assertEqual('repair_state', controller.route(repeated)['action'])

    def test_unresolved_discussion_cannot_get_final_permission_by_switching_to_planning(self):
        s = state(phase='planning')
        self.assertIn('first formal plan presentation requires confirmed discussion transition',
                      discussion_errors(s, '正式计划和验收目标', None))
        waiting = wait_for_discussion_transition(state(decisions=[]))
        self.assertIn('first formal plan presentation requires confirmed discussion transition',
                      discussion_errors(
                          dict(waiting, phase='planning'), '正式计划和验收目标', None))

    def test_scoped_incomplete_draft_must_continue_to_a_real_decision(self):
        source = '用户要求先看标明缺口的讨论稿'
        s = state(scope_limited=True, scope_limited_source=source, plan_request_source=source)
        s['decisions'][0]['question'] = '存储范围是本地还是云端？'
        reply = '讨论稿里还需要明确存储范围。'
        waived = handoff('waived')
        waived['semantic_review']['checks'].update(draft_only_scope=True, incomplete_plan_delivered=True)
        self.assertTrue(discussion_errors(s, reply, waived))
        self.assertEqual('present_incomplete_plan', controller.route(s)['action'])
        decision = s['decisions'][0]
        s['plan'].update(draft_presented=True, draft_evidence='带缺口的讨论稿', draft_for_request=source)
        self.assertEqual([], discussion_errors(
            s, reply + '\n\n' + decision['question'], handoff('decision', decision['id'])))

    def test_old_plan_does_not_close_reopened_discussion(self):
        s = state(decisions=[], plan={'presented': True, 'evidence': '实际旧计划'},
                  goals={'presented': True, 'evidence': '实际旧目标'})
        self.assertEqual('request_plan_transition', controller.route(s)['action'])
        self.assertEqual([], discussion_errors(
            s, '是否结束讨论并展示修订计划和验收目标？', handoff('plan_transition')))
        waiting = wait_for_discussion_transition(s)
        premature = dict(waiting, phase='planning')
        error = 'first formal plan presentation requires confirmed discussion transition'
        self.assertIn(error, controller.validate_transition(waiting, premature))
        self.assertIn(error, discussion_errors(premature, '修订计划和验收目标', None))
        approved = confirm_discussion_transition(dict(waiting, status='continue'))
        self.assertEqual([], controller.validate_transition(waiting, approved))
        self.assertEqual('present_plan', controller.route(approved)['action'])
        self.assertEqual([], controller.validate_transition(approved, dict(approved, phase='planning')))
        erased = dict(approved, plan={'presented': False}, goals={'presented': False})
        self.assertIn('a previously presented formal plan must retain its presentation state without a revision source',
                      controller.validate_transition(waiting, erased))

    def test_marking_both_outputs_presented_still_requires_a_valid_preceding_state(self):
        previous = state(decisions=[], plan={})
        current = state(phase='planning', decisions=[], plan={'presented': True, 'evidence': '展示'},
                        goals={'presented': True, 'evidence': '展示'})
        payload = {'previous': previous, 'state': current, 'draft_reply': '正式计划与验收目标'}
        for mode in ('next', 'final'):
            with self.subTest(mode=mode):
                p = subprocess.run([sys.executable, str(SCRIPT), mode, '--state', '-'],
                                   input=json.dumps(final_payload(payload)), capture_output=True, text=True)
                result = json.loads(p.stdout)
                self.assertNotEqual(0, p.returncode)
                self.assertIn('formal plan display requires the preceding discussion or presentation state',
                              result['errors'])

    def test_formal_plan_can_report_real_blocking_tool_wait(self):
        s = state(status='wait_tool', wait_reason='查询仍运行', decisions=[])
        reply = '查询仍在运行，取得结果后接着核对方案。'
        self.assertTrue(discussion_errors(s, reply, handoff('tool_wait')))
        s['operations'] = [dict(id='probe', reference='平台查询', status='running',
                                side_effect=False, blocks_next=True, evidence='作业仍在运行')]
        self.assertTrue(discussion_errors(s, reply, handoff('tool_wait')))
        s['operations'][0]['next_dependency_evidence'] = '计划要求基于平台查询确认兼容范围'
        self.assertEqual([], discussion_errors(s, reply, handoff('tool_wait')))
        previous = copy.deepcopy(s)
        previous.update(plan_requested=False, plan_request_source='旧范围')
        self.assertIn('new plan request requires current evidence before waiting for its draft',
                      controller.validate_transition(previous, s))
        self.assertTrue(discussion_errors(s, reply, handoff('tool_wait'), previous=previous))
        s['operations'][0]['next_dependency_evidence'] = '当前请求明确等平台查询完成后再给正式计划'
        self.assertEqual([], controller.validate_transition(previous, s))
        self.assertEqual([], discussion_errors(s, reply, handoff('tool_wait'), previous=previous))

    def test_missing_or_previously_shown_plan_cannot_substitute_for_a_waiting_state(self):
        approved = confirm_discussion_transition(state(decisions=[]))
        for old_plan in ({}, {'presented': True, 'evidence': '真实旧计划'}):
            with self.subTest(old_plan=old_plan):
                previous = state(decisions=[], plan=old_plan)
                self.assertIn('discussion transition answer must match the preceding question',
                              controller.validate_transition(previous, approved))

    def test_discussion_final_uses_the_review_of_the_actual_question(self):
        checkpoint = state(plan_requested=False, decisions=[{
            'id': 'd1', 'subject': '范围', 'status': 'pending', 'question': '用 A 还是 B？',
        }])
        reviewed = handoff('decision', 'd1')
        reviewed['semantic_review']['checks']['single_question'] = False
        self.assertIn('discussion semantic review check failed: single_question',
                      discussion_errors(checkpoint, '分析结果如上。', reviewed))
        reviewed['semantic_review']['checks']['single_question'] = True
        self.assertEqual([], discussion_errors(checkpoint, '请在 A 和 B 之间选一个。', reviewed))

    def test_analysis_collaboration_routes_after_goal_consent(self):
        goal = '核对多个入口的行为'
        first = controller.intake({'goal': goal})
        self.assertNotIn('state', first)
        initial = controller.intake(dict(goal=goal, confirmation_source=dict(
            question=first['question'], answer='对', confirmed_goal=goal)))['state']
        self.assertEqual('assess', controller.route(initial)['analysis_mode'])
        for capability in ('swarm', 'subagents', 'none'):
            choice = dict(complex=True, reason='入口间相互影响', capability=capability, decision='pending')
            current = dict(initial, analysis_collaboration=choice)
            self.assertEqual('solo' if capability == 'none' else 'ask',
                             controller.route(current)['analysis_mode'])
            for decision in ('enabled', 'disabled'):
                reply = dict(choice, decision=decision, goal=goal, source='用户第3条', question='是否开启协作？')
                routed = controller.route(dict(current, analysis_collaboration=reply))
                if capability == 'none':
                    self.assertEqual('repair_state', routed['action'])
                else:
                    self.assertEqual(capability if decision == 'enabled' else 'solo', routed['analysis_mode'])
            simple = dict(current, analysis_collaboration=dict(choice, complex=False))
            self.assertEqual('solo', controller.route(simple)['analysis_mode'])
        self.assertIsNone(initial['gates']['subagents'])

    def test_analysis_collaboration_rejects_missing_evidence_and_respects_wait(self):
        choice = dict(complex=True, reason='多个依赖', capability='subagents', decision='pending')
        current = state(phase='analysis', analysis_collaboration=choice,
                        task_intake=dict(goal='核对依赖', confirmation_source='已认可'))
        for updates in (dict(complex=1), dict(capability='unknown'), dict(decision='enabled'),
                        dict(decision='enabled', source='回复'), dict(decision='disabled')):
            invalid = dict(current, analysis_collaboration=dict(choice, **updates))
            self.assertEqual('repair_state', controller.route(invalid)['action'])
        waiting = dict(current, status='wait_user', wait_reason='等待选择', wait_evidence='是否开启协作？')
        self.assertEqual('wait_user', controller.route(waiting)['action'])
        self.assertEqual('paused', controller.route(dict(waiting, status='paused'))['action'])
        self.assertEqual('repair_state', controller.route(dict(current, phase='discussion'))['action'])
        current.pop('task_intake')
        self.assertEqual('repair_state', controller.route(current)['action'])

    def test_analysis_consent_requires_corresponding_wait_and_preserves_scope(self):
        def check_next(**payload):
            result = subprocess.run([sys.executable, str(SCRIPT), 'next', '--state', '-'],
                                    input=json.dumps(payload), capture_output=True, text=True)
            return json.loads(result.stdout)

        goal = '核对多个入口的行为'
        initial = controller.intake(dict(goal=goal, confirmation_source=dict(
            question='要核对多个入口的行为吗？', answer='用户第2条：对。', confirmed_goal=goal)))['state']
        assessment = dict(complex=True, reason='入口相互影响', capability='subagents', decision='pending')
        assessed = dict(initial, analysis_collaboration=assessment)
        question = '助手第3条：是否使用普通子代理分析？'
        waiting = dict(assessed, analysis_collaboration=dict(assessment, question=question),
                       status='wait_user', wait_reason='等待协作选择', wait_evidence=question)
        approved = dict(assessed, analysis_collaboration=dict(
            assessment, question=question, decision='enabled', source='用户第4条：同意', goal=goal))
        self.assertEqual([], controller.validate_transition(assessed, waiting))
        self.assertEqual([], controller.validate_transition(waiting, approved))
        self.assertEqual([], controller.validate_transition(approved, dict(approved, next_action='交叉核对')))
        self.assertEqual('subagents', check_next(previous=waiting, state=approved)['analysis_mode'])
        self.assertEqual('repair_state', check_next(state=approved)['action'])
        for old, new in (
            (assessed, approved),
            (dict(waiting, analysis_collaboration=assessment), approved),
            (waiting, dict(approved, goal='另一个目标', analysis_collaboration=dict(
                approved['analysis_collaboration'], goal='另一个目标'))),
            (waiting, dict(approved, goal_revision='用户第5条', analysis_collaboration=dict(
                approved['analysis_collaboration'], goal_revision='用户第5条'))),
            (waiting, dict(approved, analysis_collaboration=dict(approved['analysis_collaboration'], capability='swarm'))),
            (waiting, dict(approved, analysis_collaboration=dict(approved['analysis_collaboration'], question='另一个问题'))),
            (waiting, dict(approved, analysis_collaboration=dict(approved['analysis_collaboration'], source='用户第2条'))),
        ):
            self.assertIn('analysis collaboration answer requires the matching prior wait for this goal and mode',
                          controller.validate_transition(old, new))
        declined = dict(assessed, analysis_collaboration=dict(approved['analysis_collaboration'], decision='disabled'))
        self.assertEqual('solo', check_next(previous=waiting, state=declined)['analysis_mode'])
        handoff = dict(declined, phase='discussion')
        self.assertEqual([], controller.validate(handoff) + controller.validate_transition(declined, handoff))
        self.assertFalse(any(handoff['gates'].values()))
        self.assertTrue(controller.validate_transition(assessed, handoff))
        self.assertTrue(controller.validate_transition(waiting, handoff))
        missing = dict(initial, phase='discussion')
        self.assertIn('discussion requires the recorded analysis collaboration assessment', controller.validate(missing))
        self.assertTrue(controller.validate_transition(initial, missing))
        without_marker = dict(handoff, task_intake={'goal': goal, 'confirmation_source': '用户第2条：对。'})
        self.assertIn('retain the requirement to assess analysis collaboration',
                      controller.validate_transition(declined, without_marker))
        self.assertEqual([], controller.validate(without_marker))

    def test_intake_rechecks_do_not_create_a_task_or_accept_agent_consensus(self):
        for request, action in [({}, 'ask_goal'), ({'goal': '离线核对库存'}, 'confirm_understanding'),
                                ({}, 'ask_goal'), ({'goal': '当班核对未归还物品'}, 'confirm_understanding')]:
            result = controller.intake(request)
            self.assertEqual(action, result['action'])
            self.assertNotIn('state', result)
            self.assertNotIn('task_tree', result)
        with self.assertRaises(ValueError):
            controller.intake({'goal': '当班核对未归还物品', 'agent_consensus': True})
        with self.assertRaises(ValueError):
            controller.intake({'decisions': [], 'decision_groups': []})

    def test_intake_evidence_does_not_become_a_requirement(self):
        goal = '能离线查询未归还的物品'
        note = '样本无法说明全部情况。'
        result = controller.intake(dict(goal=goal, evidence_note=note))
        question = result['question']
        self.assertEqual(note + controller.intake(dict(goal=goal))['question'], question)
        self.assertNotIn('state', result)
        source = dict(question=question, answer='对', confirmed_goal=goal)
        actual = controller.intake(dict(goal=goal, confirmation_source=source))['state']
        self.assertEqual(goal, actual['goal'])
        self.assertEqual(question, actual['task_intake']['confirmation_question'])
        for invalid in ({'evidence_note': note}, dict(goal=goal, evidence_note=' ')):
            with self.assertRaises(ValueError):
                controller.intake(invalid)

    def test_rejected_goal_then_clarification_needs_new_confirmation(self):
        old = '明确现场操作需求'
        first = controller.intake(dict(goal=old))
        rejected = dict(question=first['question'], answer='不对，用途另有安排。')
        self.assertNotIn('state', controller.intake(dict(goal=old, confirmation_source=rejected)))
        clarify = controller.intake(dict(clarification_question='这次要用来做什么？'))
        self.assertEqual('ask_goal', clarify['action'])
        self.assertNotIn('state', clarify)
        new = '为新员工培训准备一页摘要'
        ask = controller.intake(dict(goal=new))
        self.assertEqual('confirm_understanding', ask['action'])
        self.assertNotIn('state', ask)
        source = dict(question=ask['question'], answer='是的', confirmed_goal=new)
        record = controller.intake(dict(goal=new, confirmation_source=source))
        self.assertEqual(new, record['state']['goal'])

    def test_intake_clarification_is_not_confirmation(self):
        question = '这次要解决现场操作问题，还是为培训准备材料？'
        result = controller.intake({'clarification_question': question})
        self.assertEqual('ask_goal', result['action'])
        self.assertEqual(question, result['question'])
        self.assertNotIn('state', result)
        for extra in ({'goal': '制作材料'}, {'confirmation_source': {}},
                      {'decisions': []}, {'clarification_question': '  '},
                      {'clarification_question': False}):
            with self.assertRaises(ValueError):
                controller.intake(dict({'clarification_question': question}, **extra))

    def test_intake_cli_routes_before_analysis_without_discussion_state(self):
        goal = '导出可阅读的报告'
        question = f'我理解你的目标是「{goal}」，对吗？'
        approved = {'question': question, 'confirmed_goal': goal, 'answer': (
            '理解准确，上一步和这一步的理解目前都准确。'
            '另外，为什么之前没有对齐目标就进入讨论阶段？')}
        for payload, action in [
                ({}, 'ask_goal'), ({'goal': goal}, 'confirm_understanding'),
                ({'goal': goal, 'confirmation_source': approved}, 'initialize_record'),
                ({'goal': goal, 'confirmation_source': '用户第 3 条确认报告目标'}, None),
                ({'goal': goal, 'confirmation_source': {**approved, 'confirmed_goal': None, 'answer':
                    '把这些问题都梳理清楚，然后我再跟你确认。\n另外，还要补一项。'}}, 'confirm_understanding'),
                ({'goal': goal, 'confirmation_source': {**approved, 'confirmed_goal': None, 'answer':
                    '可以，先帮我查一下底部弹窗，等查完我再跟你确认。'}}, 'confirm_understanding'),
                ({'goal': goal, 'confirmation_source': {**approved, 'confirmed_goal': None, 'answer':
                    '可以，先看一下实际情况。'}}, 'confirm_understanding'),
                ({'goal': goal, 'confirmation_source': {**approved, 'confirmed_goal': None, 'answer':
                    '先往下讨论。'}}, 'confirm_understanding'),
                ({'goal': goal, 'confirmation_source': {**approved, 'confirmed_goal': None, 'answer':
                    '另外，请查一下图标禁用颜色。'}}, 'confirm_understanding'),
                ({'goal': goal, 'confirmation_source': {'question': f'{goal}。可以先查文件吗？',
                                                        'answer': '可以。'}}, 'confirm_understanding'),
                ({'goal': goal, 'confirmation_source': {**approved, 'confirmed_goal': None, 'answer':
                    '对，但我不认可这个目标。'}}, 'confirm_understanding'),
                ({'goal': goal, 'confirmation_source': {**approved, 'question': '报告供阅读，这个结果符合预期吗？',
                    'answer': '这就是我要的，实施细节后面再聊。'}}, 'initialize_record'),
                ({'goal': goal + '并发送给客户', 'confirmation_source': approved}, 'confirm_understanding'),
                ({'confirmation_source': '孤立的答复'}, None), ({'goal': '   '}, None),
                (state(phase='execution'), None)]:
            with self.subTest(payload=payload):
                process = subprocess.run([sys.executable, str(SCRIPT), 'intake', '--state', '-'],
                                         input=json.dumps(final_payload(payload)), capture_output=True, text=True)
                result = json.loads(process.stdout)
                self.assertEqual(0 if action else 1, process.returncode)
                self.assertEqual(action, result.get('action'))
                if action in ('ask_goal', 'confirm_understanding'):
                    self.assertTrue(result['question'].endswith('？'))
                if action == 'confirm_understanding':
                    self.assertIn(payload['goal'], result['question'])
                    self.assertNotIn('state', result)
                    self.assertNotIn('task_tree', result)
                if action == 'initialize_record':
                    self.assertEqual('analysis', result['state']['phase'])
                    self.assertEqual(payload['confirmation_source']['question'], result['state']['task_intake']['confirmation_question'])
                    self.assertEqual(payload['confirmation_source']['answer'],
                                     result['state']['task_intake']['confirmation_source'])
                    self.assertIn(goal, result['task_tree'])
                    self.assertEqual(1, result['task_tree'].count('当前位置'))

    def test_resolved_waiting_decision_cannot_keep_old_wait(self):
        question = '有草稿时要先弹窗吗？'
        before = state(status='wait_user', wait_reason='等待重进规则', wait_evidence='助手第 4 条', wait_decision_id='D8',
                       plan_requested=False,
                       decisions=[{'id': 'D8', 'subject': '重进规则', 'status': 'pending', 'question': question}])
        prior = dict(before, status='continue')
        for key in ('wait_reason', 'wait_evidence', 'wait_decision_id'):
            prior.pop(key)
        incomplete = dict(before)
        incomplete.pop('wait_decision_id')
        issue = 'new discussion decision wait requires wait_decision_id'
        self.assertIn(issue, controller.validate_transition(prior, incomplete))
        self.assertNotIn(issue, controller.validate_transition(prior, before))
        self.assertNotIn(issue, controller.validate_transition(incomplete, incomplete))
        answered = dict(before, decisions=[dict(before['decisions'][0], status='decided',
                                                value='有草稿先弹窗', source='用户确认有草稿先弹窗')])
        error = 'discussion wait is obsolete: update the next action from the resolved decision'
        self.assertIn(error, controller.validate_transition(before, answered))
        self.assertIn(error, controller.validate(dict(answered, wait_decision_id='D8')))
        active = dict(answered, status='continue')
        active.pop('wait_decision_id')
        self.assertEqual('check_coverage', controller.route(active)['action'])
        self.assertEqual('request_plan_transition', controller.route(reviewed_coverage(active))['action'])
        self.assertEqual('paused', controller.route(dict(active, status='paused'))['action'])

    def test_two_sentence_confirmation_preserves_record(self):
        goal = '值班员能离线查到未归还器材。交班时还要能打印签收单。'
        question = controller.intake({'goal': goal})['question']
        self.assertEqual('我理解你的目标是「值班员能离线查到未归还器材。交班时还要能打印签收单」，对吗？', question)
        source = dict(question=question, confirmed_goal=goal, answer='对')
        self.assertEqual(goal, controller.intake(dict(goal=goal, confirmation_source=source))['state']['goal'])

    def test_authorization_wait_cannot_replace_review_or_reuse_obsolete_question(self):
        gates = dict.fromkeys(controller.GATES)
        gates.update(plan='确认计划', goals='确认目标')
        waiting = state(phase='planning', decisions=[], plan_requested=False, gates=gates,
                        plan={'presented': True, 'evidence': '旧计划'}, goals={'presented': True, 'evidence': '旧目标'},
                        status='wait_user', wait_reason='等待授权', wait_evidence='已问是否开工及复核')
        route = controller.route(waiting)
        self.assertEqual('wait_user', route['action'])
        self.assertTrue(controller.validate_plan_final(waiting, '准备好了。', {}, route))
        self.assertEqual([], controller.validate_transition(waiting, waiting))
        partial = dict(waiting, gates=dict(gates, execution='开始'))
        self.assertTrue(controller.validate_transition(waiting, partial))
        before = dict(waiting, gates=dict.fromkeys(controller.GATES))
        complete = dict(waiting, gates=dict(gates, execution='开始', subagents='开启复核'))
        for old, new in ((before, waiting), (waiting, complete), (partial, complete)):
            self.assertTrue(controller.validate_transition(old, new))
            self.assertEqual([], controller.validate_transition(old, dict(new, wait_evidence='新的独立问题')))
        self.assertEqual([], controller.validate_transition(complete, complete))
        renewed = dict(partial, wait_evidence='已补问是否复核')
        self.assertEqual([], controller.validate_transition(waiting, renewed))
        interrupted = dict(waiting, interruptions=[interruption()])
        self.assertEqual([], controller.validate_transition(waiting, interrupted))
        changed = dict(interrupted, gates=complete['gates'])
        self.assertTrue(controller.validate_transition(waiting, changed))
        self.assertTrue(controller.validate_transition(interrupted, changed))
        restricted = dict(waiting, scope_limited=True)
        self.assertTrue(controller.validate_transition(restricted, complete))
        self.assertEqual([], controller.validate_transition(restricted, waiting))
        answered_limited = dict(complete, scope_limited=True)
        self.assertTrue(controller.validate_transition(restricted, answered_limited))
        self.assertEqual([], controller.validate_transition(restricted, restricted))
        self.assertEqual([], controller.validate_transition(
            restricted, dict(answered_limited, wait_evidence='另一个问题')))
        old = dict(waiting)
        del old['gates']
        process = subprocess.run([sys.executable, str(SCRIPT), 'next', '--json',
                                  json.dumps({'previous': old, 'state': complete})], capture_output=True, text=True)
        self.assertIn('authorization wait requires a valid previous task state', json.loads(process.stdout)['errors'])
        for snapshot in (waiting, partial, complete):
            for mode in ('check', 'next', 'final'):
                payload = {'state': snapshot, 'draft_reply': '准备好了。'} if mode == 'final' else snapshot
                process = subprocess.run([sys.executable, str(SCRIPT), mode, '--json', json.dumps(payload)],
                                         capture_output=True, text=True)
                self.assertNotEqual(0, process.returncode)
                self.assertIn('authorization wait requires the previous task state', json.loads(process.stdout)['errors'])
        for flag in ('scope_limited', 'local_only', 'read_only'):
            limited = dict(waiting, **{flag: True})
            self.assertIsNone(controller.pending_authorizations(limited))
            self.assertEqual([], controller.validate_plan_final(limited, '维持原范围', {}, route))

    def test_pause_guidance_only_for_uninterrupted_discussion(self):
        paused = state(status='paused', wait_reason='用户暂停原任务')
        for snapshot, expected in [(paused, True), (dict(paused, interruptions=[interruption()]), False),
                                   (dict(paused, phase='analysis'), False)]:
            output = subprocess.run([sys.executable, str(SCRIPT), 'next', '--json', json.dumps(snapshot)],
                                    capture_output=True, text=True)
            reply = json.loads(output.stdout)
            self.assertEqual('paused', reply['action'])
            self.assertEqual(expected, 'waived' in reply.get('instruction', ''), reply)

    def test_authorization_handoff_checks_real_missing_gates_without_overriding_revision(self):
        gates = dict.fromkeys(controller.GATES, None)
        gates.update(plan='用户确认计划', goals='用户确认目标')
        current = state(phase='planning', decisions=[], plan_requested=False, gates=gates,
                        plan={'presented': True, 'evidence': '旧计划'},
                        goals={'presented': True, 'evidence': '旧目标'})
        for execution, subagents, missing in (
                (None, None, ['execution', 'subagents']), ('用户允许开工', None, ['subagents']),
                (None, '用户开启复核', ['execution']), ('用户允许开工', '用户开启复核', [])):
            checkpoint = dict(current, gates=dict(gates, execution=execution, subagents=subagents))
            routed = controller.route(checkpoint)
            self.assertEqual(missing, routed['authorization_missing'])
            options = routed['authorization_options']
            reply = '待发自然语言选项。'
            review = authorization_review(reply, options)
            self.assertEqual([], controller.validate_plan_final(checkpoint, reply, {'semantic_review': review}, routed))
            if missing:
                empty_review = authorization_review(' ', options)
                self.assertTrue(controller.validate_plan_final(
                    checkpoint, ' ', {'semantic_review': empty_review}, routed))
                self.assertTrue(controller.validate_plan_final(
                    checkpoint, '正文改动后必须重审。',
                    {'semantic_review': dict(review, actual_reply_reviewed=False)}, routed))
                review['authorization_options'] = []
                self.assertTrue(controller.validate_plan_final(checkpoint, reply, {'semantic_review': review}, routed))
        mandatory = dict(current, independent_review_required_source='适用规则明确要求独立审查')
        routed = controller.route(mandatory)
        reply = '如果没有另一位审查者的证据，只能交付中间成果。'
        review = authorization_review(reply, routed['authorization_options'])
        self.assertTrue(controller.validate_plan_final(mandatory, reply, {'semantic_review': review}, routed))
        review['checks']['required_review_completion_limit'] = True
        self.assertEqual([], controller.validate_plan_final(mandatory, reply, {'semantic_review': review}, routed))
        self.assertNotIn('authorization_missing', controller.route(dict(current, scope_limited=True)))

    def test_execution_options_use_confirmed_tracking_without_changing_review_only_choice(self):
        for mode in ('markdown', 'conversation'):
            tracking = dict(goal_tracking_mode=mode, goal_tracking_source='宿主能力查询回执',
                            goal_tracking_confirmation_source='用户同意本轮编号跟踪',
                            goal_tracking_fallback_reason='宿主无目标工具',
                            goal_tracking_fallback_evidence='工具清单回执',
                            goals={'local_goal_id': 'G-local'})
            for missing in [('execution',), ('execution', 'subagents')]:
                choices = controller.authorization_options(tracking, missing)
                self.assertTrue(all('按已确认方式跟踪目标' in choice for choice in choices[:-1]))
                host = controller.authorization_options({}, missing)
                self.assertTrue(all('复用或创建任务目标' in choice for choice in host[:-1]))
            self.assertEqual(['开启独立复审', '不开启独立复审'],
                             controller.authorization_options(tracking, ('subagents',)))

    def test_authorization_evidence_distinguishes_start_review_and_combined_option(self):
        checkpoint = {'gates': {'execution': '用户答复 A', 'subagents': '用户答复 A'},
                      'execution_scope': {'subagent_policy': {'execution': 'disabled', 'review': 'enabled'}}}
        answer = '就按刚刚的版本动手，收尾交另一位代理复核。'
        checkpoint['authorization_evidence'] = {
            'execution': {'source': '用户答复 A', 'answer': answer, 'decision': 'start'},
            'subagents': {'source': '用户答复 A', 'answer': answer, 'decision': 'enabled'},
        }
        self.assertEqual([], controller.validate_authorization_evidence(checkpoint))
        checkpoint['authorization_evidence']['execution'] = {
            'source': '用户答复 A', 'answer': '开始，但等我通知后才动手。', 'decision': 'wait',
        }
        self.assertIn('execution assessment does not authorize the recorded action',
                      controller.validate_authorization_evidence(checkpoint))
        checkpoint['authorization_evidence']['execution'].update(answer=answer, decision='start')
        checkpoint['authorization_evidence']['subagents'].pop('answer')
        self.assertEqual([], controller.validate_authorization_evidence(checkpoint))
        checkpoint['gates']['subagents'] = '用户答复 B'
        checkpoint['authorization_evidence']['subagents']['source'] = '用户答复 B'
        self.assertTrue(controller.validate_authorization_evidence(checkpoint))
        checkpoint['authorization_evidence'].pop('subagents')
        self.assertTrue(controller.validate_authorization_evidence(checkpoint))

    def test_readonly_discussion_final_needs_the_previous_checked_state_for_new_and_legacy_tasks(self):
        goal = '商定导出保留期限'
        previous = controller.intake({'goal': goal, 'confirmation_source': {
            'question': f'我理解你的目标是「{goal}」，对吗？', 'answer': '对。', 'confirmed_goal': goal}})['state']
        question = '报告导出后保留几天？'
        row = {'id': 'D1', 'status': 'pending', 'subject': '保留期限', 'question': question}
        previous['analysis_collaboration'] = dict(complex=False, reason='仅一个决策', capability='none', decision='pending')
        current = dict(previous, phase='discussion', coverage_checked=True, decisions=[row])
        payload = {'state': current, 'draft_reply': question, 'discussion_handoff': handoff('decision', 'D1'),
                   'discussion_record': {'read_only_source': '用户明确禁止写入'}}

        def run_final():
            process = subprocess.run([sys.executable, str(SCRIPT), 'final', '--state', '-'],
                                     input=json.dumps(final_payload(payload)), capture_output=True, text=True)
            return json.loads(process.stdout)

        payload['state'] = dict(current, phase='analysis')
        self.assertIn('discussion handoff requires the discussion phase or a current interruption',
                      run_final()['errors'])
        payload['state'] = current

        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                payload.pop('previous', None)
                if legacy:
                    previous.pop('task_intake')
                    current.pop('task_intake')
                self.assertIn('discussion handoff requires the previously checked task state', run_final()['errors'])
                payload['previous'] = {'task_id': current['task_id']}
                self.assertIn('discussion handoff previous task state is invalid', run_final()['errors'])
                payload['previous'] = previous
                self.assertTrue(run_final()['ok'])

    def test_main_closure_cannot_hide_unregistered_proposal(self):
        final = handoff('plan_transition', reviewer='main')
        question = '是否结束讨论并开始展示正式计划和验收目标？'
        s = state(decisions=[])
        self.assertTrue(discussion_errors(s, '建议采用托管服务。' + question, final))
        self.assertTrue(discussion_errors(s, question, final))
        item = {'id': 'format', 'subject': '格式', 'status': 'decided', 'value': '交付 PDF',
                'source': '用户指定交付 PDF'}
        s['decisions'] = [item]
        final['choice_basis'] = [{'decision_id': 'format', 'choice': '交付 PDF'}]
        item.update(implementation='导出定稿', verification='打开文件比对页数',
                    detail_source='已确认的交付说明：导出定稿，打开文件比对页数')
        recap = '- 交付 PDF：导出定稿，核验时打开文件比对页数。\n'
        self.assertTrue(discussion_errors(s, recap + question, final))
        final['approach_basis'] = {'decision_id': 'format', 'source_quote': '用户指定交付 PDF'}
        self.assertEqual([], discussion_errors(reviewed_coverage(s), recap + question, final))
        final['semantic_review']['checks']['no_new_material_choices'] = False
        self.assertTrue(discussion_errors(s, recap + '部署到云端。\n' + question, final))
        self.assertTrue(discussion_errors(s, recap + '改为云端并结束讨论吗？', final))
        final['semantic_review']['checks']['no_new_material_choices'] = True
        final['semantic_review']['checks']['requirements_covered'] = False
        self.assertTrue(discussion_errors(s, '- 交付 PDF\n' + question, final))
        final['semantic_review']['checks']['requirements_covered'] = True
        final['approach_basis']['source'] = '另一个决定的来源'
        self.assertTrue(discussion_errors(s, recap + question, final))

    def test_closure_extra_explanation_requires_review_of_the_actual_draft(self):
        s = state(decisions=[], confirmed_requirements=[report_requirement()], plan_requested=False)
        recap = REPORT_SUMMARY + '\n' + CLOSURE_QUESTION
        reply = '整体思路是按既定规范交付周报。\n' + recap
        for reviewer in ('main', 'independent'):
            final = handoff('plan_transition', reviewer=reviewer)
            self.assertTrue(controller.validate_discussion_final(s, reply, final))
            review = final['semantic_review']
            review['actual_reply_reviewed'] = True
            review['checks']['no_new_material_choices'] = True
            self.assertEqual([], discussion_errors(s, reply, final))
            self.assert_closure_cli(s, final, reply, True)
            changed = '另将报告上传公有云。\n' + reply
            review['actual_reply_reviewed'] = False
            self.assertTrue(discussion_errors(s, changed, final))
            review['actual_reply_reviewed'] = True
            review['checks']['no_new_material_choices'] = False
            self.assertTrue(discussion_errors(s, changed, final))
            review['checks']['no_new_material_choices'] = True
            review['status'] = 'fail'
            self.assertTrue(discussion_errors(s, changed, final))
            # Reviewing the actual reply does not make missing requirements pass.
            missing = '整体思路已经明确。\n' + CLOSURE_QUESTION
            review['status'] = 'pass'
            review['checks']['requirements_covered'] = False
            review['actual_reply_reviewed'] = True
            self.assertTrue(discussion_errors(s, missing, final))

    def test_first_closure_cli_binds_each_visible_check_to_its_record(self):
        decisions = [
            {'id': 'pdf', 'subject': '格式', 'status': 'decided', 'value': '生成 PDF',
             'source': '用户要求生成 PDF，导出报告，打开文件检查页码',
             'implementation': '导出报告', 'verification': '打开文件检查页码'},
            {'id': 'network', 'subject': '离线', 'status': 'excluded', 'value': '排除联网',
             'source': '用户要求排除联网，本地生成，断网后重试',
             'implementation': '本地生成', 'verification': '断网后重试'},
        ]
        checkpoint = state(decisions=decisions, plan_requested=False)
        final = handoff('plan_transition', reviewer='main')
        final['choice_basis'] = [{'decision_id': d['id'], 'choice': d['value']} for d in decisions]
        final['approach_basis'] = {'decision_id': 'pdf', 'source_quote': '用户要求生成 PDF'}
        pdf = '生成 PDF：导出报告，核验时打开文件检查页码。'
        offline = '排除联网：本地生成，核验时断网后重试。'
        for lines, valid in [([pdf, offline], True), ([pdf], False), ([pdf, pdf], False),
                             ([pdf.replace('打开文件检查页码', '断网后重试'), offline], False)]:
            with self.subTest(lines=lines):
                reply = '\n'.join([*lines, '请确认可以结束讨论、进入计划和验收目标环节。'])
                final['semantic_review']['checks']['requirements_covered'] = valid
                payload = {'previous': copy.deepcopy(checkpoint), 'state': checkpoint,
                           'draft_reply': reply, 'discussion_handoff': final,
                           'discussion_record': READ_ONLY_RECORD}
                process = subprocess.run([sys.executable, str(SCRIPT), 'final', '--state', '-'],
                                         input=json.dumps(final_payload(payload)), capture_output=True, text=True)
                self.assertEqual(0 if valid else 1, process.returncode, process.stdout)
                self.assertEqual(valid, json.loads(process.stdout)['ok'])

        previous = wait_for_discussion_transition(copy.deepcopy(checkpoint))
        confirmed = confirm_discussion_transition(checkpoint)
        self.assertEqual([], controller.validate_transition(previous, confirmed))
        confirmed['decisions'][0].update(verification='只检查文件名', meaning_revision='用户第 8 条',
                                         source='用户第 8 条：改验文件名')
        self.assertIn('discussion transition must be reconfirmed after a material change',
                      controller.validate_transition(previous, confirmed))

    def assert_closure_cli(self, state, handoff, body, valid):
        payload = {'previous': copy.deepcopy(state), 'state': state, 'discussion_handoff': handoff, 'draft_reply': body,
                   'discussion_record': READ_ONLY_RECORD}
        process = subprocess.run([sys.executable, str(SCRIPT), 'final', '--state', '-'],
                                 input=json.dumps(final_payload(payload)), capture_output=True, text=True)
        self.assertEqual(0 if valid else 1, process.returncode, process.stdout)
        self.assertEqual(valid, json.loads(process.stdout)['ok'])

    def test_summary_table_decision_reference_requires_its_graph_node(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'summary.md'
            record = {'project': directory, 'summary': path.name,
                      'turn_id': '用户第5条', 'answer': '选择报告格式'}
            template = ('```mermaid\nflowchart TD\n goal[目标] --> %s[格式]'
                        ' --> current[当前位置：等待回答]\n```\n'
                        '| 你确认的要求 | 当前做法或待决问题 | 怎么验 | 状态 |\n'
                        '| --- | --- | --- | --- |\n'
                        '| D1 交付格式 | 导出报告 | 打开检查 | 已定 |\n'
                        '本轮消息：用户第5条\n本轮答复：选择报告格式\n')
            path.write_text(template % 'format')
            with self.assertRaisesRegex(ValueError, 'missing graph decision nodes: D1'):
                controller.check_final_record(record, decision_ids=['D1'])
            path.write_text(template % 'D1')
            self.assertIn('D1[格式]', controller.check_final_record(record, decision_ids=['D1']))
            # An unnumbered legacy table is not forced to migrate unrelated records.
            path.write_text((template % 'format').replace('D1 交付格式', '交付格式'))
            self.assertIn('format[格式]', controller.check_final_record(record, decision_ids=['D1']))

    def test_record_check_and_final_read_the_current_file(self):
        graph = '\n'.join(DISCUSSION_GRAPH[1:] + ['```'])
        table = ('| 你确认的要求 | 当前做法或待决问题 | 怎么验 | 状态 |\n'
                 '|---|---|---|---|\n| 周报 | 导出 PDF | 打开文件 | 已定 |')
        summary = f'{graph}\n{table}\n本轮消息：用户第 3 条\n本轮答复：先导出 PDF。'
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / 'project'
            project.mkdir()
            path = project / '周报.md'
            record = dict(project=str(project), summary=path.name, turn_id='用户第 3 条', answer='先导出 PDF。')
            payload = {'state': state(decisions=[], plan_requested=False, confirmed_requirements=[report_requirement()]),
                       'discussion_handoff': handoff('plan_transition', reviewer='main'),
                       'draft_reply': REPORT_SUMMARY + '\n' + CLOSURE_QUESTION}
            cli = [sys.executable, str(SCRIPT)]

            def run(args, expected):
                proc = subprocess.run(cli + args, input=json.dumps(final_payload(payload)), text=True, capture_output=True)
                self.assertEqual((0 if expected else 1, expected),
                                 (proc.returncode, json.loads(proc.stdout)['ok']), proc.stdout)

            final = ['final', '--state', '-']
            check = ['record-check', '--project', str(project), '--summary', path.name,
                     '--turn-id', record['turn_id'], '--answer', record['answer']]
            payload['state']['task_overview_delivery'] = {'task_id': 'task-a', 'graph_turn': 2, 'table_turn': 2}
            payload['previous'] = copy.deepcopy(payload['state'])
            run(final, False)
            payload['discussion_record'] = record
            run(final, False)
            for content, valid in [
                (summary, True), (summary.replace('用户第 3 条', '用户第 2 条'), False),
                (summary.replace(record['answer'], ''), False), (summary + '\n' + graph, False),
                (summary.replace(graph, '```mermaid\nflowchart TD\na["当前位置：a --> b"]\n```'), False),
                (summary.replace('当前位置', '之前位置'), False), (summary.replace('目标确认', '当前位置'), False),
                (summary.replace('| 怎么验 |', '| 方法 |'), False), (summary.replace('打开文件', ''), False),
                (summary + '\n本轮答复：旧答案', False),
            ]:
                with self.subTest(content=content):
                    path.write_text(content, encoding='utf-8')
                    run(check, valid)
                    run(final, valid)
            custom_graph = graph.replace('目标确认', '用户已确认交付周报')
            path.write_text(summary.replace(graph, custom_graph), encoding='utf-8')
            recap = payload['draft_reply']
            payload['draft_reply'] = custom_graph + '\n' + recap
            run(final, False)
            payload['discussion_handoff']['overview_request_source'] = '请把当前讨论树给我看'
            run(final, True)
            payload['draft_reply'] = graph + '\n' + recap
            run(final, True)
            payload['discussion_handoff']['semantic_review']['checks']['source_meaning_preserved'] = False
            run(final, False)
            payload['discussion_handoff']['semantic_review']['checks']['source_meaning_preserved'] = True
            payload['draft_reply'] = recap
            run(final, False)
            del payload['discussion_handoff']['overview_request_source']
            other = project.parent / 'other.md'
            other.write_text(summary, encoding='utf-8')
            path.unlink()
            path.symlink_to(other)
            run(check, False)
            run(final, False)
            payload['discussion_record'] = READ_ONLY_RECORD
            run(final, True)

    def test_missing_record_explains_both_paths_without_waiving_review(self):
        with self.assertRaisesRegex(ValueError, 'read_only_source'):
            controller.check_final_record(None)
        for record in ({}, {'read_only_source': ''}, dict(READ_ONLY_RECORD, summary='old.md')):
            with self.subTest(record=record), self.assertRaises(ValueError):
                controller.check_final_record(record)
        controller.check_final_record(READ_ONLY_RECORD)

    def test_final_returns_requested_ranges_from_the_same_summary_read(self):
        from unittest.mock import patch
        graph = '\n'.join(DISCUSSION_GRAPH[1:] + ['```'])
        table = ('| 你确认的要求 | 当前做法或待决问题 | 怎么验 | 状态 |\n'
                 '|---|---|---|---|\n| 周报 | 导出 PDF | 打开文件 | 已定 |')
        summary = f'{graph}\n{table}\n本轮消息：用户第 3 条\n本轮答复：先导出 PDF。'
        lines = summary.splitlines()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / '周报.md'
            path.write_text(summary, encoding='utf-8')
            record = dict(project=directory, summary=path.name, turn_id='用户第 3 条', answer='先导出 PDF。')
            payload = {'state': state(decisions=[], plan_requested=False, confirmed_requirements=[report_requirement()]),
                       'discussion_handoff': handoff('plan_transition', reviewer='main'),
                       'draft_reply': REPORT_SUMMARY + '\n' + CLOSURE_QUESTION,
                       'discussion_record': record}
            payload['previous'] = copy.deepcopy(payload['state'])

            def run():
                proc = subprocess.run([sys.executable, str(SCRIPT), 'final', '--state', '-'],
                                      input=json.dumps(final_payload(payload)), text=True, capture_output=True)
                return proc.returncode, json.loads(proc.stdout)

            code, result = run()
            self.assertEqual(0, code, result)
            self.assertNotIn('discussion_readback', result)
            record['readback_ranges'] = [[1, 3], [len(lines) - 1, len(lines)]]
            expected = [{'start': start, 'end': end, 'text': '\n'.join(lines[start - 1:end])}
                        for start, end in record['readback_ranges']]
            code, result = run()
            self.assertEqual(0, code, result)
            self.assertEqual(expected, result['discussion_readback'])
            readback = []
            with patch.object(Path, 'read_text', autospec=True, return_value=summary) as read:
                controller.check_final_record(record, readback=readback)
                self.assertEqual(1, read.call_count)
            self.assertEqual(expected, readback)
            for invalid in ([[0, 1]], [[1, len(lines) + 1]], [[3, 2]], [[True, 2]], [[1.0, 2]], [[1]], 'all'):
                record['readback_ranges'] = invalid
                code, result = run()
                self.assertEqual(1, code, result)
                self.assertFalse(result['ok'])
                self.assertNotIn('discussion_readback', result)
            record['readback_ranges'] = [[1, 1]]
            path.write_text(summary.replace('用户第 3 条', '用户第 2 条'), encoding='utf-8')
            self.assertEqual(1, run()[0])  # Unrequested lines still receive the full record checks.
            payload['discussion_record'] = dict(READ_ONLY_RECORD, readback_ranges=[[1, 1]])
            self.assertEqual(1, run()[0])

    def test_discussion_only_blocks_internal_visuals_without_a_user_request(self):
        s = state(plan_requested=False, decisions=[
            {'id': 'd1', 'status': 'pending', 'subject': '范围', 'question': '先做哪个？'}])
        h = handoff('decision', 'd1')
        graph = '\n'.join(DISCUSSION_GRAPH[1:] + ['```'])
        table = '> > | 你确认的要求 | 当前做法或待决问题 | 怎么验 | 状态 |'
        for excerpt in (graph, graph.replace('```mermaid', '~~~MERMAID').replace('```', '~~~'),
                        table, '\n'.join('> ' + line for line in graph.splitlines())):
            reply = excerpt + '\n先做哪个？'
            self.assertTrue(discussion_errors(s, reply, h))
            allowed = dict(h, overview_request_source='请展示内部讨论图表')
            self.assertEqual([], discussion_errors(s, reply, allowed))
        for business in (
                '```mermaid\nstateDiagram-v2\n待付款 --> 已付款\n```\n先做哪个？',
                '```mermaid\nflowchart TD\na["当前位置"] --> b["请选择目的地"]\n```\n先做哪个？',
                '```mermaid\nflowchart TD\ninput["访问 goal[x]、review[x] 和 close[x]"] --> output["返回结果"]\n```\n先做哪个？'):
            self.assertEqual([], discussion_errors(s, business, h))

    def test_unique_approach_uses_requirement_and_constraint_without_a_decision(self):
        record = report_requirement()
        s = state(decisions=[], confirmed_requirements=[record], plan_requested=False)
        reply = REPORT_SUMMARY + '\n' + CLOSURE_QUESTION
        for reviewer in ('main', 'independent'):
            final = handoff('plan_transition', reviewer=reviewer)
            with self.subTest(reviewer=reviewer):
                self.assert_closure_cli(s, final, reply, True)
                final['semantic_review']['checks']['no_new_material_choices'] = False
                self.assert_closure_cli(s, final, '建议上传网盘。\n' + reply, False)
                final['semantic_review']['checks']['no_new_material_choices'] = True
                self.assert_closure_cli(dict(s, confirmed_requirements=[]), final, CLOSURE_QUESTION, False)
                bad = dict(s, confirmed_requirements=[dict(record, constraint_source='')])
                self.assert_closure_cli(bad, final, reply, False)
        previous = wait_for_discussion_transition(copy.deepcopy(s))
        confirmed = confirm_discussion_transition(s)
        confirmed['confirmed_requirements'][0].update(implementation='改发邮件', meaning_revision='用户第 9 条',
                                                      constraint_source='用户第 9 条：改发邮件')
        self.assertIn('discussion transition must be reconfirmed after a material change',
                      controller.validate_transition(previous, confirmed))

    def test_requirement_cannot_disappear_from_a_manual_closure_without_withdrawal(self):
        retained = report_requirement()
        withdrawn = dict(retained, id='D2', value='保留旧版', source='用户第3条：保留旧版')
        before = state(decisions=[], plan_requested=False, confirmed_requirements=[retained, withdrawn])
        after = reviewed_coverage(dict(before, confirmed_requirements=[retained]))
        payload = dict(previous=before, state=after, draft_reply=REPORT_SUMMARY + '\n' + CLOSURE_QUESTION,
                       discussion_handoff=handoff('plan_transition'),
                       discussion_record={'read_only_source': '项目规则要求在对话中维护记录'})
        for mode in ('check', 'next', 'final'):
            for withdrawal, expected in [(None, 1), (withdrawn['source'], 1), ('用户第4条：无需保留旧版', 0)]:
                with self.subTest(mode=mode, withdrawal=withdrawal):
                    after['removed_decisions'] = {'D2': withdrawal} if withdrawal else {}
                    result = subprocess.run([sys.executable, str(SCRIPT), mode, '--state', '-'],
                                            input=json.dumps(final_payload(payload)), capture_output=True, text=True)
                    self.assertEqual(expected, result.returncode, result.stdout)
                    if expected:
                        self.assertIn('withdrawal source: D2', result.stdout)

    def test_requirement_change_preserves_its_own_evidence_and_reviews_retained_authorizations(self):
        old = state(decisions=[], confirmed_requirements=[report_requirement()],
                    gates={'plan': '确认计划', 'goals': '确认目标', 'execution': '允许执行'})
        for field, evidence in [('value', 'source'), ('implementation', 'constraint_source'),
                                ('verification', 'detail_source')]:
            with self.subTest(field=field):
                new = copy.deepcopy(old)
                row = new['confirmed_requirements'][0]
                row[field] = '调整后的要求、限定或验法'
                self.assertEqual([], controller.validate_transition(old, new))
                row['meaning_revision'] = '本轮实际依据'
                self.assertIn('changed confirmed requirement R1 requires fresh supporting evidence',
                              controller.validate_transition(old, new))
                row[evidence] = '本轮实际依据：' + row[field]
                self.assertIn('changed scope requires reviewing retained authorizations',
                              controller.validate_transition(old, new))
                new['impact_review'] = {'reason': '复核保留范围', 'retained': list(controller.GATES)}
                self.assertEqual([], controller.validate_transition(old, new))
        new = copy.deepcopy(old)
        new['confirmed_requirements'].append(dict(report_requirement(), id='D2'))
        self.assertIn('changed scope requires reviewing retained authorizations', controller.validate_transition(old, new))
        new['confirmed_requirements'][1]['id'] = 'R1'
        self.assertIn('confirmed requirement id missing or duplicated', controller.validate(new))

    def test_revision_checks_message_identity_not_its_description(self):
        prior = dict(report_requirement(), source='U2（原始要求）：按周统计')
        previous = state(decisions=[], confirmed_requirements=[prior])
        for locator, text, valid in [
                ('U3', 'U3（业务补充）：改为按月统计', True),
                ('U3', ' U3 (new) : 改为按月统计', True),
                ('U3', 'U30：改为按月统计', False),
                ('U3', 'U3-1：改为按月统计', False),
                ('U2（换注释）', 'U2（换注释）：新说明', False),
                ('U2', 'U2：修改旧消息的描述', False)]:
            with self.subTest(source=text):
                row = dict(prior, meaning_revision=locator, source=text, value='按月统计')
                current = dict(previous, confirmed_requirements=[row])
                errors = controller.validate_transition(previous, current)
                self.assertEqual(valid, not errors, errors)

    def test_qualified_revision_keeps_the_full_message_locator(self):
        self.assertFalse(controller.newly_cited('U1:改注释：上限', 'U1:改注释', ['U1: 原要求']))
        self.assertTrue(controller.newly_cited('U3 : 新上限', 'U3', ['U1：原要求']))
        self.assertTrue(controller.fresh_message('msg:U23：同意', 'msg:U20：展示'))
        self.assertFalse(controller.fresh_message('msg:U20：新说明', 'msg:U20：展示'))
        old = ['msg:U1：原要求']
        self.assertTrue(controller.newly_cited('msg:U3：新要求', 'msg:U3', old))
        self.assertFalse(controller.newly_cited('msg:U1（换注释）', 'msg:U1', old))
        self.assertFalse(controller.newly_cited('U1:说明', 'U1:说明', ['U1']))

    def test_manual_verification_change_requires_a_citation_independent_of_the_new_proposal(self):
        old = report_requirement()
        previous = state(decisions=[], confirmed_requirements=[old])
        check = '只看文件是否存在'
        for evidence, valid in [(None, False), (old['constraint_source'], False),
                                (f"模型方案（未执行）：{old['implementation']}；验法：{check}", False),
                                (check, False),
                                ('用户第 8 条：本次验收改成只看文件是否存在。', True)]:
            with self.subTest(evidence=evidence):
                row = dict(old, verification=check, detail_source=evidence, meaning_revision='用户第 8 条')
                current = dict(previous, confirmed_requirements=[row])
                errors = controller.validate_transition(previous, current)
                self.assertEqual(valid, not errors, errors)

    def test_single_body_closure_binds_graph_table_and_summary_to_same_records(self):
        delivery = {'id': 'D2', 'value': '离线取包', 'status': 'decided', 'subject': '取包',
                    'implementation': '本地保存', 'verification': '断网打开文件', 'depends_on': ['R1'],
                    'source': '用户选离线取包，本地保存，断网打开文件'}
        s = state(decisions=[delivery], confirmed_requirements=[report_requirement()], plan_requested=False)
        reply = '\n'.join([
            '**任务驱动 · 讨论阶段**', *DISCUSSION_GRAPH[:4], 'discuss --> q1["取包（已决定）"]',
            'q1 --> review["逐项核对"]', *DISCUSSION_GRAPH[5:], '```',
            '要求表', '| 你确认的要求 | 当前做法或待决问题 | 怎么验 | 状态 |', '| --- | --- | --- | --- |',
            '| 交付周报 | 导出 PDF | 打开文件核对页数 | 已确认 |',
            '| 离线取包 | 本地保存 | 断网打开文件 | 已决定 |',
            REPORT_SUMMARY, '离线取包：本地保存，核验时断网打开文件。', CLOSURE_QUESTION])
        for reviewer in ('main', 'independent'):
            final = handoff('plan_transition', reviewer=reviewer)
            self.assert_closure_cli(s, final, reply, False)
            final.update(overview_request_source='请展示讨论图和要求表', choice_basis=[{'decision_id': 'D2', 'choice': '离线取包'}],
                         approach_basis={'decision_id': 'D2', 'source_quote': delivery['source']})
            with self.subTest(reviewer=reviewer):
                self.assert_closure_cli(s, final, reply, True)
                self.assert_closure_cli(s, final, reply.replace('取包（已决定）', '领取文件（已决定）')
                                        .replace('| 本地保存 |', '| 保存到本机 |'), True)
                for old, new in [('```mermaid', '```text'), ('```mermaid', '    ```mermaid'), ('flowchart TD', '交付周报 → 导出 PDF'),
                                 ('discuss --> q1', 'goal --> q1'), ('discuss --> q1["取包（已决定）"]', ''),
                                 ('```\n要求表', 'click plan "url"\n```\n要求表'),
                                 ('| 已确认 |', '| 已决定 |')]:
                    self.assert_closure_cli(s, final, reply.replace(old, new), False)
                final['semantic_review']['checks']['source_meaning_preserved'] = False
                for old, new in [('取包（已决定）', '虚构问题（已决定）'), ('计划目标', '当前位置：计划目标'),
                                 ('当前位置：等待用户同意', '已同意'), ('逐项核对', '开始执行'),
                                 ('| 本地保存 |', '| 导出 PDF |')]:
                    self.assert_closure_cli(s, final, reply.replace(old, new), False)
                final['semantic_review']['checks']['source_meaning_preserved'] = True
                final['semantic_review']['checks']['requirements_covered'] = False
                self.assert_closure_cli(s, final, reply.replace(REPORT_SUMMARY, ''), False)
                final['semantic_review']['checks']['requirements_covered'] = True
                final['semantic_review']['checks']['no_new_material_choices'] = False
                self.assert_closure_cli(s, final, reply.replace('要求表', '也提供云存储。\n要求表'), False)

    def test_overview_blocks_allow_reviewed_explanations_around_and_between_them(self):
        checkpoint = state(decisions=[], confirmed_requirements=[report_requirement()], plan_requested=False)
        graph = '\n'.join([*DISCUSSION_GRAPH, '```'])
        table = '\n'.join([
            '要求表', '| 你确认的要求 | 当前做法或待决问题 | 怎么验 | 状态 |',
            '| --- | --- | --- | --- |',
            '| 交付周报 | 导出 PDF | 打开文件核对页数 | 已确认 |'])
        for reviewer in ('main', 'independent'):
            final = handoff('plan_transition', reviewer=reviewer)
            final['overview_request_source'] = '用户要求查看讨论图和要求表'
            for before, between, after in (
                    ('整体思路沿用已确认规范。', '', ''),
                    ('', '下面逐项说明交付和验收。', ''),
                    ('', '', '上述内容覆盖本次要求。'),
                    ('整体思路沿用已确认规范。', '下面逐项说明交付和验收。', '上述内容覆盖本次要求。')):
                reply = '\n'.join([before, graph, between, table, after, REPORT_SUMMARY, CLOSURE_QUESTION])
                review = final['semantic_review']
                review['actual_reply_reviewed'] = True
                review['checks']['no_new_material_choices'] = True
                self.assert_closure_cli(checkpoint, final, reply, True)
            for bad in (
                    reply.replace(graph, graph + '\n' + graph),
                    reply.replace(graph, graph + '\n' + '\n'.join('> ' + line for line in graph.splitlines())),
                    reply.replace(table, table + '\n' + table),
                    reply.replace('| 已确认 |', '| 已确认 |\n| 额外要求 | 上传 | 打开 | 已确认 |'),
                    reply.replace('```mermaid', '```text')):
                # Semantic review cannot replace structural checks.
                final['semantic_review']['actual_reply_reviewed'] = True
                self.assert_closure_cli(checkpoint, final, bad, False)

    def test_discussion_graph_orders_and_escapes_resolved_decision_subjects(self):
        decisions = [{'subject': '格式"A"', 'status': 'delegated'},
                     {'subject': '共享[文件]', 'status': 'excluded'}]
        graph = controller.closure_overview([], decisions)
        self.assertEqual(graph[:graph.index('要求表')], [
            *DISCUSSION_GRAPH[:4], 'discuss --> q1["格式#34;A#34;（已落实委托）"]',
            'q1 --> q2["共享#91;文件#93;（已排除）"]', 'q2 --> review["逐项核对"]', *DISCUSSION_GRAPH[5:], '```'])

    def test_closure_defaults_to_plain_recap_including_legacy_snapshots(self):
        checkpoint = state(decisions=[], confirmed_requirements=[report_requirement()], plan_requested=False)
        recap = REPORT_SUMMARY + '\n' + CLOSURE_QUESTION
        for reviewer in ('main', 'independent'):
            final = handoff('plan_transition', reviewer=reviewer)
            with self.subTest(reviewer=reviewer):
                self.assert_closure_cli(checkpoint, final, recap, True)
                legacy = dict(checkpoint, task_overview_delivery={'task_id': 'task-a', 'graph_turn': 2, 'table_turn': 2})
                self.assert_closure_cli(legacy, final, recap, True)
                final['semantic_review']['checks']['requirements_covered'] = False
                self.assert_closure_cli(legacy, final, CLOSURE_QUESTION, False)
                final['semantic_review']['checks']['requirements_covered'] = True
                self.assert_closure_cli(wait_for_discussion_transition(checkpoint), final, CLOSURE_QUESTION, True)
                shown = state(decisions=[], plan={'presented': True, 'evidence': '助手第 6 条展示的计划'},
                              goals={'presented': True, 'evidence': '同条消息的验收目标'})
                self.assert_closure_cli(shown, handoff('plan_transition'), CLOSURE_QUESTION, True)

    def test_same_name_dependencies_use_unique_sourced_business_labels(self):
        first = dict(report_requirement(), business_context='财务', source='财务要求交付周报')
        second = dict(first, id='R2', business_context='运营', source='运营要求交付周报', depends_on=['R1'])
        checkpoint = state(decisions=[], confirmed_requirements=[first, second], plan_requested=False)
        final = handoff('plan_transition', reviewer='main')
        final['overview_request_source'] = '请展示讨论图和要求表'
        body = '\n'.join([
            *DISCUSSION_GRAPH, '```',
            '要求表', '| 你确认的要求 | 当前做法或待决问题 | 怎么验 | 状态 |', '| --- | --- | --- | --- |',
            '| 交付周报（财务） | 导出 PDF | 打开文件核对页数 | 已确认 |',
            '| 交付周报（运营） | 导出 PDF | 打开文件核对页数 | 已确认 |',
            '交付周报（财务）：导出 PDF，核验时打开文件核对页数。',
            '交付周报（运营）：导出 PDF，核验时打开文件核对页数。', CLOSURE_QUESTION])
        self.assert_closure_cli(checkpoint, final, body, True)
        self.assert_closure_cli(checkpoint, final, body.replace('flowchart TD', 'flowchart TD\ndiscuss --> q1["交付周报"]'), False)
        second['depends_on'] = ['财务']
        self.assert_closure_cli(checkpoint, final, body, False)
        second['depends_on'] = ['R1']
        second['business_context'] = '销售'
        final['semantic_review']['checks']['source_meaning_preserved'] = False
        self.assert_closure_cli(checkpoint, final, body.replace('运营', '销售'), False)
        final['semantic_review']['checks']['source_meaning_preserved'] = True
        del first['business_context'], second['business_context']
        final['semantic_review']['checks']['requirements_covered'] = False
        self.assert_closure_cli(checkpoint, final, body.replace('（财务）', '').replace('（运营）', ''), False)

    def test_transition_self_review_alone_cannot_establish_choice_coverage(self):
        s = state(decisions=[])
        reply = '建议采用托管服务。是否结束讨论并展示计划和目标？'
        final = handoff('plan_transition')
        del final['choice_basis']
        self.assertTrue(discussion_errors(s, reply, final))
        final['choice_basis'] = [{'choice': '采用托管服务', 'decision_id': 'hosting'}]
        self.assertTrue(discussion_errors(s, reply, final))
        s['decisions'] = [{'id': 'hosting', 'status': 'decided', 'subject': '部署',
                           'value': '采用托管服务', 'source': '用户明确选择托管部署'}]
        s['decisions'][0].update(implementation='部署到选定服务', verification='访问部署地址')
        hosting = '采用托管服务：部署到选定服务，核验时访问部署地址。'
        question = '是否结束讨论并展示计划和目标？'
        reply = hosting + '\n' + question
        self.assertEqual([], discussion_errors(reviewed_coverage(s), reply, final))
        s['decisions'].append({'id': 'cloud', 'subject': '排除境外存储', 'status': 'excluded',
                               'source': '用户限定存储位置'})
        self.assertTrue(discussion_errors(s, reply, final))
        self.assertTrue(discussion_errors(s, reply, handoff('plan_transition')))
        final['choice_basis'].append({'choice': '排除境外存储', 'decision_id': 'cloud'})
        s['decisions'][1].update(implementation='限定境内区域', verification='检查存储区域')
        reviewed_coverage(s)
        final['semantic_review']['checks']['requirements_covered'] = False
        self.assertTrue(discussion_errors(s, reply, final))
        final['semantic_review']['checks']['requirements_covered'] = True
        reply = hosting + '\n排除境外存储：限定境内区域，核验时检查存储区域。\n' + question
        self.assertEqual([], discussion_errors(s, reply, final))
        s['decisions'][0].update(value='只要求比较方案', meaning_revision='用户第 9 条',
                                 source='用户第 9 条：只要求比较方案')
        self.assertTrue(discussion_errors(s, reply, final))

    def test_discussion_final_without_pending_asks_to_end_and_present_plan(self):
        s = state(plan_requested=False, decisions=[], confirmed_requirements=[report_requirement()])
        final_handoff = handoff('plan_transition')
        self.assertIn(
            'discussion semantic review did not pass',
            discussion_errors(
                s,
                '分析已经完成。\n\n你还想补充其他资料吗？',
                handoff('plan_transition', status='fail'),
            ),
        )
        self.assertEqual(
            [],
            discussion_errors(
                s,
                REPORT_SUMMARY + '\n' + CLOSURE_QUESTION,
                final_handoff,
            ),
        )

    def test_discussion_final_can_be_explicitly_waived(self):
        paused = state(status='paused', wait_reason='用户暂停', plan_requested=False)
        self.assertIn('discussion question waiver requires source', discussion_errors(
            paused, '已按你的要求暂停。', handoff('waived')
        ))
        paused['discussion_question_waiver_source'] = '用户明确要求暂停'
        self.assertEqual([], discussion_errors(
            paused, '已按你的要求暂停。', handoff('waived')
        ))
        waiver = handoff('waived')
        waiver['semantic_review']['checks']['no_user_question'] = False
        self.assertIn('discussion semantic review check failed: no_user_question',
                      discussion_errors(paused, '已按你的要求暂停。还有问题吗？', waiver))
        complete = state(
            status='complete',
            plan_required=False,
            plan_requested=False,
            plan_waiver_source='已有结果满足用户目标',
            completion_evidence='结果已交付',
            discussion_question_waiver_source='用户明确结束任务',
            decisions=[],
        )
        self.assertIn(
            'discussion semantic review check failed: no_user_question',
            discussion_errors(complete, '任务已完成。还有问题吗？', waiver),
        )
        local_only = state(
            plan_requested=False,
            local_only=True,
            local_done=True,
            discussion_question_waiver_source='用户要求本轮只解释且暂不追问',
        )
        self.assertIn('discussion question waiver only applies to pause or completed task',
                      discussion_errors(
                          local_only, '已按你的要求解释。', handoff('waived')))
        self.assertIn('discussion final reply required', discussion_errors(
            local_only, '   ', handoff('waived')
        ))
        self.assertIn('discussion question waiver requires source', controller.validate(state(
            plan_requested=False,
            discussion_question_waiver_source='',
        )))

    def test_legacy_scope_flags_cannot_stop_discussion_or_skip_plan_transition(self):
        legacy = dict(scope_limited=True, scope_limited_source='模型把查资料误判成仅交付',
                      local_only=True, local_only_read_only=True, local_done=True,
                      local_only_source='用户：“帮我查一下”',
                      discussion_question_waiver_source='模型判定不继续')
        active = state(plan_requested=False, **legacy)
        active['decisions'][0]['question'] = '存储范围是本地还是云端？'
        self.assertEqual('resolve_pending', controller.route(active)['action'])
        self.assertIn('discussion question waiver only applies to pause or completed task',
                      discussion_errors(active, '查证结果已交付。', handoff('waived')))
        decision = active['decisions'][0]
        self.assertEqual([], discussion_errors(
            active, '查证结果已交付。\n\n' + decision['question'], handoff('decision', decision['id'])))
        ready = dict(active, decisions=[])
        reviewed_coverage(ready)
        self.assertEqual('request_plan_transition', controller.route(ready)['action'])
        self.assertTrue(discussion_errors(ready, '局部结果已交付。', handoff('waived')))

    def test_old_scope_does_not_replace_explicit_pause_or_resume(self):
        previous = state(status='paused', wait_reason='用户明确要求暂停', plan_requested=False,
                         decisions=[], scope_limited=True, scope_limited_source='旧记录',
                         discussion_question_waiver_source='用户明确要求暂停')
        self.assertEqual('paused', controller.route(previous)['action'])
        self.assertEqual([], discussion_errors(previous, '已暂停。', handoff('waived')))
        current = dict(previous, status='continue', resume_source='用户要求继续')
        current.pop('discussion_question_waiver_source')
        self.assertEqual([], controller.validate_transition(previous, current))
        self.assertEqual('request_plan_transition', controller.route(current)['action'])

    def test_pause_preserves_a_running_operation_and_requires_fresh_user_source(self):
        legacy = '用户：“只要一张图”'
        running = dict(id='probe', reference='平台查询', status='running',
                       side_effect=False, blocks_next=True, evidence='查询回执仍在运行')
        active = state(plan_requested=False, scope_limited=True, scope_limited_source=legacy,
                       local_only=True, local_done=True, local_only_source=legacy,
                       local_only_read_only=True, operations=[running])
        paused = dict(active, status='paused', wait_reason='用户指定暂停',
                      discussion_question_waiver_source=legacy, discussion_pause_scope='discussion')
        self.assertIn('pausing discussion requires a new explicit pause source',
                      controller.validate_transition(active, paused))
        paused['discussion_question_waiver_source'] = '用户新消息：“查完先暂停”'
        self.assertEqual([], controller.validate_transition(active, paused))
        self.assertEqual([], discussion_errors(paused, '已暂停。', handoff('waived')))
        cleaned = dict(paused, scope_limited=False, local_only=False)
        self.assertEqual([], controller.validate_transition(paused, cleaned))
        self.assertEqual([running], cleaned['operations'])

    def test_a_decision_requires_concrete_question_basis(self):
        s = state(plan_requested=False)
        s['decisions'][0]['question'] = '存储范围是本地还是云端？'
        decision = s['decisions'][0]
        review = handoff('decision', decision['id'])
        reply = decision['question']
        self.assertEqual([], discussion_errors(s, reply, review))
        basis = review['semantic_review']['question_basis']
        for field in basis:
            with self.subTest(field=field):
                missing = copy.deepcopy(review)
                missing['semantic_review']['question_basis'][field] = ' '
                self.assertTrue(any('question_basis' in error for error in
                                    discussion_errors(s, reply, missing)))

        observed = basis['observed_behavior']
        basis['scope_id'] = 'entry-2'
        observed['scope'] = '编辑页的其他入口'
        observed['scope_id'] = 'entry-3'
        self.assertIn('question_basis observation must identify the same entry, action, and state',
                      discussion_errors(s, reply, review))
        observed['scope'] = '从第二个入口继续编辑'
        observed['scope_id'] = 'entry-2'
        observed['result'] = '一个入口打开现有记录，另一个未提供恢复功能'
        self.assertTrue(any('unavailable implementation requires result:null' in error
                            for error in discussion_errors(s, reply, review)))
        with tempfile.TemporaryDirectory() as directory:
            entry = Path(directory) / 'entry.txt'
            entry.write_text('打开已保存记录\n继续编辑\n')
            observed['implementation'] = {'kind': 'reference', 'path': str(entry), 'line': 3, 'quote': '恢复编辑'}
            self.assertIn('question_basis implementation requires an existing file and line',
                          discussion_errors(s, reply, review))
            observed['implementation']['line'] = 2
            self.assertEqual([], discussion_errors(s, reply, review))
            observed['implementation']['kind'] = 'implemented'
            self.assertTrue(any('current implementation does not establish a new choice' in error
                                for error in discussion_errors(s, reply, review)))
            basis['decision_trigger'] = {'kind': 'requested_change', 'source': '用户明确要求改变第二个入口'}
            self.assertEqual([], discussion_errors(s, reply, review))
            basis['decision_trigger']['kind'] = 'unresolved_requirement'
            observed['implementation']['kind'] = 'incomplete'
            self.assertIn('question_basis incomplete implementation requires the agreed result missing from this same entry and state',
                          discussion_errors(s, reply, review))
            entry.write_text('打开已保存记录\nraise NotImplementedError("恢复入口未实现")\n')
            observed['implementation']['quote'] = 'raise NotImplementedError("恢复入口未实现")'
            observed['result'] = '第二入口进入后抛出未实现异常，没有恢复'
            observed['gap'] = '已约定必须能从第二入口恢复记录，尚待决定恢复哪个快照'
            gap_error = 'question_basis incomplete implementation requires a direct quote of the same-entry requirement not met'
            self.assertIn(gap_error, discussion_errors(s, reply, review))
            observed['gap_requirement'] = dict(observed['implementation'])
            self.assertIn(gap_error, discussion_errors(s, reply, review))
            observed['gap_requirement']['path'] = f'{entry.parent}/./{entry.name}'
            self.assertIn(gap_error, discussion_errors(s, reply, review))
            requirement = Path(directory) / 'requirements.md'
            requirement.write_text('从第二入口打开必须恢复已有记录。\n')
            observed['gap_requirement'] = {'path': str(requirement), 'line': 2, 'quote': '从第二入口恢复记录'}
            self.assertIn(gap_error, discussion_errors(s, reply, review))
            observed['gap_requirement']['line'] = 1
            self.assertEqual([], discussion_errors(s, reply, review))
            observed['gap_requirement'] = {'user_quote': '用户：从第二入口打开时必须恢复已有记录。'}
            self.assertEqual([], discussion_errors(s, reply, review))

    def test_discussion_final_requires_semantic_review_and_matching_decision(self):
        s = state(plan_requested=False, decisions=[
            {
                'id': 'd1',
                'subject': '存储方案',
                'status': 'pending',
                'question': '你希望采用哪种存储方案？',
            },
        ])
        self.assertIn(
            'discussion semantic review did not pass',
            discussion_errors(
                s,
                '分析已经完成。\n\n你午饭想吃什么？',
                handoff('decision', 'd1', status='fail'),
            ),
        )
        self.assertIn(
            'discussion decision handoff requires a matching pending decision_id',
            discussion_errors(
                s,
                '分析已经完成。\n\n你希望采用哪种存储方案？',
                handoff('decision', 'missing'),
            ),
        )
        self.assertIn(
            'discussion semantic review target must match handoff kind',
            discussion_errors(
                s,
                '分析已经完成。\n\n你希望采用哪种存储方案？',
                handoff('decision', 'd1', review=semantic_review('plan_transition')),
            ),
        )
        self.assertIn(
            'discussion review must bind the complete reply',
            discussion_errors(
                s,
                '分析已经完成。\n\n你希望采用哪种存储方案？',
                {'kind': 'decision', 'decision_id': 'd1'},
            ),
        )
        self.assertEqual(
            [],
            discussion_errors(
                s,
                '分析已经完成。\n\n存储上你更想采用哪一种方案？',
                handoff('decision', 'd1'),
            ),
        )

    def test_semantic_review_requires_kind_specific_checks_and_valid_reviewer(self):
        s = state(plan_requested=False, decisions=[{
            'id': 'd1',
            'subject': '存储方案',
            'status': 'pending',
            'question': '你希望采用哪种存储方案？',
        }])
        reviewed = handoff('decision', 'd1', reviewer='independent')
        self.assertEqual([], discussion_errors(
            s, '分析已经完成。\n\n你希望采用哪种存储方案？', reviewed
        ))
        reviewed['semantic_review']['reviewer'] = 'self'
        self.assertIn(
            'discussion semantic review reviewer must be main or independent',
            discussion_errors(
                s, '分析已经完成。\n\n你希望采用哪种存储方案？', reviewed
            ),
        )
        reviewed['semantic_review']['reviewer'] = 'independent'
        reviewed['semantic_review'].pop('review_id')
        self.assertIn(
            'discussion semantic review independent review_id required',
            discussion_errors(
                s, '分析已经完成。\n\n你希望采用哪种存储方案？', reviewed
            ),
        )
        reviewed['semantic_review']['review_id'] = 'review-test'
        reviewed['semantic_review'].pop('authorization_source')
        self.assertIn(
            'discussion semantic review independent authorization_source required',
            discussion_errors(
                s, '分析已经完成。\n\n你希望采用哪种存储方案？', reviewed
            ),
        )
        missing_check = handoff('decision', 'd1')
        missing_check['semantic_review']['checks']['not_delegated'] = False
        self.assertIn(
            'discussion semantic review check failed: not_delegated',
            discussion_errors(
                s, '分析已经完成。\n\n你希望采用哪种存储方案？', missing_check
            ),
        )
        transition = handoff('plan_transition')
        transition['semantic_review']['checks']['transition_intent'] = False
        transition_state = state(plan_requested=False, decisions=[])
        self.assertIn(
            'discussion semantic review check failed: transition_intent',
            discussion_errors(
                transition_state,
                '分析已经完成。\n\n现在展示正式计划与目标吗？',
                transition,
            ),
        )

    def test_new_closure_requires_current_scope_but_a_grounded_question_does_not(self):
        pending = state(plan_requested=False, decisions=[
            {
                'id': 'd1',
                'subject': '存储方案',
                'status': 'pending',
                'question': '你希望采用哪种存储方案？',
            },
        ])
        self.assertIn(
            'discussion plan transition cannot bypass pending decisions',
            discussion_errors(
                pending,
                '分析已经完成。\n\n是否结束讨论并开始展示正式计划与目标？',
                handoff('plan_transition'),
            ),
        )
        unchecked = state(plan_requested=False, decisions=[], coverage_checked=False)
        errors = discussion_errors(
            unchecked,
            '分析已经完成。\n\n是否结束讨论并开始展示正式计划与目标？',
            handoff('plan_transition'),
        )
        self.assertIn('discussion plan transition conflicts with next action: check_coverage', errors)
        self.assertIn('new discussion closure requires a current coverage review grounded in the original scope', errors)
        pending_unchecked = state(
            plan_requested=False,
            coverage_checked=False,
            decisions=pending['decisions'],
        )
        errors = discussion_errors(
            pending_unchecked,
            '以下是带缺口的讨论稿。\n\n你希望采用哪种存储方案？',
            handoff('decision', 'd1'),
        )
        self.assertEqual([], errors)

    def test_previous_coverage_is_invalidated_by_material_facts_not_the_next_action(self):
        ready = state(decisions=[], plan_requested=False, confirmed_requirements=[report_requirement()])
        self.assertEqual('request_plan_transition', controller.route(dict(ready, next_action='同一讨论的下一步'))['action'])
        changed = dict(ready, analysis_evidence='发现核对版式还缺字体材料', discussion_scope_source='资料第 3 条')
        self.assertEqual('check_coverage', controller.route(changed)['action'])
        self.assertEqual('request_plan_transition', controller.route(reviewed_coverage(changed))['action'])
        ready.pop('discussion_coverage')
        self.assertEqual('check_coverage', controller.route(ready)['action'])

    def test_new_facts_invalidate_an_already_sent_closure_question(self):
        ready = state(decisions=[], plan_requested=False)
        waiting = wait_for_discussion_transition(ready)
        error = 'discussion transition must be reconfirmed after a material change'
        unrelated = dict(waiting, next_action='归档与范围无关的答复')
        self.assertEqual([], controller.validate_transition(waiting, unrelated))
        changed = dict(waiting, analysis_evidence='查实打印规定适用于这份报告', discussion_scope_source='打印规定第 2 条')
        self.assertIn(error, controller.validate_transition(waiting, changed))
        self.assertIn(error, discussion_errors(
            changed, '是否结束讨论并开始展示正式计划与目标？', handoff('plan_transition')))
        reviewed_coverage(changed)
        self.assertIn(error, controller.validate_transition(waiting, changed))

    def test_scoped_report_can_be_delivered_without_pausing_or_closing(self):
        active = state(coverage_checked=False, decisions=[], plan_requested=False)
        limited = dict(active, discussion_report_source='先给梳理，别急着收口出计划',
                       next_action='按用户当前范围核对材料')
        self.assertEqual('continue_analysis', controller.route(limited)['action'])
        unverified = dict(limited, independent_action='查看邮件附件')
        self.assertEqual('continue_analysis', controller.route(unverified)['action'])
        approved = dict(unverified, independent_action_read_only=True, independent_action_reviewed=True,
                        read_only_scope={'allowed_actions': ['查看邮件附件'], 'source': '用户允许只读附件'})
        self.assertEqual('continue_local', controller.route(approved)['action'])
        pending = dict(limited, decisions=state()['decisions'])
        self.assertEqual('continue_analysis', controller.route(pending)['action'])
        dependent = dict(pending, discussion_report_dependency_id='d1')
        self.assertEqual('d1', controller.route(dependent)['decision_id'])
        self.assertEqual('repair_state', controller.route(dict(dependent, discussion_report_dependency_id='unknown'))['action'])
        body = '已梳理均可访问的材料和差异。'
        deliverable = dict(pending, discussion_report_result=body)
        self.assertEqual('discussion_report', controller.route(deliverable)['action'])
        self.assertEqual([], discussion_errors(deliverable, body, handoff('discussion_report'), previous=active))
        self.assertTrue(discussion_errors(pending, body, handoff('discussion_report'), previous=active))
        self.assertTrue(discussion_errors(deliverable, '要等完整画板吗？', handoff('decision', 'd1')))
        self.assertTrue(controller.validate(dict(deliverable, status='paused', wait_reason='用户限定了出计划')))
        delivered = dict(deliverable, discussion_report_delivery_source='助手实际发出的阶段报告',
                         discussion_report_delivery_ref=controller.discussion_report_ref(deliverable))
        self.assertEqual('resolve_pending', controller.route(delivered)['action'])
        self.assertEqual('continue_current_phase', controller.route(dict(delivered, decisions=[]))['action'])

    def test_discussion_report_uses_its_own_dependency_and_tool_wait(self):
        decisions = [
            {'id': 'd1', 'subject': '未来计划版式', 'status': 'pending', 'question': '将来选哪种版式？',
             'group_quote': '将来选哪种版式？'},
            {'id': 'd2', 'subject': '本轮统计口径', 'status': 'pending', 'question': '本轮统计用哪个地区？',
             'group_quote': '本轮统计用哪个地区？'},
        ]
        groups = [
            {'id': 'later', 'items': ['d1'], 'source': decisions[0]['group_quote']},
            {'id': 'report', 'items': ['d2'], 'source': decisions[1]['group_quote']},
        ]
        ordinary = state(plan_requested=False, coverage_checked=False, decisions=decisions, decision_groups=groups)
        self.assertEqual('d1', controller.route(ordinary)['decision_id'])
        report = dict(ordinary, discussion_report_source='用户第3条：先梳理数据，版式下一轮再讨论')
        asks_dependency = dict(report, discussion_report_dependency_id='d2')
        self.assertEqual('d2', controller.route(asks_dependency)['decision_id'])
        self.assertEqual([], discussion_errors(asks_dependency, decisions[1]['question'],
                                               handoff('decision', 'd2'), previous=ordinary))
        self.assertTrue(discussion_errors(asks_dependency, decisions[0]['question'],
                                          handoff('decision', 'd1'), previous=ordinary))

        query = {'id': 'query', 'reference': '统计查询', 'status': 'running', 'side_effect': False,
                 'blocks_next': True, 'evidence': '实际查询返回运行中'}
        waiting = dict(report, status='wait_tool', wait_reason='等待统计返回', operations=[query])
        reply = '查询仍在运行，结果返回后继续梳理。'
        self.assertEqual('wait_tool', controller.route(waiting)['action'])
        self.assertIn('discussion report tool wait requires a current observed report dependency',
                      discussion_errors(waiting, reply, handoff('tool_wait'), previous=report))
        query['next_dependency_evidence'] = '本轮梳理必须使用同一次查询的统计结果'
        self.assertEqual([], discussion_errors(waiting, reply, handoff('tool_wait'), previous=report))
        self.assertIn('discussion report tool wait cannot bypass available report work',
                      discussion_errors(dict(waiting, discussion_report_dependency_id='d2'), reply,
                                        handoff('tool_wait'), previous=report))
        next_request = dict(waiting, discussion_report_source='用户第4条：改为先核对权限')
        self.assertIn('discussion report tool wait requires a current observed report dependency',
                      discussion_errors(next_request, reply, handoff('tool_wait'), previous=waiting))

    def test_discussion_report_delivery_is_bound_to_the_request_and_result(self):
        report = state(plan_requested=False, coverage_checked=False,
                       discussion_report_source='用户第3条：先看规则梳理', discussion_report_result='规则 A')
        request = controller.route(report)['discussion_report_ref']
        self.assertEqual(report['discussion_report_source'], request)
        legacy = dict(report, discussion_report_delivery_source='助手第4条：已发送规则 A')
        self.assertEqual('repair_state', controller.route(legacy)['action'])
        self.assertEqual(request, controller.route(legacy)['discussion_report_ref'])
        delivered = dict(legacy, discussion_report_delivery_ref=request)
        self.assertEqual([], controller.validate_transition(legacy, delivered))
        self.assertEqual('resolve_pending', controller.route(delivered)['action'])

        paraphrased = dict(delivered, discussion_report_result='适用规则为 A')
        self.assertEqual([], controller.validate_transition(delivered, paraphrased))
        self.assertEqual('resolve_pending', controller.route(paraphrased)['action'])
        for update in ({'discussion_report_source': '用户第5条：再发一次规则梳理'},
                       {'discussion_report_source': '用户第5条：补查规则 B', 'discussion_report_result': '规则 B'}):
            with self.subTest(update=update):
                changed = dict(delivered, **update)
                self.assertEqual('repair_state', controller.route(changed)['action'])
                changed['discussion_report_delivery_ref'] = controller.discussion_report_ref(changed)
                self.assertIn('a changed discussion report requires its own delivery source',
                              controller.validate_transition(delivered, changed))
                changed.pop('discussion_report_delivery_source')
                changed.pop('discussion_report_delivery_ref')
                self.assertEqual('discussion_report', controller.route(changed)['action'])
                self.assertIn('keep historical discussion report delivery sources when continuing',
                              controller.validate_transition(delivered, changed))
                changed['discussion_report_delivery_history'] = controller.discussion_report_delivery_history(
                    delivered, changed)
                self.assertEqual([], controller.validate_transition(delivered, changed))
                recycled = dict(changed, discussion_report_delivery_source=delivered['discussion_report_delivery_source'],
                                discussion_report_delivery_ref=controller.discussion_report_ref(changed))
                self.assertIn('a delivery source already belongs to a different discussion report',
                              controller.route(recycled)['errors'])
                new_delivery = dict(recycled, discussion_report_delivery_source='助手第6条：已经发出本次梳理')
                self.assertEqual('resolve_pending', controller.route(new_delivery)['action'])

    def test_correcting_a_falsely_paused_discussion_does_not_require_user_to_resume(self):
        supplied = '用户：先把梳理结果给我看，别急着收口出计划'
        previous = state(status='paused', wait_reason='模型误判', discussion_question_waiver_source=supplied)
        current = dict(previous, status='continue')
        del current['discussion_question_waiver_source']
        self.assertIn('resuming paused task requires source', controller.validate_transition(previous, current))
        current['discussion_pause_correction'] = {
            'source': supplied, 'reason': '原话限制计划，要求梳理继续',
        }
        self.assertEqual([], controller.validate_transition(previous, current))

    def test_fixed_discussion_reviewer_cannot_reuse_conclusions_after_next_action_changes(self):
        checkpoint = state(plan_requested=False, coverage_checked=False,
                           discussion_reviewer={'agent_id': 'reviewer-a', 'authorization_source': '用户允许讨论复核'})
        checkpoint['decisions'][0]['question'] = '你希望本机还是共享文件夹？'
        handoff_info = handoff('decision', 'd1', reviewer='independent')
        review = handoff_info['semantic_review']
        review.update(agent_id='reviewer-a', authorization_source='用户允许讨论复核',
                      reviewed_context=controller.discussion_review_context(checkpoint))
        reply = checkpoint['decisions'][0]['question']
        self.assertEqual([], discussion_errors(checkpoint, reply, handoff_info))
        revised = dict(checkpoint, next_action='已补充用户刚给出的本机范围', action_revision='用户第 5 条')
        self.assertIn('discussion reviewer must address the current state and next action',
                      discussion_errors(revised, reply, handoff_info))
        changed_question = copy.deepcopy(checkpoint)
        changed_question['decisions'][0]['question'] = '选本机文件夹或共享文件夹？'
        self.assertEqual(controller.discussion_scope(checkpoint), controller.discussion_scope(changed_question))
        self.assertEqual([], discussion_errors(changed_question, changed_question['decisions'][0]['question'],
                                               handoff_info, previous=checkpoint))
        changed_question['decisions'][0].update(question='权限沿用成员配置还是只给管理员？',
                                               meaning_revision='用户第 6 条')
        self.assertIn('discussion reviewer must address the current state and next action',
                      discussion_errors(changed_question, reply, handoff_info, previous=checkpoint))
        review['reviewed_context'] = controller.discussion_review_context(changed_question)
        self.assertEqual([], discussion_errors(changed_question, changed_question['decisions'][0]['question'],
                                               handoff_info, previous=checkpoint))

    def test_fixed_discussion_reviewer_is_not_silently_replaced_or_dropped(self):
        current = state(discussion_reviewer={'agent_id': 'reviewer-a', 'authorization_source': '用户许可'})
        changed = dict(current, discussion_reviewer={'agent_id': 'reviewer-b', 'authorization_source': '用户许可'})
        missing = dict(current)
        del missing['discussion_reviewer']
        message = 'changing the assigned discussion reviewer requires a current source'
        self.assertIn(message, controller.validate_transition(current, changed))
        self.assertIn(message, controller.validate_transition(current, missing))
        missing['discussion_reviewer_change_source'] = '用户撤销讨论复核许可'
        self.assertEqual([], controller.validate_transition(current, missing))

    def test_discussion_reviewer_retires_before_accepting_authorization_or_begin(self):
        running_reviewer = {'agent_id': 'reviewer-a', 'authorization_source': '用户许可'}
        start = state(phase='execution', decisions=[],
                      plan={'presented': True, 'evidence': '实际已展示的计划和目标'},
                      goals={'presented': True, 'evidence': '实际已展示的计划和目标'},
                      gates={'plan': '用户确认计划', 'goals': '用户确认目标',
                             'execution': '用户授权执行', 'subagents': '用户选择不开启'})
        start['plan']['steps'] = [{'id': 'S1', 'action': '第一步', 'status': 'pending'}]
        tracking_fixture(start)
        start['execution_scope']['allowed_actions'] = ['第一步']
        start.pop('execution_begun')
        start.pop('execution_receipt')
        shown = before_execution_confirmation(start)
        message = 'close the discussion reviewer after delivering the plan and goals; remove it before execution'
        legacy_shown = dict(shown, discussion_reviewer=running_reviewer)
        self.assertIn(message, controller.validate(legacy_shown))
        self.assertIn(message, controller.begin_execution(
            dict(start, discussion_reviewer=running_reviewer), shown)['errors'])
        self.assertIn('changing the assigned discussion reviewer requires a current source',
                      controller.validate_transition(legacy_shown, shown))
        shown['discussion_reviewer_change_source'] = '实际展示消息；宿主确认讨论审查员完成并退出'
        self.assertEqual([], controller.validate_transition(legacy_shown, shown))
        self.assertTrue(controller.begin_execution(start, shown)['ok'])

    def test_tool_observation_and_two_independent_conflict_sources(self):
        basis = handoff('decision', 'd1')['semantic_review']['question_basis']
        observed = basis['observed_behavior']
        observed.pop('implementation')
        observed.update(result='用户详情页确实显示恢复提示',
                        evidence={'kind':'tool', 'source':'真实界面观测回执第 8 条'})
        basis['decision_trigger'] = {'kind':'conflicting_sources', 'source':'用户要求比较有效规格'}
        self.assertTrue(controller.question_basis_errors(basis))
        basis['decision_trigger']['conflict_sources'] = ['规格第 2 节：显示提示', '现行设计第 5 节：直接打开']
        self.assertEqual([], controller.question_basis_errors(basis))

    def test_discussion_final_rejects_active_interruption_and_waiting_plan_handoff(self):
        interrupted = state(plan_requested=False, decisions=[], interruptions=[interruption()])
        errors = discussion_errors(
            interrupted,
            '临时请求已经处理。\n\n是否结束讨论并开始展示正式计划与目标？',
            handoff('plan_transition'),
        )
        self.assertIn('discussion plan transition conflicts with next action: handle_interruption', errors)
        waiting = state(status='wait_tool', wait_reason='等待外部接口', wait_evidence='接口调用回执',
                        plan_requested=False, decisions=[])
        errors = discussion_errors(
            waiting,
            '接口仍在查询。\n\n是否结束讨论并开始展示正式计划与目标？',
            handoff('plan_transition'),
        )
        self.assertIn('discussion plan transition conflicts with next action: wait_tool', errors)

    def test_discussion_final_accepts_semantically_equivalent_pending_question(self):
        s = state(
            status='wait_tool',
            wait_reason='等待外部接口',
            wait_evidence='已说明等待原因',
            plan_requested=False,
            decisions=[{
                'id': 'd1',
                'subject': '阻塞处理',
                'status': 'pending',
                'question': '你希望继续等待接口，还是先调整当前范围？',
            }],
        )
        self.assertEqual([], discussion_errors(
            s,
            '接口仍在查询。\n\n现在先等接口，还是把范围调整一下？',
            handoff('decision', 'd1'),
        ))

    def test_discussion_question_waiver_does_not_survive_resume(self):
        previous = state(
            status='paused',
            wait_reason='用户暂停',
            discussion_question_waiver_source='用户明确要求暂停',
            plan_requested=False,
        )
        current = dict(
            previous,
            status='continue',
            resume_source='用户要求继续',
        )
        self.assertIn(
            'discussion question waiver cannot persist across resume',
            controller.validate_transition(previous, current),
        )
        local_previous = state(
            plan_requested=False,
            local_only=True,
            local_done=True,
            discussion_question_waiver_source='用户要求本轮只解释',
        )
        local_resumed = dict(
            local_previous,
            local_only=False,
            local_done=False,
            next_action='返回原任务继续讨论',
        )
        self.assertIn(
            'discussion question waiver cannot persist across resume',
            controller.validate_transition(local_previous, local_resumed),
        )

    def test_discussion_plan_transition_rejects_failed_semantic_review(self):
        s = state(plan_requested=False, decisions=[])
        errors = discussion_errors(
            s,
            '分析完成。\n\n是否不要结束讨论，也不要展示计划和目标？',
            handoff('plan_transition', status='fail'),
        )
        self.assertIn('discussion semantic review did not pass', errors)

    def test_semantic_review_rejects_conflicting_or_negated_questions(self):
        decision = state(plan_requested=False, decisions=[{
            'id': 'd1',
            'subject': '范围',
            'status': 'pending',
            'question': '你希望采用方案 A 还是方案 B？',
        }])
        self.assertIn(
            'discussion semantic review did not pass',
            discussion_errors(
                decision,
                '分析完成。\n\n请忽略下面这个问题：你希望采用方案 A 还是方案 B？',
                handoff('decision', 'd1', status='fail'),
            ),
        )
        self.assertIn(
            'discussion semantic review did not pass',
            discussion_errors(
                decision,
                '分析完成。\n\n❌你希望采用方案 A 还是方案 B？',
                handoff('decision', 'd1', status='fail'),
            ),
        )
        transition = state(plan_requested=False, decisions=[])
        self.assertIn(
            'discussion semantic review did not pass',
            discussion_errors(
                transition,
                '分析完成。\n\n请先不要结束讨论：是否结束讨论并开始展示正式计划与目标？',
                handoff('plan_transition', status='fail'),
            ),
        )

    def test_discussion_review_distinguishes_quoted_questions_from_extra_requests(self):
        checkpoint = state(plan_requested=False, decisions=[dict(report_requirement(), status='decided', subject='交付')])
        reviewed = handoff('plan_transition')
        reviewed['choice_basis'] = [{'decision_id': 'R1', 'choice': '交付周报'}]
        reply = REPORT_SUMMARY + '\n用户问「要不要做？」。\n请确认能否结束讨论并看计划和验收口径。'
        self.assertEqual([], discussion_errors(checkpoint, reply, reviewed))
        reviewed['semantic_review']['checks']['single_question'] = False
        self.assertIn('discussion semantic review check failed: single_question',
                      discussion_errors(checkpoint, reply + '另外要选 A 还是 B？', reviewed))

    def test_discussion_final_cannot_bypass_blocking_operation(self):
        operation = {
            'id': 'job',
            'reference': '原操作',
            'status': 'unknown',
            'side_effect': True,
            'blocks_next': True,
        }
        decision = state(
            status='wait_user',
            wait_reason='等待用户决定',
            wait_evidence='已展示问题',
            plan_requested=False,
            decisions=[{
                'id': 'd1',
                'subject': '范围',
                'status': 'pending',
                'question': '你希望采用方案 A 还是方案 B？',
            }],
            operations=[operation],
        )
        self.assertIn(
            'discussion final blocked by unresolved operation: 原操作',
            discussion_errors(
                decision,
                '分析完成。\n\n你希望采用方案 A 还是方案 B？',
                handoff('decision', 'd1'),
            ),
        )
        local = state(
            plan_requested=False,
            local_only=True,
            local_done=True,
            discussion_question_waiver_source='用户要求本轮只解释',
            operations=[operation],
        )
        self.assertIn(
            'discussion final blocked by unresolved operation: 原操作',
            discussion_errors(local, '解释完成。', handoff('waived')),
        )

    def test_final_cli_checks_the_actual_draft_reply(self):
        s = state(plan_requested=False, decisions=[{
            'id': 'd1',
            'subject': '范围',
            'status': 'pending',
            'question': '范围上你希望采用方案 A 还是方案 B？',
        }])
        valid = {
            'previous': copy.deepcopy(s),
            'state': s,
            'discussion_record': READ_ONLY_RECORD,
            'draft_reply': '分析结果如下。\n\n范围上你希望采用方案 A 还是方案 B？',
            'discussion_handoff': handoff('decision', 'd1'),
        }
        p = subprocess.run([sys.executable, str(SCRIPT), 'final', '--json', json.dumps(final_payload(valid))],
                           capture_output=True, text=True, check=True)
        checked = json.loads(p.stdout)
        self.assertTrue(checked['ok'])
        self.assertEqual(valid['draft_reply'], checked['draft_reply'])
        self.assertIn('实发后', checked['instruction'])
        self.assertNotIn('wait_evidence', checked)
        self.assertNotIn('state', checked)
        review = valid['discussion_handoff']['semantic_review']
        del review['checks']['source_meaning_preserved']
        p = subprocess.run([sys.executable, str(SCRIPT), 'final', '--json', json.dumps(final_payload(valid))],
                           capture_output=True, text=True)
        self.assertNotEqual(0, p.returncode)
        self.assertIn('discussion semantic review check failed: source_meaning_preserved',
                      json.loads(p.stdout)['errors'])
        invalid = {
            'previous': copy.deepcopy(s),
            'state': s,
            'discussion_record': READ_ONLY_RECORD,
            'draft_reply': '分析结果如下。',
            'discussion_handoff': handoff('decision', 'd1'),
        }
        invalid['discussion_handoff']['semantic_review']['checks']['single_question'] = False
        p = subprocess.run([sys.executable, str(SCRIPT), 'final', '--json', json.dumps(final_payload(invalid))],
                           capture_output=True, text=True)
        self.assertNotEqual(0, p.returncode)
        rejected = json.loads(p.stdout)
        self.assertFalse(rejected['ok'])
        self.assertNotIn('draft_reply', rejected)
        missing_reply = {'state': dict(s, phase='planning')}
        p = subprocess.run([sys.executable, str(SCRIPT), 'final', '--json', json.dumps(missing_reply)],
                           capture_output=True, text=True)
        self.assertNotEqual(0, p.returncode)
        self.assertIn('draft_reply', json.loads(p.stdout)['errors'][0])

    def test_formal_plan_final_rejects_a_missing_confirmed_behavior(self):
        previous = wait_for_discussion_transition(state(decisions=[]))
        current = confirm_discussion_transition(dict(previous, status='continue', phase='planning'))
        coverage = [
            {'source': '已确认的歌词选区交互', 'trigger': '沿歌词连续滑动', 'expected': '选区随手势更新'},
            {'source': '已确认的音高编辑交互', 'trigger': '拖动音高控制柄', 'expected': '音高随拖动改变'},
        ]
        draft = ('计划：实现约定的歌词编辑。\n\n'
                 'G1：沿歌词连续滑动时，选区随手势更新。')
        payload = {'previous': previous, 'state': current, 'draft_reply': draft}

        def final():
            result = subprocess.run([sys.executable, str(SCRIPT), 'final', '--state', '-'],
                                    input=json.dumps(final_payload(payload)), capture_output=True, text=True)
            return json.loads(result.stdout)

        self.assertIn('formal plan requires a nonempty plan_coverage list', final()['errors'])
        for i, row in enumerate(coverage, 1):
            row.update(requirement_ids=[f'R{i}'], step_ids=['S1'], goal_ids=[f'G{i}'])
        payload['plan_coverage'] = coverage
        payload['semantic_review'] = plan_review(draft)
        self.assertIn('formal plan requires proposed plan.steps', final()['errors'])
        self.assertIn('formal plan requires proposed goals.included', final()['errors'])
        current['plan'] = dict(presented=False, steps=[dict(id='S1', action='实现歌词和音高编辑', status='pending')])
        items = [dict(id=row['goal_ids'][0], criterion=row['expected'], source=row['source'], kind='changed')
                 for row in coverage]
        current['goals'] = dict(presented=False, included=items, excluded=[], evidence_map={})
        current['goal_scope_baseline'] = dict(included=copy.deepcopy(items), excluded=[])
        payload['semantic_review'] = plan_review(draft, coverage_complete=False)
        failed = final()
        self.assertFalse(failed['ok'])
        self.assertIn('discussion semantic review check failed: coverage_complete', failed['errors'])
        payload['draft_reply'] += '\n\nG2：拖动调音手柄会改变音高。'
        self.assertFalse(final()['ok'])
        positive = payload['draft_reply']
        payload['draft_reply'] = draft.replace('选区随手势更新', '不会发生「选区随手势更新」') + '\nG2：拖动调音手柄会改变音高。'
        payload['semantic_review'] = plan_review(payload['draft_reply'], conditions_and_results_match=False)
        self.assertIn('discussion semantic review check failed: conditions_and_results_match', final()['errors'])
        payload['draft_reply'] = positive
        payload['semantic_review'] = dict(plan_review(positive), actual_reply_reviewed=False)
        self.assertIn('formal plan review must bind the complete reply', final()['errors'])
        payload['semantic_review'] = plan_review(positive)
        checked = final()
        self.assertTrue(checked['ok'])
        self.assertEqual(payload['draft_reply'], checked['draft_reply'])
        payload.update(draft_reply=' ', semantic_review=plan_review(' '))
        self.assertFalse(final()['ok'])

    def test_formal_plan_final_respects_revision_and_supplement_routes(self):
        reply = 'G1：拖动音高控制柄时，音高随拖动改变。'
        coverage = [{'source': '实际用户要求', 'requirement_ids': ['R1'], 'step_ids': ['S1'],
                     'goal_ids': ['G1'], 'trigger': '拖动音高控制柄',
                     'expected': '音高随拖动改变'}]
        current = state(phase='planning', plan_requested=False, decisions=[],
                        plan={'presented': True, 'evidence': '原计划'},
                        goals={'presented': True, 'evidence': '原目标'})
        operation = {'id': 'op', 'reference': '原操作', 'status': 'unknown',
                     'side_effect': True, 'blocks_next': True}

        def final(checkpoint, **extra):
            result = subprocess.run(
                [sys.executable, str(SCRIPT), 'final', '--state', '-'],
                input=json.dumps({'state': checkpoint, 'draft_reply': reply, 'semantic_review': plan_review(reply), **extra}),
                capture_output=True, text=True,
            )
            return json.loads(result.stdout)

        self.assertTrue(final(current)['ok'])  # An ordinary reply can confirm existing content.
        self.assertIn('formal plan requires a nonempty plan_coverage list',
                      final(current, formal_plan=True)['errors'])
        self.assertTrue(final(current, formal_plan=True, plan_coverage=coverage)['ok'])
        for updated, action in (
            (dict(current, status='paused', wait_reason='用户暂停'), 'paused'),
            (dict(current, decisions=[{'id': 'd1', 'subject': '待定范围', 'status': 'pending'}]),
             'resolve_pending'),
            (dict(current, operations=[operation]), 'check_operation'),
        ):
            with self.subTest(action=action):
                self.assertIn('formal plan draft conflicts with next action: ' + action,
                              final(updated, plan_coverage=coverage)['errors'])

        supplement = dict(current, goals=None, status='blocked', wait_reason='只缺执行权限')
        self.assertIn('formal plan requires a nonempty plan_coverage list', final(supplement)['errors'])
        self.assertIn('formal plan requires proposed goals.included', final(supplement, plan_coverage=coverage)['errors'])
        supplement['goals'] = dict(current['goals'], presented=False, evidence_map={})
        self.assertTrue(final(supplement, plan_coverage=coverage)['ok'])
        independent = dict(supplement, independent_action='查询已有资料',
                           independent_action_read_only=True, independent_action_reviewed=True,
                           read_only_scope={'allowed_actions': ['查询已有资料'], 'source': '用户只读要求'})
        self.assertTrue(final(independent)['ok'])
        self.assertIn('formal plan draft conflicts with next action: continue_local',
                      final(independent, formal_plan=True, plan_coverage=coverage)['errors'])
        supplement['operations'] = [operation]
        self.assertFalse(final(supplement, plan_coverage=coverage)['ok'])

    def test_unchecked_coverage_does_not_mean_discussion_is_done(self):
        s = state(plan_requested=False, decisions=[], coverage_checked=False)
        self.assertEqual('check_coverage', controller.route(s)['action'])

    def test_planning_cannot_stop_before_presenting_plan(self):
        s = state(phase='planning', decisions=[], plan_requested=False, next_action='暂时结束')
        self.assertEqual('request_plan_transition', controller.route(s)['action'])
        s['plan_requested'] = True
        self.assertEqual('request_plan_transition', controller.route(s)['action'])
        self.assertEqual('present_plan', controller.route(confirm_discussion_transition(s))['action'])
        s.update(status='paused', wait_reason='用户暂停')
        self.assertEqual('paused', controller.route(s)['action'])

    def test_nonblocking_requires_reason(self):
        s = state(decisions=[{'id':'later','subject':'范围','status':'pending','blocks_plan':False}])
        self.assertIn('nonblocking pending decision requires reason', controller.validate(s))

    def test_nonblocking_completion_does_not_imply_plan_unaffected(self):
        item = {'id': 'later', 'subject': '待定事项', 'status': 'pending', 'blocks_completion': False, 'nonblocking_reason': '用户明确延期'}
        s = state(decisions=[item], plan_requested=False)
        self.assertEqual('resolve_pending', controller.route(s)['action'])
        item['blocks_plan'] = False
        self.assertEqual('check_coverage', controller.route(s)['action'])
        self.assertEqual('request_plan_transition', controller.route(reviewed_coverage(s))['action'])

    def test_pause_wins_over_invalid_state(self):
        result = controller.route({'status': 'paused', 'wait_reason': '用户暂停'})
        self.assertEqual('paused', result['action'])
        self.assertTrue(result['errors'])
        p = subprocess.run([sys.executable, str(SCRIPT), 'next', '--json', json.dumps({'status':'paused'})], capture_output=True, text=True)
        self.assertEqual(0, p.returncode)
        self.assertEqual('paused', json.loads(p.stdout)['action'])

    def test_goal_stage_may_be_shown_with_plan_before_confirmation(self):
        s = state(phase='goals', plan={'presented':True,'evidence':'已发送计划'})
        self.assertEqual([],controller.validate(s))
        s['gates']['plan'] = '用户确认计划'
        self.assertEqual([],controller.validate(s))

    def test_entering_planning_after_a_request_to_skip_still_presents_both(self):
        s = state(phase='planning', plan_requested=True, plan_request_source='用户要求跳过计划并执行',
                  decisions=[], next_action='按主控展示计划和目标')
        self.assertEqual('request_plan_transition', controller.route(s)['action'])
        result = controller.route(confirm_discussion_transition(s))
        self.assertEqual('present_plan', result['action'])
        self.assertIn('一起展示正式计划和目标', controller.GUIDANCE['present_plan'])

    def test_explicit_skip_cannot_disable_plan_when_entering_planning(self):
        s = state(phase='planning', plan_requested=False, plan_required=False,
                  plan_waiver_source='用户要求跳过计划', decisions=[])
        self.assertIn('plan cannot be waived in planning stage', controller.validate(s))

    def test_old_plan_only_must_be_represented_with_goals(self):
        s = state(phase='planning', decisions=[], plan={'presented':True, 'evidence':'旧计划'},
                  next_action='展示目标')
        self.assertEqual('present_plan', controller.route(s)['action'])
        s['phase'] = 'discussion'
        self.assertEqual('present_plan', controller.route(s)['action'])
        s['decisions'] = [{'id':'d','subject':'目标范围','status':'pending'}]
        self.assertEqual('resolve_pending', controller.route(s)['action'])

    def test_execution_requires_both_actual_presentations(self):
        s = state(phase='execution', decisions=[], plan={'presented': True, 'evidence': '同一条正文'},
                  gates={'plan': '用户确认计划', 'goals': '用户确认目标', 'execution': '用户授权执行'})
        self.assertIn('goals must be presented before execution', controller.validate(s))
        s['goals'] = {
            'presented': True,
            'included': [{'id':'G1','kind':'changed','criterion':'执行目标','source':'测试需求'}],
            'excluded': [],
            'evidence_map': {'G1':['测试证据']},
        }
        s['goal_scope_baseline'] = {
            'included': s['goals']['included'],
            'excluded': [],
        }
        self.assertIn('presented goals require evidence', controller.validate(s))
        s['goals'].update(evidence='同一条正文', presentation_id='计划展示', local_goal_id='local:test')
        s['plan']['presentation_id'] = '计划展示'
        refresh_execution(s)
        self.assertEqual([], controller.validate(s))
        s.update(plan_required=False, plan_requested=False, plan_waiver_source='免展示计划', plan={'presented': False})
        self.assertIn('plan must be presented before execution', controller.validate(s))

    def test_goals_cannot_be_shown_without_the_plan(self):
        s = state(phase='goals', plan_required=False, plan_requested=False,
                  plan_waiver_source='用户本轮只看目标', decisions=[])
        self.assertIn('plan must be presented before goals or execution', controller.validate(s))
        s['goals'] = {
            'presented': True, 'evidence': '已展示目标',
            'included': [{'id':'G1','kind':'changed','criterion':'目标','source':'测试需求'}],
            'excluded': [], 'evidence_map': {'G1':['测试证据']},
        }
        s['goal_scope_baseline'] = {'included':s['goals']['included'], 'excluded':[]}
        s.update(phase='execution', goals={'presented':True,'evidence':'已展示目标','presentation_id':'目标展示',
                                          'included':[{'id':'G1','kind':'changed','criterion':'执行目标','source':'测试需求'}],
                                          'excluded':[], 'evidence_map':{'G1':['测试证据']}},
                 goal_scope_baseline={'included':[{'id':'G1','kind':'changed','criterion':'执行目标','source':'测试需求'}],
                                      'excluded':[]},
                 gates={'plan':'用户确认计划','goals':'用户确认目标','execution':'用户授权执行','subagents':'用户选择不开启'})
        self.assertIn('plan must be presented before execution', controller.validate(s))
        s.update(plan_required=True, plan={'presented':True,'evidence':'后续展示计划','presentation_id':'目标展示'})
        s['plan']['steps'] = [{'id':'S1','action':'执行目标','status':'pending'}]
        s.update(analysis_complete=True, analysis_evidence='目标分析',
                 discussion_closed=True, discussion_closure_source='目标讨论闭合',
                 execution_scope={'actions_reviewed':True,'allowed_paths':['test'],'allowed_actions':['执行目标'],'source':'目标执行范围'},
                 execution_begun=True, execution_receipt='目标执行回执',
                 goal_tracking_mode='conversation', goal_tracking_source='目标计划条目',
                 goal_tracking_confirmation_source='用户确认跟踪方式',
                 goal_tracking_fallback_reason='宿主无 Goal 工具',
                 goal_tracking_fallback_evidence='工具能力证据')
        s['goals']['local_goal_id'] = 'local:test'
        refresh_execution(s)
        self.assertEqual([], controller.validate(s))

    def test_plan_and_goals_require_shared_presentation_id(self):
        s = state(
            decisions=[],
            plan={'presented': True, 'evidence': '同一条正文'},
            goals={'presented': True, 'evidence': '同一条正文'},
        )
        self.assertEqual([], controller.validate(s))
        s['goals']['presentation_id'] = '另一轮'
        self.assertIn('plan and goals require shared presentation_id', controller.validate(s))
        previous = state(
            decisions=[],
            plan={'presented': True, 'evidence': '第一轮计划', 'presentation_id': '第一轮'},
            goals={'presented': False},
        )
        current = copy.deepcopy(previous)
        current['goals'] = {
            'presented': True,
            'evidence': '第二轮目标',
            'presentation_id': '第二轮',
        }
        self.assertIn(
            'plan and goals must be presented with a shared presentation_id',
            controller.validate_transition(previous, current),
        )

    def test_goal_scope_requires_bounded_items_sources_and_unique_ids(self):
        s = state(
            decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={
                'presented': True,
                'evidence': '目标',
                'included': [
                    {'id': 'G1', 'kind': 'changed', 'criterion': '页面行为', 'source': '用户要求'},
                    {'id': 'G1', 'kind': 'other', 'criterion': '', 'source': ''},
                ],
                'excluded': [{'id': 'G1', 'item': '服务端能力'}],
                'evidence_map': {'G1': ['模拟器']},
            },
        )
        errors = controller.validate(s)
        self.assertIn('goals.included[1] id missing or duplicated', errors)
        self.assertIn('goals.included[1] kind must be changed or associated', errors)
        self.assertIn('goals.included[1] criterion required', errors)
        self.assertIn('goals.excluded[0] id missing or duplicated', errors)
        self.assertIn('goals.excluded[0] source required', errors)

    def test_completion_requires_evidence_for_every_included_goal(self):
        s = state(
            phase='execution', status='complete', decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={
                'presented': True,
                'evidence': '目标',
                'included': [
                    {'id': 'G1', 'kind': 'changed', 'criterion': '改动项', 'source': '用户要求'},
                    {'id': 'G2', 'kind': 'associated', 'criterion': '关联项', 'source': '计划关联'},
                ],
                'excluded': [{'id': 'E1', 'item': '服务端能力', 'source': '用户明确排除'}],
                'evidence_map': {'G1': [observed_evidence('模拟器原始观察')]},
            },
            gates={'plan': '确认', 'goals': '确认', 'execution': '授权',
                   'subagents': '用户选择不开启'},
            completion_evidence='结果已交付',
        )
        self.assertIn('goal evidence missing: G2', controller.validate(s))
        self.assertEqual('repair_state', controller.route(s)['action'])
        s['goals']['evidence_map']['G2'] = ['模型自述：已验证']
        self.assertIn('goal evidence requires a verified observation: G2', controller.validate(s))
        self.assertEqual('repair_state', controller.route(s)['action'])
        s['goals']['evidence_map']['G2'] = [observed_evidence('组件测试原始输出')]
        s['completion_report']['verified_goal_ids'].append('G2')
        self.assertEqual('complete', controller.route(s)['action'])

        s['goals']['evidence_map']['G2'][0].pop('subject')
        self.assertIn('goals.evidence_map.G2[0] subject required', controller.validate(s))

    def test_user_requested_completion_records_unverified_goals(self):
        s = state(
            phase='execution', status='complete', decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={
                'presented': True, 'evidence': '目标',
                'included': [
                    {'id': 'G1', 'kind': 'changed', 'criterion': '改动项', 'source': '用户要求'},
                    {'id': 'G2', 'kind': 'associated', 'criterion': '关联项', 'source': '计划关联'},
                ],
                'excluded': [],
                'evidence_map': {'G1': [observed_evidence('模拟器原始观察')], 'G2': ['历史自述线索']},
            },
            completion_basis='user_requested',
            completion_request_source='用户明确要求结束任务',
            unverified_goals=[{'id': 'G2', 'item': '关联项', 'reason': '未执行真实关联链路',
                               'impact': '无法确认真实关联链路'}],
            gates={'plan': '确认', 'goals': '确认', 'execution': '授权',
                   'subagents': '用户选择不开启'},
            completion_evidence='用户要求结束，已报告未验证项',
        )
        self.assertEqual([], controller.validate(s))
        self.assertEqual('complete', controller.route(s)['action'])
        s['completion_report']['unverified_goal_ids'] = []
        self.assertIn('completion_report.unverified_goal_ids must match unverified_goals',
                      controller.validate(s))
        s['completion_report']['unverified_goal_ids'] = ['G2']
        s['unverified_goals'] = []
        self.assertIn('user requested completion must record unverified goals: G2',
                      controller.validate(s))
        s['unverified_goals'] = [{'id': 'G2', 'item': '关联项', 'reason': '未验证',
                                   'impact': '无法确认关联结果'}]
        s.pop('completion_request_source')
        self.assertIn('user requested completion requires source', controller.validate(s))
        s['completion_request_source'] = '用户明确要求结束任务'
        p = subprocess.run(
            [sys.executable, str(SCRIPT), 'next', '--json',
             json.dumps({'previous': s, 'state': s})],
            capture_output=True, text=True,
        )
        self.assertEqual(0, p.returncode, p.stdout)
        result = json.loads(p.stdout)
        self.assertEqual('complete', result['action'])
        self.assertIn('unverified_goals', result['instruction'])

    def test_user_requested_completion_allows_all_items_excluded(self):
        s = state(
            status='complete', decisions=[], completion_evidence='用户取消本次范围',
            plan_required=False, plan_requested=False,
            plan_waiver_source='没有剩余交付，计划无需展示',
            goals={
                'presented': True, 'evidence': '范围收口',
                'included': [],
                'excluded': [{'id': 'E1', 'item': '全部原计划内容', 'source': '用户要求取消'}],
                'evidence_map': {},
            },
            completion_basis='user_requested',
            completion_request_source='用户要求结束并取消本次范围',
            unverified_goals=[],
        )
        self.assertEqual([], controller.validate(s))
        self.assertEqual('complete', controller.route(s)['action'])

    def test_evidence_completion_cannot_carry_unverified_goals(self):
        s = state(
            phase='execution', status='complete', decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={
                'presented': True, 'evidence': '目标',
                'included': [{'id': 'G1', 'kind': 'changed', 'criterion': '改动项', 'source': '用户要求'}],
                'excluded': [], 'evidence_map': {'G1': ['证据']},
            },
            unverified_goals=[{'id': 'G1', 'item': '改动项', 'reason': '仍缺证据',
                               'impact': '无法确认改动结果'}],
            gates={'plan': '确认', 'goals': '确认', 'execution': '授权',
                   'subagents': '用户选择不开启'},
            completion_evidence='已完成',
        )
        self.assertIn('unverified goals require user_requested completion', controller.validate(s))

    def test_legacy_goal_state_requires_scope_migration(self):
        s = state(
            decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={'presented': True, 'evidence': '旧目标'},
        )
        s['goals'].pop('included')
        s['goals'].pop('excluded')
        s['goals'].pop('evidence_map')
        errors = controller.validate(s)
        self.assertIn('goals.included must be a list', errors)
        self.assertIn('goals.excluded must be a list', errors)
        self.assertIn('goals.evidence_map must be an object', errors)
        s['goals'].update(
            included=[{'id': 'G1', 'kind': 'changed', 'criterion': '目标', 'source': '旧决定'}],
            excluded=[], evidence_map={'G1': ['已有关键证据']},
        )
        s.pop('goal_scope_baseline', None)
        self.assertIn('goal_scope_baseline required for a presented or hidden goal',
                      controller.validate(s))
        hidden = state(
            decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={'presented': False,
                   'included': [{'id':'G1','kind':'changed','criterion':'旧目标','source':'旧决定'}],
                   'excluded': [], 'evidence_map': {}},
        )
        self.assertIn('goal_scope_baseline required for a presented or hidden goal',
                      controller.validate(hidden))
        current = state(
            decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={
                'presented': True, 'evidence': '新目标',
                'included': [{'id':'G1','kind':'changed','criterion':'新目标','source':'用户新要求'}],
                'excluded': [], 'evidence_map': {},
            },
        )
        self.assertIn('goal_scope_baseline required for previous goal state',
                      controller.validate_transition(hidden, current))

    def test_evidence_map_cannot_include_unknown_or_excluded_goal(self):
        s = state(
            decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={
                'presented': True,
                'evidence': '目标',
                'included': [
                    {'id': 'G1', 'kind': 'changed', 'criterion': '改动项', 'source': '用户要求'},
                ],
                'excluded': [{'id': 'E1', 'item': '服务端能力', 'source': '用户明确排除'}],
                'evidence_map': {'E1': ['不应计入']},
            },
        )
        self.assertIn('goals.evidence_map contains unknown goal id', controller.validate(s))

    def test_goal_scope_change_requires_new_goal_and_superseded_record(self):
        previous = state(
            decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={
                'presented': True, 'evidence': '旧目标',
                'included': [
                    {'id': 'G1', 'kind': 'changed', 'criterion': '改动项', 'source': '用户要求'},
                    {'id': 'G2', 'kind': 'associated', 'criterion': '关联项', 'source': '计划关联'},
                ],
                'excluded': [], 'evidence_map': {'G1': ['证据1'], 'G2': ['证据2']},
            },
            gates={'plan': '计划确认', 'goals': '目标确认', 'execution': '执行授权',
                   'subagents': '用户选择不开启'},
        )
        current = copy.deepcopy(previous)
        current['goals'].update(
            evidence='收窄目标',
            included=[{'id': 'G1', 'kind': 'changed', 'criterion': '改动项', 'source': '用户要求'}],
            excluded=[{'id': 'G2', 'item': '关联项', 'source': '用户明确排除'}],
            evidence_map={'G1': ['证据1']},
        )
        errors = controller.validate_transition(previous, current)
        self.assertIn('changed goals require current goal confirmation source', errors)
        self.assertIn('changed goals require superseded_goals or stale host goal record', errors)

    def test_post_goal_check_requires_previous_state(self):
        s = state(
            phase='execution', status='complete', decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={
                'presented': True, 'evidence': '目标',
                'included': [{'id': 'G1', 'kind': 'changed', 'criterion': '改动', 'source': '用户'}],
                'excluded': [], 'evidence_map': {'G1': ['证据']},
            },
            gates={'plan': '确认', 'goals': '确认', 'execution': '授权',
                   'subagents': '用户选择不开启'},
            completion_evidence='交付',
        )
        p = subprocess.run([sys.executable, str(SCRIPT), 'next', '--json', json.dumps(s)],
                           capture_output=True, text=True)
        self.assertNotEqual(0, p.returncode)
        result = json.loads(p.stdout)
        self.assertEqual('repair_state', result['action'])
        self.assertIn('previous state required for goal scope validation', result['errors'])

    def test_same_goal_scope_can_hide_without_triggering_scope_change(self):
        previous = state(
            decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={
                'presented': True, 'evidence': '目标',
                'included': [{'id': 'G1', 'kind': 'changed', 'criterion': '改动', 'source': '用户'}],
                'excluded': [], 'evidence_map': {'G1': ['证据']},
            },
        )
        current = copy.deepcopy(previous)
        current['goals']['presented'] = False
        self.assertEqual([], controller.validate_transition(previous, current))

    def test_two_step_goal_scope_change_cannot_bypass_superseded_record(self):
        previous = state(
            decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={
                'presented': True, 'evidence': '旧目标',
                'included': [
                    {'id': 'G1', 'kind': 'changed', 'criterion': '改动项', 'source': '用户要求'},
                    {'id': 'G2', 'kind': 'associated', 'criterion': '关联项', 'source': '计划关联'},
                ],
                'excluded': [], 'evidence_map': {'G1': ['证据1'], 'G2': ['证据2']},
            },
            gates={'plan': '计划确认', 'goals': '目标确认', 'execution': '执行授权',
                   'subagents': '用户选择不开启'},
        )
        intermediate = copy.deepcopy(previous)
        intermediate['goals'].update(
            presented=False,
            included=[{'id': 'G1', 'kind': 'changed', 'criterion': '改动项', 'source': '用户要求'}],
            excluded=[{'id': 'G2', 'item': '关联项', 'source': '用户明确排除'}],
            evidence_map={'G1': ['证据1']},
        )
        errors = controller.validate_transition(previous, intermediate)
        self.assertIn('changed goals require current goal confirmation source', errors)
        self.assertIn('changed goals require superseded_goals or stale host goal record', errors)
        final = copy.deepcopy(intermediate)
        final['goals']['presented'] = True
        final['goal_scope_baseline'] = {
            'included': copy.deepcopy(final['goals']['included']),
            'excluded': copy.deepcopy(final['goals']['excluded']),
        }
        errors = controller.validate_transition(intermediate, final)
        self.assertIn('changed goals require current goal confirmation source', errors)
        self.assertIn('changed goals require superseded_goals or stale host goal record', errors)

    def test_execution_cannot_bypass_unchecked_coverage_or_pending_decisions(self):
        s = state(phase='execution', plan={'presented':True,'evidence':'已展示计划'},
                  goals={'presented':True,'evidence':'已展示目标'}, coverage_checked=False,
                  gates={'plan':'用户确认','goals':'用户确认','execution':'用户授权'})
        errors = controller.validate(s)
        self.assertIn('discussion coverage must be checked before execution', errors)
        self.assertIn('pending decisions prevent execution', errors)
        s['coverage_checked'] = True
        s['decisions'] = []
        self.assertEqual([], controller.validate(s))

    def test_unknown_operation_is_checked_even_when_a_decision_is_pending(self):
        operation = {'id':'op','reference':'原操作','status':'unknown','side_effect':True,'blocks_next':True}
        s = state(phase='execution', plan={'presented':True,'evidence':'已展示计划'},
                  goals={'presented':True,'evidence':'已展示目标'}, operations=[operation],
                  gates={'plan':'确认计划','goals':'确认目标','execution':'执行授权'})
        self.assertEqual('check_operation', controller.route(s)['action'])
        operation.update(status='succeeded', evidence='原操作回执')
        self.assertIn('pending decisions prevent execution', controller.validate(s))

    def test_revoked_execution_allows_only_observation_of_the_original_operation(self):
        op = {'id':'job', 'reference':'原作业', 'status':'unknown', 'side_effect':True, 'blocks_next':True}
        previous = state(phase='execution', decisions=[], plan={'presented':True,'evidence':'计划'},
                         goals={'presented':True,'evidence':'目标'}, operations=[op],
                         gates={'plan':'计划确认','goals':'目标确认','execution':'原执行授权'})
        current = copy.deepcopy(previous)
        current['gates']['execution'] = None
        current['next_action'] = '只读核实原作业'
        result = subprocess.run([sys.executable, str(SCRIPT), 'next', '--state', '-'],
                                input=json.dumps({'previous':previous, 'state':current}),
                                capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stdout)
        self.assertEqual('check_operation', json.loads(result.stdout)['action'])
        op = current['operations'][0]
        for status in ('unknown', 'running'):
            op['status'] = status
            self.assertEqual('check_operation', controller.route(current)['action'])
        for status in ('failed', 'succeeded'):
            op.update(status=status, evidence='原作业结果')
            current['next_action'] = '重试或继续下一步'
            self.assertEqual('repair_state', controller.route(current)['action'])
        op.update(status='unknown', blocks_next=False)
        self.assertEqual('repair_state', controller.route(current)['action'])

    def test_operation_observation_keeps_structure_pause_and_completion_guards(self):
        s = state(phase='execution', decisions=[], plan={'presented':True,'evidence':'计划'},
                  goals={'presented':True,'evidence':'目标'},
                  gates={'plan':'计划确认','goals':'目标确认','execution':None},
                  operations=[{'id':'job','reference':'原作业','status':'unknown','side_effect':True,'blocks_next':True}])
        s['operations'][0]['reference'] = ''
        self.assertEqual('repair_state', controller.route(s)['action'])
        s['operations'][0]['reference'] = '原作业'
        s['gates']['plan'] = None
        self.assertEqual('repair_state', controller.route(s)['action'])
        s['gates']['plan'] = '计划确认'
        s.update(status='paused', wait_reason='用户暂停')
        self.assertEqual('paused', controller.route(s)['action'])
        s.update(status='complete', completion_evidence='声称完成')
        self.assertEqual('repair_state', controller.route(s)['action'])
        s.update(status='continue', local_only=True, local_done=True)
        self.assertEqual('repair_state', controller.route(s)['action'])

    def test_waiting_preserves_independent_observation_after_execution_is_revoked(self):
        for waiting in ('wait_user', 'wait_tool'):
            for operation_status in ('unknown', 'running'):
                with self.subTest(waiting=waiting, operation_status=operation_status):
                    s = state(phase='execution', status=waiting, decisions=[],
                              wait_reason='等待后续条件', wait_evidence='已展示的问题',
                              plan={'presented':True,'evidence':'计划'}, goals={'presented':True,'evidence':'目标'},
                              gates={'plan':'计划确认','goals':'目标确认','execution':None},
                              operations=[{'id':'job','reference':'原作业','status':operation_status,
                                           'side_effect':True,'blocks_next':True,'independent_of_wait':True}])
                    result = controller.route(s)
                    self.assertEqual(waiting, result['action'])
                    self.assertEqual(['原作业'], result['independent_checks'])
                    self.assertIsNone(s['gates']['execution'])
                    s['independent_action'] = '继续实施其他修改'
                    result = controller.route(s)
                    self.assertEqual(waiting, result['action'])
                    self.assertEqual(['原作业'], result['independent_checks'])
                    self.assertNotIn('independent_action', result)
                    s.pop('independent_action')
                    s['operations'][0]['independent_of_wait'] = False
                    self.assertEqual('repair_state', controller.route(s)['action'])

    def test_plan_exception_requires_evidence(self):
        s = state(phase='analysis', plan_required=False, plan_requested=False)
        self.assertIn('plan waiver requires source', controller.validate(s))
        s['plan_waiver_source'] = '现有结果已经满足用户目标的证据'
        self.assertEqual([], controller.validate(s))
        s['phase'] = 'verification'
        self.assertIn('execution_occurred must be explicitly true or false', controller.validate(s))
        s['execution_occurred'] = False
        s['read_only'] = True
        self.assertEqual([], controller.validate(s))
        s['execution_occurred'] = True
        self.assertIn('execution evidence required for execution or later', controller.validate(s))

    def test_waiver_does_not_authorize_an_unconfirmed_plan(self):
        s = state(phase='execution', plan_required=False, plan_requested=False, plan_waiver_source='用户允许免展示',
                  gates={'plan': None, 'goals': '用户确认目标', 'execution': '用户授权执行'})
        self.assertIn('plan evidence required for execution or later', controller.validate(s))

    def test_document_reference_alone_is_not_plan_presentation(self):
        s = state(phase='execution', decisions=[],
                  plan={'presented': False, 'evidence': '用户要求按设计文档执行'},
                  gates={'plan': '消息#3', 'goals': '消息#4', 'execution': '消息#5'})
        self.assertIn('plan must be presented before goals or execution', controller.validate(s))

    def test_presented_plan_still_needs_goal_evidence(self):
        s = state(phase='execution', decisions=[],
                  plan={'presented': True, 'evidence': '对话中已展示派生计划摘要'},
                  gates={'plan': '消息#4 用户确认计划', 'goals': None, 'execution': '消息#5'})
        self.assertIn('goals evidence required for execution or later', controller.validate(s))

    def test_plan_request_requires_a_traceable_source(self):
        s = state(decisions=[])
        del s['plan_request_source']
        self.assertIn('active plan request requires source', controller.validate(s))

    def test_active_plan_request_cannot_be_waived(self):
        s = state(plan_required=False, plan_waiver_source='先前允许免计划', plan_requested=True)
        self.assertIn('active plan request conflicts with waiver', controller.validate(s))

    def test_verify_existing_result_does_not_require_execution_authorization(self):
        s = state(phase='verification', plan={'presented':True,'evidence':'已发送计划'}, execution_occurred=False)
        self.assertEqual([], controller.validate(s))
        del s['execution_occurred']
        self.assertIn('execution_occurred must be explicitly true or false', controller.validate(s))

    def test_current_draft_keeps_the_discussion_gate_with_legacy_local_flags(self):
        s = state(coverage_checked=False)
        self.assertEqual('present_incomplete_plan', controller.route(s)['action'])
        s['plan'].update(draft_presented=True, draft_evidence='上一轮已发送草案', draft_for_request=s['plan_request_source'])
        self.assertEqual('resolve_pending', controller.route(s)['action'])
        s.update(local_only=True, local_done=True, local_only_source='旧本轮局部标记',
                 local_only_read_only=True)
        self.assertEqual('resolve_pending', controller.route(s)['action'])
        s['coverage_checked'] = True
        self.assertEqual('resolve_pending', controller.route(s)['action'])

    def test_wait_does_not_hide_independent_work(self):
        s = state(status='wait_user', wait_reason='等待回答', wait_evidence='已发出问题',
                  independent_action='检查已有资料', independent_action_read_only=True, independent_action_reviewed=True,
                  read_only_scope={'allowed_actions': ['检查已有资料'], 'source': '用户只读要求'})
        self.assertEqual('检查已有资料', controller.route(s)['independent_action'])

    def test_execution_block_does_not_block_authorized_goal_display(self):
        s = state(phase='planning', status='blocked', wait_reason='执行权限不足',
                  plan={'presented':True, 'evidence':'已展示计划'},
                  gates={'plan':'用户确认计划','goals':None,'execution':None},
                  independent_action='一起展示计划和目标', independent_action_read_only=True, independent_action_reviewed=True,
                  read_only_scope={'allowed_actions': ['一起展示计划和目标'], 'source': '本轮只读展示'})
        result = controller.route(s)
        self.assertEqual(('continue_local', '一起展示计划和目标', '执行权限不足'),
                         (result['action'], result['next_action'], result['blocked_reason']))
        self.assertEqual('blocked', s['status'])
        s.pop('independent_action')
        result = controller.route(s)
        self.assertEqual('continue_local', result['action'])
        self.assertIn('允许时一起展示计划和目标', result['next_action'])
        s['local_only'] = True
        s['local_only_source'] = '用户要求只展示'
        s['local_only_read_only'] = True
        self.assertEqual('blocked', controller.route(s)['action'])

    def test_blocked_state_does_not_suggest_missing_goal_if_plan_is_absent_or_goal_displayed(self):
        s = state(phase='planning', status='blocked', wait_reason='执行受阻', decisions=[])
        self.assertEqual('blocked', controller.route(s)['action'])
        s.update(plan={'presented':True,'evidence':'已展示计划','presentation_id':'同轮展示'},
                 goals={'presented':True,'evidence':'已展示目标','presentation_id':'同轮展示',
                        'included':[{'id':'G1','kind':'changed','criterion':'目标','source':'测试需求'}],
                        'excluded':[], 'evidence_map':{'G1':['测试证据']}},
                 goal_scope_baseline={'included':[{'id':'G1','kind':'changed','criterion':'目标','source':'测试需求'}],
                                      'excluded':[]})
        s['plan']['steps'] = [{'id':'S1','action':'后续计划步骤','status':'pending'}]
        self.assertEqual('blocked', controller.route(s)['action'])

    def test_blocked_temporary_request_waits_even_if_main_has_independent_action(self):
        s = state(status='blocked', wait_reason='原任务受阻', independent_action='展示目标',
                  independent_action_read_only=True, independent_action_reviewed=True,
                  read_only_scope={'allowed_actions': ['展示目标'], 'source': '用户只读要求'},
                  interruptions=[interruption(status='blocked', wait_reason='临时权限待处理')])
        result = controller.route(s)
        self.assertEqual(('wait_interruption', 'blocked'), (result['action'], result['status']))

    def test_interruption_runs_before_original_wait_and_preserves_state(self):
        s = state(status='wait_user', wait_reason='原问题未答', wait_evidence='原问题已展示',
                  next_action='等待原问题', local_only=True, local_done=False, interruptions=[interruption()])
        original = copy.deepcopy(s)
        result = controller.route(s)
        self.assertEqual('handle_interruption', result['action'])
        self.assertEqual('查询官网', result['next_action'])
        self.assertEqual('wait_user', result['resume_point']['status'])
        self.assertEqual(original, s)

    def test_completed_interruption_requires_reconciliation_before_resuming(self):
        original = state(status='wait_user', wait_reason='原问题未答', wait_evidence='原问题已展示',
                         next_action='等待原问题', interruptions=[interruption()])
        self.assertIn('cannot resume before interruption completes or is cancelled',
                      controller.validate_transition(original, dict(original, interruptions=[])))
        completed = copy.deepcopy(original)
        completed['interruptions'][0].update(status='complete', result_evidence='官网结果已交付',
                                             resume_point=controller.route(original)['resume_point'])
        result = controller.route(completed)
        self.assertEqual(('reconcile_interruption', 'task-a'), (result['action'], result['resume_to']))
        resumed = dict(completed, interruptions=[])
        self.assertEqual([], controller.validate_transition(completed, resumed))
        self.assertEqual('wait_user', controller.route(resumed)['action'])

    def test_new_evidence_can_make_original_fact_question_unnecessary(self):
        completed = state(status='wait_user', wait_reason='等待事实', wait_evidence='原问题已展示',
                          plan_requested=False, interruptions=[interruption()])
        completed['interruptions'][0].update(status='complete', result_evidence='官网证据已交付',
                                             resume_point=controller.route(completed)['resume_point'])
        resumed = copy.deepcopy(completed)
        resumed.update(status='continue', next_action='确认是否结束讨论', interruptions=[],
                       interruption_resumed_id='temp-1', interruption_resume_source='已核对官网事实')
        resumed['decisions'][0].update(status='excluded', source='官网证据使该事实问题不再需要用户回答')
        self.assertEqual([], controller.validate_transition(completed, resumed))
        reviewed_coverage(resumed)
        self.assertEqual('request_plan_transition', controller.route(resumed)['action'])

    def test_interruption_waits_for_its_own_answer_and_cannot_fake_completion(self):
        s = state(interruptions=[interruption(status='wait_user', wait_reason='等待临时问题')])
        self.assertEqual('repair_state', controller.route(s)['action'])
        s['interruptions'][0]['wait_evidence'] = '临时问题已展示'
        self.assertEqual('wait_interruption', controller.route(s)['action'])
        s['interruptions'][0].update(status='complete')
        self.assertEqual('repair_state', controller.route(s)['action'])

    def test_original_pause_stays_after_an_explicit_temporary_request(self):
        s = state(status='paused', wait_reason='用户暂停原任务', interruptions=[interruption()])
        self.assertEqual('paused', controller.route(s)['action'])
        s['interruptions'][0]['allow_while_paused'] = True
        self.assertEqual('paused', controller.route(s)['action'])
        self.assertIn('interruption while paused requires explicit request source', controller.route(s)['errors'])
        s['interruptions'][0]['allow_while_paused_source'] = '用户另行要求查官网'
        self.assertEqual('handle_interruption', controller.route(s)['action'])
        s['interruptions'][0].update(status='complete', result_evidence='临时结果已交付',
                                     resume_point=controller.route(s)['resume_point'])
        self.assertEqual('reconcile_interruption', controller.route(s)['action'])
        resumed = dict(s, interruptions=[], interruption_resumed_id='temp-1',
                       interruption_resume_source='核对后继续保持用户暂停')
        self.assertEqual([], controller.validate_transition(s, resumed))
        self.assertEqual('paused', controller.route(resumed)['action'])

    def test_nested_interruption_resumes_one_level_at_a_time(self):
        first = interruption(id='first')
        second = interruption(id='second', request='临时插问', source='用户后续消息')
        s = state(interruptions=[first, second])
        self.assertEqual('second', controller.route(s)['interruption_id'])
        s['interruptions'][1].update(status='complete', result_evidence='插问已回答',
                                     resume_point=controller.route(s)['resume_point'])
        self.assertEqual('first', controller.route(s)['resume_to'])
        self.assertIn('resume one interruption at a time',
                      controller.validate_transition(s, dict(s, interruptions=[])))

    def test_interruption_can_be_handled_without_hiding_invalid_original_state(self):
        s = state(phase='execution', interruptions=[interruption()])
        result = controller.route(s)
        self.assertEqual('handle_interruption', result['action'])
        self.assertIn('goals must be presented before execution', result['original_state_errors'])
        s['interruptions'][0].update(status='complete', result_evidence='证据已交付',
                                     resume_point=result['resume_point'])
        resumed = dict(s, interruptions=[], interruption_resumed_id='temp-1',
                       interruption_resume_source='核对原执行状态')
        self.assertEqual('repair_state', controller.route(resumed)['action'])

    def test_pause_is_preserved_and_transition_errors_remain_visible(self):
        previous = state(status='paused', wait_reason='用户暂停', interruptions=[interruption()])
        current = dict(previous, interruptions=[])
        payload = {'previous':previous, 'state':current}
        p = subprocess.run([sys.executable, str(SCRIPT), 'next', '--json', json.dumps(final_payload(payload))],
                           capture_output=True, text=True, check=True)
        result = json.loads(p.stdout)
        self.assertEqual('paused', result['action'])
        self.assertIn('cannot resume before interruption completes or is cancelled', result['errors'])

    def test_cancelled_interruption_is_not_mistaken_for_success(self):
        s = state(interruptions=[interruption()])
        s['interruptions'][0].update(status='cancelled', result_evidence='用户取消该请求',
                                     resume_point=controller.route(s)['resume_point'])
        result = controller.route(s)
        self.assertEqual(('reconcile_interruption', 'cancelled'), (result['action'], result['outcome']))
        changed = copy.deepcopy(s)
        changed['interruptions'][0]['status'] = 'complete'
        self.assertIn('completed interruption cannot change status', controller.validate_transition(s, changed))

    def test_paused_interruption_requires_explicit_resume(self):
        previous = state(interruptions=[interruption(status='paused', wait_reason='用户暂停临时请求')])
        current = copy.deepcopy(previous)
        current['interruptions'][0]['status'] = 'continue'
        self.assertIn('resuming paused interruption requires source', controller.validate_transition(previous, current))
        previous['interruptions'][0]['resume_source'] = '上一次恢复临时请求'
        current['interruptions'][0]['resume_source'] = '上一次恢复临时请求 '
        self.assertIn('resuming paused interruption requires source', controller.validate_transition(previous, current))
        current['interruptions'][0]['resume_source'] = '用户要求继续临时请求'
        self.assertEqual([], controller.validate_transition(previous, current))

    def test_blocked_interruption_can_be_cancelled_or_continued_without_keywords(self):
        s = state(status='wait_user', wait_reason='原问题未答', wait_evidence='原问题已展示',
                  interruptions=[interruption()])
        point = controller.route(s)['resume_point']
        frame = s['interruptions'][0]
        frame.update(status='blocked', wait_reason='等待权限', resume_point=point)
        self.assertEqual('wait_interruption', controller.route(s)['action'])
        cancelled = copy.deepcopy(s)
        cancelled['interruptions'][0].update(status='cancelled', result_evidence='用户明确取消临时请求')
        result = controller.route(cancelled)
        self.assertEqual(('reconcile_interruption', 'cancelled', 'wait_user'),
                         (result['action'], result['outcome'], result['resume_point']['status']))
        frame['status'] = 'continue'
        self.assertEqual('handle_interruption', controller.route(s)['action'])

    def test_completed_interruption_without_saved_resume_point_must_be_recovered(self):
        s = state(interruptions=[interruption(status='complete', result_evidence='文件已读取')])
        result = controller.route(s)
        self.assertEqual('repair_state', result['action'])
        self.assertIn('interruption resume_point required before reconciliation', result['errors'])

    def test_unrelated_result_waits_for_permission_and_keeps_its_own_graph_node(self):
        parent = state(status='wait_user', wait_reason='原问题未答', wait_evidence='选哪份帮助？',
                       next_action='等用户选择帮助内容')
        frame = interruption()
        frame.update(status='complete', result_evidence='323', branch={'relation': 'unrelated', 'origin': 'discuss'},
                     resume_point=controller.make_resume_point(parent))
        closed = dict(parent, interruptions=[frame])
        self.assertEqual('ask_return_to_main', controller.route(closed)['action'])
        frame.update(return_question_source='刚才询问是否返回')
        self.assertEqual('wait_interruption', controller.route(closed)['action'])
        frame.update(return_answer='no', return_answer_source='用户暂时不返回')
        self.assertEqual('wait_interruption', controller.route(closed)['action'])
        frame.update(return_answer='yes', return_answer_source='用户随后同意返回')
        self.assertEqual('reconcile_interruption', controller.route(closed)['action'])
        graph = controller.closure_overview([], [], [controller.branch_record(frame)])
        self.assertEqual(1, sum('b1' in line for line in graph))
        self.assertTrue(next(line for line in graph if 'b1' in line).startswith('b1['))

    def test_interruption_cli_lifecycle_reconciles_before_original_wait(self):
        parent = state(status='wait_user', wait_reason='原问题未答', wait_evidence='原问题已展示',
                       next_action='等待原问题')
        active = dict(parent, interruptions=[interruption()])
        completed = copy.deepcopy(active)
        completed['interruptions'][0].update(status='complete', result_evidence='网站结果已交付',
                                             resume_point=controller.route(active)['resume_point'])
        resumed = dict(completed, interruptions=[], interruption_resumed_id='temp-1',
                       interruption_resume_source='已核对原问题仍未回答')
        for previous, current, expected in ((parent, active, 'handle_interruption'),
                                            (active, completed, 'reconcile_interruption'),
                                            (completed, resumed, 'wait_user')):
            payload = {'previous':previous, 'state':current}
            p = subprocess.run([sys.executable, str(SCRIPT), 'next', '--json', json.dumps(final_payload(payload))],
                               capture_output=True, text=True, check=True)
            self.assertEqual(expected, json.loads(p.stdout)['action'])

    def test_single_state_carries_resume_point_without_full_previous_snapshot(self):
        s = state(status='wait_user', wait_reason='原问题未答', wait_evidence='原问题已展示',
                  next_action='等待原问题', interruptions=[interruption()])
        point = controller.route(s)['resume_point']
        s['interruptions'][0].update(status='complete', result_evidence='结果已取得', resume_point=point)
        p = subprocess.run([sys.executable, str(SCRIPT), 'next', '--json', json.dumps(s)],
                           capture_output=True, text=True, check=True)
        result = json.loads(p.stdout)
        self.assertEqual('reconcile_interruption', result['action'])
        self.assertEqual(point, result['resume_point'])
        self.assertEqual('structure_only', result['scope'])

    def test_saved_resume_point_survives_later_root_state_changes(self):
        s = state(status='wait_user', wait_reason='原问题未答', wait_evidence='原问题已展示',
                  next_action='等待原问题', interruptions=[interruption()])
        point = controller.route(s)['resume_point']
        s.update(status='continue', next_action='处理临时事项')
        s['interruptions'][0].update(status='complete', result_evidence='结果已取得', resume_point=point)
        result = controller.route(s)
        self.assertEqual('wait_user', result['resume_point']['status'])
        self.assertEqual('等待原问题', result['resume_point']['next_action'])

    def test_saved_resume_point_cannot_be_rewritten_when_prior_state_is_available(self):
        previous = state(status='wait_user', wait_reason='原问题未答', wait_evidence='原问题已展示',
                         next_action='等待原问题', interruptions=[interruption()])
        previous['interruptions'][0]['resume_point'] = controller.route(previous)['resume_point']
        current = copy.deepcopy(previous)
        current['interruptions'][0]['resume_point']['status'] = 'continue'
        self.assertIn('saved interruption resume_point cannot change', controller.validate_transition(previous, current))

    def test_resume_point_with_no_identifiable_parent_is_rejected(self):
        s = state(interruptions=[interruption(status='complete', result_evidence='结果',
                                             resume_point={'status':'continue','next_action':'继续'})])
        self.assertIn('resume_point requires original phase or interruption id', controller.validate(s))

    def test_temporary_request_can_report_parent_errors_without_declaring_check_passed(self):
        s = state(phase='execution', interruptions=[interruption()])
        p = subprocess.run([sys.executable, str(SCRIPT), 'next', '--json', json.dumps(s)],
                           capture_output=True, text=True, check=True)
        result = json.loads(p.stdout)
        self.assertEqual('handle_interruption', result['action'])
        self.assertTrue(result['original_state_errors'])
        check = subprocess.run([sys.executable, str(SCRIPT), 'check', '--json', json.dumps(s)],
                               capture_output=True, text=True)
        self.assertNotEqual(0, check.returncode)
        self.assertFalse(json.loads(check.stdout)['ok'])

    def test_draft_cannot_be_marked_presented_without_delivery_reference(self):
        s = state(plan={'presented': False, 'draft_presented': True})
        self.assertIn('presented draft requires evidence', controller.validate(s))
        self.assertEqual('repair_state', controller.route(s)['action'])

    def test_presented_plan_is_not_reissued_as_draft_on_confirmation(self):
        s = state(plan={'presented': True, 'evidence': '上一轮正式计划正文'},
                  decisions=[{'id':'confirmation','subject':'计划确认','status':'pending'}])
        self.assertEqual('resolve_pending', controller.route(s)['action'])
        s['coverage_checked'] = False
        self.assertEqual('resolve_pending', controller.route(s)['action'])

    def test_plan_requires_real_presentation_evidence(self):
        s = state(phase='goals')
        self.assertIn('plan must be presented before goals or execution', controller.validate(s))
        s['plan'] = {'presented': True}
        self.assertIn('presented plan requires evidence', controller.validate(s))

    def test_decision_needs_actual_value_not_only_topic_and_source(self):
        s = state(decisions=[{'id':'refund','subject':'退款规则','status':'decided','source':'用户第 2 轮'}])
        self.assertIn('decided item requires its actual value', controller.validate(s))
        s['decisions'][0]['value'] = '退款金额不得超过实付金额'
        self.assertEqual([], controller.validate(s))

    def test_reported_old_draft_does_not_block_confirmed_formal_plan(self):
        s = state(decisions=[], phase='goals', plan={'presented':True,'evidence':'上轮正式计划',
                  'presentation_id':'上轮正式计划',
                  'draft_delivery':{'status':'reported','evidence':'旧草案'}},
                  gates={'plan':'用户确认计划','goals':None,'execution':None})
        self.assertEqual('present_plan', controller.route(s)['action'])
        s['goals'] = {'presented':True, 'evidence':'合并展示目标', 'presentation_id':'上轮正式计划',
                      'included':[{'id':'G1','kind':'changed','criterion':'合并目标','source':'测试需求'}],
                      'excluded':[], 'evidence_map':{'G1':['合并验证']}}
        s['goal_scope_baseline'] = {'included':s['goals']['included'], 'excluded':[]}
        self.assertEqual('continue_current_phase', controller.route(s)['action'])

    def test_new_plan_request_is_not_satisfied_by_old_draft(self):
        s=state(plan_request_source='本轮请求',plan={'presented':False,'draft_presented':True,
                'draft_evidence':'上一轮草案','draft_for_request':'旧请求'})
        self.assertEqual('verify_plan_request',controller.route(s)['action'])
        s['plan']['draft_not_for_request']='本轮请求'
        self.assertEqual('present_incomplete_plan',controller.route(s)['action'])
        s['plan'].pop('draft_not_for_request')
        s['plan']['draft_for_request']='本轮请求'
        self.assertEqual('resolve_pending',controller.route(s)['action'])
        s['plan'].pop('draft_for_request')
        self.assertEqual('verify_plan_request',controller.route(s)['action'])
        s['decisions']=[]
        reviewed_coverage(s)
        self.assertEqual('request_plan_transition', controller.route(s)['action'])
        self.assertEqual('present_plan', controller.route(confirm_discussion_transition(s))['action'])

    def test_old_draft_can_be_distinguished_without_old_request_reference(self):
        s=state(plan_request_source='本轮请求',plan={'presented':False,'draft_presented':True,
                'draft_evidence':'旧草案先于本轮请求','draft_not_for_request':'本轮请求'})
        self.assertEqual('present_incomplete_plan',controller.route(s)['action'])
        s['plan']['draft_for_request']='本轮请求'
        self.assertIn('draft request references conflict',controller.validate(s))
        self.assertEqual('repair_state',controller.route(s)['action'])

    def test_new_request_draft_lifecycle_does_not_repeat(self):
        s=state(plan_request_source='本轮请求',plan={'presented':False,'draft_presented':True,
                'draft_evidence':'旧草案','draft_not_for_request':'本轮请求'})
        self.assertEqual('present_incomplete_plan',controller.route(s)['action'])
        s['plan'].update(draft_evidence='本轮已交付草案',draft_for_request='本轮请求')
        s['plan'].pop('draft_not_for_request')
        self.assertEqual('resolve_pending',controller.route(s)['action'])

    def test_draft_request_reference_requires_a_delivered_draft(self):
        s=state(plan={'presented':False,'draft_for_request':'某条请求'})
        self.assertIn('draft_for_request requires presented draft',controller.validate(s))
        s['plan']['draft_for_request']=''
        self.assertIn('draft_for_request must be a nonempty reference',controller.validate(s))

    def test_reported_draft_does_not_block_new_formal_plan(self):
        s = state(decisions=[], plan={'presented':False,'draft_presented':True,
                  'draft_evidence':'上轮草案','draft_delivery':{'status':'reported','evidence':'旧草案'}})
        self.assertEqual('request_plan_transition', controller.route(s)['action'])
        self.assertEqual('present_plan', controller.route(confirm_discussion_transition(s))['action'])

    def test_direct_cli_does_not_create_bytecode(self):
        with tempfile.TemporaryDirectory() as d:
            import shutil
            copied=Path(d)/'workflow_control.py';shutil.copy2(SCRIPT,copied)
            p=subprocess.run([sys.executable,str(copied),'next','--json',json.dumps(state(decisions=[]))],capture_output=True,text=True,check=True)
            self.assertEqual('request_plan_transition', json.loads(p.stdout)['action'])
            self.assertFalse((Path(d)/'__pycache__').exists())

    def test_never_treat_missing_source_as_confirmation(self):
        s = state(decisions=[{'id': '1', 'subject': '范围', 'status': 'decided'}])
        self.assertIn('resolved decision requires source', controller.validate(s))

    def test_cannot_complete_before_required_plan_is_presented(self):
        for phase in ('discussion', 'planning'):
            s = state(phase=phase, status='complete', decisions=[], completion_evidence='其他结果')
            self.assertIn('required plan must be presented before completion', controller.validate(s))
            self.assertEqual('repair_state', controller.route(s)['action'])

        s = state(phase='planning', status='complete', decisions=[], completion_evidence='计划已交付',
                  plan={'presented':True, 'evidence':'计划正文', 'presentation_id':'计划正文'})
        self.assertIn('required goals must be presented before completion', controller.validate(s))
        self.assertEqual('repair_state', controller.route(s)['action'])
        s['goals'] = {'presented':True, 'evidence':'计划与目标正文', 'presentation_id':'计划正文',
                      'included':[{'id':'G1','kind':'changed','criterion':'目标','source':'测试需求'}],
                      'excluded': [], 'evidence_map': {'G1': [observed_evidence('计划与目标正文')]}}
        s['goal_scope_baseline'] = {'included':s['goals']['included'], 'excluded':[]}
        self.assertIn('planned task must reach verification before completion', controller.validate(s))
        self.assertEqual('repair_state', controller.route(s)['action'])
        s.update(phase='verification', execution_occurred=False, read_only=True)
        self.assertIn('plan and goal confirmation required before completion', controller.validate(s))
        s['gates'].update(plan='用户确认正式计划', goals='用户确认验收目标')
        self.assertNotEqual('complete', controller.route(s)['action'])
        s['plan']['steps'][0].update(status='done', evidence='按计划核验文档与交付回执')
        self.assertEqual('complete', controller.route(s)['action'])

    def test_cannot_complete_before_coverage_check(self):
        s = state(status='complete', decisions=[], coverage_checked=False,
                  plan={'presented':True, 'evidence':'正式计划已发出'}, completion_evidence='正文')
        self.assertIn('coverage check required before completion', controller.validate(s))

    def test_complete_requires_no_pending_and_evidence(self):
        errors = controller.validate(state(status='complete'))
        self.assertIn('pending decisions prevent completion', errors)
        self.assertIn('completion evidence required', errors)

    def test_malformed_types_do_not_crash(self):
        for field in ('phase', 'status'):
            s = state(**{field: []})
            self.assertTrue(controller.validate(s))

    def test_malformed_goal_scope_types_do_not_crash(self):
        s = state(
            decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={'presented': True, 'evidence': '目标',
                   'included': [{'id':'G1','kind':[],'criterion':'目标','source':'用户'}],
                   'excluded': [], 'evidence_map': 'oops'},
            completion_basis=[],
            completion_request_source='用户要求完成',
        )
        errors = controller.validate(s)
        self.assertIn('goals.included[0] kind must be changed or associated', errors)
        self.assertIn('goals.evidence_map must be an object', errors)
        self.assertIn('invalid completion_basis', errors)

    def test_unknown_side_effect_prevents_completion_but_pause_is_respected(self):
        op={'id':'job','reference':'原操作','status':'unknown','side_effect':True,'blocks_next':True}
        s=state(plan={'presented':True,'evidence':'之前已展示'}, decisions=[], operations=[op])
        self.assertEqual('check_operation', controller.route(s)['action'])
        s.update(status='complete',completion_evidence='正文已交付')
        self.assertIn('unresolved operation prevents completion',controller.validate(s))
        s.update(status='paused',wait_reason='用户暂停')
        self.assertEqual('paused',controller.route(s)['action'])

    def test_blocking_read_only_operation_must_be_observed_before_next_or_completion(self):
        op = {'id':'search', 'reference':'原调查', 'status':'running', 'side_effect':False, 'blocks_next':True}
        s = state(phase='execution', decisions=[], plan={'presented':True,'evidence':'计划正文'},
                  goals={'presented':True,'evidence':'目标正文'},
                  gates={'plan':'确认计划','goals':'确认目标','execution':'执行授权'}, operations=[op])
        self.assertEqual('check_operation', controller.route(s)['action'])
        op['status'] = 'unknown'
        self.assertEqual('check_operation', controller.route(s)['action'])
        s.update(status='complete', completion_evidence='已交付')
        self.assertIn('unresolved operation prevents completion', controller.validate(s))
        op.update(status='succeeded', evidence='实际结果')
        self.assertNotIn('unresolved operation prevents completion', controller.validate(s))

    def test_read_only_operation_can_be_checked_independently_while_waiting(self):
        op = {'id':'search', 'reference':'原调查', 'status':'running', 'side_effect':False,
              'blocks_next':False, 'independent_of_wait':True}
        s = state(status='wait_user', wait_reason='等待决定', wait_evidence='已展示问题', operations=[op])
        self.assertEqual(['原调查'], controller.route(s)['independent_checks'])

    def test_operation_fields_and_result_evidence_are_validated(self):
        op={'id':'job','reference':'原操作','status':'unkown','side_effect':True,'blocks_next':True}
        s=state(decisions=[],plan={'presented':True,'evidence':'已展示'},status='complete',completion_evidence='已交付',operations=[op])
        self.assertIn('invalid operation status',controller.validate(s))
        op['status']='succeeded'
        self.assertIn('operation result requires evidence',controller.validate(s))
        op.update(status='unknown',blocks_completion=False)
        self.assertIn('nonblocking operation requires reason',controller.validate(s))
        op['blocks_next']='false'
        self.assertIn('operation blocks_next must be boolean',controller.validate(s))

    def test_local_work_checks_blocking_unknown_side_effect_before_retry(self):
        op={'id':'a','reference':'原操作','status':'unknown','side_effect':True,'blocks_next':True}
        s=state(phase='execution', decisions=[], plan={'presented':True,'evidence':'已展示计划'},
                goals={'presented':True,'evidence':'已展示目标'},
                gates={'plan':'确认','goals':'确认','execution':'授权'},local_only=True,local_done=False,
                next_action='重试原操作',operations=[op])
        s['plan']['steps'] = [{'id':'S1','action':'重试原操作','status':'pending'}]
        s['execution_scope']['allowed_actions'] = ['重试原操作']
        refresh_execution(s)
        self.assertEqual('check_operation',controller.route(s)['action'])
        op['blocks_next']=False
        self.assertEqual('continue_local',controller.route(s)['action'])
        op['blocks_next']=True
        self.assertEqual('check_operation',controller.route(s)['action'])
        op.update(status='running')
        self.assertEqual('check_operation',controller.route(s)['action'])
        op.update(status='succeeded',evidence='命令已完成')
        s['plan']['steps'][0].update(status='done', evidence='原操作完成')
        tracking_fixture(s)
        s['local_done']=True
        self.assertEqual('local_complete',controller.route(s)['action'])
        op.update(status='failed',evidence='命令失败')
        self.assertEqual('handle_operation_failure',controller.route(s)['action'])
        s.update(status='paused',wait_reason='用户暂停')
        self.assertEqual('paused',controller.route(s)['action'])

    def test_final_rejects_failed_blocking_operation(self):
        op={'id':'a','reference':'原操作','status':'failed','side_effect':True,
            'blocks_next':True,'evidence':'命令失败'}
        s=state(status='wait_user',wait_reason='等待用户',wait_evidence='已展示问题',
                plan_requested=False,local_only=True,local_done=True,
                discussion_question_waiver_source='用户要求本轮只解释',
                operations=[op])
        self.assertIn(
            'discussion final blocked by unresolved operation: 原操作',
            discussion_errors(s,'解释完成。',handoff('waived')),
        )

    def test_failed_blocking_operation_prevents_overall_completion(self):
        op = {'id': 'a', 'reference': '原操作', 'status': 'failed', 'side_effect': True,
              'blocks_next': False, 'evidence': '命令失败'}
        s = state(
            phase='execution', status='complete', decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={'presented': True, 'evidence': '目标'},
            gates={'plan': '确认', 'goals': '确认', 'execution': '授权',
                   'subagents': '用户委托'},
            completion_evidence='已交付', operations=[op],
        )
        self.assertIn('unresolved operation prevents completion', controller.validate(s))

    def test_failed_blocking_operation_precedes_waiting_status(self):
        op = {'id': 'a', 'reference': '原操作', 'status': 'failed',
              'side_effect': True, 'blocks_next': True, 'evidence': '命令失败'}
        for status in ('wait_user', 'wait_tool'):
            s = state(
                status=status, wait_reason='等待外部条件',
                wait_evidence='已展示问题', plan_requested=False,
                decisions=[], operations=[op],
            )
            self.assertEqual('handle_operation_failure', controller.route(s)['action'])

    def test_superseded_goal_cannot_be_used_for_completion(self):
        s = state(
            phase='execution', status='complete', decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={
                'presented': True,
                'evidence': '旧目标',
                'status': 'superseded',
                'source': '用户新范围',
                'superseded_by': '新目标',
            },
            gates={'plan': '确认', 'goals': '旧目标确认', 'execution': '授权',
                   'subagents': '用户选择不开启'},
            completion_evidence='已交付',
        )
        self.assertIn('superseded goals cannot be used for completion', controller.validate(s))

    def test_superseded_goals_support_local_goal_id_without_host(self):
        s = state(
            decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={
                'presented': True, 'evidence': '新范围目标',
                'local_goal_id': 'local:G1',
                'included': [{'id':'G1','kind':'changed','criterion':'新目标','source':'用户新要求'}],
                'excluded': [], 'evidence_map': {},
            },
            superseded_goals=[{
                'objective': '旧范围目标',
                'host_id': None,
                'local_goal_id': 'local:G1',
                'source': '用户改变目标',
                'superseded_by': '新范围目标',
            }],
            host_goal_sync='unavailable',
        )
        self.assertEqual([], controller.validate(s))
        s['superseded_goals'][0].pop('local_goal_id')
        self.assertIn('superseded goal requires host_id or local_goal_id', controller.validate(s))
        s['superseded_goals'][0]['host_id'] = 'host-1'
        self.assertEqual([], controller.validate(s))
        s['host_goal_sync'] = 'synced'
        s['superseded_goals'][0]['host_id'] = None
        self.assertIn('host goal sync requires a nonempty host_id', controller.validate(s))

    def test_local_goal_id_change_requires_new_goal_source(self):
        previous = state(
            decisions=[],
            plan={'presented': True, 'evidence': '计划'},
            goals={
                'presented': True, 'evidence': '目标',
                'local_goal_id': 'local:old',
                'included': [{'id':'G1','kind':'changed','criterion':'改动','source':'用户要求'}],
                'excluded': [], 'evidence_map': {'G1':['证据']},
            },
            gates={'plan': '确认', 'goals': '确认', 'execution': '授权',
                   'subagents': '用户选择不开启'},
        )
        current = copy.deepcopy(previous)
        current['goals']['local_goal_id'] = 'local:new'
        errors = controller.validate_transition(previous, current)
        self.assertIn('changed goals require current goal confirmation source', errors)
        self.assertIn('changed goals require superseded_goals or stale host goal record', errors)
        current['goals'].pop('local_goal_id')
        errors = controller.validate_transition(previous, current)
        self.assertIn('changed goals require current goal confirmation source', errors)
        self.assertIn('changed goals require superseded_goals or stale host goal record', errors)

    def test_business_completion_can_report_stale_host_goal(self):
        s = state(
            phase='execution', status='complete', decisions=[],
            plan={'presented': True, 'evidence': '新范围计划'},
            goals={'presented': True, 'evidence': '新范围目标', 'status': 'active'},
            superseded_goals=[{
                'objective': '旧范围目标',
                'host_id': 'host-1',
                'source': '用户新范围',
                'superseded_by': '新范围目标',
            }],
            host_goal_sync='stale',
            gates={'plan': '确认', 'goals': '新目标确认', 'execution': '授权',
                   'subagents': '用户选择不开启'},
            completion_evidence='新范围已验收',
        )
        self.assertEqual([], controller.validate(s))

    def test_changed_goal_requires_current_confirmation_source(self):
        previous = state(
            goals={'presented': True, 'evidence': '旧目标'},
            gates={'plan': '旧计划确认', 'goals': '旧目标确认',
                   'execution': '旧执行授权', 'subagents': '用户选择不开启'},
            decisions=[], plan_requested=False,
        )
        current = copy.deepcopy(previous)
        current['goals']['evidence'] = '新目标'
        current['impact_review'] = {'reason': '范围变化', 'retained': ['plan']}
        current['superseded_goals'] = [{
            'objective': '旧目标',
            'host_id': 'host-1',
            'source': '用户新范围',
            'superseded_by': '新目标',
        }]
        self.assertIn(
            'changed goals require current goal confirmation source',
            controller.validate_transition(previous, current),
        )
        current['gates']['goals'] = None
        self.assertIn(
            'changed goals require current goal confirmation source',
            controller.validate_transition(previous, current),
        )
        previous['gates']['goals'] = None
        self.assertIn(
            'changed goals require current goal confirmation source',
            controller.validate_transition(previous, current),
        )

    def test_duplicate_operations_are_not_treated_as_new_work(self):
        op={'id':'a','reference':'同一个作业','status':'unknown','side_effect':True,'blocks_next':True}
        s=state(operations=[op,dict(op,id='b')])
        self.assertIn('operation reference missing or duplicated',controller.validate(s))

    def test_one_message_can_confirm_plan_goals_and_execution(self):
        s=state(phase='execution',decisions=[],plan={'presented':True,'evidence':'已展示计划'},
                goals={'presented':True,'evidence':'已展示目标'},
                gates={'plan':'用户第 3 条','goals':'用户第 3 条','execution':'用户第 3 条'})
        self.assertEqual([],controller.validate(s))

    def test_transition_does_not_silently_withdraw_plan_request(self):
        previous=state(decisions=[]);current=dict(previous,plan_requested=False)
        self.assertIn('withdrawing plan request requires source',controller.validate_transition(previous,current))
        current['plan_request_change_source']='用户明确撤回'
        self.assertEqual([],controller.validate_transition(previous,current))

    def test_fulfilled_plan_request_can_be_cleared(self):
        previous = wait_for_discussion_transition(state(decisions=[]))
        current = state(decisions=[], plan_requested=False,
                        plan={'presented': True, 'evidence': '同轮展示'},
                        goals={'presented': True, 'evidence': '同轮展示'})
        self.assertIn('first formal plan presentation requires confirmed discussion transition',
                      controller.validate_transition(previous, current))
        self.assertEqual([], controller.validate_transition(previous, confirm_discussion_transition(current)))

    def test_old_plan_does_not_fulfil_new_plan_request(self):
        previous=state(decisions=[],plan={'presented':True,'evidence':'旧计划'})
        current=dict(previous,plan_requested=False)
        self.assertIn('withdrawing plan request requires source',controller.validate_transition(previous,current))
        current['plan']={'presented':True,'evidence':'新计划'}
        current['plan_revision_source']='用户要求新计划'
        self.assertEqual([],controller.validate_transition(previous,current))

    def test_previously_delivered_request_can_be_cleared_with_delivery_reference(self):
        previous=state(decisions=[],plan={'presented':True,'evidence':'已交付本次请求的计划'})
        current=dict(previous,plan_requested=False,plan_request_delivery_source='本次请求的交付消息')
        self.assertEqual([],controller.validate_transition(previous,current))

    def test_malformed_impact_review_is_reported(self):
        old=state(decisions=[{'id':'x','subject':'范围','status':'decided','value':'只读','source':'旧'}],gates={'plan':'旧授权','goals':None,'execution':None})
        new=dict(old,decisions=[{'id':'x','subject':'范围','status':'decided','value':'写入','source':'新',
                                 'meaning_revision':'新'}],impact_review={'reason':'已检查','retained':[{}]})
        self.assertIn('changed scope requires reviewing retained authorizations',controller.validate_transition(old,new))

    def test_transition_preserves_user_decision_source_and_pause(self):
        previous=state(status='paused',wait_reason='用户暂停',decisions=[{'id':'x','subject':'范围','status':'decided','value':'不删除','source':'用户旧要求'}])
        current=dict(previous,status='continue',decisions=[{'id':'x','subject':'范围','status':'decided',
                     'value':'允许删除','source':'用户旧要求','meaning_revision':'用户明确修改'}])
        errors=controller.validate_transition(previous,current)
        self.assertIn('resuming paused task requires source',errors)
        self.assertIn('changed decision requires new source',errors)
        current['resume_source']='用户明确恢复';current['decisions'][0]['source']='用户明确修改'
        self.assertEqual([],controller.validate_transition(previous,current))

    def test_changed_decision_requires_review_of_unchanged_authorizations(self):
        old=state(phase='execution',plan={'presented':True,'evidence':'旧计划'},
                  decisions=[{'id':'scope','subject':'范围','status':'decided','value':'只读','source':'消息2'}],
                  gates={'plan':'消息2','goals':'消息2','execution':'消息2'})
        new=dict(old,decisions=[{'id':'scope','subject':'范围','status':'decided','value':'写入',
                                 'source':'消息3','meaning_revision':'消息3'}],gates=dict(old['gates']))
        self.assertIn('changed scope requires reviewing retained authorizations',controller.validate_transition(old,new))
        new['impact_review']={'reason':'已有授权明确涵盖新范围','retained':['plan','goals','execution','subagents']}
        self.assertEqual([],controller.validate_transition(old,new))
        new.pop('impact_review');new['gates']={'plan':'消息3','goals':'消息3','execution':'消息3'}
        self.assertEqual([],controller.validate_transition(old,new))

    def test_excluded_and_delegated_changes_cannot_silently_reuse_old_authority(self):
        for status in ('excluded', 'delegated'):
            with self.subTest(status=status):
                old = state(decisions=[{'id':'d1','subject':'发布范围','status':status,
                                        'value':'不发布','source':'原要求'}],
                            gates={'plan':'原授权','goals':'原授权','execution':'原授权'})
                new = copy.deepcopy(old)
                new['decisions'][0].update(status='decided', value='发布')
                errors = controller.validate_transition(old, new)
                self.assertIn('changed decision requires new source', errors)
                self.assertIn('changed scope requires reviewing retained authorizations', errors)
                new['decisions'][0]['source'] = '用户新的明确要求'
                new['impact_review'] = {'reason':'核对新要求覆盖的范围', 'retained':list(controller.GATES)}
                self.assertEqual([], controller.validate_transition(old, new))
                removed = copy.deepcopy(old)
                removed['decisions'] = []
                errors = controller.validate_transition(old, removed)
                self.assertIn('removed decision requires source', errors)
                self.assertIn('changed scope requires reviewing retained authorizations', errors)
                removed['removed_decisions'] = {'d1':'用户明确撤回该事项'}
                removed['impact_review'] = {'reason':'撤回不影响其余授权', 'retained':list(controller.GATES)}
                self.assertEqual([], controller.validate_transition(old, removed))

    def test_delegated_adjustment_reuses_its_source_only_with_impact_review(self):
        old = state(decisions=[{'id':'d1','subject':'标题措辞','status':'delegated',
                                'value':'方案甲','source':'用户委托标题措辞'}],
                    gates={'plan':'委托方案','goals':'确认目标','execution':'执行授权'})
        new = copy.deepcopy(old)
        new['decisions'][0].update(value='方案乙', meaning_revision='本轮委托方案', detail_source='本轮委托方案')
        self.assertTrue(controller.validate_transition(old, new))
        new['impact_review'] = {'reason':'仍仅调整标题措辞，原委托及其余授权均适用',
                                'retained':list(controller.GATES)}
        self.assertEqual([], controller.validate_transition(old, new))
        new['decisions'][0].update(subject='标题和正文', status='decided', meaning_revision='扩大范围的来源')
        self.assertIn('changed decision requires new source', controller.validate_transition(old, new))

    def test_removed_decision_and_new_plan_need_sources_and_impact_review(self):
        old=state(plan={'presented':True,'evidence':'旧计划'},
                  decisions=[{'id':'x','subject':'范围','status':'decided','value':'只读','source':'消息2'}],
                  gates={'plan':'消息2','goals':None,'execution':'消息2'})
        new=dict(old,decisions=[],plan={'presented':True,'evidence':'新计划'},gates=dict(old['gates']))
        errors=controller.validate_transition(old,new)
        self.assertIn('removed decision requires source',errors)
        self.assertIn('changed scope requires reviewing retained authorizations',errors)

    def test_discussion_cannot_drop_or_defer_a_pending_item_without_evidence(self):
        current_item = {'id': 'd1', 'subject': '现有预览及待定保留时长', 'status': 'pending'}
        later_item = {'id': 'd2', 'subject': '访问权限', 'status': 'pending'}
        previous = state(decisions=[current_item, later_item], plan_requested=False)
        current = dict(previous, decisions=[later_item])
        self.assertIn('removed pending decision requires the source that resolved or replaced it: d1',
                      controller.validate_transition(previous, current))
        current['removed_decisions'] = {'d1': '用户明确取消本次保留时长的讨论'}
        self.assertEqual([], controller.validate_transition(previous, current))

        deferred = dict(current_item, blocks_plan=False, nonblocking_reason='本期采用已确认默认值')
        current = dict(previous, decisions=[deferred, later_item])
        self.assertIn('deferring a pending decision requires supporting evidence: d1',
                      controller.validate_transition(previous, current))
        deferred['detail_source'] = '需求第 2 节：本期沿用 30 天，统一调整留到后续方案'
        deferred['deferral_basis'] = 'no_current_dependency'
        self.assertEqual([], controller.validate_transition(previous, current))

    def test_transition_checks_old_plan_authority(self):
        previous=state(plan={'presented':True,'evidence':'旧计划'},gates={'plan':'旧确认','goals':'目标','execution':'旧执行授权'})
        current=dict(previous,plan={'presented':False},gates=dict(previous['gates']))
        errors=controller.validate_transition(previous,current)
        self.assertIn('changed plan requires reviewing old plan authorization',errors)
        self.assertIn('changed plan requires reviewing old execution authorization',errors)
        current['gates'].update(plan=None,execution=None)
        current['plan_revision_source']='用户要求撤下旧计划'
        self.assertEqual([],controller.validate_transition(previous,current))

    def test_changed_goals_reopen_only_the_affected_authorizations(self):
        previous=state(goals={'presented':True,'evidence':'旧目标'},
                       gates={'plan':'计划确认','goals':'目标确认','execution':'执行授权'})
        current=dict(previous,goals={'presented':False},gates=dict(previous['gates']))
        errors=controller.validate_transition(previous,current)
        self.assertIn('changed goals require reviewing old goals authorization',errors)
        self.assertIn('changed goals require reviewing old execution authorization',errors)
        current['superseded_goals']=[{
            'objective':'旧目标',
            'host_id':'host-1',
            'source':'用户要求变更目标',
            'superseded_by':'新目标',
        }]
        current['gates'].update(goals='用户确认新目标', execution=None)
        current['impact_review']={'reason':'计划确认和子代理设置不受新目标影响', 'retained':['plan','subagents']}
        self.assertEqual([],controller.validate_transition(previous,current))

    def test_plan_delta_keeps_unaffected_goal_confirmation(self):
        previous = state(plan={'presented':True, 'evidence':'原计划正文'},
                         goals={'presented':True, 'evidence':'原目标正文'},
                         gates={'plan':'原计划确认','goals':'原目标确认','execution':'原执行授权'})
        current = copy.deepcopy(previous)
        current['plan']['evidence'] = '原计划正文及第2项修改'
        current['plan_revision_source'] = '用户确认第2项计划修改'
        current['gates'].update(plan='第2项新确认', execution=None)
        current['impact_review'] = {'reason':'目标及子代理选择不受第2项修改影响', 'retained':['goals','subagents']}
        self.assertEqual([], controller.validate_transition(previous, current))
        self.assertEqual('原目标确认', current['gates']['goals'])

    def test_goal_delta_keeps_unaffected_plan_confirmation(self):
        previous = state(plan={'presented':True, 'evidence':'原计划正文'},
                         goals={'presented':True, 'evidence':'原目标正文'},
                         gates={'plan':'原计划确认','goals':'原目标确认','execution':'原执行授权'})
        current = copy.deepcopy(previous)
        current['goals']['evidence'] = '原目标正文及新增目标'
        current['gates'].update(goals='新增目标确认', execution=None)
        current['superseded_goals'] = [{
            'objective': '原目标正文',
            'host_id': 'host-old',
            'source': '用户新增目标',
            'superseded_by': '原目标正文及新增目标',
        }]
        current['impact_review'] = {'reason':'已确认计划及子代理选择不受新增目标影响', 'retained':['plan','subagents']}
        self.assertEqual([], controller.validate_transition(previous, current))
        self.assertEqual('原计划确认', current['gates']['plan'])

    def test_cli_supports_optional_transition_comparison(self):
        previous=state(decisions=[]);current=dict(previous,plan_requested=False)
        payload={'previous':previous,'state':current}
        p=subprocess.run([sys.executable,str(SCRIPT),'next','--json',json.dumps(final_payload(payload))],capture_output=True,text=True)
        self.assertNotEqual(0,p.returncode)
        self.assertEqual('repair_state',json.loads(p.stdout)['action'])

    def test_cli_marks_validation_as_structural_only(self):
        p=subprocess.run([sys.executable,str(SCRIPT),'check','--json',json.dumps(state(decisions=[]))],capture_output=True,text=True,check=True)
        result=json.loads(p.stdout)
        self.assertTrue(result['ok']);self.assertEqual('structure_only',result['scope'])

    def test_state_file_metadata_is_untouched(self):
        import shutil
        if sys.platform != 'darwin' or not shutil.which('xattr'):
            self.skipTest('macOS extended attributes unavailable')
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'state.json';path.write_text(json.dumps(state(decisions=[])),encoding='utf-8')
            subprocess.run(['xattr','-w','com.example.task-driver','keep',str(path)],check=True)
            before=path.read_bytes()
            subprocess.run([sys.executable,str(SCRIPT),'next','--state',str(path)],capture_output=True,text=True,check=True)
            attr=subprocess.run(['xattr','-p','com.example.task-driver',str(path)],capture_output=True,text=True,check=True)
            self.assertEqual(before,path.read_bytes());self.assertEqual('keep',attr.stdout.strip())

    def test_inline_state_needs_no_file(self):
        s = confirm_discussion_transition(state(decisions=[]))
        payload = {'state': s, 'previous': wait_for_discussion_transition(state(decisions=[]))}
        p = subprocess.run([sys.executable, str(SCRIPT), 'next', '--json', json.dumps(final_payload(payload))],
                           capture_output=True, text=True, check=True)
        result = json.loads(p.stdout)
        self.assertEqual('present_plan', result['action'])
        self.assertIn('不等于', result['instruction'])

    def test_cli_preserves_real_plan_only_history_but_requires_a_previous_state(self):
        s = state(decisions=[], phase='planning', plan={'presented': True, 'evidence': '真实旧计划'})
        for previous, action in (
            (None, 'repair_state'),
            (state(decisions=[]), 'repair_state'),
            (s, 'present_plan'),
        ):
            with self.subTest(action=action, previous=previous):
                payload = {'state': s, 'previous': previous}
                result = subprocess.run(
                    [sys.executable, str(SCRIPT), 'next', '--json', json.dumps(final_payload(payload))],
                    capture_output=True, text=True,
                )
                self.assertEqual(action, json.loads(result.stdout)['action'])

    def test_diagnostics_do_not_convert_invalid_phase_or_release_execution(self):
        s = state(phase='plan', decisions=[])
        before = copy.deepcopy(s)
        for mode in ('check', 'next', 'begin'):
            with self.subTest(mode=mode):
                p = subprocess.run([sys.executable, str(SCRIPT), mode, '--json', json.dumps(s)],
                                   capture_output=True, text=True)
                result = json.loads(p.stdout)
                self.assertNotEqual(0, p.returncode)
                self.assertIn('invalid phase', result['errors'])
                self.assertNotIn('execution_receipt', result)
                if mode == 'next':
                    self.assertEqual('repair_state', result['action'])
                else:
                    self.assertFalse(result['ok'])
                detail = next(d for d in result['diagnostics'] if d['field'] == 'phase')
                self.assertEqual('plan', detail['actual'])
                self.assertIn('planning', detail['allowed'])
                self.assertNotIn('plan', detail['allowed'])
        self.assertEqual(before, s)

    def test_missing_presentation_evidence_still_fails_without_inventing_sources(self):
        s = state(decisions=[], plan={'presented': True}, goals={'presented': True})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            path.write_text(json.dumps(s), encoding='utf-8')
            before = path.read_bytes()
            for mode in ('check', 'next'):
                with self.subTest(mode=mode):
                    p = subprocess.run([sys.executable, str(SCRIPT), mode, '--state', str(path)],
                                       capture_output=True, text=True)
                    result = json.loads(p.stdout)
                    self.assertNotEqual(0, p.returncode)
                    self.assertIn('presented plan requires evidence', result['errors'])
                    self.assertIn('presented goals require evidence', result['errors'])
                    self.assertEqual({'plan.evidence', 'goals.evidence'},
                                     {d['field'] for d in result['diagnostics']})
                    for detail in result['diagnostics']:
                        self.assertIn('禁止填未来回复', detail['hint'])
                        self.assertIn('恢复其真实来源', detail['hint'])
                    self.assertEqual(before, path.read_bytes())

    def test_diagnostics_preserve_result_and_state_and_do_not_appear_on_success(self):
        s = state(phase='plan')
        result = {'action': 'repair_state', 'errors': ['invalid phase', 'other existing error'],
                  'instruction': 'existing instruction', 'scope': 'structure_only'}
        before_result, before_state = copy.deepcopy(result), copy.deepcopy(s)
        controller.add_error_diagnostics(result, s)
        result.pop('diagnostics')
        self.assertEqual(before_result, result)
        self.assertEqual(before_state, s)
        p = subprocess.run([sys.executable, str(SCRIPT), 'next', '--json',
                            json.dumps(state(decisions=[]))], capture_output=True, text=True, check=True)
        self.assertEqual('request_plan_transition', json.loads(p.stdout)['action'])
        self.assertNotIn('diagnostics', json.loads(p.stdout))

    def test_diagnostics_locate_changed_goals_without_updating_evidence(self):
        previous = state(
            plan={'presented': True, 'evidence': '计划'},
            goals={'presented': True, 'evidence': '旧目标'},
        )
        current = copy.deepcopy(previous)
        current['goals']['included'][0].update(criterion='已改变的验收结果', meaning_revision='用户修改要求')
        payload = {'state': current, 'previous': previous}
        result = subprocess.run(
            [sys.executable, str(SCRIPT), 'next', '--state', '-'],
            input=json.dumps(final_payload(payload)), capture_output=True, text=True,
        )
        response = json.loads(result.stdout)
        self.assertNotEqual(0, result.returncode)
        self.assertEqual('repair_state', response['action'])
        self.assertIn('changed goals require superseded_goals or stale host goal record',
                      response['errors'])
        goal_diagnostic = next(item for item in response['diagnostics'] if item['field'] == 'goals')
        self.assertEqual(['G1'], goal_diagnostic['changed_goal_ids'])
        self.assertIn('evidence_map', goal_diagnostic['hint'])

    def test_closure_review_diagnostics_locate_missing_source_support(self):
        checkpoint = state(decisions=[], confirmed_requirements=[report_requirement()], plan_requested=False)
        final = handoff('plan_transition', reviewer='main')
        final['semantic_review']['checks']['source_meaning_preserved'] = False
        payload = {'previous': copy.deepcopy(checkpoint), 'state': checkpoint,
                   'discussion_handoff': final, 'discussion_record': READ_ONLY_RECORD,
                   'draft_reply': REPORT_SUMMARY + '\n' + CLOSURE_QUESTION}
        result = subprocess.run([sys.executable, str(SCRIPT), 'final', '--state', '-'],
                                input=json.dumps(final_payload(payload)), capture_output=True, text=True)
        response = json.loads(result.stdout)
        self.assertFalse(response['ok'])
        self.assertIn('discussion semantic review check failed: source_meaning_preserved', response['errors'])
        self.assertTrue(any(item['field'] == 'discussion_handoff.semantic_review.checks.source_meaning_preserved'
                            for item in response['diagnostics']))

    def test_approach_diagnostic_distinguishes_object_from_choice_array(self):
        result = {'ok': False, 'errors': ['self-reviewed closure requires approach_basis for the actual solution']}
        original = copy.deepcopy(result)
        controller.add_error_diagnostics(result, state())
        detail = result.pop('diagnostics')[0]
        self.assertEqual(original, result)
        self.assertIn('单个对象', detail['hint'])
        self.assertIn('不是数组', detail['hint'])
        self.assertIn('choice_basis', detail['hint'])

        result = {'ok': False, 'errors': ['approach_basis must cite the selected approach and its source quotation']}
        original = copy.deepcopy(result)
        controller.add_error_diagnostics(result, state())
        detail = result.pop('diagnostics')[0]
        self.assertEqual(original, result)
        self.assertEqual('discussion_handoff.approach_basis.source_quote', detail['field'])
        self.assertIn('记录来源的含义', detail['hint'])

    def test_full_draft_diagnostic_points_to_the_review_attestation(self):
        result = {'ok': False, 'errors': ['discussion review must bind the complete reply']}
        original = copy.deepcopy(result)
        controller.add_error_diagnostics(result, state())
        detail = result.pop('diagnostics')[0]
        self.assertEqual(original, result)
        self.assertEqual('discussion_handoff.semantic_review.actual_reply_reviewed', detail['field'])
        self.assertIn('正文实质变化时重新复核', detail['hint'])

    def test_diagnostics_explain_wait_without_replacing_the_error(self):
        s = state(status='wait_user', wait_reason='等待回答')
        result = controller.route(s)
        controller.add_error_diagnostics(result, s)
        self.assertEqual('repair_state', result['action'])
        self.assertIn('wait_user requires reference to already presented question', result['errors'])
        self.assertEqual('wait_evidence', result['diagnostics'][0]['field'])
        self.assertIn('已经实际发出', result['diagnostics'][0]['hint'])

    def test_interruption_diagnostics_keep_original_errors_and_safe_route(self):
        frame = {'id': 'i1', 'request': '只读回答局部问题', 'source': '用户局部请求',
                 'status': 'continue', 'next_action': '只读回答问题'}
        cases = [state(phase='plan', decisions=[], interruptions=[frame]),
                 state(decisions=[], plan={'presented': True, 'presentation_id': 'm1'},
                       goals={'presented': True, 'presentation_id': 'm1'}, interruptions=[frame])]
        for s in cases:
            with self.subTest(phase=s['phase']):
                before = copy.deepcopy(s)
                expected = controller.route(s)
                p = subprocess.run([sys.executable, str(SCRIPT), 'next', '--json', json.dumps(s)],
                                   capture_output=True, text=True)
                result = json.loads(p.stdout)
                self.assertEqual(0, p.returncode)
                self.assertEqual('handle_interruption', result['action'])
                self.assertEqual(expected['original_state_errors'], result['original_state_errors'])
                self.assertNotIn('errors', result)
                self.assertTrue(result['diagnostics'])
                self.assertTrue(all(d['error_source'] == 'original_state_errors'
                                    for d in result['diagnostics']))
                fields = {d['field'] for d in result['diagnostics']}
                self.assertEqual({'phase'} if s['phase'] == 'plan' else
                                 {'plan.evidence', 'goals.evidence'}, fields)
                self.assertEqual(before, s)

    def test_invalid_checkpoint_cannot_pass_check(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'state.json'
            path.write_text('{', encoding='utf-8')
            p = subprocess.run([sys.executable, str(SCRIPT), 'check', '--state', str(path)], capture_output=True, text=True)
            self.assertNotEqual(0, p.returncode)
            self.assertFalse(json.loads(p.stdout)['ok'])

    def test_presented_plan_requires_numbered_steps(self):
        s = state(plan={'presented': True, 'evidence': '计划消息'})
        s['plan'].pop('steps')
        self.assertIn('presented plan requires numbered steps', controller.validate(s))

    def test_goal_tracking_requires_host_receipt_or_confirmed_fallback(self):
        s = state(
            phase='execution',
            decisions=[],
            plan={'presented': True, 'evidence': '计划消息'},
            goals={'presented': True, 'evidence': '目标消息'},
            gates={
                'plan': '用户确认计划',
                'goals': '用户确认目标',
                'execution': '用户授权执行',
                'subagents': '用户选择不开启',
            },
        )
        s['goal_tracking_mode'] = 'host'
        s.pop('goal_tracking_host_id', None)
        s.pop('goal_tracking_host_receipt', None)
        self.assertIn(
            'host goal tracking requires goal_tracking_host_id',
            controller.validate(s),
        )
        self.assertIn(
            'host goal tracking requires goal_tracking_host_receipt',
            controller.validate(s),
        )
        s['goal_tracking_mode'] = 'conversation'
        s.pop('goal_tracking_fallback_evidence')
        s['goals'].pop('local_goal_id', None)
        self.assertIn(
            'fallback goal tracking requires goal_tracking_fallback_evidence',
            controller.validate(s),
        )
        self.assertIn(
            'fallback goal tracking requires goals.local_goal_id',
            controller.validate(s),
        )
        s['goal_tracking_fallback_evidence'] = '实际工具能力证据'
        s['goals']['local_goal_id'] = 'local:test'
        refresh_execution(s)
        self.assertEqual([], controller.validate(s))

    def test_host_readback_at_execution_entry(self):
        terms = ['改词后保留同一字已调好的音高', '单次保存后出现模拟结果页']
        items = [dict(id='G'+str(n), kind='changed', criterion=v, source='确认消息')
                 for n, v in enumerate(terms, 1)]
        s = state(phase='execution', decisions=[], goal_tracking_mode='host',
                  goal_tracking_host_id='h1', goal_tracking_host_receipt='创建事件',
                  plan={'presented': True, 'evidence': '计划'},
                  goals={'presented': True, 'evidence': '目标', 'included': items},
                  gates={'plan':'确认','goals':'确认','execution':'授权','subagents':'未启用'})
        s.pop('execution_begun')
        s.pop('execution_receipt')
        s['plan']['steps'][0].update(status='pending', evidence=None)
        tracking_fixture(s)
        blocks = ['G1：'+terms[0], 'G2：'+terms[1]]
        row = lambda ident, text: {'host_id':ident, 'objective':text}
        for name, returned, accepted in [
                ('aggregate', [row('h1', '\n'.join(blocks))], True),
                ('list packed into one', [row('h1', '\n'.join(blocks))], False),
                ('task list', [row('h2', blocks[1]),row('h1', blocks[0])], True),
                ('legacy ID only', [], False),
                ('summary', [row('h1','实现演示并验证')], False),
                ('lost condition', [row('h1',blocks[0])], False),
                ('added condition', [row('h1','\n'.join(blocks+['G3：连续保存']))], False),
                ('wrong task', [row('h3','\n'.join(blocks))], False),
                ('duplicate task id', [row('h1',block) for block in blocks], False)]:
            with self.subTest(name=name):
                s['goal_tracking_host_kind'] = 'task_list' if name in ('task list', 'duplicate task id', 'list packed into one') else 'aggregate'
                s['goal_tracking_host_readback'] = returned
                conflicts = [name] if name in ('summary', 'lost condition', 'added condition') else []
                mapping = {'h1':['G1'], 'h2':['G2']} if name == 'task list' else {'h1':['G1','G2']}
                s['host_review'] = dict(result='equivalent' if not conflicts else 'conflict',
                                        differences=name, conflicts=conflicts, mapping=mapping)
                result = controller.begin_execution(s, before_execution_confirmation(s))
                self.assertEqual(accepted, result['ok'], result)
                if not accepted:
                    self.assertTrue(any('readback' in e for e in result['errors']))

    def test_completed_business_can_keep_recorded_superseded_host_text(self):
        s = state(phase='execution', status='complete', decisions=[],
                  plan={'presented': True, 'evidence': '计划'},
                  goals={'presented': True, 'evidence': '新目标'},
                  goal_tracking_mode='host', goal_tracking_host_id='h1',
                  goal_tracking_host_receipt='原创建回执', goal_tracking_host_kind='aggregate', host_goal_sync='stale',
                  superseded_goals=[dict(host_id='h1', objective='旧正文',
                                         source='用户变更', superseded_by='新目标')],
                  gates={'plan':'确认','goals':'确认','execution':'授权','subagents':'未启用'},
                  completion_evidence='新目标验证完成')
        self.assertEqual([], controller.validate(s))
        s['status'] = 'continue'
        self.assertTrue(any('readback' in e for e in controller.validate(s)))
        s['status'] = 'complete'
        s['superseded_goals'][0]['host_id'] = 'different'
        self.assertTrue(any('readback' in e for e in controller.validate(s)))

    def test_superseded_readback_only_exempts_affected_host_tasks_in_review(self):
        items = [dict(id=k, kind='changed', criterion=k+'结果', source='新范围') for k in ('G1','G2')]
        s = state(phase='review', execution_occurred=True, read_only=True, decisions=[],
                  plan={'presented': True, 'evidence': '计划'},
                  goals={'presented': True, 'evidence': '新目标', 'included': items},
                  goal_tracking_mode='host', goal_tracking_host_kind='task_list',
                  goal_tracking_host_id='h1', goal_tracking_host_receipt='原查询回执',
                  host_goal_sync='stale', gates={'plan':'确认','goals':'确认','execution':'授权','subagents':'未启用'})
        for old, other, old_key, current_key in [('h1','h2','G1','G2'), ('h2','h1','G2','G1')]:
            s['superseded_goals'] = [dict(host_id=old, objective='旧目标', source='用户变更',
                                          superseded_by='新目标', replacement_goal_ids=[old_key])]
            s['goal_tracking_host_readback'] = [dict(host_id=old, objective='旧目标'),
                dict(host_id=other, objective=current_key+'：'+current_key+'结果')]
            s['host_review'] = dict(result='equivalent', differences='保留替代关系', conflicts=[],
                                    mapping={old:[old_key], other:[current_key]})
            refresh_execution(s)
            s['superseded_goals'].append(dict(host_id=other, objective='已被更新的旧文本', source='用户变更',
                                               superseded_by='新目标', replacement_goal_ids=[current_key]))
            self.assertEqual([], controller.validate(s))
            s['goal_tracking_host_readback'][1]['objective'] = '其他条目正文不符'
            s['host_review']['conflicts'] = ['第二项与实物不符']
            self.assertTrue(any('readback' in e for e in controller.validate(s)))

            s['goal_tracking_host_readback'][1]['objective'] = current_key + ': ' + current_key + '结果'
            s['host_review'] = dict(result='equivalent', differences='仅分隔符变化', conflicts=[],
                                    mapping={old:[old_key], other:[current_key]})
            self.assertEqual([], controller.validate(s))
            s['host_review']['mapping'][old] = [current_key]
            self.assertTrue(controller.validate(s))
            s.pop('host_review')

    def test_scope_change_after_real_begin_allows_only_readonly_acceptance(self):
        s = state(phase='execution', decisions=[], plan={'presented': True,'evidence':'计划'},
                  goals={'presented':True,'evidence':'原目标'}, goal_tracking_mode='host',
                  goal_tracking_host_kind='aggregate', goal_tracking_host_id='h',
                  goal_tracking_host_receipt='原回执',
                  host_review=dict(result='equivalent', differences='无', conflicts=[], mapping={'h':['G1']}),
                  goal_tracking_host_readback=[dict(host_id='h',objective='G1：测试约定的目标')],
                  gates={'plan':'确认','goals':'原确认','execution':'授权','subagents':'未启用'})
        s.pop('execution_begun')
        s.pop('execution_receipt')
        s['plan']['steps'][0].update(status='pending', evidence=None)
        tracking_fixture(s)
        receipt = controller.begin_execution(s, before_execution_confirmation(s))['execution_receipt']
        s['execution_receipt'], s['execution_begun'] = receipt, True
        s['plan']['steps'][0].update(status='done', evidence='已交付')
        tracking_fixture(s)
        previous = copy.deepcopy(s)
        s.update(phase='review', execution_occurred=True, read_only=True,
                 prior_execution_authorization=controller.execution_authorization_payload(previous),
                 host_goal_sync='stale',
                 superseded_goals=[dict(host_id='h',objective='G1：测试约定的目标',source='用户澄清',superseded_by='当前口径')],
                 impact_review={'reason':'用户收窄，保留未变授权','retained':['plan','execution','subagents']})
        s['goals']['included'][0].update(criterion='已确认的新口径', meaning_revision='用户收窄')
        s['goal_scope_baseline']['included'] = copy.deepcopy(s['goals']['included'])
        s['gates']['goals'] = '用户新确认'
        s['gates']['execution'] = '用户仅要求按新口径验收现有产物'
        tracking_fixture(s)
        self.assertEqual([], controller.validate_transition(previous, s))
        self.assertNotEqual('repair_state', controller.route(s)['action'])
        for op_status, action in [('running','check_operation'), ('unknown','check_operation'),
                                  ('failed','handle_operation_failure')]:
            s['operations'] = [dict(id='op', reference='原验证作业', status=op_status,
                                    side_effect=False, blocks_next=True, evidence='现场回执')]
            self.assertEqual(action, controller.route(s)['action'])
        s.pop('operations')
        s.update(local_only=True, local_only_source='用户仅要求只读核对', local_only_read_only=True)
        self.assertEqual('continue_local', controller.route(s)['action'])
        s['local_done'] = True
        self.assertEqual('local_complete', controller.route(s)['action'])
        s.update(local_done=False, local_only_read_only=False, next_action='写入修复文件')
        self.assertEqual('repair_state', controller.route(s)['action'])

    def test_begin_execution_blocks_without_receipt_and_returns_one(self):
        s = state(
            phase='execution',
            decisions=[],
            plan={'presented': True, 'evidence': '计划消息'},
            goals={'presented': True, 'evidence': '目标消息'},
            gates={
                'plan': '用户确认计划',
                'goals': '用户确认目标',
                'execution': '用户授权执行',
                'subagents': '用户选择不开启',
            },
        )
        s['plan']['steps'] = [{'id': 'S1', 'action': '第一步', 'status': 'pending'}]
        tracking_fixture(s)
        s['execution_scope']['allowed_actions'] = ['第一步']
        s.pop('execution_begun')
        s.pop('execution_receipt')
        self.assertEqual('begin_execution', controller.route(s)['action'])
        previous = before_execution_confirmation(s)
        self.assertFalse(controller.begin_execution(
            dict(s, authorization_evidence={}), previous)['ok'])
        evidence = s['authorization_evidence']['execution']
        evidence.update(answer='开始，但等我通知后才能动手。', decision='wait')
        self.assertFalse(controller.begin_execution(s, previous)['ok'])
        evidence.update(answer='照刚才定的版本，现在动手吧。', decision='start')
        result = controller.begin_execution(s, previous)
        self.assertTrue(result['ok'])
        self.assertTrue(result['execution_receipt'])
        self.assertEqual(['S1'], result['step_ids'])

    def test_first_begin_rejects_early_confirmation_and_undelivered_content(self):
        current = state(
            phase='execution', decisions=[],
            plan={'presented': True, 'evidence': '已发送的编号计划'},
            goals={'presented': True, 'evidence': '已发送的验收目标'},
            gates={'plan': '计划确认', 'goals': '目标确认',
                   'execution': '用户同意执行', 'subagents': '用户选择不开启'},
        )
        current['plan']['steps'][0].update(status='pending', evidence=None)
        tracking_fixture(current)
        current.update(execution_begun=False, execution_receipt=None)
        shown = before_execution_confirmation(current)
        for previous, error in (
            (None, 'previous state required for execution begin'),
            (current, 'first begin requires a previous state with plan and goals already presented'),
            ({**shown, 'goals': {'presented': False}},
             'first begin requires a previous state with plan and goals already presented'),
            ({**shown, 'gates': current['gates']},
             'begin requires a new user execution confirmation after presentation'),
            ({**shown, 'plan_request_source': current['gates']['execution']},
             'begin requires a new user execution confirmation after presentation'),
            ({**shown, 'discussion_closure_source': current['gates']['execution']},
             'begin requires a new user execution confirmation after presentation'),
        ):
            with self.subTest(error=error):
                result = controller.begin_execution(current, previous)
                self.assertIn(error, result['errors'])
                self.assertNotIn('execution_receipt', result)
        changed = copy.deepcopy(shown)
        changed['plan']['steps'][0].update(action='展示过的不同步骤', meaning_revision='用户修改要求')
        result = controller.begin_execution(current, changed)
        self.assertIn('first begin requires the same plan and goals as previously presented', result['errors'])
        still_limited = dict(current, scope_limited=True, scope_limited_source='用户说只看计划')
        denied = controller.begin_execution(still_limited, shown)
        self.assertIn('begin is blocked by the current scope limit', denied['errors'])
        readonly = controller.begin_execution(dict(current, read_only=True), shown)
        self.assertFalse(readonly['ok'], readonly)
        self.assertNotIn('execution_receipt', readonly)
        self.assertTrue(controller.begin_execution(dict(current, read_only=False), shown)['ok'])
        for key in ('gates', 'status', 'decisions', 'next_action', 'coverage_checked'):
            incomplete = copy.deepcopy(shown)
            incomplete.pop(key)
            denied = controller.begin_execution(current, incomplete)
            self.assertFalse(denied['ok'], key)
            self.assertNotIn('execution_receipt', denied)
        presented_as_confirmation = copy.deepcopy(current)
        presented_as_confirmation['gates']['execution'] = shown['plan']['presentation_id']
        denied = controller.begin_execution(presented_as_confirmation, shown)
        self.assertIn('begin requires a new user execution confirmation after presentation', denied['errors'])
        confirmed = controller.begin_execution(current, shown)
        self.assertTrue(confirmed['ok'], confirmed)
        begun = dict(current, execution_begun=True, execution_receipt=confirmed['execution_receipt'])
        self.assertIn('starting execution requires the matching state used for begin',
                      controller.validate_transition(shown, begun))
        self.assertEqual([], controller.validate_transition(current, begun))

    def test_execution_steps_must_run_in_order(self):
        s = state(
            phase='execution',
            decisions=[],
            plan={'presented': True, 'evidence': '计划消息'},
            goals={'presented': True, 'evidence': '目标消息'},
            gates={
                'plan': '用户确认计划',
                'goals': '用户确认目标',
                'execution': '用户授权执行',
                'subagents': '用户选择不开启',
            },
        )
        s['plan']['steps'] = [
            {'id': 'S1', 'action': '第一步', 'status': 'in_progress'},
            {'id': 'S2', 'action': '第二步', 'status': 'pending'},
        ]
        s['execution_scope']['allowed_actions'] = ['第一步', '第二步']
        refresh_execution(s)
        self.assertEqual('continue_step', controller.route(s)['action'])
        self.assertEqual('S1', controller.route(s)['step_id'])
        s['plan']['steps'] = [
            {'id': 'S1', 'action': '第一步', 'status': 'pending'},
            {'id': 'S2', 'action': '第二步', 'status': 'done', 'evidence': '错误地提前完成'},
        ]
        refresh_execution(s)
        self.assertIn(
            'plan.steps[1] cannot be done after an unfinished step',
            controller.validate(s),
        )

    def test_begin_execution_requires_analysis_discussion_and_scope(self):
        s = state(
            phase='execution',
            decisions=[],
            plan={'presented': True, 'evidence': '计划消息'},
            goals={'presented': True, 'evidence': '目标消息'},
            gates={
                'plan': '用户确认计划',
                'goals': '用户确认目标',
                'execution': '用户授权执行',
                'subagents': '用户选择不开启',
            },
        )
        s.pop('execution_begun')
        s.pop('execution_receipt')
        s['analysis_complete'] = False
        s.pop('execution_scope')
        errors = controller.validate(s)
        self.assertIn('analysis_complete must be true before execution', errors)
        self.assertIn('execution_scope required before execution', errors)

    def test_completed_step_requires_prior_in_progress_transition(self):
        old = state(
            phase='execution',
            decisions=[],
            plan={'presented': True, 'evidence': '计划消息'},
            goals={'presented': True, 'evidence': '目标消息'},
            gates={
                'plan': '用户确认计划',
                'goals': '用户确认目标',
                'execution': '用户授权执行',
                'subagents': '用户选择不开启',
            },
        )
        old['plan']['steps'] = [{'id': 'S1', 'action': '第一步', 'status': 'pending'}]
        refresh_execution(old)
        jumped = copy.deepcopy(old)
        jumped['plan']['steps'][0].update(status='done', evidence='声称完成')
        self.assertIn(
            'plan step can become done only from in_progress',
            controller.validate_transition(old, jumped),
        )
        old['plan']['steps'][0]['status'] = 'in_progress'
        completed = copy.deepcopy(old)
        completed['plan']['steps'][0].update(status='done', evidence='实际完成证据')
        self.assertEqual([], controller.validate_transition(old, completed))

    def test_completion_requires_execution_begin_receipt(self):
        s = state(
            phase='execution',
            status='complete',
            decisions=[],
            plan={'presented': True, 'evidence': '计划消息'},
            goals={'presented': True, 'evidence': '目标消息'},
            gates={
                'plan': '用户确认计划',
                'goals': '用户确认目标',
                'execution': '用户授权执行',
                'subagents': '用户选择不开启',
            },
            completion_evidence='结果已交付',
        )
        s['execution_begun'] = False
        s.pop('execution_receipt', None)
        errors = controller.validate(s)
        self.assertIn('execution_begun must be true before completion', errors)
        self.assertIn('completion requires execution_receipt', errors)

    def test_begin_cli_returns_a_receipt(self):
        s = state(
            phase='execution',
            decisions=[],
            plan={'presented': True, 'evidence': '计划消息'},
            goals={'presented': True, 'evidence': '目标消息'},
            gates={
                'plan': '用户确认计划',
                'goals': '用户确认目标',
                'execution': '用户授权执行',
                'subagents': '用户选择不开启',
            },
        )
        s['plan']['steps'] = [{'id': 'S1', 'action': '第一步', 'status': 'pending'}]
        tracking_fixture(s)
        s['execution_scope']['allowed_actions'] = ['第一步']
        s.pop('execution_begun')
        s.pop('execution_receipt')
        p = subprocess.run(
            [sys.executable, '-B', str(SCRIPT), 'begin', '--json',
            json.dumps({'previous': before_execution_confirmation(s), 'state': s})],
            capture_output=True, text=True,
        )
        self.assertEqual(0, p.returncode, p.stdout)
        result = json.loads(p.stdout)
        self.assertTrue(result['ok'])
        self.assertEqual(result['execution_receipt']['plan']['steps'][0]['id'], 'S1')

    def test_execution_receipt_must_match_current_authorization(self):
        s = state(
            phase='execution',
            decisions=[],
            plan={'presented': True, 'evidence': '计划消息'},
            goals={'presented': True, 'evidence': '目标消息'},
            gates={
                'plan': '用户确认计划',
                'goals': '用户确认目标',
                'execution': '用户授权执行',
                'subagents': '用户选择不开启',
            },
        )
        s['execution_receipt'] = {'task_id': 'other'}
        self.assertIn(
            'execution_receipt does not match current authorization',
            controller.validate(s),
        )

    def test_begin_rejects_active_operation_and_requires_previous(self):
        s = state(
            phase='execution',
            decisions=[],
            plan={'presented': True, 'evidence': '计划消息'},
            goals={'presented': True, 'evidence': '目标消息'},
            gates={
                'plan': '用户确认计划',
                'goals': '用户确认目标',
                'execution': '用户授权执行',
                'subagents': '用户选择不开启',
            },
            operations=[{
                'id': 'op1', 'reference': '运行中作业', 'status': 'running',
                'side_effect': True, 'blocks_next': True,
            }],
        )
        s['plan']['steps'] = [{'id': 'S1', 'action': '第一步', 'status': 'pending'}]
        s.pop('execution_begun')
        s.pop('execution_receipt')
        result = controller.begin_execution(s, before_execution_confirmation(s))
        self.assertFalse(result['ok'])
        self.assertIn('begin blocked by next action: check_operation', result['errors'])

    def test_plan_rejects_later_in_progress_and_reordering(self):
        s = state(
            phase='execution',
            decisions=[],
            plan={'presented': True, 'evidence': '计划消息'},
            goals={'presented': True, 'evidence': '目标消息'},
            gates={
                'plan': '用户确认计划',
                'goals': '用户确认目标',
                'execution': '用户授权执行',
                'subagents': '用户选择不开启',
            },
        )
        s['plan']['steps'] = [
            {'id': 'S1', 'action': '第一步', 'status': 'pending'},
            {'id': 'S2', 'action': '第二步', 'status': 'in_progress'},
        ]
        refresh_execution(s)
        self.assertIn(
            'plan.steps[1] cannot start or block after an earlier unfinished step',
            controller.validate(s),
        )
        previous = copy.deepcopy(s)
        previous['plan']['steps'] = [
            {'id': 'S1', 'action': '第一步', 'status': 'pending'},
            {'id': 'S2', 'action': '第二步', 'status': 'pending'},
        ]
        current = copy.deepcopy(previous)
        current['plan']['steps'] = list(reversed(current['plan']['steps']))
        self.assertIn('plan step order cannot change', controller.validate_transition(previous, current))

    def test_user_requested_completion_requires_unfinished_step_records(self):
        s = state(
            phase='execution',
            status='complete',
            decisions=[],
            plan={'presented': True, 'evidence': '计划消息'},
            goals={'presented': True, 'evidence': '目标消息'},
            gates={
                'plan': '用户确认计划',
                'goals': '用户确认目标',
                'execution': '用户授权执行',
                'subagents': '用户选择不开启',
            },
            completion_basis='user_requested',
            completion_request_source='用户明确要求结束',
            completion_evidence='已报告未完成步骤',
        )
        s['plan']['steps'] = [{'id': 'S1', 'action': '第一步', 'status': 'pending'}]
        s['unverified_goals'] = []
        s['completion_report'] = {'verified_goal_ids': [], 'unverified_goal_ids': []}
        refresh_execution(s)
        s.pop('unverified_plan_steps', None)
        self.assertIn(
            'user requested completion requires unverified_plan_steps',
            controller.validate(s),
        )
        s['unverified_plan_steps'] = [{
            'id': 'S1', 'action': '错误动作', 'reason': '未完成',
            'impact': '无法确认',
        }]
        self.assertIn(
            'unverified_plan_steps[0] action must match the unfinished plan step',
            controller.validate(s),
        )

    def test_begun_execution_cannot_be_reset_without_source(self):
        previous = state(
            phase='execution',
            decisions=[],
            plan={'presented': True, 'evidence': '计划消息'},
            goals={'presented': True, 'evidence': '目标消息'},
            gates={
                'plan': '用户确认计划',
                'goals': '用户确认目标',
                'execution': '用户授权执行',
                'subagents': '用户选择不开启',
            },
        )
        current = copy.deepcopy(previous)
        current['execution_begun'] = False
        self.assertIn(
            'stopping begun execution requires execution_reset_source',
            controller.validate_transition(previous, current),
        )

    def test_scope_change_requires_new_source_and_begin(self):
        previous = state(
            phase='execution',
            decisions=[],
            plan={'presented': True, 'evidence': '计划消息'},
            goals={'presented': True, 'evidence': '目标消息'},
            gates={
                'plan': '用户确认计划',
                'goals': '用户确认目标',
                'execution': '用户授权执行',
                'subagents': '用户选择不开启',
            },
        )
        current = copy.deepcopy(previous)
        current['execution_scope']['allowed_paths'] = ['other']
        errors = controller.validate_transition(previous, current)
        self.assertIn('changed execution_scope requires a new source', errors)
        self.assertIn('changed execution_scope requires a new execution_receipt', errors)
        self.assertIn('changed execution_scope requires stopping and a new begin', errors)

    def test_blocked_business_action_is_not_released_by_fake_scope(self):
        s = state(
            phase='planning',
            status='blocked',
            wait_reason='等待用户决定',
            independent_action='修改业务文件',
            execution_begun=True,
            execution_scope={'allowed_paths': ['lib'], 'allowed_actions': ['修改业务文件'], 'source': '伪造'},
        )
        self.assertEqual('blocked', controller.route(s)['action'])

    def test_read_only_business_action_is_not_released_by_declaration(self):
        s = state(
            phase='planning',
            status='blocked',
            wait_reason='等待用户决定',
            independent_action='修改业务文件',
            independent_action_read_only=True, independent_action_reviewed=False,
            read_only_scope={'allowed_actions': ['查看资料'], 'source': '用户只读要求'},
        )
        self.assertEqual('repair_state', controller.route(s)['action'])

    def test_execution_actions_must_cover_plan_steps(self):
        s = state(
            phase='execution',
            decisions=[],
            plan={'presented': True, 'evidence': '计划消息'},
            goals={'presented': True, 'evidence': '目标消息'},
            gates={
                'plan': '用户确认计划',
                'goals': '用户确认目标',
                'execution': '用户授权执行',
                'subagents': '用户选择不开启',
            },
        )
        s['plan']['steps'] = [{'id': 'S1', 'action': '修改业务文件', 'status': 'pending'}]
        s['execution_scope'].update(allowed_actions=['查看资料'], actions_reviewed=False)
        refresh_execution(s)
        self.assertIn(
            'review legacy allowed_actions against the authorized steps and record actions_reviewed',
            controller.validate(s),
        )

    def test_local_only_cannot_bypass_completed_steps(self):
        s = state(
            phase='execution',
            decisions=[],
            plan={'presented': True, 'evidence': '计划消息'},
            goals={'presented': True, 'evidence': '目标消息'},
            gates={
                'plan': '用户确认计划',
                'goals': '用户确认目标',
                'execution': '用户授权执行',
                'subagents': '用户选择不开启',
            },
            local_only=True,
            local_done=False,
            next_action='继续写业务文件',
        )
        self.assertEqual('steps_complete', controller.route(s)['action'])

    def test_analysis_phase_cannot_return_business_action(self):
        s = state(phase='analysis', decisions=[], plan_requested=False,
                  plan={'presented': False}, next_action='修改业务文件')
        result = controller.route(s)
        self.assertEqual('continue_analysis', result['action'])
        self.assertNotEqual('修改业务文件', result.get('next_action'))

    def test_local_done_cannot_bypass_pending_steps(self):
        s = state(
            phase='execution',
            decisions=[],
            plan={'presented': True, 'evidence': '计划消息'},
            goals={'presented': True, 'evidence': '目标消息'},
            gates={
                'plan': '用户确认计划',
                'goals': '用户确认目标',
                'execution': '用户授权执行',
                'subagents': '用户选择不开启',
            },
            local_only=True,
            local_done=True,
            next_action='继续写业务文件',
        )
        s['plan']['steps'] = [{'id': 'S1', 'action': '继续写业务文件', 'status': 'pending'}]
        s['execution_scope']['allowed_actions'] = ['继续写业务文件']
        refresh_execution(s)
        self.assertIn('local_done cannot bypass unfinished plan steps', controller.validate(s))


class RecoveryAndToolWaitTests(unittest.TestCase):
    def cli(self, mode, payload, *options):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), mode, '--state', '-', *options],
            input=json.dumps(final_payload(payload)), text=True, capture_output=True,
        )
        return result.returncode, json.loads(result.stdout)

    def execution(self):
        s = state(
            phase='execution', decisions=[],
            plan={'presented': True, 'evidence': '原计划展示'},
            goals={'presented': True, 'evidence': '原目标展示'},
            gates={'plan': '用户确认计划', 'goals': '用户确认目标',
                   'execution': '用户授权执行', 'subagents': '用户选择不开启'},
        )
        s['plan']['steps'] = [
            {'id': 'S1', 'action': '第一步', 'status': 'done', 'evidence': '第一步现场回执'},
            {'id': 'S2', 'action': '第二步', 'status': 'pending'},
        ]
        s['execution_scope']['allowed_actions'] = ['第一步', '第二步']
        return refresh_execution(s)

    def test_restore_original_begin_keeps_progress_without_granting_a_new_start(self):
        original = self.execution()
        old = dict(original, execution_receipt='旧版回执', status='paused', wait_reason='用户暂停')
        proof = dict(task_id=old['task_id'], begin_source='原开工事件', grant_and_progress_verified=True)
        code, result = self.cli('recover-receipt', dict(state=old, recovery=proof))
        self.assertEqual(0, code, result)
        self.assertEqual(result['state'], dict(original, status='paused', wait_reason='用户暂停'))
        for invalid in ({}, dict(proof, task_id='other'), dict(proof, grant_and_progress_verified=False)):
            self.assertFalse(controller.recover_receipt(old, invalid)['ok'])
        self.assertFalse(controller.recover_receipt(dict(old, authorization_evidence={}), proof)['ok'])
        self.assertFalse(controller.recover_receipt(original, proof)['ok'])

    def test_restricted_local_check_does_not_offer_a_business_step(self):
        active = dict(self.execution(), local_only=True, local_only_source='只核对已交证据',
                      read_only=True, next_action='推进原步骤')
        self.assertEqual('repair_state', controller.route(active)['action'])
        active['local_only_read_only'] = True
        result = controller.route(active)
        self.assertEqual('continue_local', result['action'])
        self.assertNotEqual(active['next_action'], result['next_action'])
        self.assertEqual('repair_state', controller.route(dict(active, local_only_source=''))['action'])

    def test_limits_block_receipt_reuse_and_malformed_flags(self):
        for step_status, expected in [('pending', 'start_step'), ('in_progress', 'continue_step')]:
            active = self.execution()
            active['plan']['steps'][0]['status'] = step_status
            tracking_fixture(active)
            for key in ('read_only', 'scope_limited', 'local_only_read_only'):
                with self.subTest(step=step_status, key=key):
                    self.assertEqual(expected, controller.route(dict(active, **{key: False}))['action'])
                    self.assertEqual('repair_state', controller.route(dict(active, **{key: True}))['action'])
                    for invalid in (1, 0, 'true', 'false', None):
                        bad = dict(active, **{key: invalid})
                        self.assertIn(key + ' must be boolean', controller.validate(bad))
                        self.assertFalse(controller.independent_action_allowed(dict(
                            bad, status='blocked', independent_action='第一步',
                            independent_step_id='S1', independent_action_reviewed=True)))

    def test_blocked_execution_can_only_offer_the_current_ready_step(self):
        previous = self.execution()
        previous['plan']['steps'][0] = {'id': 'S1', 'action': '第一步', 'status': 'in_progress'}
        tracking_fixture(previous)
        blocked = dict(previous, status='blocked', wait_reason='另一个外部事项受阻',
                       independent_action='第二步', independent_step_id='S2', independent_action_reviewed=True)
        code, result = self.cli('next', {'previous': previous, 'state': blocked})
        self.assertEqual(0, code, result)
        self.assertEqual('blocked', result['action'])

        blocked.update(independent_action='第一步', independent_step_id='S1')
        code, result = self.cli('next', {'previous': previous, 'state': blocked})
        self.assertEqual(0, code, result)
        self.assertEqual('continue_local', result['action'])
        self.assertEqual('第一步', result['next_action'])

        for flag in ('read_only', 'scope_limited'):
            limited = dict(blocked, **{flag: True})
            code, result = self.cli('next', {'previous': previous, 'state': limited})
            self.assertEqual(0, code, result)
            self.assertEqual('blocked', result['action'])
            limited.update(independent_action='查询进度', independent_action_read_only=True,
                           read_only_scope={'source': '允许查进度', 'allowed_actions': ['查询进度']})
            code, result = self.cli('next', {'previous': previous, 'state': limited})
            self.assertEqual(0, code, result)
            self.assertEqual('continue_local', result['action'])

        blocked['operations'] = [dict(id='op1', reference='原写入作业', status='unknown',
                                      side_effect=True, blocks_next=True)]
        code, result = self.cli('next', {'previous': previous, 'state': blocked})
        self.assertEqual(0, code, result)
        self.assertEqual('blocked', result['action'])

    def renewal(self, previous):
        current = copy.deepcopy(previous)
        current.update(
            execution_begun=False, execution_reset_source='用户确认改用对话编号跟踪',
            goal_tracking_mode='conversation', plan_tracking_mode='conversation', goal_tracking_source='原摘要中的编号',
            goal_tracking_confirmation_source='用户确认改用对话编号跟踪',
        )
        current.pop('execution_receipt')
        tracking_fixture(current)
        return current

    def test_incremental_operation_result_reuses_saved_previous_file(self):
        old = self.waiting(operations=[dict(id='op1', reference='原查询作业', status='running',
                                           side_effect=False, blocks_next=True)])
        current = copy.deepcopy(old)
        current['operations'][0].update(status='succeeded', evidence='原作业回执')
        current.update(status='continue', next_action='按原结果继续讨论')
        current.pop('wait_reason')
        changes = [
            {'path': ['operations', 0, 'status'], 'value': 'succeeded'},
            {'path': ['operations', 0, 'evidence'], 'value': '原作业回执'},
            {'path': ['status'], 'value': 'continue'},
            {'path': ['next_action'], 'value': '按原结果继续讨论'},
            {'path': ['wait_reason'], 'remove': True},
        ]
        original = json.dumps(old)
        with tempfile.TemporaryDirectory() as directory:
            saved = Path(directory) / 'verified state.json'
            saved.write_text(original, encoding='utf-8')
            actual = self.cli('next', {'changes': changes}, '--previous-state', str(saved), '--emit-state')
            self.assertEqual(original, saved.read_text(encoding='utf-8'))
        self.assertEqual(self.cli('next', {'previous': old, 'state': current}, '--emit-state'), actual)
        self.assertEqual(0, actual[0], actual)
        self.assertEqual('request_plan_transition', actual[1]['action'])
        self.assertEqual(current, actual[1]['state'])

    def test_operation_result_can_update_at_the_same_evidence_source(self):
        old = self.waiting(operations=[
            dict(id='observation', reference='原操作标识', status='running', side_effect=False,
                 blocks_next=True, evidence='持续更新的观测记录', evidence_revision='状态版本 17'),
        ])
        for status, action in (('succeeded', 'request_plan_transition'), ('failed', 'handle_operation_failure')):
            with self.subTest(status=status):
                current = copy.deepcopy(old)
                current.update(status='continue', next_action='处理已返回的结果')
                changes = [
                    {'path': ['status'], 'value': 'continue'},
                    {'path': ['next_action'], 'value': '处理已返回的结果'},
                    {'path': ['operations', 0, 'status'], 'value': status},
                ]
                operation = current['operations'][0]
                operation['status'] = status
                for revision in ('状态版本 17 ', '状态版本  17', '状态版本17', '    ', 42):
                    code, rejected = self.cli('next', {'previous': old, 'changes': changes + [
                        {'path': ['operations', 0, 'evidence_revision'], 'value': revision},
                    ]})
                    self.assertEqual(1, code, rejected)
                operation['evidence_revision'] = '结果版本'
                added = {'path': ['operations', 0, 'evidence_revision'], 'value': '结果版本'}
                actual = self.cli('next', {'previous': old, 'changes': changes + [added]})
                self.assertEqual(self.cli('next', {'previous': old, 'state': current}), actual)
                self.assertEqual(0, actual[0], actual)
                self.assertEqual(action, actual[1]['action'])

    def test_new_evidence_can_release_a_read_only_dependency_on_the_next_action(self):
        discussion = state(plan_requested=False)
        verification = self.execution()
        verification.update(phase='verification', execution_occurred=True)
        verification['plan']['steps'][1].update(status='done', evidence='第二步已核实')
        tracking_fixture(verification)
        for old, action in ((discussion, 'resolve_pending'), (verification, 'continue_current_phase')):
            with self.subTest(phase=old['phase']):
                old['operations'] = [
                    dict(id='source', reference='原只读操作', status='running', side_effect=False,
                         blocks_next=True, blocks_completion=True, evidence='依赖核对记录',
                         evidence_revision='依赖尚未确认', next_dependency_evidence='既有观测 14'),
                ]
                self.assertEqual('check_operation', controller.route(old)['action'])
                released = {'path': ['operations', 0, 'blocks_next'], 'value': False}
                progress = {'path': ['operations', 0, 'evidence_revision'], 'value': '操作仍在运行的新观测'}
                dependency = {'path': ['operations', 0, 'next_dependency_evidence'], 'value': '输入已齐备，下一动作无需依赖原结果'}
                side_effect = {'path': ['operations', 0, 'side_effect'], 'value': True}
                repeated = dict(dependency, value='既有观测  14')
                compacted = dict(dependency, value='既有观测14')
                for changes in ([released], [released, progress], [released, repeated],
                                [released, compacted], [released, dependency, side_effect]):
                    code, blocked = self.cli('next', {'previous': old, 'changes': changes})
                    self.assertEqual(1, code, blocked)
                    self.assertIn('unresolved operation cannot stop blocking next: source', blocked['errors'])
                current = copy.deepcopy(old)
                current['operations'][0].update(blocks_next=False, next_dependency_evidence=dependency['value'])
                actual = self.cli('next', {'previous': old, 'changes': [released, dependency]}, '--emit-state')
                self.assertEqual(self.cli('next', {'previous': old, 'state': current}, '--emit-state'), actual)
                self.assertEqual(0, actual[0], actual)
                self.assertEqual(action, actual[1]['action'])
                self.assertTrue(actual[1]['state']['operations'][0]['blocks_completion'])

    def test_incremental_begin_renews_receipt_without_resubmitting_completed_step(self):
        old = self.execution()
        current = self.renewal(old)
        changes = [
            {'path': [key], 'value': value}
            for key, value in current.items() if value != old.get(key)
        ] + [{'path': ['execution_receipt'], 'remove': True}]
        current['plan']['steps'][1].update(action='修订后的第二步', meaning_revision='用户修改要求')
        current['tracking_receipt']['readback'] = controller.tracking_snapshot(current)
        current['tracking_receipt']['message'] = controller.tracking_list(current['tracking_receipt']['readback'])
        current['plan']['evidence'] = '修订计划已展示'
        current['execution_scope'].update(allowed_actions=['第一步', '修订后的第二步'], source='用户授权修订范围')
        current['gates'].update(plan='用户确认修订计划', execution='用户授权修订范围')
        authorization_fixture(current)
        current.update(plan_revision_source='用户确认只调整第二步',
                       impact_review={'reason': '只改第二步做法，目标及子代理设置不变',
                                      'retained': ['goals', 'subagents']})
        changes += [
            {'path': ['plan', 'steps', 1, 'meaning_revision'], 'value': '用户修改要求'},
            {'path': ['plan', 'steps', 1, 'action'], 'value': '修订后的第二步'},
            {'path': ['plan', 'evidence'], 'value': current['plan']['evidence']},
            {'path': ['execution_scope'], 'value': current['execution_scope']},
            {'path': ['gates'], 'value': current['gates']},
            {'path': ['authorization_evidence'], 'value': current['authorization_evidence']},
            {'path': ['plan_revision_source'], 'value': current['plan_revision_source']},
            {'path': ['impact_review'], 'value': current['impact_review']},
        ]
        payload = {'previous': old, 'changes': changes}
        actual = self.cli('begin', payload, '--emit-state')
        self.assertEqual(self.cli('begin', {'previous': old, 'state': current}, '--emit-state'), actual)
        self.assertEqual(0, actual[0], actual)
        self.assertEqual(old['plan']['steps'][0], actual[1]['state']['plan']['steps'][0])
        resumed = dict(actual[1]['state'], execution_begun=True,
                       execution_receipt=actual[1]['execution_receipt'])
        self.assertEqual([], controller.validate(resumed))
        self.assertEqual('S2', controller.route(resumed)['step_id'])
        # A confirmed edit still needs its new sources, even if the old gates are inherited.
        payload['changes'] = [c for c in changes if c['path'] != ['plan_revision_source']]
        denied = self.cli('begin', payload, '--emit-state')
        self.assertEqual(1, denied[0], denied)
        self.assertNotIn('state', denied[1])
        self.assertNotIn('execution_receipt', denied[1])

    def test_incremental_next_cannot_inherit_receipt_for_changed_scope(self):
        old = self.execution()
        changes = [{'path': ['execution_scope', 'allowed_paths'], 'value': ['other']}]
        current = copy.deepcopy(old)
        current['execution_scope']['allowed_paths'] = ['other']
        actual = self.cli('next', {'previous': old, 'changes': changes}, '--emit-state')
        self.assertEqual(self.cli('next', {'previous': old, 'state': current}, '--emit-state'), actual)
        self.assertEqual(1, actual[0], actual)
        self.assertNotIn('state', actual[1])
        self.assertNotIn('execution_receipt', actual[1])

    def test_incremental_input_rejects_invalid_snapshot_and_paths(self):
        old = self.execution()
        for extra in (
            {'previous': dict(old, execution_receipt='invalid'), 'changes': []},
            {'previous': old, 'state': old, 'changes': []},
            {'previous': old, 'changes': [{'path': ['plan', 'steps', True], 'value': {}}]},
            {'previous': old, 'changes': [{'path': ['plan', 'steps', -1], 'value': {}}]},
            {'previous': old, 'changes': [{'path': ['task_id'], 'value': 'another-task'}]},
        ):
            with self.subTest(extra=extra):
                code, result = self.cli('check', extra, '--emit-state')
                self.assertEqual(1, code, result)
                self.assertTrue(result['errors'])
                self.assertNotIn('state', result)

    def test_incremental_final_validates_handoff_as_in_full_input(self):
        old = self.waiting()
        current = dict(old, next_action='核实原查询')
        metadata = {'discussion_record': READ_ONLY_RECORD, 'draft_reply': '查询仍在运行，保留原作业等待结果。',
                    'discussion_handoff': handoff('tool_wait')}
        metadata = final_payload(metadata)
        payload = {'previous': old, 'changes': [{'path': ['next_action'], 'value': '核实原查询'}]}
        code, result = self.cli('final', {**payload, **metadata})
        self.assertEqual((code, result), self.cli('final', {'previous': old, 'state': current, **metadata}))
        self.assertEqual(0, code, result)
        self.assertTrue(result['ok'])
        self.assertNotIn('state', result)
        metadata['draft_reply'] = '你要继续等吗？'
        metadata['discussion_handoff']['semantic_review']['checks']['no_user_question'] = False
        self.assertEqual(1, self.cli('final', {**payload, **metadata})[0])

    def test_incremental_begin_returns_json_for_a_malformed_plan(self):
        for path, value in ((['plan'], None), (['plan', 'steps'], None), (['plan', 'steps'], 42)):
            with self.subTest(path=path, value=value):
                code, result = self.cli('begin', {'previous': self.execution(), 'changes': [
                    {'path': path, 'value': value},
                ]}, '--emit-state')
                self.assertEqual(1, code, result)
                self.assertEqual('repair_state', result['action'])
                self.assertTrue(result['errors'])
                self.assertNotIn('state', result)

    def test_incremental_resume_requires_source_for_the_current_pause(self):
        old = state(status='paused', wait_reason='用户再次暂停', resume_source='第一次的恢复消息',
                    decisions=[], plan_requested=False)
        changes = [{'path': ['status'], 'value': 'continue'},
                   {'path': ['wait_reason'], 'remove': True}]
        code, result = self.cli('next', {'previous': old, 'changes': changes})
        self.assertEqual(1, code, result)
        self.assertIn('resuming paused task requires source', result['errors'])
        stale_source = {'path': ['resume_source'], 'value': '第一次的恢复消息 '}
        code, result = self.cli('next', {'previous': old, 'changes': changes + [stale_source]})
        self.assertEqual(1, code, result)
        self.assertIn('resuming paused task requires source', result['errors'])
        changes.append({'path': ['resume_source'], 'value': '用户同意解除本次暂停'})
        code, result = self.cli('next', {'previous': old, 'changes': changes})
        self.assertEqual(0, code, result)
        self.assertEqual('request_plan_transition', result['action'])

    def test_incremental_begin_cannot_drop_unresolved_operation_before_any_step_progress(self):
        old = self.execution()
        old['plan']['steps'][0].update(status='pending')
        old['plan']['steps'][0].pop('evidence')
        old['operations'] = [dict(id='op1', reference='原作业', status='unknown', evidence='启动记录',
                                  side_effect=True, blocks_next=True)]
        refresh_execution(old)
        current = self.renewal(old)
        changes = [
            {'path': [key], 'value': value}
            for key, value in current.items() if value != old.get(key)
        ] + [{'path': ['execution_receipt'], 'remove': True}]
        drop = {'path': ['operations'], 'remove': True}
        code, result = self.cli('begin', {'previous': old, 'changes': changes + [drop]})
        self.assertEqual(1, code, result)
        self.assertIn('unresolved operation must keep its id and reference: op1', result['errors'])
        unblock = {'path': ['operations', 0, 'blocks_next'], 'value': False}
        for mode in ('check', 'next', 'begin'):
            code, result = self.cli(mode, {'previous': old, 'changes': changes + [unblock]}, '--emit-state')
            self.assertEqual(1, code, result)
            self.assertIn('unresolved operation cannot stop blocking next: op1', result['errors'])
            self.assertNotIn('state', result)
        new_scope_evidence = {'path': ['operations', 0, 'next_dependency_evidence'], 'value': '已观测下一动作的依赖'}
        code, result = self.cli('begin', {'previous': old, 'changes': changes + [unblock, new_scope_evidence]})
        self.assertEqual(1, code, result)
        self.assertIn('unresolved operation cannot stop blocking next: op1', result['errors'])
        downgrade = {'path': ['operations', 0, 'side_effect'], 'value': False}
        code, result = self.cli('check', {'previous': old, 'changes': [downgrade]}, '--emit-state')
        self.assertEqual(1, code, result)
        self.assertIn('unresolved operation cannot discard its side effect: op1', result['errors'])
        self.assertNotIn('state', result)
        failure = [{'path': ['operations', 0, 'status'], 'value': 'failed'},
                   {'path': ['operations', 0, 'evidence'], 'value': '原作业失败回执'}]
        code, result = self.cli('next', {'previous': old, 'changes': failure + [unblock]})
        self.assertEqual(1, code, result)
        self.assertIn('unresolved operation cannot stop blocking next: op1', result['errors'])
        worked = {'path': ['operations', 0, 'status'], 'value': 'succeeded'}
        old_evidence = {'path': ['operations', 0, 'evidence'], 'value': '启动记录 '}
        for update in ([worked], [worked, old_evidence]):
            code, result = self.cli('begin', {'previous': old, 'changes': changes + update})
            self.assertEqual(1, code, result)
            self.assertIn('operation result requires new evidence: op1', result['errors'])
        evidence = {'path': ['operations', 0, 'evidence'], 'value': '原作业最终回执'}
        code, result = self.cli('begin', {'previous': old, 'changes': changes + [worked, evidence]})
        self.assertEqual(0, code, result)
        self.assertTrue(result['ok'])

    def test_required_regression_can_leave_next_verification_unblocked(self):
        old = self.execution()
        old['plan']['steps'][1].update(status='done', evidence='第二步现场回执')
        tracking_fixture(old)
        old['phase'] = 'verification'
        old['execution_occurred'] = True
        old['next_action'] = '验收当前设备界面'
        old['operations'] = [dict(id='regression', reference='必要回归', status='running',
                                  side_effect=False, blocks_next=False, blocks_completion=True)]
        code, routed = self.cli('next', {'previous': old, 'state': old})
        self.assertEqual(0, code, routed)
        self.assertEqual('验收当前设备界面', routed['next_action'])
        completed = dict(old, status='complete', current_product='构建1', completion_evidence=delivery_event('已交付'))
        code, blocked = self.cli('check', {'previous': old, 'state': completed})
        self.assertEqual(1, code, blocked)
        self.assertIn('unresolved operation prevents completion', blocked['errors'])
        omitted = dict(completed, operations=[])
        code, blocked = self.cli('next', {'previous': old, 'state': omitted})
        self.assertEqual(1, code, blocked)
        self.assertIn('unresolved operation must keep its id and reference: regression', blocked['errors'])
        downgraded = copy.deepcopy(completed)
        downgraded['operations'][0].update(blocks_completion=False,
                                           completion_unblock_reason='与设备取证互不依赖')
        code, blocked = self.cli('next', {'previous': old, 'state': downgraded})
        self.assertEqual(1, code, blocked)
        self.assertIn('unresolved operation cannot stop blocking completion without scope evidence: regression',
                      blocked['errors'])
        downgraded['operations'][0].update(completion_unblock_reason='已核实这项旧检查未被纳入当前目标或必要回归',
                                           evidence='当前改动与旧检查调用路径的核对结果')
        code, reclassified = self.cli('next', {'previous': old, 'state': downgraded})
        self.assertEqual(0, code, reclassified)
        self.assertEqual('complete', reclassified['action'])
        failed = copy.deepcopy(old)
        failed['operations'][0].update(status='failed', evidence='原回归失败回执')
        dismissed = dict(copy.deepcopy(failed), status='complete', current_product='构建1', completion_evidence=delivery_event('已交付'))
        dismissed['operations'][0]['blocks_completion'] = False
        for previous in (old, failed):
            code, blocked = self.cli('next', {'previous': previous, 'state': dismissed})
            self.assertEqual(1, code, blocked)
            self.assertIn('unresolved operation cannot stop blocking completion without scope evidence: regression',
                          blocked['errors'])
        dismissed['operations'][0]['evidence'] = '修复该失败并定向复验已通过的回执'
        code, handled = self.cli('next', {'previous': failed, 'state': dismissed})
        self.assertEqual(0, code, handled)
        self.assertEqual('complete', handled['action'])
        old['operations'][0]['blocks_next'] = True
        self.assertEqual('check_operation', controller.route(old)['action'])
        waiting = dict(old, status='wait_tool', wait_reason='原回归仍运行',
                       independent_action='验收当前设备界面', independent_action_read_only=True, independent_action_reviewed=True,
                       read_only_scope={'allowed_actions': ['验收当前设备界面'], 'source': '用户授权验证'})
        code, routed = self.cli('next', {'previous': old, 'state': waiting})
        self.assertEqual(0, code, routed)
        self.assertEqual('wait_tool', routed['action'])
        self.assertEqual('验收当前设备界面', routed['independent_action'])

    def test_lossless_transfer_preserves_execution_without_new_user_choice(self):
        old = self.execution()
        old.update(goal_tracking_mode='host', goal_tracking_host_id='h',
                   goal_tracking_host_kind='aggregate', goal_tracking_host_receipt='回执',
                   host_review=dict(result='equivalent', differences='无', conflicts=[], mapping={'h':['G1']}),
                  goal_tracking_host_readback=[{'host_id':'h', 'objective':'G1：测试约定的目标'}])
        refresh_execution(old)
        current = self.renewal(old)
        current.pop('goal_tracking_confirmation_source')
        current.update(execution_reset_source='能力查询回执',
                       tracking_transfer=dict(from_mode='host', to_mode='conversation', from_plan='plan', to_plan='conversation', reason='restricted',
                                              notice='已说明限制', notice_index=2, transfer_index=3,
                                              preserved_state='原目标映射与进度', lossless=True, conflicts=[]))
        current['goal_plan_start']['notice_index'] = 2
        result = controller.begin_execution(current, old)
        self.assertTrue(result['ok'], result)
        self.assertNotEqual(result['execution_receipt'], old['execution_receipt'])
        installed = dict(current, execution_begun=True, execution_receipt=result['execution_receipt'])
        reused = dict(current, plan_tracking_mode='plan', execution_reset_source='切换计划')
        tracking_fixture(reused)
        self.assertFalse(controller.begin_execution(reused, installed)['ok'])
        reused['tracking_transfer'] = dict(current['tracking_transfer'], from_mode='conversation', from_plan='conversation', to_plan='plan')
        self.assertFalse(controller.begin_execution(reused, installed)['ok'])
        reused['tracking_transfer']['notice'] = '新通知'
        self.assertTrue(controller.begin_execution(reused, installed)['ok'])
        for key, value in [('reason','missing_permission'), ('conflicts',['冲突']), ('lossless',False), ('notice',''),
                           ('notice_index',3), ('transfer_index',0), ('notice_index',True)]:
            bad = copy.deepcopy(current)
            bad['tracking_transfer'][key] = value
            result = controller.begin_execution(bad, old)
            self.assertFalse(result['ok'])
            self.assertFalse(any('confirmation source' in e for e in result['errors']))

    def test_host_failure_fallback_renews_receipt_and_continues_remaining_step(self):
        old = self.execution()
        old.update(
            goal_tracking_mode='host', goal_tracking_host_id='host-1',
            goal_tracking_host_receipt='原宿主实际创建回执',
            goal_tracking_host_kind='aggregate',
            host_review=dict(result='equivalent', differences='无', conflicts=[], mapping={'host-1':['G1']}),
                  goal_tracking_host_readback=[{'host_id': 'host-1', 'objective': 'G1：测试约定的目标'}],
        )
        refresh_execution(old)
        current = self.renewal(old)
        current.pop('goal_tracking_host_id')
        current.pop('goal_tracking_host_receipt')
        current.update(goal_tracking_fallback_reason='宿主目标工具已不可用',
                       goal_tracking_fallback_evidence='当前能力查询回执')
        self.assertEqual([], controller.validate(old))
        result = subprocess.run(
            [sys.executable, str(SCRIPT), 'begin', '--state', '-'],
            input=json.dumps({'previous': old, 'state': current}),
            text=True, capture_output=True,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        receipt = json.loads(result.stdout)['execution_receipt']
        self.assertNotEqual(old['execution_receipt'], receipt)
        current.update(execution_begun=True, execution_receipt=receipt)
        self.assertEqual('S2', controller.route(current)['step_id'])
        self.assertEqual(old['plan']['steps'][0], current['plan']['steps'][0])

    def test_renewal_checks_the_same_evidence_even_for_an_old_valid_receipt(self):
        old = self.execution()
        old.pop('authorization_evidence')
        old['execution_receipt'] = controller.execution_receipt(old)
        current = self.renewal(old)
        denied = controller.begin_execution(current, old)
        self.assertFalse(denied['ok'])
        self.assertNotIn('execution_receipt', denied)
        self.assertTrue(any('assessed decision bound to the gate source' in error for error in denied['errors']))
        authorization_fixture(current)
        self.assertTrue(controller.begin_execution(current, old)['ok'])

    def test_renewal_preserves_in_progress_step_without_starting_it_again(self):
        old = self.execution()
        old['plan']['steps'][1]['status'] = 'in_progress'
        tracking_fixture(old)
        current = self.renewal(old)
        result = controller.begin_execution(current, old)
        self.assertTrue(result['ok'], result)
        current.update(execution_begun=True, execution_receipt=result['execution_receipt'])
        self.assertEqual('continue_step', controller.route(current)['action'])
        self.assertEqual('S2', controller.route(current)['step_id'])

    def test_review_change_preserves_execution_scope_and_progress(self):
        old = self.execution()
        current = copy.deepcopy(old)
        current.update(execution_begun=False, execution_reset_source='用户改为开启独立复审')
        current.pop('execution_receipt')
        current['execution_scope']['subagent_policy']['review'] = 'enabled'
        result = controller.begin_execution(current, old)
        self.assertIn('changed independent review requires a new review source', result['errors'])
        current['gates']['subagents'] = '用户改为开启独立复审'
        authorization_fixture(current)
        result = controller.begin_execution(current, old)
        self.assertTrue(result['ok'], result)
        self.assertNotEqual(old['execution_receipt'], result['execution_receipt'])
        self.assertEqual(old['plan']['steps'], current['plan']['steps'])
        self.assertEqual(old['execution_scope']['source'], current['execution_scope']['source'])

    def test_revised_remaining_plan_renews_without_resetting_completed_step(self):
        old = self.execution()
        current = self.renewal(old)
        current['plan'].update(evidence='修订计划已展示')
        current['plan']['steps'][1].update(action='修订后的第二步', meaning_revision='用户修改要求')
        tracking_fixture(current)
        current['execution_scope'].update(allowed_actions=['第一步', '修订后的第二步'], source='用户授权修订范围')
        current['gates'].update(plan='用户确认修订计划', execution='用户授权修订范围')
        authorization_fixture(current)
        current.update(plan_revision_source='用户确认只调整第二步',
                       impact_review={'reason': '只改第二步做法，目标及子代理设置不变',
                                      'retained': ['goals', 'subagents']})
        stale = copy.deepcopy(current)
        stale['gates']['execution'] = old['gates']['execution']
        stale['impact_review']['retained'].append('execution')
        result = controller.begin_execution(stale, old)
        self.assertIn('begin requires a new user execution confirmation after presentation', result['errors'])
        self.assertNotIn('execution_receipt', result)

        undisplayed = copy.deepcopy(current)
        undisplayed['plan']['evidence'] = old['plan']['evidence']
        result = controller.begin_execution(undisplayed, old)
        self.assertIn('renewed begin requires new presentation evidence for changed plan', result['errors'])
        self.assertNotIn('execution_receipt', result)

        result = controller.begin_execution(current, old)
        self.assertTrue(result['ok'], result)
        current.update(execution_begun=True, execution_receipt=result['execution_receipt'])
        self.assertEqual('修订后的第二步', controller.route(current)['next_action'])
        self.assertEqual(old['plan']['steps'][0], current['plan']['steps'][0])

    def test_renewal_requires_distinct_messages_not_new_annotations(self):
        old = self.execution()
        current = self.renewal(old)
        current['execution_scope']['allowed_paths'].append('另一目录')
        current['execution_scope']['source'] += '（扩大范围）'
        current['plan']['evidence'] += '（修订展示）'
        current['gates'].update(plan='确认修订', execution=old['gates']['execution'] + '：新说明')
        current.update(plan_revision_source='修订范围',
                       impact_review={'reason': '仅变更写入范围', 'retained': ['goals', 'subagents']})
        authorization_fixture(current)
        result = controller.begin_execution(current, old)
        self.assertNotIn('execution_receipt', result)
        self.assertIn('begin requires a new user execution confirmation after presentation', result['errors'])
        self.assertIn('renewed begin requires new presentation evidence for changed plan', result['errors'])
        self.assertIn('changed execution_scope requires a new source', result['errors'])
        current['plan']['evidence'] = 'M2（修订展示）'
        for source in [*old['gates'].values(), old['plan']['evidence'], old['goals']['evidence']]:
            with self.subTest(source=source):
                current['execution_scope']['source'] = current['gates']['execution'] = source
                authorization_fixture(current)
                result = controller.begin_execution(current, old)
                self.assertIn('begin requires a new user execution confirmation after presentation', result['errors'])
                self.assertNotIn('execution_receipt', result)
        current['execution_scope']['source'] = current['gates']['execution'] = 'M3（授权）'
        authorization_fixture(current)
        result = controller.begin_execution(current, old)
        self.assertTrue(result['ok'], result)

    def test_widening_write_scope_requires_revised_plan_presentation(self):
        old = self.execution()
        current = self.renewal(old)
        current['execution_scope']['allowed_paths'].append('另一目录')
        current['execution_scope']['source'] = '用户同意扩大范围'
        current['gates']['execution'] = '用户同意扩大范围'
        result = controller.begin_execution(current, old)
        self.assertIn('renewed begin requires new plan presentation for changed execution scope', result['errors'])
        self.assertNotIn('execution_receipt', result)

    def test_renewal_rejects_missing_or_invalid_prior_execution_and_reset_source(self):
        for problem in ('missing_previous', 'bad_receipt', 'no_reset', 'different_task', 'completed_task'):
            with self.subTest(problem=problem):
                old = self.execution()
                current = self.renewal(old)
                if problem == 'missing_previous':
                    old = None
                elif problem == 'bad_receipt':
                    old['execution_receipt'] = {'task_id': 'other'}
                elif problem == 'no_reset':
                    current.pop('execution_reset_source')
                elif problem == 'different_task':
                    current['task_id'] = 'another-task'
                else:
                    old['status'] = 'complete'
                self.assertFalse(controller.begin_execution(current, old)['ok'])

    def test_revising_remaining_plan_cannot_reset_unchanged_completed_steps(self):
        for reset_all in (False, True):
            with self.subTest(reset_all=reset_all):
                old = self.execution()
                old['plan']['steps'][1].update(status='done', evidence='第二步现场回执')
                old['plan']['steps'].append(dict(id='S3', action='第三步', status='pending'))
                old['execution_scope']['allowed_actions'].append('第三步')
                refresh_execution(old)
                current = self.renewal(old)
                current['plan']['evidence'] = '修订计划已展示'
                current['plan']['steps'][2].update(action='第三步新实现', meaning_revision='用户修改要求')
                current['execution_scope'].update(allowed_actions=['第一步', '第二步', '第三步新实现'],
                                                  source='用户授权修订范围')
                current['gates'].update(plan='用户确认修订计划', execution='用户授权修订范围')
                current.update(plan_revision_source='用户确认只调整第三步',
                               impact_review={'reason': '仅改第三步，目标及子代理设置不变',
                                              'retained': ['goals', 'subagents']})
                for step in current['plan']['steps'][:2] if reset_all else current['plan']['steps'][1:2]:
                    step.update(status='pending')
                    step.pop('evidence')
                tracking_fixture(current)
                self.assertEqual([], controller.validate(current))
                result = controller.begin_execution(current, old)
                self.assertFalse(result['ok'], result)
                self.assertIn('completed plan step cannot change status', result['errors'])

    def test_renewal_rejects_invented_or_changed_progress_and_unresolved_operations(self):
        for problem in ('invented_done', 'changed_action', 'changed_evidence', 'unknown_operation'):
            with self.subTest(problem=problem):
                old = self.execution()
                current = self.renewal(old)
                if problem == 'invented_done':
                    current['plan']['steps'][1].update(status='done', evidence='没有原进度支持')
                elif problem == 'changed_action':
                    current['plan']['steps'][0].update(action='另一个动作', meaning_revision='用户改计划')
                    current['execution_scope']['allowed_actions'][0] = '另一个动作'
                    current['plan']['evidence'] = '用户新确认的计划'
                    current['plan_revision_source'] = '用户改计划'
                elif problem == 'changed_evidence':
                    current['plan']['steps'][0]['evidence'] = '另一份产物'
                else:
                    current['operations'] = [dict(id='op1', reference='原作业', status='unknown',
                                                  side_effect=True, blocks_next=True)]
                self.assertFalse(controller.begin_execution(current, old)['ok'])

    def test_renewal_must_observe_original_unknown_operation_before_continuing(self):
        for outcome in ('omitted', 'different_operation', 'succeeded'):
            with self.subTest(outcome=outcome):
                old = self.execution()
                old['plan']['steps'][1]['status'] = 'in_progress'
                old['operations'] = [dict(id='op1', reference='原写入作业', status='unknown',
                                          side_effect=True, blocks_next=True)]
                current = self.renewal(old)
                if outcome == 'omitted':
                    current.pop('operations')
                else:
                    current['operations'][0].update(status='succeeded', evidence='现场核实完成回执')
                    if outcome == 'different_operation':
                        current['operations'][0]['reference'] = '另一个作业'
                result = controller.begin_execution(current, old)
                self.assertEqual(outcome == 'succeeded', result['ok'], result)

    def waiting(self, **updates):
        return state(status='wait_tool', wait_reason='已查询原作业，仍在运行，等待下次观察',
                     wait_evidence='工具事件：查询回执显示作业仍在运行',
                     plan_requested=False, decisions=[], **updates)

    def test_tool_wait_final_reports_wait_without_question_then_resumes(self):
        waiting = self.waiting(operations=[dict(id='op1', reference='原查询作业', status='running',
                                              side_effect=False, blocks_next=True)])
        payload = {'previous': copy.deepcopy(waiting), 'state': waiting,
                   'discussion_record': READ_ONLY_RECORD, 'draft_reply': '查询仍在运行，当前没有需要你决定的事项；保留原作业等待结果。',
                   'discussion_handoff': handoff('tool_wait')}
        result = subprocess.run(
            [sys.executable, str(SCRIPT), 'final', '--state', '-'],
            input=json.dumps(final_payload(payload)), text=True, capture_output=True,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertTrue(json.loads(result.stdout)['ok'])
        self.assertEqual('wait_tool', controller.route(waiting)['action'])
        resumed = copy.deepcopy(waiting)
        resumed.update(status='continue', next_action='按原结果继续讨论')
        resumed['operations'][0].update(status='succeeded', evidence='原作业查询结果')
        self.assertEqual([], controller.validate_transition(waiting, resumed))
        self.assertEqual('request_plan_transition', controller.route(resumed)['action'])

    def test_tool_wait_without_operation_list_requires_a_real_tool_reference(self):
        waiting = self.waiting()
        self.assertEqual([], discussion_errors(
            waiting, '接口仍在查询，保留当前状态等待结果。', handoff('tool_wait')))
        waiting.pop('wait_evidence')
        self.assertEqual('repair_state', controller.route(waiting)['action'])
        self.assertTrue(discussion_errors(waiting, '等待结果。', handoff('tool_wait')))
        previous = wait_for_discussion_transition(state(decisions=[]))
        waiting.update(wait_evidence=previous['wait_evidence'],
                       discussion_closure_question_source=previous['wait_evidence'])
        self.assertIn('discussion tool wait cannot reuse a user question as tool evidence',
                      controller.validate_transition(previous, waiting))
        self.assertEqual('repair_state', controller.route(waiting)['action'])

    def test_tool_wait_cannot_hide_decisions_work_plan_requests_or_failures(self):
        cases = [
            {'decisions': [{'id': 'd1', 'subject': '真实取舍', 'status': 'pending'}]},
            {'status': 'continue'},
            {'status': 'blocked'},
            {'plan_requested': True},
            {'interruptions': [interruption()]},
            {'independent_action': '读取独立资料', 'independent_action_read_only': True, 'independent_action_reviewed': True,
             'read_only_scope': {'allowed_actions': ['读取独立资料']}},
            {'operations': [dict(id='op1', reference='原作业', status='failed', evidence='失败回执',
                                 side_effect=False, blocks_next=True)]},
        ]
        for changes in cases:
            with self.subTest(changes=changes):
                previous = self.waiting()
                s = dict(previous, **changes)
                payload = {'previous': previous, 'state': s,
                           'discussion_record': READ_ONLY_RECORD, 'draft_reply': '等待工具结果。',
                           'discussion_handoff': handoff('tool_wait')}
                result = subprocess.run(
                    [sys.executable, str(SCRIPT), 'final', '--state', '-'],
                    input=json.dumps(final_payload(payload)), text=True, capture_output=True,
                )
                self.assertNotEqual(0, result.returncode, result.stdout)

    def test_tool_wait_requires_semantic_review_and_must_not_add_a_question(self):
        wrong = handoff('tool_wait')
        wrong['semantic_review']['checks']['no_user_question'] = False
        for review, reply in [({'kind': 'tool_wait', 'semantic_review': {}}, '工具仍在运行。'),
                              (wrong, '要继续等待吗？')]:
            self.assertTrue(discussion_errors(self.waiting(), reply, review))

    def test_discussion_blocker_stays_in_existing_route_until_rechecked(self):
        blocked = self.waiting()
        blocked.update(status='blocked', coverage_checked=False, wait_reason='接口资料访问失败')
        code, result = self.cli('next', {'state': blocked})
        self.assertEqual(0, code, result)
        self.assertEqual('blocked', result['action'])
        self.assertEqual(blocked['wait_reason'], result['reason'])

        resumed = dict(blocked, status='continue', next_action='核对可访问的接口资料')
        resumed.pop('wait_reason')
        code, result = self.cli('next', {'previous': blocked, 'state': resumed})
        self.assertEqual(0, code, result)
        self.assertEqual('check_coverage', result['action'])


if __name__ == '__main__':
    unittest.main()
