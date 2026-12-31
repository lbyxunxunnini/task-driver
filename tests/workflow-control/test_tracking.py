import copy
import json
from unittest.mock import patch
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_workflow_control import (SCRIPT, before_execution_confirmation, controller,
                                   observed_evidence, state, tracking_fixture)
import discussion_record as records


def ready(mode):
    s = state(phase='execution', decisions=[], plan={'presented': True, 'evidence': '计划'},
              goals={'presented': True, 'evidence': '目标'}, goal_tracking_mode='markdown' if mode == 'markdown' else 'conversation',
              plan_tracking_mode=mode,
              gates=dict(plan='认可计划', goals='认可目标', execution='执行', subagents='不开启'))
    s['plan']['steps'] = [dict(id='S1', action='导出', status='pending')]
    s['execution_scope']['allowed_actions'] = ['导出']
    s.pop('execution_begun')
    s.pop('execution_receipt')
    s.pop('goal_tracking_confirmation_source')
    s['tracking_transfer'] = dict(from_mode='host', to_mode=s['goal_tracking_mode'],
                                  from_plan='plan', to_plan=mode, reason='restricted',
                                  notice='已说明转接', notice_index=2, transfer_index=3,
                                  preserved_state='原映射和进度', lossless=True, conflicts=[])
    tracking_fixture(s)
    return s


def begin(s):
    return controller.begin_execution(s, before_execution_confirmation(s))


def save_presented_checkpoint(path, s, *, executing=False):
    """Seed tests that start after the plan and goals have already been sent."""
    records.initialize(path, dict(task_id=s['task_id'], goal='交付报表', confirmation_source=dict(
        question='交付报表？', answer='确认', confirmed_goal='交付报表')))
    text = path.read_text(encoding='utf-8')
    record = records.parse_record(text)
    record['state'] = s if executing else before_execution_confirmation(s)
    path.write_text(records.with_record(text.partition(records.START)[0], record), encoding='utf-8')


def host_ready(mode='plan'):
    s = ready(mode)
    s.update(goal_tracking_mode='host', goal_tracking_confirmation_source='用户授权创建',
             goal_tracking_host_kind='aggregate', goal_tracking_host_id='H1',
             goal_tracking_host_receipt='创建回执',
             host_review=dict(result='equivalent', differences='无', conflicts=[], mapping={'H1': ['G1']}),
             goal_tracking_host_readback=[dict(host_id='H1', objective=controller.host_draft(s)['aggregate'])])
    if mode == 'plan':
        del s['tracking_transfer']
    else:
        s['tracking_transfer']['to_mode'] = 'host'
    tracking_fixture(s)
    return s


def write_only_proposal():
    s = host_ready()
    for key in ('goal_tracking_host_kind', 'goal_tracking_host_id', 'goal_tracking_host_receipt',
                'goal_tracking_host_readback', 'host_review', 'tracking_receipt'):
        del s[key]
    s.update(host_goal_verification='receipt_only', native_goal_request_source='明确请求原生目标',
             native_goal_handoff=dict(context_id='T1', objective=controller.host_draft(s)['aggregate'],
                                      schema_source='本线程写入工具定义',
                                      readback_unavailable_source='本线程无可用原生读回入口',
                                      authorization_index=1, check_index=2,
                                      write_guard=dict(kind='fresh_thread', source='新线程创建回执', index=0)))
    return s


def write_only_ready(s=None):
    s = write_only_proposal() if s is None else s
    s['goal_set_check_receipt'] = preflight(s)
    s['native_goal_handoff'].update(action_source='set_goal 调用事件', action_index=3,
                                   receipt_source='set_goal 返回事件', receipt_index=4)
    s['goal_tracking_host_receipt'] = '{"status":"active"}'
    tracking_fixture(s)
    s['tracking_receipt'].update(index=5, source='首次 Plan 同步事件')
    s['goal_plan_start'] = dict(index=5, source=s['tracking_receipt']['source'])
    return s


def preflight(s, previous=None):
    return controller.goal_set_check(s, before_execution_confirmation(s) if previous is None else previous)


def route_events():
    return dict(context_id='T1', routes={
        name: dict(context_id='T1', event_id=name + '-event', index=index, result='absent')
        for name, index in [('direct', 0), ('deferred', 1), ('alternate', 1)]
    })


def record_fallback_timeline(s, reason):
    s['tracking_checks'][1].update(index=2, source='实际摘要写入限制回执')
    s['goal_fallback_check_index'] = 3
    s['tracking_transfer'].update(reason=reason, notice_index=4, transfer_index=5)
    s['tracking_receipt'].update(index=6, source='首次原生计划同步回执')
    s['goal_plan_start'] = dict(index=6, source=s['tracking_receipt']['source'], notice_index=4)


def delivered_host(count=1):
    items = [dict(id=f'G{i}', kind='changed', criterion=f'条件{i}', source='确认') for i in range(count)]
    s = state(phase='execution', status='complete', decisions=[],
              plan=dict(presented=True, evidence='计划'),
              goals=dict(presented=True, evidence='目标', included=items,
                         evidence_map={item['id']: [observed_evidence()] for item in items}),
              goal_tracking_mode='host', goal_tracking_host_id='h0', goal_tracking_host_receipt='创建回执',
              goal_tracking_host_kind='aggregate' if count == 1 else 'task_list',
              gates=dict(plan='确认', goals='确认', execution='授权', subagents='未启用'),
              completion_evidence='实际送达')
    s['host_review'] = dict(result='equivalent', differences='一致', conflicts=[],
                            mapping={f'h{i}': [item['id']] for i, item in enumerate(items)})
    s['goal_tracking_host_readback'] = [
        dict(host_id=f'h{i}', objective=item['criterion'], status='active') for i, item in enumerate(items)]
    return s


def read_back_completion(s):
    rows = s['goal_tracking_host_readback']
    for row in rows:
        row['status'] = 'complete'
    s.update(host_goal_completion='complete', host_goal_completion_readback=dict(
        source='交付后独立查询', index=s['tracking_receipt']['index']+1, task_id=s['task_id'],
        delivery=copy.deepcopy(s['completion_evidence']), statuses={r['host_id']: r['status'] for r in rows}))


