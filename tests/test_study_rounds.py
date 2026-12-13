"""Temporary course integration tests for an explicit fresh start."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unittest
from urllib.parse import unquote

if __package__:
    from . import test_course_delivery as td, test_exam_statistics as exam, test_interactive_quiz as iq
else:
    import test_course_delivery as td, test_exam_statistics as exam, test_interactive_quiz as iq

delivery, files, records = td.delivery, td.files, td.records
rounds = delivery.rounds


class StudyRounds(unittest.TestCase):
    def setUp(self):
        t = self.course = td.CourseDeliveryTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.setup()
        self.home, self.base = t.home, t.root
        self.raw = Path(t.first['path'])
        t.output('current.md', '# 上次断点\n- 下一步：回到第九章\n## 待回访\n- 旧错题\n')
        t.output('study-plan.md', '# 上次计划\n## 待回访\n- 旧计划\n')

    def cli(self, *args):
        cmd = [sys.executable, '-B', str(td.SCRIPTS / 'course_delivery.py'), *map(str, args)]
        result = subprocess.run(cmd, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def restart(self, **kwargs):
        return Path(rounds.restart(self.home, **kwargs)['root'])

    def test_reopen_deliver_continue_reopen(self):
        t = self.course
        old = (self.base / 'current.md').read_bytes()
        result = self.cli('restart', '--course-home', self.home, '--pace', '标准大学步幅',
                          '--mode', '连续授课', '--preference', '保留英文术语')
        root = Path(result['root'])
        snapshot = self.cli('status', '--root', self.base)
        self.assertEqual(snapshot['root'], str(root))
        self.assertEqual(snapshot['round']['pace'], '标准大学步幅')
        self.assertIn('第一课', snapshot['next_step'])
        self.assertIn('标准大学步幅', str(snapshot['active_teaching_constraints']))
        self.assertFalse(snapshot['revisit_items'])
        self.assertNotIn('旧错题', (root / 'index.html').read_text())
        self.assertIn('第2轮', (root / 'index.html').read_text())
        self.assertIn(str(root.relative_to(self.home)), unquote((self.home / delivery.PORTAL).read_text()))
        with self.assertRaisesRegex(ValueError, 'Inactive'):
            t.output('current.md', '过期对话')
        with self.assertRaises(ValueError):
            rounds.restart(self.home, expected_round='original')
        spec = [{'path': 'lessons/L01.md', 'kind': 'lesson', 'freshness': 'new'}]
        run = t.begin('lesson', spec, allow_deferred_notes=True, material_ids=[t.first['id']])
        self.assertEqual(run['root'], str(root))
        records.write_record(root, 'lessons/L01.md', 'main', 'absent', '# 第一课\n讲解了位置与速率的物理意义。')
        records.write_record(root, 'current.md', 'main', files.sha_file(root / 'current.md'),
                             '# 本轮断点\n- 下一步：讨论瞬时速度\n- 续学链接：[刚讲过的定义](lessons/L01.md)\n')
        receipt = delivery.finish_course(root, run['run'])
        self.assertEqual(receipt['status'], 'verified_with_pending', receipt['errors'])
        state = self.cli('status', '--root', self.base)
        self.assertIn('瞬时速度', state['next_step'])
        self.assertTrue(state['deferred_notes'])
        self.assertNotEqual(root, self.restart())
        self.assertFalse(delivery.course_status(self.base)['deferred_notes'])
        with self.assertRaises(ValueError):
            records.read_record(root, 'current.md')
        self.assertEqual((self.base / 'current.md').read_bytes(), old)

    def test_chapter_then_return_to_untouched_main(self):
        for parent in (self.base, None):
            parent = parent or self.restart()
            before = (parent / 'current.md').read_bytes()
            child = self.restart(chapter='第三章')
            self.assertIn('第三章', delivery.course_status(self.base)['next_step'])
            with self.assertRaises(ValueError):
                self.restart(chapter='第四章')
            with self.assertRaises(ValueError):
                rounds.purge_archive(self.base, 'original' if parent == self.base else parent.name)
            result = self.cli('return-main', '--course-home', self.home)
            self.assertEqual(Path(result['root']), parent)
            self.assertEqual(Path(result['chapter_root']), child)
            self.assertEqual(delivery.course_status(self.base)['last_restudied_chapter'], '第三章')
            self.assertEqual((parent / 'current.md').read_bytes(), before)
            self.assertEqual(Path(delivery.course_status(self.base)['root']), parent)

    def test_deleted_output_directory_can_still_restart(self):
        shutil.rmtree(self.base)
        root = self.restart(course='SYNTHETIC', materials_root=self.course.materials)
        self.assertEqual(delivery.course_status(self.base)['root'], str(root))
        self.assertTrue(self.raw.is_file())

    def test_deleted_sources_never_imply_prior_mastery(self):
        shutil.rmtree(self.course.materials)
        root = self.restart()
        state = delivery.course_status(self.base)
        self.assertIn(self.course.first['id'], state['missing_material_ids'])
        self.assertIn('第一课', state['next_step'])
        (root / 'current.md').unlink()
        self.assertTrue(any('checkpoint' in w for w in delivery.course_status(self.base)['warnings']))
        self.assertFalse(delivery.course_status(self.base)['next_step'])
        (self.base / records.ROUND_POINTER).unlink()
        with self.assertRaisesRegex(ValueError, 'pointer'):
            delivery.course_status(self.base)

    def test_new_edition_and_unknown_course(self):
        for params in [dict(course='OTHER'), dict(edition='新版'), dict(material_ids=['other']),
                       dict(materials_root=self.base)]:
            with self.assertRaises(ValueError):
                self.restart(**params)
        new = self.home / '新教材'
        new.mkdir()
        (new / 'lecture.md').write_text('独立的本版来源。')
        root = self.restart(edition='新版', materials_root=new)
        reg = files.registry(root)[0]
        self.assertEqual(reg['entries'], [])
        self.assertEqual(reg['materials_access'], 'read_only')
        self.assertEqual(reg['materials_root'], str(new))
        self.assertNotIn(str(self.raw), (root / 'materials.json').read_text())
        spec = {'path': 'lessons/L01.md', 'kind': 'lesson', 'source_paths': [str(self.raw)]}
        with self.assertRaisesRegex(ValueError, 'outside the selected edition'):
            self.course.begin('lesson', [spec], allow_deferred_notes=True)
        spec['source_paths'] = [str(new / 'lecture.md')]
        self.assertEqual(self.course.begin('lesson', [spec], allow_deferred_notes=True)['root'], str(root))

    def test_old_sources_and_same_name_replacement(self):
        t = self.course
        self.restart()
        spec = {'path': 'lessons/L01.md', 'kind': 'lesson', 'freshness': 'new'}
        with self.assertRaisesRegex(ValueError, 'Declare'):
            t.begin('lesson', [spec], allow_deferred_notes=True)
        with self.assertRaisesRegex(ValueError, 'Archived'):
            t.begin('lesson', [dict(spec, source_paths=[str(self.base / 'current.md')])], allow_deferred_notes=True)
        self.raw.write_text('A different edition now occupies the same path.')
        with self.assertRaisesRegex(ValueError, 'material changed'):
            t.begin('lesson', [dict(spec, source_paths=[str(self.raw)])], allow_deferred_notes=True)

    def test_missing_resume_file_and_sibling_outputs(self):
        self.course.output('current.md', '# 断点\n- 下一步：看例题\n- 续学链接：[例题](lessons/L99.md)\n')
        self.assertEqual(delivery.course_status(self.base)['missing_resume_files'], ['lessons/L99.md'])
        sibling = self.home / '另一个课' / '学习产出' / 'notes'
        sibling.mkdir(parents=True)
        (sibling / 'C01.html').write_text('Foreign notes')
        self.assertFalse(delivery.collect_sources([self.home], self.base, self.course.materials))
        with self.assertRaisesRegex(ValueError, 'No new batch'):
            self.course.begin()

    def test_purge_preview_and_guarded_synthetic_deletion(self):
        unknown = self.base / 'lessons' / 'my-reference.pdf'
        unknown.parent.mkdir(exist_ok=True)
        unknown.write_bytes(b'keep')
        active = self.restart()
        before = rounds.purge_archive(self.base, 'original')
        self.assertFalse(before['removed'])
        self.assertIn('current.md', before['files'])
        self.assertNotIn('materials.json', before['files'])
        with self.assertRaises(ValueError):
            rounds.purge_archive(self.base, active.name)
        (self.base / 'current.md').write_text('external edit')
        with self.assertRaises(ValueError):
            rounds.purge_archive(self.base, 'original', before['digest'])
        updated = rounds.purge_archive(self.base, 'original')
        rounds.purge_archive(self.base, 'original', updated['digest'])
        self.assertEqual((self.base / 'current.md').read_text(), 'external edit')
        self.assertIn('current.md', updated['preserved'])
        self.assertFalse((self.base / 'study-plan.md').exists())
        for path in [self.raw, unknown, self.base / 'materials.json', active / 'current.md']:
            self.assertTrue(path.is_file(), path)
        self.assertEqual(delivery.course_status(self.base)['root'], str(active))

    def test_quiz_storage_version_and_feedback_scope(self):
        outputs = []
        for _ in range(2):
            root = self.restart()
            cmd = [sys.executable, '-B', str(iq.QUIZ_SCRIPT), '--input', '-', '--root', str(root),
                   '--path', 'quizzes/Q01.html', '--expected', 'absent']
            run = subprocess.run(cmd, input=json.dumps(iq.quiz_fixture()), text=True, capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            html = (root / 'quizzes/Q01.html').read_text()
            key = re.search(r'data-storage-key="([^"]+)"', html)[1]
            self.assertNotIn(str(self.home), key)
            outputs.append((key, json.loads(run.stdout)['content_version'], html))
        for a, b in zip(*outputs):
            self.assertNotEqual(a, b)
        ref = {'path': 'quizzes/Q01.html', 'quiz_version': outputs[0][1]}
        with self.assertRaises(ValueError):
            delivery._parse_question_refs(root, [ref])
        (root / ref['path']).write_text(outputs[0][2])
        with self.assertRaisesRegex(ValueError, 'current study round'):
            delivery._parse_question_refs(root, [ref])


class Boundaries(unittest.TestCase):
    def test_checkpoint_time_and_done_conflict(self):
        day = '## 2026-12-12 '
        self.assertNotIn('旧内容', files.active_checkpoint(day + '09:00 续学\n旧内容\n' + day + '10:30 重学\n本轮'))
        self.assertNotIn('旧内容', files.active_checkpoint(day + '#1 续学\n旧内容\n' + day + '#2 续学\n本轮'))
        states = {}
        files._scan_revisit_items('## 待回访\n- [x] 速度\n- [x] 力 <!-- review:R1 2026-12-12T09:00:00Z -->', states)
        files._scan_revisit_items('## 待回访\n- [ ] 速度\n- [ ] 受力 <!-- review:R1 2026-12-12T10:00:00Z -->', states)
        self.assertEqual([e['text'] for e in states.values() if e['status'] == 'pending'], ['受力'])

    def test_raw_formula_split_and_programs(self):
        for text in (r'方向 \uparrow', r'<span>\fr</span>ac{1}{2}', r'当 \lnot A', 'F_net = ma', 'E_kin = ½mv²'):
            self.assertTrue(delivery.math_text.student_issues(text), text)
        self.assertFalse(delivery.math_text.student_issues('F_net.md\n~~~python\nF_net = 3\n~~~'))
        page = delivery.math_text.StudentPage()
        with self.assertRaisesRegex(ValueError, 'LaTeX'):
            page.feed(r'<p>速度 <span>\fr</span>ac{1}{2}</p>')
            page.close()

    def test_paper_scope_and_duplicate_source(self):
        paper = exam.paper()
        with self.assertRaises(ValueError):
            exam.stats.analyze_paper(dict(paper, questions=[], scope_complete=True))
        exam.stats.analyze_paper(dict(paper, questions=[]))
        with self.assertRaisesRegex(ValueError, 'Duplicate paper source'):
            exam.stats.summarize({'papers': [paper, dict(paper, id='duplicate')]})
        exam.stats.summarize({'papers': [dict(paper, paper_locator='pp.1-3'),
                                         dict(paper, id='other', paper_locator='pp.4-6')]})
