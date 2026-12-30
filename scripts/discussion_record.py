#!/usr/bin/env python3
"""Maintain one discussion record and derive its readable/checker projections.

Sources are references to externally supplied original material, not authenticated
by this program. The host must protect those files from the responding model.
"""
import argparse
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import sys
import tempfile

import workflow_control as workflow


START = '<!-- task-driver:record:v1 -->'
END = '<!-- /task-driver:record -->'
BLOCK = re.compile(re.escape(START) + r'\n```json\n(.*?)\n```\n' + re.escape(END), re.S)
GRAPH = re.compile(r'```mermaid\n(.*?)\n```', re.S)
TABLE = re.compile(r'^\| 你确认的要求 \| 当前做法或待决问题 \| 怎么验 \| 状态 \|\n(?:\|[^\n]*\|\n?)+', re.M)
RESOLVED = {'decided', 'delegated', 'excluded'}
REQUIREMENT_SOURCES = ('source_ref', 'constraint_source_ref', 'detail_source_ref')
REPORT_FIELDS = {'discussion_report_source', 'discussion_report_delivery_source',
                 'discussion_report_result', 'discussion_report_dependency_id', 'discussion_report_ref',
                 'discussion_report_delivery_ref'}
CLOSURE = '是否结束讨论并开始展示正式计划和验收目标？'


def local_path(project, value):
    if not isinstance(value, str) or not value:
        raise ValueError('a project-relative file path is required')
    path = (project / value).resolve()
    if project not in path.parents:
        raise ValueError('path must remain inside the project')
    return path


def load_json(path):
    return json_object(path.read_bytes())


def json_object(data):
    value = json.loads(data.decode('utf-8'))
    if not isinstance(value, dict):
        raise ValueError('JSON input must be an object')
    return value


def parse_record(text):
    matches = list(BLOCK.finditer(text))
    if not matches:
        if START in text or END in text:
            raise ValueError('incomplete canonical record block')
        return None
    if len(matches) != 1 or text.count(START) != 1 or text.count(END) != 1:
        raise ValueError('exactly one canonical record is required')
    record = json.loads(matches[0][1])
    if (not isinstance(record, dict) or record.get('version') != 1
            or record.get('view_version', 1) not in (1, 2)):
        raise ValueError('unsupported canonical record version')
    return record


def record_revision(record):
    revision = record.get('record_revision', 0) if record is not None else 0
    if type(revision) is not int or revision < 0:
        raise ValueError('invalid record_revision')
    return revision


def read_revision(path):
    return record_revision(parse_record(path.read_text(encoding='utf-8')))


def checked_sources(project, sources, summary):
    if not isinstance(sources, list):
        raise ValueError('sources must be a list of original file references')
    result = {}
    for source in sources:
        if not isinstance(source, dict) or not {'id', 'path'} <= source.keys():
            raise ValueError('source requires id and path')
        ident = source['id']
        if not isinstance(ident, str) or not ident or ident in result:
            raise ValueError('source ids must be nonempty and unique')
        path = local_path(project, source['path'])
        if path == summary or not path.is_file():
            raise ValueError('source must be an original file, not the generated summary')
        result[ident] = path.read_text(encoding='utf-8').splitlines()
    return result


def excerpt(reference, sources):
    if not isinstance(reference, dict) or set(reference) != {'source_id', 'start', 'end'}:
        raise ValueError('source_ref requires source_id and inclusive start/end lines')
    ident = reference['source_id']
    lines = sources.get(ident) if isinstance(ident, str) else None
    start, end = reference['start'], reference['end']
    if (lines is None or type(start) is not int or type(end) is not int
            or not 1 <= start <= end <= len(lines)):
        raise ValueError('source_ref does not address original material')
    return ' '.join(lines[start - 1:end]).strip()


def belongs_to_turn(reference, turn):
    return (isinstance(reference, dict) and reference.get('source_id') == turn.get('source_id')
            and all(type(part.get(key)) is int for part in (reference, turn) for key in ('start', 'end'))
            and turn['start'] <= reference['start'] <= reference['end'] <= turn['end'])


def source_span(reference, paths):
    return paths[reference['source_id']], reference['start'], reference['end']


def verify_resume(record, previous, previous_turn, patch, paths, sources):
    if previous.get('status') != 'paused' or record['state'].get('status') != 'continue':
        return False
    turn = record['turn']
    if 'answer' in turn:
        if (previous_turn and workflow.return_source_is_eligible(turn['id'], previous_turn['id'])
                and patch.get('resume_source_id', turn['id']) == turn['id']
                and workflow.nonempty_text(patch.get('resume_source'))):
            return True
        raise ValueError('resuming paused task requires a new user message after the pause')
    reference = patch.get('resume_source_ref')
    if reference is None:
        raise ValueError('resuming paused task requires source from the current user message')
    if not belongs_to_turn(reference, turn) or not excerpt(reference, sources):
        raise ValueError('resuming paused task requires source inside the current user message')

    # Keep the whole message range. Requoting a different line of an old
    # message, or registering its file under a second id, is still a replay.
    current = source_span(turn, paths)
    if 'resume_turns' not in record:
        # Older records retained only the last successful citation.
        last = previous.get('resume_source_ref')
        record['resume_turns'] = [deepcopy(last)] if last else []
    history = record['resume_turns']
    prior_messages = list(history)
    if previous_turn and 'answer' not in previous_turn:
        prior_messages.append(previous_turn)
    for prior in prior_messages:
        position = source_span(prior, paths)
        if (not workflow.return_source_is_eligible(turn['id'], prior.get('id'))
                or position[0] == current[0] and current[1] <= position[2]):
            raise ValueError('resuming paused task requires a new user message after the pause')
    history.append(deepcopy(turn))
    return True


def materialize(record, sources):
    state = deepcopy(record['state'])
    for group in ('decisions', 'confirmed_requirements'):
        for row in state.get(group, []):
            if 'source_ref' in row:
                row['source'] = excerpt(row.pop('source_ref'), sources)
            elif ('task_intake' not in state and 'progress' not in record
                  and (row.get('status') in RESOLVED or group == 'confirmed_requirements')):
                raise ValueError('resolved record requires original source_ref: ' + str(row.get('id')))
            if 'constraint_source_ref' in row:
                row['constraint_source'] = excerpt(row.pop('constraint_source_ref'), sources)
            if 'detail_source_ref' in row:
                row['detail_source'] = excerpt(row.pop('detail_source_ref'), sources)
    for key in list(state):
        if key.endswith('_source_ref'):
            state[key[:-4]] = excerpt(state.pop(key), sources)
    return state