class GoalClosureTests(unittest.TestCase):
    def test_resume_via_next(self):
        prior = delivered_host()
        def check(current, expected):
            result = subprocess.run([sys.executable, '-B', str(SCRIPT), 'next', '--state', '-'],
                                    input=json.dumps(dict(previous=prior, state=current)),
                                    capture_output=True, text=True)
            self.assertEqual(json.loads(result.stdout)['action'], expected, result.stdout)
        pending = dict(prior, host_goal_completion='pending')
        check(pending, 'sync_host_goal')
        prior = pending
        completed = copy.deepcopy(pending)
        read_back_completion(completed)
        check(completed, 'complete')
        prior = completed
        check(completed, 'complete')

    def test_readback_is_bound_to_delivery_plan_and_all_ids(self):
        for count in (1, 2):
            s = delivered_host(count)
            self.assertEqual('sync_host_goal', controller.route(s)['action'])
            s['host_goal_completion'] = 'complete'
            self.assertEqual('repair_state', controller.route(s)['action'])
            read_back_completion(s)
            self.assertEqual('complete', controller.route(s)['action'])
            for key, invalid in [('delivery', {}), ('index', s['tracking_receipt']['index']),
                                 ('task_id', 'foreign'), ('source', '创建回执'), ('statuses', {})]:
                bad = copy.deepcopy(s)
                bad['host_goal_completion_readback'][key] = invalid
                self.assertEqual('repair_state', controller.route(bad)['action'])
            s['goal_tracking_host_readback'][-1]['status'] = 'active'
            self.assertEqual('repair_state', controller.route(s)['action'])

    def test_final_message_recovery_precedes_host_sync(self):
        delivered = delivered_host()
        waiting = dict(delivered, status='continue', phase='verification', execution_occurred=True, delivery_pending=True)
        waiting.pop('completion_evidence')
        waiting.pop('completion_report')
        self.assertEqual('verify_delivery', controller.route(waiting)['action'], controller.validate(waiting))
        self.assertEqual('paused', controller.route(dict(waiting, status='paused'))['action'])
        self.assertEqual('repair_state', controller.route(dict(delivered, delivery_pending=True))['action'])
        self.assertEqual('sync_host_goal', controller.route(delivered)['action'])

    def test_persisted_goal_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / 'task.md'
            s = dict(delivered_host(), tracking_checks=[], host_goal_completion='pending')
            save_presented_checkpoint(path, s, executing=True)

            def persist(revision):
                saved = records.progress(path, dict(record_revision=revision, state=s))
                restored = records.parse_record(path.read_text(encoding='utf-8'))['state']
                restored['tracking_receipt'].update(summary=saved['summary'], revision=saved['revision'])
                return restored

            s = persist(1)
            self.assertEqual('sync_host_goal', controller.route(s)['action'])
            read_back_completion(s)
            self.assertEqual('repair_state', controller.route(s)['action'])
            s = persist(2)
            self.assertEqual('complete', controller.route(s)['host_goal_completion'])

    def test_later_host_changes_invalidate_current_status(self):
        prior = delivered_host()
        read_back_completion(prior)
        for action in ('delete', 'replace', 'pause', 'set'):
            current = dict(prior, operations=[dict(id='O1', reference='后续操作', status='succeeded',
                           evidence='操作成功', side_effect=True, blocks_next=False,
                           host_goal_action=action, context_id='T1', index=7)])
            self.assertEqual('unavailable', controller.route(current)['host_goal_completion'])
            self.assertEqual([], controller.validate_transition(prior, current))
            self.assertTrue(controller.validate_transition(delivered_host(), current))

    def test_completion_boundaries(self):
        s = delivered_host()
        self.assertEqual('paused', controller.route(dict(s, status='paused'))['action'])
        self.assertEqual('repair_state', controller.route(dict(s, completion_evidence=None))['action'])
        deleted = dict(s, goal_deleted_source='用户已删除')
        self.assertEqual('unavailable', controller.route(deleted).get('host_goal_completion'), controller.validate(deleted))
        self.assertEqual([], controller.validate_transition(s, deleted))
        blocked = dict(s, host_goal_completion='unavailable')
        self.assertEqual('repair_state', controller.route(blocked)['action'])
        blocked['host_goal_unavailable_source'] = '宿主明确禁止更新'
        self.assertEqual('unavailable', controller.route(blocked)['host_goal_completion'])
        self.assertEqual('sync_host_goal', controller.route(s)['action'])


