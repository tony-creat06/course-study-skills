"""Describe observed work. No automatic grading, inferred mastery or causal effects."""
from collections import defaultdict
from datetime import date
import json
import re

import course_records as records
import course_files as files
import math_text

DIMENSIONS = {'model', 'method', 'conditions', 'calculation', 'explanation'}
STAGES = {'baseline', 'parallel', 'transfer', 'delayed', 'repeat'}


def feedback_lines(text):
    """Ignore examples in fenced code and quoted history."""
    fence = None
    for line in text.splitlines():
        stripped = line.strip()
        marker = re.match(r'^(`{3,}|~{3,})', stripped)
        if marker:
            token = marker[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and stripped.strip(token[0]) == '':
                fence = None
            continue
        if fence is None and not line.lstrip().startswith('>'):
            yield line


EXPORT_ROW = re.compile(r'^[ \t]*[-*][ \t]*\d+\.[ \t]*\[([^\]\n]+)\][ \t]*\([^\n]*?\)[ \t]*\|', re.M)
_SECTION_HEADING = re.compile(r'^ {0,3}#{1,6}(?=[ \t]|$)', re.M)
_EXPOSURE = re.compile(
    r'(?:history_unknown|reproduction|prior_practice_work|prior_practice_locked|timer_paused|exam_interrupted|'
    r'notes_opened|topics_exposed|flashcards_viewed)=true|counted_in_current_exam=false|confidence=uncertain'
    r'|solution_exposed=print_possible|grading=(?:self_eval|none)|outcome=(?:ungraded|submitted_ungraded)'
    r'|assistance=(?:hint|solution|print_preview)|retry_count=[1-9]\d*')


def answer_text(text):
    """Only visible feedback may identify a question or supply a version."""
    return re.sub(r'<!--.*?-->', ' ', '\n'.join(feedback_lines(text)), flags=re.S)


def _answer_blocks(text, refs):
    """Bind exported rows and wrapped flags to their own question, including paper aliases."""
    visible = answer_text(text)
    exported = list(EXPORT_ROW.finditer(visible))
    blocks = defaultdict(list)
    for ref in refs:
        if ref['path'].startswith('questions/solutions/'):
            continue
        ids = set(ref.get('html_qids') or [ref['id']])
        aliases = {i: i for i in ids}
        for code, qid in ref.get('paper_code_map', {}).items():
            if code not in ids and qid in ids:
                aliases[code] = qid
        if exported and ref.get('html_qids'):
            for i, match in enumerate(exported):
                qid = aliases.get(match[1].strip())
                if qid:
                    end = exported[i + 1].start() if i + 1 < len(exported) else len(visible)
                    # Keep wrapped answer fields, but exclude later teacher commentary.
                    heading = _SECTION_HEADING.search(visible, match.end(), end)
                    blocks[qid].append(visible[match.end():heading.start() if heading else end])
            continue
        pattern = r'(?<![A-Za-z0-9_-])(?:' + '|'.join(map(re.escape, aliases)) + r')(?![A-Za-z0-9_-])'
        current = set()
        for line in visible.splitlines():
            found = {aliases[token] for token in re.findall(pattern, line)}
            if found:
                current = found
            for qid in current:
                blocks[qid].append(line)
    return {qid: '\n'.join(parts) for qid, parts in blocks.items()}


def observations(text, refs):
    result = []
    blocks = None
    for line in feedback_lines(text):
        if not line.strip().startswith('<!-- learning:'):
            continue
        match = re.fullmatch(r'<!-- learning:\s*(\{.*\})\s*-->', line.strip())
        if not match:
            raise ValueError('Use one complete learning observation per line')
        row = json.loads(match[1])
        if not isinstance(row, dict) or set(row) - {'chapter'} != {'goal', 'question', 'date', 'stage', 'help', 'observed'}:
            raise ValueError('Check learning observation fields')
        if not all(isinstance(row[k], str) and row[k].strip() for k in row if k != 'observed'):
            raise ValueError('Missing learning observation label')
        if 'chapter' in row:
            chapter = row['chapter']
            if (not isinstance(chapter, str) or not chapter.strip() or len(chapter) > 180
                    or any(ord(c) < 32 or c in '<>' for c in chapter) or math_text.student_issues(chapter)):
                raise ValueError('Use one readable chapter identifier')
        marks = row['observed']
        if blocks is None:
            blocks = _answer_blocks(text, refs)
        if (row['question'] not in blocks or row['stage'] not in STAGES
                or row['help'] not in {'none', 'hint', 'solution', 'self', 'unknown'}
                or not isinstance(marks, dict) or not marks or not set(marks) <= DIMENSIONS
                or any(v not in ('correct', 'partial', 'incorrect') for v in marks.values())
                or not re.fullmatch(r'\d{4}-\d\d-\d\d', row['date'])
                or date.fromisoformat(row['date']) > date.today()):
            raise ValueError('Invalid observation, unbound question or future date')
        body = blocks[row['question']]
        # A skipped question is missing data even when marked as supported.
        current = re.sub(r'first_attempt=.*', '', body)
        if re.search(r'attempted=false|outcome=not_attempted', current):
            raise ValueError('No attempted work for this question')
        if row['help'] == 'none' and _EXPOSURE.search(body):
            raise ValueError('Independent observation conflicts with exported help or exposure')
        result.append(row)
    return result


def summarize(events):
    """Count first opportunities per question and dimension. Compare like with like."""
    goals = defaultdict(dict)
    seen = set()
    first_record = {}
    for row in sorted(events, key=lambda x: (x['date'], x['sequence'])):
        for dim, mark in row['observed'].items():
            series = goals[row['goal']].setdefault(dim, {'opportunities': [], 'counts': {}})
            trail = series['opportunities']
            question = (row.get('question_ref', ''), row['question'])
            record = (row['source'], row['date'])
            key = (question, dim)
            stage = row['stage']
            if key in seen or first_record.setdefault(question, record) != record or stage == 'repeat':
                stage = 'repeat'
            elif row['help'] != 'none':
                stage = 'supported_or_unknown'
            elif stage == 'delayed' and not (
                    trail and trail[-1]['date'] < row['date'] and trail[-1]['result'] == 'correct'
                    and trail[-1]['help'] == 'none' and trail[-1]['stage'] != 'repeat'):
                # Keep the new independent result without inferring retention from a first success.
                stage = 'interval_unverified'
            seen.add(key)
            event = dict(date=row['date'], question=row['question'], source=row['source'],
                         help=row['help'], result=mark, stage=stage)
            if stage == 'delayed':
                previous = trail[-1]['date']
                event['days_since_observation'] = (date.fromisoformat(row['date']) - date.fromisoformat(previous)).days
            trail.append(event)
            count = series['counts'].setdefault(stage, {'correct': 0, 'partial': 0, 'incorrect': 0, 'total': 0})
            count[mark] += 1
            count['total'] += 1
            if stage == 'parallel':
                baseline = next((t for t in trail if t['stage'] == 'baseline'), None)
                if baseline:
                    series['comparison'] = {'before': baseline, 'later': event}
    return dict(goals)


def _chapter_key(label):
    """Recognize common chapter IDs without matching a substring such as 6 in 16."""
    key = re.sub(r'\s+', '', label).casefold()
    match = re.fullmatch(r'(?:chapter|ch|c|第)([0-9零〇一二三四五六七八九十百两]+)(?:章)?', key)
    if not match:
        return key
    n = match[1]
    if n.isdecimal():
        return str(int(n))
    if re.search(r'\d', n):
        return key
    total = digit = 0
    for c in n.replace('〇', '零').replace('两', '二'):
        if c in '百十':
            total += (digit or 1) * (100 if c == '百' else 10)
            digit = 0
        else:
            digit = '零一二三四五六七八九'.index(c)
    return str(total + digit)


def _history_reason(row, sequence, handoffs, confirmed_returns):
    if not handoffs:
        return None
    chapter = row.get('chapter')
    if not chapter:
        # Only infer a legacy chapter from an explicit, delimited goal prefix.
        match = re.match(r'^\s*(第\s*[0-9零〇一二三四五六七八九十百两]+\s*章|(?:chapter|ch|c)\s*\d+)(?=$|[\s·:：/、.-])',
                         row['goal'], re.I)
        chapter = match[1] if match else None
    for name, transfer in handoffs.items():
        if name in confirmed_returns and confirmed_returns[name] == transfer.get('branch'):
            continue
        cutoff = transfer.get('through_seq')
        if type(cutoff) is int and sequence > cutoff:
            continue
        if not chapter:
            return 'chapter_unknown'
        if _chapter_key(chapter) == _chapter_key(name):
            return 'before_restudy'
    return None


def report(root):
    root, _ = records.active_round(files.resolve_snapshot_root(root))
    if not root.is_dir():
        raise ValueError('Missing course')
    events, warnings = [], []
    with records.course_lock(root):
        records.check_pending(root)
        pointer = records.round_base(root) / records.ROUND_POINTER
        state = json.loads(pointer.read_text(encoding='utf-8')) if pointer.is_file() else {}
        handoffs = state.get('transfers', {})
        chapter_returns = list(handoffs)
        historical, first_seen = [], {}
        unannotated = 0
        folder = files.plain_path(root / '.course-delivery' / 'receipts')
        latest = {}
        for path in sorted(folder.glob('*.json')):
            if not re.fullmatch('[0-9a-f]{32}', path.stem):
                continue
            receipt = json.loads(files.plain_path(path).read_text(encoding='utf-8'))
            if (receipt.get('root') != str(root) or receipt.get('status') not in ('verified', 'verified_with_pending') or receipt.get('errors')
                    or receipt.get('run') != path.stem):
                continue
            for item in receipt.get('artifacts_checked', []):
                if item.get('kind') == 'feedback' and item['path'].startswith('practice/'):
                    seq = receipt['run_seq']
                    # Re-publishing an old file must not re-create its past observations.
                    if item['path'] not in first_seen or seq < first_seen[item['path']][0]:
                        first_seen[item['path']] = (seq, receipt.get('after_returns', {}))
                    if item['path'] not in latest or seq > latest[item['path']][0]:
                        latest[item['path']] = (seq, item, receipt)
        for rel, (seq, item, receipt) in latest.items():
            record = records.read_record(root, rel)
            quiz = any(r['path'].startswith('quizzes/') for r in item.get('bound_question_refs', []))
            if record['sha256'] != item['sha256'] or (quiz and item.get('quiz_version_match') != 'matched'):
                warnings.append(rel + '：作答或测验版本待核对')
                continue
            qrefs = receipt.get('question_refs_checked', [])
            hashes = {(r['id'], r['path']): r['sha256'] for r in qrefs}
            refs = item.get('bound_question_refs', [])
            if any(records.read_record(root, r['path'])['sha256'] != hashes.get((r['id'], r['path'])) for r in refs):
                warnings.append(rel + '：题目版本已改变')
                continue
            try:
                bound = {(r['id'], r['path']) for r in refs}
                matched_refs = [r for r in qrefs if (r['id'], r['path']) in bound]
                rows = observations(record['content'], matched_refs)
            except ValueError as exc:
                warnings.append(rel + '：' + str(exc))
                continue
            qid_to_ref = {}
            for ref in matched_refs:
                if ref['path'].startswith('questions/solutions/'):
                    continue
                for qid in (ref.get('html_qids') or [ref['id']]):
                    qid_to_ref.setdefault(qid, ref['path'])
            if not rows:
                unannotated += 1
            for row in rows:
                event = dict(row, source=rel, sequence=seq, question_ref=qid_to_ref.get(row['question'], ''))
                first_seq, confirmed_returns = first_seen[rel]
                reason = _history_reason(row, first_seq, handoffs, confirmed_returns)
                if reason:
                    historical.append(dict(event, reason=reason))
                else:
                    events.append(event)
    return {'root': str(root), 'feedback_files_checked': len(latest), 'observations': len(events),
            'historical_observations': historical, 'unannotated_feedback_files': unannotated,
            'goals': summarize(events), 'warnings': warnings, 'chapter_returns': chapter_returns,
            'scope': '仅描述有标注的实际作答，未观察不计零分。不能据此推断因果增益或长期掌握。'}


# The report describes tasks, not inferred ability scores. Keep genuine attempts even after a retry.
_DIMENSION = {
    'model': ('建模', '先画清研究对象，写出保留哪些因素、忽略哪些因素'),
    'method': ('方法选择', '先不代数值，指出题目里哪条信息决定用什么方法'),
    'conditions': ('适用条件', '对照两个只差一个条件的例子，指出哪一步需要改'),
    'calculation': ('计算', '保留已成立的列式，从第一处算错的地方重算，再用量纲或估算核对'),
    'explanation': ('解释', '用一句话把前提和结论连起来，再举出前提失效的情形'),
}
_RESULT = {'correct': '做对了', 'partial': '只完成了一部分', 'incorrect': '这一步有误'}
_SUPPORT = {'hint': '提示后', 'solution': '看过解析后', 'self': '按自评记录',
            'unknown': '帮助情况未核实', 'none': '独立作答'}
_STAGE = {'baseline': '首次观察', 'parallel': '同类新题', 'transfer': '换情境的新题',
          'interval_unverified': '新题，保持情况待验证', 'repeat': '同题重做',
          'supported_or_unknown': '本次练习'}


def _readable(value, fallback):
    label = ' '.join(value.split())
    if (not label or len(label) > 90 or math_text.student_issues(label)
            or any(ch in label for ch in '<>`') or math_text.has_raw_math(label)):
        return fallback
    return label


def _describe(event):
    stage = event['stage']
    context = ('间隔 %d 天的新题' % event['days_since_observation'] if stage == 'delayed' else _STAGE[stage])
    help_label = _SUPPORT[event['help']]
    if stage == 'repeat' and event['help'] == 'none':
        help_label = '这次未用提示'
    return (event['date'] + ' ' + _readable(event['question'], '该题') + '（' + context + '，'
            + help_label + '）' + _RESULT[event['result']])


def student_report(data, goal=None):
    """Summarize recent work and choose one next check, leaving the full trail in JSON."""
    lines = []
    if data.get('chapter_returns'):
        chapters = '、'.join(_readable(name, '重学章节') for name in data['chapter_returns'])
        lines.append('这里只看主线记录。' + chapters + '的重学作答单独保留，不能用重学前的表现判断现在的水平。')
    if data.get('warnings'):
        lines.append('有 %d 份反馈待核对，暂不计入。' % len(data['warnings']))
    historical = data.get('historical_observations', [])
    if historical:
        lines.append('已将 %d 条重学前或章节归属待核对的记录留在历史中，不参与本次建议。' % len(historical))
    unannotated = data.get('unannotated_feedback_files', 0)
    if unannotated:
        lines.append('已核对 %d 份反馈，其中 %d 份没有可统计的能力标注。可查看原作答和批改。'
                     % (data['feedback_files_checked'] - len(data.get('warnings', [])), unannotated))
    target_goal = None
    if goal is not None:
        if not isinstance(goal, str) or not goal.strip():
            raise ValueError('Learning goal filter must be nonempty text')
        target_goal = goal.strip()
    entries = []
    for target, dimensions in data['goals'].items():
        if target_goal is not None and target != target_goal:
            continue
        for dim, series in dimensions.items():
            trail = series['opportunities']
            latest = trail[-1]
            assisted = latest['stage'] in ('supported_or_unknown', 'repeat')
            need = 0 if latest['result'] != 'correct' else 1 if assisted else 2
            entries.append((latest['date'], need, target, dim, trail))
    if not entries:
        if target_goal is not None:
            lines.append('指定目标暂时没有可用于判断进步的记录。')
        elif historical or unannotated or data.get('warnings'):
            lines.append('本轮暂时没有可统计的表现，不能据此判断进步。')
        else:
            lines.append('本轮尚无已核验的逐题反馈。缺少记录不代表答错。')
        return '\n'.join(lines)
    # Highlight the latest dated work. On that date prioritize a specific demonstrated gap.
    entries.sort(key=lambda item: (-date.fromisoformat(item[0]).toordinal(), item[1], item[2], item[3]))
    lines.append('最近的作答（显示 %d 项，共 %d 项能力记录）' % (min(3, len(entries)), len(entries)))
    for _, _, target, dim, trail in entries[:3]:
        last = trail[-1]
        # Keep the immediately preceding result, including counterexamples.
        earlier = trail[-2] if len(trail) > 1 else None
        detail = (_describe(earlier) + '。' if earlier else '') + _describe(last)
        lines.append('• ' + _readable(target, '该学习目标') + ' · ' + _DIMENSION[dim][0] + '。' + detail + '。')
    _, need, target, dim, trail = entries[0]
    if need == 0:
        action = _DIMENSION[dim][1]
    elif need == 1:
        action = '换一道难度相近、没看过答案的题，先自己试一遍，再决定是否需要提示'
    elif trail[-1]['stage'] == 'interval_unverified':
        action = '保留这次独立答对的记录，隔一段时间再用一道新题检查能否保持'
    elif trail[-1]['stage'] == 'transfer':
        action = '下次复习时再用一道新题，看看隔一段时间还能否独立完成这一步'
    elif trail[-1]['stage'] == 'delayed':
        action = '可以继续主线，到下次自然用到时再核对这一步'
    else:
        action = '换一种表示或改变一个条件，看看原来的判断是否仍然成立'
    lines.append('下一步建议（' + _readable(target, '该目标') + ' · ' + _DIMENSION[dim][0] + '） ' + action + '。')
    lines.append('这些记录只说明当时的表现，无法单独证明长期掌握或提分幅度。')
    return '\n'.join(lines)
