#!/usr/bin/env python3
"""Small version-checked course record writer. Role guards prevent mistakes, not bypasses."""
import argparse
import contextlib
import errno
try:
    import fcntl
except ImportError:  # Read-only tools can load on other platforms.
    fcntl = None
try:
    import msvcrt
except ImportError:
    msvcrt = None
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import math
import uuid

MAIN_FILES = {'course.md', 'current.md', 'study-plan.md', 'materials.md', 'course-map.md', 'materials.json', 'materials-index.md', 'index.md', 'index.html', 'delivery.md', 'delivery.json'}
ROLE_FORMATS = {'main': {'lessons': {'.md'}, 'practice': {'.md'}, 'reviews': {'.json', '.html'}, 'transcripts': {'.md', '.json'}},
                'aside': {'side-notes': {'.md'}}, 'analyst': {'exam': {'.md', '.json'}},
                'questions': {'questions': {'.md', '.json'}, 'quizzes': {'.json', '.html'}},
                'notes': {'notes': {'.html', '.json'}}}
ROLE_DIRS = {role: set(directories) for role, directories in ROLE_FORMATS.items()}
PENDING = '.course-records.pending.json'
AGENT_HIDDEN_DIRS = {'.codex', '.agents', '.claude', '.gemini'}
LEGACY_COURSE_MARKERS = ('course.md', 'current.md', 'study-plan.md', 'materials.json')
_DELIVERY_RECEIPT_REL_RE = re.compile(r'^\.course-delivery/receipts/[0-9a-f]{32}\.json$')


def is_internal_delivery_receipt(relative):
    return isinstance(relative, str) and bool(_DELIVERY_RECEIPT_REL_RE.fullmatch(relative))


class StaleVersionError(ValueError):
    """Raised when an optimistic version check detects a concurrent write."""


def is_existing_course_root(resolved):
    return resolved.is_dir() and any((resolved / name).is_file() for name in LEGACY_COURSE_MARKERS)


def check_visible_root(root):
    resolved = Path(root).expanduser().resolve()
    for candidate in (resolved, *resolved.parents):
        if (candidate / 'SKILL.md').is_file():
            raise ValueError('Choose a visible course directory outside a Skill directory: ' + str(resolved))
    if is_existing_course_root(resolved):
        return resolved
    if any(part.lower() in AGENT_HIDDEN_DIRS for part in resolved.parts):
        raise ValueError('Choose a visible course directory, not an agent hidden directory (.codex/.agents): ' + str(resolved))
    codex_home = os.environ.get('CODEX_HOME', '').strip()
    if codex_home:
        codex_resolved = Path(codex_home).expanduser().resolve()
        if len(codex_resolved.parts) > 1 and (resolved == codex_resolved or codex_resolved in resolved.parents):
            raise ValueError('Choose a visible course directory outside CODEX_HOME: ' + str(resolved))
    return resolved


ROUND_POINTER = '当前轮次.json'
ROUND_FOLDER = '学习轮次'
ROUND_NAME = re.compile(r'第[0-9]+轮-[0-9a-f]{32}')


def round_base(root):
    root = Path(root).expanduser().resolve()
    if root.parent.name == ROUND_FOLDER and ROUND_NAME.fullmatch(root.name):
        return root.parent.parent
    return root


