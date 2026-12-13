#!/usr/bin/env python3
"""Recoverable material intake. Callers hold the course-record lock."""
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

import course_records as records

MOVE_PENDING = '.course-moves.pending.json'


def safe_path(value):
    path = Path(value).expanduser()
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Move paths must be absolute without ..')
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError('Move paths cannot traverse symlinks')
    return path


def beneath(path, root):
    return path == root or root in path.parents


def file_hash(path):
    path = safe_path(path)
    if not path.is_file():
        raise ValueError('Move file is missing or not a regular file: ' + str(path))
    before = path.stat()
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    after = path.stat()
    fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns')
    if any(getattr(before, key) != getattr(after, key) for key in fields):
        raise ValueError('File changed while checking material move: ' + str(path))
    return digest.hexdigest()


def pending_path(root):
    return safe_path(safe_path(root) / MOVE_PENDING)


def check_pending(root):
    if pending_path(root).exists():
        raise ValueError('Incomplete material move; run move-recover --decision finish or abort before continuing')


def _record_bundle_pending(root):
    # Ordinary record operations reject our journal too; recovery only checks
    # the separate bundle journal, so it can repair its own pending move.
    if records.journal_path(root).exists():
        raise ValueError('Recover the incomplete course record bundle before material moves')


def _write_plan(root, plan):
    records.atomic_write(pending_path(root),
                         (json.dumps(plan, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))


def identity(path):
    stat = safe_path(path).stat()
    return [stat.st_dev, stat.st_ino]


def _is_file_prefix(prefix_path, full_path):
    """Return True if prefix_path bytes are an exact prefix of full_path bytes."""
    p_size = prefix_path.stat().st_size
    f_size = full_path.stat().st_size
    if p_size > f_size:
        return False
    if p_size == 0:
        return True
    remaining = p_size
    with prefix_path.open('rb') as pf, full_path.open('rb') as ff:
        while remaining > 0:
            chunk = pf.read(min(65536, remaining))
            if not chunk:
                return False
            if ff.read(len(chunk)) != chunk:
                return False
            remaining -= len(chunk)
    return True


def _atomic_rename_noreplace(src, dst):
    """Atomically rename src -> dst only if dst does not exist (preserving inode)."""
    libc = ctypes.CDLL(None, use_errno=True)
    src_b = os.fsencode(src)
    dst_b = os.fsencode(dst)
    if sys.platform == 'darwin' and hasattr(libc, 'renamex_np'):
        fn = libc.renamex_np
        fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        fn.restype = ctypes.c_int
        rc = fn(src_b, dst_b, 0x00000004)  # RENAME_EXCL
    elif sys.platform.startswith('linux') and hasattr(libc, 'renameat2'):
        fn = libc.renameat2
        fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        fn.restype = ctypes.c_int
        rc = fn(-100, src_b, -100, dst_b, 1)  # AT_FDCWD, RENAME_NOREPLACE
    else:
        raise OSError(errno.ENOSYS, 'Atomic no-replace rename unsupported on this platform')
    if rc != 0:
        err = ctypes.get_errno()
        if err == errno.EEXIST:
            raise FileExistsError(err, os.strerror(err), str(dst))
        raise OSError(err, os.strerror(err), str(src), None, str(dst))


class UnsupportedAtomicMoveError(ValueError):
    """Raised when the filesystem supports neither hard links nor atomic no-replace rename."""


def _copy_exclusive_with_journal(donor, dest, digest, on_state=None):
    """Fallback exclusive copy for non-hardlink filesystems via atomic no-replace rename."""
    # Stage complete verified bytes in a hidden temp file, journal its inode BEFORE
    # dest exists, and publish atomically via RENAME_EXCL / RENAME_NOREPLACE.
    # Never fall back to dest.open('xb'), which creates dest before its inode can be journaled.
    fd, tmp_name = tempfile.mkstemp(prefix='.intake-pub-', dir=dest.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, 'wb') as stream, donor.open('rb') as incoming:
            shutil.copyfileobj(incoming, stream, 1024 * 1024)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            st = donor.stat()
            os.utime(tmp_path, ns=(st.st_atime_ns, st.st_mtime_ns))
        except OSError:
            pass
        if file_hash(tmp_path) != digest:
            raise ValueError('Donor changed while staging exclusive copy')
        tmp_id = identity(tmp_path)
        if on_state is not None:
            on_state(tmp_id, False, str(tmp_path))
        try:
            _atomic_rename_noreplace(tmp_path, dest)
        except OSError as exc:
            if isinstance(exc, FileExistsError):
                raise
            if exc.errno in (errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EINVAL):
                raise UnsupportedAtomicMoveError(
                    'Filesystem supports neither hard links nor atomic no-replace rename; '
                    'originals are preserved untouched—move course materials to a supported filesystem '
                    'or use read-only reference mode'
                ) from exc
            raise
        if on_state is not None:
            on_state(tmp_id, False, None)
        return tmp_id
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
            if on_state is not None:
                try:
                    on_state(None, False, None)
                except Exception:
                    pass


def publish_target(source, target, digest, copy=False, stage=None, on_target_created=None):
    """Publish complete bytes without replacement; hidden stage proves ownership.

    Same-filesystem moves use links until the registry commits, then unlink the
    source. Cross-filesystem intake stages a verified copy before the same commit.
    Explicit copies always use independent bytes rather than a shared inode.
    """
    source, target = safe_path(source), safe_path(target)
    if stage is None:
        if file_hash(target) != digest:
            raise ValueError('Existing target changed during material move')
        return False
    stage = safe_path(stage)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not stage.exists():
        if file_hash(source) != digest:
            raise ValueError('Source changed during material move')
        linked = False
        if not copy:
            try:
                os.link(source, stage)
                linked = True
            except OSError as exc:
                if exc.errno not in (errno.EXDEV, errno.EPERM, errno.EOPNOTSUPP, errno.ENOTSUP):
                    raise
        if not linked:
            # Write to a private temp file and atomically replace into stage so
            # an interrupted copy never leaves partial bytes at the journaled stage path.
            fd, tmp_name = tempfile.mkstemp(prefix='.intake-copy-', dir=stage.parent)
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, 'wb') as stream, source.open('rb') as incoming:
                    shutil.copyfileobj(incoming, stream, 1024 * 1024)
                    stream.flush()
                    os.fsync(stream.fileno())
                try:
                    st = source.stat()
                    os.utime(tmp_path, ns=(st.st_atime_ns, st.st_mtime_ns))
                except OSError:
                    pass
                if file_hash(tmp_path) != digest:
                    raise ValueError('Source changed while copying to material stage')
                os.replace(tmp_path, stage)
            finally:
                if tmp_path.exists():
                    tmp_path.unlink()
    if file_hash(stage) != digest or (source.exists() and file_hash(source) != digest):
        raise ValueError('Source or staged bytes changed during material move')
    if target.exists():
        if not os.path.samefile(stage, target) or file_hash(target) != digest:
            raise ValueError('Material target collision; preserve files and recover explicitly')
    else:
        try:
            os.link(stage, target)  # atomic no-replace publication
        except OSError as exc:
            if exc.errno not in (errno.EXDEV, errno.EPERM, errno.EOPNOTSUPP, errno.ENOTSUP):
                raise
            # Fallback for filesystems without hardlink support (e.g., FAT32/exFAT/FUSE):
            # exclusive creation still prevents silent replacement of an existing target.
            _copy_exclusive_with_journal(stage, target, digest, on_state=on_target_created)
    if file_hash(target) != digest:
        raise ValueError('Material target read-back failed')
    return True


