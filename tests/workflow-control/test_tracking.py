import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_workflow_control import (SCRIPT, before_execution_confirmation, controller,
                                   state, tracking_fixture)
import discussion_record as records


def ready(mode):
    s = state(phase='execution', decisions=[], plan={'presented': True, 'evidence': '计划'},
              goals={'presented': True, 'evidence': '目标'}, goal_tracking_mode=mode,
              gates=dict(plan='认可计划', goals='认可目标', execution='执行', subagents='不开启'))
    s['plan']['steps'] = [dict(id='S1', action='导出', status='pending')]
    s['execution_scope']['allowed_actions'] = ['导出']
    s.pop('execution_begun')
    s.pop('execution_receipt')
    s.pop('goal_tracking_confirmation_source')
    s['tracking_transfer'] = dict(from_mode='host', to_mode=mode, reason='restricted',
                                  notice='已说明转接', notice_index=1, transfer_index=2,
                                  preserved_state='原映射和进度', lossless=True, conflicts=[])
    tracking_fixture(s)
    return s


def begin(s):
    return controller.begin_execution(s, before_execution_confirmation(s))


class TrackingTests(unittest.TestCase):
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
        s['tracking_checks'][2]['index'] = 1
        self.assertFalse(begin(s)['ok'])

    def test_legacy_receipt_only_valid_as_history(self):
        old = ready('plan')
        old.update(execution_begun=True, execution_receipt=begin(old)['execution_receipt'])
        del old['tracking_receipt'], old['tracking_checks']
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
            records.initialize(path, dict(task_id='task-a', goal='交付报表', confirmation_source=dict(
                question='交付报表？', answer='确认', confirmed_goal='交付报表')))
            s = ready('markdown')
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
                s['tracking_receipt'] = dict(receipt, mode='markdown', index=revision, source=f'写入读回 #{revision}')
                if status == 'pending':
                    self.assertFalse(begin(s)['ok'])
                s['tracking_receipt']['message'] = receipt['checklist']
                if status == 'pending':
                    started = begin(s)
                    self.assertTrue(started['ok'], started)
                    s.update(execution_begun=True, execution_receipt=started['execution_receipt'])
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
                self.assertEqual(1, text.count('## 执行进度'))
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
