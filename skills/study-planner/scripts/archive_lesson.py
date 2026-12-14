#!/usr/bin/env python3
"""Archive one selected final teaching reply for a new lesson in an existing run."""
import argparse
import json
from pathlib import Path
import re
import sys

import course_delivery as delivery
import course_records as records
import math_text


def selected_reply(lines, session_id, turn_id):
    """Strict adapter for a named, completed Codex event stream. Never infer the latest turn."""
    if not session_id or not turn_id:
        raise ValueError('Both session and turn identifiers are required')
    session = in_turn = complete = False
    reply = None
    for line in lines:
        if not line.strip():
            continue
        row = json.loads(line)
        data = row.get('payload') if isinstance(row, dict) else None
        if not isinstance(data, dict):
            raise ValueError('Unsupported event format')
        if row.get('type') == 'session_meta':
            if session or data.get('id') != session_id:
                raise ValueError('Session mismatch or repeated session header')
            session = True
        if row.get('type') != 'event_msg':
            continue
        event = data.get('type')
        if event == 'task_started':
            if in_turn or not session or not data.get('turn_id'):
                raise ValueError('Incomplete or unbound turn')
            in_turn = data['turn_id'] == turn_id
            if in_turn and complete:
                raise ValueError('Duplicate selected turn')
        elif in_turn:
            if data.get('turn_id', turn_id) != turn_id or event == 'turn_aborted':
                raise ValueError('Selected turn interrupted or inconsistent')
            if event == 'agent_message' and data.get('phase') == 'final_answer':
                if reply is not None or not isinstance(data.get('message'), str):
                    raise ValueError('Ambiguous final reply')
                reply = data['message']
            if event == 'task_complete':
                if data.get('turn_id') != turn_id or data.get('last_agent_message', reply) != reply:
                    raise ValueError('Completion does not match selected reply')
                in_turn, complete = False, True
    if not complete or not reply:
        raise ValueError('No unique completed final answer for the specified session and turn')
    return reply


def as_markdown(reply):
    issues, spans = math_text.scan_markdown_math(reply, chat=True)
    if issues:
        raise ValueError('Check the reply at line ' + str(issues[0]['line']) + ': ' + issues[0]['message'])
    parts, offset = [], 0
    for start, end in spans:
        if reply[start] == '\\':
            marker = '$$' if reply[start + 1] == '[' else '$'
            body = reply[start + 2:end - 2]
            parts.extend([reply[offset:start], marker, body.strip() if marker == '$' else body, marker])
            offset = end
    parts.append(reply[offset:])
    return ''.join(parts)


def archive(root, run, reply, check=False):
    root = delivery.files.resolve_record_root(root)
    plan = json.loads(delivery.private_path(root, run).read_text(encoding='utf-8'))
    lessons = [spec for spec in plan['expected'] if spec['kind'] == 'lesson']
    if (plan['root'] != str(root) or plan['run'] != run or plan['activity'] != 'lesson'
            or plan['round_token'] != delivery.rounds.token(root) or len(lessons) != 1):
        raise ValueError('Select the active lesson run with one declared classroom reply')
    spec = lessons[0]
    path = spec['path']
    if (spec['freshness'] != 'new' or spec['before'] != 'absent'
            or not path.startswith('lessons/') or not path.endswith('.md')):
        raise ValueError('Use a new lesson part. Existing lessons require an explicit merge.')
    body = as_markdown(reply)
    error = delivery._check_student_text(path, body)
    if error or delivery.exam_provenance.is_placeholder_text(body):
        raise ValueError(error or 'Empty or placeholder lesson')
    current = records.read_record(root, path)
    created = False
    if not check and current['sha256'] == 'absent':
        if plan['status'] != 'pending':
            raise ValueError('Only a pending run may create a lesson')
        records.write_record(root, path, 'main', 'absent', body)
        current = records.read_record(root, path)
        created = True
    paragraphs = re.split(r'\n[ \t]*\n', body)
    saved = re.split(r'\n[ \t]*\n', current['content'] or '')
    if current['content'] != body:
        first = next((i for i, pair in enumerate(zip(paragraphs, saved), 1) if pair[0] != pair[1]),
                     min(len(paragraphs), len(saved)) + 1)
        raise ValueError(f'Archive mismatch at paragraph {first} or paragraph separator. No overwrite.')
    return dict(path=path, created=created, paragraphs=len(paragraphs), sha256=current['sha256'],
                delimiters_normalized=body != reply, content_matches=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--run', required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--reply-file', help='One final teaching response in UTF-8, or - for stdin')
    source.add_argument('--codex-jsonl', help='Optional Codex adapter for one explicitly authorized session export')
    parser.add_argument('--session-id')
    parser.add_argument('--turn-id')
    parser.add_argument('--check', action='store_true', help='Compare only, never create a lesson')
    args = parser.parse_args()
    try:
        if args.codex_jsonl:
            with Path(args.codex_jsonl).open(encoding='utf-8') as source_file:
                reply = selected_reply(source_file, args.session_id, args.turn_id)
        else:
            if args.session_id or args.turn_id:
                parser.error('Session identifiers require --codex-jsonl')
            raw = sys.stdin.buffer.read() if args.reply_file == '-' else Path(args.reply_file).read_bytes()
            reply = raw.decode('utf-8')
        print(json.dumps(archive(args.root, args.run, reply, args.check), ensure_ascii=False))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(2, str(exc) + '\n')


if __name__ == '__main__':
    main()