def commit_registry(root, before_bytes, after_bytes):
    _record_bundle_pending(root)
    _, path = records.target_path(root, 'materials.json')
    current = path.read_bytes()
    if current == after_bytes:
        return
    if current != before_bytes:
        raise ValueError('Material registry changed; keep pending move and merge explicitly')
    if current != after_bytes:
        records.backup_record(root, path, current)
        records.atomic_write(path, after_bytes)
    if path.read_bytes() != after_bytes:
        raise OSError('Material registry read-back failed')


def remove_source(path, digest):
    path = safe_path(path)
    if not path.exists():
        return False
    before = path.stat()
    if file_hash(path) != digest:
        raise ValueError('Source changed; will not remove it: ' + str(path))
    after = path.stat()
    if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
            after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
        raise ValueError('Source changed; will not remove it: ' + str(path))
    path.unlink()
    return True


def _validated_plan(root, plan):
    from course_files import validate_registry

    root = safe_path(root)
    if not isinstance(plan, dict) or plan.get('schema_version') != 1:
        raise ValueError('Invalid material move journal')
    before = plan.get('registry_before')
    after = plan.get('registry_after')
    if not isinstance(before, str) or not isinstance(after, str):
        raise ValueError('Move journal requires exact registry versions')
    old, new = validate_registry(json.loads(before)), validate_registry(json.loads(after))
    if any(old[key] != new[key] for key in ('course_id', 'materials_root', 'source_roots')):
        raise ValueError('Move journal cannot change course identity or source roots')
    managed = safe_path(old['materials_root'])
    if beneath(managed, root) or beneath(root, managed):
        raise ValueError('Move materials must be separate from course records')
    source_roots = [safe_path(p) for p in old['source_roots']]
    target_info = plan.get('target')
    sources = plan.get('sources')
    if not isinstance(target_info, dict) or not isinstance(sources, list) or not sources:
        raise ValueError('Invalid move source/target plan')
    target = safe_path(target_info.get('path', ''))
    digest = target_info.get('sha256')
    entries = [e for e in new['entries'] if e['path'] == str(target) and e['sha256'] == digest]
    if len(entries) != 1 or target.parent != managed / entries[0]['category']:
        raise ValueError('Move target must match one canonical registry entry')
    entry = entries[0]
    if not isinstance(target_info.get('created'), bool):
        raise ValueError('Move target ownership must be explicit')
    stage = plan.get('stage')
    if stage is not None:
        stage = safe_path(stage)
        if stage.parent != target.parent or not stage.name.startswith('.intake-move-'):
            raise ValueError('Invalid move staging path')
    if target_info['created'] != (stage is not None):
        raise ValueError('New material target requires an owned staging path')
    target_identity = target_info.get('identity')
    if target_identity is not None and (not isinstance(target_identity, list) or
            len(target_identity) != 2 or any(type(x) is not int for x in target_identity)):
        raise ValueError('Invalid move target identity')
    if 'copy_in_progress' in target_info and not isinstance(target_info['copy_in_progress'], bool):
        raise ValueError('Invalid move target copy state')
    pub_temp = target_info.get('pub_temp')
    if pub_temp is not None:
        tp = safe_path(pub_temp)
        if tp.parent != target.parent or not tp.name.startswith('.intake-pub-'):
            raise ValueError('Invalid move target publish temp path')
    paths = set()
    known = {(e['path'], e['sha256']) for e in old['entries']}
    known.update((v['path'], v['sha256']) for e in old['entries'] for v in e.get('versions', []))
    received = {(x.get('path'), x.get('sha256')) for x in entry.get('received_sources', []) if isinstance(x, dict)}
    for source in sources:
        if not isinstance(source, dict) or source.get('sha256') != digest or type(source.get('remove')) is not bool:
            raise ValueError('Invalid move source version')
        path = safe_path(source.get('path', ''))
        if path in paths or beneath(path, root) or not any(beneath(path, p) for p in source_roots):
            raise ValueError('Move source is repeated or outside declared material roots')
        paths.add(path)
        if source['remove'] and path == target:
            raise ValueError('Move cannot remove its canonical target')
        if (str(path), digest) not in received and (str(path), digest) not in known:
            raise ValueError('Move source has no matching registry provenance')
        if any(v['path'] == str(path) for e in new['entries'] for v in e.get('versions', [])) and source['remove']:
            raise ValueError('Move cannot remove a retained historical version')
        restore_id = source.get('restore_identity')
        if restore_id is not None and (not isinstance(restore_id, list) or
                len(restore_id) != 2 or any(type(x) is not int for x in restore_id)):
            raise ValueError('Invalid move source restore identity')
        if 'restore_in_progress' in source and not isinstance(source['restore_in_progress'], bool):
            raise ValueError('Invalid move source restore state')
        restore_temp = source.get('restore_temp')
        if restore_temp is not None:
            rp = safe_path(restore_temp)
            if rp.parent != path.parent or not rp.name.startswith('.intake-pub-'):
                raise ValueError('Invalid move source restore temp path')
    return before.encode('utf-8'), after.encode('utf-8'), target, stage, digest


