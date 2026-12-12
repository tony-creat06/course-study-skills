#!/usr/bin/env python3
"""Inventory, archive and navigate a material-backed course. No semantic classification."""
import argparse
import base64
import copy
from datetime import date
import hashlib
from html import escape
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
                if beneath(base, root):
                    dirs[:] = []
                    continue
                for name in list(dirs):
                    if name.startswith('.') or (base / name).is_symlink() or beneath(base / name, root):
                        dirs.remove(name)
                        if (base / name).is_symlink():
                            warnings.append({'path': str(base / name), 'reason': 'symlink skipped'})
                for name in sorted(names):
                    if name.startswith('.') or name in {'课程入口.html', 'AGENTS.md', 'PROJECT.md'}:
                        continue
                    path = base / name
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
    if beneath(source, root):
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
        if not target.exists() and (planned_targets is None or str(target) not in planned_targets):
            target = destination_for(target_base, source, item['sha256'], planned_targets=planned_targets)
    else:
        target = destination_for(target_base, source, item['sha256'], planned_targets=planned_targets)
    if not beneath(target, target_base):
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
        if beneath(source, root):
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
                    _, path = records.target_path(root, str(path.relative_to(root)))
                    title = '查看分析简报' if directory == 'exam' else str(path.relative_to(base))
                    paths.append((title, relative_url(path, root), ''))
        sections.append((label, paths))
    return sections


def _format_md_row(text, url, detail):
    mdtext = text.replace('\\', '\\\\').replace('[', '\\[').replace(']', '\\]').replace('\n', ' ')
    suffix = (' — ' + detail.replace('\n', ' ')) if detail else ''
    if url:
        return '- [' + mdtext + '](' + url + ')' + suffix + '\n'
    return '- ' + mdtext + suffix + '\n'


def _clean_resume_line(line):
    cleaned = re.sub(r'^(?:[-*+]|\d+[.)])\s+', '', line.strip())
    cleaned = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', cleaned)
    cleaned = cleaned.replace('**', '').replace('`', '').strip()
    return re.sub(r'\s+', ' ', cleaned)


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
            if group not in newest or day > newest[group][0]:
                newest[group] = (day, index)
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


_FORMAL_EXAM_FIELD_RE = re.compile(
    r'^(?:[-*+]|\d+[.)])?\s*(?:\*\*)?'
    r'(?:'
    r'(?:第\s*(?:[1-9]|[一二三四五六七八九])\s*[次场卷]?\s*)?'
    r'(?:(?:期中|期末|补考|大考|课程|正式)(?:考试|考核|大考|卷)?|(?:考试|考核|测验|试卷))'
    r'(?:\s*(?:第\s*)?(?:#?[1-9]|[一二三四五六七八九]|[ABab](?![A-Za-z]))\s*[次场卷]?)?'
    r'(?:时间|日期)?'
    r'|(?:midterm|final|resit|retake|course)\s*(?:exam|paper|test)?(?:\s*#?(?:[1-9]|[ABab]\b))?(?:\s*(?:date|time|schedule))?'
    r'|(?:exam|quiz)(?:\s*#?(?:[1-9]|[ABab]\b))?(?:\s*(?:date|time|schedule))?'
    r')'
    r'(?:\*\*)?\s*[：:]\s*(.+)$',
    re.IGNORECASE,
)

_TENTATIVE_ONLY_RE = re.compile(
    r'(?:待定|暂定|待确认|待通知|未定|可能|预计|拟定|拟改|拟调整|大约|左右|'
    r'tentative(?:ly)?|\btbd\b|unconfirmed|estimated|approx|possible|maybe)',
    re.IGNORECASE,
)

_UNCERTAIN_OR_CANCELLED_DATE_RE = re.compile(
    r'(?:待定|暂定|待确认|待通知|未定|可能|预计|拟定|拟改|拟调整|大约|左右|已取消|取消|作废|已改期|改期|推迟|延期|'
    r'tentative(?:ly)?|\btbd\b|unconfirmed|estimated|approx|possible|maybe|cancel(?:l)?ed|postponed|rescheduled)',
    re.IGNORECASE,
)

_CANCELLED_OR_RESCHEDULED_RE = re.compile(
    r'(?:已取消|取消|作废|已改期|改期|推迟|延期|时间待定|日期待定|暂未确定|'
    r'cancel(?:l)?ed|postponed|rescheduled|date\s+tbd|\btbd\b)',
    re.IGNORECASE,
)

_DATE_TOKEN_PAT = r'(?:20\d{2}-\d{2}-\d{2}|20\d{2}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*[日号]|\d{1,2}\s*月\s*\d{1,2}\s*[日号])'

_NEGATED_DATE_PHRASE_RE = re.compile(
    r'(?:(?:不会再|不会|不再|并未|并没有|并未被|未曾|尚未|未被|未|没有|没|不|无|并非|绝不|确定不|确认不)\s*'
    r'(?:被)?(?:改期至|改期到|改期为|改至|改到|改为|调整至|调整到|调整为|推迟至|推迟到|延期至|延期到|顺延至|顺延到|变更至|变更为|提前至|提前到|定在|定于|在|于|为|是)\s*'
    + _DATE_TOKEN_PAT
    + r'|(?:不是|并非|非|不再是|不在|不于)\s*' + _DATE_TOKEN_PAT
    + r'|(?:will\s+not|won\'t|is\s+not|isn\'t|are\s+not|aren\'t|not|never|no\s+longer)\s+'
    r'(?:be\s+)?(?:(?:rescheduled|moved|changed|postponed|shifted|held|scheduled)\s+(?:to|on|for)\s+|on\s+|at\s+)?'
    + _DATE_TOKEN_PAT + r')',
    re.IGNORECASE,
)