def merge_patch(previous, patch):
    if not isinstance(patch, dict):
        raise ValueError('patch must be an object')
    state = deepcopy(previous)
    initialized = 'task_intake' in previous
    forbidden = {'task_id', 'task_intake', 'phase', 'gates', 'plan', 'goals', 'execution_begun',
                 'execution_receipt', 'branch_history', 'interruptions', 'discussion_closed',
                 'wait_evidence', 'discussion_closure_question_source', 'discussion_report_delivery_history'}
    for key, value in patch.items():
        entering_discussion = (key == 'phase' and initialized and previous.get('phase') == 'analysis'
                               and value == 'discussion')
        recording_analysis_wait = (key == 'wait_evidence' and initialized
                                   and previous.get('phase') == 'analysis'
                                   and patch.get('phase', 'analysis') == 'analysis'
                                   and patch.get('status') == 'wait_user')
        if key in forbidden and not (entering_discussion or recording_analysis_wait):
            raise ValueError('discussion renderer cannot change this boundary: ' + key)
        report_field = key.removesuffix('_ref') if key.endswith('_source_ref') else key
        if report_field in REPORT_FIELDS:
            if value is None:
                state.pop(report_field, None)
                if report_field.endswith('_source'):
                    state.pop(report_field + '_ref', None)
                continue
            if key.endswith('_source'):
                state.pop(key + '_ref', None)
            elif key.endswith('_source_ref'):
                state.pop(report_field, None)
        if not initialized and key.endswith('_source'):
            raise ValueError('use an original *_source_ref rather than free text: ' + key)
        if key not in ('decisions', 'confirmed_requirements'):
            state[key] = deepcopy(value)
            continue
        if not isinstance(value, list):
            raise ValueError(key + ' updates must be a list')
        records = state.setdefault(key, [])
        by_id = {row['id']: row for row in records}
        seen = set()
        for update in value:
            if not isinstance(update, dict) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]*', str(update.get('id', ''))):
                raise ValueError('record update requires a stable id')
            ident = update['id']
            if ident in ('goal', 'review', 'close'):
                raise ValueError('decision id is reserved for a workflow node: ' + ident)
            if ident in seen:
                raise ValueError('duplicate record update: ' + ident)
            seen.add(ident)
            if not initialized and any(field in update for field in ('source', 'detail_source', 'constraint_source')):
                raise ValueError('supply source references; repeated source/detail text is generated')
            old = by_id.get(ident)
            if old is not None:
                if (key == 'decisions' and update.get('status', old.get('status')) in RESOLVED
                        and update.get('status', old.get('status')) != old.get('status')
                        and not ('source_ref' in update or initialized and 'source' in update)):
                    raise ValueError('changed decision requires an original source_ref: ' + ident)
                for source_key in ('source', 'detail_source', 'constraint_source'):
                    if source_key in update and source_key + '_ref' not in update:
                        old.pop(source_key + '_ref', None)
                old.update(deepcopy(update))
            else:
                if not update.get('subject') and key == 'decisions':
                    raise ValueError('new decision requires its subject')
                records.append(deepcopy(update))
                by_id[ident] = records[-1]
    waiting_id = previous.get('wait_decision_id')
    if (waiting_id and state.get('status') == 'wait_user' and
            any(row['id'] == waiting_id and row.get('status') != 'pending'
                for row in state.get('decisions', []))):
        state['status'] = 'continue'
    if state.get('status') != 'wait_user':
        state.pop('wait_decision_id', None)
    # A response being prepared is not evidence of its delivery.
    if state.get('status') == 'continue':
        for key in ('wait_evidence', 'wait_reason', 'discussion_closure_question_source'):
            state.pop(key, None)
        if previous.get('status') == 'paused' and 'discussion_question_waiver_source_ref' not in patch:
            # The transition checker separately requires a fresh source for resuming.
            for key in ('discussion_question_waiver_source', 'discussion_question_waiver_source_ref'):
                state.pop(key, None)
    if state.get('phase') == 'discussion':
        old_stop = state.get('scope_limited') is True or state.get('local_only') is True
        for key in ('scope_limited', 'scope_limited_source', 'scope_limited_source_ref',
                    'local_only', 'local_done', 'local_only_read_only', 'local_only_source', 'local_only_source_ref'):
            state.pop(key, None)
        if old_stop and state.get('status') == 'continue':
            state.pop('discussion_question_waiver_source', None)
            state.pop('discussion_question_waiver_source_ref', None)
    return state


def route_record(state, decision_id=None, *, previous_id=None, legacy_order=False, historical_view=False):
    if state.get('phase') != 'discussion' or state.get('interruptions'):
        raise ValueError('use the existing workflow for other phases or active interruptions; record not modified')
    routed = workflow.route(state, historical_view=historical_view)
    if routed.get('errors'):
        raise ValueError(json.dumps(routed, ensure_ascii=False))
    action = routed.get('action')
    if action == 'request_plan_transition':
        return 'plan_transition', None, routed
    if action == 'paused':
        return 'waived', None, routed
    if action == 'discussion_report':
        return 'discussion_report', None, routed
    pending = [row for row in state.get('decisions', [])
               if row.get('status') == 'pending' and row.get('blocks_plan', True) is not False]
    reporting = workflow.current_discussion_report(state)
    if (pending or reporting) and action in ('resolve_pending', 'continue_discussion', 'wait_user'):
        if legacy_order and not reporting:
            return 'decision', pending[0]['id'], routed
        eligible = [row['id'] for row in workflow.ready_discussion_questions(state)]
        if routed.get('decision_id'):
            eligible = [routed['decision_id']]
        if not eligible:
            raise ValueError('no blocking question is ready; reconcile unresolved decision dependencies')
        if decision_id is None:
            if len(eligible) == 1:
                decision_id = eligible[0]
            elif previous_id in eligible:
                decision_id = previous_id
        if decision_id not in eligible:
            raise ValueError('choose decision_id for the current priority among ready questions: ' + ', '.join(eligible))
        return 'decision', decision_id, routed
    raise ValueError('renderer does not own this handoff; use existing workflow: ' + str(action))


def saved_route(record, state):
    if 'task_intake' in state and state['phase'] == 'analysis':
        return 'intake', None, workflow.route(state)
    return route_record(state, record.get('decision_id'), legacy_order=record.get('view_version', 1) == 1,
                        historical_view=True)


def rows_for(state):
    rows = []
    for group in ('confirmed_requirements', 'decisions'):
        for row in state.get(group, []):
            rows.append((row, 'confirmed' if group == 'confirmed_requirements' else row['status']))
    return rows


def separate_template_dependencies(template, state):
    """Detach standalone dependency edges so they are emitted from current records only."""
    edges = {(parent, row['id']) for row, _ in rows_for(state)
             for parent in row.get('depends_on', []) if isinstance(parent, str)}
    remaining = []
    labels = {}
    for line in template.splitlines():
        edge = re.fullmatch(r'\s*([\w-]+)\s*-->\s*(\|[^|\n]*\|)?\s*([\w-]+)\s*;?\s*', line)
        if not edge or (edge[1], edge[3]) not in edges:
            remaining.append(line)
        elif edge[2]:
            labels.setdefault(edge[3], {})[edge[1]] = edge[2]
    return '\n'.join(remaining), labels