def validate_pending_move(root, plan):
    """Validate a pending material move journal without hashing raw files or mutating disk."""
    before, after, target, stage, digest = _validated_plan(root, plan)
    _, reg_path = records.target_path(root, 'materials.json')
    if not reg_path.is_file():
        raise ValueError('Material registry missing; pending move needs explicit conflict repair')
    if reg_path.read_bytes() not in (before, after):
        raise ValueError('Material registry changed; pending move needs explicit conflict repair')
    return {
        'schema_version': plan['schema_version'],
        'stage': None if stage is None else str(stage),
        'target_path': str(target),
        'source_paths': [s['path'] for s in plan['sources']],
        'sha256': digest,
    }


def _is_owned_partial(file_path, donor_path, expected_id, in_progress):
    """Return True ONLY if file_path has a recorded owned inode and its bytes are a strict prefix of donor_path."""
    if not in_progress or expected_id is None or donor_path is None or not donor_path.exists():
        return False
    return identity(file_path) == expected_id and _is_file_prefix(file_path, donor_path)


def _preflight(root, plan, allow_corrupt_unlinked_stage=False):
    before, after, target, stage, digest = _validated_plan(root, plan)
    _record_bundle_pending(root)
    _, path = records.target_path(root, 'materials.json')
    if path.read_bytes() not in (before, after):
        raise ValueError('Material registry changed; pending move needs explicit conflict repair')
    stage_valid = stage is not None and stage.exists() and file_hash(stage) == digest
    target_valid = target.exists() and file_hash(target) == digest
    valid_donor = target if target_valid else (stage if stage_valid else None)
    # Fail before any recovery mutation if a source, target or owned stage changed.
    partial_sources = {}
    for source in plan['sources']:
        p = safe_path(source['path'])
        if p.exists() and file_hash(p) != digest:
            if _is_owned_partial(p, valid_donor, source.get('restore_identity'), source.get('restore_in_progress') is True):
                st = p.stat()
                partial_sources[str(p)] = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
            else:
                raise ValueError('Source changed; preserve it and pending move: ' + str(p))
    target_partial_stat = None
    if target.exists() and not target_valid:
        if (plan['target']['created']
                and _is_owned_partial(target, stage if stage_valid else None,
                                      plan['target'].get('identity'),
                                      plan['target'].get('copy_in_progress') is True)):
            st = target.stat()
            target_partial_stat = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
        else:
            raise ValueError('Target changed; preserve it and pending move: ' + str(target))
    stage_corrupt = False
    if stage is not None and stage.exists() and not stage_valid:
        if allow_corrupt_unlinked_stage and not target.exists():
            stage_corrupt = True
        else:
            raise ValueError('Staged file changed; preserve it and pending move')
    if target.exists() and plan['target']['created']:
        owned = (stage is not None and stage.exists() and os.path.samefile(stage, target))
        owned = owned or (plan['target'].get('identity') is not None and plan['target'].get('identity') == identity(target))
        if not owned:
            raise ValueError('Target ownership conflict; preserve it and pending move')
    return before, after, target, stage, digest, stage_corrupt, target_partial_stat, partial_sources