_NEGATED_STATUS_PHRASE_RE = re.compile(
    r'(?:(?:不会再|不会|不再|并未|并没有|并未被|未曾|尚未|未被|未|没有|没|不|无|并非|绝不|确定不|确认不)\s*'
    r'(?:被)?(?:已取消|取消|作废|已改期|改期|推迟|延期|顺延|调整|变动|变更)'
    r'|(?:will\s+not|won\'t|is\s+not|isn\'t|are\s+not|aren\'t|not|never|no\s+longer)\s+'
    r'(?:be\s+)?(?:cancel(?:l)?ed|postponed|rescheduled|delayed|moved|changed))',
    re.IGNORECASE,
)

_ALTERNATIVE_DATES_RE = re.compile(r'(?:或|或者|还是|二选一|\bor\b|\bvs\.?\b)', re.IGNORECASE)
_BACKUP_DATE_PHRASE_RE = re.compile(
    r'(?:(?:备选|备用|后备|候选|替补|兜底)(?:日期|时间)?\s*(?:为|是|[：:])?\s*' + _DATE_TOKEN_PAT
    + r'|' + _DATE_TOKEN_PAT + r'\s*[（(]\s*(?:备选|备用|候选|backup|alternate|fallback)\s*[）)]'
    + r'|(?:backup|alternate|fallback)(?:\s+date)?\s*[:：]?\s*' + _DATE_TOKEN_PAT + r')',
    re.IGNORECASE,
)
_UNRESOLVED_NEGATION_NEAR_DATE_RE = re.compile(
    r'(?:(?:不是|并非|不会|不再|并未|没有|未|绝不|确定不|确认不|\bnot\b|\bnever\b|\bno\b)[^，,。;；\n]{0,12}'
    + _DATE_TOKEN_PAT + r')',
    re.IGNORECASE,
)

_RESCHEDULE_TARGET_RE = re.compile(
    r'(?:(?:已确认|确认|正式|现已|现|已经|已)?\s*'
    r'(?:改期至|改期到|改期为|改至|改到|改为|调整至|调整到|调整为|推迟至|推迟到|延期至|延期到|顺延至|顺延到|变更至|变更为|提前至|提前到)'
    r'|(?:新日期|新时间)\s*[：:为是]?'
    r'|(?:rescheduled|moved|changed|postponed|shifted)(?:\s+from\s+[^\n,;]+?)?\s+to\b'
    r'|new\s+date\s*[:：]?)',
    re.IGNORECASE,
)

_NON_EXAM_DEADLINE_RE = re.compile(
    r'(?:作业|习题集|实验报告|课程论文|论文提交|项目提交|大作业|课程设计|汇报|答辩|报名|选课|退课|签到|'
    r'homework|assignment|problem\s+set|lab\s+report|coursework|project|essay|presentation|registration|drop\s+deadline)',
    re.IGNORECASE,
)

_NON_EXAM_EVENT_RE = re.compile(
    r'(?:答疑|复习课|串讲|讲评|讲解|讲座|讨论|课节|辅导|说明会|动员会|'
    r'office\s+hours?|review\s+session|prep\s+session|help\s+session|q&a|lecture|seminar|tutorial)',
    re.IGNORECASE,
)

_ADJACENT_NON_EXAM_EVENT_RE = re.compile(
    r'(?:(?:期中|期末|补考|大考|考前|考试|考核)(?:考试|考核)?'
    r'(?:\s*#?(?:[1-9]|[一二三四五六七八九]|[ABab](?![A-Za-z]))\s*[次场卷]?)?\s*'
    r'(?:答疑|复习(?:课|会|安排)?|串讲|辅导|讲评|讲解|讲座|讨论(?:课)?|说明会|动员会|报名|查分|出分|成绩(?:公布|发布)|作业|练习|模拟(?:练|题))'
    r'|(?:midterm|final|resit|course)?\s*(?:exam)?(?:\s*#?(?:[1-9]|[ABab]\b))?\s*'
    r'(?:q&a|qa|review\s+session|prep\s+session|office\s+hours?|help\s+session|exam\s+(?:review|prep|tutorial|seminar|lecture|registration|signup|grades?|results?)))',
    re.IGNORECASE,
)

_ADJACENT_VALUE_EVENT_RE = re.compile(
    r'^(?:答疑|复习(?:课|会)?|串讲|辅导|讲评|讲座|报名|查分|出分|'
    r'q&a|qa|review\s+session|prep\s+session|office\s+hours?|tutorial|registration)',
    re.IGNORECASE,
)

_EXAM_SUBJECT_RE = re.compile(
    r'(?:期中|期末|补考|大考|考试|考核|midterm|final\s+exam|resit|retake|exam)',
    re.IGNORECASE,
)

_CONDITIONAL_PROSE_RE = re.compile(r'(?:如果|假如|万一|若是|若|\bif\b)', re.IGNORECASE)

_EXTRACT_DATE_RE = re.compile(
    r'(?:\b(20\d{2})-(\d{2})-(\d{2})\b|(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*[日号])'
)

_MONTH_DAY_ZH_RE = re.compile(r'(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]')
_ZH_NUM_MAP = {'一': '1', '二': '2', '三': '3', '四': '4', '五': '5', '六': '6', '七': '7', '八': '8', '九': '9'}


def _norm_exam_num(token):
    if not token:
        return ''
    t = token.strip().lstrip('#').lower()
    return _ZH_NUM_MAP.get(t, t)


def _extract_valid_dates(text):
    found = []
    for m in _EXTRACT_DATE_RE.finditer(text):
        y, mo, d = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(4), m.group(5), m.group(6))
        try:
            dt = date(int(y), int(mo), int(d))
        except ValueError:
            continue
        found.append((m.start(), m.end(), dt.isoformat(), dt))
    return found