def active_round(root):
    """The stable course root is a lookup address, never an alias for a write."""
    root = Path(root).expanduser().resolve()
    base = round_base(root)
    pointer = base / ROUND_POINTER
    if pointer.is_symlink():
        raise ValueError('Invalid study round pointer')
    if not pointer.exists():
        if base != root or (base / ROUND_FOLDER / '.managed').exists():
            raise ValueError('Missing study round pointer. Do not resume archived records.')
        return root, None
    state = json.loads(pointer.read_text(encoding='utf-8'))
    if (not isinstance(state, dict) or state.get('schema') != 1
            or not isinstance(state.get('active'), str) or type(state.get('sequence')) is not int
            or state['sequence'] < 1):
        raise ValueError('Invalid study round pointer')
    name = state['active']
    if name == 'original':
        return base, None
    if not ROUND_NAME.fullmatch(name):
        raise ValueError('Invalid study round name')
    current = base / ROUND_FOLDER / name
    marker = current / '本轮.json'
    if (current.parent.is_symlink() or current.is_symlink() or marker.is_symlink()
            or not marker.is_file()):
        raise ValueError('Missing or unsafe active study round. Do not use archived progress.')
    info = json.loads(marker.read_text(encoding='utf-8'))
    if (not isinstance(info, dict) or type(info.get('number')) is not int
            or name != '第%03d轮-%s' % (info['number'], info.get('id'))
            or not isinstance(info.get('course'), str) or not isinstance(info.get('edition'), str)
            or not isinstance(info.get('mode'), str) or not isinstance(info.get('pace'), str)
            or not 2 <= info['number'] <= state['sequence']
            or info.get('source_scope', 'course') not in ('course', 'directory', 'registered')):
        raise ValueError('Study round identity mismatch')
    return current, info


def require_active(root):
    current, info = active_round(root)
    if current != Path(root).expanduser().resolve():
        raise StaleVersionError('Inactive study round. Read status and use its root: ' + str(current))
    return info


def storage_scope(root):
    """Bind exported pages to a learner directory and round without exposing personal paths."""
    info = require_active(root)
    identity = str(Path(root).expanduser().resolve()) + ':' + (info['id'] if info else 'original')
    return hashlib.sha256(identity.encode()).hexdigest()[:24]


def bind_page(root, html):
    if not require_active(root):
        return html  # Keep existing courses and reproducible previews byte-compatible.
    prefix = 'data-storage-key="' + storage_scope(root) + ':'
    return html if prefix in html else html.replace('data-storage-key="', prefix, 1)


def journal_path(root):
    path = root / PENDING
    if path.is_symlink():
        raise ValueError('Pending journal cannot be a symlink')
    return path


def check_pending(root):
    require_active(root)
    check_transactions(root)


def check_transactions(root):
    move_pending = Path(root) / '.course-moves.pending.json'
    if move_pending.exists() or move_pending.is_symlink():
        raise ValueError('Incomplete material move at ' + str(move_pending) + '; use course_files.py move-recover before shared operations')
    if journal_path(root).exists():
        raise ValueError('Incomplete record bundle; main or its analyst owner must run recover before reading or writing shared records')


def target_path(root, relative):
    rel = Path(relative)
    if (rel.anchor or '..' in rel.parts or not rel.parts
            or (any(part.startswith('.') for part in rel.parts) and not is_internal_delivery_receipt(relative))):
        raise ValueError('Use a course-relative public record path without ..')
    root = Path(root).expanduser().resolve()
    candidate = root / rel
    # Reject symlink records, including internal links, to avoid replacing the link itself.
    for parent in [candidate, *candidate.parents]:
        if parent == root:
            break
        if parent.is_symlink():
            raise ValueError('Record paths cannot traverse symlinks')
    candidate.resolve().relative_to(root)
    return root, candidate


def digest(data):
    return 'absent' if data is None else hashlib.sha256(data).hexdigest()


def read_record(root, relative):
    root, target = target_path(root, relative)
    check_pending(root)
    data = target.read_bytes() if target.exists() else None
    check_pending(root)
    return {'path': relative, 'sha256': digest(data),
            'content': None if data is None else data.decode('utf-8')}


def read_records(root, relatives, lock_timeout=2.0):
    """Read related files while holding the same lock as cooperating writers."""
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError('Record root must already exist for read-set')
    if not isinstance(relatives, list) or not relatives or any(not isinstance(p, str) for p in relatives):
        raise ValueError('Read-set requires a nonempty list of record paths')
    paths = [target_path(root, p)[1].relative_to(root).as_posix() for p in relatives]
    if len(set(paths)) != len(paths):
        raise ValueError('Duplicate read-set record path')
    with course_lock(root, lock_timeout):
        check_pending(root)
        result = []
        for relative in paths:
            _, target = target_path(root, relative)
            data = target.read_bytes() if target.exists() else None
            result.append({'path': relative, 'sha256': digest(data),
                           'content': None if data is None else data.decode('utf-8')})
        check_pending(root)
        return {'records': result}