def _make_target_callback(root, plan):
    def _record(created_id, in_progress, temp_path=None):
        plan['target']['identity'] = created_id
        plan['target']['copy_in_progress'] = bool(in_progress)
        if temp_path is None:
            plan['target'].pop('pub_temp', None)
        else:
            plan['target']['pub_temp'] = temp_path
        _write_plan(root, plan)
    return _record


def _make_source_callback(root, plan, source_entry):
    def _record(created_id, in_progress, temp_path=None):
        source_entry['restore_identity'] = created_id
        source_entry['restore_in_progress'] = bool(in_progress)
        if temp_path is None:
            source_entry.pop('restore_temp', None)
        else:
            source_entry['restore_temp'] = temp_path
        _write_plan(root, plan)
    return _record


def _unlink_owned_partial(file_path, donor_path, expected_id, expected_stat=None):
    if not file_path.exists():
        return
    if expected_id is None or donor_path is None or not donor_path.exists():
        raise ValueError('File ownership conflict; preserve it and pending move: ' + str(file_path))
    before = file_path.stat()
    before_sig = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
    if [before.st_dev, before.st_ino] != expected_id:
        raise ValueError('File ownership conflict; preserve it and pending move: ' + str(file_path))
    if expected_stat is not None and before_sig != expected_stat:
        raise ValueError('Partial file changed; preserve it and pending move: ' + str(file_path))
    if not _is_file_prefix(file_path, donor_path):
        raise ValueError('Partial file changed; preserve it and pending move: ' + str(file_path))
    after = file_path.stat()
    if before_sig != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
        raise ValueError('Partial file changed; preserve it and pending move: ' + str(file_path))
    file_path.unlink()


