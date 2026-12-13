"""Run against the native locking backend, plus simulated Windows error paths."""
import errno
import ntpath
import os
from pathlib import Path
import posixpath
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/study-planner/scripts'
sys.path.insert(0, str(SCRIPTS))
import course_delivery as delivery
import course_records as records


class RecordPlatform(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / '模拟课程'

    def test_native_contention_and_exception_release(self):
        command = [sys.executable, '-B', '-c',
                   "from pathlib import Path; import sys, course_records as r; "
                   "r.write_record(Path(sys.argv[1]),'current.md','main','absent','start',0)", str(self.root)]
        with self.assertRaisesRegex(RuntimeError, 'interrupted'):
            with records.course_lock(self.root):
                blocked = subprocess.run(command, cwd=SCRIPTS, capture_output=True, text=True, timeout=15)
                self.assertNotEqual(blocked.returncode, 0)
                self.assertIn('records busy', blocked.stderr)
                self.assertFalse((self.root / 'current.md').exists())
                raise RuntimeError('interrupted')
        subprocess.run(command, cwd=SCRIPTS, check=True, timeout=15)
        self.assertEqual(records.read_record(self.root, 'current.md')['content'], 'start')

    def test_snapshot_and_bundle_versions(self):
        updates = [dict(path=path, content='本课讲过，尚未作答。', expected='absent')
                   for path in ('current.md', 'lessons/第一课.md')]
        records.write_bundle(self.root, 'main', updates)
        paths = [entry['path'] for entry in updates]
        snapshot = records.read_records(self.root, paths)['records']
        self.assertEqual([entry['path'] for entry in snapshot], paths)
        with self.assertRaises(records.StaleVersionError):
            records.write_bundle(self.root, 'main', updates)
        self.assertEqual(records.read_records(self.root, paths)['records'], snapshot)

    def test_windows_backend_retries_contention_and_unlocks(self):
        backend = Mock(LK_NBLCK=2, LK_UNLCK=0)
        backend.locking.side_effect = [PermissionError(errno.EACCES, 'busy'), None, None]
        with patch.object(records, 'fcntl', None), patch.object(records, 'msvcrt', backend):
            with records.course_lock(self.root):
                pass
        self.assertEqual([c.args[1:] for c in backend.locking.call_args_list], [(2, 1), (2, 1), (0, 1)])

    def test_windows_timeout_never_unlocks_another_writer(self):
        backend = Mock(LK_NBLCK=2)
        with patch.object(records, 'fcntl', None), patch.object(records, 'msvcrt', backend):
            for code, error in [(errno.EACCES, ValueError), (errno.EBADF, OSError)]:
                backend.locking.reset_mock()
                backend.locking.side_effect = OSError(code, os.strerror(code))
                with self.assertRaises(error), records.course_lock(self.root, timeout=0):
                    self.fail('Entered without the required lock')
                self.assertEqual(backend.locking.call_count, 1)

    def test_local_href_normalization_preserves_windows_and_posix_roots(self):
        self.assertEqual(
            delivery._normalize_local_href(r'C:\Users\alice\Physics\学习产出', '../资料/lectures/ch1.pdf', path_mod=ntpath),
            r'C:\Users\alice\Physics\资料\lectures\ch1.pdf',
        )
        self.assertEqual(
            delivery._normalize_local_href(r'C:\Users\alice\Physics\学习产出\quizzes', '../notes/chapters/C01.html', path_mod=ntpath),
            r'C:\Users\alice\Physics\学习产出\notes\chapters\C01.html',
        )
        self.assertEqual(
            delivery._normalize_local_href('/course/学习产出/quizzes', '../notes/chapters/C01.html', path_mod=posixpath),
            '/course/学习产出/notes/chapters/C01.html',
        )
        for bad in ('', '/etc/passwd', r'notes\C01.html', 'D:evil.html'):
            with self.assertRaises(ValueError, msg=bad):
                delivery._normalize_local_href(r'C:\Users\alice\Physics\学习产出', bad, path_mod=ntpath)