def check_role(role, relative):
    rel = Path(relative)
    if role not in ROLE_FORMATS:
        raise ValueError('Unsupported role')
    if role == 'main' and (relative in MAIN_FILES or is_internal_delivery_receipt(relative)):
        return
    if len(rel.parts) < 2 or rel.parts[0] not in ROLE_FORMATS[role]:
        raise ValueError('Role cannot write this record path')
    if rel.suffix not in ROLE_FORMATS[role][rel.parts[0]]:
        raise ValueError('Unsupported record type for this role/path')


@contextlib.contextmanager
def course_lock(root, timeout=2.0, *, switching=False):
    if not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or not 0 <= timeout <= 30:
        raise ValueError('Lock timeout must be between 0 and 30 seconds')
    if fcntl is None and msvcrt is None:
        raise ValueError('Shared records require flock (macOS/Linux) or Windows byte-range locks')
    if not switching:
        require_active(root)
    root.mkdir(parents=True, exist_ok=True)
    flags = os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0)
    lock_path = root / '.course-records.lock'
    if lock_path.is_symlink():
        raise ValueError('Record lock cannot be a symlink')
    fd = os.open(lock_path, flags, 0o600)
    windows_locked = False
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                if fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    # All participants lock the first byte, including on an empty lock file.
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    windows_locked = True
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ValueError('Course records busy; re-read and retry after lock timeout') from exc
                time.sleep(min(.05, remaining))
        if not switching:
            require_active(root)
        yield
    finally:
        try:
            if windows_locked:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        finally:
            os.close(fd)


def atomic_write(target, data):
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.' + target.name + '.', dir=target.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, target)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def write_preview(target, data, suffix):
    """Create a typed scratch file without ever replacing an existing path."""
    target = Path(target)
    if target.suffix != suffix:
        raise ValueError('Scratch output must use the ' + suffix + ' extension')
    if os.path.lexists(target):
        raise ValueError('Scratch output already exists; choose a new preview filename or use protected output')
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.' + target.name + '.', dir=target.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            # A link publishes the complete file and fails atomically if a rival
            # creates the destination; os.replace would silently overwrite it.
            os.link(name, target)
        except FileExistsError as exc:
            raise ValueError('Scratch output already exists; choose a new preview filename or use protected output') from exc
        if target.read_bytes() != data:
            raise OSError('Scratch output read-back verification failed')
    finally:
        if os.path.exists(name):
            os.unlink(name)


def backup_record(root, target, previous):
    if previous is None:
        return None
    history = root / '.history'
    if history.is_symlink():
        raise ValueError('History directory cannot be a symlink')
    history.mkdir(exist_ok=True)
    backup = history / (uuid.uuid4().hex + '-' + target.name)
    atomic_write(backup, previous)
    return backup.relative_to(root).as_posix()


OWNERSHIP = '.generated-records.json'


def owned_records(root):
    path = root / OWNERSHIP
    if path.is_symlink():
        raise ValueError('Unsafe generated record index')
    data = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    if not isinstance(data, dict):
        raise ValueError('Invalid generated record index')
    return data


def track_records(root, changes):
    """Only claim new records or updates of an unchanged generated predecessor."""
    owned = owned_records(root)
    for name, previous, sha in changes:
        if previous == 'absent' or owned.get(name) in (previous, sha):
            owned[name] = sha
        else:
            owned.pop(name, None)
    atomic_write(root / OWNERSHIP, json.dumps(owned, ensure_ascii=False, sort_keys=True).encode())


def write_record(root, relative, role, expected, content, lock_timeout=2.0):
    root = check_visible_root(root)
    check_role(role, relative)
    root, target = target_path(root, relative)
    data = content.encode('utf-8')
    if target.suffix == '.json':
        json.loads(content)  # Reject malformed source data before creating any record.
    with course_lock(root, lock_timeout):
        check_pending(root)
        # Recheck after acquiring the lock; protect cooperating writers and manual edits.
        _, target = target_path(root, relative)
        previous = target.read_bytes() if target.exists() else None
        if digest(previous) != expected:
            raise StaleVersionError('Stale record version; re-read and merge before writing')
        if role == 'aside' and previous is not None:
            raise ValueError('Aside notes are append-only independent files')
        if previous == data:
            return {'path': relative, 'sha256': digest(data), 'changed': False, 'backup': None}
        backup = backup_record(root, target, previous)
        atomic_write(target, data)
        if target.read_bytes() != data:
            raise OSError('Read-back verification failed')
        track_records(root, [(target.relative_to(root).as_posix(), expected, digest(data))])
        return {'path': relative, 'sha256': digest(data), 'changed': True,
                'backup': backup}