def generate_graph(template, state, kind, decision_id, *, legacy_view=False, dependency_labels=None):
    # Keep existing topology, unknown nodes and historical branches. Only known
    # decision labels/current position and new decision edges are projections.
    graph = template.replace('当前位置：', '').replace('当前位置:', '')
    if not re.search(r'(?<![\w-])goal\[', graph):
        goal = state.get('goal') or state.get('task_intake', {}).get('goal', '目标')
        graph += '\n goal["' + workflow.mermaid_text(goal) + '"]'
    parents = {}
    for group in state.get('decision_groups', []):
        parent = 'group_' + group['id']
        graph += '\n goal --> ' + parent + '["' + group['id'] + '"]'
        parents.update(dict.fromkeys(group['items'], parent))
    rows = rows_for(state)
    if legacy_view:
        rows = [(row, status) for row, status in rows if status != 'confirmed']
    record_ids = {row['id'] for row, _ in rows}
    for row, status in rows:
        ident = row['id']
        label = ('已确认：' + row['value'] if status == 'confirmed' else
                 row['subject'] + '：' + str(row.get('value') or row.get('question') or status))
        if ident == decision_id:
            label = '当前位置：' + label
        definition = ident + '["' + workflow.mermaid_text(label) + '"]'
        # Current-position punctuation must remain visible to the existing checker.
        definition = definition.replace('当前位置#65306;', '当前位置：')
        pattern = r'(?<![\w-])' + re.escape(ident) + r'\[(?:"[^"\n]*"|[^\]\n]*)\]'
        graph, count = re.subn(pattern, lambda match: definition, graph)
        if not count:
            graph += '\n ' + parents.get(ident, 'goal') + ' --> ' + definition
        dependencies = row.get('depends_on', [])
        if not isinstance(dependencies, list) or any(not isinstance(key, str) for key in dependencies):
            raise ValueError('depends_on requires a list of record ids: ' + ident)
        for dependency in dependencies:
            if dependency not in record_ids:
                raise ValueError('unknown decision dependency: ' + dependency)
            caption = (dependency_labels or {}).get(ident, {}).get(dependency, '')
            graph += '\n ' + dependency + ' -->' + caption + ' ' + ident
    if kind in ('intake', 'discussion_report'):
        label = ('调查事实和待决事项' if state['phase'] == 'analysis' else state['next_action'])
        graph += '\n goal --> intake_analysis["当前位置：' + workflow.mermaid_text(label) + '"]'
    elif kind != 'decision':
        label = '当前位置：待发送收口问题' if kind == 'plan_transition' else '当前位置：暂停'
        pattern = r'(?<![\w-])close\[(?:"[^"\n]*"|[^\]\n]*)\]'
        graph, count = re.subn(pattern, lambda match: 'close["' + label + '"]', graph)
        if not count:
            graph += '\n goal --> close["' + label + '"]'
    return graph.strip()


def generate_table(state):
    names = {'pending': '待答', 'decided': '已决定', 'delegated': '已委托',
             'excluded': '已排除', 'confirmed': '已确认'}
    lines = ['| 你确认的要求 | 当前做法或待决问题 | 怎么验 | 状态 |', '| --- | --- | --- | --- |']
    for row, status in rows_for(state):
        cells = [row['id'] + ' ' + str(row.get('value') or row.get('subject')),
                 row.get('implementation') or row.get('question') or '待形成做法',
                 row.get('verification') or '待明确验法', names.get(status, status)]
        lines.append('| ' + ' | '.join(str(cell).replace('|', r'\|').replace('\n', ' ') for cell in cells) + ' |')
    return '\n'.join(lines)


def overview_source(request, sources, turn):
    if not isinstance(request, dict) or set(request) != {'views', 'source_ref'}:
        raise ValueError('overview requires views and its original user source_ref')
    views = request['views']
    if (not isinstance(views, list) or not views or
            any(view not in ('graph', 'table') for view in views) or len(set(views)) != len(views)):
        raise ValueError('overview.views must select graph, table or both without duplicates')
    source = excerpt(request['source_ref'], sources)
    if not source:
        raise ValueError('overview requires the original request to show those views')
    if not belongs_to_turn(request['source_ref'], turn):
        raise ValueError('overview request must come from the current user message')
    return source


def draft_for(record, state, kind, decision_id, rendered):
    parts = ['**任务驱动 · 讨论阶段**']
    introduction = record.get('introduction', '').strip()
    if introduction:
        parts.append(introduction)
    if 'overview' in record:
        if workflow.contains_internal_overview(introduction):
            raise ValueError('select requested views in overview instead of copying them into the introduction')
        visible_summary = rendered.split(START, 1)[0]
        for view in record['overview']['views']:
            pattern = GRAPH if view == 'graph' else TABLE
            parts.append(pattern.search(visible_summary)[0].strip())
    if kind == 'plan_transition':
        for row, status in rows_for(state):
            if status not in RESOLVED | {'confirmed'}:
                continue
            label = row.get('value') or row.get('subject')
            if row.get('business_context'):
                label += '（' + row['business_context'] + '）'
            if not row.get('implementation') or not row.get('verification'):
                raise ValueError('supply implementation and verification once: ' + row['id'])
            parts.append(f"- {label}：{row['implementation']}，核验时{row['verification']}。")
        parts.append(CLOSURE)
    elif kind == 'decision':
        row = next(item for item in state['decisions'] if item['id'] == decision_id)
        parts.append(row['question'])
    elif kind == 'discussion_report':
        parts.append(state['discussion_report_result'])
    elif not introduction:
        raise ValueError('paused response requires a scoped explanation')
    return '\n\n'.join(parts)


def render(record, state, kind, decision_id, sources):
    text = record['legacy_text']
    legacy_view = record.get('view_version', 1) == 1
    graph = generate_graph(record['graph_template'], state, kind, decision_id, legacy_view=legacy_view,
                           dependency_labels=record.get('dependency_labels'))
    graph_block = '```mermaid\n' + graph + '\n```'
    table = generate_table(state)
    text, ngraph = GRAPH.subn(lambda match: graph_block if legacy_view else '', text)
    text, ntable = TABLE.subn(lambda match: table + '\n' if legacy_view else '', text)
    if ngraph != 1 or ntable != 1:
        raise ValueError('legacy summary must contain one supported Mermaid block and one requirement table')
    turn = record['turn']
    answer = (' '.join(turn['answer'].split()) if 'answer' in turn else
              excerpt({key: value for key, value in turn.items() if key != 'id'}, sources))
    turn_lines = [('本轮消息', record['turn']['id']), ('本轮答复', answer)]
    for label, value in turn_lines:
        text, count = re.subn('^' + label + r'：.*$', lambda match: label + '：' + value if legacy_view else '',
                              text, flags=re.M)
        if count != 1:
            raise ValueError('summary requires exactly one ' + label)
    if not legacy_view:
        # Old summaries can express the current action and decisions in arbitrary prose/tables.
        # Preserve that context as dated material; never reuse it as the live projection.
        history_lines = text.strip().splitlines()
        title = history_lines.pop(0) if history_lines and history_lines[0].startswith('# ') else '# 任务摘要'
        if kind == 'decision':
            row = next(row for row in state['decisions'] if row['id'] == decision_id)
            current = f"当前待决事项：{decision_id} {row['question']}"
        elif kind == 'intake':
            current = '当前动作：核对目标相关事实和待决事项'
        elif kind == 'discussion_report':
            current = '当前动作：' + state['next_action']
        elif kind == 'plan_transition':
            current = '当前动作：准备询问是否结束讨论并展示计划与验收目标'
        else:
            current = '当前暂停：' + state['wait_reason']
        sections = [title, '## 当前讨论状态', current, '\n'.join(label + '：' + value for label, value in turn_lines),
                    graph_block, table]
        history = '\n'.join(history_lines).strip()
        if history:
            sections.extend(['## 迁移时的历史记录', '\n'.join('> ' + line if line else '>' for line in history.splitlines())])
        text = '\n\n'.join(sections)
    return with_record(text, record), answer


