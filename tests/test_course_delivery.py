"""Task-scoped delivery checks, using real temporary files and helper CLI calls."""
from html import unescape
import importlib.util
import json
from pathlib import Path
import posixpath
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import quote, unquote

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/study-planner/scripts'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('delivery_tests_module', SCRIPTS / 'course_delivery.py')
delivery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(delivery)
files = delivery.files
records = delivery.records


class CourseDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.home = self.base / 'Visible-course'
        self.home.mkdir()
        self.root = self.home / '学习产出'
        self.materials = self.home / '资料'
        self.source = self.home / 'lecture.md'
        self.source.write_text('Synthetic Chapter 1 lecture: a contextual source, not learner data.')
        self.captions = self.home / 'L01.srt'
        self.captions.write_text('1\n00:00:01,000 --> 00:00:02,000\nSynthetic teacher transcript.\n')

    def begin(self, activity='setup', expected=None, **extra):
        request = dict(extra)
        if expected is not None:
            request['expected'] = expected
        return delivery.begin_course(self.home, activity=activity, request=request, course_id='SYNTHETIC')

    def move(self, source, category='lectures'):
        item = {'path': str(source), 'sha256': files.sha_file(source), 'category': category,
                'chapters': [{'chapter': 'C01', 'locator': 'Section 1 / cue 1'}],
                'inspection': 'Synthetic source actually inspected.'}
        return files.import_material(self.root, item, files.sha_file(self.root / 'materials.json'))

    def core(self):
        for p in delivery.SETUP_FILES:
            records.write_record(self.root, p, 'main', records.read_record(self.root, p)['sha256'],
                                 '# Synthetic ' + p + '\nActual fixture scope: first chapter, no student answers.')

    def output(self, path, text='Synthetic substantive saved artifact for current task.'):
        role = 'notes' if path.startswith('notes/') else 'questions' if path.startswith('questions/') else 'analyst' if path.startswith('exam/') else 'main'
        records.write_record(self.root, path, role, records.read_record(self.root, path)['sha256'], text)

    def setup(self):
        run = self.begin()
        self.assertEqual(run['supplied_files'], 2)
        self.first = self.move(self.source)
        self.move(self.captions, 'transcripts')
        self.core()
        result = delivery.finish_course(self.root, run['run'])
        self.assertFalse(result['errors'], result)
        return result

    def notes_expectation(self, freshness='changed'):
        return [{'path': 'notes/chapters/C01.html', 'kind': 'notes', 'freshness': freshness,
                 'source_paths': [self.first['path']]}]

    def test_setup_fails_for_unmoved_batch_and_records_failure_then_repair_passes(self):
        run = self.begin()
        self.core()
        failure = delivery.finish_course(self.root, run['run'])
        self.assertEqual(failure['status'], 'incomplete')
        self.assertTrue(self.source.exists())
        self.assertIn('尚未完成', (self.root / 'delivery.md').read_text())
        self.move(self.source)
        self.move(self.captions, 'transcripts')
        result = delivery.finish_course(self.root, run['run'])
        self.assertEqual(result['status'], 'verified')
        self.assertEqual(result['moved_count'], 2)
        self.assertFalse(self.source.exists())
        self.assertTrue((self.home / delivery.PORTAL).is_file())
        self.assertIn('delivery.md', (self.home / delivery.PORTAL).read_text())
        self.assertIn(str(self.materials / 'inbox'), (self.root / 'index.md').read_text())
        self.assertIn('materials-index.md', [p.name for p in self.root.iterdir()])
        self.assertIn('C01', (self.root / 'materials-index.md').read_text())

    def exam_tag(self, *entries):
        payload = [{'id': e['id'], 'sha256': files.sha_file(e['path'])} for e in entries]
        return '<!-- exam-materials: ' + json.dumps(payload, ensure_ascii=False) + ' -->\n'

    def test_question_batch_handoff_announces_required_analysis_before_finish(self):
        run = self.begin()
        self.move(self.source)
        ex = self.move(self.captions, 'exercises')
        self.core()
        handoff = delivery.verify_course(self.root, run['run'], materials_only=True)
        self.assertEqual(handoff['status'], 'verified')
        self.assertEqual(handoff['required_handoffs'][0]['module'], 'exam-analysis')
        self.assertEqual(delivery.finish_course(self.root, run['run'])['status'], 'incomplete')
        self.output('exam/brief.md', self.exam_tag(ex) + 'Teacher tutorial: inspected bounded scope, not formal exam evidence.')
        self.output('exam/profile.md', self.exam_tag(ex) + 'Internal source anchors and required ability chain of this tutorial.')
        self.assertEqual(delivery.finish_course(self.root, run['run'])['status'], 'verified')

    def test_material_handoff_can_verify_before_teaching_or_analysis_outputs(self):
        run = self.begin()
        self.move(self.source)
        self.move(self.captions, 'transcripts')
        report = delivery.verify_course(self.root, run['run'], materials_only=True)
        self.assertEqual(report['status'], 'verified')
        self.assertEqual(report['verification_phase'], 'material_handoff')
        self.assertEqual(report['artifacts_checked'], [])
        self.assertTrue((self.root / 'materials-index.md').exists())
        self.assertIn('C01', (self.root / 'materials-index.md').read_text())
        self.assertFalse((self.root / 'lessons').exists())
        self.assertEqual(delivery.finish_course(self.root, run['run'])['status'], 'incomplete')

    def test_existing_stale_note_does_not_count_as_current_changed_output(self):
        self.setup()
        self.output('notes/chapters/C01.html', '<html><main>Previous saved chapter.</main></html>')
        run = self.begin('notes', self.notes_expectation())
        old = delivery.finish_course(self.root, run['run'])
        self.assertEqual(old['status'], 'incomplete')
        self.assertTrue(any('not updated' in e for e in old['errors']))
        self.output('notes/chapters/C01.html', '<html><main>New context and derivation for this task.</main></html>')
        current = delivery.finish_course(self.root, run['run'])
        self.assertEqual(current['status'], 'verified', current)
        self.assertIn('notes/chapters/C01.html', (self.root / 'index.html').read_text())
        self.assertEqual(delivery.finish_course(self.root, run['run'])['status'], 'verified')

    def test_ordinary_notes_check_hashes_only_current_source_and_outputs(self):
        self.setup()
        unrelated = self.materials / 'textbooks/large-book.txt'
        unrelated.write_text('Unrelated old source must not be rehashed')
        real_hash = files.sha_file
        def bounded(path):
            self.assertNotEqual(Path(path), unrelated, 'Ordinary task rehashed unrelated material')
            return real_hash(path)
        with patch.object(files, 'scan_course', side_effect=AssertionError('Full scan forbidden')):
            with patch.object(files, 'sha_file', side_effect=bounded):
                run = self.begin('notes', self.notes_expectation(), material_ids=[self.first['id']])
                self.output('notes/chapters/C01.html', '<html><main>Current task notes.</main></html>')
                result = delivery.finish_course(self.root, run['run'])
        self.assertEqual(result['status'], 'verified', result)
        self.assertEqual(result['checked_supplied_files'], 0)

    def test_inbox_intake_is_bounded_and_new_file_is_moved(self):
        self.setup()
        incoming = self.materials / 'inbox/L02.srt'
        incoming.write_text('Synthetic new cue for lesson two.')
        run = self.begin('intake')
        self.assertEqual(run['supplied_files'], 1)
        self.move(incoming, 'transcripts')
        result = delivery.finish_course(self.root, run['run'])
        self.assertEqual(result['status'], 'verified', result)
        self.assertEqual(result['moved_count'], 1)

    def test_reuse_requires_a_prior_verified_artifact_and_unchanged_dependencies(self):
        self.setup()
        run = self.begin('notes', self.notes_expectation())
        self.output('notes/chapters/C01.html', '<html><main>Verified chapter body.</main></html>')
        self.assertEqual(delivery.finish_course(self.root, run['run'])['status'], 'verified')
        rerun = self.begin('notes', self.notes_expectation('reuse'))
        self.assertEqual(delivery.finish_course(self.root, rerun['run'])['status'], 'verified')
        source = Path(self.first['path'])
        source.write_text('Source materially changed after prior verified note')
        newrun = self.begin('notes', self.notes_expectation('reuse'))
        result = delivery.finish_course(self.root, newrun['run'])
        self.assertEqual(result['status'], 'incomplete')
        self.assertTrue(any('Reuse' in e for e in result['errors']))

    def test_missing_outputs_are_not_replaced_with_placeholder_success(self):
        self.setup()
        run = self.begin('notes', self.notes_expectation())
        failure = delivery.finish_course(self.root, run['run'])
        self.assertEqual(failure['status'], 'incomplete')
        self.assertIn('notes/chapters/C01.html', str(failure['errors']))
        self.output('notes/chapters/C01.html', 'TODO')
        self.assertEqual(delivery.finish_course(self.root, run['run'])['status'], 'incomplete')

    def test_practice_requires_paired_author_solution_but_hides_solution_link(self):
        self.setup()
        with self.assertRaisesRegex(ValueError, 'solution'):
            self.begin('practice', [{'path': 'questions/prompts/P01.md', 'kind': 'prompt'}])
        run = self.begin('practice', [{'path': 'questions/prompts/P01.md', 'kind': 'prompt'},
                                     {'path': 'questions/solutions/P01.md', 'kind': 'solution'}])
        self.output('questions/prompts/P01.md', 'Synthetic independent question with complete conditions.')
        self.output('questions/solutions/P01.md', 'Synthetic private author solution, not student evidence.')
        self.output('current.md', 'P01 assigned but unanswered; no learner outcome inferred.')
        result = delivery.finish_course(self.root, run['run'])
        self.assertEqual(result['status'], 'verified', result)
        for p in ['index.html', 'delivery.md']:
            self.assertNotIn('questions/solutions/P01.md', (self.root / p).read_text())

    def test_analysis_delivery_requires_detail_and_visible_brief(self):
        self.setup()
        run = self.begin('analysis', [{'path': 'exam/brief.md', 'kind': 'analysis_brief'},
                                     {'path': 'exam/profile.md', 'kind': 'analysis_detail'}])
        self.output('exam/profile.md', 'Synthetic detailed bounded analysis of a single teacher question.')
        self.assertEqual(delivery.finish_course(self.root, run['run'])['status'], 'incomplete')
        self.output('exam/brief.md', 'Synthetic analyzed scope, topic and ability requirements; no predictions.')
        result = delivery.finish_course(self.root, run['run'])
        self.assertEqual(result['status'], 'verified', result)
        self.assertIn('exam/brief.md', (self.root / 'index.html').read_text())
        self.assertNotIn('exam/profile.md', (self.root / 'index.html').read_text())

    def test_manual_portal_edit_is_preserved(self):
        self.setup()
        run = self.begin('notes', self.notes_expectation())
        self.output('notes/chapters/C01.html', '<html><main>New chapter content.</main></html>')
        (self.home / delivery.PORTAL).write_text('Manual entry edit')
        result = delivery.finish_course(self.root, run['run'])
        self.assertEqual(result['status'], 'incomplete')
        self.assertEqual((self.home / delivery.PORTAL).read_text(), 'Manual entry edit')

    def test_final_publication_detects_changed_artifact_then_repair_can_retry(self):
        self.setup()
        run = self.begin('notes', self.notes_expectation())
        self.output('notes/chapters/C01.html', '<html><main>New chapter content.</main></html>')
        real = delivery.publish_portal
        def edit_after_portal(plan, root):
            p = real(plan, root)
            (root / 'notes/chapters/C01.html').write_text('<html><main>Changed during publish.</main></html>')
            return p
        with patch.object(delivery, 'publish_portal', edit_after_portal):
            self.assertEqual(delivery.finish_course(self.root, run['run'])['status'], 'incomplete')
        self.output('notes/chapters/C01.html', '<html><main>Repaired complete chapter content.</main></html>')
        self.assertEqual(delivery.finish_course(self.root, run['run'])['status'], 'verified')

    def test_source_changed_during_publication_cannot_be_reported_verified(self):
        self.setup()
        run = self.begin('notes', self.notes_expectation())
        self.output('notes/chapters/C01.html', '<html><main>Chapter using the old source.</main></html>')
        real = delivery.publish_portal
        def edit_source(plan, root):
            result = real(plan, root)
            Path(self.first['path']).write_text('Different source content during final publication')
            return result
        with patch.object(delivery, 'publish_portal', edit_source):
            result = delivery.finish_course(self.root, run['run'])
        self.assertEqual(result['status'], 'incomplete')
        self.assertTrue(any('Dependency changed' in e for e in result['errors']))

    def test_explicit_source_audit_excludes_learner_outputs_and_generated_course_portal(self):
        self.setup()
        report = files.scan_course(self.root)
        self.assertFalse(report['added'], report['added'])
        self.assertFalse(report['missing'], report['missing'])

    def test_expected_output_kind_cannot_point_at_wrong_folder(self):
        self.setup()
        with self.assertRaisesRegex(ValueError, 'owned output'):
            self.begin('notes', [{'path': 'lessons/L01.md', 'kind': 'notes'}])

    def test_move_journal_blocks_course_delivery_and_ordinary_writes(self):
        self.setup()
        run = self.begin('notes', self.notes_expectation())
        (self.root / files.MOVE_PENDING).write_text('{}')
        with self.assertRaisesRegex(ValueError, 'move'):
            delivery.finish_course(self.root, run['run'])
        with self.assertRaises(ValueError):
            self.output('current.md')

    def test_hidden_workspace_and_missing_note_obligation_are_rejected_before_creation(self):
        with self.assertRaises(ValueError):
            delivery.begin_course(self.base / '.hidden/workspace', activity='setup')
        self.assertFalse((self.base / '.hidden').exists())
        codex_home = self.base / 'codex_home_dir'
        with patch.dict('os.environ', {'CODEX_HOME': str(codex_home)}):
            with self.assertRaisesRegex(ValueError, 'CODEX_HOME'):
                delivery.begin_course(codex_home / 'course', activity='setup')
        skill_dir = self.base / 'skill_dir'
        skill_dir.mkdir()
        (skill_dir / 'SKILL.md').write_text('---\nname: x\n---\n')
        with self.assertRaisesRegex(ValueError, 'Skill directory'):
            delivery.begin_course(skill_dir / 'course', activity='setup')
        with self.assertRaisesRegex(ValueError, 'notes'):
            self.begin('lesson', [{'path': 'lessons/L01.md', 'kind': 'lesson'}], allow_deferred_notes=False)
        self.assertFalse(self.root.exists())

    def test_supplied_same_byte_duplicate_is_deduplicated_but_both_sources_removed(self):
        self.captions.write_bytes(self.source.read_bytes())
        run = self.begin()
        self.move(self.source)
        self.move(self.captions)
        self.core()
        result = delivery.finish_course(self.root, run['run'])
        self.assertEqual(result['status'], 'verified', result)
        self.assertEqual(result['moved_count'], 2)
        self.assertEqual(len(result['materials_checked']), 1)

    def test_cli_finish_reports_nonzero_for_missing_delivery(self):
        run = self.begin()
        result = subprocess.run([sys.executable, '-B', str(SCRIPTS / 'course_delivery.py'),
                                 'finish', '--root', str(self.root), '--run', run['run']],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)['status'], 'incomplete')

    def test_legacy_course_in_codex_continues_begin_to_finish_via_symlink_and_real_path(self):
        legacy_home = self.base / 'PHAS0042'
        legacy_materials = legacy_home / '资料'
        for sub in ('inbox', *files.CATEGORIES):
            (legacy_materials / sub).mkdir(parents=True, exist_ok=True)
        lec = legacy_materials / 'lectures/lec1.md'
        lec.write_text('Legacy lecture 1 content.')
        # Use a different directory depth from legacy_home/学习产出 to verify logical link resolution.
        legacy_real = self.base / '.codex' / 'deep' / 'workspace' / 'PHAS0042'
        legacy_real.mkdir(parents=True)
        (legacy_real / 'course.md').write_text('# PHAS0042\nLegacy established course.')
        (legacy_real / 'current.md').write_text('Lesson 1 completed.')
        manifest = {
            'schema_version': 1,
            'course_id': 'PHAS0042',
            'materials_root': str(legacy_materials),
            'source_roots': [str(legacy_materials)],
            'entries': [{
                'id': 'M-legacy1',
                'path': str(lec),
                'sha256': files.sha_file(lec),
                'category': 'lectures',
                'chapters': [{'chapter': 'C01', 'locator': 'Section 1'}],
                'inspection': 'Inspected section 1',
            }],
        }
        (legacy_real / 'materials.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
        visible_link = legacy_home / '学习产出'
        visible_link.symlink_to(legacy_real)

        # A brand-new symlink pointing to an empty .codex folder must still be rejected.
        empty_home = self.base / 'EMPTY_NEW'
        empty_home.mkdir()
        empty_codex = self.base / '.codex' / 'workspace' / 'EMPTY_NEW'
        empty_codex.mkdir(parents=True)
        (empty_home / '学习产出').symlink_to(empty_codex)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            delivery.begin_course(empty_home, activity='setup')

        # 1) Legacy course continuation via visible symlink entry.
        run = delivery.begin_course(legacy_home, activity='lesson', request={
            'expected': [
                {'path': 'lessons/L02.md', 'kind': 'lesson', 'freshness': 'new'},
                {'path': 'notes/chapters/C01.html', 'kind': 'notes', 'freshness': 'changed'},
            ],
        })
        records.write_record(visible_link, 'lessons/L02.md', 'main', 'absent', 'Legacy L02 lesson.')
        records.write_record(visible_link, 'notes/chapters/C01.html', 'notes', 'absent',
                             '<html><main>Legacy chapter 1 notes.</main></html>')
        records.write_record(visible_link, 'current.md', 'main',
                             records.read_record(visible_link, 'current.md')['sha256'],
                             'Lesson 2 completed.')
        res = delivery.finish_course(visible_link, run['run'])
        self.assertEqual(res['status'], 'verified', res)
        self.assertEqual(res['index'], str(visible_link / 'index.html'))
        delivery_json = json.loads((legacy_real / 'delivery.json').read_text())
        self.assertEqual(delivery_json['index'], str(visible_link / 'index.html'))
        index_html = Path(res['index']).read_text()
        self.assertIn('lessons/L02.md', index_html)
        self.assertIn('notes/chapters/C01.html', index_html)
        self.assertIn(quote('../资料/lectures/lec1.md', safe='/'), index_html)
        self.assertIn(quote('学习产出/index.html', safe='/'), (legacy_home / delivery.PORTAL).read_text())
        # Opening the index path returned by finish directly must resolve every href logically.
        for href in re.findall(r'<a\s+href="([^"]+)"', index_html):
            resolved = Path(posixpath.normpath(posixpath.join(str(Path(res['index']).parent), unquote(unescape(href)))))
            self.assertTrue(resolved.is_file(), f'Broken link {href} -> {resolved}')

        # 2) Legacy course continuation via explicit real .codex path still returns visible index path.
        run2 = delivery.begin_course(legacy_home, root=legacy_real, activity='notes', request={
            'expected': [{'path': 'notes/chapters/C01.html', 'kind': 'notes', 'freshness': 'changed'}],
        })
        records.write_record(legacy_real, 'notes/chapters/C01.html', 'notes',
                             records.read_record(legacy_real, 'notes/chapters/C01.html')['sha256'],
                             '<html><main>Updated legacy chapter 1 notes.</main></html>')
        res2 = delivery.finish_course(legacy_real, run2['run'])
        self.assertEqual(res2['status'], 'verified', res2)
        self.assertEqual(res2['index'], str(visible_link / 'index.html'))

    def test_finish_fails_when_index_link_is_broken_from_portal_entry(self):
        self.setup()
        run = self.begin('notes', self.notes_expectation())
        self.output('notes/chapters/C01.html', '<html><main>Body.</main></html>')
        real_build = files.build_indexes
        def build_with_broken_link(root, expected_manifest, expected_targets, show_solutions=False, link_base=None):
            res = real_build(root, expected_manifest, expected_targets, show_solutions, link_base=link_base)
            html_path = Path(root) / 'index.html'
            broken = html_path.read_text().replace(
                quote('../资料/lectures/lecture.md', safe='/'), '../nonexistent/lecture.md', 1)
            self.assertIn('../nonexistent/lecture.md', broken)
            html_path.write_text(broken)
            return res
        with patch.object(files, 'build_indexes', side_effect=build_with_broken_link):
            res = delivery.finish_course(self.root, run['run'])
        self.assertEqual(res['status'], 'incomplete')
        self.assertTrue(any('Broken index link' in e for e in res['errors']), res['errors'])

    def test_legacy_course_without_materials_json_continues_against_readonly_sources(self):
        legacy_home = self.base / 'PHAS0049'
        legacy_home.mkdir()
        raw_dir = self.base / 'readonly-phas0049'
        raw_dir.mkdir()
        raw_lec = raw_dir / 'lecture1.pdf'
        raw_lec.write_bytes(b'Read-only legacy lecture PDF bytes.')
        legacy_real = self.base / '.codex' / 'legacy-courses' / 'PHAS0049'
        legacy_real.mkdir(parents=True)
        (legacy_real / 'course.md').write_text('# PHAS0049\nExisting legacy course without materials.json.')
        (legacy_real / 'study-plan.md').write_text('# Study Plan\nNext: L03.')
        (legacy_real / 'current.md').write_text('Completed L02.')
        visible_link = legacy_home / '学习产出'
        visible_link.symlink_to(legacy_real)

        run = delivery.begin_course(legacy_home, activity='lesson', request={
            'expected': [
                {'path': 'lessons/L03.md', 'kind': 'lesson', 'freshness': 'new', 'source_paths': [str(raw_lec)]},
                {'path': 'notes/chapters/C02.html', 'kind': 'notes', 'freshness': 'new', 'source_paths': [str(raw_lec)]},
            ],
        })
        self.assertTrue(run['legacy_no_manifest'])
        self.assertIsNone(run['inbox'])
        records.write_record(visible_link, 'lessons/L03.md', 'main', 'absent', 'PHAS0049 Lesson 3.')
        records.write_record(visible_link, 'notes/chapters/C02.html', 'notes', 'absent',
                             '<html><main>PHAS0049 Chapter 2 notes.</main></html>')
        records.write_record(visible_link, 'current.md', 'main',
                             records.read_record(visible_link, 'current.md')['sha256'],
                             'Completed L03.')
        res = delivery.finish_course(visible_link, run['run'])
        self.assertEqual(res['status'], 'verified', res)
        self.assertEqual(res['index'], str(visible_link / 'index.html'))
        self.assertFalse((legacy_real / 'materials.json').exists())
        self.assertFalse((legacy_home / '资料').exists())
        self.assertTrue(raw_lec.is_file() and raw_lec.read_bytes() == b'Read-only legacy lecture PDF bytes.')
        self.assertIn('lessons/L03.md', (legacy_real / 'index.html').read_text())
        self.assertIn(quote('学习产出/index.html', safe='/'), (legacy_home / delivery.PORTAL).read_text())
        self.assertNotIn('inbox', (legacy_home / delivery.PORTAL).read_text())
        with self.assertRaisesRegex(ValueError, 'materials-only'):
            delivery.verify_course(visible_link, run['run'], materials_only=True)

    def test_unrelated_missing_material_does_not_fail_current_note_delivery_but_dependent_missing_does(self):
        extra = self.home / 'old_extra.md'
        extra.write_text('Unrelated chapter 2 source.')
        run_setup = self.begin()
        self.first = self.move(self.source)
        self.move(self.captions, 'transcripts')
        extra_entry = files.import_material(self.root, {
            'path': str(extra), 'sha256': files.sha_file(extra), 'category': 'supplements',
            'chapters': [{'chapter': 'C02', 'locator': 'Section 2'}],
            'inspection': 'Synthetic chapter 2 supplement.',
        }, files.sha_file(self.root / 'materials.json'))
        self.core()
        self.assertEqual(delivery.finish_course(self.root, run_setup['run'])['status'], 'verified')

        # Delete the unrelated C02 material externally; C01 notes delivery must still pass.
        Path(extra_entry['path']).unlink()
        run_c01 = self.begin('notes', self.notes_expectation(), material_ids=[self.first['id']])
        self.output('notes/chapters/C01.html', '<html><main>Chapter 1 notes only.</main></html>')
        res = delivery.finish_course(self.root, run_c01['run'])
        self.assertEqual(res['status'], 'verified', res)
        for nav in ('index.html', 'index.md', 'materials-index.md'):
            text = (self.root / nav).read_text()
            self.assertIn('缺失，需复核', text)
        # Neither 资料分类 nor 章节索引 should emit a clickable link to missing old_extra.md.
        self.assertNotIn('old_extra.md">', (self.root / 'index.html').read_text())
        self.assertNotIn('C02 · Section 2</a>', (self.root / 'index.html').read_text())
        self.assertNotIn('C02 · Section 2](', (self.root / 'materials-index.md').read_text())
        self.assertIn('C02 · Section 2', (self.root / 'materials-index.md').read_text())

        # Depending on the missing material must fail at begin, and deleting a dependency mid-run must fail at finish.
        with self.assertRaisesRegex(ValueError, 'readable file'):
            self.begin('notes', self.notes_expectation(), material_ids=[extra_entry['id']])
        run_dep = self.begin('notes', self.notes_expectation(), material_ids=[self.first['id']])
        self.output('notes/chapters/C01.html', '<html><main>Chapter 1 notes v2.</main></html>')
        Path(self.first['path']).unlink()
        res_missing_dep = delivery.finish_course(self.root, run_dep['run'])
        self.assertEqual(res_missing_dep['status'], 'incomplete')
        self.assertTrue(any('changed after begin' in e or 'Dependency changed' in e for e in res_missing_dep['errors']))

    def test_setup_stale_brief_cannot_cover_new_exam_batch(self):
        self.setup()
        self.output('exam/brief.md', 'Old brief from an earlier batch only.')
        self.output('exam/profile.md', 'Old internal profile from an earlier batch only.')
        new_exam = self.home / '2025_past_paper.md'
        new_exam.write_text('Synthetic 2025 past paper question 1.')
        run = self.begin('setup', sources=[str(new_exam)])
        entry = self.move(new_exam, 'exams')
        handoff = delivery.verify_course(self.root, run['run'], materials_only=True)
        self.assertEqual(handoff['status'], 'verified')
        self.assertEqual(handoff['archive_status'], 'completed')
        self.assertEqual(handoff['analysis_handoff'], 'pending_update')
        self.assertEqual(handoff['required_handoffs'][0]['materials'][0]['id'], entry['id'])

        # Leaving old exam/brief.md and exam/profile.md untouched must NOT pass finish.
        stale = delivery.finish_course(self.root, run['run'])
        self.assertEqual(stale['status'], 'incomplete')
        self.assertEqual(stale['archive_status'], 'completed')
        self.assertEqual(stale['analysis_handoff'], 'pending_update')
        self.assertTrue(any('not updated to cover this batch' in e and entry['id'] in e for e in stale['errors']), stale['errors'])
        receipt = (self.root / 'delivery.md').read_text(encoding='utf-8')
        self.assertIn('资料归档：已完成', receipt)
        self.assertIn('考试分析交接：待更新', receipt)

        # Updating only brief (with provenance) without internal evidence must still fail.
        self.output('exam/brief.md', self.exam_tag(entry) + 'Updated brief covering 2025 past paper ' + entry['id'])
        half = delivery.finish_course(self.root, run['run'])
        self.assertEqual(half['status'], 'incomplete')
        self.assertEqual(half['analysis_handoff'], 'pending_update')

        # Updating internal evidence with matching provenance completes the handoff cleanly.
        self.output('exam/profile.md', self.exam_tag(entry) + 'Updated internal profile covering 2025 past paper ' + entry['id'])
        done = delivery.finish_course(self.root, run['run'])
        self.assertEqual(done['status'], 'verified', done)
        self.assertEqual(done['archive_status'], 'completed')
        self.assertEqual(done['analysis_handoff'], 'completed')
        self.assertIn('考试分析交接：已更新并覆盖本批资料', (self.root / 'delivery.md').read_text(encoding='utf-8'))

    def test_reformatting_old_exam_analysis_without_declaring_new_material_is_rejected(self):
        self.setup()
        old_exam = self.home / '2024_past_paper.md'
        old_exam.write_text('Synthetic 2024 past paper.')
        run_old = self.begin('setup', sources=[str(old_exam)])
        old_entry = self.move(old_exam, 'exams')
        self.output('exam/brief.md', self.exam_tag(old_entry) + 'Brief covering 2024 paper only.')
        self.output('exam/profile.md', self.exam_tag(old_entry) + 'Profile covering 2024 paper only.')
        self.assertEqual(delivery.finish_course(self.root, run_old['run'])['status'], 'verified')

        # Archive a brand-new 2025 paper, then ONLY reformat the old brief/profile (still declaring only 2024!).
        incoming = self.materials / 'inbox/2025_past_paper.md'
        incoming.write_text('Synthetic 2025 past paper.')
        run_new = self.begin('intake')
        new_entry = self.move(incoming, 'exams')
        self.assertEqual(delivery.verify_course(self.root, run_new['run'], materials_only=True)['analysis_handoff'], 'pending_update')

        self.output('exam/brief.md', self.exam_tag(old_entry) + '# Reformatted 2024 Brief\nStill discusses 2024 only.')
        self.output('exam/profile.md', self.exam_tag(old_entry) + '# Reformatted 2024 Profile\nStill discusses 2024 only.')
        reformat_only = delivery.finish_course(self.root, run_new['run'])
        self.assertEqual(reformat_only['status'], 'incomplete')
        self.assertEqual(reformat_only['archive_status'], 'completed')
        self.assertEqual(reformat_only['analysis_handoff'], 'pending_update')
        self.assertTrue(any('does not declare coverage' in e and new_entry['id'] in e for e in reformat_only['errors']), reformat_only['errors'])
        artifacts_receipt = json.loads((self.root / '.course-delivery/artifacts.json').read_text(encoding='utf-8'))
        brief_recorded = artifacts_receipt.get('exam/brief.md', {}).get('material_versions', [])
        self.assertFalse(any(m.get('id') == new_entry['id'] for m in brief_recorded))

        # Now update brief (Markdown provenance comment) + summary.json (JSON materials array) declaring both papers.
        self.output('exam/brief.md', self.exam_tag(old_entry, new_entry) + 'Brief now covers both 2024 and 2025 papers.')
        self.output('exam/summary.json', json.dumps({
            'materials': [
                {'id': old_entry['id'], 'sha256': files.sha_file(old_entry['path'])},
                {'id': new_entry['id'], 'sha256': files.sha_file(new_entry['path'])},
            ],
            'papers': [
                {'id': '2024', 'questions': [{'number': 1, 'primary_topic': 'A'}]},
                {'id': '2025', 'questions': [{'number': 1, 'primary_topic': 'B'}]},
            ],
        }, ensure_ascii=False))
        done = delivery.finish_course(self.root, run_new['run'])
        self.assertEqual(done['status'], 'verified', done)
        self.assertEqual(done['analysis_handoff'], 'completed')

    def test_intake_new_exam_in_inbox_triggers_analysis_handoff_and_separate_analysis_run(self):
        self.setup()
        self.output('exam/brief.md', 'Earlier exam brief before new inbox paper.')
        self.output('exam/profile.md', 'Earlier exam profile before new inbox paper.')
        incoming = self.materials / 'inbox/2025_mock.md'
        incoming.write_text('Synthetic new mock exam dropped into inbox.')
        intake_run = self.begin('intake')
        entry = self.move(incoming, 'exams')

        handoff = delivery.verify_course(self.root, intake_run['run'], materials_only=True)
        self.assertEqual(handoff['status'], 'verified')
        self.assertEqual(handoff['archive_status'], 'completed')
        self.assertEqual(handoff['analysis_handoff'], 'pending_update')
        self.assertEqual(handoff['required_handoffs'][0]['module'], 'exam-analysis')
        self.assertEqual(handoff['required_handoffs'][0]['materials'][0]['id'], entry['id'])
        self.assertEqual(handoff['required_handoffs'][0]['materials'][0]['sha256'], files.sha_file(entry['path']))

        # Finishing intake while exam analysis is still stale must fail and separate archive vs analysis status.
        blocked = delivery.finish_course(self.root, intake_run['run'])
        self.assertEqual(blocked['status'], 'incomplete')
        self.assertEqual(blocked['archive_status'], 'completed')
        self.assertEqual(blocked['analysis_handoff'], 'pending_update')
        receipt = (self.root / 'delivery.md').read_text(encoding='utf-8')
        self.assertIn('资料归档：已完成', receipt)
        self.assertIn('考试分析交接：待更新', receipt)

        # Updating exam analysis in a separate scoped analysis run without declaring provenance must be rejected.
        analysis_run = self.begin('analysis', [
            {'path': 'exam/brief.md', 'kind': 'analysis_brief', 'freshness': 'changed'},
            {'path': 'exam/profile.md', 'kind': 'analysis_detail', 'freshness': 'changed'},
        ], material_ids=[entry['id']])
        self.output('exam/brief.md', 'Refreshed brief missing explicit provenance tag.')
        self.output('exam/profile.md', 'Refreshed profile missing explicit provenance tag.')
        missing_decl = delivery.finish_course(self.root, analysis_run['run'])
        self.assertEqual(missing_decl['status'], 'incomplete')
        self.assertTrue(any('does not declare coverage' in e for e in missing_decl['errors']), missing_decl['errors'])

        # Adding explicit material provenance makes both the analysis run and the original intake run pass.
        self.output('exam/brief.md', self.exam_tag(entry) + 'Refreshed brief including inbox mock ' + entry['id'])
        self.output('exam/profile.md', self.exam_tag(entry) + 'Refreshed profile including inbox mock ' + entry['id'])
        analysis_done = delivery.finish_course(self.root, analysis_run['run'])
        self.assertEqual(analysis_done['status'], 'verified', analysis_done)

        intake_done = delivery.finish_course(self.root, intake_run['run'])
        self.assertEqual(intake_done['status'], 'verified', intake_done)
        self.assertEqual(intake_done['archive_status'], 'completed')
        self.assertEqual(intake_done['analysis_handoff'], 'completed')

    def test_feedback_activity_grades_existing_question_without_redeclaring_prompt_or_solution(self):
        self.setup()
        assign_run = self.begin('practice', [
            {'path': 'questions/prompts/P01.md', 'kind': 'prompt', 'freshness': 'new'},
            {'path': 'questions/solutions/P01.md', 'kind': 'solution', 'freshness': 'new'},
        ])
        self.output('questions/prompts/P01.md', 'Question P01 prompt with complete conditions.')
        self.output('questions/solutions/P01.md', 'Private author solution for P01.')
        self.output('current.md', 'Assigned P01; awaiting student attempt.')
        self.assertEqual(delivery.finish_course(self.root, assign_run['run'])['status'], 'verified')

        # Feedback activity requires valid question_refs and verifies SHA256 when provided.
        with self.assertRaisesRegex(ValueError, 'question_refs'):
            self.begin('feedback', [{'path': 'practice/P01.md', 'kind': 'feedback', 'freshness': 'new'}])
        with self.assertRaisesRegex(ValueError, 'missing'):
            self.begin('feedback', [{'path': 'practice/P01.md', 'kind': 'feedback', 'freshness': 'new'}],
                       question_refs=[{'id': 'P99', 'path': 'questions/prompts/P99.md'}])
        with self.assertRaisesRegex(ValueError, 'version changed'):
            self.begin('feedback', [{'path': 'practice/P01.md', 'kind': 'feedback', 'freshness': 'new'}],
                       question_refs=[{'id': 'P01', 'path': 'questions/prompts/P01.md', 'sha256': '0' * 64}])

        prompt_sha = files.sha_file(self.root / 'questions/prompts/P01.md')
        fb_run = self.begin('feedback', [{'path': 'practice/P01.md', 'kind': 'feedback', 'freshness': 'new'}],
                            question_refs=[{'id': 'P01', 'path': 'questions/prompts/P01.md', 'sha256': prompt_sha}])
        self.assertIn('current.md', fb_run['expected'])
        self.output('practice/P01.md', 'Observed attempt on P01: independent partial solution; L1 hint given.')
        fb_done = delivery.finish_course(self.root, fb_run['run'],
                                         checkpoint_draft='Graded P01; next revisit sign condition.')
        self.assertEqual(fb_done['status'], 'verified', fb_done)
        self.assertIn('practice/P01.md', (self.root / 'index.html').read_text(encoding='utf-8'))
        self.assertNotIn('questions/solutions/P01.md', (self.root / 'index.html').read_text(encoding='utf-8'))
        self.assertIn('批改引用题目：P01 (questions/prompts/P01.md)', (self.root / 'delivery.md').read_text(encoding='utf-8'))

        # Grading feedback from an existing interactive quiz HTML also works via question_refs.
        records.write_record(self.root, 'quizzes/Q01.html', 'questions', 'absent',
                             '<html><body data-quiz-version="aabbccddeeff"><main>Synthetic quiz Q01.</main></body></html>')
        quiz_sha = files.sha_file(self.root / 'quizzes/Q01.html')
        qfb_run = self.begin('feedback', [{'path': 'practice/Q01-feedback.md', 'kind': 'feedback', 'freshness': 'new'}],
                             question_refs=[{'id': 'Q01', 'path': 'quizzes/Q01.html', 'sha256': quiz_sha}])
        self.output('practice/Q01-feedback.md', 'Recorded Q01 interactive quiz feedback summary.\nquiz_version=aabbccddeeff\n')
        self.assertEqual(delivery.finish_course(self.root, qfb_run['run'],
                                                checkpoint_draft='Recorded Q01 quiz results.')['status'], 'verified')

    def test_finish_rejects_broken_lesson_link_in_current_note_without_scanning_unrelated_history(self):
        self.setup()
        # Unrelated historical note with a broken link must NOT cause false failures for unrelated runs.
        self.output('notes/chapters/C_OLD.html',
                    '<html><main><a href="../lessons/MISSING_OLD.html">Unrelated old broken link</a></main></html>')

        run = self.begin('notes', self.notes_expectation('new'))
        self.output('notes/chapters/C01.html',
                    '<html><main><h1 id="sec-1">C01</h1><p><a href="#sec-1">Anchor</a></p>'
                    '<section class="note-index"><a href="../lessons/L01.html">Lesson 1</a></section></main></html>')
        failed = delivery.finish_course(self.root, run['run'])
        self.assertEqual(failed['status'], 'incomplete')
        self.assertTrue(any('Broken local link' in e and '../lessons/L01.html' in e and 'notes/lessons/L01.html' in e
                            for e in failed['errors']), failed['errors'])
        self.assertFalse(any('C_OLD.html' in e for e in failed['errors']), failed['errors'])

        # Generating the promised lesson note target makes finish pass while leaving unrelated C_OLD.html untouched.
        self.output('notes/lessons/L01.html', '<html><main>Lesson 1 note body.</main></html>')
        passed = delivery.finish_course(self.root, run['run'])
        self.assertEqual(passed['status'], 'verified', passed)

    def test_finish_rejects_missing_anchor_in_target_html_and_accepts_valid_anchor_or_page_link(self):
        self.setup()
        self.output('notes/chapters/C01.html',
                    '<html><body><main><section id="topic-real123"><h2>Section 1</h2></section></main></body></html>')

        quiz_run = self.begin('quiz', [{'path': 'quizzes/Q01.html', 'kind': 'quiz', 'freshness': 'new'}])
        records.write_record(self.root, 'quizzes/Q01.html', 'questions', 'absent',
                             '<html><body><main><a href="../notes/chapters/C01.html#sec-nonexistent">Missing section</a></main></body></html>')
        bad_anchor = delivery.finish_course(self.root, quiz_run['run'])
        self.assertEqual(bad_anchor['status'], 'incomplete')
        self.assertTrue(any('Broken local anchor' in e and '#sec-nonexistent' in e and 'notes/chapters/C01.html' in e
                            for e in bad_anchor['errors']), bad_anchor['errors'])

        # Pointing to an actual section id in target HTML passes.
        records.write_record(self.root, 'quizzes/Q01.html', 'questions',
                             records.read_record(self.root, 'quizzes/Q01.html')['sha256'],
                             '<html><body><main><a href="../notes/chapters/C01.html#topic-real123">Real section</a></main></body></html>')
        good_anchor = delivery.finish_course(self.root, quiz_run['run'])
        self.assertEqual(good_anchor['status'], 'verified', good_anchor)

        # Linking directly to the chapter home without #fragment also passes cleanly.
        quiz_run2 = self.begin('quiz', [{'path': 'quizzes/Q01.html', 'kind': 'quiz', 'freshness': 'changed'}])
        records.write_record(self.root, 'quizzes/Q01.html', 'questions',
                             records.read_record(self.root, 'quizzes/Q01.html')['sha256'],
                             '<html><body><main><a href="../notes/chapters/C01.html">Chapter home</a></main></body></html>')
        good_home = delivery.finish_course(self.root, quiz_run2['run'])
        self.assertEqual(good_home['status'], 'verified', good_home)

    def test_exam_analysis_rejects_declaration_only_files_and_sha_conflicts_and_accepts_union_details(self):
        self.setup()
        p1 = self.materials / 'inbox/2024_paper.md'
        p2 = self.materials / 'inbox/2025_paper.md'
        p1.write_text('Synthetic 2024 paper content.')
        p2.write_text('Synthetic 2025 paper content.')
        run = self.begin('intake')
        e1 = self.move(p1, 'exams')
        e2 = self.move(p2, 'exams')
        sha1 = files.sha_file(e1['path'])
        sha2 = files.sha_file(e2['path'])

        # 1) Declaration-only brief (only HTML comment or heading) and declaration-only details must be rejected.
        self.output('exam/brief.md', self.exam_tag(e1, e2) + '# 仅标题无正文\n')
        self.output('exam/p1.md', self.exam_tag(e1))
        self.output('exam/p2.json', json.dumps({'materials': [{'id': e2['id'], 'sha256': sha2}], 'papers': []}, ensure_ascii=False))
        hollow = delivery.finish_course(self.root, run['run'])
        self.assertEqual(hollow['status'], 'incomplete')
        self.assertEqual(hollow['analysis_handoff'], 'pending_update')
        self.assertTrue(any('exam/brief.md has no analysis body' in e for e in hollow['errors']), hollow['errors'])
        self.assertTrue(any('exam/p1.md has no analysis content' in e for e in hollow['errors']), hollow['errors'])
        self.assertTrue(any('exam/p2.json has no analysis content' in e for e in hollow['errors']), hollow['errors'])

        # Stub JSON paper with empty questions list is also rejected as declaration-only.
        self.output('exam/brief.md', self.exam_tag(e1, e2) + 'Real brief covering both 2024 and 2025 papers.')
        self.output('exam/p1.md', self.exam_tag(e1) + 'Real detailed analysis of 2024 paper.')
        self.output('exam/p2.json', json.dumps({
            'materials': [{'id': e2['id'], 'sha256': sha2}],
            'papers': [{'id': '2025', 'kind': 'real', 'questions': []}],
        }, ensure_ascii=False))
        stub_json = delivery.finish_course(self.root, run['run'])
        self.assertEqual(stub_json['status'], 'incomplete')
        self.assertTrue(any('exam/p2.json has no analysis content' in e for e in stub_json['errors']), stub_json['errors'])

        # Placeholder prose ("待补充" / "TODO") paired with valid provenance and headings must also be rejected.
        self.output('exam/brief.md', self.exam_tag(e1, e2) + '# 2024-2025 分析简报\n待补充\n')
        self.output('exam/p1.md', self.exam_tag(e1) + '# 2024 明细\nTODO\n')
        self.output('exam/p2.json', json.dumps({
            'materials': [{'id': e2['id'], 'sha256': sha2}],
            'summary': '待补充',
        }, ensure_ascii=False))
        placeholder_run = delivery.finish_course(self.root, run['run'])
        self.assertEqual(placeholder_run['status'], 'incomplete')
        self.assertEqual(placeholder_run['analysis_handoff'], 'pending_update')
        self.assertTrue(any('exam/brief.md has no analysis body' in e for e in placeholder_run['errors']), placeholder_run['errors'])
        self.assertTrue(any('exam/p1.md has no analysis content' in e for e in placeholder_run['errors']), placeholder_run['errors'])
        self.assertTrue(any('exam/p2.json has no analysis content' in e for e in placeholder_run['errors']), placeholder_run['errors'])

        # Bare placeholder with comment (no heading) is also rejected in both intake and standalone analysis.
        self.output('exam/brief.md', self.exam_tag(e1, e2) + '待补充')
        self.output('exam/p1.md', self.exam_tag(e1) + '- TODO')
        bare_placeholder = delivery.finish_course(self.root, run['run'])
        self.assertEqual(bare_placeholder['status'], 'incomplete')
        self.assertEqual(bare_placeholder['analysis_handoff'], 'pending_update')
        # Restore valid brief/p1 before conflict checks below.
        self.output('exam/brief.md', self.exam_tag(e1, e2) + 'Real brief covering both 2024 and 2025 papers.')
        self.output('exam/p1.md', self.exam_tag(e1) + 'Real detailed analysis of 2024 paper.')

        # 2) Same material ID declared with two conflicting SHAs (within one file or across files) must be rejected.
        fake_sha = 'f' * 64
        conflict_tag = '<!-- exam-materials: ' + json.dumps([
            {'id': e1['id'], 'sha256': sha1},
            {'id': e1['id'], 'sha256': fake_sha},
        ]) + ' -->\n'
        self.output('exam/brief.md', conflict_tag + 'Brief with conflicting digests for the same id.')
        self.output('exam/p2.json', json.dumps({
            'materials': [{'id': e2['id'], 'sha256': sha2}],
            'papers': [{'id': '2025', 'questions': [{'number': 1, 'primary_topic': 'Wave'}]}],
        }, ensure_ascii=False))
        intra_conflict = delivery.finish_course(self.root, run['run'])
        self.assertEqual(intra_conflict['status'], 'incomplete')
        self.assertTrue(any('Conflicting sha256' in e and e1['id'] in e for e in intra_conflict['errors']), intra_conflict['errors'])

        # Cross-file conflict: brief declares sha1 for e1, p2.json declares fake_sha for e1.
        self.output('exam/brief.md', self.exam_tag(e1, e2) + 'Real brief covering both 2024 and 2025 papers.')
        self.output('exam/p2.json', json.dumps({
            'materials': [{'id': e1['id'], 'sha256': fake_sha}, {'id': e2['id'], 'sha256': sha2}],
            'papers': [{'id': '2025', 'questions': [{'number': 1, 'primary_topic': 'Wave'}]}],
        }, ensure_ascii=False))
        cross_conflict = delivery.finish_course(self.root, run['run'])
        self.assertEqual(cross_conflict['status'], 'incomplete')
        self.assertTrue(any('Conflicting sha256' in e and e1['id'] in e for e in cross_conflict['errors']), cross_conflict['errors'])

        # 3) Union coverage: exam/p1.md covers e1 AND exam/p2.json covers e2 -> together cover full batch!
        self.output('exam/p2.json', json.dumps({
            'materials': [{'id': e2['id'], 'sha256': sha2}],
            'papers': [{'id': '2025', 'questions': [{'number': 1, 'primary_topic': 'Wave'}]}],
        }, ensure_ascii=False))
        union_ok = delivery.finish_course(self.root, run['run'])
        self.assertEqual(union_ok['status'], 'verified', union_ok)
        self.assertEqual(union_ok['analysis_handoff'], 'completed')

        # Standalone analysis activity also accepts union coverage across two detail files and rejects empty/conflicts.
        arun = self.begin('analysis', [
            {'path': 'exam/brief.md', 'kind': 'analysis_brief', 'freshness': 'changed'},
            {'path': 'exam/p1.md', 'kind': 'analysis_detail', 'freshness': 'changed'},
            {'path': 'exam/p2.json', 'kind': 'analysis_detail', 'freshness': 'changed'},
        ], material_ids=[e1['id'], e2['id']])
        self.output('exam/brief.md', self.exam_tag(e1, e2) + 'Updated brief covering both 2024 and 2025.')
        self.output('exam/p1.md', self.exam_tag(e1) + 'Updated detailed 2024 breakdown.')
        self.output('exam/p2.json', json.dumps({
            'materials': [{'id': e2['id'], 'sha256': sha2}],
            'papers': [{'id': '2025', 'questions': [{'number': 1, 'primary_topic': 'Wave'}, {'number': 2, 'primary_topic': 'Optics'}]}],
        }, ensure_ascii=False))
        adone = delivery.finish_course(self.root, arun['run'])
        self.assertEqual(adone['status'], 'verified', adone)

    def test_existing_manifest_course_defaults_to_registered_materials_root_without_flag(self):
        # Reproduce PHAS0022-style layout: visible course_home with root under home and custom materials_root (not 资料/).
        course_home = self.base / 'PHAS0022'
        custom_materials = course_home / 'course_materials'
        records_root = course_home / '学习产出'
        raw_lec = course_home / 'week1_lec.md'
        course_home.mkdir()
        raw_lec.write_text('PHAS0022 Week 1 synthetic lecture.')

        setup_run = delivery.begin_course(
            course_home, root=records_root, activity='setup',
            request={'sources': [str(raw_lec)]}, course_id='PHAS0022',
            materials_root=custom_materials,
        )
        reg_sha = records.read_record(records_root, 'materials.json')['sha256']
        imported = files.import_material(records_root, {
            'path': str(raw_lec), 'sha256': files.sha_file(raw_lec),
            'category': 'lectures', 'chapters': [{'chapter': 'C01', 'locator': 'all'}],
            'inspection': 'Read week 1.',
        }, reg_sha)
        for name in delivery.SETUP_FILES:
            records.write_record(records_root, name, 'main', 'absent', f'# {name}')
        self.assertEqual(delivery.finish_course(records_root, setup_run['run'])['status'], 'verified')

        # Resuming WITHOUT passing --materials-root must automatically use custom_materials from materials.json!
        resume_run = delivery.begin_course(
            course_home, activity='lesson',
            request={
                'material_ids': [imported['id']],
                'expected': [
                    {'path': 'lessons/L01.md', 'kind': 'lesson', 'freshness': 'new'},
                    {'path': 'notes/chapters/C01.html', 'kind': 'notes', 'freshness': 'new'},
                ],
            },
        )
        self.assertEqual(resume_run['materials_root'], str(custom_materials))
        self.assertEqual(resume_run['inbox'], str(custom_materials / 'inbox'))
        records.write_record(records_root, 'lessons/L01.md', 'main', 'absent', 'PHAS0022 Lesson 1.')
        records.write_record(records_root, 'notes/chapters/C01.html', 'notes', 'absent', '<html><main>C01</main></html>')
        records.write_record(records_root, 'current.md', 'main', records.read_record(records_root, 'current.md')['sha256'], 'Done L01.')
        self.assertEqual(delivery.finish_course(records_root, resume_run['run'])['status'], 'verified')

        # Intake without --materials-root also uses custom_materials/inbox cleanly.
        new_slide = custom_materials / 'inbox/week2.md'
        new_slide.write_text('PHAS0022 Week 2 synthetic lecture.')
        intake_run = delivery.begin_course(course_home, activity='intake')
        self.assertEqual(intake_run['supplied_files'], 1)
        self.assertEqual(intake_run['materials_root'], str(custom_materials))

        # Explicitly passing a conflicting --materials-root must still be rejected.
        with self.assertRaisesRegex(ValueError, 'Existing material root differs'):
            delivery.begin_course(course_home, activity='lesson', materials_root=course_home / 'wrong_dir', request={
                'expected': [
                    {'path': 'lessons/L02.md', 'kind': 'lesson', 'freshness': 'new'},
                    {'path': 'notes/chapters/C02.html', 'kind': 'notes', 'freshness': 'new'},
                ],
            })

        # Also verify an existing course whose registered materials_root is a sibling directory outside course_home
        # completes begin -> verify -> finish cleanly without --materials-root.
        ext_home = self.base / 'PHAS0022-ext'
        ext_root = ext_home / '学习产出'
        ext_materials = self.base / 'Shared-PHAS0022-materials'
        ext_home.mkdir()
        ext_materials.mkdir()
        (ext_materials / 'inbox').mkdir()
        (ext_materials / 'lectures').mkdir()
        ext_lec = ext_materials / 'lectures/lec1.md'
        ext_lec.write_text('External sibling lecture.')
        files.init_course(ext_root, ext_materials, 'PHAS0022-ext', [ext_materials], materials_access='writable')
        ext_sha = records.read_record(ext_root, 'materials.json')['sha256']
        ext_imp = files.import_material(ext_root, {
            'path': str(ext_lec), 'sha256': files.sha_file(ext_lec),
            'category': 'lectures', 'chapters': [{'chapter': 'C01', 'locator': 'all'}],
            'inspection': 'Read external lecture.',
        }, ext_sha)
        for name in delivery.SETUP_FILES:
            records.write_record(ext_root, name, 'main', 'absent', f'# {name}')
        ext_run = delivery.begin_course(
            ext_home, activity='notes',
            request={'material_ids': [ext_imp['id']], 'expected': [{'path': 'notes/chapters/C01.html', 'kind': 'notes', 'freshness': 'new'}]},
        )
        self.assertEqual(ext_run['materials_root'], str(ext_materials))
        records.write_record(ext_root, 'notes/chapters/C01.html', 'notes', 'absent', '<html><body><main>C01</main></body></html>')
        ext_done = delivery.finish_course(ext_root, ext_run['run'])
        self.assertEqual(ext_done['status'], 'verified', ext_done)

    def test_finish_rejects_stale_receipt_on_concurrent_manifest_chapter_update_and_recovers_on_retry(self):
        self.setup()
        run = self.begin('notes', self.notes_expectation('new'))
        self.output('notes/chapters/C01.html', '<html><body><main>Chapter 1 notes.</main></body></html>')

        real_publish_portal = delivery.publish_portal
        mutated = {'done': False}

        def mutate_chapters_after_index(plan, root):
            portal = real_publish_portal(plan, root)
            if not mutated['done']:
                mutated['done'] = True
                cur = records.read_record(root, 'materials.json')
                data = json.loads(cur['content'])
                data['entries'][0]['chapters'].append({'chapter': 'C02', 'locator': 'pp.10-15'})
                records.write_record(root, 'materials.json', 'main', cur['sha256'],
                                     json.dumps(data, ensure_ascii=False, indent=2) + '\n')
            return portal

        with patch.object(delivery, 'publish_portal', side_effect=mutate_chapters_after_index):
            conflict = delivery.finish_course(self.root, run['run'])
        self.assertEqual(conflict['status'], 'incomplete')
        self.assertTrue(conflict.get('retryable_conflict'))
        self.assertTrue(any('Material registry changed' in e for e in conflict['errors']), conflict['errors'])
        self.assertIn('本次交付尚未完成', (self.root / 'delivery.md').read_text(encoding='utf-8'))
        artifacts_map = json.loads((self.root / '.course-delivery/artifacts.json').read_text(encoding='utf-8'))
        self.assertNotIn('notes/chapters/C01.html', artifacts_map)

        # Retrying finish rebuilds indexes with the new C02 chapter registration and verifies cleanly.
        recovered = delivery.finish_course(self.root, run['run'])
        self.assertEqual(recovered['status'], 'verified', recovered)
        self.assertIn('C02 · pp.10-15', (self.root / 'index.html').read_text(encoding='utf-8'))
        self.assertIn('C02 · pp.10-15', (self.root / 'materials-index.md').read_text(encoding='utf-8'))

        # Concurrent manifest update BEFORE build_indexes also surfaces retryable_conflict via StaleVersionError.
        run2 = self.begin('notes', self.notes_expectation('changed'))
        self.output('notes/chapters/C01.html', '<html><body><main>Chapter 1 notes v2.</main></body></html>')
        real_build = files.build_indexes
        once = {'done': False}

        def mutate_before_build(root, expected_manifest, expected_targets, show_solutions=False, link_base=None):
            if not once['done']:
                once['done'] = True
                cur = records.read_record(root, 'materials.json')
                data = json.loads(cur['content'])
                data['entries'][0]['chapters'].append({'chapter': 'C03', 'locator': 'pp.20-25'})
                records.write_record(root, 'materials.json', 'main', cur['sha256'],
                                     json.dumps(data, ensure_ascii=False, indent=2) + '\n')
            return real_build(root, expected_manifest, expected_targets, show_solutions=show_solutions, link_base=link_base)

        with patch.object(files, 'build_indexes', side_effect=mutate_before_build):
            early_conflict = delivery.finish_course(self.root, run2['run'])
        self.assertEqual(early_conflict['status'], 'incomplete')
        self.assertTrue(early_conflict.get('retryable_conflict'))
        self.assertEqual(delivery.finish_course(self.root, run2['run'])['status'], 'verified')

    def test_finish_rejects_broken_same_page_anchor_in_current_html_only(self):
        self.setup()
        # Unrelated historical HTML with broken same-page anchor must not cause false failures.
        self.output('notes/chapters/C_OLD.html', '<html><body><main><a href="#old-missing">Old</a></main></body></html>')

        run = self.begin('notes', self.notes_expectation('new'))
        self.output('notes/chapters/C01.html',
                    '<html><body><main><a href="#missing-section">Jump</a><a href="#top">Top</a></main></body></html>')
        broken = delivery.finish_course(self.root, run['run'])
        self.assertEqual(broken['status'], 'incomplete')
        self.assertTrue(any('Broken local anchor' in e and '#missing-section' in e and 'notes/chapters/C01.html' in e
                            for e in broken['errors']), broken['errors'])
        self.assertFalse(any('C_OLD.html' in e for e in broken['errors']), broken['errors'])

        # Adding the target id on the same page passes cleanly (alongside #top and #).
        self.output('notes/chapters/C01.html',
                    '<html><body><main><a href="#missing-section">Jump</a><a href="#top">Top</a><a href="#">Empty</a>'
                    '<section id="missing-section">Target</section></main></body></html>')
        ok = delivery.finish_course(self.root, run['run'])
        self.assertEqual(ok['status'], 'verified', ok)

    def test_finish_rejects_stale_receipt_when_note_or_question_ref_changes_before_receipt_commit(self):
        self.setup()
        run = self.begin('notes', self.notes_expectation('new'))
        old_html = '<html><body><main>Chapter 1 notes v1.</main></body></html>'
        new_html = '<html><body><main>Chapter 1 notes v2 saved concurrently before receipt commit.</main></body></html>'
        self.output('notes/chapters/C01.html', old_html)
        old_sha = files.sha_file(self.root / 'notes/chapters/C01.html')

        real_read_records = records.read_records
        fired = {'note': False}

        def mutate_note_before_receipt_bundle(root, relatives, lock_timeout=2.0):
            res = real_read_records(root, relatives, lock_timeout)
            if not fired['note'] and 'delivery.json' in relatives:
                fired['note'] = True
                records.write_record(root, 'notes/chapters/C01.html', 'notes', old_sha, new_html)
            return res

        with patch.object(records, 'read_records', side_effect=mutate_note_before_receipt_bundle):
            conflict = delivery.finish_course(self.root, run['run'])
        self.assertEqual(conflict['status'], 'incomplete')
        self.assertTrue(conflict.get('retryable_conflict'))
        self.assertTrue(any('notes/chapters/C01.html' in e for e in conflict['errors']), conflict['errors'])
        self.assertEqual((self.root / 'notes/chapters/C01.html').read_text(encoding='utf-8'), new_html)
        self.assertIn('本次交付尚未完成', (self.root / 'delivery.md').read_text(encoding='utf-8'))
        artifacts_map = json.loads((self.root / '.course-delivery/artifacts.json').read_text(encoding='utf-8'))
        self.assertNotIn('notes/chapters/C01.html', artifacts_map)

        # Retrying finish verifies the new note version and publishes its actual SHA.
        recovered = delivery.finish_course(self.root, run['run'])
        self.assertEqual(recovered['status'], 'verified', recovered)
        new_sha = files.sha_file(self.root / 'notes/chapters/C01.html')
        self.assertNotEqual(old_sha, new_sha)
        delivery_json = json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))
        note_entry = next(i for i in delivery_json['artifacts_checked'] if i['path'] == 'notes/chapters/C01.html')
        self.assertEqual(note_entry['sha256'], new_sha)

        # Same atomic guard protects referenced questions during feedback receipt commit.
        records.write_record(self.root, 'questions/prompts/P01.md', 'questions', 'absent', 'Prompt v1.')
        p1_sha = files.sha_file(self.root / 'questions/prompts/P01.md')
        fb_run = self.begin('feedback', [{'path': 'practice/P01.md', 'kind': 'feedback', 'freshness': 'new'}],
                            question_refs=[{'id': 'P01', 'path': 'questions/prompts/P01.md', 'sha256': p1_sha}])
        self.output('practice/P01.md', 'Graded attempt for P01 v1.')

        fired_q = {'done': False}

        def mutate_qref_before_receipt_bundle(root, relatives, lock_timeout=2.0):
            res = real_read_records(root, relatives, lock_timeout)
            if not fired_q['done'] and 'delivery.json' in relatives:
                fired_q['done'] = True
                records.write_record(root, 'questions/prompts/P01.md', 'questions', p1_sha, 'Prompt v2 revised concurrently.')
            return res

        with patch.object(records, 'read_records', side_effect=mutate_qref_before_receipt_bundle):
            q_conflict = delivery.finish_course(self.root, fb_run['run'])
        self.assertEqual(q_conflict['status'], 'incomplete')
        self.assertTrue(q_conflict.get('retryable_conflict'))
        self.assertTrue(any('questions/prompts/P01.md' in e for e in q_conflict['errors']), q_conflict['errors'])
        self.assertEqual((self.root / 'questions/prompts/P01.md').read_text(encoding='utf-8'), 'Prompt v2 revised concurrently.')

    def test_feedback_checks_quiz_version_blocks_mismatch_and_supports_legacy_pending_record(self):
        self.setup()
        ver1 = 'a1b2c3d4e5f6'
        ver2 = '112233445566'
        quiz_v2_html = (
            '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"></head>'
            f'<body data-mode="practice" data-quiz-version="{ver2}"><main>Revised quiz v2.</main></body></html>'
        )
        records.write_record(self.root, 'quizzes/Q01.html', 'questions', 'absent', quiz_v2_html)

        # Explicit wrong quiz_version on question_ref is rejected immediately at begin.
        with self.assertRaisesRegex(ValueError, 'Referenced quiz content version changed'):
            self.begin('feedback', [{'path': 'practice/Q01-old.md', 'kind': 'feedback', 'freshness': 'new'}],
                       question_refs=[{'id': 'Q01', 'path': 'quizzes/Q01.html', 'quiz_version': ver1}])

        # 1) Normal feedback referencing revised quizzes/Q01.html (ver2) with v1 summary must be blocked,
        #    preserving the learner's feedback file untouched rather than attributing it to v2.
        mismatch_run = self.begin('feedback', [{'path': 'practice/Q01-old.md', 'kind': 'feedback', 'freshness': 'new'}],
                                  question_refs=[{'id': 'Q01', 'path': 'quizzes/Q01.html'}])
        old_summary = (
            '### 交互测验反馈：PHAS0001 · 放射性衰变\n'
            f'测验版本：quiz_version={ver1}\n'
            '模式：练习\n'
            '- 1. [q-1] (衰减常数) | attempted=true | outcome=correct\n'
        )
        self.output('practice/Q01-old.md', old_summary)
        blocked = delivery.finish_course(self.root, mismatch_run['run'],
                                         checkpoint_draft='Recorded Q01 feedback.')
        self.assertEqual(blocked['status'], 'incomplete')
        self.assertTrue(any('Quiz version mismatch' in e and ver1 in e and ver2 in e for e in blocked['errors']), blocked['errors'])
        self.assertTrue(any(ver1 in p['reason'] for p in blocked['pending']), blocked['pending'])
        self.assertEqual((self.root / 'practice/Q01-old.md').read_text(encoding='utf-8'), old_summary)

        # 2) Explicitly preserving old-version feedback via legacy_quiz_version succeeds as verified_with_pending,
        #    clearly separated as an older-version pending-review record instead of attributed to v2.
        legacy_run = self.begin('feedback', [{'path': 'practice/Q01-legacy.md', 'kind': 'feedback', 'freshness': 'new'}],
                                question_refs=[{'id': 'Q01', 'path': 'quizzes/Q01.html', 'legacy_quiz_version': ver1}])
        self.output('practice/Q01-legacy.md', old_summary)
        legacy_done = delivery.finish_course(self.root, legacy_run['run'],
                                             checkpoint_draft='Preserved Q01 v1 feedback as legacy pending review.')
        self.assertEqual(legacy_done['status'], 'verified_with_pending', legacy_done)
        fb_art = next(i for i in legacy_done['artifacts_checked'] if i['path'] == 'practice/Q01-legacy.md')
        self.assertEqual(fb_art['quiz_version_match'], 'legacy_unmatched')
        receipt_legacy = (self.root / 'delivery.md').read_text(encoding='utf-8')
        self.assertIn('旧版测验待核对记录', receipt_legacy)
        self.assertIn('未归入新版题目', receipt_legacy)
        self.assertNotIn('批改引用题目：Q01', receipt_legacy)

        # 3) Matching v2 feedback referencing v2 quizzes/Q01.html verifies cleanly as matched.
        match_run = self.begin('feedback', [{'path': 'practice/Q01-v2.md', 'kind': 'feedback', 'freshness': 'new'}],
                               question_refs=[{'id': 'Q01', 'path': 'quizzes/Q01.html', 'quiz_version': ver2}])
        v2_summary = (
            '### 交互测验反馈：PHAS0001 · 放射性衰变\n'
            f'测验版本：quiz_version={ver2}\n'
            '模式：模拟考（已交卷锁定）\n'
            '- 1. [q-1] (衰减常数) | attempted=true | outcome=correct\n'
        )
        self.output('practice/Q01-v2.md', v2_summary)
        match_done = delivery.finish_course(self.root, match_run['run'],
                                            checkpoint_draft='Recorded verified Q01 v2 feedback.')
        self.assertEqual(match_done['status'], 'verified', match_done)
        fb_v2 = next(i for i in match_done['artifacts_checked'] if i['path'] == 'practice/Q01-v2.md')
        self.assertEqual(fb_v2['quiz_version_match'], 'matched')
        self.assertIn(f'批改引用题目：Q01 (quizzes/Q01.html, quiz_version={ver2})',
                      (self.root / 'delivery.md').read_text(encoding='utf-8'))

    def test_status_reports_inbox_side_notes_uncovered_exams_pending_blockers_and_legacy_readonly(self):
        self.setup()
        # Drop an unarchived file in inbox/, an aside note in side-notes/, and an exam material without brief coverage.
        (self.materials / 'inbox' / 'week2-sheet.pdf').write_text('New inbox worksheet')
        records.write_record(self.root, 'side-notes/S01.md', 'aside', 'absent',
                             '# Quick question\nClarified sign convention.')
        exam_src = self.home / '2025-paper.pdf'
        exam_src.write_text('Synthetic 2025 past paper')
        exam_entry = self.move(exam_src, 'exams')

        # Strictly read-only & zero material hashing: patch files.sha_file to blow up if called.
        before_entries = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob('*'))
        with patch.object(files, 'sha_file', side_effect=AssertionError('status must not hash materials')):
            snap = delivery.course_status(self.root)
        after_entries = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob('*'))
        self.assertEqual(before_entries, after_entries)

        self.assertEqual(snap['status'], 'ok')
        self.assertTrue(snap['read_only'])
        self.assertFalse(snap['blocked'])
        self.assertTrue(snap['has_manifest'])
        self.assertTrue(snap['manifest_valid'])
        self.assertEqual(snap['course_id'], 'SYNTHETIC')
        self.assertEqual(snap['inbox']['file_count'], 1)
        self.assertEqual(snap['inbox']['files'], ['week2-sheet.pdf'])
        self.assertEqual(snap['side_notes'], ['side-notes/S01.md'])
        self.assertEqual(snap['outputs']['side_notes'], 1)
        self.assertTrue(snap['exam_coverage']['needs_analysis_update'])
        self.assertEqual(snap['exam_coverage']['brief_uncovered_ids'], [exam_entry['id']])
        self.assertEqual(snap['exam_coverage']['detail_uncovered_ids'], [exam_entry['id']])
        self.assertEqual(snap['last_delivery']['status'], 'verified')
        self.assertTrue(any('inbox' in a for a in snap['suggested_actions']))
        self.assertTrue(any('exam-analysis' in a for a in snap['suggested_actions']))

        # Cover the exam paper in brief + internal detail and verify exam_coverage clears.
        self.output('exam/brief.md', self.exam_tag(exam_entry) + '## Scope\n2025 paper analyzed.')
        self.output('exam/profile.md', self.exam_tag(exam_entry) + 'Detailed question breakdown for 2025 paper.')
        covered = delivery.course_status(self.root)
        self.assertFalse(covered['exam_coverage']['needs_analysis_update'])
        self.assertEqual(covered['exam_coverage']['brief_uncovered_ids'], [])
        self.assertEqual(covered['exam_coverage']['detail_uncovered_ids'], [])

        # Valid pending journals must report blocked=True cleanly (exit 0 via CLI) with executable recovery commands.
        rec_j = self.root / records.PENDING
        mv_j = self.root / files.MOVE_PENDING
        brief_prev = (self.root / 'exam/brief.md').read_text(encoding='utf-8')
        rec_j.write_text(json.dumps({
            'version': 2,
            'role': 'analyst',
            'decision': 'finish',
            'updates': [{
                'path': 'exam/brief.md',
                'expected': records.digest(brief_prev.encode('utf-8')),
                'content': brief_prev + '\nAppended update.\n',
                'previous': brief_prev,
            }],
        }))
        reg_text = (self.root / 'materials.json').read_text(encoding='utf-8')
        exam_canonical = exam_entry['path']
        exam_digest = exam_entry['source_sha256']
        mv_j.write_text(json.dumps({
            'schema_version': 1,
            'registry_before': reg_text,
            'registry_after': reg_text,
            'stage': None,
            'target': {'path': exam_canonical, 'sha256': exam_digest, 'created': False, 'identity': None},
            'sources': [{'path': exam_canonical, 'sha256': exam_digest, 'remove': False}],
        }))
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / 'course_delivery.py'), 'status', '--root', str(self.root)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cli_snap = json.loads(proc.stdout)
        self.assertEqual(cli_snap['status'], 'blocked')
        self.assertTrue(cli_snap['blocked'])
        self.assertFalse(cli_snap['pending_record_bundle']['corrupted'])
        self.assertEqual(cli_snap['pending_record_bundle']['owner'], 'analyst')
        self.assertEqual(cli_snap['pending_record_bundle']['paths'], ['exam/brief.md'])
        self.assertFalse(cli_snap['pending_move_recovery']['corrupted'])
        self.assertEqual(cli_snap['pending_move_recovery']['target_path'], exam_canonical)
        self.assertTrue(any('course_records.py recover' in a and '--role analyst' in a for a in cli_snap['recovery_actions']))
        self.assertTrue(any('course_files.py move-recover' in a for a in cli_snap['recovery_actions']))

        # Corrupted pending journals + malformed delivery.json must NEVER crash status or emit unexecutable commands.
        rec_j.write_text(json.dumps({'version': 2, 'role': 'analyst', 'decision': 'finish',
                                     'updates': [{'path': 'exam/brief.md'}]}))
        mv_j.write_text(json.dumps({'schema_version': 1, 'stage': '/tmp/.intake-move-1',
                                    'target': {'path': exam_canonical},
                                    'sources': [{'path': str(exam_src)}]}))
        delivery_json = self.root / 'delivery.json'
        orig_delivery = delivery_json.read_text(encoding='utf-8')
        delivery_json.write_text(json.dumps({'run': 'abc', 'status': 'verified', 'errors': 123, 'pending': 'bad'}))
        bad_proc = subprocess.run(
            [sys.executable, str(SCRIPTS / 'course_delivery.py'), 'status', '--root', str(self.root)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(bad_proc.returncode, 0, bad_proc.stderr)
        bad_snap = json.loads(bad_proc.stdout)
        self.assertEqual(bad_snap['status'], 'blocked')
        self.assertTrue(bad_snap['blocked'])
        self.assertTrue(bad_snap['pending_record_bundle']['corrupted'])
        self.assertTrue(bad_snap['pending_move_recovery']['corrupted'])
        self.assertIsNone(bad_snap['last_delivery'])
        self.assertFalse(any('course_records.py recover' in a for a in bad_snap['recovery_actions']))
        self.assertFalse(any('course_files.py move-recover' in a for a in bad_snap['recovery_actions']))
        self.assertTrue(any('Pending record journal' in w for w in bad_snap['warnings']))
        self.assertTrue(any('Pending move journal' in w for w in bad_snap['warnings']))
        self.assertTrue(any('delivery.json' in w for w in bad_snap['warnings']))
        self.assertEqual(bad_snap['course_id'], 'SYNTHETIC')
        delivery_json.write_text(orig_delivery)
        rec_j.unlink()
        mv_j.unlink()

        # Manifest-less legacy course root must be readable with zero filesystem mutation (no .course-records.lock created).
        legacy_root = self.base / 'Legacy-course'
        legacy_root.mkdir()
        (legacy_root / 'course.md').write_text('# Legacy Course\n')
        (legacy_root / 'current.md').write_text('# Checkpoint\nStopped at Lecture 3.\n')
        (legacy_root / 'study-plan.md').write_text('# Plan\nContinue Lecture 4.\n')
        legacy_before = sorted(p.relative_to(legacy_root).as_posix() for p in legacy_root.rglob('*'))
        legacy_snap = delivery.course_status(legacy_root)
        legacy_after = sorted(p.relative_to(legacy_root).as_posix() for p in legacy_root.rglob('*'))
        self.assertEqual(legacy_before, legacy_after)
        self.assertEqual(legacy_snap['status'], 'ok')
        self.assertTrue(legacy_snap['is_existing_course'])
        self.assertFalse(legacy_snap['has_manifest'])
        self.assertIsNone(legacy_snap['inbox'])
        self.assertTrue(legacy_snap['core_files']['current.md']['exists'])
        self.assertNotEqual(legacy_snap['current_sha256'], 'absent')
        self.assertEqual(legacy_snap['active_teaching_constraints'], [])

        # Pinned teaching constraints (including nested 常驻底色 / 情境步幅 subheadings) are surfaced by status.
        (legacy_root / 'current.md').write_text(
            '# Checkpoint\n\n## 当前生效讲法约束\n'
            '### 常驻底色\n'
            '- [常驻] 中英双语术语，沿用老师官方符号\n'
            '### 情境步幅\n'
            '- [情境·新课] 零基础细步：先给 3 行推导骨架再展开子步骤，禁用“显然/易得”\n'
            '- [情境·考前] 高密度串讲：直接聚焦考点与老师采分点\n\n'
            '## 当前位置\n- 已讲到第 3 讲。\n',
            encoding='utf-8',
        )
        pinned_snap = delivery.course_status(legacy_root)
        self.assertEqual(
            pinned_snap['active_teaching_constraints'],
            [
                '[常驻] 中英双语术语，沿用老师官方符号',
                '[情境·新课] 零基础细步：先给 3 行推导骨架再展开子步骤，禁用“显然/易得”',
                '[情境·考前] 高密度串讲：直接聚焦考点与老师采分点',
            ],
        )

    def test_begin_next_and_setup_handoffs_only_target_batch_activities(self):
        setup_run = self.begin('setup')
        self.assertIsNotNone(setup_run['setup_handoffs'])
        self.assertIn('Move and classify', setup_run['next'])
        self.move(self.source)
        self.move(self.captions, 'transcripts')
        self.core()
        self.assertEqual(delivery.finish_course(self.root, setup_run['run'])['status'], 'verified')

        lesson_run = self.begin('lesson', [
            {'path': 'lessons/L01.md', 'kind': 'lesson', 'freshness': 'new'},
            {'path': 'notes/chapters/C01.html', 'kind': 'notes', 'freshness': 'new'},
        ])
        self.assertIsNone(lesson_run['setup_handoffs'])
        self.assertNotIn('Move and classify', lesson_run['next'])
        self.assertIn('lesson', lesson_run['next'])

    def test_feedback_question_ref_id_binding_and_quiz_version_enforcement(self):
        self.setup()
        records.write_record(self.root, 'questions/prompts/P01.md', 'questions', 'absent', '# P01\nCompute lambda.\n')
        ver = 'abcdef123456'
        quiz_html = (
            '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"></head>'
            f'<body data-mode="practice" data-quiz-version="{ver}">'
            '<article data-question-card data-qid="q-decay-const"><p>Q1</p></article>'
            '</body></html>'
        )
        records.write_record(self.root, 'quizzes/Q01.html', 'questions', 'absent', quiz_html)

        # Mismatched id vs prompt filename stem is rejected without explicit alias_reason.
        with self.assertRaisesRegex(ValueError, 'does not match'):
            self.begin('feedback', [{'path': 'practice/P02.md', 'kind': 'feedback', 'freshness': 'new'}],
                       question_refs=[{'id': 'P02', 'path': 'questions/prompts/P01.md'}])

        # Sub-ID prefix (P01-a -> P01.md) is accepted cleanly.
        sub_run = self.begin('feedback', [{'path': 'practice/P01-a.md', 'kind': 'feedback', 'freshness': 'new'}],
                             question_refs=[{'id': 'P01-a', 'path': 'questions/prompts/P01.md'}])
        self.assertEqual(sub_run['question_refs'][0]['id'], 'P01-a')

        # Explicit alias_reason allows verified cross-numbered reference.
        alias_run = self.begin('feedback', [{'path': 'practice/P02.md', 'kind': 'feedback', 'freshness': 'new'}],
                               question_refs=[{'id': 'P02', 'path': 'questions/prompts/P01.md',
                                               'alias_reason': 'Lecturer sheet numbered P01 as Q2'}])
        self.assertEqual(alias_run['question_refs'][0]['alias_reason'], 'Lecturer sheet numbered P01 as Q2')

        # Quiz reference accepts actual data-qid inside HTML and rejects unrelated id.
        with self.assertRaisesRegex(ValueError, 'does not match'):
            self.begin('feedback', [{'path': 'practice/Q01-fb.md', 'kind': 'feedback', 'freshness': 'new'}],
                       question_refs=[{'id': 'q-unrelated', 'path': 'quizzes/Q01.html'}])

        # Feedback referencing versioned quizzes/Q01.html WITHOUT quiz_version= is blocked.
        missing_ver_run = self.begin('feedback', [{'path': 'practice/Q01-nover.md', 'kind': 'feedback', 'freshness': 'new'}],
                                     question_refs=[{'id': 'q-decay-const', 'path': 'quizzes/Q01.html'}])
        self.output('practice/Q01-nover.md', '# Feedback\nPhoto transcript without version stamp.\n')
        self.output('current.md', '# Checkpoint\nUpdated after photo grading attempt.\n')
        blocked = delivery.finish_course(self.root, missing_ver_run['run'])
        self.assertEqual(blocked['status'], 'incomplete')
        self.assertTrue(any('unverified_quiz_version' in e for e in blocked['errors']), blocked['errors'])

        # Explicit unverified_quiz_version=True preserves raw photo feedback as verified_with_pending.
        unver_run = self.begin('feedback', [{'path': 'practice/Q01-blurry.md', 'kind': 'feedback', 'freshness': 'new'}],
                               question_refs=[{'id': 'q-decay-const', 'path': 'quizzes/Q01.html',
                                               'unverified_quiz_version': True}],
                               keep_checkpoint=True)
        self.output('practice/Q01-blurry.md', '# Blurry paper photo feedback\nVersion stamp unreadable.\n')
        unver_res = delivery.finish_course(self.root, unver_run['run'])
        self.assertEqual(unver_res['status'], 'verified_with_pending', unver_res)
        self.assertIn('待核对测验版本记录', (self.root / 'delivery.md').read_text(encoding='utf-8'))

        # Declaring unverified_quiz_version=True when feedback actually contains a readable quiz_version= is rejected.
        bad_unver_run = self.begin('feedback', [{'path': 'practice/Q01-hasver.md', 'kind': 'feedback', 'freshness': 'new'}],
                                   question_refs=[{'id': 'Q01', 'path': 'quizzes/Q01.html',
                                                   'unverified_quiz_version': True}],
                                   keep_checkpoint=True)
        self.output('practice/Q01-hasver.md', f'# Feedback\nquiz_version={ver}\nAnswered Q1.\n')
        bad_unver_res = delivery.finish_course(self.root, bad_unver_run['run'])
        self.assertEqual(bad_unver_res['status'], 'incomplete')
        self.assertTrue(any('already declares a readable quiz_version' in e for e in bad_unver_res['errors']), bad_unver_res['errors'])

    def test_feedback_keep_checkpoint_and_unchanged_freshness(self):
        self.setup()
        records.write_record(self.root, 'questions/prompts/P01.md', 'questions', 'absent', '# P01\nCheck unit.\n')
        cp_before = (self.root / 'current.md').read_bytes()

        run = self.begin('feedback', [{'path': 'practice/P01.md', 'kind': 'feedback', 'freshness': 'new'}],
                         question_refs=[{'id': 'P01', 'path': 'questions/prompts/P01.md'}],
                         keep_checkpoint=True)
        self.output('practice/P01.md', '# P01 feedback\nConfirmed step 2 algebra; no route change.\n')
        res = delivery.finish_course(self.root, run['run'])
        self.assertEqual(res['status'], 'verified', res)
        self.assertEqual((self.root / 'current.md').read_bytes(), cp_before)

        # If current.md actually changes when keep_checkpoint=True declared unchanged, finish must catch it.
        run2 = self.begin('feedback', [{'path': 'practice/P01-b.md', 'kind': 'feedback', 'freshness': 'new'}],
                          question_refs=[{'id': 'P01', 'path': 'questions/prompts/P01.md'}],
                          keep_checkpoint=True)
        self.output('practice/P01-b.md', '# P01 second feedback\nThe student checked the sign.')
        self.output('current.md', '# Checkpoint\nUnexpectedly modified despite keep_checkpoint=True.\n')
        res2 = delivery.finish_course(self.root, run2['run'])
        self.assertEqual(res2['status'], 'incomplete')
        self.assertTrue(any('changed unexpectedly' in e for e in res2['errors']), res2['errors'])

    def test_extract_teaching_constraints_ignores_fences_and_stops_at_prose(self):
        sample = (
            '# Current Checkpoint\n\n'
            '```markdown\n'
            '## 当前生效讲法约束\n'
            '- fake-rule-inside-code-fence\n'
            '```\n\n'
            '## 当前生效讲法约束\n'
            '> 只保留当前情境规则\n'
            '- [常驻] 中英双语术语，沿用老师官方符号\n'
            '- [情境·新课] 先给 3 行推导骨架再展开子步骤\n\n'
            '当前已停在第 3 讲，下一次先看图 2.1 再推边界条件。\n'
            '- 这是普通断点列表，不该被误当作讲法约束\n'
        )
        self.assertEqual(
            delivery._extract_teaching_constraints(sample),
            [
                '[常驻] 中英双语术语，沿用老师官方符号',
                '[情境·新课] 先给 3 行推导骨架再展开子步骤',
            ],
        )

    def test_status_recovery_commands_shell_quote_and_separate_decisions(self):
        fancy_home = self.base / 'PHAS 0022 (物理 课程)'
        fancy_home.mkdir()
        fancy_root = fancy_home / '学习产出'
        fancy_src = fancy_home / 'lecture 1.md'
        fancy_src.write_text('Lecture 1 content for quoting test.', encoding='utf-8')
        run = delivery.begin_course(fancy_home, fancy_root, activity='setup', course_id='PHAS0022')
        moved = files.import_material(
            fancy_root,
            {'path': str(fancy_src), 'sha256': files.sha_file(fancy_src), 'category': 'lectures',
             'chapters': [{'chapter': 'C01', 'locator': 'Sec 1'}], 'inspection': 'Inspected.'},
            files.sha_file(fancy_root / 'materials.json'),
        )
        for p in delivery.SETUP_FILES:
            records.write_record(fancy_root, p, 'main', records.read_record(fancy_root, p)['sha256'], '# ' + p + '\nContent.')
        self.assertEqual(delivery.finish_course(fancy_root, run['run'])['status'], 'verified')

        # 1) Record journal (decision=finish) + move journal emit separate shell-quoted commands (never finish|abort).
        rec_j = fancy_root / records.PENDING
        mv_j = fancy_root / files.MOVE_PENDING
        cp_prev = (fancy_root / 'current.md').read_text(encoding='utf-8')
        rec_j.write_text(json.dumps({
            'version': 2, 'role': 'main', 'decision': 'finish',
            'updates': [{'path': 'current.md', 'expected': records.digest(cp_prev.encode('utf-8')),
                         'content': cp_prev + '\nNext.', 'previous': cp_prev}],
        }), encoding='utf-8')
        reg_text = (fancy_root / 'materials.json').read_text(encoding='utf-8')
        mv_j.write_text(json.dumps({
            'schema_version': 1, 'registry_before': reg_text, 'registry_after': reg_text, 'stage': None,
            'target': {'path': moved['path'], 'sha256': moved['source_sha256'], 'created': False, 'identity': None},
            'sources': [{'path': moved['path'], 'sha256': moved['source_sha256'], 'remove': False}],
        }), encoding='utf-8')

        snap = delivery.course_status(fancy_root)
        self.assertEqual(snap['status'], 'blocked')
        self.assertFalse(any('finish|abort' in cmd for cmd in snap['recovery_actions']))
        self.assertEqual(len(snap['recovery_specs']), 4)
        for spec in snap['recovery_specs']:
            self.assertIn(spec['decision'], ('finish', 'abort'))
            self.assertTrue(Path(spec['script']).is_file())
            self.assertEqual(shlex.split(spec['command']), spec['argv'])
            self.assertIn(str(fancy_root), spec['argv'])

        # 2) Abort-locked record journal emits ONLY abort (never finish).
        mv_j.unlink()
        rec_j.write_text(json.dumps({
            'version': 2, 'role': 'main', 'decision': 'abort',
            'updates': [{'path': 'current.md', 'expected': records.digest(cp_prev.encode('utf-8')),
                         'content': cp_prev + '\nNext.', 'previous': cp_prev}],
        }), encoding='utf-8')
        abort_snap = delivery.course_status(fancy_root)
        self.assertEqual(abort_snap['pending_record_bundle']['allowed_decisions'], ['abort'])
        self.assertEqual([s['decision'] for s in abort_snap['recovery_specs']], ['abort'])
        self.assertEqual(shlex.split(abort_snap['recovery_actions'][0]), abort_snap['recovery_specs'][0]['argv'])
        rec_j.unlink()

    def test_external_materials_run_labels_readonly_source_instead_of_inbox(self):
        ext_course = self.base / 'Real-PHAS0049'
        ext_mat = ext_course / '资料'
        (ext_mat / 'lectures').mkdir(parents=True)
        ext_lec = ext_mat / 'lectures' / 'L01.md'
        ext_lec.write_text('# External Lecture 1\nRead-only source material.\n', encoding='utf-8')

        trial_home = self.base / 'Trial-Isolated-Run'
        trial_home.mkdir()
        trial_root = trial_home / '学习产出'
        files.init_course(trial_root, ext_mat, 'PHAS0049-TRIAL', materials_access='read_only')
        for p in delivery.SETUP_FILES:
            records.write_record(trial_root, p, 'main', records.read_record(trial_root, p)['sha256'], '# ' + p + '\nTrial.')

        run = delivery.begin_course(
            trial_home, trial_root, activity='lesson',
            request={'expected': [
                {'path': 'lessons/L01.md', 'kind': 'lesson', 'freshness': 'new'},
                {'path': 'notes/chapters/C01.html', 'kind': 'notes', 'freshness': 'new'},
            ]},
            materials_root=ext_mat,
        )
        records.write_record(trial_root, 'lessons/L01.md', 'main', 'absent', '# Lesson 1\nSubstantive trial lesson.\n')
        records.write_record(trial_root, 'notes/chapters/C01.html', 'notes', 'absent',
                             '<!doctype html><html lang="zh-CN"><body><main>C01 notes</main></body></html>')
        records.write_record(trial_root, 'current.md', 'main', records.read_record(trial_root, 'current.md')['sha256'],
                             '# Checkpoint\nFinished L01 in trial.\n')
        res = delivery.finish_course(trial_root, run['run'])
        self.assertEqual(res['status'], 'verified', res)
        self.assertTrue(res['external_materials'])

        portal_text = (trial_home / delivery.PORTAL).read_text(encoding='utf-8')
        index_md_text = (trial_root / 'index.md').read_text(encoding='utf-8')
        index_html_text = (trial_root / 'index.html').read_text(encoding='utf-8')
        receipt_text = (trial_root / 'delivery.md').read_text(encoding='utf-8')
        for txt in (portal_text, index_md_text, index_html_text, receipt_text):
            self.assertIn('外部只读资料', txt)
            self.assertIn(str(ext_mat), txt)
        self.assertNotIn('新增课程资料投递箱', portal_text)
        self.assertNotIn('新增资料放入', index_md_text)

    def test_cross_chapter_quiz_per_question_note_href_anchor_verification(self):
        self.setup()
        records.write_record(
            self.root, 'notes/chapters/C01.html', 'notes', 'absent',
            '<!doctype html><html lang="zh-CN"><body><section id="sec-c1">C01</section></body></html>',
        )
        records.write_record(
            self.root, 'notes/chapters/C02.html', 'notes', 'absent',
            '<!doctype html><html lang="zh-CN"><body><section id="sec-c2">C02</section></body></html>',
        )
        quiz_run = self.begin('quiz', [{'path': 'quizzes/Q-mix.html', 'kind': 'quiz', 'freshness': 'new'}])
        ok_quiz = (
            '<!doctype html><html lang="zh-CN"><body data-quiz-version="112233445566">'
            '<a href="../notes/chapters/C01.html#sec-c1">C01 backlink</a>'
            '<a href="../notes/chapters/C02.html#sec-c2">C02 backlink</a>'
            '</body></html>'
        )
        records.write_record(self.root, 'quizzes/Q-mix.html', 'questions', 'absent', ok_quiz)
        self.output('current.md', '# Checkpoint\nPublished mixed chapter quiz.\n')
        ok_res = delivery.finish_course(self.root, quiz_run['run'])
        self.assertEqual(ok_res['status'], 'verified', ok_res)

        # Missing anchor in chapter 2 must be caught on finish.
        bad_run = self.begin('quiz', [{'path': 'quizzes/Q-mix.html', 'kind': 'quiz', 'freshness': 'changed'}])
        bad_quiz = ok_quiz.replace('#sec-c2', '#sec-missing-c2')
        records.write_record(self.root, 'quizzes/Q-mix.html', 'questions',
                             records.read_record(self.root, 'quizzes/Q-mix.html')['sha256'], bad_quiz)
        self.output('current.md', '# Checkpoint\nUpdated mixed quiz with broken C02 anchor.\n')
        bad_res = delivery.finish_course(self.root, bad_run['run'])
        self.assertEqual(bad_res['status'], 'incomplete')
        self.assertTrue(any('sec-missing-c2' in e for e in bad_res['errors']), bad_res['errors'])

    def test_feedback_per_file_binding_for_multi_quiz_mixed_prompt_and_unversioned_html(self):
        self.setup()
        ver_a = 'aaaa11112222'
        ver_b = 'bbbb33334444'
        records.write_record(self.root, 'questions/prompts/P01.md', 'questions', 'absent', '# P01\nPlain prompt.\n')
        records.write_record(
            self.root, 'quizzes/Q01.html', 'questions', 'absent',
            f'<!doctype html><html><body data-quiz-version="{ver_a}"><article data-qid="Q01">A</article></body></html>',
        )
        records.write_record(
            self.root, 'quizzes/Q02.html', 'questions', 'absent',
            f'<!doctype html><html><body data-quiz-version="{ver_b}"><article data-qid="Q02">B</article></body></html>',
        )
        records.write_record(
            self.root, 'quizzes/Q-old.html', 'questions', 'absent',
            '<!doctype html><html><body><article data-qid="Q-old">Legacy unversioned quiz</article></body></html>',
        )

        # 1) Two quizzes in the same run: supplying only Q01's version MUST NOT pass Q02.
        two_q = self.begin(
            'feedback',
            [
                {'path': 'practice/Q01.md', 'kind': 'feedback', 'freshness': 'new'},
                {'path': 'practice/Q02.md', 'kind': 'feedback', 'freshness': 'new'},
            ],
            question_refs=[
                {'id': 'Q01', 'path': 'quizzes/Q01.html'},
                {'id': 'Q02', 'path': 'quizzes/Q02.html'},
            ],
            keep_checkpoint=True,
        )
        self.output('practice/Q01.md', f'# Q01 Feedback\nquiz_version={ver_a}\nDone.\n')
        self.output('practice/Q02.md', '# Q02 Feedback\nForgot to copy quiz version.\n')
        blocked_two = delivery.finish_course(self.root, two_q['run'])
        self.assertEqual(blocked_two['status'], 'incomplete')
        self.assertTrue(any('practice/Q02.md' in e and ver_b in e for e in blocked_two['errors']), blocked_two['errors'])

        # Repair Q02 feedback with ver_b -> passes cleanly.
        self.output('practice/Q02.md', f'# Q02 Feedback\nquiz_version={ver_b}\nDone.\n')
        fixed_two = delivery.finish_course(self.root, two_q['run'])
        self.assertEqual(fixed_two['status'], 'verified', fixed_two)

        # 2) Same run mixing a versioned quiz and a plain prompt: plain prompt must NOT be asked for quiz_version.
        mixed = self.begin(
            'feedback',
            [
                {'path': 'practice/session-quiz.md', 'kind': 'feedback', 'freshness': 'new', 'question_refs': ['Q01']},
                {'path': 'practice/session-prompt.md', 'kind': 'feedback', 'freshness': 'new', 'question_refs': ['P01']},
            ],
            question_refs=[
                {'id': 'Q01', 'path': 'quizzes/Q01.html'},
                {'id': 'P01', 'path': 'questions/prompts/P01.md'},
            ],
            keep_checkpoint=True,
        )
        self.output('practice/session-quiz.md', f'# Quiz Q01 Feedback\nquiz_version={ver_a}\nAnswered.\n')
        self.output('practice/session-prompt.md', '# Plain Prompt P01 Feedback\nChecked algebra step 2.\n')
        mixed_res = delivery.finish_course(self.root, mixed['run'])
        self.assertEqual(mixed_res['status'], 'verified', mixed_res)

        # Ambiguous multi-file feedback without explicit bindings fails fast at begin.
        with self.assertRaisesRegex(ValueError, 'Ambiguous feedback binding'):
            self.begin(
                'feedback',
                [
                    {'path': 'practice/batch-1.md', 'kind': 'feedback', 'freshness': 'new'},
                    {'path': 'practice/batch-2.md', 'kind': 'feedback', 'freshness': 'new'},
                ],
                question_refs=[
                    {'id': 'Q01', 'path': 'quizzes/Q01.html'},
                    {'id': 'P01', 'path': 'questions/prompts/P01.md'},
                ],
                keep_checkpoint=True,
            )

        # 3) Legacy unversioned HTML (no data-quiz-version) + paper feedback without version + unverified_quiz_version=True
        #    must succeed as verified_with_pending instead of falsely claiming a readable version was present.
        unver_old = self.begin(
            'feedback',
            [{'path': 'practice/Q-old.md', 'kind': 'feedback', 'freshness': 'new'}],
            question_refs=[{'id': 'Q-old', 'path': 'quizzes/Q-old.html', 'unverified_quiz_version': True}],
            keep_checkpoint=True,
        )
        self.output('practice/Q-old.md', '# Paper photo feedback\nOld printout without version stamp.\n')
        unver_old_res = delivery.finish_course(self.root, unver_old['run'])
        self.assertEqual(unver_old_res['status'], 'verified_with_pending', unver_old_res)
        self.assertFalse(unver_old_res['errors'])
        self.assertIn('待核对测验版本记录', (self.root / 'delivery.md').read_text(encoding='utf-8'))

    def test_persisted_readonly_materials_blocks_status_inbox_intake_and_import_while_writable_external_works(self):
        ext_course = self.base / 'Owner-Course'
        ext_mat = ext_course / '资料'
        (ext_mat / 'inbox').mkdir(parents=True)
        (ext_mat / 'lectures').mkdir(parents=True)
        (ext_mat / 'inbox' / 'waiting.pdf').write_text('Pending file in owning course inbox', encoding='utf-8')
        ext_lec = ext_mat / 'lectures' / 'L01.md'
        ext_lec.write_text('# External Lecture\nContent.\n', encoding='utf-8')

        # A) Persisted read_only reference course: init does NOT create extra folders, import/intake blocked, status omits inbox.
        trial_home = self.base / 'Readonly-Trial'
        trial_home.mkdir()
        trial_root = trial_home / '学习产出'
        init_res = files.init_course(trial_root, ext_mat, 'TRIAL-RO', materials_access='read_only')
        self.assertEqual(init_res['materials_access'], 'read_only')
        self.assertIsNone(init_res['inbox'])
        self.assertFalse((ext_mat / 'exams').exists(), 'read_only init must not create folders inside external materials_root')

        with self.assertRaisesRegex(ValueError, 'read-only'):
            files.import_material(
                trial_root,
                {'path': str(ext_lec), 'sha256': files.sha_file(ext_lec), 'category': 'lectures',
                 'chapters': [{'chapter': 'C01', 'locator': 'p1'}], 'inspection': 'Test'},
                files.sha_file(trial_root / 'materials.json'),
                mode='copy',
            )

        for p in delivery.SETUP_FILES:
            records.write_record(trial_root, p, 'main', records.read_record(trial_root, p)['sha256'], '# ' + p + '\nTrial.')

        ro_status = delivery.course_status(trial_root)
        self.assertEqual(ro_status['materials_access'], 'read_only')
        self.assertTrue(ro_status['external_readonly_materials'])
        self.assertIsNone(ro_status['inbox'])
        self.assertFalse(any('begin(intake)' in a for a in ro_status['suggested_actions']), ro_status['suggested_actions'])

        with self.assertRaisesRegex(ValueError, 'read-only'):
            delivery.begin_course(trial_home, trial_root, activity='intake')

        # Standalone index build (without passing course_home) still labels read-only external source.
        targets = {p: records.digest(delivery.state_bytes(trial_root / p)) for p in files.INDEX_PATHS}
        idx_res = files.build_indexes(trial_root, files.sha_file(trial_root / 'materials.json'), targets)
        self.assertIsNone(idx_res['inbox'])
        self.assertIn('外部只读资料', (trial_root / 'index.html').read_text(encoding='utf-8'))

        # B) Explicitly authorized external writable materials_root continues to support status inbox & intake.
        auth_home = self.base / 'Authorized-External'
        auth_home.mkdir()
        auth_root = auth_home / '学习产出'
        files.init_course(auth_root, ext_mat, 'AUTH-WR', materials_access='writable')
        for p in delivery.SETUP_FILES:
            records.write_record(auth_root, p, 'main', records.read_record(auth_root, p)['sha256'], '# ' + p + '\nAuth.')

        wr_status = delivery.course_status(auth_root)
        self.assertEqual(wr_status['materials_access'], 'writable')
        self.assertFalse(wr_status['external_readonly_materials'])
        self.assertIsNotNone(wr_status['inbox'])
        self.assertEqual(wr_status['inbox']['file_count'], 1)
        self.assertTrue(any('begin(intake)' in a for a in wr_status['suggested_actions']), wr_status['suggested_actions'])

        intake_run = delivery.begin_course(auth_home, auth_root, activity='intake')
        self.assertEqual(intake_run['supplied_files'], 1)
        self.assertEqual(intake_run['materials_access'], 'writable')

    def test_legacy_unflagged_readonly_manifest_blocks_import_batch_setup_and_migrates_via_set_access(self):
        ext_course = self.base / 'Legacy-Owner'
        ext_mat = ext_course / '资料'
        (ext_mat / 'inbox').mkdir(parents=True)
        (ext_mat / 'lectures').mkdir(parents=True)
        inbox_file = ext_mat / 'inbox' / 'sheet.pdf'
        inbox_file.write_text('Original owner inbox worksheet', encoding='utf-8')

        trial_home = self.base / 'Legacy-Trial'
        trial_home.mkdir()
        trial_root = trial_home / '学习产出'
        # Simulate an old-format materials.json without materials_access pointing to an external directory.
        old_manifest = {
            'schema_version': 1,
            'course_id': 'LEGACY-RO',
            'materials_root': str(ext_mat),
            'source_roots': [str(ext_mat)],
            'entries': [],
        }
        records.write_record(trial_root, 'materials.json', 'main', 'absent', json.dumps(old_manifest, indent=2) + '\n')
        for p in delivery.SETUP_FILES:
            records.write_record(trial_root, p, 'main', records.read_record(trial_root, p)['sha256'], '# ' + p + '\nLegacy.')

        # 1) status, init, import, import-batch, begin(setup), begin(intake) ALL agree it is read-only.
        snap = delivery.course_status(trial_root)
        self.assertEqual(snap['materials_access'], 'read_only')
        self.assertTrue(snap['external_readonly_materials'])
        self.assertIsNone(snap['inbox'])

        reinit = files.init_course(trial_root, ext_mat, 'LEGACY-RO')
        self.assertFalse(reinit['changed'])
        self.assertEqual(reinit['materials_access'], 'read_only')
        self.assertIsNone(reinit['inbox'])

        with self.assertRaisesRegex(ValueError, 'set-access'):
            files.init_course(trial_root, ext_mat, 'LEGACY-RO', materials_access='read_only')

        item = {
            'path': str(inbox_file), 'sha256': files.sha_file(inbox_file),
            'category': 'exercises', 'chapters': [{'chapter': 'C01', 'locator': 'p1'}], 'inspection': 'Test',
        }
        sha0 = files.sha_file(trial_root / 'materials.json')
        with self.assertRaisesRegex(ValueError, 'read-only'):
            files.import_material(trial_root, item, sha0)
        with self.assertRaisesRegex(ValueError, 'read-only'):
            files.import_materials_batch(trial_root, [item], sha0)
        self.assertTrue(inbox_file.is_file(), 'Read-only block must leave owner inbox untouched')

        for act in ('setup', 'intake'):
            with self.assertRaisesRegex(ValueError, 'read-only'):
                delivery.begin_course(trial_home, trial_root, activity=act)

        # 2) Explicit migration via set_materials_access persists read_only, then writable when authorized.
        mig_ro = files.set_materials_access(trial_root, 'read_only', sha0)
        self.assertEqual(mig_ro['materials_access'], 'read_only')
        self.assertIsNone(mig_ro['inbox'])
        self.assertFalse(files.init_course(trial_root, ext_mat, 'LEGACY-RO', materials_access='read_only')['changed'])

        mig_wr = files.set_materials_access(trial_root, 'writable', mig_ro['sha256'])
        self.assertEqual(mig_wr['materials_access'], 'writable')
        self.assertIsNotNone(mig_wr['inbox'])
        wr_snap = delivery.course_status(trial_root)
        self.assertEqual(wr_snap['materials_access'], 'writable')
        self.assertEqual(wr_snap['inbox']['file_count'], 1)
        moved = files.import_material(trial_root, item, mig_wr['sha256'])
        self.assertTrue(Path(moved['path']).is_file())

    def test_feedback_verifies_bound_question_id_strict_12hex_partial_version_and_unversioned_html(self):
        self.setup()
        ver = 'aabb11223344'
        records.write_record(
            self.root, 'quizzes/Q-multi.html', 'questions', 'absent',
            '<!doctype html><html><body data-quiz-version="' + ver + '">'
            '<article data-qid="q-alpha" data-paper-code="Q01">Alpha</article>'
            '<article data-qid="q-beta" data-paper-code="Q02">Beta</article>'
            '</body></html>',
        )
        records.write_record(
            self.root, 'quizzes/Q-noversion.html', 'questions', 'absent',
            '<!doctype html><html><body><article data-qid="q-old">Legacy quiz</article></body></html>',
        )

        # 1) Declared grading q-alpha, but feedback only contains q-beta -> MUST FAIL!
        wrong_q = self.begin(
            'feedback',
            [{'path': 'practice/q-alpha.md', 'kind': 'feedback', 'freshness': 'new'}],
            question_refs=[{'id': 'q-alpha', 'path': 'quizzes/Q-multi.html'}],
            keep_checkpoint=True,
        )
        self.output(
            'practice/q-alpha.md',
            f'### 交互测验反馈\n测验版本：quiz_version={ver}\n- 2. [q-beta] (Topic) | attempted=true | outcome=correct\n',
        )
        wrong_res = delivery.finish_course(self.root, wrong_q['run'])
        self.assertEqual(wrong_res['status'], 'incomplete')
        self.assertTrue(any('q-alpha' in e and 'not found in feedback summary' in e for e in wrong_res['errors']), wrong_res['errors'])

        # Repairing feedback with q-alpha passes; grading via neutral paper code Q01 also passes.
        self.output(
            'practice/q-alpha.md',
            f'### 交互测验反馈\n测验版本：quiz_version={ver}\n- 1. [q-alpha] (Topic) | attempted=true | outcome=correct\n',
        )
        self.assertEqual(delivery.finish_course(self.root, wrong_q['run'])['status'], 'verified')

        paper_q = self.begin(
            'feedback',
            [{'path': 'practice/Q01-paper.md', 'kind': 'feedback', 'freshness': 'new'}],
            question_refs=[{'id': 'Q01', 'path': 'quizzes/Q-multi.html'}],
            keep_checkpoint=True,
        )
        self.output('practice/Q01-paper.md', f'# Paper Grading\nquiz_version={ver}\nChecked [Q01] steps.\n')
        self.assertEqual(delivery.finish_course(self.root, paper_q['run'])['status'], 'verified')

        # 2) Partial 4-char version (quiz_version=aabb): blocked without flag, verified_with_pending with unverified flag.
        partial_block = self.begin(
            'feedback',
            [{'path': 'practice/q-partial-block.md', 'kind': 'feedback', 'freshness': 'new'}],
            question_refs=[{'id': 'q-alpha', 'path': 'quizzes/Q-multi.html'}],
            keep_checkpoint=True,
        )
        self.output('practice/q-partial-block.md', '# Photo\nquiz_version=aabb (blurry)\nAttempted q-alpha.\n')
        pb_res = delivery.finish_course(self.root, partial_block['run'])
        self.assertEqual(pb_res['status'], 'incomplete')
        self.assertTrue(any('complete 12-hex' in e and 'aabb' in e for e in pb_res['errors']), pb_res['errors'])

        partial_ok = self.begin(
            'feedback',
            [{'path': 'practice/q-partial-ok.md', 'kind': 'feedback', 'freshness': 'new'}],
            question_refs=[{'id': 'q-alpha', 'path': 'quizzes/Q-multi.html', 'unverified_quiz_version': True}],
            keep_checkpoint=True,
        )
        self.output('practice/q-partial-ok.md', '# Photo\nquiz_version=aabb (blurry)\nAttempted q-alpha.\n')
        pok_res = delivery.finish_course(self.root, partial_ok['run'])
        self.assertEqual(pok_res['status'], 'verified_with_pending', pok_res)
        self.assertFalse(pok_res['errors'])
        self.assertTrue(any('aabb' in p['reason'] for p in pok_res['pending']), pok_res['pending'])

        # 3) Legacy unversioned HTML without unverified_quiz_version flag MUST NOT pass as verified.
        unver_omitted = self.begin(
            'feedback',
            [{'path': 'practice/Q-noversion.md', 'kind': 'feedback', 'freshness': 'new'}],
            question_refs=[{'id': 'Q-noversion', 'path': 'quizzes/Q-noversion.html'}],
            keep_checkpoint=True,
        )
        self.output('practice/Q-noversion.md', '# Old quiz feedback\nNo version stamp on printout.\n')
        uo_res = delivery.finish_course(self.root, unver_omitted['run'])
        self.assertEqual(uo_res['status'], 'verified_with_pending', uo_res)
        fb_art = next(i for i in uo_res['artifacts_checked'] if i['path'] == 'practice/Q-noversion.md')
        self.assertEqual(fb_art['quiz_version_match'], 'unverified')
        receipt = (self.root / 'delivery.md').read_text(encoding='utf-8')
        self.assertIn('待核对测验版本记录', receipt)
        self.assertNotIn('批改引用题目：Q-noversion', receipt)


    def test_checkpoint_draft_commits_only_after_feedback_verifies(self):
        self.setup()
        question = 'questions/prompts/P01.md'
        records.write_record(self.root, question, 'questions', 'absent', '# P01\nOriginal prompt.')
        feedback = 'practice/P01-feedback.md'
        original = (self.root / 'current.md').read_bytes()
        run = self.begin('feedback', [{'path': feedback, 'kind': 'feedback', 'freshness': 'new'}],
                         question_refs=[{'id': 'P01', 'path': question}])
        draft = '# Checkpoint\n- 下一步：Start the next topic.\n'
        self.output(feedback, '# P02 feedback\nThe previous question was answered independently.')
        failed = delivery.finish_course(self.root, run['run'], checkpoint_draft=draft)
        self.assertEqual(failed['status'], 'incomplete')
        self.assertTrue(failed['checkpoint_deferred'])
        self.assertEqual((self.root / 'current.md').read_bytes(), original)
        self.output(feedback, '# P01 feedback\nThe learner answered independently.')
        verified = delivery.finish_course(self.root, run['run'], checkpoint_draft=draft)
        self.assertEqual(verified['status'], 'verified', verified)
        self.assertEqual((self.root / 'current.md').read_text(), draft)
        self.assertIn('Start the next topic.', (self.root / 'index.html').read_text())
        self.assertEqual(delivery.finish_course(self.root, run['run'], checkpoint_draft=draft), verified)

    def test_feedback_version_scope_and_ambiguous_paper_identifier(self):
        self.setup()
        quiz = 'quizzes/test.html'
        version = '123456abcdef'
        records.write_record(self.root, quiz, 'questions', 'absent',
                             f'<html><body data-quiz-version="{version}">'
                             '<article data-qid="Q02" data-paper-code="Q01">A</article>'
                             '<article data-qid="q-b" data-paper-code="Q02">B</article></body></html>')
        feedback = 'practice/paper.md'
        run = self.begin('feedback', [{'path': feedback, 'kind': 'feedback', 'freshness': 'new'}],
                         question_refs=[{'id': 'Q02', 'path': quiz}])
        self.output(feedback, f'测验版本：`quiz_version={version}`\n- 2. [Q02] (B) | attempted=true')
        blocked = delivery.finish_course(self.root, run['run'])
        self.assertEqual(blocked['status'], 'incomplete')
        self.assertTrue(any('Ambiguous paper/internal' in e for e in blocked['errors']), blocked)
        run = self.begin('feedback', [{'path': 'practice/current.md', 'kind': 'feedback', 'freshness': 'new'}],
                         question_refs=[{'path': quiz}])
        self.output('practice/current.md', f'测验版本：`quiz_version={version}`\nNo attempt included.')
        self.assertEqual(delivery.finish_course(self.root, run['run'])['status'], 'incomplete')
        self.output('practice/current.md',
                    f'> quiz_version=aaaaaaaaaaaa\n测验版本：`quiz_version={version}`\n'
                    '~~~md\nquiz_version=bbbbbbbbbbbb\n~~~\n- 2. [q-b] (B) | attempted=true')
        self.assertEqual(delivery.finish_course(self.root, run['run'])['status'], 'verified')
        old = self.begin('feedback', [{'path': 'practice/old.md', 'kind': 'feedback', 'freshness': 'new'}],
                         question_refs=[{'id': 'q-old', 'path': quiz, 'legacy_quiz_version': 'aaaaaaaaaaaa'}])
        self.output('practice/old.md', 'quiz_version=aaaaaaaaaaaa\n- 1. [q-old] (old) | attempted=true')
        self.assertEqual(delivery.finish_course(self.root, old['run'])['status'], 'verified_with_pending')

    def test_nested_record_root_uses_course_home_for_materials(self):
        self.root = self.home / 'records' / '学习产出'
        run = delivery.begin_course(self.home, self.root, activity='setup',
                                    request={'sources': [str(self.source)]})
        self.assertEqual(run['materials_access'], 'writable')
        self.assertEqual(delivery.course_status(self.root)['materials_access'], 'writable')
        self.move(self.source)
        self.core()
        self.assertEqual(delivery.finish_course(self.root, run['run'])['status'], 'verified')


    def test_access_migration_removes_only_its_empty_directories_on_conflict(self):
        external = self.base / 'Owner' / '资料'
        external.mkdir(parents=True)
        files.init_course(self.root, external, 'REF', materials_access='read_only')
        manifest = self.root / 'materials.json'
        digest = files.sha_file(manifest)
        old = manifest.read_bytes()

        def edit_manifest_before_last_check(path, *args, **kwargs):
            if path == manifest and any(external.iterdir()):
                manifest.write_bytes(old + b'\n')
            return original_read(path, *args, **kwargs)

        original_read = Path.read_bytes
        with patch.object(Path, 'read_bytes', edit_manifest_before_last_check):
            with self.assertRaises(records.StaleVersionError):
                files.set_materials_access(self.root, 'writable', digest)
        self.assertEqual(list(external.iterdir()), [])
        self.assertEqual(files.registry(self.root)[0]['materials_access'], 'read_only')

    def test_checkpoint_draft_validates_placeholders_stays_verifiable_and_commits_on_pending(self):
        self.setup()
        question = 'questions/prompts/P01.md'
        records.write_record(self.root, question, 'questions', 'absent', '# P01\nSolve the equation.')
        quiz_path = 'quizzes/Q01.html'
        records.write_record(
            self.root, quiz_path, 'questions', 'absent',
            '<!doctype html><html><body data-quiz-version="aabb11223344">'
            '<article data-qid="Q02" data-paper-code="Q01">A</article>'
            '<article data-qid="q-b" data-paper-code="Q02">B</article></body></html>',
        )
        run = self.begin('feedback', [{'path': 'practice/P01-fb.md', 'kind': 'feedback', 'freshness': 'new'}],
                         question_refs=[{'id': 'P01', 'path': question}])
        self.output('practice/P01-fb.md', '# P01 批改\n\nP01 步骤正确。\n')
        for bad_draft in ('TODO', '# 断点\n\n待补充\n'):
            with self.assertRaisesRegex(ValueError, 'Placeholder checkpoint draft'):
                delivery.finish_course(self.root, run['run'], checkpoint_draft=bad_draft)

        good_draft = '# 当前断点\n\n- 当前所在单元：第 1 章\n- 下一步：继续第 2 节。\n'
        done = delivery.finish_course(self.root, run['run'], checkpoint_draft=good_draft)
        self.assertEqual(done['status'], 'verified', done)
        # Re-verifying and idempotently re-finishing (even without draft) must stay verified.
        self.assertEqual(delivery.verify_course(self.root, run['run'])['status'], 'verified')
        self.assertEqual(delivery.finish_course(self.root, run['run'])['status'], 'verified')
        self.assertEqual(json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))['status'], 'verified')

        # verified_with_pending feedback (blurry photo) must still commit a valid checkpoint_draft.
        blur = self.begin('feedback', [{'path': 'practice/blur.md', 'kind': 'feedback', 'freshness': 'new'}],
                          question_refs=[{'id': 'Q01', 'path': quiz_path, 'unverified_quiz_version': True}])
        self.output('practice/blur.md', '# 拍照批改\n\n版本号模糊，保留原作答待核对。\n')
        blur_draft = '# 当前断点\n\n- 当前所在单元：第 1 章\n- 下一步：补拍纸卷版本号并继续第 2 节。\n'
        blur_done = delivery.finish_course(self.root, blur['run'], checkpoint_draft=blur_draft)
        self.assertEqual(blur_done['status'], 'verified_with_pending', blur_done)
        self.assertEqual(blur_done.get('checkpoint_committed'), records.digest(blur_draft.encode('utf-8')))
        self.assertEqual((self.root / 'current.md').read_text(encoding='utf-8'), blur_draft)

    def test_copied_manifest_with_stored_course_home_stays_readonly_in_trial_dir(self):
        self.setup()
        inbox_file = self.materials / 'inbox' / 'new_lec.txt'
        inbox_file.write_text('New real course lecture', encoding='utf-8')
        trial_home = self.base / 'TrialCopy'
        trial_root = trial_home / '学习产出'
        trial_root.mkdir(parents=True)
        (trial_root / 'materials.json').write_text((self.root / 'materials.json').read_text(encoding='utf-8'), encoding='utf-8')

        st = delivery.course_status(trial_root)
        self.assertEqual(st['materials_access'], 'read_only')
        self.assertTrue(st['external_readonly_materials'])
        self.assertIsNone(st['inbox'])
        with self.assertRaisesRegex(ValueError, 'read-only'):
            delivery.begin_course(trial_home, trial_root, 'intake', {})
        _, sha = files.registry(trial_root)
        with self.assertRaisesRegex(ValueError, 'read-only'):
            files.import_material(trial_root, {
                'path': str(inbox_file), 'sha256': files.sha_file(inbox_file),
                'category': 'lectures', 'chapters': [{'chapter': 'C01', 'locator': 'p1'}], 'inspection': 'test',
            }, sha)
        self.assertTrue(inbox_file.exists())

    def test_feedback_version_formats_prose_lists_ambiguous_target_and_early_multi_quiz_rejection(self):
        self.setup()
        ver = 'aabb11223344'
        q1 = 'quizzes/old_collide.html'
        q2 = 'quizzes/q2.html'
        records.write_record(
            self.root, q1, 'questions', 'absent',
            f'<!doctype html><html><body data-quiz-version="{ver}">'
            '<article data-qid="Q02" data-paper-code="Q01">A</article>'
            '<article data-qid="q-b" data-paper-code="Q02">B</article></body></html>',
        )
        records.write_record(
            self.root, q2, 'questions', 'absent',
            '<!doctype html><html><body data-quiz-version="112233445566">'
            '<article data-qid="Q1" data-paper-code="Q01">C</article></body></html>',
        )
        # 1) Binding two quizzes to one feedback file fails fast at begin.
        with self.assertRaisesRegex(ValueError, 'separate feedback artifact'):
            self.begin('feedback', [{'path': 'practice/two.md', 'kind': 'feedback', 'freshness': 'new'}],
                       question_refs=[{'id': 'Q01', 'path': q1}, {'id': 'Q1', 'path': q2}])

        # 2) Unambiguous paper code Q01 targeting data-qid=Q02 matches exported [Q02],
        #    and inline/table/bold quiz_version + prose bullet lists all work cleanly.
        for idx, ver_line in enumerate((
            f'本轮测验版本为 quiz_version={ver}，共 1 题。',
            f'| 测验版本 | quiz_version={ver} |',
            f'**测验版本：quiz_version={ver}**',
        ), 1):
            fb_rel = f'practice/fmt-{idx}.md'
            run = self.begin('feedback', [{'path': fb_rel, 'kind': 'feedback', 'freshness': 'new'}],
                             question_refs=[{'id': 'Q01', 'path': q1}])
            self.output(
                fb_rel,
                f'# 批改\n{ver_line}\n- 1. [物理意义] (补充边界说明)\n- 1. [Q02] (A) | attempted=true | outcome=correct\n',
            )
            rep = delivery.finish_course(self.root, run['run'])
            self.assertEqual(rep['status'], 'verified', (ver_line, rep))

    def test_local_link_escape_blocked_portal_has_csp_micro_lesson_and_status_cues(self):
        self.setup()
        # Local link escape check rejects absolute paths and directory traversal outside root.
        (self.root / 'notes').mkdir(exist_ok=True)
        (self.root / 'notes/c1.html').write_text('<html></html>', encoding='utf-8')
        self.assertIsNotNone(delivery._check_artifact_local_links(self.root, 'notes/c1.html', '<a href="/etc/hosts">x</a>'))
        self.assertIsNotNone(delivery._check_artifact_local_links(self.root, 'notes/c1.html', '<a href="//evil.example/x">x</a>'))
        self.assertIsNotNone(delivery._check_artifact_local_links(self.root, 'notes/c1.html', '<a href="../../../../../../etc/hosts">x</a>'))

        # Micro-lesson with allow_deferred_notes=True succeeds without notes deliverable.
        run = delivery.begin_course(self.home, self.root, 'lesson', {
            'allow_deferred_notes': True,
            'expected': [{'path': 'lessons/micro-01.md', 'kind': 'lesson', 'freshness': 'new'}],
        })
        self.output('lessons/micro-01.md', '# 10 分钟短课\n\n推导了阻尼衰减时间常数。\n')
        self.output(
            'current.md',
            '# 当前断点\n\n- 当前所在单元：第 1 章\n- 下一步：继续第 2 节。\n- 期末考试日期：2027-06-15\n\n'
            '## 待回访\n- 独立复述衰减常数单位与物理意义\n',
        )
        done = delivery.finish_course(self.root, run['run'])
        self.assertEqual(done['status'], 'verified_with_pending', done)
        self.assertEqual(done['deferred_notes'], ['lessons/micro-01.md'])
        portal_html = (self.home / delivery.PORTAL).read_text(encoding='utf-8')
        self.assertIn('Content-Security-Policy', portal_html)
        st = delivery.course_status(self.root)
        self.assertEqual(st['revisit_items'], ['独立复述衰减常数单位与物理意义'])
        self.assertEqual(st['exam_dates'][0]['date'], '2027-06-15')

    def test_copied_writable_manifest_blocked_in_status_intake_and_deleted_feedback_never_reuses_receipt(self):
        self.setup()
        # Part A: Copying a writable manifest into a separate trial course must NEVER inherit writable status/intake.
        (self.materials / 'inbox' / 'inbox_item.pdf').write_bytes(b'Original inbox bytes')
        trial_home = self.base / 'TrialCopyHome'
        trial_root = trial_home / '学习产出'
        trial_root.mkdir(parents=True)
        orig_reg = json.loads((self.root / 'materials.json').read_text(encoding='utf-8'))
        orig_reg['materials_access'] = 'writable'
        (trial_root / 'materials.json').write_text(json.dumps(orig_reg, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        trial_st = delivery.course_status(trial_root)
        self.assertEqual(trial_st['materials_access'], 'read_only')
        self.assertIsNone(trial_st['inbox'])
        with self.assertRaisesRegex(ValueError, 'read-only'):
            delivery.begin_course(trial_home, trial_root, 'intake', {})

        # Part B: Deleting a feedback file after finish --checkpoint-draft must invalidate receipt reuse.
        records.write_record(self.root, 'questions/prompts/Q99.md', 'questions', 'absent', '# Q99\nCompute decay.\n')
        q99_sha = files.sha_file(self.root / 'questions/prompts/Q99.md')
        fb_run = self.begin('feedback', [{'path': 'practice/Q99.md', 'kind': 'feedback', 'freshness': 'new'}],
                            question_refs=[{'id': 'Q99', 'path': 'questions/prompts/Q99.md', 'sha256': q99_sha}])
        self.output('practice/Q99.md', '# 批改 Q99\n\n学生独立完成了 [Q99] 推导，结果正确。\n')
        draft = '# 当前断点\n\n- 当前停在：完成 Q99 批改\n- 下一步：继续下一章。\n'
        ok = delivery.finish_course(self.root, fb_run['run'], checkpoint_draft=draft)
        self.assertEqual(ok['status'], 'verified', ok)
        # Idempotent retry while intact still returns verified.
        self.assertEqual(delivery.finish_course(self.root, fb_run['run'])['status'], 'verified')

        # Now delete the feedback file: BOTH finish(run) and finish(run, checkpoint_draft=draft) MUST report incomplete!
        (self.root / 'practice/Q99.md').unlink()
        missing_no_draft = delivery.finish_course(self.root, fb_run['run'])
        self.assertEqual(missing_no_draft['status'], 'incomplete', missing_no_draft)
        self.assertTrue(missing_no_draft['errors'])
        missing_with_draft = delivery.finish_course(self.root, fb_run['run'], checkpoint_draft=draft)
        self.assertEqual(missing_with_draft['status'], 'incomplete', missing_with_draft)
        self.assertTrue(missing_with_draft['errors'])
        saved_receipt = json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))
        self.assertEqual(saved_receipt['status'], 'incomplete')

    def test_intake_handoff_to_separate_exam_analysis_finishes_cleanly_while_manual_index_edit_still_blocks(self):
        self.setup()
        exam_src = self.materials / 'inbox' / '2025_exam.pdf'
        exam_src.write_bytes(b'%PDF-1.4\nSynthetic 2025 exam paper.\n')
        exam_sha = files.sha_file(exam_src)
        intake_run = delivery.begin_course(self.home, self.root, 'intake', {'sources': [str(exam_src)]})
        _, reg_sha = files.registry(self.root)
        imp = files.import_material(self.root, {
            'path': str(exam_src), 'sha256': exam_sha,
            'category': 'exams', 'chapters': [{'chapter': 'C01', 'locator': 'Q1-Q2'}],
            'inspection': 'Read 2025 synthetic exam paper.',
        }, reg_sha)
        mat_check = delivery.verify_course(self.root, intake_run['run'], materials_only=True)
        self.assertFalse(mat_check['errors'], mat_check)

        # Separate exam-analysis run refreshes exam/brief.md, exam/summary.json, index.md, index.html, and portal.
        analysis_run = delivery.begin_course(self.home, self.root, 'analysis', {
            'material_ids': [imp['id']],
            'expected': [
                {'path': 'exam/brief.md', 'kind': 'analysis_brief', 'freshness': 'new'},
                {'path': 'exam/summary.json', 'kind': 'analysis_detail', 'freshness': 'new'},
            ],
        })
        prov = json.dumps([{'id': imp['id'], 'sha256': exam_sha}])
        self.output('exam/brief.md', f'<!-- exam-materials: {prov} -->\n# 考试分析\n\n重点覆盖指数衰减推导与边界条件。\n')
        self.output('exam/summary.json', json.dumps({
            'materials': [{'id': imp['id'], 'sha256': exam_sha}],
            'papers': [{'id': '2025', 'kind': 'real', 'source': '2025 Exam', 'scope_complete': True,
                        'questions': [{'number': 1, 'primary_topic': 'Decay', 'parts': [{'label': 'a', 'marks': 10, 'topics': ['Decay']}]}]}],
        }, ensure_ascii=False))
        analysis_done = delivery.finish_course(self.root, analysis_run['run'])
        self.assertEqual(analysis_done['status'], 'verified', analysis_done)

        # Original intake run finishes cleanly on the very first call without index.md StaleVersionError deadlock!
        intake_done = delivery.finish_course(self.root, intake_run['run'])
        self.assertEqual(intake_done['status'], 'verified', intake_done)
        portal_html = (self.home / delivery.PORTAL).read_text(encoding='utf-8')
        self.assertIn('@media print', portal_html)

        # Manual human edit to index.md outside course_delivery is STILL protected against silent overwrite.
        note_run = self.begin('notes', self.notes_expectation('new'))
        self.output('notes/chapters/C01.html', '<html><body><main>Chapter 1 notes.</main></body></html>')
        (self.root / 'index.md').write_text('# 手动批注过的索引\n', encoding='utf-8')
        manual_conflict = delivery.finish_course(self.root, note_run['run'])
        self.assertEqual(manual_conflict['status'], 'incomplete')
        self.assertTrue(manual_conflict.get('retryable_conflict'))
        self.assertEqual((self.root / 'index.md').read_text(encoding='utf-8'), '# 手动批注过的索引\n')

    def test_manual_index_edit_between_build_and_nav_record_is_never_blessed_or_overwritten(self):
        self.setup()
        exam_src = self.materials / 'inbox' / 'race_exam.pdf'
        exam_src.write_bytes(b'%PDF-1.4\nRace exam paper.\n')
        exam_sha = files.sha_file(exam_src)
        intake_run = delivery.begin_course(self.home, self.root, 'intake', {'sources': [str(exam_src)]})
        _, reg_sha = files.registry(self.root)
        files.import_material(self.root, {
            'path': str(exam_src), 'sha256': exam_sha,
            'category': 'exams', 'chapters': [{'chapter': 'C01', 'locator': 'Q1'}],
            'inspection': 'Race exam paper.',
        }, reg_sha)

        real_build = files.build_indexes
        manual_note = '# 手工插队编辑的课程导航\n'

        def edit_right_after_build(*args, **kwargs):
            res = real_build(*args, **kwargs)
            (self.root / 'index.md').write_text(manual_note, encoding='utf-8')
            return res

        with patch.object(files, 'build_indexes', side_effect=edit_right_after_build):
            mat_check = delivery.verify_course(self.root, intake_run['run'], materials_only=True)
        self.assertEqual(mat_check['status'], 'incomplete', mat_check)
        self.assertTrue(mat_check.get('retryable_conflict'), mat_check)
        pub = json.loads((self.root / '.course-delivery/published.json').read_text(encoding='utf-8'))
        self.assertNotEqual(pub['indexes']['index.md'], records.digest(manual_note.encode('utf-8')))

        # Subsequent note run must NOT rebase onto or overwrite the manual edit.
        note_run = self.begin('notes', self.notes_expectation('new'))
        # Simulate stale plan that started before the manual edit (from intake_run's pre-edit index_before).
        note_plan_path = self.root / '.course-delivery/runs' / f'{note_run["run"]}.json'
        note_plan = json.loads(note_plan_path.read_text(encoding='utf-8'))
        note_plan['index_before']['index.md'] = pub['indexes']['index.md']
        note_plan_path.write_text(json.dumps(note_plan, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        self.output('notes/chapters/C01.html', '<html><body><main>C01</main></body></html>')
        conflict = delivery.finish_course(self.root, note_run['run'])
        self.assertEqual(conflict['status'], 'incomplete')
        self.assertTrue(conflict.get('retryable_conflict'))
        self.assertEqual((self.root / 'index.md').read_text(encoding='utf-8'), manual_note)

    def test_corrupted_index_blocks_receipt_reuse_and_stale_run_failure_preserves_newer_verified_receipt(self):
        self.setup()
        records.write_record(self.root, 'questions/prompts/QA1.md', 'questions', 'absent', '# QA1\nFirst question.\n')
        records.write_record(self.root, 'questions/prompts/QA2.md', 'questions', 'absent', '# QA2\nSecond question.\n')
        qa1_sha = files.sha_file(self.root / 'questions/prompts/QA1.md')
        qa2_sha = files.sha_file(self.root / 'questions/prompts/QA2.md')

        # 1) Complete run1 with checkpoint_draft -> corrupt index.html -> rerun MUST NOT reuse verified!
        run1 = self.begin('feedback', [{'path': 'practice/QA1.md', 'kind': 'feedback', 'freshness': 'new'}],
                          question_refs=[{'id': 'QA1', 'path': 'questions/prompts/QA1.md', 'sha256': qa1_sha}])
        self.output('practice/QA1.md', '# 批改 QA1\n\n学生答对 [QA1]。\n')
        draft1 = '# 当前断点\n\n- 当前停在：完成 QA1\n- 下一步：继续 QA2。\n'
        ok1 = delivery.finish_course(self.root, run1['run'], checkpoint_draft=draft1)
        self.assertEqual(ok1['status'], 'verified', ok1)

        orig_index_html = (self.root / 'index.html').read_text(encoding='utf-8')
        (self.root / 'index.html').write_text('<!doctype html><html><body>stripped index without links</body></html>', encoding='utf-8')
        corrupted_no_draft = delivery.finish_course(self.root, run1['run'])
        self.assertEqual(corrupted_no_draft['status'], 'incomplete', corrupted_no_draft)
        corrupted_with_draft = delivery.finish_course(self.root, run1['run'], checkpoint_draft=draft1)
        self.assertEqual(corrupted_with_draft['status'], 'incomplete', corrupted_with_draft)

        # Restore clean index.html and complete a NEWER feedback run2.
        (self.root / 'index.html').write_text(orig_index_html, encoding='utf-8')
        self.assertEqual(delivery.finish_course(self.root, run1['run'])['status'], 'verified')

        run2 = self.begin('feedback', [{'path': 'practice/QA2.md', 'kind': 'feedback', 'freshness': 'new'}],
                          question_refs=[{'id': 'QA2', 'path': 'questions/prompts/QA2.md', 'sha256': qa2_sha}])
        self.output('practice/QA2.md', '# 批改 QA2\n\n学生答对 [QA2]。\n')
        draft2 = '# 当前断点\n\n- 当前停在：完成 QA2\n- 下一步：进入下一章。\n'
        ok2 = delivery.finish_course(self.root, run2['run'], checkpoint_draft=draft2)
        self.assertEqual(ok2['status'], 'verified', ok2)
        receipt_before = json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))
        self.assertEqual(receipt_before['run'], run2['run'])

        # 2) Re-running stale run1 fails, records failure in run1's own log, and preserves run2's verified course receipt!
        (self.root / 'practice/QA1.md').unlink()
        stale_fail = delivery.finish_course(self.root, run1['run'])
        self.assertEqual(stale_fail['status'], 'incomplete', stale_fail)
        self.assertTrue(stale_fail.get('course_receipt_preserved'))
        receipt_after = json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))
        self.assertEqual(receipt_after['run'], run2['run'])
        self.assertEqual(receipt_after['status'], 'verified')
        self.assertIn('本次交付已核对', (self.root / 'delivery.md').read_text(encoding='utf-8'))
        run1_plan = json.loads((self.root / '.course-delivery/runs' / f'{run1["run"]}.json').read_text(encoding='utf-8'))
        self.assertEqual(run1_plan['status'], 'incomplete')

    def test_older_successful_run_and_concurrent_race_never_overwrite_newer_verified_receipt(self):
        self.setup()
        records.write_record(self.root, 'questions/prompts/QR1.md', 'questions', 'absent', '# QR1\nFirst.\n')
        records.write_record(self.root, 'questions/prompts/QR2.md', 'questions', 'absent', '# QR2\nSecond.\n')
        qr1_sha = files.sha_file(self.root / 'questions/prompts/QR1.md')
        qr2_sha = files.sha_file(self.root / 'questions/prompts/QR2.md')

        # 1) Older run succeeds AFTER newer run succeeded -> delivery.json MUST stay on newer run!
        run1 = self.begin('feedback', [{'path': 'practice/QR1.md', 'kind': 'feedback', 'freshness': 'new'}],
                          question_refs=[{'id': 'QR1', 'path': 'questions/prompts/QR1.md', 'sha256': qr1_sha}])
        self.output('practice/QR1.md', '# 批改 QR1\n\n学生答对 [QR1]。\n')
        ok1 = delivery.finish_course(self.root, run1['run'])
        self.assertEqual(ok1['status'], 'verified', ok1)

        run2 = self.begin('feedback', [{'path': 'practice/QR2.md', 'kind': 'feedback', 'freshness': 'new'}],
                          question_refs=[{'id': 'QR2', 'path': 'questions/prompts/QR2.md', 'sha256': qr2_sha}])
        self.output('practice/QR2.md', '# 批改 QR2\n\n学生答对 [QR2]。\n')
        ok2 = delivery.finish_course(self.root, run2['run'])
        self.assertEqual(ok2['status'], 'verified', ok2)
        self.assertEqual(json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))['run'], run2['run'])

        # Re-running older run1 (which still passes all checks!) must NOT regress delivery.json back to run1.
        rerun1 = delivery.finish_course(self.root, run1['run'])
        self.assertEqual(rerun1['status'], 'verified', rerun1)
        self.assertTrue(rerun1.get('course_receipt_preserved'), rerun1)
        cur_receipt = json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))
        self.assertEqual(cur_receipt['run'], run2['run'])
        self.assertEqual(cur_receipt['status'], 'verified')

        # 2) TOCTOU race: older failing run reads delivery.json BEFORE newer run succeeds,
        #    and newer run commits right before older run writes -> CAS retry preserves newer run!
        run3 = self.begin('notes', self.notes_expectation('new'))
        run4 = self.begin('notes', [{'path': 'notes/chapters/C02.html', 'kind': 'notes', 'freshness': 'new'}])
        self.output('notes/chapters/C02.html', '<html><body><main>Chapter 2 notes.</main></body></html>')

        real_read_records = records.read_records
        raced = {'fired': False}

        def race_newer_run_before_old_write(root_arg, relatives, *args, **kwargs):
            snap = real_read_records(root_arg, relatives, *args, **kwargs)
            if not raced['fired'] and 'delivery.json' in relatives:
                raced['fired'] = True
                # Commit newer run4 right inside the old run3's read-to-write gap!
                ok4 = delivery.finish_course(self.root, run4['run'])
                self.assertEqual(ok4['status'], 'verified', ok4)
            return snap

        # run3 is missing notes/chapters/C01.html, so it will fail and attempt to publish an incomplete receipt.
        with patch.object(records, 'read_records', side_effect=race_newer_run_before_old_write):
            res3 = delivery.finish_course(self.root, run3['run'])
        self.assertTrue(raced['fired'])
        self.assertEqual(res3['status'], 'incomplete', res3)
        self.assertTrue(res3.get('course_receipt_preserved'), res3)
        receipt_after_race = json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))
        self.assertEqual(receipt_after_race['run'], run4['run'])
        self.assertEqual(receipt_after_race['status'], 'verified')
        self.assertIn('本次交付已核对', (self.root / 'delivery.md').read_text(encoding='utf-8'))
        run3_plan = json.loads((self.root / '.course-delivery/runs' / f'{run3["run"]}.json').read_text(encoding='utf-8'))
        self.assertEqual(run3_plan['status'], 'incomplete')
        self.assertTrue(run3_plan['last_check'].get('course_receipt_preserved'))

        # 3) TOCTOU race on a SUCCEEDING older run: older run5 succeeds, newer run6 finishes right before
        #    run5's write_bundle -> run5 preserves run6's verified receipt (never regresses delivery.json).
        run5 = self.begin('notes', [{'path': 'notes/chapters/C03.html', 'kind': 'notes', 'freshness': 'new'}])
        run6 = self.begin('notes', [{'path': 'notes/chapters/C04.html', 'kind': 'notes', 'freshness': 'new'}])
        self.output('notes/chapters/C03.html', '<html><body><main>Chapter 3 notes.</main></body></html>')
        self.output('notes/chapters/C04.html', '<html><body><main>Chapter 4 notes.</main></body></html>')
        raced_ok = {'fired': False}

        def race_newer_run_during_old_success(root_arg, relatives, *args, **kwargs):
            snap = real_read_records(root_arg, relatives, *args, **kwargs)
            if not raced_ok['fired'] and 'delivery.json' in relatives:
                raced_ok['fired'] = True
                ok6 = delivery.finish_course(self.root, run6['run'])
                self.assertEqual(ok6['status'], 'verified', ok6)
            return snap

        with patch.object(records, 'read_records', side_effect=race_newer_run_during_old_success):
            res5 = delivery.finish_course(self.root, run5['run'])
        self.assertTrue(raced_ok['fired'])
        self.assertTrue(res5.get('course_receipt_preserved'), res5)
        receipt_after_ok_race = json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))
        self.assertEqual(receipt_after_ok_race['run'], run6['run'])
        self.assertEqual(receipt_after_ok_race['status'], 'verified')

        # 4) Pure delivery.json CAS retry on a succeeding older run (no precondition conflict on index.html):
        #    publish_receipt retries StaleVersionError on delivery.json, sees the newer verified receipt, and preserves it.
        run7 = self.begin('notes', [{'path': 'notes/chapters/C05.html', 'kind': 'notes', 'freshness': 'new'}])
        run7_seq = json.loads((self.root / '.course-delivery/runs' / f'{run7["run"]}.json').read_text(encoding='utf-8'))['seq']
        self.output('notes/chapters/C05.html', '<html><body><main>Chapter 5 notes.</main></body></html>')
        cas_raced = {'fired': False}

        def race_only_delivery_receipt(root_arg, relatives, *args, **kwargs):
            snap = real_read_records(root_arg, relatives, *args, **kwargs)
            if not cas_raced['fired'] and 'delivery.json' in relatives:
                cas_raced['fired'] = True
                newer_report = {
                    'run': 'run-future-synthetic', 'run_seq': run7_seq + 10,
                    'activity': 'notes', 'status': 'verified', 'errors': [], 'pending': [],
                    'checked_supplied_files': 0, 'artifacts_checked': [],
                }
                delivery.publish_receipt(self.root, newer_report)
            return snap

        with patch.object(records, 'read_records', side_effect=race_only_delivery_receipt):
            res7 = delivery.finish_course(self.root, run7['run'])
        self.assertTrue(cas_raced['fired'])
        self.assertEqual(res7['status'], 'verified', res7)
        self.assertTrue(res7.get('course_receipt_preserved'), res7)
        final_receipt = json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))
        self.assertEqual(final_receipt['run'], 'run-future-synthetic')
        self.assertEqual(final_receipt['run_seq'], run7_seq + 10)

    def test_older_rerun_preserves_newer_failed_receipt_and_newer_same_path_artifact_ownership(self):
        self.setup()
        # 1) Create v1 of C01.html in run_v1, then update to v2 in run_v2 -> re-running run_v1
        #    MUST preserve BOTH delivery.json (run_v2) AND artifacts.json['notes/chapters/C01.html'] (run_v2)!
        run_v1 = self.begin('notes', [{'path': 'notes/chapters/C01.html', 'kind': 'notes', 'freshness': 'new'}])
        self.output('notes/chapters/C01.html', '<html><body><main>Chapter 1 notes v1.</main></body></html>')
        ok_v1 = delivery.finish_course(self.root, run_v1['run'])
        self.assertEqual(ok_v1['status'], 'verified', ok_v1)

        run_v2 = self.begin('notes', [{'path': 'notes/chapters/C01.html', 'kind': 'notes', 'freshness': 'changed'}])
        self.output('notes/chapters/C01.html', '<html><body><main>Chapter 1 notes v2 revised.</main></body></html>')
        v2_sha = files.sha_file(self.root / 'notes/chapters/C01.html')
        ok_v2 = delivery.finish_course(self.root, run_v2['run'])
        self.assertEqual(ok_v2['status'], 'verified', ok_v2)

        rerun_v1 = delivery.finish_course(self.root, run_v1['run'])
        self.assertEqual(rerun_v1['status'], 'verified', rerun_v1)
        self.assertTrue(rerun_v1.get('course_receipt_preserved'), rerun_v1)
        self.assertEqual(rerun_v1.get('artifact_ownership_preserved'), ['notes/chapters/C01.html'])
        receipt_after_v1 = json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))
        self.assertEqual(receipt_after_v1['run'], run_v2['run'])
        artifacts = json.loads((self.root / '.course-delivery/artifacts.json').read_text(encoding='utf-8'))
        self.assertEqual(artifacts['notes/chapters/C01.html']['run'], run_v2['run'])
        self.assertEqual(artifacts['notes/chapters/C01.html']['sha256'], v2_sha)

        # 2) Newer run_fail FAILS (delivery.json shows incomplete for run_fail).
        #    Re-running older successful run_v2 MUST NOT overwrite delivery.json back to verified!
        run_fail = self.begin('notes', [{'path': 'notes/chapters/C99.html', 'kind': 'notes', 'freshness': 'new'}])
        failed = delivery.finish_course(self.root, run_fail['run'])
        self.assertEqual(failed['status'], 'incomplete', failed)
        self.assertEqual(json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))['run'], run_fail['run'])
        self.assertIn('本次交付尚未完成', (self.root / 'delivery.md').read_text(encoding='utf-8'))

        rerun_v2 = delivery.finish_course(self.root, run_v2['run'])
        self.assertEqual(rerun_v2['status'], 'verified', rerun_v2)
        self.assertTrue(rerun_v2.get('course_receipt_preserved'), rerun_v2)
        receipt_still_fail = json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))
        self.assertEqual(receipt_still_fail['run'], run_fail['run'])
        self.assertEqual(receipt_still_fail['status'], 'incomplete')
        self.assertIn('本次交付尚未完成', (self.root / 'delivery.md').read_text(encoding='utf-8'))
        # Each run retains its own per-run record independently.
        v2_plan = json.loads((self.root / '.course-delivery/runs' / f'{run_v2["run"]}.json').read_text(encoding='utf-8'))
        fail_plan = json.loads((self.root / '.course-delivery/runs' / f'{run_fail["run"]}.json').read_text(encoding='utf-8'))
        self.assertEqual(v2_plan['last_check']['status'], 'verified')
        self.assertEqual(fail_plan['last_check']['status'], 'incomplete')

    def test_completed_or_stale_feedback_cannot_mutate_current_md_and_missing_seq_recovers_from_records(self):
        self.setup()
        records.write_record(self.root, 'questions/prompts/QP1.md', 'questions', 'absent', '# QP1\nQuestion 1.\n')
        records.write_record(self.root, 'questions/prompts/QP2.md', 'questions', 'absent', '# QP2\nQuestion 2.\n')
        qp1_sha = files.sha_file(self.root / 'questions/prompts/QP1.md')
        qp2_sha = files.sha_file(self.root / 'questions/prompts/QP2.md')

        # 1) Complete feedback run1 with draft1, then complete a newer aside run2 (which leaves current.md at draft1).
        run1 = self.begin('feedback', [{'path': 'practice/QP1.md', 'kind': 'feedback', 'freshness': 'new'}],
                          question_refs=[{'id': 'QP1', 'path': 'questions/prompts/QP1.md', 'sha256': qp1_sha}])
        self.output('practice/QP1.md', '# 批改 QP1\n\n学生答对 [QP1]。\n')
        draft1 = '# 当前断点\n\n- 当前停在：完成 QP1\n- 下一步：继续学习。\n'
        ok1 = delivery.finish_course(self.root, run1['run'], checkpoint_draft=draft1)
        self.assertEqual(ok1['status'], 'verified', ok1)
        self.assertEqual((self.root / 'current.md').read_text(encoding='utf-8'), draft1)

        # Start an unfinished older feedback run1b BEFORE aside run2, to also test stale first-time checkpoint commit.
        run1b = self.begin('feedback', [{'path': 'practice/QP2.md', 'kind': 'feedback', 'freshness': 'new'}],
                           question_refs=[{'id': 'QP2', 'path': 'questions/prompts/QP2.md', 'sha256': qp2_sha}])
        self.output('practice/QP2.md', '# 批改 QP2\n\n学生答对 [QP2]。\n')

        run2 = self.begin('aside', [{'path': 'side-notes/A01.md', 'kind': 'side_note', 'freshness': 'new'}])
        records.write_record(self.root, 'side-notes/A01.md', 'aside', 'absent', '# 答疑 A01\n\n解释边界条件与符号约定。\n')
        ok2 = delivery.finish_course(self.root, run2['run'])
        self.assertEqual(ok2['status'], 'verified', ok2)
        self.assertEqual(json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))['run'], run2['run'])

        # 1a) Re-running completed run1 with a DIFFERENT checkpoint_draft MUST be rejected without mutating current.md!
        draft_other = '# 当前断点\n\n- 当前停在：被旧任务篡改的断点\n- 下一步：不应该写入。\n'
        with self.assertRaisesRegex(ValueError, 'already committed its checkpoint'):
            delivery.finish_course(self.root, run1['run'], checkpoint_draft=draft_other)
        self.assertEqual((self.root / 'current.md').read_text(encoding='utf-8'), draft1)
        self.assertEqual(json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))['run'], run2['run'])

        # 1b) Re-running completed run1 with its ORIGINAL draft only re-verifies; preserves delivery.json and current.md.
        rerun1_same = delivery.finish_course(self.root, run1['run'], checkpoint_draft=draft1)
        self.assertEqual(rerun1_same['status'], 'verified', rerun1_same)
        self.assertTrue(rerun1_same.get('course_receipt_preserved'), rerun1_same)
        self.assertEqual((self.root / 'current.md').read_text(encoding='utf-8'), draft1)
        self.assertEqual(json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))['run'], run2['run'])

        # 1c) Unfinished older feedback run1b (seq < run2) trying to commit checkpoint_draft AFTER run2 finished
        #     MUST NOT overwrite current.md or delivery.json!
        stale_draft = '# 当前断点\n\n- 当前停在：过期任务草稿\n- 下一步：不应写入。\n'
        res1b = delivery.finish_course(self.root, run1b['run'], checkpoint_draft=stale_draft)
        self.assertEqual(res1b['status'], 'incomplete', res1b)
        self.assertTrue(res1b.get('checkpoint_deferred'), res1b)
        self.assertTrue(res1b.get('course_receipt_preserved'), res1b)
        self.assertEqual((self.root / 'current.md').read_text(encoding='utf-8'), draft1)
        self.assertEqual(json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))['run'], run2['run'])

        # 2) Simulate backup restore missing .course-delivery/seq.json (and even missing runs/ files):
        #    new run MUST recover seq > delivery.json['run_seq'] so it publishes as the latest course receipt!
        seq_file = self.root / '.course-delivery/seq.json'
        prev_receipt = json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))
        prev_seq = prev_receipt['run_seq']
        self.assertGreaterEqual(prev_seq, 4)
        seq_file.unlink()
        run_restored = self.begin('aside', [{'path': 'side-notes/A02.md', 'kind': 'side_note', 'freshness': 'new'}])
        restored_plan = json.loads((self.root / '.course-delivery/runs' / f'{run_restored["run"]}.json').read_text(encoding='utf-8'))
        self.assertEqual(restored_plan['seq'], prev_seq + 1)
        records.write_record(self.root, 'side-notes/A02.md', 'aside', 'absent', '# 答疑 A02\n\n备份恢复后的新答疑记录。\n')
        ok_restored = delivery.finish_course(self.root, run_restored['run'])
        self.assertEqual(ok_restored['status'], 'verified', ok_restored)
        self.assertFalse(ok_restored.get('course_receipt_preserved'))
        new_receipt = json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))
        self.assertEqual(new_receipt['run'], run_restored['run'])
        self.assertEqual(new_receipt['run_seq'], prev_seq + 1)

    def test_kill_after_checkpoint_publish_before_internal_metadata_recovers_cleanly_on_retry(self):
        self.setup()
        records.write_record(self.root, 'questions/prompts/QK1.md', 'questions', 'absent', '# QK1\nKill test Q1.\n')
        records.write_record(self.root, 'questions/prompts/QK2.md', 'questions', 'absent', '# QK2\nKill test Q2.\n')
        qk1_sha = files.sha_file(self.root / 'questions/prompts/QK1.md')
        qk2_sha = files.sha_file(self.root / 'questions/prompts/QK2.md')

        for retry_mode, pass_draft in (('with_same_draft', True), ('without_draft', False)):
            with self.subTest(retry_mode=retry_mode):
                qid = 'QK1' if pass_draft else 'QK2'
                qsha = qk1_sha if pass_draft else qk2_sha
                fb_path = f'practice/{qid}.md'
                run = self.begin('feedback', [{'path': fb_path, 'kind': 'feedback', 'freshness': 'new'}],
                                 question_refs=[{'id': qid, 'path': f'questions/prompts/{qid}.md', 'sha256': qsha}])
                self.output(fb_path, f'# 批改 {qid}\n\n学生独立答对 [{qid}]。\n')
                draft = f'# 当前断点\n\n- 当前停在：完成 {qid} 批改\n- 下一步：继续下一题。\n'
                draft_sha = records.digest(draft.encode('utf-8'))

                # Kill process immediately after publish_receipt commits current.md + index.* + delivery.json,
                # BEFORE runs/<run>.json, artifacts.json, and published.json are updated!
                code = '\n'.join([
                    'import os, sys',
                    'sys.path.insert(0, ' + repr(str(SCRIPTS)) + ')',
                    'import course_delivery as delivery',
                    'orig_pub = delivery.publish_receipt',
                    'def kill_right_after_publish(*args, **kwargs):',
                    '    res = orig_pub(*args, **kwargs)',
                    '    os._exit(77)',
                    '    return res',
                    'delivery.publish_receipt = kill_right_after_publish',
                    'delivery.finish_course(' + repr(str(self.root)) + ', ' + repr(run['run']) + ', checkpoint_draft=' + repr(draft) + ')',
                ])
                proc = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True)
                self.assertEqual(proc.returncode, 77, proc.stderr)

                # Confirm pre-retry state: checkpoint & verified receipt are on disk, internal run metadata is stale.
                self.assertEqual((self.root / 'current.md').read_text(encoding='utf-8'), draft)
                on_disk_receipt = json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))
                self.assertEqual(on_disk_receipt['run'], run['run'])
                self.assertEqual(on_disk_receipt['status'], 'verified')
                stale_plan = json.loads((self.root / '.course-delivery/runs' / f'{run["run"]}.json').read_text(encoding='utf-8'))
                self.assertIsNone(stale_plan.get('checkpoint_committed'))

                # Different draft MUST still be rejected after crash!
                with self.assertRaisesRegex(ValueError, 'already committed its checkpoint'):
                    delivery.finish_course(self.root, run['run'], checkpoint_draft='# 当前断点\n\n- 当前停在：篡改草稿\n- 下一步：不应覆盖。\n')
                self.assertEqual((self.root / 'current.md').read_text(encoding='utf-8'), draft)

                # Retrying the same run MUST succeed, keep verified receipt intact, and repair all internal metadata!
                retried = (delivery.finish_course(self.root, run['run'], checkpoint_draft=draft)
                           if pass_draft else delivery.finish_course(self.root, run['run']))
                self.assertEqual(retried['status'], 'verified', retried)
                self.assertEqual(retried['checkpoint_committed'], draft_sha)
                self.assertEqual(json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))['status'], 'verified')
                self.assertIn('本次交付已核对', (self.root / 'delivery.md').read_text(encoding='utf-8'))
                healed_plan = json.loads((self.root / '.course-delivery/runs' / f'{run["run"]}.json').read_text(encoding='utf-8'))
                self.assertEqual(healed_plan['checkpoint_committed'], draft_sha)
                self.assertEqual(healed_plan['index_before'], on_disk_receipt['published_indexes'])
                artifacts = json.loads((self.root / '.course-delivery/artifacts.json').read_text(encoding='utf-8'))
                self.assertEqual(artifacts[fb_path]['run'], run['run'])
                pub = json.loads((self.root / '.course-delivery/published.json').read_text(encoding='utf-8'))
                self.assertEqual(pub['indexes'], on_disk_receipt['published_indexes'])

        # Follow-up run finishes cleanly right after crash-recovery without any stale index conflict.
        next_run = self.begin('aside', [{'path': 'side-notes/PostCrash.md', 'kind': 'side_note', 'freshness': 'new'}])
        records.write_record(self.root, 'side-notes/PostCrash.md', 'aside', 'absent', '# 恢复后答疑\n\n状态连贯。\n')
        next_done = delivery.finish_course(self.root, next_run['run'])
        self.assertEqual(next_done['status'], 'verified', next_done)

    def test_kill_after_checkpoint_publish_then_intervening_runs_still_recognizes_committed_history_on_retry(self):
        self.setup()
        records.write_record(self.root, 'questions/prompts/QH1.md', 'questions', 'absent', '# QH1\nHistory Q1.\n')
        records.write_record(self.root, 'questions/prompts/QH2.md', 'questions', 'absent', '# QH2\nHistory Q2.\n')
        qh1_sha = files.sha_file(self.root / 'questions/prompts/QH1.md')
        qh2_sha = files.sha_file(self.root / 'questions/prompts/QH2.md')

        # 1) Start feedback A, kill right after publish_receipt commits current.md + index.* + delivery.json + per-run receipt.
        run_a = self.begin('feedback', [{'path': 'practice/QH1.md', 'kind': 'feedback', 'freshness': 'new'}],
                           question_refs=[{'id': 'QH1', 'path': 'questions/prompts/QH1.md', 'sha256': qh1_sha}])
        self.output('practice/QH1.md', '# 批改 QH1\n\n学生独立答对 [QH1]。\n')
        draft_a = '# 当前断点\n\n- 当前停在：完成 QH1\n- 下一步：继续 QH2。\n'
        draft_a_sha = records.digest(draft_a.encode('utf-8'))

        code = '\n'.join([
            'import os, sys',
            'sys.path.insert(0, ' + repr(str(SCRIPTS)) + ')',
            'import course_delivery as delivery',
            'orig_pub = delivery.publish_receipt',
            'def kill_after_publish(*args, **kwargs):',
            '    res = orig_pub(*args, **kwargs)',
            '    os._exit(77)',
            '    return res',
            'delivery.publish_receipt = kill_after_publish',
            'delivery.finish_course(' + repr(str(self.root)) + ', ' + repr(run_a['run']) + ', checkpoint_draft=' + repr(draft_a) + ')',
        ])
        proc = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 77, proc.stderr)
        self.assertIsNone(json.loads((self.root / '.course-delivery/runs' / f'{run_a["run"]}.json').read_text(encoding='utf-8')).get('checkpoint_committed'))

        # 2) Intervening aside run B completes normally and becomes the current public receipt.
        run_b = self.begin('aside', [{'path': 'side-notes/Intervening.md', 'kind': 'side_note', 'freshness': 'new'}])
        records.write_record(self.root, 'side-notes/Intervening.md', 'aside', 'absent', '# 插队答疑\n\n补充定义说明。\n')
        ok_b = delivery.finish_course(self.root, run_b['run'])
        self.assertEqual(ok_b['status'], 'verified', ok_b)
        b_receipt_before = (self.root / 'delivery.json').read_bytes()
        b_index_before = (self.root / 'index.html').read_bytes()
        b_pub_before = (self.root / '.course-delivery/published.json').read_bytes()

        # 3) Retrying A with original draft (and without draft) succeeds as historical commit and leaves B untouched!
        retry_a1 = delivery.finish_course(self.root, run_a['run'], checkpoint_draft=draft_a)
        self.assertEqual(retry_a1['status'], 'verified', retry_a1)
        self.assertTrue(retry_a1.get('historical_commit'), retry_a1)
        self.assertTrue(retry_a1.get('course_receipt_preserved'), retry_a1)
        self.assertFalse(retry_a1.get('checkpoint_superseded'), retry_a1)
        self.assertEqual(retry_a1.get('current_course_run'), run_b['run'])
        self.assertEqual((self.root / 'delivery.json').read_bytes(), b_receipt_before)
        self.assertEqual((self.root / 'index.html').read_bytes(), b_index_before)
        self.assertEqual((self.root / '.course-delivery/published.json').read_bytes(), b_pub_before)
        self.assertEqual((self.root / 'current.md').read_text(encoding='utf-8'), draft_a)

        # Repeated retry produces zero additional writes to run A's plan, and swapped draft is rejected!
        a_plan_path = self.root / '.course-delivery/runs' / f'{run_a["run"]}.json'
        a_plan_mtime = a_plan_path.stat().st_mtime_ns
        retry_a2 = delivery.finish_course(self.root, run_a['run'])
        self.assertEqual(retry_a2['status'], 'verified', retry_a2)
        self.assertEqual(a_plan_path.stat().st_mtime_ns, a_plan_mtime)
        with self.assertRaisesRegex(ValueError, 'already committed its checkpoint'):
            delivery.finish_course(self.root, run_a['run'], checkpoint_draft='# 当前断点\n\n- 当前停在：换稿篡改\n- 下一步：禁止写入。\n')
        self.assertEqual((self.root / 'current.md').read_text(encoding='utf-8'), draft_a)

        # 4) Newer feedback run C legitimately updates current.md -> retrying A STILL reports A's historical commit
        #    with checkpoint_superseded=True while preserving C's current.md and delivery.json!
        run_c = self.begin('feedback', [{'path': 'practice/QH2.md', 'kind': 'feedback', 'freshness': 'new'}],
                           question_refs=[{'id': 'QH2', 'path': 'questions/prompts/QH2.md', 'sha256': qh2_sha}])
        self.output('practice/QH2.md', '# 批改 QH2\n\n学生独立答对 [QH2]。\n')
        draft_c = '# 当前断点\n\n- 当前停在：完成 QH2\n- 下一步：进入下一章。\n'
        ok_c = delivery.finish_course(self.root, run_c['run'], checkpoint_draft=draft_c)
        self.assertEqual(ok_c['status'], 'verified', ok_c)

        retry_a_after_c = delivery.finish_course(self.root, run_a['run'], checkpoint_draft=draft_a)
        self.assertEqual(retry_a_after_c['status'], 'verified', retry_a_after_c)
        self.assertTrue(retry_a_after_c.get('historical_commit'), retry_a_after_c)
        self.assertTrue(retry_a_after_c.get('checkpoint_superseded'), retry_a_after_c)
        self.assertEqual(retry_a_after_c.get('checkpoint_committed'), draft_a_sha)
        self.assertEqual(retry_a_after_c.get('current_course_run'), run_c['run'])
        self.assertEqual((self.root / 'current.md').read_text(encoding='utf-8'), draft_c)
        self.assertEqual(json.loads((self.root / 'delivery.json').read_text(encoding='utf-8'))['run'], run_c['run'])

    def test_bilingual_parenthesized_topic_rows_extract_question_ids_and_catch_foreign_ids(self):
        summary = (
            '### 交互测验反馈：量子力学\n'
            '测验版本：quiz_version=abcdef012345\n\n'
            '- 1. [Q01] (能量本征值) | grading=auto | outcome=correct\n'
            '- 2. [Q02] (波函数 (Wavefunction)) | grading=auto | outcome=correct\n'
            '- 3. [FOREIGN] (角动量 (Angular Momentum)) | grading=auto | outcome=incorrect\n'
        )
        self.assertEqual(delivery._extract_feedback_question_ids(summary), ['Q01', 'Q02', 'FOREIGN'])

    def test_broken_resume_anchor_fails_delivery_while_valid_anchor_and_chapter_home_pass_and_status_reports_unconfirmed_dates(self):
        self.setup()
        records.write_record(self.root, 'notes/chapters/C01.html', 'notes', 'absent',
                             '<!doctype html><html><body><section id="present">Formula</section></body></html>')
        records.write_record(self.root, 'questions/prompts/QA9.md', 'questions', 'absent', '# QA9\nQuestion.\n')
        qa9_sha = files.sha_file(self.root / 'questions/prompts/QA9.md')

        fb_run = self.begin('feedback', [{'path': 'practice/QA9.md', 'kind': 'feedback', 'freshness': 'new'}],
                            question_refs=[{'id': 'QA9', 'path': 'questions/prompts/QA9.md', 'sha256': qa9_sha}])
        self.output('practice/QA9.md', '# 批改 QA9\n\n学生答对 [QA9]。\n')

        # 1) Non-existent anchor #absent MUST fail finish (incomplete + checkpoint_deferred)!
        bad_draft = '# 当前断点\n\n- 下一步：接上推导\n- 续学链接：[接上公式](notes/chapters/C01.html#absent)\n'
        bad_res = delivery.finish_course(self.root, fb_run['run'], checkpoint_draft=bad_draft)
        self.assertEqual(bad_res['status'], 'incomplete', bad_res)
        self.assertTrue(bad_res.get('checkpoint_deferred'), bad_res)
        self.assertTrue(any('#absent' in e for e in bad_res['errors']), bad_res['errors'])

        # 2) Valid anchor #present passes cleanly and preserves label + exact anchor on index.html!
        good_draft = (
            '# 当前断点\n\n'
            '- 期末考试日期：2027-02-20 或 2027-03-01\n'
            '- 下一步：接上推导\n'
            '- 续学链接：[接上公式](notes/chapters/C01.html#present)\n'
        )
        good_res = delivery.finish_course(self.root, fb_run['run'], checkpoint_draft=good_draft)
        self.assertEqual(good_res['status'], 'verified', good_res)
        html = (self.root / 'index.html').read_text(encoding='utf-8')
        self.assertIn('class="resume-cta" href="notes/chapters/C01.html#present">接上公式</a>', html)
        self.assertIn('data-unconfirmed-exam-dates', html)
        self.assertNotIn('data-exam-countdown', html)

        # 3) course_status surfaces unconfirmed_exam_dates consistently with index.html!
        st = delivery.course_status(self.root)
        self.assertEqual(st['exam_dates'], [])
        self.assertEqual([e['date'] for e in st['unconfirmed_exam_dates']], ['2027-02-20', '2027-03-01'])

        # 4) Chapter page link without fragment also passes cleanly!
        records.write_record(self.root, 'questions/prompts/QA10.md', 'questions', 'absent', '# QA10\nQuestion 10.\n')
        qa10_sha = files.sha_file(self.root / 'questions/prompts/QA10.md')
        fb2 = self.begin('feedback', [{'path': 'practice/QA10.md', 'kind': 'feedback', 'freshness': 'new'}],
                         question_refs=[{'id': 'QA10', 'path': 'questions/prompts/QA10.md', 'sha256': qa10_sha}])
        self.output('practice/QA10.md', '# 批改 QA10\n\n学生答对 [QA10]。\n')
        home_draft = '# 当前断点\n\n- 下一步：回看第一章总览\n- 续学链接：[第一章笔记首页](notes/chapters/C01.html)\n'
        home_res = delivery.finish_course(self.root, fb2['run'], checkpoint_draft=home_draft)
        self.assertEqual(home_res['status'], 'verified', home_res)
        self.assertIn('href="notes/chapters/C01.html">第一章笔记首页</a>', (self.root / 'index.html').read_text(encoding='utf-8'))

    def test_verify_materials_only_rejects_emptied_materials_index_at_handoff(self):
        self.setup()
        exam_src = self.materials / 'inbox' / 'empty_handoff_exam.pdf'
        exam_src.write_bytes(b'%PDF-1.4\nHandoff exam bytes.\n')
        exam_sha = files.sha_file(exam_src)
        intake_run = delivery.begin_course(self.home, self.root, 'intake', {'sources': [str(exam_src)]})
        _, reg_sha = files.registry(self.root)
        files.import_material(self.root, {
            'path': str(exam_src), 'sha256': exam_sha,
            'category': 'exams', 'chapters': [{'chapter': 'C01', 'locator': 'Q1'}],
            'inspection': 'Handoff exam.',
        }, reg_sha)

        real_build = files.build_indexes

        def empty_materials_index_after_build(*args, **kwargs):
            res = real_build(*args, **kwargs)
            (self.root / 'materials-index.md').write_text('', encoding='utf-8')
            return res

        with patch.object(files, 'build_indexes', side_effect=empty_materials_index_after_build):
            mat_check = delivery.verify_course(self.root, intake_run['run'], materials_only=True)
        self.assertEqual(mat_check['status'], 'incomplete', mat_check)
        self.assertTrue(mat_check.get('retryable_conflict'), mat_check)
        self.assertNotIn('material_index', mat_check)
        self.assertTrue(any('materials-index.md' in err for err in mat_check['errors']), mat_check['errors'])
        saved_plan = json.loads((self.root / '.course-delivery/runs' / f'{intake_run["run"]}.json').read_text(encoding='utf-8'))
        self.assertEqual(saved_plan['last_check']['status'], 'incomplete')
        self.assertNotIn('material_handoff', saved_plan)


if __name__ == '__main__':
    unittest.main()
