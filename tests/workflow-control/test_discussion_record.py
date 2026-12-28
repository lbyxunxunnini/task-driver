"""Regression of the weekly-report discussion and its record failure modes."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import discussion_record as record


def prepare_reviewed(root, summary, request):
    preview = record.prepare(root, summary, request)
    if preview.get('action') == 'check_coverage':
        request = dict(request, patch=dict(request['patch'], discussion_coverage={
            'scope_ref': preview['coverage_scope_ref'],
            'source': request['turn']['id'],
            'findings': '测试中逐项比对了当前要求、来源、做法和验法',
        }))
        return record.prepare(root, summary, request)
    return preview


class DiscussionRecordTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.summary = self.root / 'summary.md'
        self.original = '''# 周报任务摘要
本轮消息：用户第3条
本轮答复：对，每周只整理当周已有条目，不编造。具体排版你决定。
```mermaid
flowchart TD
 goal["目标确认：本地周报"] --> D1["当前位置：交付 PDF 还是 Markdown？"]
 D1 --> review["逐项核对"] --> close["讨论收口"]
```
| 你确认的要求 | 当前做法或待决问题 | 怎么验 | 状态 |
| --- | --- | --- | --- |
| 本地周报，不上传或发送 | D1：PDF 或 Markdown 待选 | 不编造 | 格式待决 |

来源与已决定事项：只处理本地文件，不上传也不发送。
'''
        self.summary.write_text(self.original)
        self.state = dict(task_id='weekly-report', phase='discussion', status='wait_user',
                          next_action='选择周报交付格式', wait_reason='等待用户选择格式',
                          wait_evidence='助手第4条：交付 PDF 还是 Markdown？',
                          decisions=[dict(id='D1', subject='周报交付格式', status='pending',
                                          question='交付 PDF 还是 Markdown？')],
                          gates=dict(plan=None, goals=None, execution=None, subagents=None),
                          plan=dict(presented=False), coverage_checked=True, plan_requested=False)
        legacy = json.dumps(self.state, ensure_ascii=False)
        (self.root / 'legacy.json').write_text(legacy)
        source = 'PDF。只要一页，标题写本周工作总结。排版仍由你决定。\n'
        (self.root / 'user.txt').write_text(source)
        self.ref = dict(source_id='current', start=1, end=1)
        self.request = dict(record_revision=record.read_revision(self.summary),
                            legacy_state=dict(path='legacy.json'),
                            sources=[dict(id='current', path='user.txt')],
                            turn=dict(id='用户第5条', **self.ref),
                            patch=dict(status='continue', next_action='收口确认', decisions=[
                                dict(id='D1', status='decided', value='PDF', source_ref=self.ref,
                                     implementation='输出本地 PDF', verification='打开文件核对格式')]))

    def prepare(self):
        return prepare_reviewed(self.root, self.summary, self.request)

    def review(self, preview):
        return dict(record_revision=preview['record_revision'],
                    semantic_review=dict(actual_reply_reviewed=True, reviewed_context=preview['review_context'],
                                         reviewer='main', status='pass', target='plan_transition',
                                         source='已核对当前用户原话及完整草稿',
                                         question_basis=dict(behavior_scope='打开本地周报后按读者核对交付方式',
                                                             source_ref=self.ref,
                                                             observed_behavior=dict(scope='打开本地周报后按读者核对交付方式',
                                                                                    result=None,
                                                                                    implementation=dict(unavailable_reason='仅为文档方案')),
                                                             decision_trigger=dict(kind='unresolved_requirement',
                                                                                   source='当轮用户未决定读者范围'),
                                                             requirement_source='用户原始周报交付要求',
                                                             remaining_choice='读者范围会影响交付内容'), checks={
                                             key: True for key in (
                                                 record.workflow.TRANSITION_REVIEW_CHECKS
                                                 + record.workflow.GENERATED_RECORD_REVIEW_CHECKS)}))

    def test_equivalent_wording_retains_source_and_does_not_record_delivery(self):
        preview = self.prepare()
        review = self.review(preview)
        draft = preview['draft_reply']
        final = '讨论进度\n\n' + draft
        review['draft_reply'] = final
        result = record.finalize(self.root, self.summary, review)
        self.assertEqual(final, result['draft_reply'])
        self.assertFalse(result['delivery_recorded'])
        review['semantic_review']['checks']['source_meaning_preserved'] = False
        rejected = record.finalize(self.root, self.summary, review)
        self.assertFalse(rejected['ok'])
        self.assertIn('discussion semantic review check failed: source_meaning_preserved', rejected['errors'])

    def test_roundtrip_keeps_history_ids_and_does_not_record_delivery(self):
        preview = self.prepare()
        result = record.finalize(self.root, self.summary, self.review(preview))
        self.assertTrue(result['ok'], result)
        self.assertFalse(result['delivery_recorded'])
        text = self.summary.read_text()
        data = record.parse_record(text)
        self.assertNotIn('wait_evidence', data['state'])
        self.assertNotIn('source', data['state']['decisions'][0])
        self.assertIn('review["逐项核对"]', text)
        self.assertIn('来源与已决定事项：只处理本地文件，不上传也不发送。', text)
        self.assertEqual(data['state']['decisions'][0]['subject'], '周报交付格式')
        self.assertIn('PDF', result['draft_reply'])

    def test_stage_report_uses_default_record_entry_and_clears_old_delivery(self):
        summary = self.root / 'new.md'
        initial = record.initialize(summary, {
            'goal': '核对归档流程',
            'confirmation_source': {
                'question': '你的目标是核对归档流程，对吗？', 'answer': '对。', 'confirmed_goal': '核对归档流程',
            },
            'decisions': [{'id': 'D1', 'subject': '保存期限', 'status': 'pending', 'question': '保留几个月？'}],
        })
        result_text = '旧档案按月归档。'
        request = {
            'record_revision': initial['record_revision'],
            'turn': {'id': '用户第3条', 'answer': '先交归档梳理，暂缓正式计划。'},
            'patch': {
                'phase': 'discussion', 'analysis_complete': True, 'analysis_evidence': '已核对归档规则',
                'next_action': '交付归档梳理', 'discussion_report_source': '用户第3条',
                'discussion_report_ref': '用户第3条', 'discussion_report_result': result_text,
            },
        }
        with self.assertRaisesRegex(ValueError, 'analysis collaboration assessment'):
            record.prepare(self.root, summary, request)
        assessed = record.prepare(self.root, summary, dict(
            record_revision=initial['record_revision'],
            turn=dict(id='用户第2条', answer='对。'),
            patch=dict(analysis_collaboration=dict(complex=False, reason='单一归档路径', capability='none', decision='pending'))))
        request['record_revision'] = assessed['record_revision']
        preview = record.prepare(self.root, summary, request)
        self.assertEqual('discussion_report', preview['kind'])
        self.assertIn('当前动作：交付归档梳理', preview['summary_readback'])
        self.assertIn('D1', preview['summary_readback'])
        self.assertTrue(preview['draft_reply'].endswith(result_text))
        review = {
            'record_revision': preview['record_revision'],
            'semantic_review': {
                'actual_reply_reviewed': True, 'reviewed_context': preview['review_context'],
                'reviewer': 'main', 'status': 'pass', 'target': 'discussion_report', 'source': '已核对报告和用户要求',
                'checks': dict.fromkeys(('result_delivered', 'stage_limit_preserved', 'no_available_work',
                                         'no_user_question') + record.workflow.GENERATED_RECORD_REVIEW_CHECKS, True),
            },
        }
        final = record.finalize(self.root, summary, review)
        self.assertTrue(final['ok'], final)
        self.assertFalse(final['delivery_recorded'])
        self.assertEqual('用户第3条', final['discussion_report_ref'])
        self.assertEqual(preview['discussion_report_ref'], final['discussion_report_ref'])

        after_send = record.prepare(self.root, summary, {
            'record_revision': final['record_revision'],
            'turn': {'id': '用户第5条', 'answer': '收到，继续讨论保存期限。'},
            'patch': {
                'next_action': '讨论保存期限', 'discussion_report_delivery_source': '助手第4条：已发归档梳理',
                'discussion_report_delivery_ref': final['discussion_report_ref'],
            },
        })
        self.assertEqual('D1', after_send['decision_id'])

        saved = summary.read_text(encoding='utf-8')
        current_record = record.parse_record(saved)
        current_record['state'].pop('discussion_report_delivery_ref')
        legacy = record.BLOCK.sub(
            lambda _: record.START + '\n```json\n' + json.dumps(current_record, ensure_ascii=False, indent=2)
            + '\n```\n' + record.END, saved, count=1,
        )
        summary.write_text(legacy, encoding='utf-8')
        second_report = record.prepare(self.root, summary, {
            'record_revision': record.read_revision(summary),
            'turn': {'id': '用户第6条', 'answer': '先交权限梳理，暂缓正式计划。'},
            'patch': {
                'next_action': '交付权限梳理', 'discussion_report_source': '用户第6条',
                'discussion_report_ref': '用户第6条', 'discussion_report_result': '成员可查看，管理员可归档。', 'discussion_report_delivery_source': None,
                'discussion_report_delivery_ref': None,
            },
        })
        self.assertEqual('discussion_report', second_report['kind'])
        self.assertNotEqual(final['discussion_report_ref'], second_report['discussion_report_ref'])
        self.assertTrue(second_report['draft_reply'].endswith('成员可查看，管理员可归档。'))
        stale_delivery = {
            'record_revision': second_report['record_revision'],
            'turn': {'id': '用户第7条', 'answer': '权限梳理还没收到。'},
            'patch': {
                'discussion_report_delivery_source': '助手第4条：已发归档梳理',
                'discussion_report_delivery_ref': second_report['discussion_report_ref'],
            },
        }
        with self.assertRaisesRegex(ValueError, 'a delivery source already belongs to a different discussion report'):
            record.prepare(self.root, summary, stale_delivery)
        self.assertEqual(second_report['record_revision'], record.read_revision(summary))

    def test_confirmed_intake_creates_one_tree_and_continues_from_first_unresolved_group(self):
        summary = self.root / '.task-driver' / 'new.md'
        questions = [
            ('B4a', '导出格式', '沿用 PDF？'),
            ('B4b', '保存期限', '保留几天？'),
            ('B5a', '文件名称', '文件叫什么？'),
        ]
        initial = dict(goal='整理报告导出方案', confirmation_source={
                           'question': '我理解你的目标是「整理报告导出方案」，对吗？', 'answer': '对。',
                           'confirmed_goal': '整理报告导出方案'},
                       decision_groups=[dict(id='B4', source='沿用 PDF？ 保留几天？', items=['B4a', 'B4b']),
                                        dict(id='B5', source='文件叫什么？', items=['B5a'])],
                       decisions=[dict(id=ident, subject=subject, status='pending', question=question,
                                       group_quote=question) for ident, subject, question in questions])
        with self.assertRaisesRegex(ValueError, 'initialize requires the confirmed goal'):
            record.initialize(summary, {**initial, 'confirmation_source': {
                **initial['confirmation_source'], 'answer': '先查完，我再跟你确认。', 'confirmed_goal': None}})
        self.assertFalse(summary.exists())
        with self.assertRaisesRegex(ValueError, 'invalid decision group or missing source item'):
            record.initialize(summary, {**initial, 'decision_groups': [
                {**initial['decision_groups'][0], 'items': ['B4a', 'missing']}]})
        self.assertFalse(summary.exists())
        result = record.initialize(summary, initial)
        self.assertEqual('continue_analysis', result['action'])
        self.assertIn('group_B4 --> B4b', result['summary_readback'])
        self.assertEqual(1, result['summary_readback'].count('当前位置'))
        with self.assertRaises(FileExistsError):
            record.initialize(summary, initial)

        request = dict(record_revision=result['record_revision'],
                       turn=dict(id='用户第3条', answer='请核实格式，然后继续'),
                       introduction='导出沿用 PDF。现在还需要确定保留期限。',
                       patch=dict(phase='discussion', analysis_complete=True, analysis_evidence='已核对现有导出文档',
                                  coverage_checked=True, next_action='准备讨论剩余选择', decisions=[
                                      dict(id='B4a', status='decided', value='沿用 PDF', source='项目导出规范')]))
        assessed = record.prepare(self.root, summary, dict(
            record_revision=result['record_revision'], turn=request['turn'],
            patch=dict(analysis_collaboration=dict(complex=False, reason='同一导出流程', capability='none', decision='pending'))))
        request['record_revision'] = assessed['record_revision']
        with self.assertRaisesRegex(ValueError, 'current priority.*B4b'):
            record.prepare(self.root, summary, {**request, 'decision_id': 'B5a'})
        self.assertEqual(assessed['record_revision'], record.read_revision(summary))
        prepared = record.prepare(self.root, summary, request)
        self.assertEqual('B4b', prepared['decision_id'])
        self.assertTrue(prepared['draft_reply'].endswith('保留几天？'))
        review = self.review(prepared)
        semantic = review['semantic_review']
        semantic.update(target='decision', decision_id='B4b', checks=dict.fromkeys(
            record.workflow.DECISION_REVIEW_CHECKS + record.workflow.GENERATED_RECORD_REVIEW_CHECKS, True))
        basis = semantic['question_basis']
        basis.pop('source_ref')
        basis['source'] = '用户原问题：保留几天？'
        self.assertTrue(record.finalize(self.root, summary, review)['ok'])

        saved = record.parse_record(summary.read_text())['state']
        incorrect = {
            **saved,
            'decisions': [row for row in saved['decisions'] if row['id'] != 'B4b'],
            'decision_groups': saved['decision_groups'],
        }
        draft = '请确定导出文件的名称。'
        payload = {
            'previous': incorrect, 'state': incorrect, 'draft_reply': draft,
            'discussion_record': {
                'project': str(self.root), 'summary': str(summary),
                'turn_id': '用户第3条', 'answer': '请核实格式，然后继续',
            },
            'discussion_handoff': {'kind': 'decision', 'decision_id': 'B5a',
                                   'semantic_review': semantic},
        }
        script = Path(record.__file__).with_name('workflow_control.py')
        checked = subprocess.run([sys.executable, str(script), 'final', '--state', '-'],
                                 input=json.dumps(payload), text=True, capture_output=True, check=False)
        self.assertEqual(1, checked.returncode, checked.stdout)
        self.assertTrue(any('B4' in error or 'missing source item' in error
                            for error in json.loads(checked.stdout)['errors']))

    def test_discussion_record_clears_resolved_wait_without_resuming_a_pause(self):
        previous = dict(task_intake={'goal': '导出报告', 'confirmation_source': '已确认'},
                        phase='discussion', status='wait_user', wait_decision_id='D1',
                        wait_reason='等导出格式', wait_evidence='用什么格式？',
                        decisions=[dict(id='D1', subject='导出格式', status='pending', question='用什么格式？')])
        patch = dict(decisions=[dict(id='D1', status='decided', value='PDF', source='用户答 PDF')])
        current = record.merge_patch(previous, patch)
        self.assertEqual('continue', current['status'])
        self.assertNotIn('wait_decision_id', current)
        self.assertNotIn('wait_evidence', current)
        self.assertEqual('PDF', current['decisions'][0]['value'])
        paused = record.merge_patch(previous, {**patch, 'status': 'paused', 'wait_reason': '用户要求暂停'})
        self.assertEqual('paused', paused['status'])

    def test_appended_source_keeps_old_ranges_and_allows_the_new_message(self):
        preview = self.prepare()
        source_path = self.root / 'user.txt'
        original = source_path.read_bytes()
        appended = original + '后续消息：只继续原讨论。\n'.encode()
        source_path.write_bytes(appended)
        self.assertTrue(record.finalize(self.root, self.summary, self.review(preview))['ok'])
        request = {
            **self.request,
            'record_revision': preview['record_revision'],
            'sources': [{'id': 'next', 'path': 'user.txt'}],
            'turn': {'id': '用户第6条', 'source_id': 'next', 'start': 2, 'end': 2},
            'patch': {},
        }
        updated = prepare_reviewed(self.root, self.summary, request)
        self.assertIn('后续消息', updated['summary_readback'])

    def test_appended_lf_preserves_an_original_source_ending_in_cr(self):
        source_path = self.root / 'user.txt'
        original = source_path.read_bytes().rstrip(b'\r\n') + b'\r'
        source_path.write_bytes(original)
        preview = self.prepare()

        source_path.write_bytes(original + '\n后续消息。\r\n'.encode())

        self.assertTrue(record.finalize(self.root, self.summary, self.review(preview))['ok'])

    def test_wrong_source_range_does_not_write(self):
        self.request['patch']['decisions'][0]['source_ref'] = dict(self.ref, end=20)
        with self.assertRaisesRegex(ValueError, 'original material'):
            self.prepare()
        self.assertEqual(self.summary.read_text(), self.original)

    def test_original_id_accepts_equivalent_subject_wording(self):
        self.request['patch']['decisions'][0]['subject'] = '周报的输出格式'
        preview = self.prepare()
        self.assertTrue(record.finalize(self.root, self.summary, self.review(preview))['ok'])

    def test_freeform_quote_is_not_accepted(self):
        self.request['patch']['decisions'][0]['source'] = '用户允许上传'
        with self.assertRaisesRegex(ValueError, 'source references'):
            self.prepare()

    def test_stale_revision_is_not_overwritten(self):
        preview = self.prepare()
        with self.assertRaisesRegex(ValueError, 'current summary'):
            self.prepare()
        self.assertEqual(preview['record_revision'], record.read_revision(self.summary))

    def test_equivalent_saved_prose_does_not_require_a_new_revision(self):
        preview = self.prepare()
        text = self.summary.read_text().replace('周报交付格式', '周报的交付格式', 1)
        self.summary.write_text(text)
        (self.root / 'user.txt').write_text('交付 PDF。仅一页，标题为本周工作总结，排版由你定。\n')
        self.assertTrue(record.finalize(self.root, self.summary, self.review(preview))['ok'])

    def test_semantic_review_is_required_and_failure_remains_failure(self):
        preview = self.prepare()
        review = self.review(preview)
        del review['semantic_review']
        with self.assertRaisesRegex(ValueError, 'actual semantic_review'):
            record.finalize(self.root, self.summary, review)
        review = self.review(preview)
        review['semantic_review']['checks']['transition_intent'] = False
        self.assertFalse(record.finalize(self.root, self.summary, review)['ok'])

    def test_full_draft_review_is_bound(self):
        preview = self.prepare()
        review = self.review(preview)
        del review['semantic_review']['actual_reply_reviewed']
        with self.assertRaisesRegex(ValueError, 'actual_reply_reviewed'):
            record.finalize(self.root, self.summary, review)

    def test_review_rejects_stale_revision_and_context(self):
        first = self.prepare()
        stale = self.review(first)
        self.request.update(record_revision=first['record_revision'], introduction='补充说明。')
        second = self.prepare()
        with self.assertRaisesRegex(ValueError, 'changed after preview'):
            record.finalize(self.root, self.summary, stale)
        current = self.review(second)
        current['semantic_review']['reviewed_context'] = {}
        with self.assertRaisesRegex(ValueError, 'reviewed_context'):
            record.finalize(self.root, self.summary, current)

    def test_equivalent_revision_retains_coverage_but_new_goal_requires_new_review(self):
        first = self.prepare()
        self.request.update(record_revision=first['record_revision'],
                            patch=dict(decisions=[dict(id='D1', value='PDF 文档')]))
        equivalent = record.prepare(self.root, self.summary, self.request)
        self.assertEqual('plan_transition', equivalent['kind'])
        self.assertEqual(first['review_context'], equivalent['review_context'])
        ref = self.next_message(equivalent, 'goal-change', '每周报告改为每月报告。', {
            'goal': '每月报告', 'goal_revision': 'goal-change',
        })
        preview = record.prepare(self.root, self.summary, self.request)
        self.assertEqual('check_coverage', preview['action'])
        self.assertEqual(ref['source_id'], preview['coverage_scope_ref']['goal_revision'])
        self.assertEqual(equivalent['record_revision'], record.read_revision(self.summary))

    def test_bound_sources_allow_meaning_preserving_paraphrase(self):
        self.request['patch']['decisions'][0]['value'] = 'PDF 格式'
        self.request['patch']['confirmed_requirements'] = [dict(
            id='R1', value='单页交付', source_ref=self.ref, constraint_source_ref=self.ref,
            implementation='将内容排为一页', verification='打开文件核对页数为 1')]
        preview = self.prepare()
        self.assertTrue(record.finalize(self.root, self.summary, self.review(preview))['ok'])

    def test_generated_semantic_checks_cannot_be_skipped(self):
        preview = self.prepare()
        for check in record.workflow.GENERATED_RECORD_REVIEW_CHECKS:
            with self.subTest(check=check):
                review = self.review(preview)
                review['semantic_review']['checks'][check] = False
                result = record.finalize(self.root, self.summary, review)
                self.assertFalse(result['ok'])
                self.assertTrue(any(check in error for error in result['errors']))

    def test_same_message_extraction_repair_needs_explicit_reason(self):
        self.request['patch']['decisions'][0]['value'] = 'PDF 格式'
        preview = self.prepare()
        self.request['record_revision'] = preview['record_revision']
        self.request['patch']['decisions'][0]['value'] = 'PDF'
        self.request['interpretation_corrections'] = [dict(id='D1', reason='原格式答案为 PDF，去掉重复释义')]
        corrected = self.prepare()
        self.assertTrue(record.finalize(self.root, self.summary, self.review(corrected))['ok'])
        history = record.parse_record(self.summary.read_text())['interpretation_history']
        self.assertEqual(history[-1]['previous_value'], 'PDF 格式')
        self.assertEqual(history[-1]['value'], 'PDF')

    def test_extraction_correction_cannot_change_message_or_status(self):
        preview = self.prepare()
        self.request['record_revision'] = preview['record_revision']
        self.request['patch']['decisions'][0]['value'] = 'PDF 格式'
        self.request['interpretation_corrections'] = [dict(id='D1', reason='修正归纳')]
        self.request['turn']['id'] = '用户第6条'
        with self.assertRaisesRegex(ValueError, 'same message'):
            self.prepare()
        self.request['turn']['id'] = '用户第5条'
        self.request['patch']['decisions'][0]['status'] = 'delegated'
        with self.assertRaisesRegex(ValueError, 'preserve source, meaning revision and status'):
            self.prepare()

    def test_requirement_constraint_must_refer_to_original_material(self):
        self.request['patch']['confirmed_requirements'] = [dict(
            id='R1', value='只要一页', implementation='排为一页', verification='核对页数',
            source_ref=self.ref, constraint_source_ref=dict(self.ref, end=10))]
        with self.assertRaisesRegex(ValueError, 'source_ref does not address original material'):
            self.prepare()
        self.assertEqual(0, record.read_revision(self.summary))

    def test_second_patch_retains_untouched_record(self):
        preview = self.prepare()
        self.request['record_revision'] = preview['record_revision']
        self.request['patch']['decisions'] = [dict(id='D2', subject='页数', value='只要一页',
            status='decided', source_ref=self.ref, implementation='限制为一页', verification='检查页数')]
        second = self.prepare()
        data = record.parse_record(self.summary.read_text())
        self.assertEqual([row['id'] for row in data['state']['decisions']], ['D1', 'D2'])
        self.assertTrue(record.finalize(self.root, self.summary, self.review(second))['ok'])

    def test_changes_readback_covers_replacement_and_its_dependents(self):
        self.request['patch']['decisions'][0]['business_context'] = '只要一页'
        self.request['patch']['decisions'].extend([
            dict(id='D2', subject='读者', status='pending', question='读者是谁？'),
            dict(id='D3', subject='排版', value='单页', status='decided', source_ref=self.ref,
                 depends_on=['D1'], implementation='限制为一页', verification='检查页数'),
            dict(id='D4', subject='分组', value='按类别', status='decided', source_ref=self.ref,
                 depends_on=['D3'], implementation='按类别分组', verification='核对分组'),
            dict(id='D5', subject='标题', value='本周工作总结', status='decided', source_ref=self.ref,
                 implementation='保留指定标题', verification='检查标题'),
        ])
        first = self.prepare()
        self.summary.write_bytes(self.summary.read_bytes().replace(b'\n', b'\r\n'))
        answer = '改成 Markdown，读者待定。\n'
        (self.root / 'next.txt').write_text(answer)
        source_ref = dict(source_id='next', start=1, end=1)
        self.request.update(record_revision=record.read_revision(self.summary),
                            readback='changes', turn=dict(id='用户第6条', **source_ref),
                            patch=dict(decisions=[dict(id='D1', value='Markdown', source_ref=source_ref, meaning_revision='next',
                                                       implementation='输出本地 Markdown', verification='检查格式',
                                                       business_context='读者待定')]))
        self.request['sources'].append(dict(id='next', path='next.txt'))
        preview = self.prepare()
        readback = preview['summary_readback']
        self.assertEqual(first['decision_id'], preview['decision_id'])
        self.assertEqual('changes', preview['readback'])
        for snippet in ('改成 Markdown，读者待定。', '读者是谁？', '"value": "PDF"',
                        '| D1 Markdown', 'D1 原依据 source_ref current 1–1',
                        'D1 现依据 source_ref next 1–1',
                        '"business_context": {"原": "只要一页", "现": "读者待定"}', '检查页数', '核对分组'):
            self.assertIn(snippet, readback)
        self.assertEqual(1, readback.count('改成 Markdown，读者待定。'))
        self.assertEqual(1, readback.count('PDF。只要一页，标题写本周工作总结。排版仍由你决定。'))
        self.assertNotIn('检查标题', readback)
        self.assertNotIn('迁移时的历史记录', readback)
        self.assertIn('检查标题', self.summary.read_text())
        self.assertIn(b'\r\n', self.summary.read_bytes())

        review = self.review(preview)
        review['semantic_review'].update(
            target='decision', decision_id='D2',
            checks=dict.fromkeys(record.workflow.DECISION_REVIEW_CHECKS +
                                 record.workflow.GENERATED_RECORD_REVIEW_CHECKS, True))
        self.assertTrue(record.finalize(self.root, self.summary, review)['ok'])
        review['semantic_review']['question_basis']['source_ref'] = dict(self.ref, end=9999)
        with self.assertRaisesRegex(ValueError, 'source_ref does not address original material'):
            record.finalize(self.root, self.summary, review)

    def test_changes_readback_only_includes_turn_and_pending_question_when_rows_are_unchanged(self):
        self.request.update(readback='changes', patch=dict(status='continue', next_action='确定周报交付格式'))
        first = self.prepare()
        self.assertEqual('full', first['readback'])
        self.request['record_revision'] = first['record_revision']
        second = self.prepare()
        self.assertEqual('changes', second['readback'])
        self.assertIn('交付 PDF 还是 Markdown？', second['summary_readback'])
        self.assertIn('本轮答复：', second['summary_readback'])
        self.assertNotIn('迁移时的历史记录', second['summary_readback'])
        self.assertLess(len(second['summary_readback']), len(first['summary_readback']))

        self.request['record_revision'] = second['record_revision']
        self.request['patch']['decisions'] = [
            dict(id='D1', status='decided', value='PDF', source_ref=self.ref,
                 implementation='输出本地 PDF', verification='打开文件核对格式')]
        closure = self.prepare()
        self.assertEqual('plan_transition', closure['kind'])
        self.assertEqual('full', closure['readback'])
        self.assertIn('迁移时的历史记录', closure['summary_readback'])

    def test_source_id_cannot_be_rebound(self):
        preview = self.prepare()
        self.request['record_revision'] = preview['record_revision']
        self.request['sources'][0]['path'] = 'legacy.json'
        with self.assertRaisesRegex(ValueError, 'cannot be rebound'):
            self.prepare()

    def test_workflow_node_ids_cannot_be_reused(self):
        for ident in ('goal', 'review', 'close'):
            with self.subTest(ident=ident):
                self.request['patch']['decisions'][0].update(id=ident, subject='另一要求')
                with self.assertRaisesRegex(ValueError, 'reserved'):
                    self.prepare()

    def test_other_historical_node_cannot_be_overwritten(self):
        self.original = self.original.replace('review[', 'historical_review[')
        self.summary.write_text(self.original)
        self.request['record_revision'] = record.read_revision(self.summary)
        self.request['patch']['decisions'].append(dict(id='historical_review', subject='另一要求',
                                                      status='pending', question='如何处理？'))
        with self.assertRaisesRegex(ValueError, 'historical graph node'):
            self.prepare()
        self.assertEqual(self.summary.read_text(), self.original)

    def test_nonblocking_pending_does_not_replace_blocking_question(self):
        state = dict(self.state, status='continue')
        state['decisions'] = [dict(id='D1', subject='格式', status='pending', question='格式？',
                                   blocks_plan=False, nonblocking_reason='不影响当前讨论'),
                              dict(id='D2', subject='标题', status='pending', question='标题？')]
        kind, target, routed = record.route_record(state)
        self.assertEqual((kind, target), ('decision', 'D2'), routed)

    def test_pause_or_other_phase_cannot_be_synthesized_by_rendering(self):
        self.request['patch']['phase'] = 'execution'
        with self.assertRaisesRegex(ValueError, 'boundary'):
            self.prepare()
        self.assertEqual(self.summary.read_text(), self.original)

    def next_message(self, preview, ident, message, patch):
        path = self.root / (ident + '.txt')
        path.write_text(message, encoding='utf-8')
        ref = dict(source_id=ident, start=1, end=1)
        self.request = dict(record_revision=preview['record_revision'],
                            sources=[dict(id=ident, path=path.name)],
                            turn=dict(id=ident, **ref), patch=patch)
        return ref

    def test_routes_ready_dependency_and_requires_a_choice_between_independent_questions(self):
        self.request['patch']['decisions'] = [
            dict(id='D1', depends_on=['D2']),
            dict(id='D2', subject='读者', status='pending', question='周报给谁看？')]
        self.request['patch']['next_action'] = '先确定读者，再讨论格式'
        preview = self.prepare()
        self.assertEqual('D2', preview['decision_id'])
        self.assertTrue(preview['draft_reply'].endswith('周报给谁看？'))
        self.request['record_revision'] = preview['record_revision']
        self.request['decision_id'] = 'D1'
        with self.assertRaisesRegex(ValueError, 'ready questions: D2'):
            self.prepare()
        self.request['patch']['decisions'][0]['depends_on'] = []
        self.request['patch']['next_action'] = '先讨论影响最大的事项'
        self.request['patch']['next_action_source_ref'] = self.ref
        del self.request['decision_id']
        with self.assertRaisesRegex(ValueError, 'choose decision_id'):
            self.prepare()
        self.request['decision_id'] = 'D1'
        preview = self.prepare()
        self.assertEqual('D1', preview['decision_id'])
        self.request['record_revision'] = preview['record_revision']
        self.request['patch'] = {}
        del self.request['decision_id']
        self.assertEqual('D1', self.prepare()['decision_id'])

    def test_cyclic_dependencies_do_not_choose_the_first_question(self):
        self.request['patch']['decisions'] = [
            dict(id='D1', depends_on=['D2']),
            dict(id='D2', subject='读者', status='pending', question='给谁看？', depends_on=['D1'])]
        with self.assertRaisesRegex(ValueError, 'no blocking question is ready'):
            self.prepare()
        self.assertEqual(self.original, self.summary.read_text())

    def test_old_draft_asking_a_blocked_question_requires_a_fresh_preview(self):
        self.request['patch']['decisions'] = [
            dict(id='D1', depends_on=['D2']),
            dict(id='D2', subject='读者', status='pending', question='给谁看？')]
        self.prepare()
        old = record.parse_record(self.summary.read_text())
        old.pop('view_version')
        old.pop('decision_id')
        sources = record.checked_sources(self.root, old['sources'], self.summary)
        state = record.materialize(old, sources)
        kind, target, _ = record.saved_route(old, state)
        original, _ = record.render(old, state, kind, target, sources)
        self.summary.write_text(original)
        with self.assertRaisesRegex(ValueError, 'prepare the existing record again'):
            record.finalize(self.root, self.summary, dict(record_revision=record.read_revision(self.summary)))
        self.request = dict(record_revision=record.read_revision(self.summary), turn=old['turn'], patch={})
        self.assertEqual('D2', self.prepare()['decision_id'])

    def test_migrated_dependency_edge_tracks_the_record_and_keeps_other_paths(self):
        graph = ' goal --> Reader["读者"]\n Reader -->|先确定读者| D1\n Reader -.-> probe["调查"]'
        self.original = self.original.replace(' D1 --> review', graph + '\n D1 --> review')
        self.summary.write_text(self.original)
        self.state['decisions'][0]['depends_on'] = ['Reader']
        self.state['decisions'].append(dict(id='Reader', subject='读者', status='pending', question='给谁看？'))
        legacy = json.dumps(self.state, ensure_ascii=False)
        (self.root / 'legacy.json').write_text(legacy)
        self.request['record_revision'] = record.read_revision(self.summary)
        self.request['patch']['decisions'] = []
        preview = self.prepare()
        displayed_graph = record.GRAPH.search(preview['summary_readback'])[1]
        self.assertIn('Reader -->|先确定读者| D1', displayed_graph)
        self.assertNotIn('Reader --> D1', displayed_graph)
        self.request.update(record_revision=preview['record_revision'], decision_id='D1')
        self.request['patch']['decisions'] = [dict(id='D1', depends_on=[])]
        preview = self.prepare()
        graph = record.GRAPH.search(preview['summary_readback'])[1]
        self.assertNotIn('Reader -->|先确定读者| D1', graph)
        self.assertNotIn('Reader --> D1', graph)
        self.assertIn('Reader -.-> probe["调查"]', graph)
        self.assertIn('D1 --> review["逐项核对"] --> close["讨论收口"]', graph)

    def test_pending_prerequisite_can_be_asked_and_confirmed_requirement_is_already_satisfied(self):
        self.request['patch']['confirmed_requirements'] = [
            dict(id='R1', value='只要一页', source_ref=self.ref, constraint_source_ref=self.ref,
                 implementation='限制为一页', verification='检查页数')]
        self.request['patch']['decisions'] = [
            dict(id='D1', depends_on=['D2']),
            dict(id='D2', subject='读者', status='pending', question='周报给谁看？', depends_on=['R1'],
                 blocks_plan=False, nonblocking_reason='读者本身不阻塞交付，只影响格式决定'),
            dict(id='D3', subject='可选封面', status='pending', question='需要封面吗？',
                 blocks_plan=False, nonblocking_reason='可以以后再决定')]
        preview = self.prepare()
        self.assertEqual('D2', preview['decision_id'])
        self.assertIn('R1 --> D2', preview['summary_readback'])
        self.assertIn('R1["', preview['summary_readback'])
        review = self.review(preview)
        review['semantic_review'].update(target='decision', decision_id='D2', checks={key: True for key in
            record.workflow.DECISION_REVIEW_CHECKS + record.workflow.GENERATED_RECORD_REVIEW_CHECKS})
        self.assertTrue(record.finalize(self.root, self.summary, review)['ok'])

    def test_retrying_a_later_message_cannot_reinterpret_a_different_decisions_source(self):
        preview = self.prepare()
        self.next_message(preview, 'turn6', '标题就用周报。', {})
        preview = self.prepare()
        self.request.update(record_revision=preview['record_revision'],
                            interpretation_corrections=[dict(id='D1', reason='修正格式归纳')])
        self.request['patch']['decisions'] = [dict(id='D1', value='PDF 格式', source_ref=self.ref)]
        with self.assertRaisesRegex(ValueError, 'inside the same actual message'):
            self.prepare()
        self.assertEqual(preview['record_revision'], record.read_revision(self.summary))

    def test_correction_source_can_be_one_line_in_a_multiline_user_turn(self):
        message = '先看我这条补充。\nPDF。只要一页。\n标题稍后再定。'
        (self.root / 'user.txt').write_text(message)
        self.request['turn']['end'] = 3
        decision = self.request['patch']['decisions'][0]
        decision['source_ref'] = dict(self.ref, start=2, end=2)
        preview = self.prepare()
        self.request['record_revision'] = preview['record_revision']
        self.request['interpretation_corrections'] = [dict(id='D1', reason='修正格式归纳')]
        decision['value'] = 'PDF 格式'
        corrected = self.prepare()
        self.assertTrue(record.finalize(self.root, self.summary, self.review(corrected))['ok'])

    def test_old_current_fields_are_historical_and_real_revisions_keep_both_sources(self):
        self.original += '\n## 当前状态\n- 当前事项及未答部分 / 下一动作 / 所缺条件：待选周报格式\n'
        self.original += '\n| 编号 | 事项 | 状态 |\n|---|---|---|\n| D1 | 周报格式 | 待答 |\n'
        self.summary.write_text(self.original)
        self.request['record_revision'] = record.read_revision(self.summary)
        preview = self.prepare()
        current, history = preview['summary_readback'].split('## 迁移时的历史记录')
        self.assertNotIn('待选周报格式', current)
        self.assertNotIn('| 待答 |', current)
        self.assertIn('准备询问是否结束讨论', current)
        self.assertIn('待选周报格式', history)
        next_ref = self.next_message(preview, 'turn6', '改成 Markdown。', {})
        self.request['patch']['decisions'] = [dict(id='D1', value='Markdown', source_ref=next_ref, meaning_revision=next_ref['source_id'],
                                                  implementation='保存为 Markdown', verification='核对扩展名')]
        preview = self.prepare()
        self.assertTrue(record.finalize(self.root, self.summary, self.review(preview))['ok'])
        change, = record.parse_record(self.summary.read_text())['decision_history']
        self.assertEqual(('D1', 'PDF', self.ref), (change['id'], change['previous']['value'], change['previous']['source_ref']))
        self.assertEqual(('Markdown', next_ref), (change['replacement']['value'], change['replacement']['source_ref']))

    def test_previous_projection_is_checked_before_upgrading_its_saved_record(self):
        preview = self.prepare()
        old = record.parse_record(self.summary.read_text())
        old.pop('view_version')
        sources = record.checked_sources(self.root, old['sources'], self.summary)
        state = record.materialize(old, sources)
        kind, target, _ = record.saved_route(old, state)
        original, _ = record.render(old, state, kind, target, sources)
        self.summary.write_text(original)
        old_preview = dict(preview, record_revision=record.read_revision(self.summary))
        self.assertTrue(record.finalize(self.root, self.summary, self.review(old_preview))['ok'])
        self.request = dict(record_revision=record.read_revision(self.summary), turn=old['turn'], patch={})
        upgraded = self.prepare()
        self.assertIn('## 当前讨论状态', upgraded['summary_readback'])
        self.assertEqual(old['state'], record.parse_record(self.summary.read_text())['state'])
        self.assertEqual(preview['draft_reply'], upgraded['draft_reply'])

    def test_revised_requirement_keeps_old_action_check_and_constraint_reference(self):
        self.request['patch']['confirmed_requirements'] = [
            dict(id='R1', value='一页', source_ref=self.ref, constraint_source_ref=self.ref,
                 implementation='排为一页', verification='核对页数为一')]
        preview = self.prepare()
        ref = self.next_message(preview, 'turn6', '改成两页，把目录单独排在第一页。', {})
        self.request['patch']['confirmed_requirements'] = [
            dict(id='R1', value='两页', source_ref=ref, constraint_source_ref=ref, meaning_revision=ref['source_id'],
                 implementation='目录单独一页', verification='核对两页并检查目录')]
        preview = self.prepare()
        self.assertTrue(record.finalize(self.root, self.summary, self.review(preview))['ok'])
        change, = record.parse_record(self.summary.read_text())['decision_history']
        self.assertEqual(change['previous']['constraint_source_ref'], self.ref)
        self.assertEqual(change['previous']['verification'], '核对页数为一')
        self.assertEqual(change['replacement']['constraint_source_ref'], ref)
        self.assertEqual(change['replacement']['implementation'], '目录单独一页')

    def test_migration_binding_old_citations_is_not_evidence_for_a_new_check(self):
        source = '输出一份文件。'
        policy = '导出为 CSV，核对文件数。'
        new_policy = '今后必须核对印章颜色。'
        for filename, content in [('old-msg', source), ('old-policy', policy), ('new-policy', new_policy)]:
            (self.root / filename).write_text(content)
            self.request['sources'].append(dict(id=filename, path=filename))
        self.state['confirmed_requirements'] = [dict(
            id='R1', value='输出一份文件', source='用户第1条：' + source, implementation='导出为 CSV',
            verification='核对文件数', constraint_source='导出规范第1条：' + policy,
            detail_source='导出规范第1条：' + policy)]
        legacy = json.dumps(self.state, ensure_ascii=False)
        (self.root / 'legacy.json').write_text(legacy)
        binding = dict(id='R1', source_ref=dict(self.ref, source_id='old-msg'),
                       constraint_source_ref=dict(self.ref, source_id='old-policy'))
        for change in ({'verification': '核对印章颜色', 'meaning_revision': 'old-msg'},
                       {'verification': '核对印章颜色', 'detail_source_ref': binding['constraint_source_ref'],
                        'meaning_revision': 'old-policy'}):
            self.request['patch']['confirmed_requirements'] = [dict(binding, **change)]
            with self.assertRaisesRegex(ValueError, 'meaning_revision requires fresh supporting evidence: R1'):
                self.prepare()
            self.assertEqual(self.original, self.summary.read_text())
        for change, expected in [({}, '核对文件数'),
                                 ({'verification': '核对印章颜色',
                                   'detail_source_ref': dict(self.ref, source_id='new-policy'), 'meaning_revision': 'new-policy'}, '核对印章颜色')]:
            self.summary.write_text(self.original)
            self.request['patch']['confirmed_requirements'] = [dict(binding, **change)]
            preview = self.prepare()
            self.assertIn(expected, preview['draft_reply'])
            self.assertTrue(record.finalize(self.root, self.summary, self.review(preview))['ok'])

    def test_generated_verification_revisions_need_an_independent_original_reference(self):
        source = '一页 PDF。必须打开 PDF 核对页数。\n'
        (self.root / 'user.txt').write_text(source)
        self.request['patch']['confirmed_requirements'] = [
            dict(id='R1', value='一页 PDF', source_ref=self.ref, constraint_source_ref=self.ref,
                 implementation='排为一页', verification='打开 PDF 核对页数')]
        preview = self.prepare()
        before = self.summary.read_bytes()
        self.next_message(preview, 'greeting', '你好。', {})
        self.request['sources'].append(dict(id='old-alias', path='./user.txt'))
        for evidence in ({}, {'detail_source_ref': self.ref},
                         {'detail_source_ref': dict(self.ref, source_id='old-alias')}):
            with self.subTest(evidence=evidence):
                self.request['patch']['confirmed_requirements'] = [
                    dict(id='R1', verification='只检查文件存在',
                         meaning_revision=evidence.get('detail_source_ref', self.ref)['source_id'], **evidence)]
                with self.assertRaisesRegex(ValueError, 'meaning_revision requires fresh supporting evidence: R1'):
                    self.prepare()
                self.assertEqual(before, self.summary.read_bytes())

        updated = self.next_message(preview, 'restated', '仍然只交付一页 PDF。', {})
        self.request['patch']['confirmed_requirements'] = [
            dict(id='R1', source_ref=updated, constraint_source_ref=updated)]
        preview = self.prepare()
        self.next_message(preview, 'later', '稍后再看。', {})
        self.request['patch']['confirmed_requirements'] = [
            dict(id='R1', verification='只检查文件存在', detail_source_ref=self.ref, meaning_revision=self.ref['source_id'])]
        with self.assertRaisesRegex(ValueError, 'meaning_revision requires fresh supporting evidence: R1'):
            self.prepare()

        ref = self.next_message(preview, 'new-check', '改成同时核对一页和页码。', {})
        self.request['patch']['confirmed_requirements'] = [
            dict(id='R1', verification='打开 PDF 核对总页数和页码', detail_source_ref=ref, meaning_revision=ref['source_id'])]
        preview = self.prepare()
        self.assertTrue(record.finalize(self.root, self.summary, self.review(preview))['ok'])
        saved = record.parse_record(self.summary.read_text())
        self.assertEqual(ref, saved['decision_history'][-1]['replacement']['detail_source_ref'])
        row = saved['state']['confirmed_requirements'][0]
        self.assertEqual(row['source_ref'], updated)
        self.assertEqual(row['constraint_source_ref'], updated)
        sources = record.checked_sources(self.root, saved['sources'], self.summary)
        evidence = record.materialize(saved, sources)['confirmed_requirements'][0]['detail_source']
        self.assertEqual(evidence, '改成同时核对一页和页码。')

        second = self.next_message(preview, 'second-check', '之后同时核对页数和文件大小。', {})
        self.request['patch']['confirmed_requirements'] = [
            dict(id='R1', verification='核对页数和文件大小', detail_source_ref=second, meaning_revision=second['source_id'])]
        preview = self.prepare()
        self.next_message(preview, 'another-greeting', '我回来了。', {})
        self.request['patch']['confirmed_requirements'] = [
            dict(id='R1', verification='仅核对页码', detail_source_ref=ref, meaning_revision=ref['source_id'])]
        with self.assertRaisesRegex(ValueError, 'meaning_revision cannot reuse an earlier source ID: R1'):
            self.prepare()

    def test_paused_discussion_resumes_only_on_a_fresh_instruction(self):
        preview = self.prepare()
        ref = self.next_message(preview, 'pause', '先暂停。', dict(status='paused', wait_reason='用户暂停'))
        with self.assertRaisesRegex(ValueError, 'new discussion pause must cite the actual current user message'):
            self.prepare()
        self.request['patch']['discussion_question_waiver_source_ref'] = ref
        self.request['patch']['discussion_pause_scope'] = 'discussion'
        self.request['introduction'] = '已暂停。'
        paused = self.prepare()
        self.assertEqual('waived', paused['kind'])
        ref = self.next_message(paused, 'resume', '继续讨论。', dict(status='continue'))
        with self.assertRaisesRegex(ValueError, 'resuming paused task requires source'):
            self.prepare()
        self.request['patch']['resume_source_ref'] = self.ref
        with self.assertRaisesRegex(ValueError, 'inside the current user message'):
            self.prepare()
        self.request['patch']['resume_source_ref'] = ref
        resumed = self.prepare()
        self.assertTrue(record.finalize(self.root, self.summary, self.review(resumed))['ok'])
        state = record.parse_record(self.summary.read_text())['state']
        self.assertNotIn('discussion_question_waiver_source_ref', state)
        self.assertEqual(ref, state['resume_source_ref'])

    def test_path_escape_and_generated_source_rejected(self):
        for path in ('../outside.txt', 'summary.md'):
            with self.subTest(path=path):
                self.request['sources'][0]['path'] = path
                with self.assertRaises(ValueError):
                    self.prepare()

    def test_repeated_resume_uses_distinct_messages_and_rejects_old_turns(self):
        preview = self.prepare()
        transcript = '先暂停。\n继续。\n先暂停。\n继续。\n先暂停。\n'
        (self.root / 'chat.txt').write_text(transcript, encoding='utf-8')

        def message(turn_id, line, *, pause=False, source='chat'):
            ref = dict(source_id=source, start=line, end=line)
            patch = (dict(status='paused', wait_reason='用户暂停', discussion_question_waiver_source_ref=ref,
                          discussion_pause_scope='discussion')
                     if pause else dict(status='continue', resume_source_ref=ref))
            self.request = dict(record_revision=preview['record_revision'],
                                sources=[dict(id=source, path='chat.txt')],
                                turn=dict(id=turn_id, **ref), patch=patch)
            if pause:
                self.request['introduction'] = '已暂停。'
            return self.prepare()

        preview = message('用户第6条', 1, pause=True)
        preview = message('用户第7条', 2)
        preview = message('用户第8条', 3, pause=True)
        saved = self.summary.read_bytes()
        with self.assertRaisesRegex(ValueError, 'new user message'):
            message('another-id-for-old-message', 2, source='alias')
        with self.assertRaisesRegex(ValueError, 'new user message'):
            message('第 7 条', 4)
        self.assertEqual(saved, self.summary.read_bytes())
        preview = message('resume-two', 4)
        self.assertTrue(record.finalize(self.root, self.summary, self.review(preview))['ok'])

        preview = message('pause-three', 5, pause=True)
        old_ref = dict(source_id='chat', start=2, end=2)
        self.next_message(preview, 'fresh', '继续。', dict(status='continue', resume_source_ref=old_ref))
        with self.assertRaisesRegex(ValueError, 'inside the current user message'):
            self.prepare()
        with self.assertRaisesRegex(ValueError, 'new user message'):
            message('用户第7条', 2)
        fresh_ref = self.next_message(preview, 'fresh', '继续。', dict(status='continue'))
        self.request['patch']['resume_source_ref'] = fresh_ref
        final = self.prepare()
        self.assertTrue(record.finalize(self.root, self.summary, self.review(final))['ok'])


if __name__ == '__main__':
    unittest.main()