def with_record(text, record):
    if 'progress' in record:
        text = text.rstrip() + '\n\n' + workflow.tracking_list(record['progress'])
    canonical = START + '\n```json\n' + json.dumps(record, ensure_ascii=False, indent=2) + '\n```\n' + END
    return text.rstrip() + '\n\n' + canonical + '\n'


def progress(summary, request, *, project=None):
    """Commit the execution checkpoint and its checklist in the same revision."""
    text = summary.read_text(encoding='utf-8')
    record = parse_record(text)
    expected = request.get('record_revision')
    if record is None or type(expected) is not int or expected != record_revision(record):
        raise ValueError('progress requires the current canonical summary revision')
    state = request['state']
    if (not isinstance(state, dict) or not workflow.nonempty_text(state.get('task_id'))
            or state['task_id'] != record['state'].get('task_id')):
        raise ValueError('progress requires the same task_id as the canonical summary')
    snapshot = workflow.tracking_snapshot(state)
    plan = state['plan']
    if plan.get('presented') is not True or not workflow.nonempty_text(plan.get('evidence')):
        raise ValueError('progress requires a presented plan with evidence')
    revision_source = state.get('plan_revision_source')
    revised = workflow.has_new_source(revision_source, record.get('progress_revision_source'))
    before, _, after = text.partition(START)
    if after.split(END, 1)[1].strip():
        raise ValueError('preserve content following the record before updating progress')
    before = before.rstrip()
    old = record.get('progress')
    sources = checked_sources(project or summary.parent, record['sources'], summary)
    previous = materialize(record, sources)
    if old is None and previous.get('phase') not in ('planning', 'goals', 'execution', 'verification', 'review'):
        # A task may have presented and confirmed its plan in chat after its last saved discussion.
        presented = request.get('previous')
        if (not isinstance(presented, dict) or presented.get('task_id') != state['task_id']
                or presented.get('phase') not in ('planning', 'goals')
                or not presented.get('plan', {}).get('presented') or not presented.get('goals', {}).get('presented')
                or workflow.validate_previous(presented)):
            raise ValueError('first progress requires the actual checked state of the presented plan and goals')
        original_intake = previous.get('task_intake')
        if original_intake and presented.get('task_intake') != original_intake:
            raise ValueError('retain the original task intake confirmation in the planning checkpoint')
        errors = workflow.validate_execution_confirmation(presented, state, renewing=False)
        if errors:
            raise ValueError('; '.join(errors))
        record['discussion_checkpoint'] = record['state']
        previous = presented
    if old is not None:
        if old['local_goal_id'] != snapshot['local_goal_id']:
            raise ValueError('cannot replace progress of a different local goal')
        previous_plan = dict(steps=old['steps'], presented=True, evidence=record.get('progress_plan_source'))
        if previous_plan['evidence'] != plan['evidence'] and not revised:
            raise ValueError('changed plan evidence requires a new plan_revision_source')
        errors = workflow.validate_step_transition(previous_plan, plan, revision_source, both_executing=True)
        if errors:
            raise ValueError('; '.join(errors))
        current = {step['id']: step for step in snapshot['steps']}
        for step in old['steps']:
            updated = current.get(step['id'])
            if step['status'] == 'done' and updated != step:
                if not revised:
                    raise ValueError('changing completed work requires a new plan_revision_source')
                record.setdefault('progress_history', []).append({
                    'revision': expected, 'previous': step, 'source': revision_source})
        suffix = '\n\n' + workflow.tracking_list(old)
        if not before.endswith(suffix):
            raise ValueError('checklist changed outside the record; reconcile before writing')
        before = before[:-len(suffix)]
        if not checkpoint_matches_progress(previous, old):
            recovered = request.get('recovered_state')
            if (not isinstance(recovered, dict) or recovered.get('task_id') != previous['task_id']
                    or not workflow.nonempty_text(request.get('recovery_source'))
                    or not checkpoint_matches_progress(recovered, old)
                    or (any(step['status'] != 'pending' for step in old['steps'])
                        and recovered.get('execution_begun') is not True)
                    or workflow.validate_previous(recovered)):
                raise ValueError('contradictory main state and progress; recover the last checked execution state')
            record['recovered_checkpoint'] = {
                'revision': expected, 'previous': record['state'], 'source': request['recovery_source']}
            previous = recovered
    if state.get('phase') not in ('execution', 'verification', 'review'):
        raise ValueError('execution progress requires an execution, verification or review checkpoint')
    if any(step['status'] != 'pending' for step in snapshot['steps']) and state.get('execution_begun') is not True:
        raise ValueError('progressed steps require execution begin and its receipt')
    if workflow.execution_plan_change(state, previous):
        raise ValueError('confirmed execution plan changed; run next and obtain the user decision before saving progress')
    if (old is not None and previous.get('phase') == 'execution'
            and previous.get('execution_begun') is not True
            and state.get('execution_begun') is True and 'goal_plan_start' in state):
        previous = dict(previous, goal_plan_start=state['goal_plan_start'])
    errors = workflow.validate(state, before_plan_sync=True)
    errors.extend(workflow.validate_transition(previous, state, before_plan_sync=True))
    if errors:
        raise ValueError('; '.join(errors))
    if revised:
        record['progress_revision_source'] = revision_source
    graph = generate_graph(record['graph_template'], state, 'discussion_report', None,
                           dependency_labels=record.get('dependency_labels'))
    before = GRAPH.sub(lambda _: '```mermaid\n' + graph + '\n```', before, count=1)
    before = TABLE.sub(lambda _: generate_table(state) + '\n', before, count=1)
    before = re.sub(r'^## 当前(?:讨论|任务)状态\n\n当前[^\n]*',
                    lambda _: '## 当前任务状态\n\n当前动作：' + ' '.join(state['next_action'].split()),
                    before, count=1, flags=re.M)
    record.update(state=deepcopy(state), progress=snapshot, progress_plan_source=plan['evidence'],
                  record_revision=expected + 1)
    data = with_record(before, record)
    if parse_record(data) != record:
        raise ValueError('invalid progress record')
    saved = atomic_write(summary, data.encode('utf-8'), expected, expected + 1).decode('utf-8')
    if saved != data:
        raise ValueError('progress readback mismatch')
    saved_record = parse_record(saved)
    return {'ok': True, 'summary': str(summary), 'revision': expected + 1,
            'readback': saved_record['progress'], 'checklist': workflow.tracking_list(snapshot)}


