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