def _parse_confirmed_reschedule(text):
    """Return (old_isos, (start, end, new_iso, new_dt)) for a confirmed reschedule line, else None."""
    if _CONDITIONAL_PROSE_RE.search(text):
        return None
    matches = list(_RESCHEDULE_TARGET_RE.finditer(text))
    if not matches:
        return None
    m = matches[-1]
    sep_idx = max(text.rfind(ch, 0, m.start()) for ch in (',', '，', ';', '；', '。'))
    target_clause = text[sep_idx + 1:]
    if _TENTATIVE_ONLY_RE.search(target_clause):
        return None
    before = text[:m.end()]
    after = text[m.end():]
    if re.search(r'(?:已取消|取消|作废|cancel(?:l)?ed)', after, re.IGNORECASE):
        return None
    old_dates = _extract_valid_dates(before)
    new_dates = _extract_valid_dates(after)
    if new_dates:
        return [d[2] for d in old_dates], new_dates[0]
    if old_dates:
        md = _MONTH_DAY_ZH_RE.search(after)
        if md:
            anchor = old_dates[-1][3]
            mo, day = int(md.group(1)), int(md.group(2))
            yr = anchor.year + (1 if mo < anchor.month and (anchor.month - mo) >= 6 else 0)
            try:
                dt = date(yr, mo, day)
                return [d[2] for d in old_dates], (m.end() + md.start(), m.end() + md.end(), dt.isoformat(), dt)
            except ValueError:
                return None
    return None


def _detect_exam_kind(text):
    low = text.lower()
    num = r'(?:#?[1-9]|[一二三四五六七八九]|[ab](?![a-z]))'
    m = re.search(
        r'第\s*([1-9]|[一二三四五六七八九])\s*[次场卷]?\s*期中'
        r'|期中(?:考试|考核|大考|日期|时间|卷)?\s*(?:第\s*)?(' + num + r')(?:\s*[次场卷])?'
        r'|\bmidterm(?:\s*(?:exam|paper|test))?\s*(' + num + r')\b',
        low,
    )
    if m:
        return 'midterm:' + _norm_exam_num(m.group(1) or m.group(2) or m.group(3))
    if '期中' in text or re.search(r'\bmidterm\b', low):
        return 'midterm'
    m = re.search(
        r'第\s*([1-9]|[一二三四五六七八九])\s*[次场卷]?\s*期末'
        r'|期末(?:考试|考核|大考|日期|时间|卷)?\s*(?:第\s*)?(' + num + r')(?:\s*[次场卷])?'
        r'|\bfinal(?:\s*(?:exam|paper|test))?\s*(' + num + r')\b',
        low,
    )
    if m:
        return 'final:' + _norm_exam_num(m.group(1) or m.group(2) or m.group(3))
    if '期末' in text or re.search(r'\bfinal\b', low):
        return 'final'
    m = re.search(
        r'补考\s*(?:第\s*)?(' + num + r')'
        r'|\b(?:resit|retake|makeup)(?:\s*exam)?\s*(' + num + r')\b',
        low,
    )
    if m:
        return 'resit:' + _norm_exam_num(m.group(1) or m.group(2))
    if '补考' in text or re.search(r'\b(?:resit|retake|makeup)\b', low):
        return 'resit'
    m = re.search(
        r'第\s*([1-9]|[一二三四五六七八九])\s*[次场卷]?\s*(?:考试|考核|试卷)'
        r'|(?:考试|考核|试卷)\s*(?:第\s*)?(' + num + r')(?:\s*[次场卷])?'
        r'|\bexam\s*(' + num + r')\b',
        low,
    )
    if m:
        return 'exam:' + _norm_exam_num(m.group(1) or m.group(2) or m.group(3))
    m = re.search(
        r'第\s*([1-9]|[一二三四五六七八九])\s*[次场]?\s*测验'
        r'|测验\s*(?:第\s*)?(' + num + r')'
        r'|\bquiz\s*(' + num + r')\b',
        low,
    )
    if m:
        return 'quiz:' + _norm_exam_num(m.group(1) or m.group(2) or m.group(3))
    return None


def _drop_exam_entries_by_dates(entries, dates_to_drop):
    if not dates_to_drop:
        return set()
    dropped = {k for k, v in entries.items() if v['date'] in dates_to_drop}
    for k in dropped:
        entries.pop(k, None)
    return dropped


def _drop_exam_entries_by_kind(entries, kind):
    if not kind:
        return set()
    if kind == 'all':
        dropped = set(entries)
        entries.clear()
        return dropped
    if kind == 'generic':
        to_drop = [k for k in entries if isinstance(k, tuple) and k[0] == 'generic']
        for k in to_drop:
            entries.pop(k, None)
        return set(to_drop)
    to_drop = []
    for k in entries:
        base = k[0] if isinstance(k, tuple) else k
        if ':' in kind:
            if base == kind:
                to_drop.append(k)
        elif base == kind or (isinstance(base, str) and base.startswith(kind + ':')):
            to_drop.append(k)
    for k in to_drop:
        entries.pop(k, None)
    return set(to_drop)


def _drop_exam_entries_scoped(entries, kind, dates_to_drop):
    """Drop only entries matching an explicit exam kind; fall back to date-wide drop only when untyped."""
    if kind:
        dropped = _drop_exam_entries_by_kind(entries, kind)
        for iso in dates_to_drop or ():
            if ('generic', iso) in entries:
                entries.pop(('generic', iso), None)
                dropped.add(('generic', iso))
        return dropped
    return _drop_exam_entries_by_dates(entries, dates_to_drop)


def _set_exam_entry(entries, key, iso, dt, src_name, context, today):
    if isinstance(key, tuple) and key[0] == 'generic':
        # Do not duplicate a date already owned by an explicit typed exam entry.
        if any(v['date'] == iso and not (isinstance(k, tuple) and k[0] == 'generic') for k, v in entries.items()):
            return
    else:
        entries.pop(('generic', iso), None)
    entries[key] = {
        'date': iso,
        'days_remaining': (dt - today).days,
        'source': src_name,
        'confirmed': True,
        'context': context,
    }