def bundle_entries(root, updates, role='main'):
    if not isinstance(updates, list) or not updates:
        raise ValueError('Bundle requires a nonempty updates list')
    entries, seen = [], set()
    for update in updates:
        if not isinstance(update, dict) or set(update) != {'path', 'expected', 'content'}:
            raise ValueError('Each bundle update requires path, expected, content only')
        relative, expected, content = update['path'], update['expected'], update['content']
        if not all(isinstance(value, str) for value in (relative, expected, content)):
            raise ValueError('Bundle fields must be strings')
        check_role(role, relative)
        _, target = target_path(root, relative)
        canonical = target.relative_to(root).as_posix()
        if canonical in seen:
            raise ValueError('Duplicate bundle record path')
        seen.add(canonical)
        if expected != 'absent' and (len(expected) != 64 or any(c not in '0123456789abcdef' for c in expected)):
            raise ValueError('Expected version must be a SHA256 or absent')
        if target.suffix == '.json':
            json.loads(content)
        entries.append(dict(path=canonical, expected=expected, content=content))
    # Publish the resume checkpoint only after the records it describes.
    return sorted(entries, key=lambda entry: entry['path'] == 'current.md')


def apply_journal(root, journal):
    decision, entries = journal['decision'], journal['updates']
    preserved = []
    # Preflight the entire recovery before overwriting any public record.
    for entry in entries:
        _, target = target_path(root, entry['path'])
        actual = digest(target.read_bytes() if target.exists() else None)
        if actual not in {entry['expected'], digest(entry['content'].encode('utf-8'))}:
            if decision == 'finish':
                raise ValueError('Recovery conflicts with a manual edit at ' + entry['path'] + '; preserve it, then abort and re-read/merge')
            preserved.append(entry['path'])
    for entry in entries:
        _, target = target_path(root, entry['path'])
        current = target.read_bytes() if target.exists() else None
        desired = entry['content'].encode('utf-8') if decision == 'finish' else (
            None if entry['previous'] is None else entry['previous'].encode('utf-8'))
        if digest(current) not in {entry['expected'], digest(entry['content'].encode('utf-8'))}:
            if decision == 'finish':
                raise ValueError('Record changed during recovery; journal retained')
            if entry['path'] not in preserved:
                preserved.append(entry['path'])
            continue
        if current != desired:
            if desired is None:
                target.unlink()
            else:
                atomic_write(target, desired)
        if (target.read_bytes() if target.exists() else None) != desired:
            raise OSError('Bundle read-back verification failed; journal retained')
    # Retain canceled content as well, including new records that were rolled back.
    if decision == 'abort':
        backup_record(root, journal_path(root), json.dumps(journal, ensure_ascii=False).encode('utf-8'))
    if decision == 'finish':
        track_records(root, [(e['path'], e['expected'], digest(e['content'].encode('utf-8'))) for e in entries])
    journal_path(root).unlink()
    return {'decision': decision, 'paths': [entry['path'] for entry in entries],
            'preserved_manual_edits': preserved, 'recovered': True}


