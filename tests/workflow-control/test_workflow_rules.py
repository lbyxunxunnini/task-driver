"""Differential tests for the optional rule projection and legacy CLI."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import test_discussion_record as records
import test_workflow_control as control
import workflow_rules as rules


def cli(script, *argv, payload=None, expected=0):
    run = subprocess.run([sys.executable, '-B', str(script), *argv],
                         input=json.dumps(payload), text=True, capture_output=True)
    if run.returncode != expected:
        raise AssertionError((run.stderr, run.stdout[:500]))
    return json.loads(run.stdout)


class RuleTests(unittest.TestCase):
    def setUp(self):
        self.args = argparse.Namespace(rules=True, rules_extra=[], rules_held=None, rules_refresh=False)
        self.doc = rules.load(self.args)
        self.text = rules.DOCUMENT.read_text(encoding='utf-8')

    def test_original_order_and_coverage(self):
        self.assertEqual(hashlib.sha256(self.text.encode()).hexdigest(), rules.EDITION)
        self.assertEqual(set(self.doc['sections']), rules.ALL)
        self.assertEqual(''.join(self.doc['sections'].values()), self.text)
        groups = set().union(*(v for k, v in rules.GROUPS.items() if k != 'full'))
        self.assertEqual(groups, rules.ALL)
        for section in self.doc['sections'].values():
            self.assertEqual(section.count('```') % 2, 0)

    def test_action_and_event_union(self):
        s = dict(phase='discussion', status='blocked', interruptions=[{}], operations=[{}])
        needed = rules.select('next', {'action': 'present_plan'}, s)
        self.assertTrue({2, 6, 7, 8, 9, 10, 11, 12, 14, 15, 16, 17} <= needed)
        self.assertIn(8, rules.select('next', {'action':'continue_analysis'}, {'phase':'analysis'}))
        r = cli(rules.__file__, 'intake', 'interrupt', 'recover')
        self.assertTrue({3, 5, 15, 16} <= set(r['included']))

    def test_full_fallback_for_drift_bad_index_and_unknowns(self):
        self.args.rules_held = rules.EDITION + ':1,3,4'
        with patch.object(rules, 'STARTS', ('missing',)):
            self.assertEqual(rules.load(self.args)['full'], self.text)
        with patch.object(rules, 'EDITION', 'old'):
            self.assertEqual(rules.load(self.args)['full'], self.text)
        for action, phase in [('future', 'planning'), ('start_step', 'future')]:
            needed = rules.select('next', {'action':action}, {'phase':phase})
            self.assertEqual(rules.project(self.doc, self.args, needed)['content'], self.text)

    def test_reuse_is_explicit_and_scoped_to_edition(self):
        group = rules.GROUPS['intake']
        first = rules.project(self.doc, self.args, group)
        self.assertEqual(first['included'], [1, 3, 4])
        self.args.rules_held = first['reuse']
        self.assertFalse(rules.project(self.doc, self.args, group)['content'])
        self.args.rules_extra = ['interrupt', 'blocked']
        extra = rules.project(self.doc, self.args, group)
        self.assertTrue({11, 15, 16} <= set(extra['included']))
        self.assertNotIn(3, extra['included'])
        for held in [None, 'old:1,3,4', rules.EDITION + ':1,3,unknown']:
            self.args.rules_held = held
            self.assertIn(3, rules.project(self.doc, self.args, group)['included'])

    def test_legacy_cli_equality(self):
        s = control.state(phase='execution', decisions=[],
                          plan={'presented': True, 'evidence':'计划消息'},
                          goals={'presented': True, 'evidence':'目标消息'},
                          gates={'plan':'计划确认','goals':'目标确认','execution':'执行确认'})
        s['plan']['steps'][0].update(status='pending', evidence=None)
        s['execution_begun'] = False
        s.pop('execution_receipt', None)
        for mode, payload, status in [
                ('intake', {'goal':'导出报告'}, 0), ('next', control.state(decisions=[]), 0),
                ('check', control.state(), 0),
                ('begin', {'previous':control.before_execution_confirmation(s),'state':s}, 0),
                ('final', {'state':control.state(),'draft_reply':'无依据'}, 1)]:
            with self.subTest(mode=mode):
                args = [control.SCRIPT, mode, '--state', '-']
                original = cli(*args, payload=payload, expected=status)
                result = cli(*args, '--rules', payload=payload, expected=status)
                self.assertTrue(result.pop('workflow_rules')['content'])
                self.assertEqual(original, result)
                if mode == 'begin':
                    self.assertTrue(result['execution_receipt'])

    def test_record_cli_does_not_persist_rules(self):
        case = records.DiscussionRecordTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        script = records.record.__file__
        flags = ['--project', str(case.root), '--summary', case.summary.name]
        original = cli(script, 'inspect', *flags)
        guided = cli(script, 'inspect', *flags, '--rules')
        token = guided.pop('workflow_rules')['reuse']
        self.assertEqual(guided, original)
        expected = case.prepare()
        data = case.summary.read_bytes()
        case.summary.write_text(case.original)
        coverage = cli(script, 'prepare', *flags, '--request', '-', '--rules-held', token, payload=case.request)
        self.assertFalse(coverage['saved'])
        request = dict(case.request, patch=dict(case.request['patch'], discussion_coverage={
            'scope_sha256': coverage['coverage_scope_sha256'],
            'source': case.request['turn']['id'],
            'findings': '测试中逐项比对了当前要求、来源、做法和验法'}))
        actual = cli(script, 'prepare', *flags, '--request', '-', '--rules-held', token, payload=request)
        actual.pop('workflow_rules')
        self.assertEqual(actual, expected)
        self.assertEqual(case.summary.read_bytes(), data)
        review = case.review(actual)
        guided = cli(script, 'finalize', *flags, '--review', '-', '--rules', payload=review)
        guided.pop('workflow_rules')
        self.assertEqual(guided, cli(script, 'finalize', *flags, '--review', '-', payload=review))

    def test_missing_document_before_write(self):
        with tempfile.TemporaryDirectory() as root:
            scripts = Path(root) / 'scripts'
            scripts.mkdir()
            for name in ('workflow_control.py', 'discussion_record.py', 'workflow_rules.py'):
                shutil.copyfile(control.SCRIPT.parent / name, scripts / name)
            payload = {'goal':'报告','confirmation_source':{'question':'报告？','answer':'对','confirmed_goal':'报告'}}
            args = [scripts/'discussion_record.py','initialize','--project',root,'--summary','task.md','--request','-']
            self.assertFalse(cli(*args,'--rules',payload=payload,expected=1)['ok'])
            self.assertFalse((Path(root)/'task.md').exists())
            self.assertTrue(cli(*args,payload=payload)['ok'])

    def test_operation_and_interruption_text_is_reachable(self):
        for groups in [('execution', 'operation'), ('discussion', 'recover', 'operation', 'blocked')]:
            text = cli(rules.__file__, *groups)['content']
            self.assertIn('同一操作必须沿用原标识及引用', text)
            self.assertIn('查明后继续或重试仍必须有有效授权', text)
            self.assertIn('next_dependency_evidence', text)
        text = cli(rules.__file__, 'execution', 'interrupt')['content']
        for phrase in ('return_to_main', 'semantic_review', 'resume_point', 'side_effect'):
            self.assertIn(phrase, text)

    def test_both_incremental_forms_include_recovery_before_and_after(self):
        old = control.RecoveryAndToolWaitTests().waiting()
        patch_data = {'changes': [{'path': ['next_action'], 'value': '核实原查询'}]}
        args = [control.SCRIPT, 'check', '--state', '-', '--rules']
        inline = cli(*args, payload=dict(patch_data, previous=old))
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'state.json'
            path.write_text(json.dumps(old))
            self.assertEqual(inline, cli(*args, '--previous-state', str(path), payload=patch_data))
        self.assertIn(5, inline['workflow_rules']['included'])
        self.args.mode = 'next'
        result = rules.attach(self.doc, self.args, {'action':'continue_analysis'},
                              {'phase':'analysis'}, {'phase':'discussion','interruptions':[{}]})
        self.assertTrue({12, 15, 16} <= set(result['workflow_rules']['included']))

    def test_exception_paths_keep_failure_and_full_reference(self):
        for args in [
                [control.SCRIPT, 'next', '--json', '{"changes":{}}'],
                [control.SCRIPT, 'record-check', '--project','.', '--summary','missing.md',
                 '--turn-id','id','--answer','x'],
                [records.record.__file__, 'inspect','--project','.', '--summary','missing.md']]:
            old = cli(*args, expected=1)
            guided = cli(*args, '--rules', expected=1)
            self.assertEqual(guided.pop('workflow_rules')['content'], self.text)
            self.assertEqual(old, guided)

    def test_standalone_and_module_help(self):
        with tempfile.TemporaryDirectory() as root:
            script = Path(root) / 'workflow_control.py'
            shutil.copyfile(control.SCRIPT, script)
            for cmd in ([str(script)], ['-m', 'scripts.workflow_control']):
                subprocess.run([sys.executable, '-B', *cmd, '--help'], check=True,
                               cwd=control.SCRIPT.parents[1], capture_output=True)

    def test_unreadable_rules_cannot_modify_existing_summary(self):
        case = records.DiscussionRecordTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        scripts = case.root / 'scripts'
        scripts.mkdir()
        for name in ('workflow_control.py', 'discussion_record.py', 'workflow_rules.py'):
            shutil.copyfile(control.SCRIPT.parent / name, scripts / name)
        doc = case.root / 'references' / rules.DOCUMENT.name
        doc.parent.mkdir()
        original = case.summary.read_bytes()
        for content in [None, b'', b'\xff']:
            if content is not None:
                doc.write_bytes(content)
            response = cli(scripts / 'discussion_record.py', 'prepare', '--rules', '--project',
                           str(case.root), '--summary', case.summary.name, '--request', '-',
                           payload=case.request, expected=1)
            self.assertFalse(response['ok'])
            self.assertEqual(case.summary.read_bytes(), original)

    def test_truncated_prefix_cannot_supply_new_reuse_value(self):
        command = [sys.executable, '-B', str(rules.__file__), 'discussion', 'interrupt', 'operation']
        raw = subprocess.check_output(command, text=True)
        self.assertNotIn('"reuse":', raw[:raw.index('side_effect')])
        result = json.loads(raw)
        self.assertGreater(raw.index('"reuse":'), raw.rindex('跨轮状态核对'))
        self.assertEqual(cli(rules.__file__, 'full')['content'], self.text)
        self.assertIn('resume_point', result['content'])

    def test_refresh_ignores_held_and_drops_unread_sections(self):
        script = rules.__file__
        groups = ['execution', 'recover']
        expected = cli(script, *groups)
        old = cli(script, *groups, 'intake')['reuse']
        self.assertEqual(cli(script, *groups, '--rules-held', old)['content'], '')
        refreshed = cli(script, *groups, '--rules-held', old, '--rules-refresh')
        self.assertEqual(refreshed, expected)
        self.assertEqual(refreshed['included'], refreshed['required'])
        self.assertIn('side_effect', refreshed['content'])
        later = cli(script, *groups, 'intake', '--rules-held', refreshed['reuse'])
        self.assertEqual(later['included'], [3])
        full = cli(script, 'full', '--rules-refresh', '--rules-held', old)
        self.assertEqual(full['content'], self.text)
        self.assertNotIn('reuse', full)

    def test_refresh_alone_enables_checked_output_and_preserves_extra_groups(self):
        args = [control.SCRIPT, 'intake', '--json', '{}']
        self.assertEqual(cli(*args, '--rules-refresh'), cli(*args, '--rules'))
        expected = cli(*args, '--rules', '--rules-extra', 'recover')
        self.assertIn(5, expected['workflow_rules']['included'])
        actual = cli(*args, '--rules-refresh', '--rules-extra', 'recover',
                     '--rules-held', expected['workflow_rules']['reuse'])
        self.assertEqual(actual, expected)

    def test_record_refresh_preserves_inspection_and_summary(self):
        case = records.DiscussionRecordTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        args = [records.record.__file__, 'inspect', '--project', str(case.root),
                '--summary', case.summary.name]
        before = case.summary.read_bytes()
        expected = cli(*args, '--rules')
        token = expected['workflow_rules']['reuse']
        self.assertTrue(expected['workflow_rules']['content'])
        self.assertEqual(cli(*args, '--rules-held', token, '--rules-refresh'), expected)
        self.assertEqual(case.summary.read_bytes(), before)

    def test_refresh_mixed_event_example(self):
        groups = ['discussion', 'recover', 'interrupt', 'operation']
        first = cli(rules.__file__, *groups, '--rules-refresh')
        self.assertTrue({5, 12, 15, 16} <= set(first['included']))
        again = cli(rules.__file__, 'discussion', 'recover', '--rules-held', first['reuse'],
                    '--rules-refresh', '--rules-extra', 'interrupt', '--rules-extra', 'operation')
        self.assertEqual(again, first)

    def test_record_repairs_keep_errors_and_never_write(self):
        case = records.DiscussionRecordTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        flags = ['--project', str(case.root), '--summary', case.summary.name]
        preview = case.prepare()
        before = case.summary.read_bytes()
        script = records.record.__file__
        held = cli(script, 'inspect', *flags, '--rules')['workflow_rules']['reuse']
        for payload, field in [
                (dict(case.review(preview), draft_sha256='stale'), 'draft_sha256'),
                (dict(case.review(preview), semantic_review=None), 'semantic_review')]:
            with self.subTest(field=field):
                args = [script, 'finalize', *flags, '--review', '-']
                original = cli(*args, payload=payload, expected=1)
                for extra in [['--rules-held', held], ['--rules-held', held, '--rules-refresh']]:
                    response = cli(*args, *extra, payload=payload, expected=1)
                    part = response.pop('workflow_rules')
                    self.assertEqual(response, original)
                    self.assertFalse(response['ok'])
                    self.assertEqual(part['mode'], 'sections')
                    self.assertIn(field, part['repair_hint'])
                    self.assertIn(2, part['required'])
                    if '--rules-refresh' in extra:
                        self.assertIn('完整 `draft_reply`', part['content'])
                    else:
                        self.assertEqual(part['content'], '')
                    self.assertEqual(case.summary.read_bytes(), before)
        for request in (case.request, dict(case.request, readback='unknown')):
            failed = cli(script, 'prepare', *flags, '--request', '-', '--rules', payload=request, expected=1)
            self.assertEqual(failed['workflow_rules']['content'], self.text)
        self.assertEqual(case.summary.read_bytes(), before)
        # A changed record between preview and finalization may reflect concurrent edits.
        review = case.review(preview)
        case.summary.write_bytes(before + b'\n')
        response = cli(script, 'finalize', *flags, '--review', '-', '--rules-held', held,
                       payload=review, expected=1)
        self.assertEqual(response['workflow_rules']['content'], self.text)

    def test_begin_authorization_failure_stays_blocked(self):
        state = control.state(phase='execution', decisions=[],
                              plan={'presented': True, 'evidence':'计划'},
                              goals={'presented': True, 'evidence':'目标'},
                              gates={'plan':'确认','goals':'确认','execution':'执行许可'})
        state['plan']['steps'][0].update(status='pending', evidence=None)
        state['execution_begun'] = False
        state.pop('execution_receipt', None)
        previous = control.before_execution_confirmation(state)
        auth = state['authorization_evidence'].copy()
        del state['authorization_evidence']['execution']
        payload = dict(previous=previous, state=state)
        args = [control.SCRIPT, 'begin', '--state', '-']
        old = cli(*args, payload=payload, expected=1)
        result = cli(*args, '--rules', payload=payload, expected=1)
        projected = result.pop('workflow_rules')
        self.assertEqual(result, old)
        self.assertNotIn('execution_receipt', result)
        self.assertEqual(result['action'], 'repair_state')
        self.assertIn('authorization_evidence', projected['repair_hint'])
        self.assertIn('首次 `begin`', projected['content'])
        for changes in ({'next_action': ''}, {'operations': False}):
            bad = dict(payload, previous=dict(previous, **changes))
            response = cli(*args, '--rules', payload=bad, expected=1)
            self.assertEqual(response['workflow_rules']['mode'], 'full')
        for evidence in ({'execution': auth['execution']}, {'unexpected': {}}):
            invalid = dict(payload, state=dict(state, authorization_evidence=evidence))
            failure = cli(*args, '--rules', payload=invalid, expected=1)
            self.assertIn('authorization_evidence', failure['workflow_rules']['repair_hint'])
            self.assertNotIn('execution_receipt', failure)
        del state['authorization_evidence']['subagents']
        failed = cli(*args, '--rules', payload=payload, expected=1)
        self.assertEqual(failed['workflow_rules']['content'], self.text)

    def test_goal_evidence_repair_requires_matching_goal(self):
        state = control.state(phase='review', status='complete', execution_occurred=True, decisions=[],
                              plan={'presented': True, 'evidence':'计划'},
                              goals={'presented': True, 'evidence':'目标', 'evidence_map':{}},
                              gates={'plan':'确认','goals':'确认','execution':'授权','subagents':'用户选择不开启'},
                              completion_evidence='结果已交付')
        previous = dict(state, status='continue')
        previous.pop('completion_report')
        previous.pop('completion_evidence')
        previous['plan_requested'] = False
        previous.pop('plan_request_source')
        for mode in ('next', 'check'):
            args = [control.SCRIPT, mode, '--state', '-']
            payload = dict(previous=previous, state=state)
            original = cli(*args, payload=payload, expected=1)
            result = cli(*args, '--rules', payload=payload, expected=1)
            part = result.pop('workflow_rules')
            self.assertEqual(result, original)
            self.assertEqual(result['errors'], ['goal evidence missing: G1'])
            self.assertIn('evidence_map', part['repair_hint'])
            self.assertIn('completion_basis', part['content'])
            self.assertTrue({6, 10} <= set(part['included']))
            invalid = dict(payload, previous=dict(previous, execution_receipt='broken'))
            bad = cli(*args, '--rules', payload=invalid, expected=1)
            self.assertEqual(bad['workflow_rules']['mode'], 'full')

    def test_repairs_fail_closed_on_unknown_or_complex_conditions(self):
        self.args.mode = 'next'
        self.args.rules_held = rules.EDITION + ':1,4,7,8,9,16,17'
        result = dict(action='repair_state', errors=['goal evidence missing: G1'])
        state = dict(phase='review', status='complete', goals={'included':[{'id':'G1'}]})
        old = dict(state, status='continue')
        for failed, current in [
                (dict(result, errors=['goal evidence missing: G2']), state),
                (dict(result, errors=['goal evidence missing: G1 extra']), state),
                (dict(result, errors=result['errors'] + ['unknown']), state),
                (dict(result, original_state_errors=['unknown']), state),
                (dict(result, action='unknown'), state),
                (result, dict(state, phase='unknown')),
                (result, dict(state, discussion_report_source='阶段报告')),
                (result, dict(state, discussion_pause_correction={'source':'纠正'})),
                (result, dict(state, interruptions=[{}])),
                (result, dict(state, operations=[{}]))]:
            part = rules.attach(self.doc, self.args, failed, current, old, validate_snapshot=lambda _: [])['workflow_rules']
            self.assertEqual(part['mode'], 'full')
            self.assertNotIn('repair_hint', part)
        self.args.rules_extra = ['interrupt']
        part = rules.attach(self.doc, self.args, result, state, old, validate_snapshot=lambda _: [])['workflow_rules']
        self.assertIn(15, part['included'])
        self.args.rules_extra = ['full']
        part = rules.attach(self.doc, self.args, result, state, old, validate_snapshot=lambda _: [])['workflow_rules']
        self.assertEqual(part['content'], self.text)
        self.args.rules_extra = []
        with patch.object(rules, 'EDITION', 'stale'):
            part = rules.attach(rules.load(self.args), self.args, result, state, old, validate_snapshot=lambda _: [])['workflow_rules']
        self.assertEqual(part['content'], self.text)
        self.assertNotIn('repair_hint', part)

    def test_pause_and_multiple_review_faults_keep_full_document(self):
        case = records.DiscussionRecordTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        preview = case.prepare()
        flags = ['--project', str(case.root), '--summary', case.summary.name, '--rules']
        script = records.record.__file__
        semantic = case.review(preview)['semantic_review']
        for other in (None, {}, dict(semantic, status='fail'), dict(semantic, checks={}),
                      dict(semantic, reviewer=[]), dict(semantic, target='decision')):
            bad = dict(case.review(preview), draft_sha256='wrong', semantic_review=other)
            failed = cli(script, 'finalize', *flags, '--review', '-', payload=bad, expected=1)
            self.assertEqual(failed['errors'], ['review must address the complete generated draft'])
            self.assertEqual(failed['workflow_rules']['content'], self.text)
        ref = case.next_message(preview, 'pause', '先暂停。', dict(status='paused', wait_reason='用户暂停'))
        case.request['patch'].update(discussion_question_waiver_source_ref=ref, discussion_pause_scope='discussion')
        case.request['introduction'] = '已暂停。'
        request = dict(case.request, readback='unknown')
        failed = cli(script, 'prepare', *flags, '--request', '-', payload=request, expected=1)
        self.assertEqual(failed['workflow_rules']['content'], self.text)
        paused = case.prepare()
        bad = dict(case.review(paused), draft_sha256='wrong')
        failed = cli(script, 'finalize', *flags, '--review', '-', payload=bad, expected=1)
        self.assertEqual(failed['workflow_rules']['content'], self.text)