_EMPTY_REVISIT_RE = re.compile(
    r'^(?:无|暂无|暂时无|目前无|没有|none|n/?a)(?:[（(][^）)]*[）)])?[。.!！]*$',
    re.IGNORECASE,
)


def _scan_revisit_items(text, revisit_items, revisit_entries):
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
                    if trigger and trigger not in pending[-1]:
                        pending[-1] = pending[-1].rstrip('：:') + '（' + trigger + '）'
                continue
        if candidate:
            parent_indent = None
            if _is_completed_revisit_item(candidate):
                completed_indent = indent
                continue
            cleaned = _clean_resume_line(_strip_unchecked_box(candidate))
            if cleaned and not _EMPTY_REVISIT_RE.match(cleaned):
                parent_indent = indent
                pending.append(_strip_inline_math_for_summary(cleaned))
    for item in pending:
        if len(revisit_items) >= 6:
            break
        if item and item not in revisit_items:
            revisit_items.append(item)
            revisit_entries.append({'text': item, 'status': 'pending'})


def extract_study_cues(root, checkpoint=None):
    """Best-effort read-only extraction of pending revisit items and confirmed YYYY-MM-DD exam dates."""
    revisit_items = []
    revisit_entries = []
    exam_dates = []
    unconfirmed_exam_dates = []
    today = date.today()
    cp_path = root / 'current.md'
    cp_text = checkpoint
    if cp_text is None and not cp_path.is_symlink() and cp_path.is_file():
        try:
            cp_text = cp_path.read_text(encoding='utf-8')
        except (OSError, UnicodeError):
            cp_text = ''
    cp_text = active_checkpoint(cp_text)
    _scan_revisit_items(cp_text, revisit_items, revisit_entries)
    plan_md = root / 'study-plan.md'
    if len(revisit_items) < 6 and not plan_md.is_symlink() and plan_md.is_file():
        try:
            _scan_revisit_items(active_checkpoint(plan_md.read_text(encoding='utf-8')), revisit_items, revisit_entries)
        except (OSError, UnicodeError):
            pass
    exam_section_heading = re.compile(
        r'^(#{1,4})\s*(?:考试日期|考试时间|考核日期|Exam\s+Dates?)\b',
        re.IGNORECASE,
    )
    any_heading = re.compile(r'^(#{1,6})\s+\S')
    example_or_past = re.compile(
        r'(?:例如|示例|样例|范例|举例|真题|历年|往年|往届|past\s+paper|example|e\.g\.)',
        re.IGNORECASE,
    )
    # Chronological merge: course.md is the baseline archive, current.md applies latest
    # updates on top; within each file, later lines supersede earlier lines for the same exam.
    sources = []
    course_md = root / 'course.md'
    if not course_md.is_symlink() and course_md.is_file():
        try:
            sources.append(('course.md', course_md.read_text(encoding='utf-8')))
        except (OSError, UnicodeError):
            pass
    sources.append(('current.md', cp_text or ''))
    entries = {}
    unconfirmed_entries = {}

    def _drop_unconfirmed_for(kind_arg, dates_arg=None):
        _drop_exam_entries_scoped(unconfirmed_entries, kind_arg, dates_arg or set())

    def _add_unconfirmed(kind_arg, iso_arg, dt_arg, src_arg, ctx_arg, status_label='unconfirmed'):
        key = (kind_arg or 'generic', iso_arg)
        unconfirmed_entries[key] = {
            'date': iso_arg,
            'days_remaining': (dt_arg - today).days,
            'source': src_arg,
            'confirmed': False,
            'status': status_label,
            'context': ctx_arg,
        }
    for src_name, text in sources:
        in_exam_section = False
        exam_sec_level = 0
        fence_char, fence_len = None, 0
        for raw_line in text.splitlines():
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
                lvl = len(hm.group(1))
                if exam_section_heading.match(line):
                    in_exam_section, exam_sec_level = True, lvl
                elif in_exam_section and lvl <= exam_sec_level:
                    in_exam_section = False
                continue
            no_inline_code = re.sub(r'`[^`]+`', '', line)
            if re.match(r'^(?:[-*+]|\d+[.)])\s+\[[xX]\]', line):
                stripped_box = re.sub(r'^(?:[-*+]|\d+[.)])\s+\[[xX]\]\s*', '', no_inline_code)
                box_field = _FORMAL_EXAM_FIELD_RE.match(stripped_box)
                if (box_field or (in_exam_section and not _NON_EXAM_DEADLINE_RE.search(stripped_box)
                                  and not _ADJACENT_NON_EXAM_EVENT_RE.search(stripped_box))):
                    box_kind = _detect_exam_kind(stripped_box)
                    _drop_exam_entries_scoped(entries, box_kind, {d[2] for d in _extract_valid_dates(stripped_box)})
                continue
            strike_segments = re.findall(r'~~(.*?)~~', no_inline_code)
            no_strike = re.sub(r'~~.*?~~', '', no_inline_code)
            if example_or_past.search(no_inline_code):
                continue
            field_match = _FORMAL_EXAM_FIELD_RE.match(no_strike)
            # Ignore adjacent non-exam activities (e.g. "期末考试答疑改期", "Final exam review session").
            if not field_match and _ADJACENT_NON_EXAM_EVENT_RE.search(no_strike):
                continue
            if field_match and _ADJACENT_VALUE_EVENT_RE.match(field_match.group(1).strip()):
                continue
            kind = _detect_exam_kind(no_inline_code)
            had_negated_date = bool(_NEGATED_DATE_PHRASE_RE.search(no_strike))
            stripped_neg_dates = _NEGATED_DATE_PHRASE_RE.sub('', no_strike)
            status_text = _NEGATED_STATUS_PHRASE_RE.sub('', stripped_neg_dates)
            if strike_segments and (field_match or in_exam_section or _EXAM_SUBJECT_RE.search(no_inline_code)):
                struck_dates = {d[2] for seg in strike_segments for d in _extract_valid_dates(seg)}
                _drop_exam_entries_scoped(entries, kind, struck_dates)
                _drop_unconfirmed_for(kind, struck_dates)
                if not _extract_valid_dates(no_strike) and kind:
                    _drop_exam_entries_by_kind(entries, kind)
                    _drop_exam_entries_by_kind(unconfirmed_entries, kind)
            # 1) Confirmed same-line reschedule (e.g. "原 2029-02-20，已确认改至 2029-03-01").
            resched = _parse_confirmed_reschedule(status_text)
            if resched is not None:
                old_isos, (_, _, new_iso, new_dt) = resched
                matches_existing = any(v['date'] in old_isos for v in entries.values())
                is_exam_resched = (
                    (bool(field_match) or in_exam_section or bool(_EXAM_SUBJECT_RE.search(status_text)) or matches_existing)
                    and (kind is not None or bool(field_match) or not _NON_EXAM_DEADLINE_RE.search(status_text))
                )
                if is_exam_resched:
                    dropped_keys = _drop_exam_entries_scoped(entries, kind, set(old_isos))
                    _drop_unconfirmed_for(kind, set(old_isos))
                    if kind:
                        target_key = kind
                    elif len(dropped_keys) == 1 and isinstance(next(iter(dropped_keys)), str):
                        target_key = next(iter(dropped_keys))
                    else:
                        target_key = ('generic', new_iso)
                    _set_exam_entry(entries, target_key, new_iso, new_dt, src_name, _clean_resume_line(no_strike)[:100], today)
                    continue
            # 2) Cancellation / unconfirmed reschedule / TBD supersedes earlier entries for that exam/date.
            line_dates = {d[2] for d in _extract_valid_dates(status_text)}
            is_formal_status = bool(field_match or in_exam_section) and bool(_UNCERTAIN_OR_CANCELLED_DATE_RE.search(status_text))
            is_explicit_cancel = (
                (bool(_EXAM_SUBJECT_RE.search(status_text)) or (bool(line_dates) and not _NON_EXAM_EVENT_RE.search(status_text)))
                and bool(_CANCELLED_OR_RESCHEDULED_RE.search(status_text))
                and not _CONDITIONAL_PROSE_RE.search(status_text)
                and (kind is not None or not _NON_EXAM_DEADLINE_RE.search(status_text))
            )
            if is_formal_status or is_explicit_cancel:
                is_hard_cancel = bool(re.search(r'(?:已取消|取消|作废|cancel(?:l)?ed)', status_text, re.IGNORECASE))
                if kind:
                    _drop_exam_entries_scoped(entries, kind, line_dates)
                    _drop_unconfirmed_for(kind, line_dates)
                elif re.search(r'(?:本课程|课程|全部|所有)\s*(?:考试|考核)|(?:all|course)\s+exams?', status_text, re.IGNORECASE):
                    _drop_exam_entries_by_kind(entries, 'all')
                    _drop_exam_entries_by_kind(unconfirmed_entries, 'all')
                elif line_dates:
                    _drop_exam_entries_by_dates(entries, line_dates)
                    _drop_exam_entries_by_dates(unconfirmed_entries, line_dates)
                elif (re.search(r'(?:考试|考核|exam)', status_text, re.IGNORECASE) and is_hard_cancel):
                    _drop_exam_entries_by_kind(entries, 'generic')
                    _drop_exam_entries_by_kind(unconfirmed_entries, 'generic')
                if not is_hard_cancel and (field_match or in_exam_section) and _TENTATIVE_ONLY_RE.search(status_text):
                    ctx_u = _clean_resume_line(no_strike)[:100]
                    for _, _, iso_u, dt_u in _extract_valid_dates(status_text):
                        _add_unconfirmed(kind, iso_u, dt_u, src_name, ctx_u, status_label='unconfirmed')
                continue
            if _UNCERTAIN_OR_CANCELLED_DATE_RE.search(status_text):
                continue
            if not field_match and not in_exam_section:
                continue
            if not field_match and (_NON_EXAM_DEADLINE_RE.search(no_strike) or _NON_EXAM_EVENT_RE.search(no_strike)):
                continue
            status_field_match = _FORMAL_EXAM_FIELD_RE.match(status_text)
            scan_target = status_field_match.group(1) if status_field_match else status_text
            context = _clean_resume_line(no_strike)[:100]
            # Extract explicit backup/alternate dates ("备选 2027-03-01") separately from primary confirmed dates.
            backup_matches = list(_BACKUP_DATE_PHRASE_RE.finditer(scan_target))
            backup_dates = []
            if backup_matches:
                for bm in backup_matches:
                    for _, _, b_iso, b_dt in _extract_valid_dates(bm.group(0)):
                        backup_dates.append((b_iso, b_dt))
                scan_target = _BACKUP_DATE_PHRASE_RE.sub('', scan_target)
            found_dates = _extract_valid_dates(scan_target)
            # Ambiguous free text (alternative dates or unresolved negation adjacent to a date) stays unconfirmed.
            is_ambiguous = (
                (len(found_dates) >= 2 and bool(_ALTERNATIVE_DATES_RE.search(scan_target)))
                or (len(found_dates) >= 2 and had_negated_date)
                or bool(_UNRESOLVED_NEGATION_NEAR_DATE_RE.search(scan_target))
            )
            if is_ambiguous:
                if kind:
                    _drop_exam_entries_by_kind(entries, kind)
                    _drop_exam_entries_by_kind(unconfirmed_entries, kind)
                for _, _, iso, dt in found_dates:
                    _add_unconfirmed(kind, iso, dt, src_name, context, status_label='unconfirmed')
                for b_iso, b_dt in backup_dates:
                    _add_unconfirmed(kind, b_iso, b_dt, src_name, context, status_label='backup')
                continue
            if found_dates:
                _drop_exam_entries_by_kind(unconfirmed_entries, kind or 'generic')
            for _, _, iso, dt in found_dates:
                if kind and len(found_dates) == 1:
                    target_key = kind
                elif kind:
                    target_key = (kind, iso)
                else:
                    target_key = ('generic', iso)
                _set_exam_entry(entries, target_key, iso, dt, src_name, context, today)
            for b_iso, b_dt in backup_dates:
                _add_unconfirmed(kind, b_iso, b_dt, src_name, context, status_label='backup')
    exam_dates = sorted(entries.values(), key=lambda item: (item['date'], item['context']))
    confirmed_kind_dates = {
        ((k[0] if isinstance(k, tuple) else k), v['date'])
        for k, v in entries.items()
    }
    confirmed_iso_set = {e['date'] for e in exam_dates}
    unconfirmed_exam_dates = sorted(
        [
            u for (uk, uiso), u in unconfirmed_entries.items()
            if (uk, uiso) not in confirmed_kind_dates and not (uk == 'generic' and uiso in confirmed_iso_set)
        ],
        key=lambda item: (item['date'], item['context']),
    )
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
    if (not where_text and not next_text and not cues['revisit_items']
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
    html_id_cache = {}

    def _try_add_link(rel, frag, label_override, seen, out, limit, skip_completed_practice=False, fallback_label_fn=None):
        key = rel + ('#' + frag if frag else '')
        if key in seen or rel in seen or len(out) >= limit:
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
            if frag and target.suffix.lower() in {'.html', '.htm'}:
                cache_key = str(target)
                if cache_key not in html_id_cache:
                    html_id_cache[cache_key] = _html_ids(target)
                if unquote(frag) not in html_id_cache[cache_key]:
                    broken_anchors.append({
                        'path': rel,
                        'fragment': frag,
                        'label': _clean_resume_line(label_override) if label_override else '',
                        'href': rel + '#' + frag,
                    })
                    effective_frag = ''
                    effective_label = _resume_fallback_label(rel)
            seen.add(key)
            seen.add(rel)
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
        'checkpoint_url': relative_url(cp_path, root) if cp_path.is_file() or checkpoint is not None else None,
        'revisit_items': cues['revisit_items'],
        'exam_dates': cues['exam_dates'],
        'unconfirmed_exam_dates': cues['unconfirmed_exam_dates'],
    }