class TrackingTests(unittest.TestCase):
    def setUp(self):
        context = patch.dict('os.environ', CODEX_THREAD_ID='T1')
        context.start()
        self.addCleanup(context.stop)

    def test_host_fallback_requires_more_than_a_search_summary(self):
        s = ready('plan')
        probe = s['tracking_checks'][0]
        probe.update(result='unsupported', source='工具名称搜索未匹配', index=1)
        del probe['goal_evidence']
        self.assertTrue(controller.host_goal_fallback_errors(s))
        self.assertFalse(begin(s)['ok'])
        probe['goal_evidence'] = dict(kind='discovery', inventory='当前工具目录及 schema', inventory_index=0, **route_events())
        self.assertFalse(begin(s)['ok'])
        probe['goal_evidence']['discovery'] = dict(
            result='no_matching_tool', source='当前工具目录及 schema', index=1)
        self.assertFalse(begin(s)['ok'])
        probe['goal_evidence']['discovery']['source'] = '实际延迟加载回执'
        record_fallback_timeline(s, 'unsupported')
        del s['goal_fallback_receipt']
        self.assertFalse(begin(s)['ok'])
        s['goal_fallback_receipt'] = controller.goal_fallback_receipt(s)
        self.assertTrue(begin(s)['ok'], begin(s))

    def test_failed_host_goal_operation_needs_followup(self):
        s = ready('plan')
        probe = s['tracking_checks'][0]
        probe.update(result='unavailable', index=1, goal_evidence=dict(
            kind='operation', operation='create', operation_index=0, receipt='实际创建失败回执',
            operation_event_id='direct-event', **route_events()))
        probe['goal_evidence']['routes']['direct']['result'] = 'unavailable'
        record_fallback_timeline(s, 'unavailable')
        self.assertTrue(controller.host_goal_fallback_errors(s))
        self.assertFalse(begin(s)['ok'])
        probe['goal_evidence']['followup'] = dict(
            result='unavailable', index=1, source='读回无目标，宿主确认本轮无法创建',
            event_id='readback', context_id='T1', goal_state='empty')
        s['goal_fallback_receipt'] = controller.goal_fallback_receipt(s)
        self.assertTrue(begin(s)['ok'], begin(s))

        for key, value in [('event_id', 'direct-event'), ('goal_state', 'unknown'),
                           ('goal_state', 'matched'), ('context_id', 'T2'), ('index', None)]:
            bad = copy.deepcopy(s)
            bad['tracking_checks'][0]['goal_evidence']['followup'][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                controller.goal_fallback_receipt(bad)
            self.assertFalse(begin(bad)['ok'])

        evidence = probe['goal_evidence']
        evidence['routes']['alternate'].update(result='unavailable', index=0)
        evidence['followup']['event_id'] = evidence['routes']['alternate']['event_id']
        with self.assertRaises(ValueError):
            controller.goal_fallback_receipt(s)
        s['goal_fallback_receipt'] = controller.goal_fallback_receipt(s, existing=True)
        self.assertFalse(begin(s)['ok'])

    def test_alternate_native_route_cannot_be_skipped_or_unresolved(self):
        s = ready('plan')
        probe = s['tracking_checks'][0]
        record_fallback_timeline(s, 'unsupported')
        for result in (None, 'available', 'unknown', 'busy', 'unavailable', 'absent'):
            evidence = dict(kind='discovery', inventory='A', inventory_index=0,
                            discovery=dict(result='no_matching_tool', source='B', index=1))
            probe.update(result='unsupported', index=1, goal_evidence=evidence)
            if result:
                evidence.update(route_events())
                evidence['routes']['alternate']['result'] = result
            if result == 'absent':
                evidence['routes']['alternate']['context_id'] = 'T2'
            with self.subTest(result=result), self.assertRaises(ValueError):
                controller.goal_fallback_receipt(s)
            # Recreate the old receipt from the same input, not a stale mismatch.
            s['goal_fallback_receipt'] = controller.goal_fallback_receipt(s, existing=True)
            self.assertFalse(begin(s)['ok'])
        evidence['routes']['alternate'] = evidence['routes']['deferred'].copy()
        with self.assertRaises(ValueError):
            controller.goal_fallback_receipt(s)
        s['goal_fallback_receipt'] = controller.goal_fallback_receipt(s, existing=True)
        self.assertFalse(begin(s)['ok'])
        evidence['routes']['alternate']['event_id'] = 'alternate-event'
        s['goal_fallback_receipt'] = controller.goal_fallback_receipt(s)
        self.assertTrue(begin(s)['ok'], begin(s))

    def test_entire_receipt_from_other_thread_is_not_local_proof(self):
        s = ready('plan')
        with patch.dict('os.environ', CODEX_THREAD_ID='T2'):
            with self.assertRaises(ValueError):
                controller.goal_fallback_receipt(s)
            self.assertFalse(begin(s)['ok'])
        self.assertTrue(begin(s)['ok'], begin(s))

    def test_host_restriction_requires_host_event_for_new_transfer(self):
        s = ready('plan')
        evidence = s['tracking_checks'][0]['goal_evidence']
        del evidence['event_id']
        with self.assertRaises(ValueError):
            controller.goal_fallback_receipt(s)
        s['goal_fallback_receipt'] = controller.goal_fallback_receipt(s, existing=True)
        self.assertFalse(begin(s)['ok'])
        evidence.update(authority='user', scope='native_goal_disallowed', restriction='用户禁止原生目标')
        s['goal_fallback_receipt'] = controller.goal_fallback_receipt(s)
        self.assertTrue(begin(s)['ok'], begin(s))

    def test_requested_native_goal_precedes_initial_plan_sync(self):
        s = host_ready()
        s['native_goal_request_source'] = '用户要求使用原生 Goal'
        self.assertFalse(begin(s)['ok'])
        s['native_goal_handoff'] = dict(
            query_source='查询回执', query_index=0, query_result='empty',
            action='create', action_source='创建回执', action_index=1,
            readback_source='状态回执', readback_index=2, status='active')
        s['tracking_receipt']['index'] = 2
        s['goal_plan_start'] = dict(index=2, source=s['tracking_receipt']['source'])
        self.assertFalse(begin(s)['ok'])
        s['tracking_receipt']['index'] = 3
        self.assertFalse(begin(s)['ok'])
        s['goal_plan_start']['index'] = 3
        self.assertTrue(begin(s)['ok'], begin(s))

    def test_write_only_native_goal_begins_without_readback_or_host_id(self):
        proposal = write_only_proposal()
        proc = subprocess.run([sys.executable, str(SCRIPT), 'goal-set-check', '--state', '-'],
                              input=json.dumps(dict(state=proposal, previous=before_execution_confirmation(proposal))),
                              text=True, capture_output=True, check=True)
        s = write_only_ready(proposal)
        self.assertEqual(json.loads(proc.stdout)['goal_set_check_receipt'], s['goal_set_check_receipt'])
        result = begin(s)
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['execution_receipt']['goal_tracking']['host_goal_verification'], 'receipt_only')
        self.assertIsNone(result['execution_receipt']['goal_tracking']['host_id'])

    def test_set_preflight_protects_an_existing_or_unresolved_goal(self):
        for key, value in (
                ('goal_tracking_confirmation_source', ''),
                ('goal_deleted_source', '用户删除目标'),
                ('goal_tracking_host_id', '已有宿主 ID'),
                ('goal_tracking_host_receipt', '{"status":"active"}'),
                ('coverage_checked', False),
                ('decisions', [dict(id='D1', status='pending')]),
                ('operations', [dict(id='O1', status='unknown', blocks_next=False,
                                     host_goal_action='set', index=1, context_id='T1')])):
            s = write_only_proposal()
            s[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                preflight(s)
        for kind in ('unknown', 'already_active', None):
            s = write_only_proposal()
            s['native_goal_handoff']['write_guard']['kind'] = kind
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                preflight(s)
        s = write_only_proposal()
        s['native_goal_handoff'].update(action_index=1, action_source='先前写入未返回')
        with self.assertRaisesRegex(ValueError, 'earlier set_goal attempt'):
            preflight(s)
        for kind in ('verified_empty', 'replacement_authorized'):
            s = write_only_proposal()
            s['native_goal_handoff']['write_guard'].update(kind=kind, source='本次空槽或替换许可')
            self.assertTrue(begin(write_only_ready(s))['ok'], kind)

    def test_preflight_and_begin_reject_recorded_early_plan_sync(self):
        proposal = write_only_proposal()
        previous = before_execution_confirmation(proposal)
        previous['tracking_receipt'] = dict(index=1, source='实际的过早同步')
        with self.assertRaisesRegex(ValueError, 'Plan was already synchronized'):
            preflight(proposal, previous)
        result = controller.begin_execution(write_only_ready(proposal), previous)
        self.assertFalse(result['ok'])
        self.assertIn('receipt_only cannot replace a recorded earlier first Plan sync', result['errors'])
        proposal = write_only_proposal()
        proposal['gates']['execution'] = proposal['plan']['evidence']
        proposal['authorization_evidence']['execution']['source'] = proposal['plan']['evidence']
        with self.assertRaisesRegex(ValueError, 'new user execution confirmation'):
            preflight(proposal)

    def test_write_only_carries_every_confirmed_condition_on_resume(self):
        s = write_only_proposal()
        s['goals']['included'][0]['conditions'] = {'C1': '第一个必要结果', 'C2': '第二个必要结果'}
        s['goal_scope_baseline']['included'] = copy.deepcopy(s['goals']['included'])
        with self.assertRaisesRegex(ValueError, 'confirmed acceptance criteria'):
            preflight(s)
        s['native_goal_handoff']['objective'] = controller.host_draft(s)['aggregate']
        self.assertIn('C1：第一个必要结果', s['native_goal_handoff']['objective'])
        self.assertIn('C2：第二个必要结果', s['native_goal_handoff']['objective'])
        previous = before_execution_confirmation(s)
        previous['goals']['included'][0]['conditions']['C2'] = '不同的验收结果'
        with self.assertRaisesRegex(ValueError, 'already presented'):
            preflight(s, previous)
        s = write_only_ready(s)
        result = begin(s)
        self.assertTrue(result['ok'], result)
        s.update(execution_begun=True, execution_receipt=result['execution_receipt'])
        s['goals']['included'][0]['conditions']['C2'] = '反转后的结果'
        self.assertIn('set_goal objective must match the confirmed acceptance criteria', controller.validate(s))

    def test_unknown_native_write_prevents_goal_fallback_even_without_blocks_next(self):
        s = ready('plan')
        s['operations'] = [dict(id='O1', reference='实际 set 调用', status='unknown',
                                side_effect=True, blocks_next=False, host_goal_action='set',
                                context_id='T1', index=1)]
        with self.assertRaisesRegex(ValueError, 'existing Goal write'):
            controller.goal_fallback_receipt(s)
        self.assertFalse(begin(s)['ok'])
        previous = before_execution_confirmation(write_only_proposal())
        previous['native_goal_handoff'].update(action_index=3, action_source='已发出且结果不明的原生写入')
        with self.assertRaisesRegex(ValueError, 'pending operation'):
            preflight(write_only_proposal(), previous)
        local = ready('plan')
        local['native_goal_handoff'] = copy.deepcopy(previous['native_goal_handoff'])
        with self.assertRaisesRegex(ValueError, 'existing Goal write'):
            controller.goal_fallback_receipt(local)
        s = ready('plan')
        self.assertIn('preserve the unresolved native set_goal call until its result is evidenced',
                      controller.validate_transition(previous, s))
        for handoff in (
                dict(action_index=3, action_source='旧版只保存了调用事件'),
                dict(write_guard={'kind':'fresh_thread'}, action_index=3, action_source='set 调用',
                     receipt_index=4, receipt_source='返回事件记录了超时')):
            previous['native_goal_handoff'] = handoff
            local['native_goal_handoff'] = copy.deepcopy(handoff)
            local['goal_tracking_host_receipt'] = '{"status":"timeout"}'
            with self.subTest(handoff=handoff):
                with self.assertRaisesRegex(ValueError, 'pending operation'):
                    preflight(write_only_proposal(), previous)
                with self.assertRaisesRegex(ValueError, 'existing Goal write'):
                    controller.goal_fallback_receipt(local)
                self.assertFalse(begin(local)['ok'])

    def test_preflight_rejects_stale_empty_slot_in_existing_thread(self):
        previous = write_only_ready()
        previous.update(execution_begun=True, execution_receipt=begin(previous)['execution_receipt'])
        s = write_only_proposal()
        s['execution_reset_source'] = '准备重新开工'
        s['native_goal_handoff']['write_guard'].update(kind='verified_empty', source='早于原写入的空槽证据')
        with self.assertRaisesRegex(ValueError, 'write safety evidence after the prior receipt'):
            preflight(s, previous)

    def test_write_only_draft_includes_recovered_evidence_conditions(self):
        s = write_only_proposal()
        s['goals']['evidence_conditions'] = {'G1': {'C1': '使用指定来源', 'C2': '保留排序约束'}}
        s['native_goal_handoff']['objective'] = controller.host_draft(s)['aggregate']
        self.assertIn('C1：使用指定来源', s['native_goal_handoff']['objective'])
        s = write_only_ready(s)
        result = begin(s)
        self.assertTrue(result['ok'], result)
        s.update(execution_begun=True, execution_receipt=result['execution_receipt'])
        changed = copy.deepcopy(s)
        changed['goals']['evidence_conditions']['G1']['C2'] = '改变排序约束'
        self.assertIn('set_goal objective must match the confirmed acceptance criteria', controller.validate(changed))
        self.assertIn('retain recovered evidence conditions for unchanged goals',
                      controller.validate_transition(s, changed))

    def test_write_only_needs_original_active_receipt_and_timely_handoff(self):
        s = write_only_ready()
        for key, value in (
                ('goal_tracking_host_receipt', '{"status":"complete"}'),
                ('goal_tracking_host_receipt', '{}'),
                ('goal_tracking_host_receipt', '调用已发出'),
                ('goal_set_check_receipt', None),
                ('goal_tracking_host_id', 'T1'),
                ('goal_tracking_host_readback', [dict(host_id='T1', objective='由请求复制')]),
                ('host_goal_verification', 'unknown')):
            bad = copy.deepcopy(s)
            bad[key] = value
            with self.subTest(key=key, value=value):
                self.assertFalse(begin(bad)['ok'])
        for key, value in (
                ('context_id', 'T2'), ('objective', '别的目标'),
                ('action_index', 2), ('receipt_index', 5), ('receipt_source', 'set_goal 调用事件')):
            bad = copy.deepcopy(s)
            bad['native_goal_handoff'][key] = value
            with self.subTest(key=key, value=value):
                self.assertFalse(begin(bad)['ok'])
        with patch.dict('os.environ', CODEX_THREAD_ID='T2'):
            self.assertFalse(begin(s)['ok'])

    def test_write_only_resume_preserves_receipt_and_initial_plan_event(self):
        s = write_only_ready()
        s.update(execution_begun=True, execution_receipt=begin(s)['execution_receipt'])
        current = copy.deepcopy(s)
        current['plan']['steps'][0].update(status='in_progress')
        current['tracking_receipt'].update(
            index=6, source='第二次 Plan 同步事件', readback=controller.tracking_snapshot(current),
            message=controller.tracking_list(controller.tracking_snapshot(current)))
        self.assertEqual([], controller.validate(current))
        self.assertEqual([], controller.validate_transition(s, current))
        forged = copy.deepcopy(current)
        forged['goal_plan_start'].update(index=6, source=forged['tracking_receipt']['source'])
        forged['execution_receipt'] = controller.execution_receipt(forged)
        self.assertIn('preserve the original first Plan sync for the same Goal tracking',
                      controller.validate_transition(s, forged))
        forged = copy.deepcopy(current)
        forged['goal_set_check_receipt']['write_guard']['source'] = '伪造的旧会话写入证明'
        self.assertTrue(controller.validate(forged))
        proposed = write_only_proposal()
        proposed['native_goal_handoff']['write_guard']['source'] = '重开任务被误认为新会话'
        repeated = write_only_ready(proposed)
        self.assertIn('a thread with a prior set_goal cannot be treated as fresh',
                      controller.validate_transition(s, repeated))
        proposed = write_only_proposal()
        proposed['native_goal_handoff']['write_guard'].update(kind='verified_empty', source='旧空槽确认')
        repeated = write_only_ready(proposed)
        self.assertIn('new set_goal needs write safety evidence after the prior receipt',
                      controller.validate_transition(s, repeated))

    def test_active_write_only_receipt_cannot_replace_completion_evidence(self):
        s = write_only_ready()
        result = begin(s)
        s.update(phase='verification', status='complete', execution_occurred=True,
                 execution_begun=True, execution_receipt=result['execution_receipt'])
        s['goals']['evidence_map'] = {}
        errors = controller.validate(s)
        self.assertIn('goal evidence missing: G1', errors)
        self.assertIn('unfinished plan steps prevent completion: S1', errors)

    def delivered_receipt(self):
        s = write_only_ready()
        result = begin(s)
        s.update(phase='verification', status='complete', execution_occurred=True,
                 execution_begun=True, execution_receipt=result['execution_receipt'],
                 current_product='构建1', completion_evidence=dict(
                     kind='message', source='实际交付', product='构建1'),
                 host_goal_completion='pending', goal_stop_check_index=7,
                 goal_stop_context_source='同线程原目标仍归属该任务的证据')
        s['plan']['steps'][0].update(status='done', evidence='实际交付')
        tracking_fixture(s)
        s['tracking_receipt'].update(index=6, source='最终 Plan 同步')
        return s

    def test_goal_stop_uses_current_summary_permissions_and_operations(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / 'task.md'
            s = dict(self.delivered_receipt(), tracking_checks=[])
            save_presented_checkpoint(path, s, executing=True)

            def save(current, revision):
                saved = records.progress(path, dict(state=current, record_revision=revision))
                current['tracking_receipt'].update(summary=saved['summary'], revision=saved['revision'])

            save(s, 1)
            restricted = dict(copy.deepcopy(s), read_only=True)
            save(restricted, 2)
            s['tracking_receipt']['revision'] = 3
            with self.assertRaisesRegex(ValueError, 'summary Goal state is stale'):
                controller.goal_stop_check(s)
            self.assertEqual('pending', controller.route(restricted)['host_goal_completion'])
            save(s, 3)
            self.assertEqual(7, controller.goal_stop_check(s)['index'])
            paused = dict(copy.deepcopy(s), operations=[dict(
                id='O1', reference='用户暂停', status='succeeded', evidence='已暂停',
                side_effect=True, blocks_next=False, host_goal_action='pause', context_id='T1', index=7)])
            save(paused, 4)
            s['tracking_receipt']['revision'] = 5
            self.assertEqual('unavailable', controller.route(paused)['host_goal_completion'])
            with self.assertRaisesRegex(ValueError, 'summary Goal operations are stale'):
                controller.goal_stop_check(s)

    def test_stop_requires_evidence_same_goal_and_a_separate_complete_receipt(self):
        s = self.delivered_receipt()
        self.assertEqual('sync_host_goal', controller.route(s)['action'])
        for flag in ('read_only', 'scope_limited', 'local_only_read_only'):
            limited = dict(s, **{flag: True})
            self.assertEqual('complete', controller.route(limited)['action'])
            self.assertEqual('pending', controller.route(limited)['host_goal_completion'])
            with self.assertRaisesRegex(ValueError, 'current scope'):
                controller.goal_stop_check(limited)
        proof = controller.goal_stop_check(s)
        foreign = copy.deepcopy(s)
        foreign.update(read_only=True, execution_occurred=False)
        foreign['native_goal_handoff']['context_id'] = 'T2'
        with self.assertRaisesRegex(ValueError, 'current context'):
            controller.goal_stop_check(foreign)
        foreign.pop('execution_begun')
        with self.assertRaisesRegex(ValueError, 'business completion'):
            controller.goal_stop_check(foreign)
        replaced = copy.deepcopy(s)
        replaced['operations'] = [dict(id='O2', reference='实际替换', status='succeeded',
                                       evidence='已替换', side_effect=True, blocks_next=False,
                                       host_goal_action='replace', context_id='T1', index=7)]
        with self.assertRaisesRegex(ValueError, 'same current goal'):
            controller.goal_stop_check(replaced)
        replaced['status'] = 'continue'
        replaced['phase'] = 'execution'
        self.assertIn('receipt_only Goal has changed; resolve its status before any further action',
                      controller.validate(replaced))
        lost = copy.deepcopy(replaced)
        lost['operations'][0].pop('host_goal_action')
        self.assertIn('retain the recorded Goal operation and result: O2',
                      controller.validate_transition(replaced, lost))
        lost.pop('operations')
        self.assertIn('retain the recorded Goal operation and result: O2',
                      controller.validate_transition(replaced, lost))
        deleted = copy.deepcopy(s)
        deleted.update(goal_deleted_source='用户删除原生目标', host_goal_completion='unavailable')
        self.assertEqual([], controller.validate(deleted))
        s.update(goal_stop_check_receipt=proof, host_goal_completion='complete')
        self.assertTrue(controller.validate(s))
        s['native_goal_stop_receipt'] = dict(context_id='T1', action_source='实际 stop 调用',
                                             receipt_source='实际 stop 返回', action_index=8,
                                             receipt_index=9, result={'status':'complete'})
        self.assertEqual([], controller.validate(s))
        self.assertEqual('complete', controller.route(s)['host_goal_completion'])
        after = dict(s, goal_deleted_source='完成后用户删除')
        self.assertEqual([], controller.validate_transition(s, after))
        self.assertEqual('unavailable', controller.route(after).get('host_goal_completion'), controller.validate(after))
        reverted = copy.deepcopy(s)
        reverted['host_goal_completion'] = 'pending'
        reverted.pop('native_goal_stop_receipt')
        reverted.pop('goal_stop_check_receipt')
        self.assertIn('preserve the completed native Goal and its stop receipt',
                      controller.validate_transition(s, reverted))
        s['native_goal_stop_receipt']['result'] = {'status':'unknown'}
        self.assertIn('host Goal completion requires a matching successful stop_goal receipt',
                      controller.validate(s))

    def test_superseded_write_only_goal_remains_history_for_readonly_acceptance(self):
        s = write_only_ready()
        result = begin(s)
        s.update(execution_begun=True, execution_receipt=result['execution_receipt'])
        s['plan']['steps'][0].update(status='done', evidence='已交付')
        tracking_fixture(s)
        previous = copy.deepcopy(s)
        s.update(phase='review', read_only=True, execution_occurred=True,
                 prior_execution_authorization=result['execution_receipt'],
                 host_goal_sync='unavailable', goal_revision='用户澄清',
                 superseded_goals=[dict(local_goal_id=s['goals']['local_goal_id'],
                                         objective=s['native_goal_handoff']['objective'],
                                         source='用户澄清', superseded_by='新范围')],
                 impact_review={'reason': '仅验收既有产物', 'retained': ['plan', 'execution', 'subagents']})
        s['goals']['included'][0].update(criterion='新验收口径', meaning_revision='用户澄清')
        s['goal_scope_baseline']['included'] = copy.deepcopy(s['goals']['included'])
        s['gates'].update(goals='确认新范围', execution='仅按新范围验收既有结果')
        tracking_fixture(s)
        self.assertEqual([], controller.validate(s))
        self.assertEqual([], controller.validate_transition(previous, s))
        deleted = copy.deepcopy(s)
        deleted['goal_deleted_source'] = '同时删除了原生 Goal'
        self.assertEqual([], controller.validate(deleted))
        self.assertEqual([], controller.validate_transition(previous, deleted))
        changed = copy.deepcopy(s)
        changed['native_goal_handoff']['receipt_source'] = '被替换的成功回执事件'
        self.assertTrue(controller.validate(changed))
        s['read_only'] = False
        self.assertTrue(controller.validate(s))

    def test_requested_goal_fallback_needs_permission_and_keeps_proof(self):
        s = ready('plan')
        s['native_goal_request_source'] = '用户要求使用原生 Goal'
        self.assertFalse(begin(s)['ok'])
        s['goal_fallback_authorization_source'] = '用户允许核实不可用后转接'
        s['goal_fallback_receipt'] = controller.goal_fallback_receipt(s)
        result = begin(s)
        self.assertTrue(result['ok'], result)
        delayed = copy.deepcopy(s)
        delayed['tracking_transfer']['transfer_index'] = 5
        delayed['tracking_receipt']['index'] = 6
        self.assertFalse(begin(delayed)['ok'])
        s.update(execution_begun=True, execution_receipt=result['execution_receipt'])
        del s['goal_fallback_receipt']
        self.assertIn('execution_receipt does not match current authorization', controller.validate(s))

    def test_dual_needs_both_receipts_and_actual_success(self):
        s = host_ready()
        s['tracking_receipt'].update(tool_receipt={}, success=True)
        self.assertTrue(begin(s)['ok'], begin(s))
        for key in ('goal_tracking_host_receipt', 'tracking_receipt', 'plan_tracking_mode'):
            bad = copy.deepcopy(s)
            del bad[key]
            self.assertFalse(begin(bad)['ok'], key)
        for event in (dict(tool_receipt={}), dict(tool_receipt='{}'),
                      dict(tool_receipt='失败事件', success=False)):
            bad = host_ready()
            bad['tracking_receipt'].update(event)
            self.assertFalse(begin(bad)['ok'])
        s['tracking_checks'] = []
        self.assertFalse(begin(s)['ok'])

    def test_summary_with_native_goal_or_plan_or_both(self):
        for s in (host_ready(), host_ready('markdown'), ready('markdown')):
            with self.subTest(goal=s['goal_tracking_mode'], plan=s['plan_tracking_mode']), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp).resolve() / 'task.md'
                if s['goal_tracking_mode'] == 'markdown':
                    s.update(plan_tracking_mode='plan')
                    s['tracking_transfer']['to_plan'] = 'plan'
                    tracking_fixture(s)
                elif s['plan_tracking_mode'] == 'plan':
                    s['tracking_checks'] = []
                save_presented_checkpoint(path, s)
                s['tracking_receipt'].update(records.progress(path, dict(record_revision=1, state=s)))
                self.assertTrue(begin(s)['ok'], begin(s))
                path.write_text(path.read_text().replace('- [ ] S1', '- [x] S1'))
                self.assertFalse(begin(s)['ok'])

    def test_plan_only_fallback_preserves_host_authorization(self):
        old = host_ready()
        old.update(execution_begun=True, execution_receipt=begin(old)['execution_receipt'])
        s = host_ready('conversation')
        s.update(execution_reset_source='计划工具不可用')
        result = controller.begin_execution(s, old)
        self.assertTrue(result['ok'], result)
        del s['goal_tracking_confirmation_source']
        self.assertFalse(begin(s)['ok'])

    def test_user_deleted_goal_requires_fresh_request(self):
        s = host_ready()
        s.update(goal_deleted_source='用户删除')
        self.assertFalse(begin(s)['ok'])
        s.update(goal_recreate_source='用户要求重新创建')
        self.assertTrue(begin(s)['ok'], begin(s))
        prior = ready('plan')
        prior.update(goal_deleted_source='用户删除')
        self.assertTrue(begin(prior)['ok'], begin(prior))
        bad = copy.deepcopy(prior)
        del bad['goal_deleted_source']
        self.assertIn('preserve user deletion across recovery', controller.validate_transition(prior, bad))

    def test_second_deletion_invalidates_old_recreation_even_after_local_resume(self):
        old = host_ready()
        old.update(goal_deleted_source='删除1', goal_recreate_source='重建1')
        old.update(execution_begun=True, execution_receipt=begin(old)['execution_receipt'])
        local = ready('plan')
        local.update(goal_deleted_source='删除2', goal_recreate_history=['重建1'], execution_reset_source='转本地')
        started = controller.begin_execution(local, old)
        self.assertTrue(started['ok'], started)
        local.update(execution_begun=True, execution_receipt=started['execution_receipt'])
        current = host_ready()
        current.update(goal_deleted_source='删除2', goal_recreate_source='重建1',
                       goal_recreate_history=['重建1'], execution_reset_source='恢复宿主')
        self.assertFalse(controller.begin_execution(current, local)['ok'])
        current.update(goal_recreate_source='重建2')
        result = controller.begin_execution(current, local)
        self.assertTrue(result['ok'], result)
        del current['goal_recreate_history']
        self.assertFalse(controller.begin_execution(current, local)['ok'])

    def test_legacy_host_adds_plan_with_existing_authorization(self):
        current = host_ready()
        old = copy.deepcopy(current)
        for key in ('plan_tracking_mode', 'tracking_checks', 'tracking_receipt'):
            del old[key]
        old.update(execution_begun=True, execution_receipt=controller.execution_receipt(old))
        self.assertEqual([], controller.validate_previous(old))
        current.update(execution_reset_source='补充计划')
        result = controller.begin_execution(current, old)
        self.assertTrue(result['ok'], result)
        del old['goals']['local_goal_id']
        old['execution_receipt'] = controller.execution_receipt(old)
        result = controller.begin_execution(current, old)
        self.assertTrue(result['ok'], result)
        current['goal_tracking_host_receipt'] = '不同目标回执'
        self.assertFalse(controller.begin_execution(current, old)['ok'])

    def test_legacy_local_transfer_keeps_carrier_or_restores_native_plan(self):
        for mode in ('conversation', 'markdown'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                current = ready(mode)
                if mode == 'markdown':
                    path = Path(tmp).resolve() / 'task.md'
                    save_presented_checkpoint(path, current)
                    current['tracking_receipt'].update(records.progress(path, dict(record_revision=1, state=current)))
                old = copy.deepcopy(current)
                del old['goal_fallback_receipt'], old['goal_fallback_check_index']
                del old['tracking_checks'][0]['goal_evidence']
                del old['plan_tracking_mode'], old['tracking_transfer']['from_plan'], old['tracking_transfer']['to_plan']
                old.update(execution_begun=True, execution_receipt=controller.execution_receipt(old))
                self.assertEqual([], controller.validate_previous(old))
                current.update(execution_reset_source='重新核实能力')
                result = controller.begin_execution(current, old)
                self.assertTrue(result['ok'], result)
                current.update(plan_tracking_mode='plan')
                current['tracking_transfer'].update(from_mode=mode, from_plan=mode, to_plan='plan')
                tracking_fixture(current)
                if mode == 'markdown':
                    current['tracking_receipt'].update(summary=str(path), revision=2)
                self.assertFalse(controller.begin_execution(current, old)['ok'])
                current['tracking_transfer'].update(notice='核实计划工具恢复，保留原目标和进度')
                if mode == 'markdown':
                    current['tracking_receipt'].update(records.progress(path, dict(record_revision=2, state=current)))
                result = controller.begin_execution(current, old)
                self.assertTrue(result['ok'], result)

    def test_conversation_goal_requires_message_during_native_plan_updates(self):
        s = ready('plan')
        s.update(execution_begun=True, execution_receipt=begin(s)['execution_receipt'])
        s['plan']['steps'][0]['status'] = 'in_progress'
        tracking_fixture(s)
        self.assertEqual([], controller.validate(s))
        del s['tracking_receipt']['message']
        self.assertTrue(controller.validate(s))

    def test_no_jump_or_backfilled_checks(self):
        for mode in ('plan', 'conversation'):
            s = ready(mode)
            self.assertTrue(begin(s)['ok'], begin(s))
            for key in ('tracking_checks', 'tracking_receipt'):
                bad = copy.deepcopy(s)
                del bad[key]
                self.assertFalse(begin(bad)['ok'])
            for result in ('available', 'unknown', 'missing_permission', 'invalid_parameters'):
                bad = copy.deepcopy(s)
                bad['tracking_checks'][0]['result'] = result
                self.assertFalse(begin(bad)['ok'])
            bad = copy.deepcopy(s)
            del bad['tracking_receipt']['tool_receipt' if mode == 'plan' else 'message']
            self.assertFalse(begin(bad)['ok'])
        for index in (0, 1, 2):
            s = ready('conversation')
            del s['tracking_checks'][index]
            self.assertFalse(begin(s)['ok'])
        s = ready('conversation')
        s['tracking_checks'][1]['index'] = 3
        self.assertFalse(begin(s)['ok'])
        s['tracking_checks'][1]['index'] = 0
        s['tracking_checks'][2]['index'] = s['tracking_transfer']['notice_index']
        self.assertFalse(begin(s)['ok'])

    def test_historical_checks_cannot_be_partially_dropped(self):
        for mode in ('plan', 'conversation'):
            old = ready(mode)
            del old['goal_fallback_receipt'], old['goal_fallback_check_index']
            del old['tracking_checks'][0]['goal_evidence']
            old['goal_tracking_mode'] = mode
            del old['plan_tracking_mode']
            old['tracking_transfer'].update(to_mode=mode)
            for key in ('from_plan', 'to_plan'):
                del old['tracking_transfer'][key]
            old['tracking_checks'] = old['tracking_checks'][:1] if mode == 'plan' else old['tracking_checks']
            old.update(execution_begun=True, execution_receipt=controller.execution_receipt(old))
            self.assertEqual([], controller.validate_previous(old))
            for key in ('tracking_receipt', 'tracking_checks'):
                broken = copy.deepcopy(old)
                del broken[key]
                self.assertTrue(controller.validate_previous(broken))
            old['tracking_transfer']['lossless'] = False
            self.assertTrue(controller.validate_previous(old))

    def test_legacy_receipt_only_valid_as_history(self):
        old = ready('plan')
        old.update(execution_begun=True, execution_receipt=begin(old)['execution_receipt'])
        del old['tracking_receipt'], old['tracking_checks'], old['plan_tracking_mode']
        del old['goal_fallback_receipt'], old['goal_fallback_check_index']
        old['goal_tracking_mode'] = 'plan'
        old['tracking_transfer'].update(to_mode='plan')
        old['execution_receipt'] = controller.execution_receipt(old)
        self.assertTrue(controller.validate(old))
        self.assertEqual([], controller.validate_previous(old))
        current = ready('conversation')
        current.update(execution_reset_source='经核实计划工具已不可用', goal_tracking_source='对话内接续')
        current['tracking_transfer'].update(from_mode='plan', notice='已说明改用对话')
        result = controller.begin_execution(current, old)
        self.assertTrue(result['ok'], result)
        del current['tracking_checks']
        self.assertFalse(controller.begin_execution(current, old)['ok'])

    def test_plan_requires_display_and_new_update_event(self):
        s = ready('plan')
        missing = copy.deepcopy(s)
        del missing['tracking_receipt']['message']
        self.assertFalse(begin(missing)['ok'])
        s.update(execution_begun=True, execution_receipt=begin(s)['execution_receipt'])
        current = copy.deepcopy(s)
        current['plan']['steps'][0]['status'] = 'in_progress'
        current['tracking_receipt']['readback'] = controller.tracking_snapshot(current)
        self.assertIn('changed progress requires a newer tracking event and source',
                      controller.validate_transition(s, current))
        tracking_fixture(current)
        self.assertEqual([], controller.validate_transition(s, current))

    def test_stale_progress_and_changed_targets(self):
        for mode in ('plan', 'conversation'):
            s = ready(mode)
            s['plan']['steps'][0].update(status='in_progress')
            self.assertTrue(controller.validate_goal_tracking(s))
            tracking_fixture(s)
            self.assertFalse(controller.validate_goal_tracking(s))
            s['goals']['included'][0]['criterion'] += '另一个条件'
            self.assertTrue(controller.validate_goal_tracking(s))

    def test_markdown_round_trip_and_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / 'task.md'
            s = ready('markdown')
            save_presented_checkpoint(path, s)
            self.assertFalse(begin(s)['ok'])
            with self.assertRaisesRegex(ValueError, 'task_id'):
                records.progress(path, dict(record_revision=1, state=dict(s, task_id='other')))
            revision = 1
            for status in ('pending', 'in_progress', 'blocked', 'in_progress', 'done'):
                previous = copy.deepcopy(s)
                step = s['plan']['steps'][0]
                step.update(status=status)
                step.pop('reason', None)
                if status == 'blocked':
                    step['reason'] = '等待数据'
                if status == 'done':
                    step['evidence'] = '导出回执'
                request = dict(record_revision=revision, state=s)
                cmd = [sys.executable, str(SCRIPT.with_name('discussion_record.py')), 'progress',
                       '--project', str(path.parent), '--summary', path.name, '--request', '-']
                result = subprocess.run(cmd, input=json.dumps(request), capture_output=True, text=True)
                self.assertEqual(0, result.returncode, result.stdout)
                receipt = json.loads(result.stdout)
                if revision > 1:
                    self.assertTrue(controller.check_live_progress(s))
                revision += 1
                s['tracking_receipt'] = dict(receipt, mode='markdown', index=revision + 2, source=f'写入读回 #{revision}')
                if status == 'pending':
                    s['goal_plan_start'] = dict(index=revision + 2, source=s['tracking_receipt']['source'], notice_index=2)
                    self.assertFalse(begin(s)['ok'])
                s['tracking_receipt']['message'] = receipt['checklist']
                if status == 'pending':
                    started = begin(s)
                    self.assertTrue(started['ok'], started)
                    s.update(execution_begun=True, execution_receipt=started['execution_receipt'])
                    self.assertEqual('repair_state', controller.route(s)['action'])
                    saved = records.progress(path, dict(record_revision=revision, state=s))
                    revision = saved['revision']
                    s['tracking_receipt'].update(saved)
                    invalid = copy.deepcopy(s)
                    invalid['plan']['steps'][0].update(status='done', evidence='越过开始')
                    before = path.read_bytes()
                    with self.assertRaisesRegex(ValueError, 'only from in_progress'):
                        records.progress(path, dict(record_revision=revision, state=invalid))
                    invalid['plan'].pop('evidence')
                    with self.assertRaisesRegex(ValueError, 'presented plan'):
                        records.progress(path, dict(record_revision=revision, state=invalid))
                    invalid['plan']['evidence'] = '不同来源'
                    with self.assertRaisesRegex(ValueError, 'plan_revision_source'):
                        records.progress(path, dict(record_revision=revision, state=invalid))
                    self.assertEqual(before, path.read_bytes())
                else:
                    self.assertEqual([], controller.validate_transition(previous, s))
                expected = {'pending': 'start_step', 'in_progress': 'continue_step',
                            'blocked': 'step_blocked', 'done': 'steps_complete'}
                self.assertEqual(expected[status], controller.route(s)['action'])
                self.assertEqual([], controller.check_live_progress(s))
                self.assertEqual([], controller.validate_goal_tracking(s))
                text = path.read_text()
                self.assertEqual(1, text.partition(records.START)[0].count('## 执行进度'))
                self.assertEqual(s['plan']['steps'], records.parse_record(text)['progress']['steps'])
                with self.assertRaises(ValueError):
                    records.progress(path, request)
            self.assertEqual([path], list(path.parent.glob('*.md')))
            self.assertIn('- [x] S1', text)
            self.assertFalse(controller.check_live_progress(s))
            with self.assertRaisesRegex(ValueError, 'completed plan step'):
                records.progress(path, dict(record_revision=revision, state=ready('markdown')))
            edited = copy.deepcopy(s)
            edited['plan']['steps'][0]['evidence'] = '补充回执'
            with self.assertRaisesRegex(ValueError, 'plan_revision_source'):
                records.progress(path, dict(record_revision=revision, state=edited))
            self.assertEqual(text, path.read_text())
            edited['plan_revision_source'] = '核实新证据'
            records.progress(path, dict(record_revision=revision, state=edited))
            revision += 1
            text = path.read_text()
            self.assertEqual('导出回执', records.parse_record(text)['progress_history'][0]['previous']['evidence'])
            s = edited
            s['tracking_receipt'].update(revision=revision, readback=controller.tracking_snapshot(s))
            self.assertEqual([], controller.check_live_progress(s))
            path.write_text(text.replace('- [x] S1', '- [ ] S1'))
            self.assertTrue(controller.check_live_progress(s))
            self.assertEqual('repair_state', controller.route(s)['action'])
            with self.assertRaises(ValueError):
                records.progress(path, dict(record_revision=revision, state=s))