def bundle_preconditions(root, preconditions):
    if preconditions is None:
        return []
    if not isinstance(preconditions, list):
        raise ValueError('Bundle preconditions must be a list of {path, expected} checks')
    checks, seen = [], {}
    for item in preconditions:
        if not isinstance(item, dict) or set(item) != {'path', 'expected'}:
            raise ValueError('Each bundle precondition requires path and expected only')
        relative, expected = item['path'], item['expected']
        if not isinstance(relative, str) or not isinstance(expected, str):
            raise ValueError('Bundle precondition fields must be strings')
        _, target = target_path(root, relative)
        canonical = target.relative_to(root).as_posix()
        if expected != 'absent' and (len(expected) != 64 or any(c not in '0123456789abcdef' for c in expected)):
            raise ValueError('Precondition expected version must be a SHA256 or absent')
        if canonical in seen:
            if seen[canonical] != expected:
                raise ValueError('Conflicting bundle precondition version at ' + canonical)
            continue
        seen[canonical] = expected
        checks.append({'path': canonical, 'expected': expected})
    return checks


def write_bundle(root, role, updates, lock_timeout=2.0, preconditions=None):
    root = check_visible_root(root)
    if role not in {'main', 'analyst'}:
        raise ValueError('Only main or analyst can bundle shared records')
    entries = bundle_entries(root, updates, role)
    pre_checks = bundle_preconditions(root, preconditions)
    with course_lock(root, lock_timeout):
        check_pending(root)
        for check in pre_checks:
            _, target = target_path(root, check['path'])
            previous = target.read_bytes() if target.exists() else None
            if digest(previous) != check['expected']:
                raise StaleVersionError('Stale precondition version at ' + check['path'] + '; re-read and retry')
        changed = []
        for entry in entries:
            _, target = target_path(root, entry['path'])
            previous = target.read_bytes() if target.exists() else None
            if digest(previous) != entry['expected']:
                raise StaleVersionError('Stale bundle version at ' + entry['path'] + '; re-read and merge')
            if previous != entry['content'].encode('utf-8'):
                changed.append(dict(entry, previous=None if previous is None else previous.decode('utf-8')))
        if not changed:
            return {'changed': False, 'paths': [], 'recovered': False}
        for entry in changed:
            backup_record(root, root / entry['path'], None if entry['previous'] is None else entry['previous'].encode('utf-8'))
        journal = {'version': 2, 'role': role, 'decision': 'finish', 'updates': changed}
        atomic_write(journal_path(root), (json.dumps(journal, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))
        return dict(apply_journal(root, journal), changed=True, recovered=False)


def validate_pending_journal(root, journal, path=None):
    """Validate a pending record bundle journal without mutating disk."""
    root = Path(root).resolve()
    label = str(path or journal_path(root))
    if not isinstance(journal, dict) or type(journal.get('version')) is not int:
        raise ValueError('Unsupported pending journal at ' + label + '; preserve it and the course records for inspection; do not delete the marker')
    version = journal['version']
    if version == 1 and set(journal) == {'version', 'decision', 'updates'}:
        owner = 'main'  # Recover bundles saved by v0.2.7 and earlier.
    elif version == 2 and set(journal) == {'version', 'role', 'decision', 'updates'} and isinstance(journal['role'], str) and journal['role'] in {'main', 'analyst'}:
        owner = journal['role']
    else:
        raise ValueError('Unsupported pending journal at ' + label + '; preserve it and the course records for inspection; do not delete the marker')
    if not isinstance(journal['decision'], str) or journal['decision'] not in {'finish', 'abort'}:
        raise ValueError('Unsupported pending journal at ' + label + '; preserve it and the course records for inspection; do not delete the marker')
    raw_entries = journal['updates']
    if not isinstance(raw_entries, list) or any(not isinstance(e, dict) or set(e) != {'path', 'expected', 'content', 'previous'} for e in raw_entries):
        raise ValueError('Invalid pending entries at ' + label + '; preserve the journal and course records for inspection')
    entries = bundle_entries(root, [{k: e[k] for k in ('path', 'expected', 'content')} for e in raw_entries], owner)
    if any(target_path(root, e['path'])[1].relative_to(root).as_posix() != e['path'] for e in raw_entries):
        raise ValueError('Pending journal paths must be canonical')
    originals = {e['path']: e['previous'] for e in raw_entries}
    for entry in entries:
        previous = originals[entry['path']]
        if previous is not None and not isinstance(previous, str):
            raise ValueError('Invalid previous record content')
        if digest(None if previous is None else previous.encode('utf-8')) != entry['expected']:
            raise ValueError('Pending original content/version mismatch')
        entry['previous'] = previous
    return owner, dict(journal, updates=entries)


def recover_bundle(root, role, decision=None, lock_timeout=2.0):
    if role not in {'main', 'analyst'}:
        raise ValueError('Only main or analyst can recover shared records')
    root = check_visible_root(root)
    if not root.is_dir():
        raise ValueError('Course record root must already exist for recovery')
    with course_lock(root, lock_timeout):
        path = journal_path(root)
        if not path.exists():
            return {'recovered': False, 'paths': []}
        try:
            journal = json.loads(path.read_text(encoding='utf-8'))
        except (ValueError, UnicodeError) as exc:
            raise ValueError('Invalid pending journal at ' + str(path) +
                             '; preserve this file and the course records. Restore a verified journal backup before recover; do not delete the marker to bypass recovery') from exc
        owner, journal = validate_pending_journal(root, journal, path)
        if role == 'analyst' and owner != 'analyst':
            raise ValueError('Analyst cannot recover a main bundle')
        if decision not in {None, 'finish', 'abort'} or (journal['decision'] == 'abort' and decision == 'finish'):
            raise ValueError('Cannot change an abort recovery back to finish')
        if decision == 'abort' and journal['decision'] != 'abort':
            journal['decision'] = 'abort'
            atomic_write(path, (json.dumps(journal, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))
        return apply_journal(root, journal)


def add_note(root, role, content, kind=None, lock_timeout=2.0):
    root = check_visible_root(root)
    if role == 'aside':
        if kind not in (None, 'aside'):
            raise ValueError('Aside role only creates aside notes')
        directory = 'side-notes'
    elif role == 'main' and kind in ('lesson', 'practice'):
        directory = {'lesson': 'lessons', 'practice': 'practice'}[kind]
    else:
        raise ValueError('Main notes require --kind lesson or practice')
    note_id = uuid.uuid4().hex
    body = '<!-- record-id: ' + note_id + ' -->\n\n' + content
    result = write_record(root, directory + '/' + note_id + '.md', role, 'absent', body, lock_timeout)
    return dict(result, id=note_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for action in ('read', 'read-set', 'write', 'note', 'bundle', 'recover'):
        cmd = sub.add_parser(action)
        cmd.add_argument('--root', required=True)
        if action in ('read', 'write'):
            cmd.add_argument('--path', required=True)
        if action == 'read-set':
            cmd.add_argument('--paths', required=True, nargs='+')
        if action not in ('read', 'read-set'):
            cmd.add_argument('--role', required=True, choices=list(ROLE_DIRS))
            if action != 'recover':
                cmd.add_argument('--body-file', required=True)
        if action != 'read':
            cmd.add_argument('--lock-timeout', type=float, default=2.0)
        if action == 'write':
            cmd.add_argument('--expected', required=True)
        if action == 'note':
            cmd.add_argument('--kind', choices=['aside', 'lesson', 'practice'])
        if action == 'recover':
            cmd.add_argument('--decision', choices=['finish', 'abort'])
    args = parser.parse_args()
    try:
        if args.command == 'read':
            result = read_record(args.root, args.path)
        elif args.command == 'read-set':
            result = read_records(args.root, args.paths, args.lock_timeout)
        elif args.command == 'recover':
            result = recover_bundle(args.root, args.role, args.decision, args.lock_timeout)
        else:
            body = sys.stdin.read() if args.body_file == '-' else Path(args.body_file).read_text(encoding='utf-8')
            if args.command == 'write':
                result = write_record(args.root, args.path, args.role, args.expected, body, args.lock_timeout)
            elif args.command == 'note':
                result = add_note(args.root, args.role, body, args.kind, args.lock_timeout)
            else:
                payload = json.loads(body)
                if not isinstance(payload, dict) or 'updates' not in payload or set(payload) - {'updates', 'preconditions'}:
                    raise ValueError('Bundle body requires updates and optional preconditions only')
                result = write_bundle(args.root, args.role, payload['updates'], args.lock_timeout, payload.get('preconditions'))
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError, UnicodeError) as exc:
        parser.exit(2, str(exc) + '\n')


if __name__ == '__main__':
    main()