def _render_navigation(course_id, notice, sections, resume=None):
    md = '# ' + course_id + ' · 课程文件导航\n\n' + notice + '\n'
    resume_html = ''
    if resume:
        md += '\n## 续学断点\n\n'
        rows_html = []
        if resume.get('where'):
            md += '- **上次停在哪**：' + resume['where'] + '\n'
            rows_html.append(
                '<div class="resume-row"><span class="resume-k">上次停在哪</span>'
                '<span class="resume-v">' + escape(resume['where']) + '</span></div>'
            )
        if resume.get('next_step'):
            md += '- **今天先做什么**：' + resume['next_step'] + '\n'
            rows_html.append(
                '<div class="resume-row"><span class="resume-k">今天先做什么</span>'
                '<span class="resume-v">' + escape(resume['next_step']) + '</span></div>'
            )
        upcoming_exams = [e for e in (resume.get('exam_dates') or []) if e['days_remaining'] >= 0]
        if upcoming_exams:
            nearest = upcoming_exams[0]
            today_iso = date.today().isoformat()
            fallback_cd = '（今天）' if nearest['days_remaining'] == 0 else f"（还有 {nearest['days_remaining']} 天）"
            md_cd = nearest['date'] + (f'（截至 {today_iso}：今天）' if nearest['days_remaining'] == 0 else f"（截至 {today_iso} 还有 {nearest['days_remaining']} 天）")
            md += '- **临近考试**：' + md_cd + '\n'
            rows_html.append(
                '<div class="resume-row"><span class="resume-k">临近考试</span>'
                '<span class="resume-v" data-exam-date="' + escape(nearest['date'], quote=True) + '" data-generated-date="' + escape(today_iso, quote=True) + '">'
                + escape(nearest['date']) + '<span class="exam-countdown" data-exam-countdown>' + escape(fallback_cd) + '</span></span></div>'
            )
        unconfirmed_exams = resume.get('unconfirmed_exam_dates') or []
        if unconfirmed_exams:
            parts = []
            for item in unconfirmed_exams[:4]:
                tag = '备选' if item.get('status') == 'backup' else '待确认'
                parts.append(item['date'] + '（' + tag + '）')
            unconf_str = ' / '.join(parts) + '（未计入正式倒计时，确认后更新）'
            md += '- **待确认考试日期**：' + unconf_str + '\n'
            rows_html.append(
                '<div class="resume-row"><span class="resume-k">待确认日期</span>'
                '<span class="resume-v" data-unconfirmed-exam-dates>' + escape(unconf_str) + '</span></div>'
            )
        if resume.get('broken_anchors'):
            broken_list = '、'.join(ba['href'] for ba in resume['broken_anchors'])
            warn_str = broken_list + '（目标锚点不存在，已回退至页面首页，请修正 current.md）'
            md += '- **续学锚点待修正**：' + warn_str + '\n'
            rows_html.append(
                '<div class="resume-row"><span class="resume-k">锚点待修正</span>'
                '<span class="resume-v" data-broken-resume-anchors>' + escape(warn_str) + '</span></div>'
            )
        if resume.get('revisit_items'):
            revisit_str = '；'.join(resume['revisit_items'][:3])
            md += '- **待回访**：' + revisit_str + '\n'
            rows_html.append(
                '<div class="resume-row"><span class="resume-k">待回访</span>'
                '<span class="resume-v">' + escape(revisit_str) + '</span></div>'
            )
        link_pills = []
        md_links = []
        next_links = resume.get('next_links') or []
        where_links = resume.get('where_links') or []
        cp_url = resume.get('checkpoint_url')
        ordered_primary = next_links if next_links else where_links
        ordered_secondary = where_links if next_links else []
        if ordered_primary:
            for idx, (label, url) in enumerate(ordered_primary):
                cls = 'resume-cta' if idx == 0 else 'resume-link'
                link_pills.append('<a class="' + cls + '" href="' + escape(url, quote=True) + '">' + escape(label) + '</a>')
                md_links.append('[' + label + '](' + url + ')')
            for label, url in ordered_secondary:
                link_pills.append('<a class="resume-link" href="' + escape(url, quote=True) + '">' + escape(label) + '</a>')
                md_links.append('[' + label + '](' + url + ')')
            if cp_url:
                link_pills.append('<a class="resume-link" href="' + escape(cp_url, quote=True) + '">完整断点 current.md</a>')
                md_links.append('[完整断点 current.md](' + cp_url + ')')
        else:
            if cp_url:
                link_pills.append('<a class="resume-cta" href="' + escape(cp_url, quote=True) + '">查看完整断点 current.md</a>')
                md_links.append('[查看完整断点 current.md](' + cp_url + ')')
        if md_links:
            md += '- **直达入口**：' + ' · '.join(md_links) + '\n'
        resume_html = (
            '<section class="resume-card" aria-label="续学断点">'
            '<div class="resume-head"><span class="resume-badge">续学断点</span></div>'
            '<div class="resume-rows">' + ''.join(rows_html) + '</div>'
            + ('<div class="resume-actions">' + ''.join(link_pills) + '</div>' if link_pills else '') +
            '</section>'
        )
    counts = {label: len(rows) for label, rows in sections}
    stat_pairs = [
        ('资料', counts.get('资料分类', 0)),
        ('笔记', counts.get('课后与章节笔记', 0)),
        ('交互测验', counts.get('备考交互测验与闪卡', 0)),
        ('练习题', counts.get('练习题', 0)),
        ('题解集', counts.get('已展示的题解集', 0)),
    ]
    stats_html = ''.join(
        '<div class="stat-pill"><span class="stat-val">' + str(val) + '</span><span class="stat-lbl">' + lbl + '</span></div>'
        for lbl, val in stat_pairs if val or lbl in ('资料', '笔记', '交互测验')
    )
    section_blocks = []
    collapsible_labels = {'资料分类', '章节索引'}
    for label, rows in sections:
        md += '\n## ' + label + '\n\n'
        use_details = (not rows) or (label in collapsible_labels)
        if not rows:
            empty = ('作者解析单独保存在 questions/solutions/；按作答反馈或明确请求打开，当前总览不展开。'
                     if label == '作者答案解析' else '尚未生成或登记。')
            md += empty + '\n'
            block = (
                '<details class="nav-card nav-empty"><summary><span>' + escape(label) + '</span>'
                '<span class="sec-count">0</span></summary><p class="empty-note">' + escape(empty) + '</p></details>'
            )
        else:
            list_html = '<ul class="file-list">'
            for text, url, detail in rows:
                md += _format_md_row(text, url, detail)
                if url:
                    list_html += '<li><a href="' + escape(url, quote=True) + '">' + escape(text) + '</a>'
                else:
                    list_html += '<li><span>' + escape(text) + '</span>'
                if detail:
                    list_html += '<span class="row-detail"> — ' + escape(detail) + '</span>'
                list_html += '</li>'
            list_html += '</ul>'
            if use_details:
                open_attr = ' open' if len(rows) <= 12 else ''
                block = (
                    '<details class="nav-card nav-details"' + open_attr + '><summary><span>' + escape(label) + '</span>'
                    '<span class="sec-count">' + str(len(rows)) + '</span></summary>' + list_html + '</details>'
                )
            else:
                block = (
                    '<section class="nav-card"><h2>' + escape(label) + ' <span class="sec-count">'
                    + str(len(rows)) + '</span></h2>' + list_html + '</section>'
                )
        section_blocks.append(block)

    css = (
        ':root{color-scheme:light;--bg:#f6f7f3;--surface:#ffffff;--subtle:#eef1eb;--ink:#182420;--muted:#4b5d56;'
        '--line:#d2dcd5;--accent:#1d634d;--accent-hover:#144a39;--accent-soft:#e4f0ea;--accent-ink:#134435;'
        '--shadow:0 4px 18px rgba(20,42,34,.06);--font:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}'
        '@media(prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#121816;--surface:#1a221f;'
        '--subtle:#212b27;--ink:#e7eee9;--muted:#9eb0a7;--line:#2e3c36;--accent:#57b894;--accent-hover:#74cba9;'
        '--accent-soft:#1b352c;--accent-ink:#c4f0de;--shadow:0 6px 20px rgba(0,0,0,.3)}}'
        '@media print{:root,:root:not([data-theme="light"]){color-scheme:light;--bg:#fff;--surface:#fff;--subtle:#f5f5f5;--ink:#111;--muted:#444;--line:#ccc;--accent:#1d634d;--accent-soft:#eef3f0;--accent-ink:#134435;--shadow:none}}'
        '*{box-sizing:border-box}'
        'body{margin:0;background:var(--bg);color:var(--ink);font:1.03125rem/1.75 var(--font);overflow-wrap:anywhere}'
        '::selection{background:var(--accent-soft);color:var(--accent-ink)}'
        ':where(a,summary):focus-visible{outline:3px solid var(--accent);outline-offset:2px}'
        'main{max-width:980px;margin:0 auto;padding:2rem 1.25rem 4rem}'
        '.hub-head{padding-bottom:1.25rem;border-bottom:1px solid var(--line);margin-bottom:1.4rem}'
        'h1{margin:0;font-size:1.875rem;line-height:1.25;letter-spacing:-.02em}'
        '.notice{margin:.5rem 0 0;color:var(--muted);font-size:.95rem}'
        '.stats-row{display:flex;flex-wrap:wrap;gap:.6rem;margin-top:1rem}'
        '.stat-pill{padding:.55rem .85rem;border:1px solid var(--line);border-radius:10px;background:var(--surface);min-width:88px}'
        '.stat-val{display:block;font-size:1.25rem;font-weight:700;line-height:1.2;font-variant-numeric:tabular-nums;color:var(--accent-ink)}'
        '.stat-lbl{font-size:.8125rem;color:var(--muted)}'
        '.sec-count{font-size:.8125rem;font-weight:600;color:var(--muted);font-variant-numeric:tabular-nums;margin-left:.25rem}'
        '.resume-card{background:var(--surface);border:1.5px solid var(--accent);border-radius:14px;padding:1.15rem 1.35rem;margin-bottom:1.25rem;box-shadow:var(--shadow)}'
        '.resume-head{margin-bottom:.6rem}'
        '.resume-badge{display:inline-block;padding:.15rem .55rem;border-radius:999px;background:var(--accent-soft);color:var(--accent-ink);font-size:.8rem;font-weight:700}'
        '.resume-rows{display:grid;gap:.45rem}'
        '.resume-row{display:grid;grid-template-columns:7.2rem minmax(0,1fr);gap:.6rem;align-items:baseline}'
        '.resume-k{font-size:.875rem;font-weight:650;color:var(--muted)}'
        '.resume-v{font-size:.97rem;color:var(--ink)}'
        '.resume-actions{display:flex;flex-wrap:wrap;gap:.55rem;margin-top:.85rem;padding-top:.75rem;border-top:1px solid var(--subtle)}'
        '.resume-cta{display:inline-flex;align-items:center;padding:.4rem .85rem;border-radius:9px;background:var(--accent);color:#fff;font-size:.9rem;font-weight:650;text-decoration:none}'
        '@media(prefers-color-scheme:dark){.resume-cta{color:#0e1d17}}'
        '.resume-cta:hover{background:var(--accent-hover)}'
        '.resume-link{display:inline-flex;align-items:center;padding:.38rem .78rem;border-radius:9px;border:1px solid var(--line);background:var(--subtle);color:var(--accent-ink);font-size:.88rem;font-weight:600;text-decoration:none}'
        '.resume-link:hover{border-color:var(--accent)}'
        '.sections-grid{display:grid;gap:1rem}'
        '.nav-card{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:1.2rem 1.35rem;box-shadow:var(--shadow)}'
        '.nav-empty{padding:.85rem 1.25rem;background:var(--subtle);box-shadow:none}'
        'details.nav-card>summary{cursor:pointer;list-style:none;display:flex;align-items:baseline;justify-content:space-between;font-size:1.1rem;font-weight:700}'
        'details.nav-card>summary::-webkit-details-marker{display:none}'
        'details.nav-card[open]>summary{border-bottom:1px solid var(--line);padding-bottom:.5rem;margin-bottom:.75rem}'
        'h2{margin:0 0 .75rem;font-size:1.15rem;display:flex;align-items:baseline;justify-content:space-between;border-bottom:1px solid var(--line);padding-bottom:.5rem}'
        '.empty-note{margin:0;color:var(--muted);font-size:.9375rem}'
        '.file-list{margin:0;padding:0;list-style:none}'
        '.file-list li{padding:.42rem 0;border-bottom:1px solid var(--subtle)}'
        '.file-list li:last-child{border-bottom:0;padding-bottom:0}'
        '.file-list a{color:var(--accent);font-weight:600;text-decoration-thickness:.08em;text-underline-offset:.2em}'
        '.file-list a:hover{color:var(--accent-hover)}'
        '.row-detail{color:var(--muted);font-size:.92rem}'
        '@media(max-width:40rem){main{padding:1.25rem .9rem 2.5rem}h1{font-size:1.5rem}.nav-card,.resume-card{padding:1rem}.resume-row{grid-template-columns:1fr;gap:.15rem}}'
    )
    has_countdown = 'data-exam-date="' in resume_html
    countdown_script = (
        '(() => {"use strict";const n=new Date(),t=Date.UTC(n.getFullYear(),n.getMonth(),n.getDate());'
        'document.querySelectorAll("[data-exam-date]").forEach(e=>{'
        'const m=/^(\\d{4})-(\\d{2})-(\\d{2})$/.exec(e.getAttribute("data-exam-date")||"");if(!m)return;'
        'const d=Math.round((Date.UTC(+m[1],+m[2]-1,+m[3])-t)/86400000);'
        'const b=e.querySelector("[data-exam-countdown]");if(!b)return;'
        'b.textContent=d===0?"（今天）":d>0?`（还有 ${d} 天）`:`（已过去 ${Math.abs(d)} 天）`;});})();'
    )
    if has_countdown:
        script_hash = base64.b64encode(hashlib.sha256(countdown_script.encode('utf-8')).digest()).decode()
        csp = "default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-" + script_hash + "'; base-uri 'none'; form-action 'none'"
        script_tag = '<script>' + countdown_script + '</script>'
    else:
        csp = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
        script_tag = ''
    html = (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="' + escape(csp, quote=True) + '">'
        '<title>' + escape(course_id) + ' · 课程文件导航</title><style>' + css + '</style></head>'
        '<body><main>'
        '<header class="hub-head">'
        '<h1>' + escape(course_id) + ' · 课程文件导航</h1>'
        '<p class="notice">' + escape(notice) + '</p>'
        '<div class="stats-row">' + stats_html + '</div>'
        '</header>'
        + resume_html +
        '<div class="sections-grid">' + ''.join(section_blocks) + '</div>'
        '</main>' + script_tag + '</body></html>'
    )
    return md, html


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
