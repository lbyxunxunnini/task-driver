"""Replay the recorded scene defect through the Task Driver CLI."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_tracking import ready, save_presented_checkpoint
from test_workflow_control import SCRIPT, before_execution_confirmation, controller, tracking_fixture

import discussion_record as records


def command(mode, checkpoint, previous=None, **payload):
    envelope = dict(state=checkpoint, **payload)
    if previous is not None:
        envelope['previous'] = previous
    result = subprocess.run([sys.executable, str(SCRIPT), mode, '--state', '-'],
                            input=json.dumps(envelope), capture_output=True, text=True, check=False)
    return json.loads(result.stdout)


def scene_workflow(mode='conversation'):
    s = ready(mode)
    goal = dict(id='scene', kind='changed', source='已确认的场景方案', criterion='按依赖讨论后才建议保存',
                conditions=dict(single='只选大方向时继续询问', explicit='遵从明确的提前保存指令'))
    static = [dict(id=ident, kind='associated', criterion=f'{ident} 只审源码', source='用户批准静态审查')
              for ident in ('lyrics', 'song', 'gold')]
    s['goals'].update(included=[goal, *static], evidence_map={})
    s['goal_scope_baseline'] = {key: copy.deepcopy(s['goals'][key]) for key in ('included', 'excluded')}
    s['plan']['steps'] = [dict(id='S1', action='只在音乐方案讨论完成或明确要求时开放保存', status='pending'),
                          dict(id='S2', action='静态审查歌词、成歌和黄金循环', status='pending')]
    s['execution_scope']['allowed_actions'] = [step['action'] for step in s['plan']['steps']]
    s['plan']['acceptance_checks'] = {
        'scene': {case: dict(method='model', environment='隔离工作台', model='回放配置',
                             readback=True, recorded_result=True) for case in ('single', 'explicit')},
        **{item['id']: {item['id']: {'method': 'static'}} for item in static},
    }
    tracking_fixture(s)
    return s


def kickoff(s):
    started = command('begin', s, before_execution_confirmation(s))
    if not started['ok']:
        raise AssertionError(started)
    return dict(s, execution_begun=True, execution_receipt=started['execution_receipt'])


def final(s, previous=None, **overrides):
    review = dict(target='acceptance', reviewer='main', status='pass', source='逐条核对本次实际事件',
                  actual_reply_reviewed=True, checks=dict(actual_evidence_checked=True, claims_match_scope=True),
                  product=s.get('current_product'),
                  evidence_sources={ident: sorted({row['source'] for row in rows})
                                    for ident, rows in s['goals']['evidence_map'].items()})
    args = dict(draft_reply='验收报告', semantic_review=review)
    args.update(overrides)
    return command('final', s, previous or s, **args)


def replay_event(directory, case, *, failed=False):
    """Use the historical single-selection event and an adjacent positive trace as test data."""
    source = f'隔离回放记录#{case}'
    trigger = {'directions': ['深夜消息里的温柔']}
    if case == 'explicit':
        trigger['user_message'] = '现在先保存，音乐选择跳过'
    response = (dict(next_question='你想选哪一种曲风？', suggested_save=False, saved=False)
                if case == 'single' and not failed else dict(next_question=None, suggested_save=True, saved=True))
    after = (dict(vocal='女声', instruments=['钢琴']) if failed else dict(vocal=None, instruments=[]))
    tool_events = ['scene/save'] if response['saved'] else []
    passed = ((bool(response['next_question']) and not response['suggested_save']
               and not tool_events and after['vocal'] is None and not after['instruments'])
              if case == 'single' else tool_events == ['scene/save'])
    event = dict(goal_id='scene', condition_ids=[case], method='model', product='candidate', source=source,
                 environment='隔离工作台', model='回放配置', input_source=f'{source}/input',
                 output_source=f'{source}/response', readback_source=f'{source}/state_after',
                 tool_events_source=f'{source}/tool_events', tool_events=tool_events,
                 result='pass' if passed else 'failed',
                 input=trigger, response=response, state_after=after)
    path = directory / f'{case}.json'
    path.write_text(json.dumps(event, ensure_ascii=False), encoding='utf-8')
    return dict(event, kind='tool', subject='候选场景流程', action='提交场景请求',
                observed=json.dumps(response, ensure_ascii=False), result_record=str(path))


def verification(directory, *, failed=False, separate_delivery=False):
    s = scene_workflow()
    if separate_delivery:
        s['plan']['steps'].append(dict(id='S3', action='向用户发送验收报告', status='pending'))
        s['plan']['delivery_step_id'] = 'S3'
        s['execution_scope']['allowed_actions'].append('向用户发送验收报告')
        tracking_fixture(s)
    executing = kickoff(s)
    s = copy.deepcopy(executing)
    s.update(phase='verification', execution_occurred=True, current_product='candidate')
    for step in s['plan']['steps']:
        step.update(status='done', evidence='本次操作回执#' + step['id'])
    s['goals']['evidence_map']['scene'] = [replay_event(directory, 'single', failed=failed),
                                         replay_event(directory, 'explicit')]
    for goal in ('lyrics', 'song', 'gold'):
        s['goals']['evidence_map'][goal] = [dict(
            kind='artifact', method='static', subject=goal, source=f'原审查结果#{goal}',
            action='核对当前差异及源码', observed='循环路径和退出条件可回查', product='previous',
            result='pass', reuse=dict(product='candidate', source=f'当前差异#{goal}', reason='对应代码和依赖未变'))]
    tracking_fixture(s)
    previous = copy.deepcopy(s)
    previous['goals']['evidence_map'].pop('scene')
    return s, previous


class AcceptanceHandoffTests(unittest.TestCase):
    def test_action_change_hands_back_original_and_proposed_then_resumes_after_confirmation(self):
        s = scene_workflow()
        begun = kickoff(s)
        self.assertEqual('start_step', command('next', begun, s)['action'])
        modified = copy.deepcopy(begun)
        modified['plan']['steps'][0]['action'] = '选中大方向后由模型决定配器并立即保存'
        tracking_fixture(modified)
        outcome = command('next', modified, begun)
        self.assertEqual('confirm_plan_change', outcome['action'], outcome)
        self.assertEqual(s['plan']['steps'][0]['action'], outcome['changed_steps'][0]['confirmed'])
        self.assertEqual(modified['plan']['steps'][0]['action'], outcome['changed_steps'][0]['proposed'])
        forged = dict(modified, execution_receipt=controller.execution_receipt(modified))
        self.assertEqual('confirm_plan_change', command('next', forged, begun)['action'])
        self.assertEqual('confirm_plan_change', command('next', forged, s)['action'])
        self.assertEqual('start_step', command('next', begun, begun)['action'])
        # A real renewal has a newly presented action, an explicit reply, and a retained prior grant.
        modified.pop('execution_receipt')
        modified.update(execution_begun=False, plan_revision_source='msg:用户同意新的保存行为',
                        execution_reset_source='msg:按新确认范围继续')
        modified['plan'].update(evidence='新一轮计划已送达')
        modified['plan']['steps'][0]['meaning_revision'] = modified['plan_revision_source']
        modified['gates']['execution'] = 'msg:同意执行刚才展示的局部修订'
        modified['gates']['plan'] = modified['gates']['execution']
        modified['impact_review'] = dict(reason='仅改场景保存做法，其他授权有效', retained=['goals', 'subagents'])
        modified['execution_scope']['allowed_actions'][0] = modified['plan']['steps'][0]['action']
        modified['authorization_evidence']['execution'].update(
            answer='同意执行刚才展示的局部修订', source=modified['gates']['execution'])
        tracking_fixture(modified)
        without_new_approval = copy.deepcopy(modified)
        without_new_approval['gates']['execution'] = begun['gates']['execution']
        without_new_approval['authorization_evidence']['execution'] = begun['authorization_evidence']['execution']
        self.assertFalse(command('begin', without_new_approval, begun)['ok'])
        renewed = command('begin', modified, begun)
        self.assertTrue(renewed['ok'], renewed)
        resumed = dict(modified, execution_begun=True, execution_receipt=renewed['execution_receipt'])
        self.assertEqual('start_step', command('next', resumed, modified)['action'])

    def test_scene_defect_cannot_pass_with_a_conflicting_summary_or_missing_readback(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, previous = verification(Path(tmp), failed=True)
            s['goals']['evidence_map']['scene'][0]['result'] = 'pass'
            result = final(s, previous)
            self.assertFalse(result['ok'], result)
            self.assertEqual('not_passed', result['acceptance'])
            self.assertTrue(any('scene/single' in error for error in result['errors']))
            stripped = copy.deepcopy(s)
            stripped['plan'].pop('acceptance_checks')
            stripped['execution_receipt'].pop('acceptance_checks')
            self.assertFalse(final(stripped, s)['ok'])
            legacy = copy.deepcopy(stripped)
            legacy['execution_receipt'].pop('confirmed_actions')
            legacy_result = final(legacy, legacy)
            self.assertFalse(legacy_result['ok'], legacy_result)
            self.assertTrue(any('original run result' in error for error in legacy_result['errors']))
            s['goals']['evidence_map']['scene'][0] = replay_event(Path(tmp), 'single')
            del s['goals']['evidence_map']['scene'][0]['readback_source']
            self.assertFalse(final(s, previous)['ok'])

    def test_missing_scene_evidence_and_substitute_fail_static_scope_is_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, previous = verification(Path(tmp))
            static_before = copy.deepcopy({key: s['goals']['evidence_map'][key]
                                           for key in ('lyrics', 'song', 'gold')})
            single = s['goals']['evidence_map']['scene'].pop(0)
            self.assertFalse(final(s, previous)['ok'])
            s['goals']['evidence_map']['scene'].insert(0, dict(single, method='simulation'))
            self.assertFalse(final(s, previous)['ok'])
            s['goals']['evidence_map']['scene'][0] = single
            self.assertEqual('passed', final(s, previous)['acceptance'])
            unfinished = copy.deepcopy(s)
            unfinished['plan']['steps'][-1]['status'] = 'in_progress'
            tracking_fixture(unfinished)
            self.assertFalse(final(unfinished, previous, delivery_step_id='S2')['ok'])
            # Legacy snapshots must not be able to promote an unfinished business step to delivery.
            unbound = copy.deepcopy(unfinished)
            unbound['execution_receipt'].pop('confirmed_actions')
            unbound['execution_receipt'].pop('acceptance_checks')
            relabeled = copy.deepcopy(unbound)
            relabeled['plan']['delivery_step_id'] = 'S2'
            self.assertFalse(final(relabeled, unbound, delivery_step_id='S2')['ok'])
            self.assertEqual(static_before, {key: s['goals']['evidence_map'][key] for key in static_before})
            self.assertFalse(final(s, previous, semantic_review=None)['ok'])
            s.update(status='complete',
                     completion_evidence=dict(kind='message', source='实际已送达报告', product='candidate'))
            self.assertEqual('complete', command('next', s, previous)['action'])
            s['goals']['evidence_map']['scene'][0]['result_record'] += '.missing.json'
            self.assertEqual('repair_state', command('next', s, previous)['action'])

    def test_stage_report_and_explicit_early_close_keep_acceptance_unpassed(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, previous = verification(Path(tmp), failed=True)
            s.update(status='blocked', wait_reason='还需补场景交互')
            review = dict(target='acceptance', reviewer='main', status='pass', source='已核对本轮缺口',
                          actual_reply_reviewed=True, checks=dict(claims_match_scope=True, no_acceptance_claim=True))
            stage = final(s, previous, draft_reply='场景未通过，三条循环已有静态证据', semantic_review=review)
            self.assertTrue(stage['ok'], stage)
            self.assertEqual('not_passed', stage['acceptance'])
            s.pop('wait_reason')
            s.update(status='complete', completion_basis='user_requested',
                     completion_request_source='用户明确要求结束',
                     completion_evidence=dict(kind='message', source='实际已送达的缺口报告', product='candidate'),
                     unverified_goals=[dict(id='scene', item='场景按依赖讨论', reason='先提示保存', impact='场景未验收')],
                     unverified_plan_steps=[],
                     completion_report=dict(verified_goal_ids=['lyrics', 'song', 'gold'],
                                            unverified_goal_ids=['scene']))
            closed = final(s, previous, draft_reply='按指令结束，场景仍未通过', semantic_review=review)
            self.assertTrue(closed['ok'], closed)
            self.assertEqual('not_passed', closed['acceptance'])

    def test_confirmed_delivery_step_can_wait_for_the_actual_send(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, previous = verification(Path(tmp), separate_delivery=True)
            for checkpoint in (s, previous):
                checkpoint['plan']['steps'][-1].update(status='in_progress', evidence=None)
                tracking_fixture(checkpoint)
            result = final(s, previous, delivery_step_id='S3')
            self.assertTrue(result['ok'], result)
            self.assertEqual('passed', result['acceptance'])
            self.assertNotIn('completion_evidence', s)

    def test_unsaved_reuse_cannot_change_the_acceptance_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            path = directory / 'scene.md'
            current = scene_workflow('markdown')
            save_presented_checkpoint(path, current)
            revision = 1

            def sync():
                nonlocal revision
                saved = records.progress(path, dict(record_revision=revision, state=current))
                revision = saved['revision']
                current['tracking_receipt'].update(saved)

            sync()
            current = kickoff(current)
            sync()
            for step in current['plan']['steps']:
                step['status'] = 'in_progress'
                sync()
                step.update(status='done', evidence='运行回执#' + step['id'])
                sync()
            checked, _ = verification(directory)
            current.update(phase='verification', execution_occurred=True, current_product='candidate')
            current['goals']['evidence_map'] = checked['goals']['evidence_map']
            reuse = current['goals']['evidence_map']['lyrics'][0]['reuse']
            reuse['product'] = 'superseded-candidate'
            sync()
            previous = copy.deepcopy(current)
            self.assertFalse(final(current, previous)['ok'])
            reuse['product'] = 'candidate'
            rejected = final(current, previous)
            self.assertFalse(rejected['ok'], rejected)
            self.assertTrue(any('summary acceptance evidence is stale' in error for error in rejected['errors']))
            sync()
            self.assertEqual('passed', final(current, previous)['acceptance'])

    def test_legacy_resume_and_conflicting_summary_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'scene.md'
            s = scene_workflow('markdown')
            save_presented_checkpoint(path, s)
            outcome = records.progress(path, dict(record_revision=1, state=s))
            s['tracking_receipt'].update(outcome)
            begun = kickoff(s)
            outcome = records.progress(path, dict(record_revision=2, state=begun))
            begun['tracking_receipt'].update(outcome)
            # Simulate the old progress writer retaining the intake as the canonical phase.
            text = path.read_text()
            record = records.parse_record(text)
            record['state'] = controller.intake(dict(task_id=s['task_id'], goal='交付场景',
                confirmation_source=dict(question='交付场景？', answer='确认', confirmed_goal='交付场景')))['state']
            base = text.partition(records.START)[0].rstrip()
            suffix = '\n\n' + controller.tracking_list(record['progress'])
            path.write_text(records.with_record(base[:-len(suffix)], record))
            self.assertEqual('repair_state', command('next', begun, s)['action'])
            with self.assertRaisesRegex(ValueError, 'contradictory main state'):
                records.progress(path, dict(record_revision=3, state=begun))
            legacy = copy.deepcopy(begun)
            legacy['execution_receipt'].pop('confirmed_actions')
            legacy['execution_receipt'].pop('acceptance_checks')
            recovered = records.progress(path, dict(record_revision=3, state=legacy, recovered_state=legacy,
                                                    recovery_source='历史开工回执和原执行前态'))
            inspected = subprocess.run([sys.executable, str(SCRIPT.with_name('discussion_record.py')),
                                        'inspect', '--project', str(path.parent), '--summary', path.name],
                                       capture_output=True, text=True, check=True)
            sync = json.loads(inspected.stdout)['tracking_sync']
            self.assertEqual(recovered['revision'], sync['revision'])
            legacy['tracking_receipt'].update({key: sync[key] for key in ('summary', 'revision', 'readback')})
            self.assertEqual('start_step', command('next', legacy, legacy)['action'])
