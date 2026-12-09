"""Synthetic material intake/navigation regressions; no real course or learner data."""
import importlib.util
import json
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/study-planner/scripts/course_files.py'
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location('course_files', SCRIPT)
files = importlib.util.module_from_spec(spec)
spec.loader.exec_module(files)


@unittest.skipIf(files.records.fcntl is None, 'POSIX writing support required')
class CourseFilesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.root = self.base / 'records'
        self.materials = self.base / 'materials'
        self.external = self.base / 'supplied-originals'
        self.external.mkdir()
        files.init_course(self.root, self.materials, 'SYNTHETIC-COURSE', [self.external])

    def manifest(self):
        return json.loads((self.root / 'materials.json').read_text())

    def version(self):
        return files.sha_file(self.root / 'materials.json')

    def write(self, relative, content=b'Synthetic source', external=False):
        path = (self.external if external else self.materials) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def item(self, path, category='lectures', **extra):
        return dict(path=str(path), sha256=files.sha_file(path), category=category,
                    chapters=[{'chapter': 'C01', 'locator': 'pp.1-3'}],
                    inspection='Synthetic fixture: read pp.1-3', **extra)

    def intake(self, path, category='lectures', mode='move', **extra):
        return files.import_material(self.root, self.item(path, category, **extra), self.version(), mode=mode)

    def targets(self):
        return {path: files.sha_file(self.root / path) if (self.root / path).exists() else 'absent'
                for path in files.INDEX_PATHS}

    def snapshot(self, root):
        return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*')
                if p.is_file() and p.name != '.course-records.lock'}

    def test_init_is_idempotent_creates_real_intake_categories_only(self):
        version = self.version()
        mtime = (self.root / 'materials.json').stat().st_mtime_ns
        result = files.init_course(self.root, self.materials, 'SYNTHETIC-COURSE', [self.external])
        self.assertFalse(result['changed'])
        self.assertEqual(self.version(), version)
        self.assertEqual((self.root / 'materials.json').stat().st_mtime_ns, mtime)
        self.assertEqual({p.name for p in self.materials.iterdir()}, {'inbox', *files.CATEGORIES})
        self.assertFalse((self.root / 'notes').exists())
        self.assertEqual(self.manifest()['entries'], [])
        self.assertEqual(result['inbox'], str(self.materials / 'inbox'))
        with self.assertRaises(ValueError):
            files.init_course(self.root, self.materials, 'DIFFERENT', [self.external])

    def test_registry_validation_names_malformed_fields_in_cli_without_mutation(self):
        self.intake(self.write('registered.pdf', b'Registered source', external=True), mode='copy')
        valid = self.manifest()
        entry = valid['entries'][0]
        entry['versions'] = [{'path': entry['path'], 'sha256': entry['sha256']}]
        malformed = [
            ('registry', [], None), ('registry', None, None),
            ('schema_version', 2, ('schema_version',)),
            ('course_id', [], ('course_id',)),
            ('materials_root', None, ('materials_root',)),
            ('source_roots', None, ('source_roots',)),
            ('source_roots[0]', {}, ('source_roots', 0)),
            ('entries', None, ('entries',)),
            ('entries[0]', None, ('entries', 0)),
            ('entries[0].id', [], ('entries', 0, 'id')),
            ('entries[0].path', None, ('entries', 0, 'path')),
            ('entries[0].sha256', 'not-a-digest', ('entries', 0, 'sha256')),
            ('entries[0].category', 'unknown', ('entries', 0, 'category')),
            ('entries[0].inspection', [], ('entries', 0, 'inspection')),
            ('entries[0].chapters', None, ('entries', 0, 'chapters')),
            ('entries[0].chapters[0]', [], ('entries', 0, 'chapters', 0)),
            ('entries[0].chapters[0].chapter', None, ('entries', 0, 'chapters', 0, 'chapter')),
            ('entries[0].chapters[0].locator', {}, ('entries', 0, 'chapters', 0, 'locator')),
            ('entries[0].origin_paths', {}, ('entries', 0, 'origin_paths')),
            ('entries[0].origin_paths[0]', None, ('entries', 0, 'origin_paths', 0)),
            ('entries[0].origin_sha256', [], ('entries', 0, 'origin_sha256')),
            ('entries[0].origin_sha256', {'bad': None}, ('entries', 0, 'origin_sha256')),
            ('entries[0].versions', None, ('entries', 0, 'versions')),
            ('entries[0].versions[0]', [], ('entries', 0, 'versions', 0)),
            ('entries[0].versions[0].path', None, ('entries', 0, 'versions', 0, 'path')),
            ('entries[0].versions[0].sha256', None, ('entries', 0, 'versions', 0, 'sha256')),
            ('entries[0].unavailable_versions', None, ('entries', 0, 'unavailable_versions')),
            ('entries[0].received_sources', None, ('entries', 0, 'received_sources')),
        ]

        def unchanged_files():
            return {str(p.relative_to(self.base)): (p.read_bytes(), p.stat().st_mtime_ns)
                    for p in self.base.rglob('*') if p.is_file() and p.name != '.course-records.lock'}

        for field, replacement, route in malformed:
            with self.subTest(field=field, replacement=replacement):
                data = json.loads(json.dumps(valid))
                if route is None:
                    data = replacement
                else:
                    parent = data
                    for part in route[:-1]:
                        parent = parent[part]
                    parent[route[-1]] = replacement
                (self.root / 'materials.json').write_text(json.dumps(data))
                before = unchanged_files()
                result = subprocess.run([sys.executable, '-B', str(SCRIPT), 'scan', '--root', str(self.root)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn('Invalid materials.json: ' + field, result.stderr)
                self.assertNotIn('Traceback', result.stderr)
                self.assertEqual(result.stdout, '')
                self.assertEqual(unchanged_files(), before)

        (self.root / 'materials.json').write_text('{broken json')
        before = unchanged_files()
        result = subprocess.run([sys.executable, '-B', str(SCRIPT), 'scan', '--root', str(self.root)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('Invalid materials.json: JSON could not be parsed', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertEqual(unchanged_files(), before)

    def test_malformed_registry_rejects_all_consumers_before_material_or_index_writes(self):
        self.intake(self.write('registered.pdf', b'Registered source', external=True))
        data = self.manifest()
        data['entries'][0]['chapters'] = None
        (self.root / 'materials.json').write_text(json.dumps(data))
        source = self.write('inbox/new.pdf', b'Keep pending source')
        item = self.base / 'item.json'
        item.write_text(json.dumps(self.item(source)))
        targets = self.base / 'targets.json'
        targets.write_text(json.dumps(self.targets()))
        commands = [
            ['init', '--materials-root', str(self.materials), '--course', 'SYNTHETIC-COURSE',
             '--source-root', str(self.external)],
            ['scan'],
            ['import', '--item-json', str(item), '--expected', self.version()],
            ['index', '--expected-manifest', self.version(), '--expected-targets-json', str(targets)],
        ]
        before = {str(p.relative_to(self.base)): (p.read_bytes(), p.stat().st_mtime_ns)
                  for p in self.base.rglob('*') if p.is_file() and p.name != '.course-records.lock'}
        for command in commands:
            with self.subTest(command=command[0]):
                result = subprocess.run([sys.executable, '-B', str(SCRIPT), *command, '--root', str(self.root)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn('Invalid materials.json: entries[0].chapters', result.stderr)
                self.assertNotIn('Traceback', result.stderr)
                self.assertEqual(result.stdout, '')
                after = {str(p.relative_to(self.base)): (p.read_bytes(), p.stat().st_mtime_ns)
                         for p in self.base.rglob('*') if p.is_file() and p.name != '.course-records.lock'}
                self.assertEqual(after, before)

    def test_registry_validation_preserves_extra_fields_and_optional_legacy_collections(self):
        source = self.write('registered.pdf', b'Registered source', external=True)
        self.intake(source, mode='copy')
        data = self.manifest()
        data['custom_registry'] = {'preserve': ['unknown', 1]}
        entry = data['entries'][0]
        entry['custom_entry'] = {'preserve': 'original'}
        for field in ('origin_paths', 'origin_sha256', 'versions', 'received_sources'):
            entry.pop(field, None)
        (self.root / 'materials.json').write_text(json.dumps(data))
        self.assertEqual(files.registry(self.root)[0], data)
        self.assertIs(files.validate_registry(data), data)
        files.scan_course(self.root)
        files.build_indexes(self.root, self.version(), self.targets())
        self.intake(source, mode='copy')
        self.assertEqual(self.manifest()['custom_registry'], data['custom_registry'])
        self.assertEqual(self.manifest()['entries'][0]['custom_entry'], entry['custom_entry'])

    def test_scan_reports_new_and_duplicate_bytes_without_guessing_classification(self):
        first = self.write('inbox/lecture.pdf', b'Chapter A')
        second = self.write('inbox/copy.pdf', b'Chapter A')
        unknown = self.write('inbox/unusual.bin', b'Unknown kind')
        before = self.snapshot(self.materials), self.snapshot(self.root)
        scan = files.scan_course(self.root)
        self.assertEqual(len(scan['added']), 2)
        self.assertEqual(len(scan['duplicates']), 1)
        self.assertEqual({v['path'] for v in scan['files']}, {str(first), str(second), str(unknown)})
        self.assertFalse(any('category' in value for value in scan['files']))
        self.assertEqual((self.snapshot(self.materials), self.snapshot(self.root)), before)

    def test_scan_reports_modified_missing_and_moved_files(self):
        original = self.write('reading.pdf', b'Initial source', external=True)
        added = self.intake(original, mode='copy')
        canonical = Path(added['path'])
        canonical.write_bytes(b'Manual modification')
        scan = files.scan_course(self.root)
        self.assertEqual([e['path'] for e in scan['modified']], [str(canonical)])
        self.assertEqual(scan['affected_ids'], [added['id']])
        canonical.unlink()
        scan = files.scan_course(self.root)
        self.assertIn(str(canonical), {e['path'] for e in scan['missing']})
        moved = self.external / 'renamed.pdf'
        original.rename(moved)
        scan = files.scan_course(self.root)
        original_event = next(e for e in scan['moved'] if e['path'] == str(original))
        self.assertEqual(original_event['candidates'], [str(moved)])

    def test_external_originals_untouched_and_import_idempotent(self):
        source = self.write('supplied.pdf', b'Immutable original', external=True)
        before_bytes, before_mtime = source.read_bytes(), source.stat().st_mtime_ns
        first = self.intake(source, mode='copy')
        version, mtime = self.version(), (self.root / 'materials.json').stat().st_mtime_ns
        second = self.intake(source, mode='copy')
        self.assertEqual(first['id'], second['id'])
        self.assertEqual(first['path'], second['path'])
        self.assertEqual(len(self.manifest()['entries']), 1)
        self.assertEqual(self.version(), version)
        self.assertEqual((self.root / 'materials.json').stat().st_mtime_ns, mtime)
        self.assertEqual(source.read_bytes(), before_bytes)
        self.assertEqual(source.stat().st_mtime_ns, before_mtime)
        self.assertTrue(second['source_preserved'])
        self.assertFalse(second['inbox_consumed'])

    def test_same_name_different_bytes_retains_both_versions(self):
        source = self.write('inbox/same.pdf', b'Version one')
        first = self.intake(source)
        source = self.write('inbox/same.pdf', b'Version two')
        second = self.intake(source, id=first['id'])
        self.assertEqual(first['id'], second['id'])
        self.assertNotEqual(first['path'], second['path'])
        self.assertEqual(Path(first['path']).read_bytes(), b'Version one')
        self.assertEqual(Path(second['path']).read_bytes(), b'Version two')
        entry = self.manifest()['entries'][0]
        self.assertEqual(entry['versions'], [{'path': first['path'], 'sha256': first['source_sha256']}])
        self.assertFalse(files.scan_course(self.root)['added'])

    def test_external_old_version_is_not_reported_as_modified(self):
        old_source = self.write('original/lecture.pdf', b'Old original', external=True)
        first = self.intake(old_source, mode='copy')
        new_source = self.write('replacement/lecture.pdf', b'New original', external=True)
        self.intake(new_source, mode='copy', id=first['id'])
        self.assertEqual(old_source.read_bytes(), b'Old original')
        self.assertEqual(new_source.read_bytes(), b'New original')
        self.assertFalse(files.scan_course(self.root)['modified'])

    def test_in_place_canonical_update_records_unavailable_old_bytes_honestly(self):
        first = self.intake(self.write('inbox/lecture.pdf', b'Initial bytes'))
        canonical = Path(first['path'])
        canonical.write_bytes(b'Edited canonical bytes')
        before = files.scan_course(self.root)
        self.assertEqual([e['path'] for e in before['modified']], [str(canonical)])
        result = self.intake(canonical, id=first['id'])
        entry = self.manifest()['entries'][0]
        self.assertEqual(result['path'], str(canonical))
        self.assertEqual(entry['versions'], [])
        self.assertEqual(entry['unavailable_versions'], [{'path': str(canonical),
                                                        'sha256': first['source_sha256']}])
        self.assertEqual(canonical.read_bytes(), b'Edited canonical bytes')
        self.assertFalse(files.scan_course(self.root)['modified'])
        self.intake(canonical, id=first['id'])
        self.assertEqual(self.manifest()['entries'][0]['unavailable_versions'], entry['unavailable_versions'])

    def test_explicit_copy_failure_preserves_source_and_success_preserves_inbox(self):
        source = self.write('inbox/source.pdf', b'Preserve on failure')
        registry_before = (self.root / 'materials.json').read_bytes()
        original = files.records.atomic_write
        def fail_registry(target, data):
            if target.name == 'materials.json':
                raise OSError('Synthetic registry failure')
            return original(target, data)
        with patch.object(files.records, 'atomic_write', fail_registry):
            with self.assertRaisesRegex(OSError, 'Synthetic registry failure'):
                self.intake(source, mode='copy')
        self.assertEqual(source.read_bytes(), b'Preserve on failure')
        self.assertEqual((self.root / 'materials.json').read_bytes(), registry_before)
        # A failed transaction must be recovered explicitly before retrying.
        self.assertTrue((self.root / files.MOVE_PENDING).exists())
        with self.assertRaises(ValueError):
            self.intake(source, mode='copy')
        files.recover_moves(self.root, 'abort')
        result = self.intake(source, mode='copy')
        self.assertFalse(result['inbox_consumed'])
        self.assertTrue(source.exists())
        self.assertEqual(Path(result['path']).read_bytes(), b'Preserve on failure')

    def test_stale_registry_and_source_versions_reject_before_consuming(self):
        first = self.write('inbox/a.pdf', b'A')
        old_version = self.version()
        self.intake(first)
        second = self.write('inbox/b.pdf', b'B')
        before = self.snapshot(self.materials), self.snapshot(self.root)
        with self.assertRaisesRegex(ValueError, 'Stale'):
            files.import_material(self.root, self.item(second), old_version)
        self.assertEqual((self.snapshot(self.materials), self.snapshot(self.root)), before)
        inspected = self.item(second)
        second.write_bytes(b'B edited after inspection')
        with self.assertRaisesRegex(ValueError, 'changed after inspection'):
            files.import_material(self.root, inspected, self.version())
        self.assertTrue(second.exists())
        self.assertFalse((self.materials / 'lectures/b.pdf').exists())

    def test_course_learning_records_are_unchanged_by_intake(self):
        records = {'current.md': b'Continue real lesson here', 'study-plan.md': b'Flexible plan',
                   'practice/P01.md': b'Unanswered', 'lessons/L01.md': b'Learner evidence',
                   'notes/C01.html': b'<p>Existing notes</p>', 'exam/profile.md': b'Prior analysis'}
        for relative, content in records.items():
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        self.intake(self.write('inbox/new.txt', b'New supplementary reading'), 'supplements')
        files.scan_course(self.root)
        files.build_indexes(self.root, self.version(), self.targets())
        self.assertEqual({p: (self.root / p).read_bytes() for p in records}, records)

    def test_source_symlinks_and_declared_root_escape_rejected(self):
        outside = self.base / 'outside.pdf'
        outside.write_bytes(b'Outside declared sources')
        with self.assertRaisesRegex(ValueError, 'outside the declared'):
            self.intake(outside)
        alias = self.materials / 'inbox/alias.pdf'
        alias.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            self.intake(alias)
        alias_directory = self.materials / 'inbox/link'
        alias_directory.symlink_to(self.external, target_is_directory=True)
        actual = self.write('symlink-target.pdf', b'Source', external=True)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            self.intake(alias_directory / actual.name)
        scan = files.scan_course(self.root)
        self.assertEqual({e['path'] for e in scan['warnings']}, {str(alias), str(alias_directory)})
        self.assertNotIn(str(alias), {e['path'] for e in scan['files']})
        self.assertEqual(outside.read_bytes(), b'Outside declared sources')

    def test_scan_preserves_source_and_registry_bytes_mtimes_and_missing_sources(self):
        source = self.write('unclassified-source.dat', b'Unclassified raw source', external=True)
        self.intake(self.write('inbox/known.pdf', b'Known lecture'))
        paths = [source, self.root / 'materials.json', *self.materials.rglob('*.pdf')]
        before = {str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in paths}
        files.scan_course(self.root)
        after = {str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in paths}
        self.assertEqual(after, before)
        source.unlink()
        self.external.rmdir()
        scan = files.scan_course(self.root)
        self.assertIn(str(self.external), {e['path'] for e in scan['warnings']})
        self.assertFalse(self.external.exists())

    def test_scan_of_uninitialized_root_does_not_create_records(self):
        missing_root = self.base / 'wrong-record-path'
        with self.assertRaises(ValueError):
            files.scan_course(missing_root)
        self.assertFalse(missing_root.exists())

    def test_unclassified_is_pending_and_chapter_locator_required(self):
        source = self.write('inbox/unknown.txt')
        item = self.item(source)
        item['chapters'] = [{'chapter': 'C01', 'locator': ''}]
        with self.assertRaisesRegex(ValueError, 'locator'):
            files.import_material(self.root, item, self.version())
        result = self.intake(source, 'unclassified')
        self.assertEqual(files.scan_course(self.root)['pending_classification'], [result['id']])

    def test_indexes_list_actual_outputs_and_hide_author_solutions(self):
        source = self.write('inbox/transcript.vtt', b'00:00:01.000 --> 00:00:04.000\nsynthetic transcript')
        self.intake(source, 'transcripts')
        outputs = {'notes/C01.html': '<p>Note</p>', 'questions/prompts/P01.md': 'Question only',
                   'questions/solutions/P01.md': 'Author answer', 'questions/legacy.md': 'Unknown mixed contents',
                   'practice/P01.md': 'Actual attempt', 'transcripts/L01.md': 'Uncertain term at 00:03'}
        for relative, content in outputs.items():
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        result = files.build_indexes(self.root, self.version(), self.targets())
        self.assertEqual(result['index'], str(self.root / 'index.html'))
        html = (self.root / 'index.html').read_text()
        self.assertIn('notes/C01.html', html)
        self.assertIn('questions/prompts/P01.md', html)
        self.assertIn('practice/P01.md', html)
        self.assertIn('transcripts/L01.md', html)
        self.assertNotIn('questions/solutions/P01.md', html)
        self.assertNotIn('questions/legacy.md', html)
        self.assertNotIn('notes/C02.html', html)
        files.build_indexes(self.root, self.version(), self.targets(), show_solutions=True)
        self.assertIn('questions/solutions/P01.md', (self.root / 'index.html').read_text())

    def test_analysis_brief_visible_without_enumerating_internal_reports(self):
        files.build_indexes(self.root, self.version(), self.targets())
        initial = (self.root / 'index.html').read_text()
        self.assertIn('题目与考试分析简报', initial)
        self.assertNotIn('exam/brief.md', initial)
        payload = {'exam/items.json': '{"papers": []}',
                   'exam/summary.json': '{"synthetic": true}',
                   'exam/profile.md': 'Synthetic internal full capability chain',
                   'exam/brief.md': 'Synthetic brief: analyzed scope is empty; no conclusions.',
                   'exam/internal/audit.md': 'Internal audit detail'}
        files.records.write_bundle(self.root, 'analyst', [
            {'path': path, 'expected': 'absent', 'content': content}
            for path, content in payload.items()])
        before = {path: (self.root / path).read_bytes() for path in payload}
        files.build_indexes(self.root, self.version(), self.targets())
        for name in ('index.md', 'index.html'):
            content = (self.root / name).read_text()
            self.assertIn('exam/brief.md', content)
            for internal in ('exam/profile.md', 'exam/items.json', 'exam/summary.json', 'exam/internal/audit.md'):
                self.assertNotIn(internal, content)
        self.assertEqual(before, {path: (self.root / path).read_bytes() for path in payload})

    def test_index_stale_guards_prevent_partial_publication(self):
        self.intake(self.write('inbox/new.pdf'))
        targets = self.targets()
        (self.root / 'index.md').write_text('Manual user navigation')
        with self.assertRaisesRegex(ValueError, 'Stale'):
            files.build_indexes(self.root, self.version(), targets)
        self.assertEqual((self.root / 'index.md').read_text(), 'Manual user navigation')
        self.assertFalse((self.root / 'index.html').exists())
        self.assertFalse((self.root / 'materials-index.md').exists())
        with self.assertRaisesRegex(ValueError, 'changed'):
            files.build_indexes(self.root, '0' * 64, self.targets())

    def test_html_escapes_labels_details_and_urls(self):
        source = self.write('inbox/a & <tag> [x] "quote".pdf')
        item = self.item(source)
        item['inspection'] = '<script>bad</script> & details'
        files.import_material(self.root, item, self.version())
        files.build_indexes(self.root, self.version(), self.targets())
        html = (self.root / 'index.html').read_text()
        self.assertIn('&lt;tag&gt;', html)
        self.assertIn('&lt;script&gt;bad&lt;/script&gt; &amp; details', html)
        self.assertIn('%3Ctag%3E', html)
        self.assertIn('%22quote%22', html)
        self.assertNotIn('<script>', html)
        self.assertNotIn('href="../materials/lectures/a &', html)

    def test_output_symlink_rejects_without_publishing_indexes(self):
        outside = self.base / 'outside-note.html'
        outside.write_text('<p>Outside note</p>')
        (self.root / 'notes').mkdir()
        (self.root / 'notes/alias.html').symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            files.build_indexes(self.root, self.version(), self.targets())
        self.assertFalse((self.root / 'index.html').exists())
        self.assertEqual(outside.read_text(), '<p>Outside note</p>')

    def test_init_course_rejects_hidden_codex_and_skill_roots_but_allows_hidden_source_root(self):
        hidden_src = self.base / '.codex' / 'downloads'
        hidden_src.mkdir(parents=True)
        for bad_root, bad_mat in [
            (self.base / '.codex/records', self.base / 'visible_mat'),
            (self.base / 'visible_rec', self.base / '.hidden_mat'),
        ]:
            with self.assertRaisesRegex(ValueError, 'visible'):
                files.init_course(bad_root, bad_mat, 'BAD', [hidden_src])
        skill_dir = self.base / 'skill-pkg'
        skill_dir.mkdir()
        (skill_dir / 'SKILL.md').write_text('---\nname: x\n---\n')
        with self.assertRaisesRegex(ValueError, 'Skill directory'):
            files.init_course(skill_dir / 'records', self.base / 'visible_mat2', 'BAD')
        good_rec = self.base / 'good_rec'
        good_mat = self.base / 'good_mat'
        res = files.init_course(good_rec, good_mat, 'GOOD', [hidden_src])
        self.assertTrue((good_rec / 'materials.json').is_file())
        self.assertIn('inbox', res)

    def test_import_batch_moves_deduplicates_and_preflights_atomically(self):
        f1 = self.write('lec1.pdf', b'Lecture one', external=True)
        f2 = self.write('lec2.pdf', b'Lecture two', external=True)
        f3_dup = self.write('lec1-copy.pdf', b'Lecture one', external=True)
        items = [
            self.item(f1, 'lectures'),
            self.item(f2, 'exercises'),
            self.item(f3_dup, 'lectures'),
        ]
        # Preflight failure on item #2 must leave item #1 untouched
        bad_items = [self.item(f1, 'lectures'), {**self.item(f2, 'exercises'), 'sha256': '0' * 64}]
        with self.assertRaisesRegex(ValueError, 'Source changed'):
            files.import_materials_batch(self.root, bad_items, self.version())
        self.assertTrue(f1.exists())
        self.assertEqual(self.manifest()['entries'], [])
        # Duplicate source path in same batch must be rejected in preflight
        with self.assertRaisesRegex(ValueError, 'Duplicate source path'):
            files.import_materials_batch(self.root, [self.item(f1), self.item(f1)], self.version())
        # Valid batch moves all, deduplicates f1 & f3_dup, leaves scan clean
        res = files.import_materials_batch(self.root, items, self.version())
        self.assertEqual(res['count'], 3)
        self.assertEqual(res['moved_count'], 3)
        self.assertFalse(f1.exists())
        self.assertFalse(f2.exists())
        self.assertFalse(f3_dup.exists())
        self.assertEqual(len(self.manifest()['entries']), 2)
        scan = files.scan_course(self.root)
        self.assertFalse(scan['added'] or scan['missing'] or scan['duplicates'])

    def test_cli_import_batch_stdin_and_copy_mode(self):
        f1 = self.write('c1.pdf', b'Copy one', external=True)
        f2 = self.write('c2.pdf', b'Copy two', external=True)
        payload = json.dumps([self.item(f1, 'lectures'), self.item(f2, 'revision')])
        proc = subprocess.run(
            [sys.executable, '-B', str(SCRIPT), 'import-batch',
             '--root', str(self.root), '--items-json', '-', '--expected', self.version(), '--copy'],
            input=payload, capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out['count'], 2)
        self.assertEqual(out['moved_count'], 0)
        self.assertTrue(f1.exists() and f2.exists())

    def test_import_batch_preflight_and_non_destructive_resumable_failures(self):
        f1 = self.write('a1.pdf', b'Alpha one', external=True)
        f2 = self.write('a2.pdf', b'Alpha two', external=True)
        item1, item2 = self.item(f1, 'lectures'), self.item(f2, 'exercises')
        # 1) Invalid id on item #2 must fail in dry-run preflight without moving item #1.
        before_sha = self.version()
        with self.assertRaisesRegex(ValueError, 'Unknown material id'):
            files.import_materials_batch(self.root, [item1, {**item2, 'id': 'M-nonexistent'}], before_sha)
        self.assertTrue(f1.exists() and f2.exists())
        self.assertEqual(self.version(), before_sha)
        self.assertEqual(self.manifest()['entries'], [])

        # 2) Manual edit to materials.json between items must be preserved (never overwritten by rollback)
        #    and the error report must return completed + remaining_items for clean resumption.
        real_start = files.course_moves.start_move
        calls = {'n': 0}
        def edit_after_first(root, plan):
            calls['n'] += 1
            res = real_start(root, plan)
            if calls['n'] == 1:
                cur = json.loads((root / 'materials.json').read_text())
                cur['manual_note'] = 'keep-my-manual-edit'
                (root / 'materials.json').write_text(json.dumps(cur, ensure_ascii=False, indent=2) + '\n')
            return res
        with patch.object(files.course_moves, 'start_move', side_effect=edit_after_first):
            with self.assertRaises(files.BatchImportError) as ctx:
                files.import_materials_batch(self.root, [item1, item2], before_sha)
        report = ctx.exception.report
        self.assertEqual(report['status'], 'partial_failure')
        self.assertEqual(report['completed_count'], 1)
        self.assertFalse(report['pending_move_recovery'])
        self.assertEqual(report['remaining_items'], [item2])
        self.assertEqual(self.manifest().get('manual_note'), 'keep-my-manual-edit')
        self.assertFalse(f1.exists())
        self.assertTrue(f2.exists())
        # Retry remaining_items using the updated registry SHA succeeds and keeps the manual note.
        res_resume = files.import_materials_batch(self.root, report['remaining_items'], self.version())
        self.assertEqual(res_resume['count'], 1)
        self.assertEqual(self.manifest().get('manual_note'), 'keep-my-manual-edit')
        self.assertFalse(f2.exists())

        # 3) Pending move journal on item #2 of a 3-item batch:
        #    - remaining_after_finish skips failed_item (because finish completes it)
        #    - remaining_after_abort includes failed_item (because abort restores it)
        f3 = self.write('a3.pdf', b'Alpha three', external=True)
        f4 = self.write('a4.pdf', b'Alpha four', external=True)
        f5 = self.write('a5.pdf', b'Alpha five', external=True)
        item3, item4, item5 = self.item(f3, 'lectures'), self.item(f4, 'exercises'), self.item(f5, 'revision')
        calls2 = {'n': 0}
        def crash_pending_on_second(root, plan):
            calls2['n'] += 1
            if calls2['n'] == 2:
                files.course_moves._write_plan(root, plan)
                raise OSError('Simulated interrupt after journal write')
            return real_start(root, plan)
        with patch.object(files.course_moves, 'start_move', side_effect=crash_pending_on_second):
            with self.assertRaises(files.BatchImportError) as ctx2:
                files.import_materials_batch(self.root, [item3, item4, item5], self.version())
        report2 = ctx2.exception.report
        self.assertTrue(report2['pending_move_recovery'])
        self.assertEqual(report2['completed_count'], 1)
        self.assertEqual(report2['remaining_after_finish'], [item5])
        self.assertEqual(report2['remaining_after_abort'], [item4, item5])
        self.assertIn('remaining_after_finish', report2['recovery_hint'])
        self.assertIn('remaining_after_abort', report2['recovery_hint'])
        # 3a) move-recover --decision finish completes item4, then remaining_after_finish moves item5.
        files.recover_moves(self.root, 'finish')
        self.assertFalse(f3.exists())
        self.assertFalse(f4.exists())
        self.assertTrue(f5.exists())
        res_finish_resume = files.import_materials_batch(self.root, report2['remaining_after_finish'], self.version())
        self.assertEqual(res_finish_resume['count'], 1)
        self.assertFalse(f5.exists())

        # 3b) move-recover --decision abort restores failed item, then remaining_after_abort moves both.
        f6 = self.write('a6.pdf', b'Alpha six', external=True)
        f7 = self.write('a7.pdf', b'Alpha seven', external=True)
        f8 = self.write('a8.pdf', b'Alpha eight', external=True)
        item6, item7, item8 = self.item(f6, 'lectures'), self.item(f7, 'exercises'), self.item(f8, 'revision')
        calls3 = {'n': 0}
        def crash_pending_on_second_abort(root, plan):
            calls3['n'] += 1
            if calls3['n'] == 2:
                files.course_moves._write_plan(root, plan)
                raise OSError('Simulated interrupt before abort')
            return real_start(root, plan)
        with patch.object(files.course_moves, 'start_move', side_effect=crash_pending_on_second_abort):
            with self.assertRaises(files.BatchImportError) as ctx3:
                files.import_materials_batch(self.root, [item6, item7, item8], self.version())
        report3 = ctx3.exception.report
        files.recover_moves(self.root, 'abort')
        self.assertFalse(f6.exists())
        self.assertTrue(f7.exists() and f8.exists())
        res_abort_resume = files.import_materials_batch(self.root, report3['remaining_after_abort'], self.version())
        self.assertEqual(res_abort_resume['count'], 2)
        self.assertFalse(f7.exists() or f8.exists())

    def test_cli_import_batch_partial_failure_outputs_resumable_json(self):
        f1 = self.write('p1.pdf', b'Part one', external=True)
        f2 = self.write('p2.pdf', b'Part two', external=True)
        payload = json.dumps([self.item(f1, 'lectures'), self.item(f2, 'exercises')])
        code = '\n'.join([
            'import json, sys',
            'from unittest.mock import patch',
            'sys.path.insert(0, ' + repr(str(SCRIPT.parent)) + ')',
            'import course_files',
            'real_start = course_files.course_moves.start_move',
            'n = {"v": 0}',
            'def fail_second(root, plan):',
            '    n["v"] += 1',
            '    if n["v"] == 2: raise OSError("disk error")',
            '    return real_start(root, plan)',
            'with patch.object(course_files.course_moves, "start_move", side_effect=fail_second):',
            '    course_files.main()',
        ])
        proc = subprocess.run(
            [sys.executable, '-B', '-c', code, 'import-batch',
             '--root', str(self.root), '--items-json', '-', '--expected', self.version()],
            input=payload, capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 2)
        out = json.loads(proc.stdout)
        self.assertEqual(out['completed_count'], 1)
        self.assertEqual(len(out['remaining_items']), 1)
        self.assertIn('disk error', proc.stderr)

    def test_cli_import_batch_first_file_pending_failure_outputs_full_recovery_report(self):
        f1 = self.write('first1.pdf', b'First one', external=True)
        f2 = self.write('first2.pdf', b'First two', external=True)
        item1, item2 = self.item(f1, 'lectures'), self.item(f2, 'exercises')
        payload = json.dumps([item1, item2])
        code = '\n'.join([
            'import sys',
            'from unittest.mock import patch',
            'sys.path.insert(0, ' + repr(str(SCRIPT.parent)) + ')',
            'import course_files',
            'def fail_first_after_journal(root, plan):',
            '    course_files.course_moves._write_plan(root, plan)',
            '    raise OSError("first item interrupted after journal")',
            'with patch.object(course_files.course_moves, "start_move", side_effect=fail_first_after_journal):',
            '    course_files.main()',
        ])
        proc = subprocess.run(
            [sys.executable, '-B', '-c', code, 'import-batch',
             '--root', str(self.root), '--items-json', '-', '--expected', self.version()],
            input=payload, capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn('first item interrupted after journal', proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out['completed_count'], 0)
        self.assertTrue(out['pending_move_recovery'])
        self.assertEqual(out['remaining_after_finish'], [item2])
        self.assertEqual(out['remaining_after_abort'], [item1, item2])
        # Recovering with abort and retrying remaining_after_abort cleanly imports both items.
        files.recover_moves(self.root, 'abort')
        res = files.import_materials_batch(self.root, out['remaining_after_abort'], self.version())
        self.assertEqual(res['count'], 2)
        self.assertFalse(f1.exists() or f2.exists())

    def test_import_batch_same_filename_different_bytes_in_one_batch(self):
        f1 = self.write('dir1/notes.pdf', b'Version A', external=True)
        f2 = self.write('dir2/notes.pdf', b'Version B', external=True)
        res = files.import_materials_batch(
            self.root, [self.item(f1, 'lectures'), self.item(f2, 'lectures')], self.version())
        self.assertEqual(res['count'], 2)
        self.assertEqual(res['moved_count'], 2)
        paths = [Path(r['path']) for r in res['results']]
        self.assertEqual(len({str(p) for p in paths}), 2)
        self.assertTrue(all(p.is_file() for p in paths))

    def test_build_indexes_missing_material_marks_both_sections_without_broken_links(self):
        p1 = self.write('kept.pdf', b'Kept file', external=True)
        p2 = self.write('missing_later.pdf', b'Will be deleted', external=True)
        self.intake(p1, 'lectures')
        r2 = self.intake(p2, 'supplements')
        Path(r2['path']).unlink()
        visible_link = self.base / 'visible_records_link'
        visible_link.symlink_to(self.root)
        res = files.build_indexes(visible_link, self.version(), self.targets())
        self.assertEqual(res['index'], str(visible_link / 'index.html'))
        html = (self.root / 'index.html').read_text()
        self.assertNotIn('missing_later.pdf">', html)
        self.assertNotIn('C01 · pp.1-3</a> — ' + r2['id'], html)
        self.assertIn('缺失，需复核', (self.root / 'materials-index.md').read_text())
        self.assertNotIn('missing_later.pdf)', (self.root / 'materials-index.md').read_text())

    def test_import_batch_last_item_pending_hint_says_no_retry_after_finish(self):
        f1 = self.write('last1.pdf', b'Last one', external=True)
        f2 = self.write('last2.pdf', b'Last two', external=True)
        item1, item2 = self.item(f1, 'lectures'), self.item(f2, 'exercises')
        real_start = files.course_moves.start_move
        calls = {'n': 0}
        def crash_last(root, plan):
            calls['n'] += 1
            if calls['n'] == 2:
                files.course_moves._write_plan(root, plan)
                raise OSError('Simulated interrupt on last item')
            return real_start(root, plan)
        with patch.object(files.course_moves, 'start_move', side_effect=crash_last):
            with self.assertRaises(files.BatchImportError) as ctx:
                files.import_materials_batch(self.root, [item1, item2], self.version())
        self.assertEqual(ctx.exception.report['remaining_after_finish'], [])
        self.assertIn('no retry needed', ctx.exception.report['recovery_hint'])
        files.recover_moves(self.root, 'finish')

    def test_index_renders_top_resume_card_from_current_md_without_leaking_solutions(self):
        files.records.write_record(self.root, 'lessons/L02.md', 'main', 'absent', '# Lesson 2\nOscillations.\n')
        files.records.write_record(self.root, 'quizzes/Q01.html', 'questions', 'absent', '<!doctype html><html><body>Quiz 1</body></html>')
        files.records.write_record(self.root, 'practice/P01.md', 'main', 'absent', '# P01\nNeeds sign check.\n')
        files.records.write_record(self.root, 'questions/solutions/P01.md', 'questions', 'absent', '# Secret Solution\nAnswer = 42.\n')
        files.records.write_record(
            self.root,
            'current.md',
            'main',
            'absent',
            '# 课程断点\n\n'
            '## 当前生效讲法约束\n'
            '- [常驻] 禁用“显然/易得”\n\n'
            '## 当前位置\n'
            '- 已讲完第 2 课阻尼振动（见 lessons/L02.md）\n\n'
            '## 下一步\n'
            '- 先做 [第 1 单元自测](quizzes/Q01.html)，再复查 practice/P01.md 的负号卡点（勿直接泄露 questions/solutions/P01.md）\n',
        )
        files.build_indexes(self.root, self.version(), self.targets(), show_solutions=False)
        html = (self.root / 'index.html').read_text(encoding='utf-8')
        md = (self.root / 'index.md').read_text(encoding='utf-8')

        self.assertIn('<section class="resume-card"', html)
        self.assertLess(html.index('<section class="resume-card"'), html.index('<div class="sections-grid">'))
        self.assertIn('已讲完第 2 课阻尼振动', html)
        self.assertIn('先做 第 1 单元自测', html)
        self.assertNotIn('禁用“显然/易得”', html)
        # Next-step link quizzes/Q01.html takes #1 primary CTA priority, followed by practice/P01.md & lessons/L02.md.
        self.assertIn('class="resume-cta" href="quizzes/Q01.html"', html)
        self.assertIn('href="practice/P01.md"', html)
        self.assertIn('href="lessons/L02.md"', html)
        self.assertIn('href="current.md"', html)
        self.assertNotIn('href="questions/solutions/P01.md"', html)

        self.assertIn('## 续学断点', md)
        self.assertLess(md.index('## 续学断点'), md.index('## 资料分类'))
        self.assertIn('[交互测验 · Q01.html](quizzes/Q01.html)', md)
        self.assertNotIn('(questions/solutions/P01.md)', md)

    def test_index_resume_card_handles_indented_next_step_and_next_mainline_without_promoting_completed_practice(self):
        # Fixture A (indented sub-bullet under "下次最优一步：" and "当前所在单元：", no next-step target file).
        files.records.write_record(self.root, 'lessons/L02.md', 'main', 'absent', '# L02\nContent.\n')
        files.records.write_record(
            self.root, 'current.md', 'main', 'absent',
            '# 当前学习断点 · SYNTH-A\n\n'
            '- **当前所在单元**：`C02`（拉格朗日推导）→ 停在 `L02` §3–§4\n'
            '- **本轮已完成产物**：\n'
            '  - 课堂记录：`lessons/L02.md`\n'
            '- **下次最优一步**：\n'
            '  - 确认看懂 §3 与 §4 后，再按慢动作展开 §5 循环坐标。\n',
        )
        files.build_indexes(self.root, self.version(), self.targets())
        html_a = (self.root / 'index.html').read_text(encoding='utf-8')
        self.assertIn('拉格朗日推导', html_a)
        self.assertIn('今天先做什么', html_a)
        self.assertIn('确认看懂 §3 与 §4 后，再按慢动作展开 §5 循环坐标。', html_a)
        # Current lesson L02.md exists on disk, so it becomes the primary CTA with an honest current-lesson label.
        self.assertIn('class="resume-cta" href="lessons/L02.md">继续当前课节 · L02.md</a>', html_a)
        self.assertIn('href="current.md">完整断点 current.md</a>', html_a)

        # Fixture B ("下一主线：" inline label + completed historical practice link must NOT hijack primary CTA).
        files.records.write_record(self.root, 'practice/L02-P01.md', 'main', 'absent', '# Completed P01\nDone.\n')
        files.records.write_record(
            self.root, 'current.md', 'main', files.records.read_record(self.root, 'current.md')['sha256'],
            '# 当前检查点\n\n'
            '- SYNTH-B，C01尚未结束。L02-P01首答正确完成，原答见 practice/L02-P01.md。\n'
            '- 下一主线：补Lorentz力、Biot-Savart与Maxwell回顾，再结束C01并接C02。\n',
        )
        targets_b = {p: files.records.read_record(self.root, p)['sha256'] for p in files.INDEX_PATHS}
        files.build_indexes(self.root, self.version(), targets_b)
        html_b = (self.root / 'index.html').read_text(encoding='utf-8')
        self.assertIn('今天先做什么', html_b)
        self.assertIn('补Lorentz力、Biot-Savart与Maxwell回顾，再结束C01并接C02。', html_b)
        self.assertIn('class="resume-cta" href="current.md">查看完整断点 current.md</a>', html_b)
        self.assertNotIn('class="resume-cta" href="practice/L02-P01.md"', html_b)

    def test_resume_summary_preserves_skill_names_and_supports_unicode_and_sentence_period(self):
        files.records.write_record(self.root, 'notes/总览.html', 'notes', 'absent', '<!doctype html><html><body>总览</body></html>')
        files.records.write_record(self.root, 'lessons/L01.md', 'main', 'absent', '# L01\nIntro.\n')
        files.records.write_record(
            self.root, 'current.md', 'main', 'absent',
            '# 当前断点\n\n'
            '- 当前所在单元：已学完 $E=mc^2$ 推导，见 lessons/L01.md.\n'
            '- 下一步：先用 $course-study 补讲推导（预算 $10 到 $20），再回 $study-planner 打开 notes/总览.html。\n',
        )
        res = files._extract_resume_summary(self.root)
        self.assertIn('〔公式见课节〕', res['where'])
        self.assertIn('$course-study', res['next_step'])
        self.assertIn('$study-planner', res['next_step'])
        self.assertIn('$10', res['next_step'])
        self.assertIn('$20', res['next_step'])
        self.assertTrue(any('总览.html' in lbl for lbl, _ in res['next_links']), res['next_links'])
        self.assertTrue(any('L01.md' in lbl for lbl, _ in res['where_links']), res['where_links'])

    def test_register_readonly_material_indexes_in_place_without_touching_external_dir(self):
        ext_dir = self.base / 'ExternalReadOnly'
        ext_dir.mkdir()
        exam_pdf = ext_dir / '2024_exam.pdf'
        exam_pdf.write_bytes(b'%PDF-1.4 fake exam bytes')
        ro_root = self.base / 'ReadOnlyCourse' / '学习产出'
        init_res = files.init_course(ro_root, ext_dir, 'RO-101', materials_access='read_only')
        self.assertEqual(init_res['materials_access'], 'read_only')
        self.assertEqual(sorted(p.name for p in ext_dir.iterdir()), ['2024_exam.pdf'])

        _, sha = files.registry(ro_root)
        reg_res = files.register_readonly_material(ro_root, {
            'path': str(exam_pdf),
            'sha256': files.sha_file(exam_pdf),
            'category': 'exams',
            'chapters': [{'chapter': 'C01', 'locator': 'Q1-Q3'}],
            'inspection': '已核对 2024 试卷首页与题号',
        }, sha)
        self.assertEqual(reg_res['mode'], 'reference')
        self.assertEqual(reg_res['path'], str(exam_pdf))
        self.assertEqual(sorted(p.name for p in ext_dir.iterdir()), ['2024_exam.pdf'])
        data, sha2 = files.registry(ro_root)
        self.assertEqual(len(data['entries']), 1)
        self.assertEqual(data['entries'][0]['import_mode'], 'reference')
        targets = {p: 'absent' for p in files.INDEX_PATHS}
        files.build_indexes(ro_root, sha2, targets)
        self.assertIn('2024_exam.pdf', (ro_root / 'materials-index.md').read_text(encoding='utf-8'))

    def test_copied_manifest_with_explicit_writable_reverts_to_readonly_until_authorized_for_new_root(self):
        orig_home = self.base / 'OrigCourse'
        orig_root = orig_home / '学习产出'
        orig_mats = orig_home / '资料'
        orig_mats.mkdir(parents=True)
        files.init_course(orig_root, orig_mats, 'ORIG-101', materials_access='writable', course_home=orig_home)
        orig_manifest = json.loads((orig_root / 'materials.json').read_text(encoding='utf-8'))
        self.assertEqual(orig_manifest['authorized_record_root'], str(orig_root))
        inbox_file = orig_mats / 'inbox' / 'new_lec.pdf'
        inbox_file.write_bytes(b'Original course inbox file')

        # Copy manifest (both with authorized_record_root and legacy stripped) into a separate trial root.
        for label, strip_auth in (('bound', False), ('legacy_unbound', True)):
            with self.subTest(variant=label):
                trial_home = self.base / f'Trial-{label}'
                trial_root = trial_home / '学习产出'
                trial_root.mkdir(parents=True)
                copied = dict(orig_manifest)
                if strip_auth:
                    copied.pop('authorized_record_root', None)
                (trial_root / 'materials.json').write_text(json.dumps(copied, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
                reg, sha = files.registry(trial_root)
                self.assertTrue(files.is_readonly_materials(reg, record_root=trial_root))
                self.assertTrue(files.is_readonly_materials(reg, course_home=trial_home, record_root=trial_root))
                reinit = files.init_course(trial_root, orig_mats, 'ORIG-101')
                self.assertEqual(reinit['materials_access'], 'read_only')
                self.assertIsNone(reinit['inbox'])
                with self.assertRaisesRegex(ValueError, 'read-only'):
                    files.import_material(trial_root, {
                        'path': str(inbox_file), 'sha256': files.sha_file(inbox_file),
                        'category': 'lectures', 'chapters': [{'chapter': 'C01', 'locator': 'p1'}], 'inspection': 'trial',
                    }, sha)
                self.assertTrue(inbox_file.exists())

                # Explicit set_materials_access binds authorized_record_root to trial_root.
                migrated = files.set_materials_access(trial_root, 'writable', sha)
                self.assertEqual(migrated['materials_access'], 'writable')
                reg2, _ = files.registry(trial_root)
                self.assertEqual(reg2['authorized_record_root'], str(trial_root))
                self.assertFalse(files.is_readonly_materials(reg2, record_root=trial_root))

    def test_study_cues_filter_done_revisits_and_nonformal_dates_and_index_embeds_live_countdown(self):
        import base64
        import hashlib
        import re
        files.records.write_record(
            self.root, 'course.md', 'main', 'absent',
            '# 课程档案\n\n'
            '```markdown\n- 期末考试：2028-01-01\n```\n'
            '- 示例说明：例如期中考试：2028-03-03，参考 `期末考试：2028-02-02` 格式。\n'
            '- 本讲分析 2024-05-10 历年真题 exam paper。\n'
            '- 期末考试：2029-06-20\n'
            '- 期中考试：2029-05-10\n',
        )
        files.records.write_record(
            self.root, 'current.md', 'main', 'absent',
            '# 当前学习断点\n\n'
            '- 当前停在：第 1 章\n'
            '- 下一步：复习推导\n'
            '- 待回访：独立默写欧拉-拉格朗日方程\n\n'
            '## 待回访\n'
            '- [x] 已完成旧回访项\n'
            '- [X] 另一个已勾选回访项\n'
            '- ~~划掉的旧回访项~~\n'
            '- ✅ 已通过项\n'
            '- 哈密顿量定义（已回访）\n'
            '- [ ] 衰变常数与半衰期区分\n',
        )
        cues = files.extract_study_cues(self.root)
        self.assertEqual(cues['revisit_items'], ['独立默写欧拉-拉格朗日方程', '衰变常数与半衰期区分'])
        self.assertEqual([e['date'] for e in cues['exam_dates']], ['2029-05-10', '2029-06-20'])

        files.build_indexes(self.root, self.version(), self.targets())
        html = (self.root / 'index.html').read_text(encoding='utf-8')
        md = (self.root / 'index.md').read_text(encoding='utf-8')
        self.assertIn('data-exam-date="2029-05-10"', html)
        self.assertIn('data-exam-countdown', html)
        self.assertIn('截至 ', md)
        self.assertNotIn('2028-01-01', html)
        self.assertNotIn('已完成旧回访项', html)
        from html import unescape as html_unescape
        m_script = re.search(r'<script>(.*?)</script>', html, re.DOTALL)
        self.assertIsNotNone(m_script)
        expected_hash = base64.b64encode(hashlib.sha256(m_script.group(1).encode('utf-8')).digest()).decode()
        self.assertIn(f"script-src 'sha256-{expected_hash}'", html_unescape(html))

    def test_tentative_cancelled_exam_dates_ignored_and_revisit_section_excludes_exam_dates_and_honors_status(self):
        files.records.write_record(
            self.root, 'course.md', 'main', 'absent',
            '# 课程档案\n\n'
            '- 期末日期：待定，可能是 2029-06-20\n'
            '- 期中日期：2029-05-10（已取消）\n'
            '- 补考日期：~~2029-07-01~~\n'
            '- 期末考试日期：2029-06-25\n',
        )
        files.records.write_record(
            self.root, 'current.md', 'main', 'absent',
            '# 当前学习断点\n\n'
            '- 当前停在：第 2 章\n'
            '- 下一步：整理习题\n\n'
            '## 待回访\n'
            '- 期末考试：2029-06-25\n'
            '- [已完成] 已掌握的旧推导\n'
            '- 量子隧穿（状态：已完成）\n'
            '- status: done | 已关闭项\n'
            '- [待回访] 哈密顿正则方程推导\n'
            '- 状态：待回访 | 角动量对易关系\n',
        )
        cues = files.extract_study_cues(self.root)
        self.assertEqual([e['date'] for e in cues['exam_dates']], ['2029-06-25'])
        self.assertTrue(cues['exam_dates'][0]['confirmed'])
        self.assertEqual(cues['revisit_items'], ['哈密顿正则方程推导', '角动量对易关系'])
        self.assertEqual(
            cues['revisit_entries'],
            [{'text': '哈密顿正则方程推导', 'status': 'pending'}, {'text': '角动量对易关系', 'status': 'pending'}],
        )

    def test_important_dates_excludes_non_exam_deadlines_and_current_overrides_cancelled_or_rescheduled_course_dates(self):
        # 1) Non-exam deadlines under ## 重要日期 / ## Important Dates MUST NOT be treated as exam dates,
        #    while actual exam lines inside the same section ARE extracted.
        files.records.write_record(
            self.root, 'course.md', 'main', 'absent',
            '# 课程档案\n\n'
            '## 重要日期\n'
            '- 作业 1 截止：2029-04-15\n'
            '- 实验报告提交：2029-04-22\n'
            '- 期中考试：2029-05-10\n\n'
            '## Important Dates\n'
            '- Homework 2 due: 2029-04-28\n'
            '- Project deadline: 2029-05-01\n'
            '- Final exam: 2029-06-20\n',
        )
        files.records.write_record(
            self.root, 'current.md', 'main', 'absent',
            '# 当前断点\n\n'
            '- 下一步：期中考试可能考欧拉-拉格朗日方程。\n'
            '- 备注：如果期末考试推迟，再调整复习顺序。\n',
        )
        cues_base = files.extract_study_cues(self.root)
        self.assertEqual([e['date'] for e in cues_base['exam_dates']], ['2029-05-10', '2029-06-20'])

        # 2) current.md cancels midterm WITHOUT repeating the old date (even when replaced by coursework)
        #    -> suppresses course.md midterm while keeping final intact!
        cur_sha = files.records.read_record(self.root, 'current.md')['sha256']
        files.records.write_record(
            self.root, 'current.md', 'main', cur_sha,
            '# 当前断点\n\n'
            '- 期中考试已取消，改为课程论文\n',
        )
        cues_cancel = files.extract_study_cues(self.root)
        self.assertEqual([e['date'] for e in cues_cancel['exam_dates']], ['2029-06-20'])

        # 3) current.md cancels midterm WITH explicit date (and cancels final via formal TBD) -> no countdown on index.html!
        cur_sha = files.records.read_record(self.root, 'current.md')['sha256']
        files.records.write_record(
            self.root, 'current.md', 'main', cur_sha,
            '# 当前断点\n\n'
            '- 当前停在：第 2 章\n'
            '- 下一步：整理推导\n\n'
            '## 考试日期\n'
            '- 期中日期：2029-05-10（已取消）\n'
            '- 期末考试：待定\n',
        )
        cues_none = files.extract_study_cues(self.root)
        self.assertEqual(cues_none['exam_dates'], [])
        files.build_indexes(self.root, self.version(), self.targets())
        html_none = (self.root / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('data-exam-countdown', html_none)
        self.assertNotIn('data-exam-date', html_none)
        self.assertNotIn('考试倒计时', html_none)
        self.assertNotIn('2029-05-10', html_none)
        self.assertNotIn('2029-06-20', html_none)

        # 4) current.md reschedules midterm to a new confirmed date -> replaces course.md midterm while keeping final.
        cur_sha = files.records.read_record(self.root, 'current.md')['sha256']
        files.records.write_record(
            self.root, 'current.md', 'main', cur_sha,
            '# 当前断点\n\n'
            '- 期中考试：2029-05-18\n',
        )
        cues_new = files.extract_study_cues(self.root)
        self.assertEqual([e['date'] for e in cues_new['exam_dates']], ['2029-05-18', '2029-06-20'])

    def test_same_file_exam_cancellation_and_confirmed_reschedule_merge_chronologically(self):
        # 1) Within the SAME current.md, listing an exam date first and cancelling it later removes it from countdown!
        files.records.write_record(
            self.root, 'current.md', 'main', 'absent',
            '# 当前断点\n\n'
            '- 当前停在：第 3 章\n'
            '- 下一步：巩固推导\n\n'
            '## 考试日期\n'
            '- 期中考试：2029-02-20\n'
            '- 期末考试：2029-06-20\n'
            '- 2029-02-20 已取消\n',
        )
        cues1 = files.extract_study_cues(self.root)
        self.assertEqual([e['date'] for e in cues1['exam_dates']], ['2029-06-20'])

        # 2) Same-line confirmed reschedule ("原 2029-02-20，已确认改至 2029-03-01", Chinese year-month-day,
        #    and English "rescheduled from ... to ...") drops the old date and keeps the confirmed new date!
        cur_sha = files.records.read_record(self.root, 'current.md')['sha256']
        files.records.write_record(
            self.root, 'current.md', 'main', cur_sha,
            '# 当前断点\n\n'
            '- 期中考试：原 2029-02-20，已确认改至 2029-03-01\n'
            '- 期末考试：原 2029年6月20日，已确认改至 2029年6月28日\n'
            '- Resit exam: rescheduled from 2029-08-10 to 2029-08-20\n',
        )
        cues2 = files.extract_study_cues(self.root)
        self.assertEqual([e['date'] for e in cues2['exam_dates']], ['2029-03-01', '2029-06-28', '2029-08-20'])
        files.build_indexes(self.root, self.version(), self.targets())
        html2 = (self.root / 'index.html').read_text(encoding='utf-8')
        self.assertIn('data-exam-date="2029-03-01"', html2)
        self.assertNotIn('data-exam-date="2029-02-20"', html2)

        # 3) Tentative reschedule ("拟改至 ... 待确认") MUST drop old date AND refuse to confirm the tentative new date!
        cur_sha = files.records.read_record(self.root, 'current.md')['sha256']
        files.records.write_record(
            self.root, 'current.md', 'main', cur_sha,
            '# 当前断点\n\n'
            '- 期中考试：2029-02-20\n'
            '- 期中考试：原 2029-02-20，拟改至 2029-03-01（待确认）\n',
        )
        cues3 = files.extract_study_cues(self.root)
        self.assertEqual(cues3['exam_dates'], [])

        # 4) Year anchored on old date + month/day on new date ("原暂定 2029-02-20，现已确认改至 3 月 1 日") works cleanly.
        cur_sha = files.records.read_record(self.root, 'current.md')['sha256']
        files.records.write_record(
            self.root, 'current.md', 'main', cur_sha,
            '# 当前断点\n\n'
            '- 期中考试：原暂定 2029-02-20，现已确认改至 3 月 1 日\n',
        )
        cues4 = files.extract_study_cues(self.root)
        self.assertEqual([e['date'] for e in cues4['exam_dates']], ['2029-03-01'])

    def test_exam_dates_ignore_adjacent_qa_and_negations_and_isolate_same_day_numbered_exams(self):
        # 1) Adjacent non-exam events ("期末考试答疑改期", "Final exam review session") and negated
        #    reschedule/cancellation ("期末考试不会改期", "Final exam will not be rescheduled") MUST NOT touch exam dates!
        files.records.write_record(
            self.root, 'course.md', 'main', 'absent',
            '# 课程档案\n\n'
            '- 期末考试：2029-06-20\n',
        )
        files.records.write_record(
            self.root, 'current.md', 'main', 'absent',
            '# 当前断点\n\n'
            '- 期末考试答疑改期至 2029-06-18\n'
            '- 期末考试答疑已取消\n'
            '- Final exam review session rescheduled from 2029-06-15 to 2029-06-17\n'
            '- 期末考试不会改期\n'
            '- 期末考试未取消，照常进行\n'
            '- Final exam will not be rescheduled\n',
        )
        cues_safe = files.extract_study_cues(self.root)
        self.assertEqual([e['date'] for e in cues_safe['exam_dates']], ['2029-06-20'])

        # 2) Two differently-numbered exams on the SAME day: cancelling or rescheduling exam 1
        #    MUST preserve exam 2 on the same date!
        course_sha = files.records.read_record(self.root, 'course.md')['sha256']
        files.records.write_record(
            self.root, 'course.md', 'main', course_sha,
            '# 课程档案\n\n'
            '- 期中考试 1：2029-05-10\n'
            '- 期中考试 2：2029-05-10\n'
            '- 考试 1：2029-06-10\n'
            '- 考试 2：2029-06-10\n',
        )
        cur_sha = files.records.read_record(self.root, 'current.md')['sha256']
        files.records.write_record(
            self.root, 'current.md', 'main', cur_sha,
            '# 当前断点\n\n'
            '- 期中考试 1：2029-05-10（已取消）\n'
            '- 期中考试 2 答疑改期至 2029-05-08\n'
            '- 考试 1：原 2029-06-10，已确认改至 2029-06-12\n',
        )
        cues_iso = files.extract_study_cues(self.root)
        self.assertEqual([e['date'] for e in cues_iso['exam_dates']], ['2029-05-10', '2029-06-10', '2029-06-12'])
        self.assertTrue(any('期中考试 2' in e['context'] for e in cues_iso['exam_dates']), cues_iso['exam_dates'])
        self.assertFalse(any('期中考试 1' in e['context'] for e in cues_iso['exam_dates']), cues_iso['exam_dates'])
        self.assertTrue(any('考试 2' in e['context'] and e['date'] == '2029-06-10' for e in cues_iso['exam_dates']), cues_iso['exam_dates'])
        self.assertTrue(any('考试 1' in e['context'] and e['date'] == '2029-06-12' for e in cues_iso['exam_dates']), cues_iso['exam_dates'])

    def test_negated_target_date_not_confirmed_and_legacy_resume_links_and_revisit_plans_extracted(self):
        # 1) "不会改至 2027-03-01，仍为 2027-02-20" MUST confirm ONLY 2027-02-20, NEVER 2027-03-01!
        #    Alternative-date free text ("2027-05-01 或 2027-05-08") stays unconfirmed.
        files.records.write_record(
            self.root, 'current.md', 'main', 'absent',
            '# 当前断点\n\n'
            '- 期末考试：不会改至 2027-03-01，仍为 2027-02-20\n'
            '- 期中考试：2027-05-01 或 2027-05-08\n'
            '- 当前停在：C01 电磁感应（停在 L02 §3）\n'
            '- 下一步：先回看 C01 笔记完成剩余推导，再试做 P01。\n'
            '- 章末回访：\n'
            '  - C01 结束后用一道新题复验法拉第定律正负号判断\n',
        )
        files.records.write_record(self.root, 'notes/chapters/C01.html', 'notes', 'absent', '<!doctype html><html><body><section id="topic-faraday">C01</section></body></html>')
        files.records.write_record(self.root, 'lessons/L02.md', 'main', 'absent', '# L02\nContent.\n')
        files.records.write_record(self.root, 'questions/prompts/P01.md', 'questions', 'absent', '# P01\nPrompt.\n')

        cues = files.extract_study_cues(self.root)
        self.assertEqual([e['date'] for e in cues['exam_dates']], ['2027-02-20'])
        self.assertEqual([e['date'] for e in cues['unconfirmed_exam_dates']], ['2027-05-01', '2027-05-08'])
        self.assertEqual(cues['revisit_items'], ['C01 结束后用一道新题复验法拉第定律正负号判断'])

        resume = files._extract_resume_summary(self.root)
        self.assertEqual(resume['next_links'], [('回看 C01 笔记', 'notes/chapters/C01.html'), ('练习题 · P01.md', 'questions/prompts/P01.md')])
        self.assertEqual(resume['where_links'], [('继续当前课节 · L02.md', 'lessons/L02.md')])

        # 2) Explicit anchored Markdown link in 续学链接 preserves both readable label and #fragment when valid!
        cur_sha = files.records.read_record(self.root, 'current.md')['sha256']
        files.records.write_record(
            self.root, 'current.md', 'main', cur_sha,
            '# 当前断点\n\n'
            '- 当前停在：C01 §3\n'
            '- 下一步：展开法拉第定律符号约定\n'
            '- 续学链接：[§4 法拉第定律符号约定](notes/chapters/C01.html#topic-faraday)\n'
            '- 待回访：无\n',
        )
        resume_anchored = files._extract_resume_summary(self.root)
        self.assertEqual(resume_anchored['next_links'], [('§4 法拉第定律符号约定', 'notes/chapters/C01.html#topic-faraday')])
        self.assertEqual(resume_anchored['broken_anchors'], [])
        self.assertEqual(resume_anchored['revisit_items'], [])
        files.build_indexes(self.root, self.version(), self.targets())
        html = (self.root / 'index.html').read_text(encoding='utf-8')
        self.assertIn('class="resume-cta" href="notes/chapters/C01.html#topic-faraday">§4 法拉第定律符号约定</a>', html)

        # 3) If the anchor is later removed from C01.html, index rebuild MUST fall back to an honest chapter landing page!
        c01_sha = files.records.read_record(self.root, 'notes/chapters/C01.html')['sha256']
        files.records.write_record(self.root, 'notes/chapters/C01.html', 'notes', c01_sha, '<!doctype html><html><body><section id="other">Updated C01</section></body></html>')
        targets2 = {p: files.records.read_record(self.root, p)['sha256'] for p in files.INDEX_PATHS}
        files.build_indexes(self.root, self.version(), targets2)
        html_broken = (self.root / 'index.html').read_text(encoding='utf-8')
        self.assertIn('class="resume-cta" href="notes/chapters/C01.html">章笔记首页 · C01.html</a>', html_broken)
        self.assertNotIn('href="notes/chapters/C01.html#topic-faraday"', html_broken)
        self.assertNotIn('>§4 法拉第定律符号约定</a>', html_broken)
        self.assertIn('data-broken-resume-anchors', html_broken)

    def test_legacy_phas_revisit_formats_and_backup_or_unconfirmed_exam_dates(self):
        # 1) Legacy PHAS0049 format: study-plan.md has "## 待回访队列" with 2 items + current lesson L02.md.
        files.records.write_record(self.root, 'lessons/L02.md', 'main', 'absent', '# L02\nDeepening.\n')
        files.records.write_record(
            self.root, 'study-plan.md', 'main', 'absent',
            '# 学习计划\n\n## 待回访队列\n'
            '- C01 结束后用新题检验循环动量辨识（待观察）\n'
            '- 下次课后独立区分约化哈密顿量与机械能\n'
            '- [x] 已完成旧回访\n',
        )
        files.records.write_record(
            self.root, 'current.md', 'main', 'absent',
            '# 当前断点\n\n'
            '- 当前所在单元：C02，停在 L02 §3\n'
            '- 下一步：深化 L02 的守恒量推导\n',
        )
        cues_49 = files.extract_study_cues(self.root)
        self.assertEqual(len(cues_49['revisit_items']), 2, cues_49['revisit_items'])
        self.assertIn('C01 结束后用新题检验循环动量辨识', cues_49['revisit_items'][0])
        files.build_indexes(self.root, self.version(), self.targets())
        html_49 = (self.root / 'index.html').read_text(encoding='utf-8')
        self.assertIn('class="resume-cta" href="lessons/L02.md">', html_49)
        self.assertIn('C01 结束后用新题检验循环动量辨识', html_49)

        # 2) Legacy PHAS0038 format: "- 复习：C01结束时……" + existing C01 chapter notes labeled "回看 C01 笔记".
        files.records.write_record(self.root, 'notes/chapters/C01.html', 'notes', 'absent', '<!doctype html><html><body>C01</body></html>')
        plan_sha = files.records.read_record(self.root, 'study-plan.md')['sha256']
        files.records.write_record(self.root, 'study-plan.md', 'main', plan_sha, '# 学习计划\n\n无待回访项。\n')
        cur_sha = files.records.read_record(self.root, 'current.md')['sha256']
        files.records.write_record(
            self.root, 'current.md', 'main', cur_sha,
            '# 当前断点\n\n'
            '- 下一主线：补完剩余内容，再结束 C01 进入 C02。\n'
            '- 复习：C01结束时用一道新题复验 Lorentz 力与磁场方向\n',
        )
        cues_38 = files.extract_study_cues(self.root)
        self.assertEqual(cues_38['revisit_items'], ['C01结束时用一道新题复验 Lorentz 力与磁场方向'])
        targets_38 = {p: files.records.read_record(self.root, p)['sha256'] for p in files.INDEX_PATHS}
        files.build_indexes(self.root, self.version(), targets_38)
        html_38 = (self.root / 'index.html').read_text(encoding='utf-8')
        self.assertIn('class="resume-cta" href="notes/chapters/C01.html">回看 C01 笔记</a>', html_38)
        self.assertIn('C01结束时用一道新题复验 Lorentz 力与磁场方向', html_38)

        # 3) Backup exam date ("2027-02-20，备选 2027-03-01"), alternative dates ("或"), confirmation switch,
        #    and two truly independent exams.
        cur_sha = files.records.read_record(self.root, 'current.md')['sha256']
        files.records.write_record(
            self.root, 'current.md', 'main', cur_sha,
            '# 当前断点\n\n'
            '- 期末考试日期：2027-02-20，备选 2027-03-01。\n',
        )
        cues_bak = files.extract_study_cues(self.root)
        self.assertEqual([e['date'] for e in cues_bak['exam_dates']], ['2027-02-20'])
        self.assertEqual([e['date'] for e in cues_bak['unconfirmed_exam_dates']], ['2027-03-01'])
        self.assertEqual(cues_bak['unconfirmed_exam_dates'][0]['status'], 'backup')
        targets_bak = {p: files.records.read_record(self.root, p)['sha256'] for p in files.INDEX_PATHS}
        files.build_indexes(self.root, self.version(), targets_bak)
        html_bak = (self.root / 'index.html').read_text(encoding='utf-8')
        self.assertIn('data-exam-date="2027-02-20"', html_bak)
        self.assertNotIn('data-exam-date="2027-03-01"', html_bak)
        self.assertIn('data-unconfirmed-exam-dates', html_bak)
        self.assertIn('2027-03-01（备选）', html_bak)

        # Confirming final date later clears old unconfirmed/alternative candidates and switches countdown!
        cur_sha = files.records.read_record(self.root, 'current.md')['sha256']
        files.records.write_record(
            self.root, 'current.md', 'main', cur_sha,
            '# 当前断点\n\n'
            '- 期中考试日期：2027-01-15\n'
            '- 期末考试日期：2027-02-20 或 2027-03-01\n'
            '- 期末考试日期：2027-03-01\n',
        )
        cues_conf = files.extract_study_cues(self.root)
        self.assertEqual([e['date'] for e in cues_conf['exam_dates']], ['2027-01-15', '2027-03-01'])
        self.assertEqual(cues_conf['unconfirmed_exam_dates'], [])


if __name__ == '__main__':
    unittest.main()