def checkpoint_matches_progress(state, snapshot):
    try:
        return workflow.tracking_snapshot(state) == snapshot
    except (ValueError, KeyError, TypeError):
        return False


def changed_readback(original, saved, previous, current, target, turn, source_paths, sources, patch):
    """Return the current turn and affected fragments from the verified snapshots."""
    original = original.split(START, 1)[0]
    saved = saved.split(START, 1)[0]
    old_graph, new_graph = GRAPH.search(original), GRAPH.search(saved)
    before = {row['id']: row for row, _ in rows_for(previous)}
    after = {row['id']: row for row, _ in rows_for(current)}
    updates = {row['id']: row for group in ('decisions', 'confirmed_requirements') for row in patch.get(group, [])}
    changed = updates.keys() | (before.keys() ^ after.keys())
    affected = set(changed)
    while True:
        dependents = {ident for rows in (before, after) for ident, row in rows.items()
                      if affected.intersection(row.get('depends_on', []))}
        if dependents <= affected:
            break
        affected.update(dependents)
    affected.add(target)

    sections = [saved[:new_graph.start()].strip()]
    for label, graph in (('原讨论图', old_graph), ('已保存讨论图', new_graph)):
        fragments = []
        for line in graph[1].splitlines():
            nodes, edges = workflow.discussion_graph_parts([line])
            if affected.intersection(nodes) or any(a in affected or b in affected for a, b in edges):
                fragments.append(line)
        if fragments:
            sections.append(label + '\n' + '\n'.join(fragments))

    new_lines = dict(zip(after, TABLE.search(saved)[0].splitlines()[2:]))
    table_fields = {'value', 'status', 'implementation', 'verification'}
    turn_span = None if 'answer' in turn else source_span(turn, source_paths)
    quotes = {}
    for ident in dict.fromkeys((*before, *after)):
        if ident not in affected:
            continue
        new = new_lines.get(ident)
        if new is not None:
            sections.append(new)
        if ident in changed:
            old_row, new_row = before.get(ident, {}), after.get(ident, {})
            touched = updates.get(ident, old_row).keys()
            old_values = {key: old_row[key] for key in sorted(table_fields & old_row.keys() & touched)}
            if old_values:
                sections.append(ident + ' 原值 ' + json.dumps(old_values, ensure_ascii=False))
            shown_fields = {'id', 'depends_on', *table_fields, *REQUIREMENT_SOURCES}
            fields = {key: {'原': old_row.get(key), '现': new_row.get(key)}
                      for key in sorted(touched - shown_fields)}
            if fields:
                sections.append(ident + ' 其他字段变化 ' + json.dumps(fields, ensure_ascii=False))
            for label, row in (('原依据', old_row), ('现依据', new_row)):
                refs = []
                for key in REQUIREMENT_SOURCES:
                    ref = row.get(key)
                    if ref is None or (label == '原依据' and ref == new_row.get(key)):
                        continue
                    span = source_span(ref, source_paths)
                    location = f"{ref['source_id']} {ref['start']}–{ref['end']}"
                    if span != turn_span and span not in quotes:
                        quotes[span] = (location, excerpt(ref, sources))
                    source = '本轮答复' if span == turn_span else quotes[span][0]
                    refs.append(f'{key} {location}' + (f'（见 {source}）' if source != location else ''))
                if refs:
                    sections.append(f"{ident} {label} " + '、'.join(refs))
    sections.extend(f"{location}：{quote}" for location, quote in quotes.values())
    return '\n\n'.join(sections)


