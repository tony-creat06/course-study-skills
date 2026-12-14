#!/usr/bin/env python3
"""Inventory, archive and navigate a material-backed course. No semantic classification."""
import argparse
import copy
from datetime import date, timedelta
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import quote, unquote
import uuid

import course_records as records
import course_moves
import math_text
from course_navigation import _clean_resume_line, _format_md_row, _render_navigation
from exam_dates import _FORMAL_EXAM_FIELD_RE, _detect_exam_kind, extract_exam_dates

MOVE_PENDING = course_moves.MOVE_PENDING

CATEGORIES = ('syllabus', 'lectures', 'transcripts', 'exercises', 'solutions',
              'exams', 'revision', 'textbooks', 'supplements', 'unclassified')
LABELS = dict(zip(CATEGORIES, ('课程要求', '讲义与课件', '课堂字幕', '老师习题', '老师答案与评分',
                              '试卷', '复习资料', '教材', '补充材料', '待确认类别')))
INDEX_PATHS = ('index.md', 'index.html', 'materials-index.md')


def sha_file(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def plain_path(value):
    path = Path(value).expanduser()
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Use an absolute path without ..')
    # Do not follow source aliases into unrelated directories.
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ValueError('Material paths cannot traverse symlinks: ' + str(path))
    return path


def beneath(path, root):
    return path == root or root in path.parents


def output_tree(path, root):
    """Keep all attempts, including sibling courses and old archives, out of intake."""
    base = records.round_base(root)
    if beneath(path, base):
        return True
    for parent in (path, *path.parents):
        if beneath(base, parent):
            break
        if (parent != path or not path.is_file()) and (
                parent.name == records.ROUND_FOLDER or parent.name.startswith('学习产出')):
            return True
        if ((parent / records.ROUND_POINTER).is_file() or (parent / '.course-delivery').is_dir()
                or (parent / 'materials.json').is_file() and (parent / 'current.md').is_file()):
            return True
    return False


TEACHING_MODES = ('系统精讲', '连续授课', '苏格拉底式教学', '专项突破', '快速复习', '考前冲刺', '真题驱动', '自由答疑')
TEACHING_PACES = ('按当前要求', '零基础细步', '标准大学步幅', '快速复习')
PACE_ALIASES = {'初学': '零基础细步', '大学常速': '标准大学步幅', '考前速览': '快速复习'}


def canonical_pace(pace):
    return PACE_ALIASES.get(pace, pace)


def round_label(info):
    scope = ('重学 ' + info['chapter']) if info.get('chapter') else '全新学习'
    parts = ['第' + str(info['number']) + '轮', scope, info['edition'], info['mode']]
    pace = canonical_pace(info['pace'])
    if pace != info['mode']:
        parts.append(pace)
    return ' · '.join(parts + ['旧进度已隔离'])


_TEACHING_FIELD = re.compile(
    r'(?P<label>本轮讲法|当前模式|当前步幅|教学模式|步幅)(?P<sep>[：:]\s*)'
    r'(?P<first>' + '|'.join(dict.fromkeys((*TEACHING_MODES, *TEACHING_PACES[1:], *PACE_ALIASES))) + r')'
    r'(?:(?P<comma>\s*[,，]\s*)(?P<second>' + '|'.join((*TEACHING_PACES[1:], *PACE_ALIASES)) + r'))?'
)


def _canonical_field(match):
    first, second = canonical_pace(match['first']), canonical_pace(match['second'])
    label = '当前步幅' if match['first'] in PACE_ALIASES and match['label'] == '本轮讲法' else match['label']
    field = label + match['sep'] + first
    return field + match['comma'] + second if second and second != first else field


def teaching_constraints(text):
    """Extract pinned executable teaching constraints from current.md (read-only, best-effort).

    Ignores fenced code blocks, accepts only Markdown list items under the constraints heading
    (and optional nested subheadings), and stops once ordinary non-list checkpoint prose begins.
    """
    if not isinstance(text, str) or not text.strip():
        return []
    in_section = False
    section_level = 0
    fence_char = None
    fence_len = 0
    items = []
    heading_re = re.compile(r'^(#{1,3})\s*(?:当前生效讲法约束|生效讲法约束|Active Teaching Constraints)\b', re.IGNORECASE)
    any_heading_re = re.compile(r'^(#{1,6})\s+\S')
    list_item_re = re.compile(r'^(?:[-*+]|\d+[.)])\s+(.+)$')
    fence_re = re.compile(r'^(`{3,}|~{3,})')
    for raw_line in text.splitlines():
        line = raw_line.strip()
        fm = fence_re.match(line)
        if fm:
            marker = fm.group(1)
            if fence_char is None:
                fence_char, fence_len = marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and line.strip(marker[0]) == '':
                fence_char, fence_len = None, 0
            continue
        if fence_char is not None:
            continue
        if not in_section:
            m = heading_re.match(line)
            if m:
                in_section = True
                section_level = len(m.group(1))
            continue
        hm = any_heading_re.match(line)
        if hm:
            if len(hm.group(1)) <= section_level:
                break
            continue
        if not line:
            continue
        lm = list_item_re.match(line)
        if lm:
            cleaned = lm.group(1).strip()
            if cleaned:
                items.append(_TEACHING_FIELD.sub(_canonical_field, cleaned))
            if len(items) >= 8:
                break
            continue
        if not items and (line.startswith('>') or line.startswith('<!--')):
            continue
        break
    return items


def effective_round(info, text):
    if not info:
        return info
    active = dict(info)
    if 'pace' in active:
        active['pace'] = canonical_pace(active['pace'])
    overrides = {}
    for line in teaching_constraints(active_checkpoint(text or '')):
        for field in _TEACHING_FIELD.finditer(line):
            # A named pace never switches the teaching mode, even for “快速复习”.
            first = field['first']
            if first in TEACHING_MODES and field['label'] not in ('当前步幅', '步幅'):
                overrides['mode'] = first
            elif first in TEACHING_PACES:
                overrides['pace'] = first
            if field['second']:
                overrides['pace'] = field['second']
    if overrides.get('mode') == '快速复习':
        overrides.setdefault('pace', '快速复习')
    elif 'mode' in overrides and active.get('mode') == active.get('pace') == '快速复习':
        # Leaving review drops its implicit pace. Respect a pace in the checkpoint.
        overrides.setdefault('pace', '按当前要求')
    active.update(overrides)
    return active


def round_notice(root, notice, checkpoint=None):
    marker = plain_path(root / '本轮.json')
    if not marker.is_file():
        return notice
    cp = plain_path(root / 'current.md')
    if checkpoint is None and cp.is_file():
        checkpoint = cp.read_text(encoding='utf-8')
    return round_label(effective_round(json.loads(marker.read_text(encoding='utf-8')), checkpoint)) + '。' + notice


def ensure_visible_dir(value, label='course-home'):
    path = plain_path(value)
    if any(part.startswith('.') for part in path.parts if part not in ('.', '..')):
        raise ValueError('Choose a visible ' + label + ', not a hidden Skill/Workspace directory: ' + str(path))
    records.check_visible_root(path)
    return path


def resolve_record_root(value):
    path = Path(value).expanduser()
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Use an absolute path without ..')
    for parent in path.parents:
        if parent.is_symlink():
            raise ValueError('Material paths cannot traverse symlinks: ' + str(path))
    if path.is_symlink():
        resolved = plain_path(path.resolve())
        if not records.is_existing_course_root(resolved):
            raise ValueError('Material paths cannot traverse symlinks: ' + str(path))
        records.check_visible_root(resolved)
        return resolved
    return plain_path(path)


def resolve_snapshot_root(value):
    """For status and evidence only, accept the course home or its default record root."""
    root = resolve_record_root(value)
    def recognized(path):
        return records.is_existing_course_root(path) or any(
            (path / name).exists() or (path / name).is_symlink()
            for name in (records.ROUND_POINTER, records.ROUND_FOLDER, records.PENDING, MOVE_PENDING))
    if recognized(root):
        return root
    default = root / '学习产出'
    if default.is_symlink():
        raise ValueError('Confirm the exact record root for a symlinked 学习产出 directory')
    if default.is_dir() and recognized(default):
        records.check_visible_root(default)
        return default
    return root


def recover_moves(root, decision='finish'):
    return course_moves.recover_moves(resolve_record_root(root), decision)


def validate_pending_move(root, plan):
    return course_moves.validate_pending_move(resolve_record_root(root), plan)


def validate_registry(data):
    """Check fields consumed here without rewriting or dropping registry content."""
    def invalid(field, requirement):
        raise ValueError('Invalid materials.json: ' + field + ' ' + requirement)

    def text(value, field):
        if not isinstance(value, str):
            invalid(field, 'must be text')

    def digest(value, field):
        if (not isinstance(value, str) or len(value) != 64
                or any(c not in '0123456789abcdef' for c in value)):
            invalid(field, 'must be a lowercase SHA256 digest')

    def sequence(value, field):
        if not isinstance(value, list):
            invalid(field, 'must be a list')

    def locations(value, field):
        sequence(value, field)
        for i, location in enumerate(value):
            prefix = field + '[' + str(i) + ']'
            if not isinstance(location, dict):
                invalid(prefix, 'must be an object')
            text(location.get('path'), prefix + '.path')
            digest(location.get('sha256'), prefix + '.sha256')

    if not isinstance(data, dict):
        invalid('registry', 'must be an object')
    if data.get('schema_version') != 1:
        invalid('schema_version', 'must be 1')
    for field in ('course_id', 'materials_root'):
        text(data.get(field), field)
    if 'materials_access' in data and data['materials_access'] not in ('writable', 'read_only'):
        invalid('materials_access', 'must be writable or read_only')
    if 'course_home' in data:
        text(data['course_home'], 'course_home')
        home = Path(data['course_home'])
        if not home.is_absolute() or '..' in home.parts:
            invalid('course_home', 'must be an absolute path without ..')
    if 'authorized_record_root' in data:
        text(data['authorized_record_root'], 'authorized_record_root')
        auth_root = Path(data['authorized_record_root'])
        if not auth_root.is_absolute() or '..' in auth_root.parts:
            invalid('authorized_record_root', 'must be an absolute path without ..')
    sequence(data.get('source_roots'), 'source_roots')
    for i, source in enumerate(data['source_roots']):
        text(source, 'source_roots[' + str(i) + ']')
    sequence(data.get('entries'), 'entries')
    for i, entry in enumerate(data['entries']):
        prefix = 'entries[' + str(i) + ']'
        if not isinstance(entry, dict):
            invalid(prefix, 'must be an object')
        for field in ('id', 'path', 'inspection'):
            text(entry.get(field), prefix + '.' + field)
        digest(entry.get('sha256'), prefix + '.sha256')
        if entry.get('category') not in CATEGORIES:
            invalid(prefix + '.category', 'must be a supported category')
        chapters = entry.get('chapters')
        sequence(chapters, prefix + '.chapters')
        for j, chapter in enumerate(chapters):
            chapter_prefix = prefix + '.chapters[' + str(j) + ']'
            if not isinstance(chapter, dict):
                invalid(chapter_prefix, 'must be an object')
            for field in ('chapter', 'locator'):
                text(chapter.get(field), chapter_prefix + '.' + field)
        origins = entry.get('origin_paths', [])
        sequence(origins, prefix + '.origin_paths')
        for j, origin in enumerate(origins):
            text(origin, prefix + '.origin_paths[' + str(j) + ']')
        hashes = entry.get('origin_sha256', {})
        if not isinstance(hashes, dict):
            invalid(prefix + '.origin_sha256', 'must be an object')
        for path, sha in hashes.items():
            digest(sha, prefix + '.origin_sha256[' + repr(path) + ']')
        if 'versions' in entry:
            locations(entry['versions'], prefix + '.versions')
        for field in ('unavailable_versions', 'received_sources'):
            if field in entry:
                sequence(entry[field], prefix + '.' + field)
        if 'moved_sources' in entry:
            locations(entry['moved_sources'], prefix + '.moved_sources')
        if 'import_mode' in entry and entry['import_mode'] not in ('move', 'copy', 'reference'):
            invalid(prefix + '.import_mode', 'must be move, copy or reference')
    return data


def registry(root):
    course_moves.check_pending(root)
    result = records.read_record(root, 'materials.json')
    if result['content'] is None:
        raise ValueError('Initialize the course material registry first')
    try:
        data = json.loads(result['content'])
    except ValueError as exc:
        raise ValueError('Invalid materials.json: JSON could not be parsed: ' + str(exc)) from exc
    return validate_registry(data), result['sha256']


def is_readonly_materials(data, course_home=None, record_root=None):
    access = data.get('materials_access') if isinstance(data, dict) else None
    if access == 'read_only':
        return True
    mat_val = data.get('materials_root') if isinstance(data, dict) else None
    if not mat_val:
        return False
    mat_path = Path(mat_val)
    if access == 'writable':
        if record_root is None:
            return False
        rpath = Path(record_root)
        auth_root = data.get('authorized_record_root')
        if auth_root:
            if Path(auth_root) == rpath:
                return False
            # Manifest was copied or relocated away from its authorized record root:
            # do not inherit writable authority over external materials.
            if course_home is not None:
                return not beneath(mat_path, Path(course_home))
            return not beneath(mat_path, rpath.parent)
        # Legacy manifest with explicit 'writable' but no authorized_record_root:
        # only trust it when materials live beneath this course's own home/parent.
    if course_home is not None:
        return not beneath(mat_path, Path(course_home))
    stored_home = data.get('course_home')
    if stored_home:
        stored_path = Path(stored_home)
        # Only trust stored course_home when it actually owns this record_root
        # (never let a copied manifest from another course make external materials writable).
        if record_root is None or beneath(Path(record_root), stored_path):
            return not beneath(mat_path, stored_path)
    if record_root is not None:
        rpath = Path(record_root)
        # Visible non-hidden course roots with materials outside their parent course-home default to read-only.
        if not any(part.startswith('.') for part in rpath.parts) and not beneath(mat_path, rpath.parent):
            return True
    return False


def init_course(root, materials_root, course_id, source_roots=(), materials_access=None, course_home=None):
    if materials_access not in (None, 'writable', 'read_only'):
        raise ValueError('materials_access must be writable or read_only')
    raw_root = Path(root).expanduser()
    if (raw_root.is_absolute() and '..' not in raw_root.parts
            and raw_root.exists() and records.is_existing_course_root(raw_root.resolve())):
        root = resolve_record_root(root)
        records.check_visible_root(root)
    else:
        root = ensure_visible_dir(root, 'course record root')
    materials_root = ensure_visible_dir(materials_root, 'materials directory')
    if course_home is not None:
        course_home = ensure_visible_dir(course_home)
        if root == course_home or not beneath(root, course_home):
            raise ValueError('Course records must be beneath their declared course-home')
    if beneath(root, materials_root) or beneath(materials_root, root):
        raise ValueError('Keep original materials separate from course records')
    if not isinstance(course_id, str) or not course_id.strip():
        raise ValueError('Course identity is required')
    if materials_access == 'read_only' and not materials_root.is_dir():
        raise ValueError('External read-only materials directory must already exist: ' + str(materials_root))
    sources = [materials_root]
    for value in source_roots:
        path = plain_path(value)
        if beneath(path, root):
            raise ValueError('Source roots cannot be inside course records')
        if path not in sources:
            sources.append(path)
    current = records.read_record(root, 'materials.json')
    if current['content'] is not None:
        existing, existing_sha = registry(root)
        ro = is_readonly_materials(existing, course_home=course_home, record_root=root)
        effective_access = 'read_only' if ro else 'writable'
        if (existing['course_id'] != course_id or existing['materials_root'] != str(materials_root)
                or existing['source_roots'] != [str(p) for p in sources]
                or (course_home and existing.get('course_home') not in (None, str(course_home)))):
            raise ValueError('Existing registry differs; preserve it and merge explicitly')
        if materials_access is not None and (existing.get('materials_access') != materials_access or effective_access != materials_access):
            if existing.get('materials_access') is None:
                raise ValueError(
                    'Existing registry has no explicit materials_access; migrate it explicitly via '
                    + 'course_files.py set-access --root ' + str(root) + ' --access ' + materials_access
                    + ' --expected ' + existing_sha
                )
            raise ValueError('Existing registry differs in effective materials_access; use course_files.py set-access to migrate explicitly')
        return dict(current, changed=False, inbox=None if ro else str(materials_root / 'inbox'),
                    materials_access=effective_access)
    data = {'schema_version': 1, 'course_id': course_id, 'materials_root': str(materials_root),
            'source_roots': [str(p) for p in sources], 'entries': []}
    if course_home is not None:
        data['course_home'] = str(course_home)
    if materials_access is not None:
        data['materials_access'] = materials_access
        if materials_access == 'writable':
            data['authorized_record_root'] = str(root)
    ro_new = is_readonly_materials(data, course_home=course_home, record_root=root)
    if not ro_new and 'authorized_record_root' not in data:
        data['authorized_record_root'] = str(root)
    if ro_new:
        if not materials_root.is_dir():
            raise ValueError('External read-only materials directory must already exist: ' + str(materials_root))
    else:
        # Only the defined intake/type folders; no placeholder lesson/note artifacts.
        for directory in ('inbox', *CATEGORIES):
            target = plain_path(materials_root / directory)
            target.mkdir(parents=True, exist_ok=True)
    result = records.write_record(root, 'materials.json', 'main', 'absent',
                                  json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    return dict(result, inbox=None if ro_new else str(materials_root / 'inbox'),
                materials_access='read_only' if ro_new else 'writable')


def set_materials_access(root, access, expected):
    """Explicitly migrate materials.json between writable and read_only with SHA protection."""
    if access not in ('writable', 'read_only'):
        raise ValueError('materials_access must be writable or read_only')
    root = resolve_record_root(root)
    records.check_visible_root(root)
    with records.course_lock(root):
        data, actual = registry(root)
        if actual != expected:
            raise records.StaleVersionError('Stale material registry; re-read before changing materials_access')
        mat_root = ensure_visible_dir(data['materials_root'], 'materials directory')
        if not mat_root.is_dir():
            raise ValueError('Materials directory must already exist: ' + str(mat_root))
        updated = dict(data, materials_access=access)
        if access == 'writable':
            updated['authorized_record_root'] = str(root)
            stored_home = updated.get('course_home')
            if stored_home and not beneath(root, Path(stored_home)):
                updated.pop('course_home', None)
        else:
            updated.pop('authorized_record_root', None)
        validate_registry(updated)
        target = root / 'materials.json'
        previous = target.read_bytes()
        if records.digest(previous) != expected:
            raise records.StaleVersionError('Stale material registry; re-read before changing materials_access')
        content = previous if updated == data else (json.dumps(updated, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
        created = []
        try:
            if access == 'writable':
                for directory in ('inbox', *CATEGORIES):
                    child = plain_path(mat_root / directory)
                    if not child.exists():
                        child.mkdir()
                        created.append(child)
                    elif not child.is_dir():
                        raise ValueError('Material category path is not a directory: ' + str(child))
            if target.read_bytes() != previous:
                raise records.StaleVersionError('Material registry changed during access migration; re-read and retry')
            backup = records.backup_record(root, target, previous) if content != previous else None
            if content != previous:
                records.atomic_write(target, content)
        except Exception:
            for child in reversed(created):
                try:
                    child.rmdir()
                except OSError:
                    pass  # Never remove files another process placed here.
            raise
        if target.read_bytes() != content:
            raise OSError('Material access read-back verification failed')
    return {'path': 'materials.json', 'sha256': records.digest(content), 'changed': content != previous,
            'backup': backup, 'materials_access': access,
            'inbox': None if access == 'read_only' else str(mat_root / 'inbox')}


def scan_course(root):
    root = resolve_record_root(root)
    if not root.is_dir():
        raise ValueError('Course record root must exist before scanning')
    with records.course_lock(root):
        data, version = registry(root)
        files, warnings = {}, []
        for value in data['source_roots']:
            source = plain_path(value)
            if not source.is_dir():
                warnings.append({'path': str(source), 'reason': 'source root missing or not a directory'})
                continue
            for directory, dirs, names in os.walk(source, followlinks=False):
                base = Path(directory)
                if output_tree(base, root):
                    dirs[:] = []
                    continue
                for name in list(dirs):
                    if name.startswith('.') or (base / name).is_symlink() or output_tree(base / name, root):
                        dirs.remove(name)
                        if (base / name).is_symlink():
                            warnings.append({'path': str(base / name), 'reason': 'symlink skipped'})
                for name in sorted(names):
                    if name.startswith('.') or name in {'课程入口.html', 'AGENTS.md', 'PROJECT.md'}:
                        continue
                    path = base / name
                    if str(path) in files:
                        continue
                    if path.is_symlink():
                        warnings.append({'path': str(path), 'reason': 'symlink skipped'})
                        continue
                    try:
                        if path.is_file():
                            before = path.stat()
                            digest = sha_file(path)
                            after = path.stat()
                            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                                raise OSError('file changed during scan')
                            files[str(path)] = {'path': str(path), 'sha256': digest, 'size': after.st_size}
                    except OSError as exc:
                        warnings.append({'path': str(path), 'reason': str(exc)})
        known, versions = {}, {}
        for entry in data['entries']:
            locations = [(entry['path'], entry['sha256'], 'canonical')]
            locations += [(p, entry.get('origin_sha256', {}).get(p, entry['sha256']), 'origin')
                          for p in entry.get('origin_paths', [])]
            locations += [(v['path'], v['sha256'], 'retained_version') for v in entry.get('versions', [])]
            for path, digest, kind in locations:
                known[path] = {'id': entry['id'], 'sha256': digest, 'kind': kind}
                versions.setdefault(digest, []).append(path)
        added, modified, missing, moved, duplicates = [], [], [], [], []
        unknown = {p: v for p, v in files.items() if p not in known}
        for path, old in known.items():
            if path in files:
                if files[path]['sha256'] != old['sha256']:
                    modified.append(dict(files[path], id=old['id'], previous_sha256=old['sha256'], location=old['kind']))
            else:
                candidates = [p for p, v in unknown.items() if v['sha256'] == old['sha256']]
                event = {'id': old['id'], 'path': path, 'location': old['kind']}
                if candidates:
                    moved.append(dict(event, candidates=candidates))
                else:
                    missing.append(event)
        unknown_hashes = {}
        for path, item in sorted(unknown.items()):
            matches = versions.get(item['sha256'], []) + unknown_hashes.get(item['sha256'], [])
            if matches:
                duplicates.append(dict(item, matches=matches))
            else:
                added.append(item)
            unknown_hashes.setdefault(item['sha256'], []).append(path)
        # Pending classification is visible even after a previously acknowledged scan.
        pending = [e['id'] for e in data['entries'] if e['category'] == 'unclassified']
        return {'registry_sha256': version, 'files': list(files.values()), 'added': added,
                'modified': modified, 'missing': missing, 'moved': moved, 'duplicates': duplicates,
                'warnings': warnings, 'pending_classification': pending,
                'affected_ids': sorted({x['id'] for x in modified + missing + moved})}


def validate_item(item):
    if not isinstance(item, dict):
        raise ValueError('Material item must be an object')
    if item.get('category') not in CATEGORIES:
        raise ValueError('Choose a supported category after inspecting content')
    sha = item.get('sha256')
    if not isinstance(sha, str) or len(sha) != 64 or any(c not in '0123456789abcdef' for c in sha):
        raise ValueError('Item requires the inspected source SHA256')
    chapters = item.get('chapters', [])
    if not isinstance(chapters, list):
        raise ValueError('chapters must be a list')
    for chapter in chapters:
        if (not isinstance(chapter, dict) or not isinstance(chapter.get('chapter'), str)
                or not chapter['chapter'].strip() or not isinstance(chapter.get('locator'), str)
                or not chapter['locator'].strip()):
            raise ValueError('Each chapter mapping requires chapter and page/time locator')
    if not isinstance(item.get('inspection'), str) or not item['inspection'].strip():
        raise ValueError('Describe actual inspection scope; registration is not reading')
    if 'uses' in item and (not isinstance(item['uses'], list) or any(not isinstance(x, str) for x in item['uses'])):
        raise ValueError('uses must be a list of labels')
    for key in ('version', 'academic_year', 'notes'):
        if key in item and not isinstance(item[key], str):
            raise ValueError(key + ' must be text')
    if 'related_ids' in item and (not isinstance(item['related_ids'], list) or
                                any(not isinstance(v, str) for v in item['related_ids'])):
        raise ValueError('related_ids must be a list of material IDs')
    return plain_path(item['path'])


def destination_for(base, source, digest, planned_targets=None):
    def conflicts(candidate):
        if candidate.exists() and (not candidate.is_file() or sha_file(candidate) != digest):
            return True
        if planned_targets is not None and str(candidate) in planned_targets and planned_targets[str(candidate)] != digest:
            return True
        return False

    candidate = plain_path(base / source.name)
    if conflicts(candidate):
        candidate = plain_path(base / (source.stem + '--' + digest[:12] + source.suffix))
        if conflicts(candidate):
            raise ValueError('Version destination collision; keep both files and inspect')
    return candidate


def _plan_import_entry(root, data, item, mode, planned_targets=None, dry_run=False):
    if is_readonly_materials(data, record_root=root):
        raise ValueError(
            'Materials directory is read-only (' + data['materials_root']
            + '); cannot import or write files into it (migrate explicitly via course_files.py set-access --access writable if authorized)'
        )
    source = validate_item(item)
    managed = plain_path(data['materials_root'])
    if output_tree(source, root):
        raise ValueError('Course records are not material sources')
    if not any(beneath(source, plain_path(p)) for p in data['source_roots']):
        raise ValueError('Source is outside the declared material roots')
    if not source.is_file() or sha_file(source) != item['sha256']:
        raise ValueError('Source changed after inspection or is not a file')
    entries = data['entries']
    by_id = [e for e in entries if e['id'] == item.get('id')]
    if item.get('id') and not by_id:
        raise ValueError('Unknown material id')
    matched = by_id or [e for e in entries if str(source) == e['path'] or str(source) in e.get('origin_paths', [])]
    matched = matched or [e for e in entries if e['sha256'] == item['sha256']]
    existing = matched[0] if matched else None
    target_base = plain_path(managed / item['category'])
    if not dry_run:
        target_base.mkdir(parents=True, exist_ok=True)
    if existing and existing['sha256'] == item['sha256'] and existing['category'] == item['category']:
        target = plain_path(existing['path'])
        if target.parent != target_base or (
                not target.exists() and (planned_targets is None or str(target) not in planned_targets)):
            target = destination_for(target_base, source, item['sha256'], planned_targets=planned_targets)
    else:
        target = destination_for(target_base, source, item['sha256'], planned_targets=planned_targets)
    if target.parent != target_base:
        raise ValueError('Canonical material path is outside its category folder')
    existed = target.exists() or (planned_targets is not None and str(target) in planned_targets)
    if target.exists() and (not target.is_file() or sha_file(target) != item['sha256']):
        raise ValueError('Existing canonical source changed; rescan before importing')
    entry = dict(existing) if existing else {'id': 'M-' + uuid.uuid4().hex[:12], 'versions': []}
    old_path = entry.get('path')
    # A category correction relocates the same bytes; it is not a new version.
    if existing and existing['sha256'] != item['sha256']:
        retained = {'path': existing['path'], 'sha256': existing['sha256']}
        entry['versions'] = [*entry.get('versions', [])]
        previous_file = plain_path(existing['path'])
        if previous_file.is_file() and sha_file(previous_file) == existing['sha256']:
            if retained not in entry['versions']:
                entry['versions'].append(retained)
        else:
            entry['unavailable_versions'] = [*entry.get('unavailable_versions', []), retained]
    origins = set(entry.get('origin_paths', []))
    origin_hashes = {p: entry.get('origin_sha256', {}).get(p, entry.get('sha256')) for p in origins}
    # Origins mean live copies only. Moved locations remain provenance so a
    # later scan does not report their intentional absence as lost material.
    in_inbox = beneath(source, managed / 'inbox')
    if mode == 'copy' and not beneath(source, managed):
        origins.add(str(source))
        origin_hashes[str(source)] = item['sha256']
    provenance = {'path': str(source), 'sha256': item['sha256']}
    entry['received_sources'] = [*entry.get('received_sources', [])]
    if (source != target or not existing or existing['sha256'] != item['sha256']) and provenance not in entry['received_sources']:
        entry['received_sources'].append(provenance)
    move_sources = [{'path': str(source), 'sha256': item['sha256'],
                     'remove': mode == 'move' and source != target}]
    cleanup_paths = []
    if existing and existing['sha256'] == item['sha256'] and old_path != str(target):
        cleanup_paths.append(old_path)
    # Repair older reclassification entries which called identical bytes a
    # retained version, while keeping every genuine different-byte version.
    kept_versions = []
    for retained in entry.get('versions', []):
        if retained['sha256'] == item['sha256'] and retained['path'] != str(target):
            cleanup_paths.append(retained['path'])
        else:
            kept_versions.append(retained)
    entry['versions'] = kept_versions
    for value in cleanup_paths:
        previous = plain_path(value)
        if not beneath(previous, managed):
            raise ValueError('Canonical reclassification cannot remove an external retained version')
        if previous.exists() and str(previous) not in {s['path'] for s in move_sources}:
            if not previous.is_file() or sha_file(previous) != item['sha256']:
                raise ValueError('Previous canonical file changed; preserve it and rescan')
            move_sources.append({'path': str(previous), 'sha256': item['sha256'], 'remove': True})
    moved = [*entry.get('moved_sources', [])]
    for movement in move_sources:
        if movement['remove']:
            origins.discard(movement['path'])
            origin_hashes.pop(movement['path'], None)
            location = {'path': movement['path'], 'sha256': movement['sha256']}
            if location not in moved:
                moved.append(location)
    entry.update(path=str(target), sha256=item['sha256'], size=source.stat().st_size,
                 original_name=entry.get('original_name', source.name), origin_paths=sorted(origins),
                 origin_sha256=origin_hashes,
                 category=item['category'], chapters=item.get('chapters', []),
                 inspection=item['inspection'], uses=item.get('uses', []),
                 moved_sources=moved, import_mode=mode)
    for key in ('version', 'academic_year', 'notes', 'related_ids'):
        if key in item:
            entry[key] = item[key]
    data['entries'] = [entry if e['id'] == entry['id'] else e for e in entries] if existing else [*entries, entry]
    content = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
    validate_registry(data)
    if planned_targets is not None:
        planned_targets[str(target)] = item['sha256']
    return source, entry, target, existed, move_sources, in_inbox, old_path, content


def _import_material_locked(root, item, expected, mode='move'):
    data, version = registry(root)
    if version != expected:
        raise records.StaleVersionError('Stale material registry; re-read and merge')
    source, entry, target, existed, move_sources, in_inbox, old_path, content = _plan_import_entry(
        root, data, item, mode, dry_run=False)
    # The journal covers target publication, registry commit and source
    # removal; interruptions remain explicit until finish/abort recovery.
    _, registry_path = records.target_path(root, 'materials.json')
    previous = registry_path.read_bytes()
    if records.digest(previous) != expected:
        raise records.StaleVersionError('Stale material registry; keep imported bytes and merge')
    stage = str(target.parent / ('.intake-move-' + uuid.uuid4().hex)) if not existed else None
    plan = {'schema_version': 1, 'mode': mode,
            'registry_before': previous.decode('utf-8'), 'registry_after': content,
            'target': {'path': str(target), 'sha256': item['sha256'], 'created': not existed},
            'stage': stage, 'sources': move_sources}
    result = course_moves.start_move(root, plan)
    consumed = str(source) in result['removed_sources']
    public_result = {'id': entry['id'], 'path': str(target), 'sha256': records.digest(content.encode('utf-8')),
                     'source_sha256': item['sha256'], 'inbox_consumed': in_inbox and consumed,
                     'source_preserved': source.exists(), 'previous_path': old_path, 'mode': mode,
                     'removed_sources': result['removed_sources']}
    rollback_info = {'target': str(target), 'sha256': item['sha256'], 'created': not existed,
                     'removed_sources': list(result['removed_sources'])}
    return public_result, rollback_info


def import_material(root, item, expected, mode='move'):
    if mode not in ('move', 'copy'):
        raise ValueError('Choose move or explicit copy for material import')
    validate_item(item)
    root = resolve_record_root(root)
    with records.course_lock(root):
        result, _ = _import_material_locked(root, item, expected, mode=mode)
        return result


def register_readonly_material(root, item, expected):
    """Index an existing material file in-place without writing, moving, or creating dirs in materials_root."""
    source = validate_item(item)
    root = resolve_record_root(root)
    records.check_visible_root(root)
    with records.course_lock(root):
        data, version = registry(root)
        if version != expected:
            raise records.StaleVersionError('Stale material registry; re-read and merge')
        if output_tree(source, root):
            raise ValueError('Course records are not material sources')
        if not any(beneath(source, plain_path(p)) for p in data['source_roots']):
            raise ValueError('Source is outside the declared material roots')
        if not source.is_file() or sha_file(source) != item['sha256']:
            raise ValueError('Source changed after inspection or is not a file')
        entries = data['entries']
        by_id = [e for e in entries if e['id'] == item.get('id')]
        if item.get('id') and not by_id:
            raise ValueError('Unknown material id')
        matched = by_id or [e for e in entries if str(source) == e['path'] or str(source) in e.get('origin_paths', [])]
        matched = matched or [e for e in entries if e['sha256'] == item['sha256']]
        existing = matched[0] if matched else None
        entry = dict(existing) if existing else {'id': 'M-' + uuid.uuid4().hex[:12], 'versions': []}
        if existing and existing['sha256'] != item['sha256']:
            retained = {'path': existing['path'], 'sha256': existing['sha256']}
            entry['versions'] = [*entry.get('versions', [])]
            previous_file = plain_path(existing['path'])
            if previous_file.is_file() and sha_file(previous_file) == existing['sha256']:
                if retained not in entry['versions']:
                    entry['versions'].append(retained)
            else:
                entry['unavailable_versions'] = [*entry.get('unavailable_versions', []), retained]
        provenance = {'path': str(source), 'sha256': item['sha256']}
        entry['received_sources'] = [*entry.get('received_sources', [])]
        if provenance not in entry['received_sources']:
            entry['received_sources'].append(provenance)
        entry.update(
            path=str(source), sha256=item['sha256'], size=source.stat().st_size,
            original_name=entry.get('original_name', source.name),
            origin_paths=sorted(set(entry.get('origin_paths', []))),
            origin_sha256=dict(entry.get('origin_sha256', {})),
            category=item['category'], chapters=item.get('chapters', []),
            inspection=item['inspection'], uses=item.get('uses', []),
            moved_sources=[*entry.get('moved_sources', [])],
            import_mode='reference',
        )
        for key in ('version', 'academic_year', 'notes', 'related_ids'):
            if key in item:
                entry[key] = item[key]
        data['entries'] = [entry if e['id'] == entry['id'] else e for e in entries] if existing else [*entries, entry]
        validate_registry(data)
        content = (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
        _, registry_path = records.target_path(root, 'materials.json')
        previous = registry_path.read_bytes()
        if records.digest(previous) != expected:
            raise records.StaleVersionError('Stale material registry; re-read and merge')
        backup = records.backup_record(root, registry_path, previous) if content != previous else None
        if content != previous:
            records.atomic_write(registry_path, content)
        if registry_path.read_bytes() != content:
            raise OSError('Material registry read-back verification failed')
    return {
        'id': entry['id'], 'path': str(source), 'sha256': records.digest(content),
        'source_sha256': item['sha256'], 'changed': content != previous,
        'backup': backup, 'mode': 'reference', 'source_preserved': True,
    }


def load_json_arg(value):
    text = sys.stdin.read() if value == '-' else Path(value).read_text(encoding='utf-8')
    return json.loads(text)


class BatchImportError(ValueError):
    def __init__(self, message, report):
        super().__init__(message)
        self.report = report


def import_materials_batch(root, items, expected, mode='move'):
    if mode not in ('move', 'copy'):
        raise ValueError('Choose move or explicit copy for material import')
    if not isinstance(items, list) or not items:
        raise ValueError('Batch import requires a nonempty list of material items')
    root = resolve_record_root(root)
    seen_sources = set()
    for item in items:
        source = validate_item(item)
        if str(source) in seen_sources:
            raise ValueError('Duplicate source path in batch: ' + str(source))
        seen_sources.add(str(source))
    with records.course_lock(root):
        data, version = registry(root)
        if version != expected:
            raise records.StaleVersionError('Stale material registry; re-read and merge')
        # Full dry-run preflight across all items before touching any file.
        sim_data = copy.deepcopy(data)
        planned_targets = {}
        for item in items:
            _plan_import_entry(root, sim_data, item, mode, planned_targets=planned_targets, dry_run=True)
        current_expected = expected
        results = []
        for idx, item in enumerate(items):
            try:
                res, _ = _import_material_locked(root, item, current_expected, mode=mode)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                pending_move = course_moves.pending_path(root).exists()
                after_finish = items[idx + 1:]
                if pending_move:
                    if after_finish:
                        hint = (
                            'Run course_files.py move-recover --decision finish or abort first, '
                            'then re-read materials.json: after finish, retry only remaining_after_finish '
                            '(skip the recovered failed_item); after abort, retry remaining_after_abort '
                            '(including failed_item).'
                        )
                    else:
                        hint = (
                            'Run course_files.py move-recover --decision finish or abort first, '
                            'then re-read materials.json: after finish, the batch is complete '
                            '(remaining_after_finish is empty, no retry needed); after abort, retry '
                            'remaining_after_abort (including failed_item).'
                        )
                else:
                    hint = (
                        'Re-read materials.json (preserving any manual edits) and retry '
                        'remaining_items with the current registry SHA.'
                    )
                report = {
                    'status': 'partial_failure' if results else 'failed',
                    'error': str(exc),
                    'pending_move_recovery': pending_move,
                    'recovery_hint': hint,
                    'completed_count': len(results),
                    'completed': results,
                    'failed_item': item,
                    'remaining_items': items[idx:],
                    'last_committed_registry_sha256': current_expected,
                }
                if pending_move:
                    report['remaining_after_finish'] = after_finish
                    report['remaining_after_abort'] = items[idx:]
                raise BatchImportError(str(exc), report) from exc
            results.append(res)
            current_expected = res['sha256']
    return {
        'count': len(results),
        'moved_count': sum(1 for r in results if not r['source_preserved'] and r['removed_sources']),
        'removed_sources_count': sum(len(r['removed_sources']) for r in results),
        'registry_sha256': current_expected,
        'mode': mode,
        'results': results,
    }


def relative_url(target, root):
    return quote(os.path.relpath(target, root).replace(os.sep, '/'), safe='/')


def _collect_output_sections(root, show_solutions=False):
    sections = []
    groups = [('课后与章节笔记', 'notes', {'.html', '.pdf'}),
              ('备考交互测验与闪卡', 'quizzes', {'.html'}),
              ('课堂原记录', 'lessons', {'.md'}), ('临时答疑', 'side-notes', {'.md'}), ('练习题', 'questions/prompts', {'.md'}),
              ('作答与反馈', 'practice', {'.md'}), ('已展示的题解集', 'reviews', {'.html'}),
              ('题目与考试分析简报', 'exam', {'.md'}), ('字幕阅读与疑点', 'transcripts', {'.md'})]
    if show_solutions:
        groups.append(('答案解析（按请求展示）', 'questions/solutions', {'.md'}))
    else:
        sections.append(('作者答案解析', []))
    for label, directory, suffixes in groups:
        paths = []
        base = root / directory
        if base.is_symlink():
            raise ValueError('Output folders cannot be symlinks')
        if base.exists():
            for path in sorted(base.rglob('*')):
                if directory == 'exam' and path.relative_to(base).as_posix() != 'brief.md':
                    continue
                if path.suffix in suffixes and path.is_file() and not any(x.startswith('.') for x in path.relative_to(root).parts):
                    _, path = records.target_path(root, path.relative_to(root).as_posix())
                    title = '查看分析简报' if directory == 'exam' else path.relative_to(base).as_posix()
                    paths.append((title, relative_url(path, root), ''))
        sections.append((label, paths))
    return sections


def _resume_link_label(rel_path):
    name = Path(rel_path).name
    if rel_path.startswith('lessons/'):
        return '继续课节 · ' + name
    if rel_path.startswith('notes/'):
        return '对应笔记 · ' + name
    if rel_path.startswith('quizzes/'):
        return '交互测验 · ' + name
    if rel_path.startswith('questions/prompts/'):
        return '练习题 · ' + name
    if rel_path.startswith('practice/'):
        return '待订正/反馈 · ' + name
    if rel_path.startswith('reviews/'):
        return '题解集 · ' + name
    if rel_path.startswith('exam/'):
        return '考试简报 · ' + name
    if rel_path.startswith('side-notes/'):
        return '临时答疑 · ' + name
    return name


def _resume_fallback_label(rel_path):
    name = Path(rel_path).name
    if rel_path.startswith('notes/chapters/'):
        return '章笔记首页 · ' + name
    if rel_path.startswith('notes/'):
        return '笔记首页 · ' + name
    if rel_path.startswith('quizzes/'):
        return '交互测验首页 · ' + name
    if rel_path.startswith('reviews/'):
        return '题解集首页 · ' + name
    return '页面首页 · ' + name


def _inferred_token_label(rel_path, role='next'):
    p = Path(rel_path)
    if rel_path.startswith('notes/chapters/'):
        return '回看 ' + p.stem + ' 笔记'
    if rel_path.startswith('lessons/') and role == 'where':
        return '继续当前课节 · ' + p.name
    return _resume_link_label(rel_path)


class _HtmlIdsParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.ids = set()

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in {'script', 'style', 'code', 'pre'}:
            self.skip_depth += 1
            return
        if self.skip_depth == 0:
            for k, v in attrs:
                kl = k.lower()
                if kl == 'id' and v:
                    self.ids.add(v)
                elif t == 'a' and kl == 'name' and v:
                    self.ids.add(v)

    def handle_endtag(self, tag):
        if tag.lower() in {'script', 'style', 'code', 'pre'} and self.skip_depth > 0:
            self.skip_depth -= 1


def _html_ids(path):
    parser = _HtmlIdsParser()
    try:
        parser.feed(Path(path).read_text(encoding='utf-8'))
    except (OSError, UnicodeError):
        return set()
    return parser.ids


_SUITE_SKILL_TOKEN = re.compile(
    r'(?:study-planner|course-study|exam-analysis|practice-builder|study-notes)(?![A-Za-z0-9_-])'
)


def active_checkpoint(text):
    """Select the newest sibling round by date, retaining shared headings and line numbers."""
    lines = (text or '').splitlines()
    headings, parents, newest = {}, {}, {}
    fence, archive_level = '', 0
    for index, line in enumerate(lines):
        fm = re.match(r'^\s*(`{3,}|~{3,})', line)
        if fm:
            if not fence:
                fence = fm[1]
            elif line.strip().strip(fence[0]) == '' and len(fm[1]) >= len(fence):
                fence = ''
            continue
        heading = None if fence else re.match(r'^(#{1,6})\s+(.+)', line.strip())
        if not heading:
            continue
        level, title = len(heading[1]), heading[2].strip('* ')
        if archive_level and level > archive_level:
            continue
        parents = {k: v for k, v in parents.items() if k < level}
        group = (parents.get(max(parents, default=0)), level)
        parents[level] = index
        archived = re.match(r'上一轮|上轮教学|前一轮|历史(?:记录|断点|进度|轮次|教学)|旧(?:课记录|断点|轮次)|归档|History\b|Archive\b|Previous round\b', title, re.I)
        archive_level = level if archived else 0
        headings[index] = (level, bool(archived), None)
        entry = re.match(r'(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?(?!\d).*(?:授课|讲授|学习|重学|续学|L\d+|课节|断点|复习|微课|复盘|答疑|练习)', title, re.I)
        if entry and not archived:
            try:
                day = date(*map(int, entry.groups()))
            except ValueError:
                continue
            headings[index] = (level, False, group)
            clock = re.search(r'(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?', title)
            sequence = re.search(r'(?:#|序号\s*|seq=)(\d+)', title, re.I)
            stamp = tuple(map(int, clock.groups('0'))) if clock else (-1, 0, 0)
            rank = (day, int(sequence[1]) if sequence else 0, stamp, bool(re.search(r'重学|重新开始|全新学习', title)))
            if group not in newest or rank > newest[group][0]:
                newest[group] = (rank, index)
    skip_level = 0
    for index in range(len(lines)):
        if index in headings:
            level, archived, group = headings[index]
            if not skip_level or level <= skip_level:
                skip_level = level if archived or (group and newest[group][1] != index) else 0
        if skip_level:
            lines[index] = ''
    return '\n'.join(lines)


def _simple_formula(body):
    # Legacy checkpoints only. Do not guess the meaning of a complex source expression.
    body = body.strip()
    if re.fullmatch(r'[A-Za-zΑ-ω0-9 +−=().*/^-]+', body):
        pretty = re.sub(r'\^([0-9]+)', lambda m: m[1].translate(str.maketrans('0123456789','⁰¹²³⁴⁵⁶⁷⁸⁹')), body)
        if '^' not in pretty:
            return pretty
    return '相关公式（详见原课节）'


def _strip_inline_math_for_summary(value):
    """Replace inline LaTeX spans with a readable marker without touching $skill-name or currency."""
    value = re.sub(r'\\\((.*?)\\\)|\\\[(.*?)\\\]', lambda m: _simple_formula(m[1] or m[2] or ''), value)
    out = []
    i = 0
    n = len(value)
    while i < n:
        ch = value[i]
        if ch != '$' or math_text._escaped(value, i):
            out.append(ch)
            i += 1
            continue
        # Preserve suite skill invocations like $course-study / $study-planner.
        if _SUITE_SKILL_TOKEN.match(value, i + 1):
            out.append(ch)
            i += 1
            continue
        # Preserve prose currency amounts like $10 ... $20.
        if math_text.is_currency_dollar(value, i):
            out.append(ch)
            i += 1
            continue
        is_display = (i + 1 < n and value[i + 1] == '$')
        delim_len = 2 if is_display else 1
        j = i + delim_len
        close = None
        while j < n:
            if value[j] == '$' and not math_text._escaped(value, j):
                if is_display:
                    if j + 1 < n and value[j + 1] == '$':
                        close = j
                        break
                else:
                    if not _SUITE_SKILL_TOKEN.match(value, j + 1) and not math_text.is_currency_dollar(value, j):
                        close = j
                        break
            j += 1
        if close is not None and close > i + delim_len:
            out.append(_simple_formula(value[i + delim_len:close]))
            i = close + delim_len
        else:
            out.append(ch)
            i += 1
    summary = ''.join(out)
    if math_text.has_raw_math(summary, in_code=True):
        return '请打开课节查看该步骤的公式和说明'
    return summary


def _is_completed_revisit_item(raw_item):
    s = raw_item.strip()
    if not s:
        return True
    if re.match(r'^\[(?:[xX]|已完成|已回访|已通过|done|completed|resolved)\]\s*', s, re.IGNORECASE):
        return True
    if re.match(r'^[✅☑✔✓]', s):
        return True
    if re.fullmatch(r'~~.+~~', s):
        return True
    if re.search(
        r'(?:状态\s*[:：]|status\s*[:=])\s*(?:已完成|已回访|已通过|已解决|已关闭|已结项|已掌握|done|completed|resolved|closed)\b',
        s, re.IGNORECASE,
    ):
        return True
    if re.search(
        r'(?:^|[（(\[【\s·—\-/])(?:已完成|已回访|已通过|已解决|已关闭|已结项|已掌握|done|completed|resolved)(?:$|[）)\]】\s·。，,；;])',
        s, re.IGNORECASE,
    ):
        return True
    return False


def _strip_unchecked_box(raw_item):
    s = re.sub(r'^\[\s*(?:待回访|pending|todo)?\s*\]\s*', '', raw_item.strip(), flags=re.IGNORECASE)
    s = re.sub(r'^(?:状态\s*[:：]\s*(?:待回访|未完成|pending)|status\s*[:=]\s*pending)\s*[|·—\-：:]?\s*', '', s, flags=re.IGNORECASE)
    return s.strip()


_EMPTY_REVISIT_RE = re.compile(
    r'^(?:无|暂无|暂时无|目前无|没有|none|n/?a)(?:[（(][^）)]*[）)])?[。.!！]*$',
    re.IGNORECASE,
)


def _revisit_identity(item):
    value = re.sub(r'^(?:\[[^]]*\]|✅|☑|✔|✓|~~)\s*', '', item.strip()).strip('~ ')
    value = re.sub(r'^(?:状态|status)\s*[:=：][^|｜]*[|｜]\s*', '', value, flags=re.I)
    value = re.sub(r'[\s（(·—,，；;|]*?(?:状态|status)\s*[:=：].*$', '', value, flags=re.I)
    value = re.sub(r'[\s（(·—,，；;|]+(?:已完成|已回访|已通过|已解决|已关闭|已结项|已掌握|done|completed|resolved)[）)]?$', '', value, flags=re.I)
    return re.sub(r'\s+', '', _clean_resume_line(value)).casefold().strip('。；：:')


_REVIEW_TAG = re.compile(r'<!--\s*review:([\w.-]+)\s+(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)\s*-->')
_STANDALONE_REVIEW = re.compile(
    r'^\[[ xX✓✔]\]\s*(?:下次课前|下次上课前|下次复习时|待回访|间隔回访|下次回访|回访日|到期\s*\d{4}-\d\d-\d\d)')


def _scan_revisit_items(text, states):
    if not text:
        return
    in_revisit = False
    section_level = 0
    inline_revisit_indent = None
    fence_char, fence_len = None, 0
    revisit_heading = re.compile(
        r'^(#{1,4})\s*(?:待回访|间隔复习|间隔回访|到期回访|后续回访|回访计划|回访队列|复习计划|章末回访|待巩固|后续巩固|'
        r'未解项\s*[/／、与和]\s*待回访|待观察与回访|(?:Revisit|Spaced\s+Review|Review\s+Plan|Follow[- ]up\s+Review)\b)',
        re.IGNORECASE,
    )
    inline_revisit = re.compile(
        r'^(?:[-*+]|\d+[.)])\s+(?:\*\*)?'
        r'(?:待回访|到期回访|间隔复习|间隔回访|后续回访|回访计划|回访队列|复习计划|章末回访|下次回访|待巩固|复习|'
        r'未解项\s*[/／]\s*待回访|Revisit|Review\s+Plan)'
        r'(?:\*\*)?\s*[：:]\s*(.*)$',
        re.IGNORECASE,
    )
    any_heading = re.compile(r'^(#{1,6})\s+\S')
    list_re = re.compile(r'^(?:[-*+]|\d+[.)])\s+(.+)$')
    parent_indent = completed_indent = None
    pending = []
    local_states = {}
    for raw_line in text.splitlines():
        indent = len(raw_line) - len(raw_line.lstrip(' \t'))
        line = raw_line.strip()
        fm = re.match(r'^(`{3,}|~{3,})', line)
        if fm:
            tok = fm.group(1)
            if fence_char is None:
                fence_char, fence_len = tok[0], len(tok)
            elif tok[0] == fence_char and len(tok) >= fence_len and line.strip(tok[0]) == '':
                fence_char, fence_len = None, 0
            continue
        if fence_char is not None or not line or line.startswith('<!--') or line.startswith('>'):
            continue
        hm = any_heading.match(line)
        if hm:
            parent_indent = completed_indent = None
            inline_revisit_indent = None
            lvl = len(hm.group(1))
            if revisit_heading.match(line):
                in_revisit, section_level = True, lvl
            elif in_revisit and lvl <= section_level:
                in_revisit = False
            continue
        if inline_revisit_indent is not None and indent <= inline_revisit_indent:
            inline_revisit_indent = None
        candidate = None
        if inline_revisit_indent is not None and indent > inline_revisit_indent:
            lm = list_re.match(line)
            candidate = lm.group(1) if lm else line
        elif in_revisit:
            if _FORMAL_EXAM_FIELD_RE.match(re.sub(r'`[^`]+`', '', line)):
                continue
            lm = list_re.match(line)
            if lm:
                candidate = lm.group(1)
        else:
            # A tagged task or a specific review trigger is explicit even outside a review heading.
            # Keep unrelated checklists, quoted examples and fenced samples out of the queue.
            lm = list_re.match(line)
            if lm and (_REVIEW_TAG.search(lm[1]) or _STANDALONE_REVIEW.match(lm[1])):
                candidate = lm[1]
            im = inline_revisit.match(line)
            if im:
                val = im.group(1).strip()
                if val:
                    candidate = val
                else:
                    inline_revisit_indent = indent
                    continue
        if completed_indent is not None:
            if indent > completed_indent:
                continue
            completed_indent = None
        if candidate and indent > 0:
            detail = _clean_resume_line(candidate)
            if re.match(r'^(?:原卡点|现状|换情境方向|触发时机|触发条件|当前状态|备注)', detail):
                if parent_indent is not None and indent > parent_indent and re.match(r'^触发(?:时机|条件)[：:]', detail):
                    trigger = _strip_inline_math_for_summary(re.split('[：:]', detail, maxsplit=1)[-1].split('；')[0].strip('。 '))
                    if trigger and trigger not in pending[-1]['text']:
                        pending[-1]['text'] = pending[-1]['text'].rstrip('：:') + '（' + trigger + '）'
                continue
        if candidate:
            parent_indent = None
            # Optional stable ID and UTC timestamp let a later explicit re-open supersede completion.
            meta = _REVIEW_TAG.search(candidate)
            candidate = re.sub(r'<!--.*?-->', '', candidate).strip()
            key = ('id:' + meta[1]) if meta else _revisit_identity(candidate)
            cleaned = _clean_resume_line(_strip_unchecked_box(candidate))
            if not key or not cleaned or _EMPTY_REVISIT_RE.match(cleaned):
                continue
            done = _is_completed_revisit_item(candidate)
            entry = {'text': _strip_inline_math_for_summary(cleaned), 'status': 'done' if done else 'pending'}
            if meta:
                entry.update(id=meta[1], updated_at=meta[2])
            pending.append(entry)
            if key not in local_states or entry.get('updated_at', '') >= local_states[key].get('updated_at', ''):
                local_states[key] = entry
            if done:
                completed_indent = indent
            else:
                parent_indent = indent
    # Reconcile untagged completions already in `states` against tagged entries in later files.
    untagged_done = {k for k, v in states.items() if not k.startswith('id:') and v['status'] == 'done'}
    for key, entry in local_states.items():
        if key not in states:
            if key.startswith('id:') and entry['status'] == 'pending' and _revisit_identity(entry['text']) in untagged_done:
                continue
            states[key] = entry
        elif entry.get('updated_at', '') > states[key].get('updated_at', ''):
            states[key] = entry


def review_priority(entry):
    # Explicit dates and imminent triggers come first. No inferred memory probabilities.
    text = entry['text']
    match = re.search(r'(?:到期|截止|回访日|due)[：:\s=]*(\d{4}-\d\d-\d\d)', text, re.I)
    due = None
    if match:
        try:
            due = date.fromisoformat(match[1])
        except ValueError:
            pass
    today = date.today()
    if due is None and re.search(r'今天|今日|本节课|本次课|立即|已到期', text):
        due = today
    if due is not None:
        entry['due'] = due.isoformat()
    if due is not None and due <= today:
        bucket = 0
    elif re.search(r'下次课前|先修必需|明天', text) or (due is not None and due <= today + timedelta(days=7)):
        bucket = 1
    elif '下学期' in text:
        bucket = 3
    else:
        bucket = 2
    return (bucket, due or date.max, 0 if re.search(r'高优先|考前重点|反复出错', text) else 1)


def apply_chapter_reviews(root, states):
    base = records.round_base(root)
    pointer = plain_path(base / records.ROUND_POINTER)
    if not pointer.is_file():
        return
    info = json.loads(pointer.read_text(encoding='utf-8'))
    if info['active'] != ('original' if base == root else root.name):
        return
    untagged_done = {k for k, v in states.items() if not k.startswith('id:') and v['status'] == 'done'}
    for chapter, handoff in info.get('transfers', {}).items():
        for key, item in handoff['reviews'].items():
            current = states.get(key)
            if current:
                cur_ts, item_ts = current.get('updated_at', ''), item.get('updated_at', '')
                if cur_ts > item_ts:
                    continue
                if current['status'] == 'done' and cur_ts >= item_ts:
                    continue
                # Never close a different chapter's item merely because an ID was reused.
                if chapter not in current['text'] and current['text'] != item['text'] and key.startswith('id:'):
                    continue
            elif key.startswith('id:') and item['status'] == 'pending' and _revisit_identity(item['text']) in untagged_done:
                continue
            states[key] = item


def extract_study_cues(root, checkpoint=None):
    """Best-effort read-only extraction of pending revisit items and confirmed YYYY-MM-DD exam dates."""
    today = date.today()
    cp_path = root / 'current.md'
    cp_text = checkpoint
    if cp_text is None and not cp_path.is_symlink() and cp_path.is_file():
        try:
            cp_text = cp_path.read_text(encoding='utf-8')
        except (OSError, UnicodeError):
            cp_text = ''
    cp_text = active_checkpoint(cp_text)
    states = {}
    _scan_revisit_items(cp_text, states)
    plan_md = root / 'study-plan.md'
    if not plan_md.is_symlink() and plan_md.is_file():
        try:
            _scan_revisit_items(active_checkpoint(plan_md.read_text(encoding='utf-8')), states)
        except (OSError, UnicodeError):
            pass
    apply_chapter_reviews(root, states)
    revisit_entries = sorted((v for v in states.values() if v['status'] == 'pending'), key=review_priority)
    revisit_items = [v['text'] for v in revisit_entries]
    exam_dates, unconfirmed_exam_dates = extract_exam_dates(root, cp_text, today)
    return {
        'revisit_items': revisit_items,
        'revisit_entries': revisit_entries,
        'exam_dates': exam_dates,
        'unconfirmed_exam_dates': unconfirmed_exam_dates,
    }


def _extract_resume_summary(root, show_solutions=False, checkpoint=None):
    """Extract honest 'where we stopped' and 'what to do next' from current.md (read-only)."""
    cp_path = root / 'current.md'
    if checkpoint is None:
        if cp_path.is_symlink() or not cp_path.is_file():
            return None
        try:
            text = cp_path.read_text(encoding='utf-8')
        except (OSError, UnicodeError):
            return None
    else:
        text = checkpoint
    text = active_checkpoint(text)
    if not text.strip():
        return None

    constraint_heading_re = re.compile(r'^(#{1,3})\s*(?:当前生效讲法约束|生效讲法约束|Active Teaching Constraints)\b', re.IGNORECASE)
    where_heading_re = re.compile(
        r'^#{1,4}\s*(?:当前位置|当前断点|上次停在哪|停在哪里|已讲进度|当前进度|本课断点|Current Position|Where We Stopped|Checkpoint)\b',
        re.IGNORECASE,
    )
    next_heading_re = re.compile(
        r'^#{1,4}\s*(?:下一步|下次(?:最优一步|从哪接|计划|安排)?|今天先做(?:什么)?|待订正|后续安排|Next Step|Next|Upcoming|To Review)\b',
        re.IGNORECASE,
    )
    where_inline_re = re.compile(
        r'^(?:当前所在单元|当前单元|当前断点|当前位置|当前停在|上次停在哪|停在哪里|停在|本课断点|已讲到|已讲范围|已讲边界|当前进度|Stopped at|Current checkpoint)\s*[：:]\s*(.*)$',
        re.IGNORECASE,
    )
    next_inline_re = re.compile(
        r'^(?:下一步|下次最优一步|下次从哪接|下次计划|今天先做(?:什么)?|下一主线|后续主线|待继续|优先下一步|Next step|Next)\s*[：:]\s*(.*)$',
        re.IGNORECASE,
    )
    any_heading_re = re.compile(r'^(#{1,6})\s+\S')
    fence_re = re.compile(r'^(`{3,}|~{3,})')

    fence_char = None
    fence_len = 0
    skip_level = 0
    section_role = None
    inline_role = None
    inline_indent = -1
    where_lines = []
    section_where_lines = []
    next_lines = []
    where_raw = []
    section_where_raw = []
    next_raw = []
    fallback_lines = []
    explicit_next_links = []

    for raw_line in text.splitlines():
        expanded = raw_line.replace('\t', '  ')
        indent = len(expanded) - len(expanded.lstrip(' '))
        line = expanded.strip()
        fm = fence_re.match(line)
        if fm:
            marker = fm.group(1)
            if fence_char is None:
                fence_char, fence_len = marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and line.strip(marker[0]) == '':
                fence_char, fence_len = None, 0
            continue
        if fence_char is not None:
            continue
        hm = any_heading_re.match(line)
        if hm:
            inline_role = None
            inline_indent = -1
            level = len(hm.group(1))
            if skip_level and level <= skip_level:
                skip_level = 0
            if constraint_heading_re.match(line):
                skip_level = level
                section_role = None
                continue
            if skip_level:
                continue
            if where_heading_re.match(line):
                section_role = 'where'
            elif next_heading_re.match(line):
                section_role = 'next'
            else:
                section_role = None
            continue
        if skip_level or not line or line.startswith('<!--') or line.startswith('>'):
            continue
        if inline_role is not None and indent <= inline_indent:
            inline_role = None
            inline_indent = -1
        cleaned = _clean_resume_line(line)
        if not cleaned:
            continue
        if re.match(r'^(?:续学链接|下一步链接|Next step link)\s*[:：]', cleaned, re.IGNORECASE):
            explicit_next_links.append(line)
            continue
        wm = where_inline_re.match(cleaned)
        if wm:
            val = wm.group(1).strip()
            if val:
                inline_role = None
                inline_indent = -1
                if len(where_lines) < 2:
                    where_lines.append(val)
                    where_raw.append(line)
            else:
                inline_role = 'where'
                inline_indent = indent
            continue
        nm = next_inline_re.match(cleaned)
        if nm:
            val = nm.group(1).strip()
            if val:
                inline_role = None
                inline_indent = -1
                if len(next_lines) < 2:
                    next_lines.append(val)
                    next_raw.append(line)
            else:
                inline_role = 'next'
                inline_indent = indent
            continue
        if inline_role == 'where' and indent > inline_indent:
            if len(where_lines) < 2:
                where_lines.append(cleaned)
                where_raw.append(line)
            continue
        if inline_role == 'next' and indent > inline_indent:
            if not _is_completed_revisit_item(cleaned) and len(next_lines) < 2:
                next_lines.append(_strip_unchecked_box(cleaned))
                next_raw.append(line)
            continue
        if section_role == 'where' and len(section_where_lines) < 2:
            if not _FORMAL_EXAM_FIELD_RE.match(cleaned) and not re.match(
                r'^(?:待回访|到期回访|间隔复习|间隔回访|后续回访|回访计划|复习计划|章末回访|下次回访|待巩固|Revisit|Review\s+Plan)\s*[：:]',
                cleaned, re.IGNORECASE,
            ):
                section_where_lines.append(cleaned)
                section_where_raw.append(line)
        elif section_role == 'next' and not _is_completed_revisit_item(cleaned) and len(next_lines) < 2:
            next_lines.append(_strip_unchecked_box(cleaned))
            next_raw.append(line)
        elif indent == 0 and len(fallback_lines) < 2:
            fallback_lines.append(cleaned)

    active_where_lines = where_lines or section_where_lines
    active_where_raw = where_raw or section_where_raw

    def join_lines(values):
        return '；'.join(v.rstrip('。；') for v in values) if len(values) > 1 else ''.join(values)

    where_text = join_lines(active_where_lines or fallback_lines[:1])
    next_text = join_lines(next_lines)

    def readable_summary(value):
        value = _strip_inline_math_for_summary(value)
        if len(value) > 160:
            cutoff = max(value.rfind(mark, 0, 157) for mark in '。；，')
            value = value[:cutoff + 1] if cutoff >= 75 else value[:157].rstrip() + '…'
        return value

    where_text, next_text = map(readable_summary, (where_text, next_text))
    cues = extract_study_cues(root, checkpoint=checkpoint)
    if (not explicit_next_links and not where_text and not next_text and not cues['revisit_items']
            and not cues['exam_dates'] and not cues['unconfirmed_exam_dates']):
        return None

    # Resolve verified relative artifact paths (preserving optional #fragment anchors and
    # explicit Markdown labels), plus ID-based resolution for legacy checkpoints referencing
    # existing C01/L02/Q01/P01 files without full paths.
    allowed_dirs = 'lessons|notes|quizzes|questions/prompts|practice|reviews|exam|side-notes'
    if show_solutions:
        allowed_dirs += '|questions/solutions'
    md_link_re = re.compile(
        r'\[([^\]]+)\]\(\s*((?:' + allowed_dirs + r')/[^\s<>()#\[\]（）、，。；;:"\'`]+?\.(?:html|md|pdf))'
        r'(?:#([A-Za-z0-9_.:%-]+))?\s*\)'
    )
    path_re = re.compile(
        r'(?<![^\s(\[（【《"\'`:：；;，,、])'
        r'((?:' + allowed_dirs + r')/[^\s<>()#\[\]（）、，。；;:"\'`]+?\.(?:html|md|pdf))'
        r'(?:#([A-Za-z0-9_.:%-]+))?'
        r'(?=$|[\s)\]）】》"\'`,，。；;：:!?！？.])'
    )
    token_re = re.compile(r'(?<![A-Za-z0-9_-])((?:L\d+-)?P\d+|Q\d+|C\d+|L\d+)(?![A-Za-z0-9_-])')

    broken_anchors = []
    broken_anchor_keys = set()
    missing_links = []
    html_id_cache = {}

    def _check_broken_anchor(rel_dec, frag, label_override=''):
        if not frag:
            return False
        try:
            _, target = records.target_path(root, rel_dec)
        except ValueError:
            return False
        if not (target.is_file() and not target.is_symlink() and target.suffix.lower() in {'.html', '.htm'}):
            return False
        cache_key = str(target)
        if cache_key not in html_id_cache:
            html_id_cache[cache_key] = _html_ids(target)
        if unquote(frag) not in html_id_cache[cache_key]:
            bkey = (rel_dec, frag)
            if bkey not in broken_anchor_keys:
                broken_anchor_keys.add(bkey)
                broken_anchors.append({
                    'path': rel_dec,
                    'fragment': frag,
                    'label': _clean_resume_line(label_override) if label_override else '',
                    'href': rel_dec + '#' + frag,
                })
            return True
        return False

    for chunk in [*explicit_next_links, *next_raw, *active_where_raw]:
        for lbl, rel, frag in [*[(l, r, f) for l, r, f in md_link_re.findall(chunk)], *[('', r, f) for r, f in path_re.findall(chunk)]]:
            rel_dec = unquote(rel)
            try:
                _, target = records.target_path(root, rel_dec)
                valid = target.is_file() and not target.is_symlink()
            except ValueError:
                valid = False
            if not valid:
                if rel not in missing_links:
                    missing_links.append(rel)
            elif frag:
                _check_broken_anchor(rel_dec, frag, lbl)

    def _try_add_link(rel, frag, label_override, seen, out, limit, skip_completed_practice=False, fallback_label_fn=None):
        rel = unquote(rel)
        key = rel + ('#' + frag if frag else '')
        if key in seen or (not frag and rel in seen) or len(out) >= limit:
            return
        if rel.startswith('questions/solutions/') and not show_solutions:
            return
        if rel.startswith('exam/') and rel != 'exam/brief.md':
            return
        if skip_completed_practice and rel.startswith('practice/'):
            return
        try:
            _, target = records.target_path(root, rel)
        except ValueError:
            return
        if target.is_file() and not target.is_symlink():
            effective_frag = frag
            effective_label = label_override
            if frag and _check_broken_anchor(rel, frag, label_override or ''):
                effective_frag = ''
                effective_label = _resume_fallback_label(rel)
            effective_key = rel + ('#' + effective_frag if effective_frag else '')
            if effective_key in seen:
                return
            seen.add(key)
            seen.add(effective_key)
            href = relative_url(target, root) + ('#' + quote(unquote(effective_frag), safe='_-.:') if effective_frag else '')
            default_lbl = fallback_label_fn(rel) if fallback_label_fn else _resume_link_label(rel)
            lbl = _clean_resume_line(effective_label) if effective_label else default_lbl
            out.append((_strip_inline_math_for_summary(lbl or default_lbl), href))

    def _resolve_links(chunks, seen, limit, skip_completed_practice=False, preserve_labels=False, role='next'):
        out = []
        for chunk in chunks:
            for lbl, rel, frag in md_link_re.findall(chunk):
                use_label = lbl if (preserve_labels or frag) else None
                _try_add_link(rel, frag, use_label, seen, out, limit, skip_completed_practice=skip_completed_practice)
            for rel, frag in path_re.findall(chunk):
                _try_add_link(rel, frag, None, seen, out, limit, skip_completed_practice=skip_completed_practice)
        if not out:
            for chunk in chunks:
                for tok in token_re.findall(chunk):
                    if len(out) >= limit:
                        break
                    if tok.startswith('Q'):
                        candidates = (f'quizzes/{tok}.html', f'quizzes/{tok}.md')
                    elif tok.startswith('P') or '-P' in tok:
                        candidates = (f'questions/prompts/{tok}.md',)
                    elif tok.startswith('C'):
                        candidates = (f'notes/chapters/{tok}.html', f'notes/chapters/{tok}.md', f'lessons/{tok}.md')
                    else:
                        candidates = (f'lessons/{tok}.md', f'notes/lessons/{tok}.html')
                    for cand in candidates:
                        before_len = len(out)
                        _try_add_link(
                            cand, '', None, seen, out, limit,
                            skip_completed_practice=True,
                            fallback_label_fn=lambda r, role_arg=role: _inferred_token_label(r, role=role_arg),
                        )
                        if len(out) > before_len:
                            break
        return out

    seen_rels = set()
    explicit_resolved = _resolve_links(explicit_next_links, seen_rels, 3, preserve_labels=True, role='next')
    inline_next_resolved = _resolve_links(next_raw, seen_rels, max(0, 3 - len(explicit_resolved)), preserve_labels=False, role='next')
    next_links = [*explicit_resolved, *inline_next_resolved]
    where_links = _resolve_links(active_where_raw, seen_rels, max(0, 3 - len(next_links)), skip_completed_practice=True, role='where')

    return {
        'where': where_text,
        'next_step': next_text,
        'next_links': next_links,
        'where_links': where_links,
        'quick_links': [*next_links, *where_links],
        'broken_anchors': broken_anchors,
        'missing_links': missing_links,
        'checkpoint_url': relative_url(cp_path, root) if cp_path.is_file() or checkpoint is not None else None,
        'revisit_items': cues['revisit_items'],
        'exam_dates': cues['exam_dates'],
        'unconfirmed_exam_dates': cues['unconfirmed_exam_dates'],
    }


def build_indexes(root, expected_manifest, expected_targets, show_solutions=False, link_base=None, course_home=None,
                  checkpoint=None, prepare_only=False):
    raw_root = Path(root).expanduser()
    root = resolve_record_root(root)
    base_for_links = Path(link_base).expanduser() if link_base is not None else raw_root
    if set(expected_targets) != set(INDEX_PATHS):
        raise ValueError('Provide versions for index.md, index.html and materials-index.md')
    with records.course_lock(root):
        data, actual = registry(root)
        if actual != expected_manifest:
            raise records.StaleVersionError('Material registry changed; re-read before publishing indexes')
        material_rows = []
        chapter_rows = []
        for entry in data['entries']:
            source = plain_path(entry['path'])
            exists = source.is_file()
            label = entry['id'] + ' · ' + LABELS[entry['category']] + ' · ' + source.name
            url = relative_url(source, base_for_links) if exists else None
            availability = '已登记（内容按本次任务核对）' if exists else '缺失，需复核'
            material_rows.append((label, url, availability + '；' + entry['inspection']))
            chapter_detail = entry['id'] if exists else entry['id'] + ' · 缺失，需复核'
            for chapter in entry['chapters']:
                chapter_rows.append((chapter['chapter'] + ' · ' + chapter['locator'], url, chapter_detail))
        material_sections = [('资料分类', material_rows), ('章节索引', sorted(chapter_rows, key=lambda row: (row[0], row[1] or '', row[2])))]
        output_sections = _collect_output_sections(root, show_solutions=show_solutions)
        # Put non-empty learner outputs first so students reach notes/quizzes/reviews immediately,
        # followed by collapsible material indexes and empty placeholders.
        nonempty_outputs = [s for s in output_sections if s[1]]
        empty_outputs = [s for s in output_sections if not s[1]]
        sections = [*nonempty_outputs, *material_sections, *empty_outputs]
        mat_root = Path(data['materials_root'])
        inbox = str(mat_root / 'inbox')
        external_readonly = is_readonly_materials(data, course_home=course_home, record_root=root)
        if external_readonly:
            notice = ('当前目录引用外部只读资料目录（' + str(mat_root) + '）；本试跑/引用目录不引导向原课程投递箱写入新资料。'
                      '题目与作者解析分别保存；完整答案按作答反馈或明确请求展示。'
                      '旧题目路径保留，不把未知是否含答案的旧文件直接加入题目入口。')
        else:
            notice = ('新增资料放入 ' + inbox + '；明确接收新资料或当前任务涉及它时检查并分类，不在后台监控。'
                      '题目与作者解析分别保存；完整答案按作答反馈或明确请求展示。'
                      '旧题目路径保留，不把未知是否含答案的旧文件直接加入题目入口。')
        notice = round_notice(root, notice, checkpoint)
        resume = _extract_resume_summary(root, show_solutions=show_solutions, checkpoint=checkpoint)
        md, html = _render_navigation(data['course_id'], notice, sections, resume=resume)
        source_md = '# 材料分类与章节索引\n\n由 materials.json 派生；实际阅读范围以登记正文为准。\n'
        for label, rows in material_sections:
            source_md += '\n## ' + label + '\n\n' + ''.join(_format_md_row(t, u, d) for t, u, d in rows)
        payload = {'index.md': md, 'index.html': html, 'materials-index.md': source_md}
        # Prepare within the lock. write_bundle acquires it itself, so publish below;
        # include unchanged registry to detect intervening intake changes.
        updates = [{'path': p, 'expected': expected_targets[p], 'content': payload[p]} for p in INDEX_PATHS]
        updates.append({'path': 'materials.json', 'expected': actual,
                        'content': records.read_record(root, 'materials.json')['content']})
    if prepare_only:
        return updates
    result = records.write_bundle(root, 'main', updates)
    digests = {p: records.digest(payload[p].encode('utf-8')) for p in INDEX_PATHS}
    return dict(result, index=str(base_for_links / 'index.html'), inbox=None if external_readonly else inbox, digests=digests)


def build_legacy_indexes(root, course_id, expected_targets, show_solutions=False, link_base=None,
                         checkpoint=None, prepare_only=False):
    raw_root = Path(root).expanduser()
    root = resolve_record_root(root)
    base_for_links = Path(link_base).expanduser() if link_base is not None else raw_root
    records.check_visible_root(root)
    if not records.is_existing_course_root(root):
        raise ValueError('Existing course records are required for legacy navigation')
    if set(expected_targets) != {'index.md', 'index.html'}:
        raise ValueError('Provide versions for index.md and index.html')
    with records.course_lock(root):
        sections = _collect_output_sections(root, show_solutions=show_solutions)
        notice = ('既有课程沿用原只读资料来源（尚未建立资料归档清单 materials.json）。'
                  '题目与作者解析分别保存；完整答案按作答反馈或明确请求展示。')
        notice = round_notice(root, notice, checkpoint)
        resume = _extract_resume_summary(root, show_solutions=show_solutions, checkpoint=checkpoint)
        md, html = _render_navigation(course_id, notice, sections, resume=resume)
        payload = {'index.md': md, 'index.html': html}
        updates = [{'path': p, 'expected': expected_targets[p], 'content': payload[p]} for p in ('index.md', 'index.html')]
    if prepare_only:
        return updates
    result = records.write_bundle(root, 'main', updates)
    digests = {p: records.digest(payload[p].encode('utf-8')) for p in ('index.md', 'index.html')}
    return dict(result, index=str(base_for_links / 'index.html'), inbox=None, digests=digests)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    init = sub.add_parser('init')
    init.add_argument('--root', required=True)
    init.add_argument('--materials-root', required=True)
    init.add_argument('--course-home', help='Visible home for a nested record root')
    init.add_argument('--course', required=True)
    init.add_argument('--source-root', action='append', default=[])
    init.add_argument('--materials-access', choices=('writable', 'read_only'), default=None,
                      help='Persist writable or read_only access mode for materials_root in materials.json')
    set_acc = sub.add_parser('set-access', help='Explicitly migrate materials_access in materials.json')
    set_acc.add_argument('--root', required=True)
    set_acc.add_argument('--access', choices=('writable', 'read_only'), required=True)
    set_acc.add_argument('--expected', required=True)
    scan = sub.add_parser('scan'); scan.add_argument('--root', required=True)
    intake = sub.add_parser('import'); intake.add_argument('--root', required=True)
    intake.add_argument('--item-json', required=True); intake.add_argument('--expected', required=True)
    intake.add_argument('--copy', action='store_true', help='Explicitly preserve the input as a separate copy')
    reg = sub.add_parser('register', help='Index an existing material in-place without writing to materials_root (for read_only external materials)')
    reg.add_argument('--root', required=True)
    reg.add_argument('--item-json', required=True)
    reg.add_argument('--expected', required=True)
    batch = sub.add_parser('import-batch'); batch.add_argument('--root', required=True)
    batch.add_argument('--items-json', required=True); batch.add_argument('--expected', required=True)
    batch.add_argument('--copy', action='store_true', help='Explicitly preserve the inputs as separate copies')
    recovery = sub.add_parser('move-recover'); recovery.add_argument('--root', required=True)
    recovery.add_argument('--decision', choices=('finish', 'abort'), default='finish')
    index = sub.add_parser('index'); index.add_argument('--root', required=True)
    index.add_argument('--expected-manifest', required=True)
    index.add_argument('--expected-targets-json', required=True)
    index.add_argument('--show-solutions', action='store_true')
    args = parser.parse_args()
    try:
        if args.command == 'init':
            result = init_course(args.root, args.materials_root, args.course, args.source_root,
                                 materials_access=args.materials_access, course_home=args.course_home)
        elif args.command == 'set-access':
            result = set_materials_access(args.root, args.access, args.expected)
        elif args.command == 'scan':
            result = scan_course(args.root)
        elif args.command == 'import':
            result = import_material(args.root, load_json_arg(args.item_json),
                                     args.expected, mode='copy' if args.copy else 'move')
        elif args.command == 'register':
            result = register_readonly_material(args.root, load_json_arg(args.item_json), args.expected)
        elif args.command == 'import-batch':
            result = import_materials_batch(args.root, load_json_arg(args.items_json),
                                            args.expected, mode='copy' if args.copy else 'move')
        elif args.command == 'move-recover':
            result = recover_moves(args.root, args.decision)
        else:
            result = build_indexes(args.root, args.expected_manifest,
                                   load_json_arg(args.expected_targets_json), args.show_solutions)
        print(json.dumps(result, ensure_ascii=False))
    except BatchImportError as exc:
        if exc.report:
            print(json.dumps(exc.report, ensure_ascii=False))
        parser.exit(2, str(exc) + '\n')
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, str(exc) + '\n')


if __name__ == '__main__':
    main()