def _unlink_pub_temp_entry(temp_path, expected_id):
    if not temp_path:
        return
    tp = safe_path(temp_path)
    if tp.exists() and (expected_id is None or identity(tp) == expected_id):
        try:
            tp.unlink()
        except OSError:
            pass


def _cleanup_pub_temps(plan):
    _unlink_pub_temp_entry(plan['target'].get('pub_temp'), plan['target'].get('identity'))
    for source in plan['sources']:
        _unlink_pub_temp_entry(source.get('restore_temp'), source.get('restore_identity'))


def _complete(root, plan, decision):
    before, after, target, stage, digest, stage_corrupt, target_partial_stat, partial_sources = _preflight(
        root, plan, allow_corrupt_unlinked_stage=(decision == 'abort')
    )
    if decision == 'finish':
        if target_partial_stat is not None and target.exists():
            _unlink_owned_partial(target, stage, plan['target'].get('identity'), expected_stat=target_partial_stat)
            plan['target']['identity'] = None
            plan['target']['copy_in_progress'] = False
            _write_plan(root, plan)
        if not target.exists():
            if plan['target'].get('pub_temp'):
                _unlink_pub_temp_entry(plan['target'].get('pub_temp'), plan['target'].get('identity'))
                plan['target']['identity'] = None
                plan['target'].pop('pub_temp', None)
                _write_plan(root, plan)
            source = next(
                (safe_path(s['path']) for s in plan['sources']
                 if safe_path(s['path']).exists() and str(safe_path(s['path'])) not in partial_sources),
                None,
            )
            if source is None and (stage is None or not stage.exists()):
                raise ValueError('No matching bytes remain to finish material move')
            # A surviving stage may be the only bytes after an external deletion.
            source = source or stage
            try:
                publish_target(source, target, digest, copy=plan.get('mode') == 'copy', stage=stage,
                               on_target_created=_make_target_callback(root, plan))
            except UnsupportedAtomicMoveError as unsup:
                raise UnsupportedAtomicMoveError(
                    'Cannot atomically publish ' + str(target)
                    + ' because the filesystem supports neither hard links nor atomic no-replace rename; '
                    'the complete verified copy remains safely at ' + str(source)
                    + ' and the pending move journal is preserved—run move-recover --decision abort '
                    'to clean up the pending move without losing files'
                ) from unsup
        elif stage is not None and stage.exists() and not os.path.samefile(stage, target):
            # When target was published via hardlink fallback copy on non-hardlink FS,
            # samefile is False even though bytes match; verify recorded identity or copy mode.
            if file_hash(target) != digest:
                raise ValueError('Staging/target ownership conflict')
        plan['target']['identity'] = identity(target)
        plan['target']['copy_in_progress'] = False
        plan['target'].pop('pub_temp', None)
        _write_plan(root, plan)
        commit_registry(root, before, after)
        # Recheck the whole deletion set after publication; edits are never removed.
        _, _, _, _, _, _, _, partial_sources = _preflight(root, plan)
        removed = []
        for source in plan['sources']:
            p = safe_path(source['path'])
            if source['remove']:
                if str(p) in partial_sources and p.exists():
                    _unlink_owned_partial(p, target, source.get('restore_identity'), expected_stat=partial_sources[str(p)])
                    source['restore_identity'] = None
                    source['restore_in_progress'] = False
                    source.pop('restore_temp', None)
                    _write_plan(root, plan)
                    removed.append(source['path'])
                elif remove_source(source['path'], digest):
                    removed.append(source['path'])
    elif decision == 'abort':
        # Restore missing originals before reverting the registry or target. No
        # existing file is overwritten, including a user edit made after a crash.
        for source in plan['sources']:
            if not source['remove']:
                continue
            original = safe_path(source['path'])
            donor = (target if (target.exists() and target_partial_stat is None)
                     else (None if stage_corrupt else stage))
            if str(original) in partial_sources and original.exists():
                _unlink_owned_partial(original, donor, source.get('restore_identity'), expected_stat=partial_sources[str(original)])
                source['restore_identity'] = None
                source['restore_in_progress'] = False
                source.pop('restore_temp', None)
                _write_plan(root, plan)
            if not original.exists():
                if source.get('restore_temp'):
                    _unlink_pub_temp_entry(source.get('restore_temp'), source.get('restore_identity'))
                    source['restore_identity'] = None
                    source.pop('restore_temp', None)
                    _write_plan(root, plan)
                if donor is None or not donor.exists():
                    raise ValueError('No matching bytes remain to restore a moved source')
                original.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(donor, original)
                except OSError as exc:
                    if exc.errno not in (errno.EXDEV, errno.EPERM, errno.EOPNOTSUPP, errno.ENOTSUP):
                        raise
                    try:
                        _copy_exclusive_with_journal(donor, original, digest, on_state=_make_source_callback(root, plan, source))
                    except UnsupportedAtomicMoveError as unsup:
                        can_finish = target.exists() and target_partial_stat is None
                        recovery_hint = (
                            'run move-recover --decision finish to complete the move using the archived copy, '
                            'or manually copy the verified file from ' + str(donor) + ' back to ' + str(original)
                            + ' before re-running abort'
                            if can_finish else
                            'manually copy the verified file from ' + str(donor) + ' back to ' + str(original)
                            + ' before re-running abort or finish'
                        )
                        raise UnsupportedAtomicMoveError(
                            'Cannot atomically restore missing original ' + str(original)
                            + ' because the filesystem supports neither hard links nor atomic no-replace rename; '
                            'the original path currently has no file, the complete verified copy remains safely at '
                            + str(donor) + ', and the pending move journal is preserved—' + recovery_hint
                        ) from unsup
                if file_hash(original) != digest:
                    raise ValueError('Restored move source failed verification')
                source['restore_identity'] = None
                source['restore_in_progress'] = False
                source.pop('restore_temp', None)
                _write_plan(root, plan)
        commit_registry(root, after, before)
        if plan['target']['created'] and target.exists():
            if target_partial_stat is not None:
                _unlink_owned_partial(target, stage, plan['target'].get('identity'), expected_stat=target_partial_stat)
            else:
                remove_source(target, digest)
        removed = []
    else:
        raise ValueError('Choose finish or abort for move recovery')
    _cleanup_pub_temps(plan)
    if stage is not None and stage.exists():
        if stage_corrupt and decision == 'abort' and not target.exists():
            stage.unlink()
        else:
            remove_source(stage, digest)
    pending_path(root).unlink()
    return {'decision': decision, 'removed_sources': removed, 'recovered': True,
            'registry_sha256': records.digest(after if decision == 'finish' else before)}