@contextmanager
def summary_write_lock(directory):
    # Lock a stable object: replacing a summary changes the inode of the file itself.
    if os.name == 'nt':
        import msvcrt
        flags = os.O_CREAT | os.O_RDWR | os.O_TEMPORARY
        fd = os.open(directory / '.discussion-write.lock', flags, 0o600)
        try:
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            yield
        finally:
            os.close(fd)
    else:
        import fcntl
        fd = os.open(directory, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


def atomic_write(path, data, expected, revision):
    fd, temporary = tempfile.mkstemp(prefix='.discussion-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        with summary_write_lock(path.parent):
            if expected is None:
                os.link(temporary, path)
            else:
                if read_revision(path) != expected:
                    raise ValueError('summary changed concurrently; reread before retrying')
                os.replace(temporary, path)
            saved = path.read_bytes()
            if record_revision(parse_record(saved.decode('utf-8').replace('\r\n', '\n'))) != revision:
                raise ValueError('summary changed during readback; reread before retrying')
            return saved
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def verify_interpretation_corrections(record, previous_raw, request, previous_turn):
    """Allow explicit same-message extraction repairs, never a new user decision."""
    corrections = request.get('interpretation_corrections', [])
    if not isinstance(corrections, list):
        raise ValueError('interpretation_corrections must be a list of id/reason objects')
    if not corrections:
        return set()
    state = record['state']
    if (not previous_turn or turn_reference(previous_turn) != turn_reference(record['turn'])
            or state.get('phase') != 'discussion'
            or state.get('status') != 'continue'
            or state.get('plan', {}).get('presented') is True
            or state.get('execution_begun') is True):
        raise ValueError('interpretation correction requires the same message before plan/execution')
    previous_rows = {row['id']: row for row in previous_raw.get('decisions', [])}
    rows = {row['id']: row for row in state.get('decisions', [])}
    verified = set()
    for correction in corrections:
        if (not isinstance(correction, dict) or set(correction) != {'id', 'reason'}
                or not isinstance(correction['reason'], str) or not correction['reason'].strip()):
            raise ValueError('interpretation correction requires its id and actual reason')
        ident = correction['id']
        old, new = previous_rows.get(ident), rows.get(ident)
        if (ident in verified or old is None or new is None or not old.get('source_ref')
                or any(old.get(key) != new.get(key) for key in ('source_ref', 'status', 'meaning_revision'))):
            raise ValueError('interpretation correction must preserve source, meaning revision and status: ' + str(ident))
        if not belongs_to_turn(new['source_ref'], record['turn']):
            raise ValueError('interpretation correction source must be inside the same actual message: ' + ident)
        verified.add(ident)
        record.setdefault('interpretation_history', []).append({
            'id': ident, 'turn': deepcopy(record['turn']), 'source_ref': deepcopy(new['source_ref']),
            'previous_value': old.get('value'), 'value': new.get('value'), 'reason': correction['reason']})
    return verified


def turn_reference(turn):
    return {key: value for key, value in turn.items() if key != 'answer'}


def verify_meaning_revisions(record, previous, patch, paths, sources, *, migrating):
    """Bind declared semantic changes to fresh evidence by reference."""
    verified = set()
    state = record['state']
    turn = record['turn']
    for group in ('decisions', 'confirmed_requirements'):
        old_rows = {row['id']: row for row in previous.get(group, [])}
        updates = {row['id']: row for row in patch.get(group, [])}
        for row in state.get(group, []):
            ident = row['id']
            old = old_rows.get(ident, {})
            revision = row.get('meaning_revision')
            if revision == old.get('meaning_revision'):
                continue
            if not workflow.nonempty_text(revision):
                raise ValueError('meaning_revision requires a new source ID: ' + ident)
            history = [old]
            for change in record.get('decision_history', []):
                if change['group'] == group and change['id'] == ident:
                    history.extend((change['previous'], change['replacement']))
            if any(revision == prior.get('meaning_revision') for prior in history):
                raise ValueError('meaning_revision cannot reuse an earlier source ID: ' + ident)
            spans = [source_span(prior[key], paths) for prior in history
                     for key in REQUIREMENT_SOURCES if key in prior]
            if migrating:
                # Binding a legacy citation does not make it a new source.
                spans.extend(source_span(row[key], paths) for key in REQUIREMENT_SOURCES
                             if key in row and key != 'detail_source_ref' and old.get(key[:-4]))
            for key in REQUIREMENT_SOURCES:
                ref = row.get(key)
                if not isinstance(ref, dict) or ref.get('source_id') != revision or not excerpt(ref, sources):
                    continue
                path, start, end = source_span(ref, paths)
                if any(
                        sources[revision][line - 1].strip() and
                        not any(path == old_path and first <= line <= last for old_path, first, last in spans)
                        for line in range(start, end + 1)):
                    verified.add(ident)
                    break
            else:
                if ('answer' in turn and revision == turn['id']
                        and any(workflow.nonempty_text(updates.get(ident, {}).get(key[:-4]))
                                for key in REQUIREMENT_SOURCES)):
                    verified.add(ident)
                    continue
                raise ValueError('meaning_revision requires fresh supporting evidence: ' + ident)
    goal_revision = state.get('goal_revision')
    if goal_revision != previous.get('goal_revision'):
        ref = patch.get('goal_revision_source_ref',
                        {key: turn[key] for key in ('source_id', 'start', 'end') if key in turn})
        history = record.setdefault('goal_revision_history', [])
        original = belongs_to_turn(ref, turn) and ref['source_id'] == goal_revision and excerpt(ref, sources)
        inline = 'answer' in turn and goal_revision == turn['id']
        if (not workflow.nonempty_text(goal_revision)
                or any(goal_revision == item['revision'] for item in history)
                or not (original or inline)):
            raise ValueError('goal_revision requires a new source ID and current user evidence')
        if previous.get('goal_revision'):
            history.append({'revision': previous['goal_revision'], 'goal': previous.get('goal'),
                            'source_ref': previous.get('goal_revision_source_ref')})
        if original:
            state['goal_revision_source_ref'] = deepcopy(ref)
        else:
            state.pop('goal_revision_source_ref', None)
    return verified


def retain_replaced_decisions(record, previous, corrections):
    for group in ('decisions', 'confirmed_requirements'):
        fields = ('value', 'implementation', 'verification', 'meaning_revision')
        if group == 'decisions':
            fields += ('status',)
        old_rows = {row['id']: row for row in previous.get(group, [])}
        for row in record['state'].get(group, []):
            old = old_rows.get(row['id'])
            if not old:
                continue
            replaced_reference = group == 'confirmed_requirements' and any(
                key in old and old[key] != row.get(key) for key in REQUIREMENT_SOURCES)
            if not replaced_reference and all(old.get(key) == row.get(key)
                                              for key in ('meaning_revision', 'status')):
                continue
            if group == 'decisions' and (old.get('status') not in RESOLVED or row['id'] in corrections):
                continue
            change = {'group': group, 'id': row['id'], 'turn': deepcopy(record['turn'])}
            for label, version in [('previous', old), ('replacement', row)]:
                sources = [key if key in version else key.removesuffix('_ref')
                           for key in REQUIREMENT_SOURCES]
                change[label] = {key: deepcopy(version[key]) for key in (*fields, *sources) if key in version}
            record.setdefault('decision_history', []).append(change)


def initialize(summary, request):
    initial = workflow.intake(request)
    if initial['action'] != 'initialize_record':
        raise ValueError('initialize requires the confirmed goal and its actual source')
    state = initial['state']
    confirmation = state['task_intake']['confirmation_source']
    record = {'version': 1, 'view_version': 2, 'record_revision': 1, 'state': state, 'sources': [],
              'turn': {'id': '目标理解确认', 'answer': confirmation}, 'graph_template': 'flowchart TD',
              'legacy_text': '# 任务摘要\n\n本轮消息：\n本轮答复：\n\n```mermaid\nflowchart TD\n```\n\n'
                             + generate_table({'decisions': []}) + '\n'}
    text, _ = render(record, state, 'intake', None, {})
    summary.parent.mkdir(parents=True, exist_ok=True)
    saved = atomic_write(summary, text.encode('utf-8'), None, record['record_revision'])
    return {'ok': True, 'action': 'continue_analysis', 'record_revision': record['record_revision'], 'state': state,
            'summary_readback': saved.decode('utf-8').split(START, 1)[0].rstrip()}


def prepare(project, summary, request):
    readback = request.get('readback', 'full')
    if readback not in ('full', 'changes'):
        raise ValueError('readback must be full or changes')
    original_bytes = summary.read_bytes()
    original = original_bytes.decode('utf-8').replace('\r\n', '\n')
    record = parse_record(original)
    expected = request.get('record_revision')
    if type(expected) is not int or expected != record_revision(record):
        raise ValueError('record_revision must match the current summary')
    migrating = record is None
    can_read_changes = False
    if record is None:
        legacy = request.get('legacy_state', {})
        path = local_path(project, legacy.get('path'))
        graphs = list(GRAPH.finditer(original))
        if len(graphs) != 1:
            raise ValueError('legacy graph cannot be migrated without loss')
        record = {'version': 1, 'state': load_json(path), 'sources': [],
                  'legacy_text': original, 'graph_template': graphs[0][1]}
    else:
        can_read_changes = (record.get('view_version') == 2 and record.get('decision_id') is not None
                            and GRAPH.search(original) is not None and TABLE.search(original) is not None)
    if record.get('view_version', 1) == 1:
        record['graph_template'], labels = separate_template_dependencies(record['graph_template'], record['state'])
        if labels:
            record['dependency_labels'] = labels
    registered = {}
    for registrations in (record['sources'], request.get('sources', [])):
        if not isinstance(registrations, list):
            raise ValueError('sources must be a list of original file references')
        seen = set()
        for source in registrations:
            if not isinstance(source, dict) or not {'id', 'path'} <= source.keys():
                raise ValueError('source requires id and path')
            ident, path = source['id'], source['path']
            if not workflow.nonempty_text(ident) or ident in seen:
                raise ValueError('source ids must be nonempty and unique')
            seen.add(ident)
            path = local_path(project, path).relative_to(project).as_posix()
            if ident in registered and path != registered[ident]['path']:
                raise ValueError('an original source id cannot be rebound')
            registered.setdefault(ident, {'id': ident, 'path': path})
    record['sources'] = list(registered.values())
    sources = checked_sources(project, record['sources'], summary)
    source_paths = {ident: local_path(project, source['path']) for ident, source in registered.items()}
    previous = deepcopy(record['state']) if migrating else materialize(record, sources)
    previous_raw = deepcopy(record['state'])
    previous_turn = deepcopy(record.get('turn'))
    patch = request.get('patch', {})
    record['state'] = merge_patch(record['state'], patch)
    previous_ids = {row['id'] for row, _ in rows_for(previous)}
    for row, _ in rows_for(record['state']):
        if row['id'] not in previous_ids and re.search(
                r'(?<![\w-])' + re.escape(row['id']) + r'\[', record['graph_template']):
            raise ValueError('new decision id collides with a historical graph node: ' + row['id'])
    record['turn'] = request['turn']
    if (not isinstance(record['turn'], dict)
            or not isinstance(record['turn'].get('id'), str)
            or not record['turn']['id'].strip()
            or len(record['turn']['id'].splitlines()) != 1):
        raise ValueError('turn requires a single-line actual message id')
    inline_turn = 'task_intake' in record['state'] and set(record['turn']) == {'id', 'answer'}
    if inline_turn and (not isinstance(record['turn']['answer'], str) or not record['turn']['answer'].strip()):
        raise ValueError('turn.answer requires the actual user message excerpt')
    if not inline_turn and set(record['turn']) != {'id', 'source_id', 'start', 'end'}:
        raise ValueError('turn needs the original source range')
    if previous.get('status') != 'paused' and record['state'].get('status') == 'paused':
        pause_ref = patch.get('discussion_question_waiver_source_ref')
        if not (inline_turn and previous_turn
                and workflow.return_source_is_eligible(record['turn']['id'], previous_turn['id'])
                and patch.get('discussion_question_waiver_source_id', record['turn']['id']) == record['turn']['id']
                and workflow.nonempty_text(patch.get('discussion_question_waiver_source'))
                or belongs_to_turn(pause_ref, record['turn'])):
            raise ValueError('new discussion pause must cite the actual current user message')
    record['introduction'] = request.get('introduction', '')
    if 'overview' in request:
        overview_source(request['overview'], sources, record['turn'])
        record['overview'] = deepcopy(request['overview'])
    else:
        record.pop('overview', None)
    corrections = verify_interpretation_corrections(record, previous_raw, request, previous_turn)
    verified_checks = verify_meaning_revisions(record, previous_raw, patch, source_paths, sources,
                                               migrating=migrating)
    if corrections and 'discussion_coverage' not in patch:
        record['state'].pop('discussion_coverage', None)
    retain_replaced_decisions(record, previous_raw, corrections)
    state = materialize(record, sources)
    delivery_history = workflow.discussion_report_delivery_history(previous, state)
    if delivery_history:
        record['state']['discussion_report_delivery_history'] = delivery_history
        state['discussion_report_delivery_history'] = delivery_history
    if (previous['phase'] == 'analysis' and state['phase'] == 'discussion'
            and (state.get('analysis_complete') is not True or not state.get('analysis_evidence'))):
        raise ValueError('entering discussion requires completed analysis and its evidence')
    verified_resume = workflow.corrects_discussion_pause(previous, state) or verify_resume(
        record, previous_raw, previous_turn, patch, source_paths, sources)
    issues = workflow.validate(state) + workflow.validate_transition(
        previous, state, verified_corrections=corrections, verified_resume=verified_resume,
        verified_verifications=verified_checks)
    if issues:
        raise ValueError(json.dumps(issues, ensure_ascii=False))
    routed = workflow.route(state)
    if 'task_intake' in state and previous['phase'] == state['phase'] == 'analysis':
        if routed['action'] not in ('continue_analysis', 'wait_user', 'paused'):
            raise ValueError('use the existing workflow for this analysis action: ' + routed['action'])
        if state.get('status') == 'wait_user' and routed.get('action') == 'wait_user':
            choice = state.get('analysis_collaboration', {})
            if choice.get('question') != state.get('wait_evidence'):
                raise ValueError('save the actual analysis collaboration question and wait evidence')
        record['record_revision'] = expected + 1
        text, _ = render(record, state, 'intake', None, sources)
        data = text.encode('utf-8')
        if b'\r\n' in original_bytes and b'\n' not in original_bytes.replace(b'\r\n', b''):
            data = data.replace(b'\n', b'\r\n')
        saved = atomic_write(summary, data, expected, record['record_revision'])
        return {'ok': True, **routed, 'record_revision': record['record_revision'],
                'state': state, 'summary_readback': saved.decode('utf-8').split(START, 1)[0].rstrip()}
    if routed['action'] == 'check_coverage':
        return {'ok': True, 'saved': False, 'coverage_scope_ref': workflow.discussion_scope(state),
                **routed, 'instruction': workflow.GUIDANCE['check_coverage']}
    previous_id = record.get('decision_id')
    if any(record['state'].get(key) != previous_raw.get(key)
           for key in ('next_action_source_ref', 'next_action_source') if key in patch):
        previous_id = None
    kind, target, routed = route_record(state, request.get('decision_id'), previous_id=previous_id)
    record['view_version'] = 2
    if target:
        record['decision_id'] = target
    else:
        record.pop('decision_id', None)
    record['record_revision'] = expected + 1
    text, answer = render(record, state, kind, target, sources)
    draft = draft_for(record, state, kind, target, text)
    # Check the generated document before replacing the only record.
    with tempfile.TemporaryDirectory(dir=project) as directory:
        trial = Path(directory) / 'summary.md'
        trial.write_text(text, encoding='utf-8')
        workflow.check_final_record({'project': str(project), 'summary': str(trial),
                                     'turn_id': record['turn']['id'], 'answer': answer},
                                    state.get('branch_history', []), decision_ids=[row['id'] for row in state['decisions']])
    data = text.encode('utf-8')
    if b'\r\n' in original_bytes and b'\n' not in original_bytes.replace(b'\r\n', b''):
        data = data.replace(b'\n', b'\r\n')
    saved = atomic_write(summary, data, expected, record['record_revision'])
    saved_text = saved.decode('utf-8')
    if readback == 'changes' and can_read_changes and kind == 'decision' and 'overview' not in record:
        summary_readback = changed_readback(original, saved_text.replace('\r\n', '\n'), previous_raw,
                                            record['state'], target, record['turn'], source_paths, sources, patch)
    else:
        readback = 'full'
        summary_readback = saved_text.split(START, 1)[0].rstrip()
    return {'ok': True, 'action': routed['action'], 'kind': kind, 'decision_id': target,
            **({'discussion_report_ref': workflow.discussion_report_ref(state)} if kind == 'discussion_report' else {}),
            'record_revision': record['record_revision'], 'draft_reply': draft,
            'review_context': workflow.discussion_review_context(state),
            'summary_readback': summary_readback, 'readback': readback,
            'review_required': True, 'note': 'Source references checked. Review the actual reply and its meaning. No delivery recorded.'}


def finalize(project, summary, review_input):
    data = summary.read_bytes()
    text = data.decode('utf-8').replace('\r\n', '\n')
    record = parse_record(text)
    if record is None:
        raise ValueError('prepare a canonical record first')
    expected = review_input.get('record_revision')
    if type(expected) is not int or expected != record_revision(record):
        raise ValueError('record changed after preview; prepare and review again')
    sources = checked_sources(project, record['sources'], summary)
    state = materialize(record, sources)
    kind, target, _ = saved_route(record, state)
    if record.get('view_version', 1) == 1 and kind == 'decision':
        try:
            route_record(state, decision_id=target)
        except ValueError as error:
            raise ValueError('prepare the existing record again to select the ready question: ' + str(error)) from error
    rendered, answer = render(record, state, kind, target, sources)
    draft = draft_for(record, state, kind, target, rendered)
    semantic = deepcopy(review_input.get('semantic_review'))
    if not isinstance(semantic, dict):
        raise ValueError('caller must supply its actual semantic_review; it is never generated')
    if semantic.get('actual_reply_reviewed') is not True:
        raise ValueError('caller must explicitly confirm actual_reply_reviewed')
    if ('reviewed_context' not in semantic
            or semantic['reviewed_context'] != workflow.discussion_review_context(state)):
        raise ValueError('reviewed_context must refer to the current state and next action')
    basis = semantic.get('question_basis')
    if kind == 'decision' and isinstance(basis, dict) and 'source_ref' in basis:
        reference = basis.pop('source_ref')
        quote = excerpt(reference, sources)
        if not quote:
            raise ValueError('question_basis source_ref must contain evidence')
        basis['source'] = f"{reference['source_id']}:{reference['start']}-{reference['end']} {quote}"
    if 'draft_reply' in review_input:
        draft = review_input['draft_reply']
        if not workflow.nonempty_text(draft):
            raise ValueError('draft_reply requires the actual reviewed reply')
    handoff = {'kind': kind, 'semantic_review': semantic}
    recorded_table = None
    if 'overview' in record:
        handoff['overview_request_source'] = overview_source(record['overview'], sources, record['turn'])
        if 'table' in record['overview']['views']:
            recorded_table = TABLE.search(rendered.split(START, 1)[0])[0].strip()
    if target:
        handoff['decision_id'] = target
    if kind == 'plan_transition':
        resolved = [row for row in state['decisions'] if row['status'] in RESOLVED]
        handoff['choice_basis'] = [{'decision_id': row['id'], 'choice': row.get('value') or row['subject']}
                                   for row in resolved]
        if not resolved:
            handoff['choice_basis'] = {'no_material_choice_reason': '仅有已确认且由原约束唯一限定做法的要求'}
        chosen = next((row for row in resolved if row['status'] in ('decided', 'delegated')), None)
        if chosen:
            handoff['approach_basis'] = {'decision_id': chosen['id'], 'source_quote': chosen['source']}
    graph = workflow.check_final_record({'project': str(project), 'summary': str(summary),
                                         'turn_id': record['turn']['id'], 'answer': answer},
                                        state.get('branch_history', []), decision_ids=[row['id'] for row in state['decisions']])
    errors = workflow.validate(state) + workflow.validate_discussion_final(
        state, draft, handoff, graph, recorded_table=recorded_table)
    checks = semantic.get('checks')
    for name in workflow.GENERATED_RECORD_REVIEW_CHECKS:
        error = 'discussion semantic review check failed: ' + name
        if (not isinstance(checks, dict) or checks.get(name) is not True) and error not in errors:
            errors.append(error)
    result = {'ok': not errors, 'errors': errors}
    if errors:
        workflow.add_error_diagnostics(result, state)
    else:
        if read_revision(summary) != expected:
            raise ValueError('record changed during final review; prepare and review again')
        result.update(draft_reply=draft, record_revision=expected, delivery_recorded=False)
        if kind == 'discussion_report':
            result['discussion_report_ref'] = workflow.discussion_report_ref(state)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('initialize', 'inspect', 'progress', 'prepare', 'finalize'))
    parser.add_argument('--project', required=True)
    parser.add_argument('--summary', required=True)
    parser.add_argument('--source', action='append', default=[])
    parser.add_argument('--request')
    parser.add_argument('--review')
    args = parser.parse_args()
    try:
        project = Path(args.project).resolve()
        if not project.is_dir():
            raise ValueError('project directory must exist')
        summary = local_path(project, args.summary)
        if summary.suffix != '.md' or (args.mode != 'initialize' and not summary.is_file()):
            raise ValueError('use an existing authorized Markdown task summary')
        if args.mode == 'initialize':
            request = json.load(sys.stdin) if args.request == '-' else load_json(local_path(project, args.request))
            result = initialize(summary, request)
        elif args.mode == 'progress':
            request = json.load(sys.stdin) if args.request == '-' else load_json(local_path(project, args.request))
            result = progress(summary, request, project=project)
        elif args.mode == 'inspect':
            data = summary.read_bytes()
            canonical = parse_record(data.decode('utf-8').replace('\r\n', '\n'))
            if canonical is not None:
                canonical = {key: value for key, value in canonical.items()
                             if key not in ('legacy_text', 'graph_template')}
            sources = []
            for value in args.source:
                source = local_path(project, value).read_bytes()
                sources.append({'path': value,
                                'lines': len(source.decode('utf-8').splitlines())})
            result = {'ok': True, 'record_revision': record_revision(canonical), 'canonical': canonical, 'sources': sources}
            if canonical and 'progress' in canonical and not checkpoint_matches_progress(
                    canonical['state'], canonical['progress']):
                result.update(action='repair_state',
                              errors=['contradictory main state and progress; recover the last checked execution state'])
            elif canonical and 'progress' in canonical:
                receipt = canonical['state'].get('tracking_receipt') or {}
                if (not isinstance(receipt, dict) or receipt.get('revision') != result['record_revision']):
                    result['tracking_sync'] = {
                        'summary': str(summary), 'revision': result['record_revision'],
                        'readback': canonical['progress'],
                        'instruction': '按本次实际摘要读回和载体回执同步。受控状态保留的是写入前的回执。'}
        elif args.mode == 'prepare':
            request = json.load(sys.stdin) if args.request == '-' else load_json(local_path(project, args.request))
            result = prepare(project, summary, request)
        else:
            review = json.load(sys.stdin) if args.review == '-' else load_json(local_path(project, args.review))
            result = finalize(project, summary, review)
    except (ValueError, KeyError, TypeError, OSError) as error:
        result = {'ok': False, 'errors': [str(error)]}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
