"""Synthetic move/recovery regressions; no live courses or installed Skill edits."""
import errno
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/study-planner/scripts/course_files.py'
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location('move_course_files', SCRIPT)
files = importlib.util.module_from_spec(spec)
spec.loader.exec_module(files)


@unittest.skipIf(files.records.fcntl is None, 'POSIX writing support required')
class CourseMovesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.root = self.base / 'records'
        self.materials = self.base / 'materials'
        self.external = self.base / 'supplied'
        self.external.mkdir()
        files.init_course(self.root, self.materials, 'SYNTHETIC-MOVES', [self.external])

    def source(self, relative='lecture.pdf', content=b'Synthetic lecture', inbox=False):
        path = (self.materials / 'inbox' if inbox else self.external) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def version(self):
        return files.sha_file(self.root / 'materials.json')

    def manifest(self):
        return json.loads((self.root / 'materials.json').read_text())

    def item(self, path, category='lectures', **extra):
        return dict(path=str(path), sha256=files.sha_file(path), category=category,
                    chapters=[{'chapter': 'C01', 'locator': 'pp.1-2'}],
                    inspection='Synthetic fixture read pp.1-2', **extra)

    def intake(self, path, category='lectures', mode='move', **extra):
        return files.import_material(self.root, self.item(path, category, **extra),
                                     self.version(), mode=mode)

    def crash_after(self, stage, source, category='lectures', **extra):
        """Use real process exit after a public move stage, bypassing Python cleanup."""
        code = '\n'.join([
            'import os, sys',
            'sys.path.insert(0, ' + repr(str(SCRIPT.parent)) + ')',
            'import course_files as files',
            'moves = files.course_moves',
            'original = getattr(moves, ' + repr(stage) + ')',
            'def interrupted(*args, **kwargs):',
            '    result = original(*args, **kwargs)',
            '    os._exit(77)',
            'setattr(moves, ' + repr(stage) + ', interrupted)',
            'files.import_material(' + repr(str(self.root)) + ', ' + repr(self.item(source, category, **extra)) +
            ', ' + repr(self.version()) + ')',
        ])
        result = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 77, result.stderr)
        self.assertTrue((self.root / files.MOVE_PENDING).exists())

    def test_default_external_and_inbox_materials_are_moved_after_verification(self):
        for inbox in (False, True):
            with self.subTest(inbox=inbox):
                source = self.source('inbox.pdf' if inbox else 'external.pdf', b'Input ' + bytes([inbox]), inbox)
                original_bytes = source.read_bytes()
                result = files.import_material(self.root, self.item(source), self.version())
                target = Path(result['path'])
                self.assertFalse(source.exists())
                self.assertEqual(target.read_bytes(), original_bytes)
                self.assertEqual(target.parent, self.materials / 'lectures')
                self.assertFalse((self.root / files.MOVE_PENDING).exists())
        scan = files.scan_course(self.root)
        self.assertFalse(scan['missing'])
        self.assertFalse(scan['added'])
        self.assertFalse(scan['duplicates'])

    def test_explicit_copy_preserves_external_and_inbox_sources(self):
        for inbox in (False, True):
            with self.subTest(inbox=inbox):
                source = self.source('copy-inbox.pdf' if inbox else 'copy-external.pdf',
                                     b'Copy ' + bytes([inbox]), inbox)
                before = source.read_bytes(), source.stat().st_mtime_ns
                result = self.intake(source, mode='copy')
                self.assertEqual((source.read_bytes(), source.stat().st_mtime_ns), before)
                self.assertEqual(Path(result['path']).read_bytes(), before[0])
                self.assertTrue(result['source_preserved'])
                self.assertFalse(result['inbox_consumed'])

    def test_canonical_reclassification_relocates_bytes_without_duplicate_version(self):
        first = self.intake(self.source())
        initial = Path(first['path'])
        second = self.intake(initial, 'revision', id=first['id'])
        target = Path(second['path'])
        self.assertFalse(initial.exists())
        self.assertEqual(target.parent, self.materials / 'revision')
        self.assertEqual(target.read_bytes(), b'Synthetic lecture')
        entry = self.manifest()['entries'][0]
        self.assertEqual(entry['id'], first['id'])
        self.assertEqual(entry.get('versions', []), [])
        self.assertFalse(files.scan_course(self.root)['duplicates'])
        version = self.version()
        self.intake(target, 'revision', id=first['id'])
        self.assertEqual(self.version(), version)
        self.assertEqual(list(self.materials.rglob('*.pdf')), [target])

    def test_legacy_identical_retained_category_copy_is_removed_without_new_version(self):
        first = self.intake(self.source())
        legacy = self.materials / 'revision/old-copy.pdf'
        legacy.write_bytes(Path(first['path']).read_bytes())
        data = self.manifest()
        data['entries'][0]['versions'] = [{'path': str(legacy), 'sha256': first['source_sha256']}]
        (self.root / 'materials.json').write_text(json.dumps(data))
        result = self.intake(Path(first['path']), id=first['id'])
        self.assertFalse(legacy.exists())
        self.assertTrue(Path(result['path']).exists())
        self.assertEqual(self.manifest()['entries'][0]['versions'], [])

    def test_new_bytes_keep_old_canonical_version_but_move_new_source(self):
        first = self.intake(self.source(content=b'Original revision'))
        replacement = self.source(content=b'Replacement revision')
        second = self.intake(replacement, id=first['id'])
        self.assertFalse(replacement.exists())
        self.assertNotEqual(first['path'], second['path'])
        self.assertEqual(Path(first['path']).read_bytes(), b'Original revision')
        self.assertEqual(Path(second['path']).read_bytes(), b'Replacement revision')
        self.assertEqual(self.manifest()['entries'][0]['versions'],
                         [{'path': first['path'], 'sha256': first['source_sha256']}])
        self.assertFalse(files.scan_course(self.root)['missing'])

    def test_same_name_collision_retains_unrelated_bytes_without_overwrite(self):
        first_source = self.source('first/same.pdf', b'First distinct source')
        second_source = self.source('second/same.pdf', b'Second distinct source')
        first = self.intake(first_source)
        second = self.intake(second_source)
        self.assertNotEqual(first['id'], second['id'])
        self.assertNotEqual(first['path'], second['path'])
        self.assertEqual(Path(first['path']).read_bytes(), b'First distinct source')
        self.assertEqual(Path(second['path']).read_bytes(), b'Second distinct source')
        self.assertFalse(first_source.exists())
        self.assertFalse(second_source.exists())
        self.assertEqual(len(self.manifest()['entries']), 2)

    def test_duplicate_source_is_consumed_without_an_extra_canonical_file(self):
        first = self.intake(self.source('first.pdf'))
        duplicate = self.source('duplicate.pdf')
        second = self.intake(duplicate)
        self.assertFalse(duplicate.exists())
        self.assertEqual(first['id'], second['id'])
        self.assertEqual(first['path'], second['path'])
        self.assertEqual(len(self.manifest()['entries']), 1)
        self.assertEqual(list(self.materials.rglob('*.pdf')), [Path(first['path'])])

    def test_cross_filesystem_link_failure_falls_back_to_verified_move(self):
        source = self.source()
        original_link = files.course_moves.os.link
        def cross_device_source_link(src, dst, *args, **kwargs):
            if Path(src) == source:
                raise OSError(errno.EXDEV, 'Synthetic cross-device link')
            return original_link(src, dst, *args, **kwargs)
        with patch.object(files.course_moves.os, 'link', cross_device_source_link):
            result = self.intake(source)
        self.assertFalse(source.exists())
        self.assertEqual(Path(result['path']).read_bytes(), b'Synthetic lecture')
        self.assertFalse((self.root / files.MOVE_PENDING).exists())

    def test_stale_registry_or_inspected_source_does_not_move_any_bytes(self):
        first = self.source('first.pdf', b'First')
        stale = self.version()
        self.intake(first)
        source = self.source('second.pdf', b'Second')
        item = self.item(source)
        with self.assertRaisesRegex(ValueError, 'Stale'):
            files.import_material(self.root, item, stale)
        self.assertTrue(source.exists())
        self.assertFalse((self.materials / 'lectures/second.pdf').exists())
        source.write_bytes(b'Changed after inspection')
        with self.assertRaises(ValueError):
            files.import_material(self.root, item, self.version())
        self.assertEqual(source.read_bytes(), b'Changed after inspection')
        self.assertFalse((self.root / files.MOVE_PENDING).exists())

    def test_real_interruption_after_publish_blocks_consumers_then_finish_moves_source(self):
        source = self.source()
        self.crash_after('publish_target', source)
        self.assertTrue(source.exists())
        for operation in (lambda: files.registry(self.root), lambda: files.scan_course(self.root)):
            with self.assertRaises(ValueError):
                operation()
        files.recover_moves(self.root, 'finish')
        self.assertFalse(source.exists())
        entry = self.manifest()['entries'][0]
        self.assertEqual(Path(entry['path']).read_bytes(), b'Synthetic lecture')
        self.assertFalse((self.root / files.MOVE_PENDING).exists())
        self.assertFalse(files.scan_course(self.root)['missing'])

    def test_real_interruption_after_source_removal_can_abort_and_restore_bytes(self):
        source = self.source()
        before = (self.root / 'materials.json').read_bytes()
        self.crash_after('remove_source', source)
        self.assertFalse(source.exists())
        files.recover_moves(self.root, 'abort')
        self.assertEqual(source.read_bytes(), b'Synthetic lecture')
        self.assertEqual((self.root / 'materials.json').read_bytes(), before)
        self.assertFalse(list((self.materials / 'lectures').glob('*.pdf')))
        self.assertFalse((self.root / files.MOVE_PENDING).exists())

    def test_recovery_never_deletes_source_edited_after_interruption(self):
        source = self.source()
        self.crash_after('commit_registry', source)
        source.write_bytes(b'Human edit after interruption')
        with self.assertRaises(ValueError):
            files.recover_moves(self.root, 'finish')
        self.assertEqual(source.read_bytes(), b'Human edit after interruption')
        self.assertTrue((self.root / files.MOVE_PENDING).exists())

    def test_recovery_never_overwrites_changed_target(self):
        source = self.source()
        self.crash_after('publish_target', source)
        target = self.materials / 'lectures/lecture.pdf'
        target.unlink()  # User replacement has an independent inode.
        target.write_bytes(b'Human edit in archive')
        with self.assertRaises(ValueError):
            files.recover_moves(self.root, 'finish')
        self.assertEqual(source.read_bytes(), b'Synthetic lecture')
        self.assertEqual(target.read_bytes(), b'Human edit in archive')
        self.assertTrue((self.root / files.MOVE_PENDING).exists())

    def test_corrupt_unlinked_stage_recovers_via_abort_and_hardlink_fallback_publishes(self):
        source = self.source('copy-interrupted.pdf', b'Full valid lecture bytes')
        self.crash_after('publish_target', source)
        plan_path = self.root / files.MOVE_PENDING
        plan = json.loads(plan_path.read_text(encoding='utf-8'))
        target = Path(plan['target']['path'])
        stage = Path(plan['stage'])
        # Simulate an interrupted partial copy (distinct inode) before target existed.
        if target.exists():
            target.unlink()
        if stage.exists():
            stage.unlink()
        stage.write_bytes(b'partial')
        res = files.recover_moves(self.root, 'abort')
        self.assertTrue(res['recovered'])
        self.assertFalse(plan_path.exists())
        self.assertFalse(stage.exists())
        self.assertEqual(source.read_bytes(), b'Full valid lecture bytes')

        # Simulate a filesystem without hardlink support (EPERM on os.link).
        source2 = self.source('exfat-lec.pdf', b'Cross-fs bytes')
        import errno
        with patch.object(files.course_moves.os, 'link', side_effect=OSError(errno.EPERM, 'Operation not permitted')):
            _, sha = files.registry(self.root)
            imp = files.import_material(self.root, {
                'path': str(source2), 'sha256': files.sha_file(source2),
                'category': 'lectures', 'chapters': [{'chapter': 'C01', 'locator': 'p1'}], 'inspection': 'test',
            }, sha)
        self.assertEqual(Path(imp['path']).read_bytes(), b'Cross-fs bytes')
        self.assertFalse(source2.exists())

    def test_non_hardlink_concurrent_file_exists_preserves_other_file_and_recovers_mid_and_post_copy_crashes(self):
        # 1) Another process creates target right before open('xb'): FileExistsError must NEVER unlink their file.
        source1 = self.source('race-target.pdf', b'Incoming lecture bytes')
        target1 = self.materials / 'lectures' / 'race-target.pdf'

        def race_link(src, dst):
            if Path(dst) == target1:
                target1.write_bytes(b'Another process file')
            raise OSError(errno.EPERM, 'Operation not permitted')

        with patch.object(files.course_moves.os, 'link', side_effect=race_link):
            with self.assertRaises(FileExistsError):
                files.import_material(self.root, self.item(source1), self.version())
        self.assertEqual(target1.read_bytes(), b'Another process file')
        self.assertEqual(source1.read_bytes(), b'Incoming lecture bytes')
        # Clean up pending move cleanly via abort while preserving the other process's target file.
        # (Unowned target triggers ownership conflict, preserving both files.)
        with self.assertRaisesRegex(ValueError, 'Target changed|Target ownership conflict'):
            files.recover_moves(self.root, 'abort')
        self.assertEqual(target1.read_bytes(), b'Another process file')
        target1.unlink()
        self.assertTrue(files.recover_moves(self.root, 'abort')['recovered'])

        # 2) Primary non-hardlink path (atomic RENAME_EXCL): mid-copy crash stages in hidden temp
        #    without ever leaving partial bytes at target, and recovers cleanly via BOTH abort and finish.
        for decision in ('abort', 'finish'):
            with self.subTest(primary_mid_copy_decision=decision):
                src = self.source(f'mid-{decision}.pdf', b'Complete 32-byte lecture payload')
                code = '\n'.join([
                    'import errno, os, shutil, sys',
                    'sys.path.insert(0, ' + repr(str(SCRIPT.parent)) + ')',
                    'import course_files as files',
                    'moves = files.course_moves',
                    'moves.os.link = lambda s, d: (_ for _ in ()).throw(OSError(errno.EPERM, "no link"))',
                    'real_copy = shutil.copyfileobj',
                    'calls = {"n": 0}',
                    'def crash_on_target_copy(src_f, dst_f, length=1024*1024):',
                    '    calls["n"] += 1',
                    '    if calls["n"] == 2:',
                    '        dst_f.write(src_f.read(8))',
                    '        dst_f.flush()',
                    '        os.fsync(dst_f.fileno())',
                    '        os._exit(77)',
                    '    return real_copy(src_f, dst_f, length)',
                    'shutil.copyfileobj = crash_on_target_copy',
                    'files.import_material(' + repr(str(self.root)) + ', ' + repr(self.item(src)) + ', ' + repr(self.version()) + ')',
                ])
                proc = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True)
                self.assertEqual(proc.returncode, 77, proc.stderr)
                plan = json.loads((self.root / files.MOVE_PENDING).read_text(encoding='utf-8'))
                target = Path(plan['target']['path'])
                self.assertFalse(target.exists())
                with patch.object(files.course_moves.os, 'link', side_effect=OSError(errno.EPERM, 'no link')):
                    res = files.recover_moves(self.root, decision)
                self.assertTrue(res['recovered'])
                self.assertFalse((self.root / files.MOVE_PENDING).exists())
                if decision == 'abort':
                    self.assertFalse(target.exists())
                    self.assertEqual(src.read_bytes(), b'Complete 32-byte lecture payload')
                else:
                    self.assertEqual(target.read_bytes(), b'Complete 32-byte lecture payload')
                    self.assertFalse(src.exists())

        # 3) Post-copy hard crash right after publish_target returns on non-hardlink FS recovers via BOTH abort and finish.
        for decision in ('abort', 'finish'):
            with self.subTest(post_copy_decision=decision):
                src = self.source(f'post-{decision}.pdf', b'Full post-copy lecture bytes')
                code = '\n'.join([
                    'import errno, os, sys',
                    'sys.path.insert(0, ' + repr(str(SCRIPT.parent)) + ')',
                    'import course_files as files',
                    'moves = files.course_moves',
                    'moves.os.link = lambda s, d: (_ for _ in ()).throw(OSError(errno.EPERM, "no link"))',
                    'orig_pub = moves.publish_target',
                    'def crash_after_pub(*args, **kwargs):',
                    '    orig_pub(*args, **kwargs)',
                    '    os._exit(77)',
                    'moves.publish_target = crash_after_pub',
                    'files.import_material(' + repr(str(self.root)) + ', ' + repr(self.item(src)) + ', ' + repr(self.version()) + ')',
                ])
                proc = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True)
                self.assertEqual(proc.returncode, 77, proc.stderr)
                plan = json.loads((self.root / files.MOVE_PENDING).read_text(encoding='utf-8'))
                target = Path(plan['target']['path'])
                self.assertEqual(target.read_bytes(), b'Full post-copy lecture bytes')
                self.assertIsNotNone(plan['target'].get('identity'))
                with patch.object(files.course_moves.os, 'link', side_effect=OSError(errno.EPERM, 'no link')):
                    res = files.recover_moves(self.root, decision)
                self.assertTrue(res['recovered'])
                if decision == 'abort':
                    self.assertFalse(target.exists())
                    self.assertEqual(src.read_bytes(), b'Full post-copy lecture bytes')
                else:
                    self.assertEqual(target.read_bytes(), b'Full post-copy lecture bytes')
                    self.assertFalse(src.exists())

    def test_non_hardlink_pre_create_zero_byte_user_file_and_in_place_partial_edit_are_never_deleted(self):
        # 1) Crash after journal is written (before target exists), then ANOTHER process creates
        #    an empty 0-byte file at target: BOTH abort and finish MUST preserve the 0-byte user file!
        src0 = self.source('zero-conflict.pdf', b'Full bytes for zero-byte test')
        code_pre = '\n'.join([
            'import errno, os, sys',
            'sys.path.insert(0, ' + repr(str(SCRIPT.parent)) + ')',
            'import course_files as files',
            'moves = files.course_moves',
            'moves.os.link = lambda s, d: (_ for _ in ()).throw(OSError(errno.EPERM, "no link"))',
            'moves._atomic_rename_noreplace = lambda s, d: os._exit(77)',
            'files.import_material(' + repr(str(self.root)) + ', ' + repr(self.item(src0)) + ', ' + repr(self.version()) + ')',
        ])
        proc = subprocess.run([sys.executable, '-B', '-c', code_pre], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 77, proc.stderr)
        plan0 = json.loads((self.root / files.MOVE_PENDING).read_text(encoding='utf-8'))
        target0 = Path(plan0['target']['path'])
        pub_temp0 = Path(plan0['target']['pub_temp'])
        self.assertTrue(pub_temp0.exists())
        self.assertFalse(target0.exists())
        # Another process creates a 0-byte file at target.
        target0.write_bytes(b'')
        for decision in ('abort', 'finish'):
            with self.assertRaisesRegex(ValueError, 'Target changed|Target ownership conflict'):
                files.recover_moves(self.root, decision)
            self.assertTrue(target0.exists())
            self.assertEqual(target0.read_bytes(), b'')
        # Once the external 0-byte file is removed by the user, recovery finishes cleanly and removes pub_temp.
        target0.unlink()
        with patch.object(files.course_moves.os, 'link', side_effect=OSError(errno.EPERM, 'no link')):
            res0 = files.recover_moves(self.root, 'finish')
        self.assertTrue(res0['recovered'])
        self.assertFalse(pub_temp0.exists())
        self.assertEqual(target0.read_bytes(), b'Full bytes for zero-byte test')

        # 2) Same 0-byte concurrent user file test when journal has identity=None (simulated crash right after _write_plan).
        src0b = self.source('zero-noid.pdf', b'Full bytes for no-identity zero test')
        self.crash_after('_write_plan', src0b)
        plan0b = json.loads((self.root / files.MOVE_PENDING).read_text(encoding='utf-8'))
        target0b = Path(plan0b['target']['path'])
        target0b.parent.mkdir(parents=True, exist_ok=True)
        target0b.write_bytes(b'')
        for decision in ('abort', 'finish'):
            with self.assertRaisesRegex(ValueError, 'Target changed|Target ownership conflict'):
                files.recover_moves(self.root, decision)
            self.assertTrue(target0b.exists())
            self.assertEqual(target0b.read_bytes(), b'')
        target0b.unlink()
        self.assertTrue(files.recover_moves(self.root, 'abort')['recovered'])
        self.assertEqual(src0b.read_bytes(), b'Full bytes for no-identity zero test')

        # 3) Filesystem lacking BOTH os.link AND atomic no-replace rename fails safely BEFORE
        #    creating target: original stays intact, no target/stage/temp/pending lock left behind.
        payload_unsup = b'Unsupported FS must preserve original cleanly'
        src_unsup = self.source('unsupported-fs.pdf', payload_unsup)
        target_unsup = self.materials / 'lectures' / 'unsupported-fs.pdf'
        with patch.object(files.course_moves.os, 'link', side_effect=OSError(errno.EPERM, 'no link')), \
                patch.object(files.course_moves, '_atomic_rename_noreplace',
                             side_effect=OSError(errno.ENOSYS, 'no noreplace')):
            with self.assertRaisesRegex(ValueError, 'neither hard links nor atomic no-replace rename'):
                files.import_material(self.root, self.item(src_unsup), self.version())
        self.assertFalse(target_unsup.exists())
        self.assertEqual(src_unsup.read_bytes(), payload_unsup)
        self.assertFalse((self.root / files.MOVE_PENDING).exists())
        self.assertEqual(list((self.materials / 'lectures').glob('.intake-*')), [])
        # Course remains unlocked and usable immediately.
        self.assertFalse(files.recover_moves(self.root, 'abort')['recovered'])

        # 3a) Aborting a historical move whose original was already removed on a filesystem lacking
        #     BOTH os.link AND atomic no-replace rename MUST NOT claim originals are untouched:
        #     it must name the verified archived copy path and guide move-recover --decision finish!
        payload_abort_unsup = b'Historical move bytes waiting in archived target'
        src_au = self.source('abort-unsup.pdf', payload_abort_unsup)
        self.crash_after('commit_registry', src_au)
        plan_au = json.loads((self.root / files.MOVE_PENDING).read_text(encoding='utf-8'))
        target_au = Path(plan_au['target']['path'])
        src_au.unlink()
        self.assertFalse(src_au.exists())
        self.assertEqual(target_au.read_bytes(), payload_abort_unsup)
        with patch.object(files.course_moves.os, 'link', side_effect=OSError(errno.EPERM, 'no link')), \
                patch.object(files.course_moves, '_atomic_rename_noreplace',
                             side_effect=OSError(errno.ENOSYS, 'no noreplace')):
            with self.assertRaises(ValueError) as ctx:
                files.recover_moves(self.root, 'abort')
            msg = str(ctx.exception)
            self.assertNotIn('originals are preserved untouched', msg)
            self.assertIn(str(target_au), msg)
            self.assertIn(str(src_au), msg)
            self.assertIn('move-recover --decision finish', msg)
            # Pending journal and verified archived copy remain intact, and finish resolves cleanly!
            self.assertTrue((self.root / files.MOVE_PENDING).exists())
            self.assertEqual(target_au.read_bytes(), payload_abort_unsup)
            done_au = files.recover_moves(self.root, 'finish')
        self.assertTrue(done_au['recovered'])
        self.assertFalse((self.root / files.MOVE_PENDING).exists())
        self.assertEqual(target_au.read_bytes(), payload_abort_unsup)

        # 3b) Backward-compatible legacy partial-journal recovery: if an existing pending journal
        #     records copy_in_progress=True with a known target inode, recovery cleans it up ONLY
        #     if untouched; an in-place same-inode user edit AFTER _preflight MUST be preserved!
        for decision, edit_bytes in (('abort', b'USER-EDITED-SAME-INODE'), ('finish', b'Comp')):
            with self.subTest(post_preflight_inplace_edit=(decision, edit_bytes)):
                payload = f'Complete in-place edit payload bytes for {decision}'.encode('utf-8')
                src = self.source(f'inplace-{decision}.pdf', payload)
                self.crash_after('publish_target', src)
                plan = json.loads((self.root / files.MOVE_PENDING).read_text(encoding='utf-8'))
                target = Path(plan['target']['path'])
                # Replace linked target with an independent partial copy matching a legacy journal.
                target.unlink()
                target.write_bytes(payload[:8])
                plan['target']['identity'] = files.course_moves.identity(target)
                plan['target']['copy_in_progress'] = True
                (self.root / files.MOVE_PENDING).write_text(json.dumps(plan, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
                orig_ino = target.stat().st_ino
                real_preflight = files.course_moves._preflight

                def edit_in_place_after_preflight(*args, **kwargs):
                    out = real_preflight(*args, **kwargs)
                    with target.open('r+b') as fh:
                        fh.seek(0)
                        fh.write(edit_bytes)
                        fh.truncate(len(edit_bytes))
                    self.assertEqual(target.stat().st_ino, orig_ino)
                    return out

                with patch.object(files.course_moves, '_preflight', side_effect=edit_in_place_after_preflight):
                    with self.assertRaisesRegex(ValueError, 'Partial file changed'):
                        files.recover_moves(self.root, decision)
                self.assertTrue(target.exists())
                self.assertEqual(target.read_bytes(), edit_bytes)
                target.unlink()
                self.assertTrue(files.recover_moves(self.root, 'abort')['recovered'])

        # 4) Hard crash right before atomic rename while restoring a deleted original during abort
        #    on a non-hardlink FS recovers cleanly via BOTH abort and finish, leaving zero orphan temps.
        for decision in ('abort', 'finish'):
            with self.subTest(abort_mid_restore=decision):
                payload = f'Full bytes for abort restore primary {decision}'.encode('utf-8')
                src = self.source(f'restore-primary-{decision}.pdf', payload)
                self.crash_after('commit_registry', src)
                src.unlink()
                code = '\n'.join([
                    'import errno, os, sys',
                    'sys.path.insert(0, ' + repr(str(SCRIPT.parent)) + ')',
                    'import course_files as files',
                    'moves = files.course_moves',
                    'moves.os.link = lambda s, d: (_ for _ in ()).throw(OSError(errno.EPERM, "no link"))',
                    'moves._atomic_rename_noreplace = lambda s, d: os._exit(77)',
                    'files.recover_moves(' + repr(str(self.root)) + ', "abort")',
                ])
                proc = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True)
                self.assertEqual(proc.returncode, 77, proc.stderr)
                plan = json.loads((self.root / files.MOVE_PENDING).read_text(encoding='utf-8'))
                target = Path(plan['target']['path'])
                self.assertFalse(src.exists())
                restore_tmp = Path(plan['sources'][0]['restore_temp'])
                self.assertTrue(restore_tmp.exists())
                with patch.object(files.course_moves.os, 'link', side_effect=OSError(errno.EPERM, 'no link')):
                    res = files.recover_moves(self.root, decision)
                self.assertTrue(res['recovered'])
                self.assertFalse((self.root / files.MOVE_PENDING).exists())
                self.assertFalse(restore_tmp.exists())
                if decision == 'abort':
                    self.assertEqual(src.read_bytes(), payload)
                    self.assertFalse(target.exists())
                else:
                    self.assertEqual(target.read_bytes(), payload)
                    self.assertFalse(src.exists())


if __name__ == '__main__':
    unittest.main()