def start_move(root, plan):
    check_pending(root)
    _validated_plan(root, plan)
    _preflight(root, plan)
    _write_plan(root, plan)  # persisted before creating target or removing any bytes
    # Keep the initial publication as a separate patch point for interruption tests.
    target = safe_path(plan['target']['path'])
    source = safe_path(plan['sources'][0]['path'])
    try:
        publish_target(source, target, plan['target']['sha256'],
                       copy=plan.get('mode') == 'copy', stage=plan.get('stage'),
                       on_target_created=_make_target_callback(root, plan))
    except UnsupportedAtomicMoveError:
        # Target was never created and materials.json is unchanged; roll back hidden stage
        # and move journal cleanly so originals stay intact and the course never locks up.
        if plan['target']['created'] and not target.exists():
            _cleanup_pub_temps(plan)
            stage_val = plan.get('stage')
            if stage_val is not None:
                stage_path = safe_path(stage_val)
                if stage_path.exists() and file_hash(stage_path) == plan['target']['sha256']:
                    try:
                        stage_path.unlink()
                    except OSError:
                        pass
            _, reg_path = records.target_path(root, 'materials.json')
            if reg_path.exists() and reg_path.read_bytes() == plan['registry_before'].encode('utf-8'):
                pending_path(root).unlink(missing_ok=True)
        raise
    if plan['target']['created'] and target.exists():
        plan['target']['identity'] = identity(target)
        plan['target']['copy_in_progress'] = False
        _write_plan(root, plan)
    return _complete(root, plan, 'finish')


def recover_moves(root, decision='finish'):
    root = safe_path(root)
    if decision not in ('finish', 'abort'):
        raise ValueError('Choose finish or abort for move recovery')
    with records.course_lock(root):
        path = pending_path(root)
        if not path.exists():
            return {'decision': decision, 'recovered': False, 'removed_sources': []}
        try:
            plan = json.loads(path.read_text(encoding='utf-8'))
        except (ValueError, UnicodeError) as exc:
            raise ValueError('Invalid material move journal; preserve it for explicit repair') from exc
        return _complete(root, plan, decision)
