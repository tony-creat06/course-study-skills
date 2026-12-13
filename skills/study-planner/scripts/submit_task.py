#!/usr/bin/env python3
"""Submit a new, single practice pair or its feedback in one local invocation."""
import argparse
import json
from pathlib import Path
import re
import sys

import course_delivery as delivery
import course_records as records


def submit(home, root, task):
    """No upserts: the caller owns the original checkpoint and question versions."""
    if not isinstance(task, dict):
        raise ValueError('Expected a JSON object')
    common = {'round_token', 'checkpoint_sha256', 'checkpoint', 'id'}
    practice = 'prompt' in task
    fields = common | ({'prompt', 'solution', 'source_paths'} if practice else
                       {'question_sha256', 'feedback', 'attempt'})
    if not fields <= task.keys() or task.keys() - fields - {'review_ids'}:
        raise ValueError('Required fields: ' + ', '.join(sorted(fields)) + '. Optional: review_ids')
    root = delivery.files.resolve_record_root(root)
    q = task['id']
    for key in ('id',) if practice else ('id', 'attempt'):
        if not isinstance(task[key], str) or not re.fullmatch(r'[\w-]{1,80}', task[key]):
            raise ValueError('Use a stable alphanumeric ID for ' + key)
    before = records.read_record(root, 'current.md')
    if before['sha256'] == 'absent' or before['sha256'] != task['checkpoint_sha256']:
        raise records.StaleVersionError('Read and merge the current checkpoint before submitting')
    if before['content'] == task['checkpoint']:
        raise ValueError('Update the checkpoint to reflect the new work')
    prompt = 'questions/prompts/' + q + '.md'
    request = dict(round_token=task['round_token'], review_ids=task.get('review_ids', []))
    if practice:
        payload = {prompt: ('prompt', task['prompt']),
                   'questions/solutions/' + q + '.md': ('solution', task['solution'])}
        sources = task['source_paths']
        if not isinstance(sources, list) or not sources:
            raise ValueError('Use at least one actual source for the exercise')
    else:
        path = 'practice/' + q + '-' + task['attempt'] + '.md'
        payload = {path: ('feedback', task['feedback'])}
        if (not isinstance(task['question_sha256'], str)
                or not re.fullmatch('[0-9a-f]{64}', task['question_sha256'])):
            raise ValueError('Provide the question version actually seen')
        request['question_refs'] = [dict(id=q, path=prompt, sha256=task['question_sha256'])]
        sources = [str(root / prompt)]
    for path, text in [('current.md', task['checkpoint'])] + [(k, v[1]) for k, v in payload.items()]:
        if not isinstance(text, str) or not text.strip():
            raise ValueError('Missing content for ' + path)
        error = delivery._check_student_text(path, text)
        if error:
            raise ValueError(error)
    if not practice:
        delivery.learning_evidence.observations(task['feedback'], request['question_refs'])
        if not delivery._feedback_mentions_any_id(delivery.learning_evidence.answer_text(task['feedback']), [q]):
            raise ValueError('Identify the question in visible feedback')
    if any(records.read_record(root, p)['sha256'] != 'absent' for p in payload):
        raise ValueError('Use a new ID or resume the original run; existing work is never overwritten')
    request['expected'] = [dict(path=p, kind=kind, freshness='new', source_paths=sources)
                           for p, (kind, _) in payload.items()]
    start = delivery.begin_course(home, root, 'practice' if practice else 'feedback', request)
    run = start['run']
    try:
        plan = json.loads(delivery.private_path(root, run).read_text(encoding='utf-8'))
        if next(i['before'] for i in plan['expected'] if i['kind'] == 'checkpoint') != before['sha256']:
            raise records.StaleVersionError('Checkpoint changed before begin')
        for path, (_, text) in payload.items():
            if delivery.rounds.token(root) != task['round_token']:
                raise records.StaleVersionError('Round changed during submission')
            records.write_record(root, path, 'questions' if practice else 'main', 'absent', text)
            if records.read_record(root, path)['content'] != text:
                raise ValueError('Read-back mismatch for ' + path)
        receipt = delivery.finish_course(root, run, checkpoint_draft=task['checkpoint'])
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ValueError('Run ' + run + ': ' + str(exc)) from exc
    return dict(run=run, status=receipt['status'], errors=receipt['errors'],
                checkpoint_sha256=receipt.get('checkpoint_committed'),
                review_ids_checked=receipt.get('review_ids_checked', []),
                question_sha256=next((i['sha256'] for i in receipt['artifacts_checked']
                                      if i['kind'] == 'prompt'), task.get('question_sha256')))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--course-home', required=True)
    parser.add_argument('--root', required=True)
    parser.add_argument('--input', default='-', help='Task JSON or - for stdin')
    args = parser.parse_args()
    try:
        payload = sys.stdin.read() if args.input == '-' else Path(args.input).read_text(encoding='utf-8')
        result = submit(args.course_home, args.root, json.loads(payload))
        print(json.dumps(result, ensure_ascii=False))
        if result['status'] != 'verified':
            sys.exit(2)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, str(error) + '\n')
