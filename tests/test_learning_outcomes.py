"""Reproduce integration risks without accessing a learner's course."""
import json
from pathlib import Path
import shutil
import unittest

if __package__:
    from . import test_course_delivery as td, test_exam_statistics as exam, test_student_output as so
else:
    import test_course_delivery as td, test_exam_statistics as exam, test_student_output as so

d, r, files = td.delivery, td.records, td.files
learn = d.learning_evidence


def write(root, text):
    r.write_record(root, 'current.md', 'main', r.read_record(root, 'current.md')['sha256'], text)


def row(question, date='2025-01-01', stage='baseline', mark='incorrect', help='none'):
    return dict(date=date, question=question, stage=stage, goal='摩擦功', help=help, observed=dict(method=mark))


class LearningTests(unittest.TestCase):
    def setUp(self):
        t = self.t = td.CourseDeliveryTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.setup()
        self.base, self.home = t.root, t.home

    def restart(self, **kwargs):
        return Path(d.rounds.restart(self.home, **kwargs)['root'])

    def status(self):
        return d.course_status(self.base)

    def feedback(self, obs):
        q = obs['question']
        p, f = 'questions/prompts/' + q + '.md', 'practice/' + q + '.md'
        self.t.output(p, 'Question ' + q + ' method test')
        run = self.t.begin('feedback', [dict(path=f, kind='feedback', freshness='new')],
                           question_refs=[dict(id=q, path=p)])
        self.t.output(f, '独立选择方法，检查关键理由。' + q + '\n<!-- learning: ' + json.dumps(obs) + ' -->\n')
        result = d.finish_course(self.base, run['run'], checkpoint_draft='反馈已核对，下一步：' + q + '订正。')
        self.assertEqual(result['status'], 'verified', result['errors'])

    def test_feedback_is_scoped_to_verified_work(self):
        self.feedback(row('P01'))
        self.feedback(row('P02', '2025-01-02', 'parallel', 'correct'))
        self.feedback(row('P03', '2025-01-09', 'delayed', 'correct'))
        self.feedback(row('P04', '2025-01-10', 'transfer', 'partial'))
        out = learn.report(self.base)
        self.assertEqual(out['observations'], 4, out)
        stats = out['goals']['摩擦功']['method']
        self.assertEqual(stats['comparison']['before']['result'], 'incorrect')
        self.assertEqual(stats['comparison']['later']['result'], 'correct')
        self.assertEqual(stats['opportunities'][2]['days_since_observation'], 7)
        self.assertEqual(stats['counts']['transfer']['partial'], 1)
        (self.base / 'practice/P02.md').write_text('unverified change')
        (self.base / 'questions/prompts/P03.md').write_text('replaced')
        out = learn.report(self.base)
        self.assertEqual(len(out['warnings']), 2)
        self.assertNotIn('comparison', out['goals']['摩擦功']['method'])
        self.restart()
        self.assertFalse(learn.report(self.base)['goals'])

    def test_course_home_lookup_is_read_only_and_respects_switches(self):
        self.feedback(row('P01'))
        self.assertEqual(d.course_status(self.home)['root'], str(self.base))
        self.assertEqual(learn.report(self.home)['observations'], 1)
        self.assertEqual(files.resolve_record_root(self.home), self.home)
        self.assertFalse((self.home / '.course-records.lock').exists())
        branch = self.restart(chapter='第三章')
        self.assertEqual(d.course_status(self.home)['root'], str(branch))
        self.assertNotIn('P01', learn.student_report(learn.report(self.home)))
        self.restart(return_main=True)
        self.assertIn('第三章', learn.student_report(learn.report(self.home)))
        fresh = self.restart()
        self.assertEqual(learn.report(self.home)['root'], str(fresh))
        self.assertEqual(learn.report(self.home)['chapter_returns'], [])
        self.assertFalse(learn.report(self.home)['goals'])

    def test_snapshot_never_guesses_between_courses_or_follows_implicit_link(self):
        (self.home / 'current.md').write_text('另一门课程')
        self.assertEqual(files.resolve_snapshot_root(self.home), self.home)
        outer = self.home / '其他目录'
        outer.mkdir()
        (outer / '学习产出').symlink_to(self.base, target_is_directory=True)
        with self.assertRaises(ValueError):
            d.course_status(outer)

    def test_readable_feedback_tracks_support_counterexamples_and_scope(self):
        import sys, subprocess
        self.feedback(row('P01', mark='correct'))
        self.feedback(row('P02', '2025-01-03', 'parallel', 'incorrect'))
        self.feedback(row('P03', '2025-01-05', 'parallel', 'correct', 'hint'))
        args = [sys.executable, '-B', str(td.SCRIPTS / 'course_delivery.py'), 'evidence',
                '--root', str(self.home), '--student', '--goal']
        result = subprocess.check_output(args + ['摩擦功'], text=True)
        self.assertIn('P02', result)
        self.assertIn('P03', result)
        self.assertIn('提示后', result)
        self.assertNotIn('独立作答）做对了', result)
        self.assertEqual(result.count('下一步建议'), 1)
        self.assertNotIn('P02', subprocess.check_output(args + ['电场'], text=True))
        self.feedback(row('P04', '2025-01-06', 'transfer', 'correct'))
        self.feedback(row('P05', '2025-01-13', 'delayed', 'partial'))
        result = learn.student_report(learn.report(self.base))
        self.assertIn('间隔 7 天', result)
        self.assertIn('换情境', result)
        self.assertIn('只完成了一部分', result)
        self.assertNotIn('可以继续主线', result)

    def test_readable_summary_filters_legacy_math_and_avoids_claiming_repeats(self):
        seq = [row('P01', help='solution'), row('P01', stage='transfer', mark='correct')]
        stats = learn.summarize([dict(x, sequence=i, source=str(i), goal=r'能量 \frac{1}{2}')
                                 for i, x in enumerate(seq)])
        result = learn.student_report(dict(goals=stats, warnings=['private path']))
        self.assertIn('同题重做', result)
        self.assertNotIn('独立作答', result)
        self.assertNotIn('private path', result)
        self.assertFalse(d.math_text.student_issues(result))

    def test_hint_and_repetition_never_count_as_transfer(self):
        seq = [row('P01', help='hint'), row('P01', stage='transfer', mark='correct'),
               row('P02', stage='delayed', mark='correct'), row('P03', stage='parallel', mark='correct', help='self')]
        stats = learn.summarize([dict(x, sequence=i, source=str(i)) for i, x in enumerate(seq)])['摩擦功']['method']
        self.assertEqual(stats['counts']['repeat']['total'], 1)
        self.assertEqual(stats['counts']['supported_or_unknown']['total'], 2)
        self.assertEqual(stats['counts']['interval_unverified']['total'], 1)
        self.assertNotIn('comparison', stats)
        ref = [{'id': 'Q', 'html_qids': ['P01'], 'path': 'quizzes/Q.html'}]
        with self.assertRaises(ValueError):
            learn.observations('[P01] history_unknown=true\n<!-- learning: ' + json.dumps(row('P01')) + ' -->', ref)
        with self.assertRaises(ValueError):
            learn.observations('<!-- learning: ' + json.dumps(row('P02')) + ' -->', ref)

    def test_recovery_never_implicitly_reopens_previous_attempt(self):
        root = self.restart()
        shutil.rmtree(root)
        with self.assertRaises(ValueError):
            self.status()
        with self.assertRaises(ValueError):
            self.restart()
        clean = self.restart(course='SYNTHETIC', materials_root=self.t.materials)
        self.assertNotEqual(clean, root)
        self.assertIn('第一课', self.status()['next_step'])
        self.assertEqual(self.status()['entry_count'], 0)
        self.assertTrue(any((self.base / '.history').glob('*当前轮次.json')))
        (clean / '本轮.json').unlink()
        (clean / r.PENDING).write_text('{}')
        with self.assertRaisesRegex(ValueError, 'Incomplete'):
            self.restart(course='SYNTHETIC', materials_root=self.t.materials)

    def test_recovery_rejects_links_and_accepts_broken_json(self):
        root = self.restart()
        pointer = self.base / r.ROUND_POINTER
        pointer.write_text('{')
        self.restart(course='SYNTHETIC', materials_root=self.t.materials)
        pointer.unlink()
        pointer.symlink_to(root / '本轮.json')
        with self.assertRaises(ValueError):
            self.restart(course='SYNTHETIC', materials_root=self.t.materials)

    def test_unowned_files_are_preserved(self):
        root = self.restart()
        for folder, name in [('lessons','私稿.md'), ('notes','私稿.json'), ('quizzes','私稿.html')]:
            (root / folder).mkdir(exist_ok=True)
            (root / folder / name).write_text('student notes')
        self.restart()
        result = d.rounds.purge_archive(self.base, root.name)
        self.assertTrue(all(name in result['preserved'] for name in ['lessons/私稿.md','notes/私稿.json','quizzes/私稿.html']))
        self.assertIn('current.md', result['files'])

    def test_switch_and_return_invalidate_stale_work(self):
        before = self.status()['round_token']
        spec = [dict(kind='lesson', path='lessons/L01.md', source_paths=[self.t.first['path']])]
        run = self.t.begin('lesson', spec, allow_deferred_notes=True)
        self.restart(chapter='第三章')
        with self.assertRaisesRegex(ValueError, 'Inactive'):
            d.begin_course(self.home, self.base, 'lesson', dict(expected=spec, allow_deferred_notes=True))
        self.restart(return_main=True)
        self.assertNotEqual(before, self.status()['round_token'])
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.t.begin('lesson', spec, allow_deferred_notes=True, round_token=before)
        with self.assertRaisesRegex(ValueError, 'changed'):
            d.finish_course(self.base, run['run'])

    def test_branch_merges_only_observed_review_changes(self):
        self.t.output('current.md', '# 断点\n- 下一步：第六章\n## 待回访\n- [ ] 第三章：旧误区\n- [ ] 第四章：其他\n')
        branch = self.restart(chapter='第三章')
        write(branch, '# 断点\n## 待回访\n- [x] 第三章：旧误区\n- [ ] 第三章：新问题\n')
        self.restart(return_main=True)
        state = self.status()
        self.assertEqual(set(state['revisit_items']), {'第三章：新问题', '第四章：其他'})
        self.assertIn('第六章', state['next_step'])
        self.assertIn('第三章：新问题', (self.base / 'index.html').read_text())
        self.restart()
        self.assertFalse(self.status()['chapter_handoffs'])

    def test_all_cues_and_effective_mode(self):
        root = self.restart(mode='系统精讲', pace='零基础细步')
        write(root, '# 断点\n## 当前生效讲法约束\n- 本轮讲法：连续授课，标准大学步幅\n## 待回访\n'
              + ''.join('- [ ] 普通项目%d（下学期）\n' % i for i in range(6)) + '- [ ] 关键项目（今天考试前）\n')
        state = self.status()
        self.assertEqual(state['revisit_count'], 7)
        self.assertIn('关键项目', state['revisit_items'][0])
        self.assertEqual(state['round']['mode'], '连续授课')
        self.assertEqual(state['round']['pace'], '标准大学步幅')
        self.assertIn('标准大学步幅', files.round_notice(root, ''))
        self.assertNotIn('零基础细步', files.round_notice(root, ''))

    def test_course_records_are_not_raw_lesson_materials(self):
        root = self.restart(edition='新教材', materials_root=self.t.materials)
        for name in ('current.md', 'materials.json', 'study-plan.md'):
            with self.assertRaisesRegex(ValueError, 'Declare'):
                self.t.begin('lesson', [dict(kind='lesson', path='lessons/L01.md', source_paths=[str(root / name)])],
                             allow_deferred_notes=True, keep_checkpoint=True)

    def test_formula_commands_flagged_at_delivery(self):
        for text in (r'沿斜面 \searrow', r'A \Longrightarrow B', r'积分 \oiint', r'方向 \unknownsymbol', '周期 T_period'):
            self.assertTrue(d.math_text.student_issues(text), text)
        self.assertFalse(d.math_text.student_issues('沿斜面 ↘，因此可得 A ⟹ B。'))
        run = self.t.begin('lesson', [dict(kind='lesson', path='lessons/L01.md')], allow_deferred_notes=True)
        self.t.output('lessons/L01.md', r'运动方向 \searrow。')
        self.t.output('current.md', '# 新课\n下一步：考虑加速度')
        self.assertEqual(d.finish_course(self.base, run['run'])['status'], 'incomplete')

    def test_quiz_annotations_need_visible_per_question_work(self):
        r.write_record(self.base, 'quizzes/Q.html', 'questions', 'absent', '<html><body data-quiz-version="aabbccddeeff">'
                      '<article data-qid="qa" data-paper-code="PQ01">A</article>'
                      '<article data-qid="qb" data-paper-code="PQ02">B</article></body></html>')
        rel = 'practice/real.md'
        run = self.t.begin('feedback', [dict(path=rel, kind='feedback', freshness='new')],
                           question_refs=[dict(id='Q', path='quizzes/Q.html')], keep_checkpoint=True)
        visible = 'quiz_version=aabbccddeeff\n- 1. [qa] (力) | attempted=true | grading=auto | outcome=correct\n'
        hidden = '<!-- learning: ' + json.dumps(row('qb', mark='correct')) + ' -->'
        self.t.output(rel, visible + hidden)
        blocked = d.finish_course(self.base, run['run'])
        self.assertEqual(blocked['status'], 'incomplete', blocked)
        self.t.output(rel, visible + hidden.replace('"qb"', '"qa"'))
        self.assertEqual(d.finish_course(self.base, run['run'])['status'], 'verified')
        self.assertEqual(learn.report(self.base)['observations'], 1)

    def test_help_and_paper_aliases_are_scoped_to_actual_answers(self):
        refs = [dict(id='Q', path='quizzes/Q.html', html_qids=['qa','qb'],
                     paper_code_map={'PQ01': 'qa', 'PQ02': 'qb'})]
        note = '<!-- learning: ' + json.dumps(row('qa')) + ' -->'
        self.assertEqual(learn.observations('[PQ01] 手写推理。\n' + note, refs), [row('qa')])
        for body in ('[PQ01] assistance=hint(1)', '[qa] confidence=uncertain',
                     '[qa] grading=none', '[qa]\n  notes_opened=true',
                     '[qa] outcome=submitted_ungraded', '[qa] counted_in_current_exam=false'):
            with self.subTest(body=body), self.assertRaises(ValueError):
                learn.observations(body + '\n' + note, refs)
        clean = '[qa] 答题\n[qb] assistance=hint(1)\n> [qa] notes_opened=true\n'
        self.assertEqual(learn.observations(clean + note, refs), [row('qa')])
        self.assertEqual(learn.observations(clean + chr(96)*3 + '\n' + note + '\n' + chr(96)*3, refs), [])
        with self.assertRaises(ValueError):
            learn.observations('[qa] attempted=false\n' + note.replace('"none"', '"unknown"'), refs)

    def test_exported_answer_ends_at_next_heading_or_question(self):
        refs = [dict(id='Q', path='quizzes/Q.html', html_qids=['qa', 'qb'])]
        answer = '- 1. [qa] (概率 P(A|B)) | attempted=true | assistance=none\n'
        note = '<!-- learning: ' + json.dumps(row('qa')) + ' -->'
        for section in ('# 总结', '## 教师点评', '   ###### 留意', '###\t复习', '- 2. [qb] (图像) |'):
            with self.subTest(section=section):
                text = answer + section + '\n  assistance=hint(1)\n' + note
                self.assertEqual(learn.observations(text, refs), [row('qa')])
        for continuation in ('', '#编号', '####### 非标题', '    ## 缩进行', '正文中有 ## 符号'):
            with self.subTest(continuation=continuation), self.assertRaisesRegex(ValueError, 'conflicts'):
                learn.observations(answer + continuation + '\n  assistance=hint(1)\n## 点评\n' + note, refs)

    def test_delayed_success_needs_prior_independent_success_for_retention(self):
        for first in [row('P01', help='hint', mark='correct'), row('P01'), row('P01', mark='partial')]:
            seq = [first, row('P02', '2025-01-08', 'delayed', 'correct'),
                   row('P03', '2025-01-10', 'delayed', 'incorrect')]
            stats = learn.summarize([dict(x, sequence=i, source=str(i)) for i,x in enumerate(seq)])['摩擦功']['method']
            self.assertEqual(stats['opportunities'][1]['stage'], 'interval_unverified')
            self.assertEqual(stats['opportunities'][2]['days_since_observation'], 2)
            self.assertEqual(stats['counts']['delayed']['incorrect'], 1)
        seq = [row('P01', mark='correct'), row('P02', '2025-01-08', 'parallel', help='solution'),
               row('P03', '2025-01-08', 'delayed', 'correct')]
        stats = learn.summarize([dict(x, sequence=i, source=str(i)) for i,x in enumerate(seq)])['摩擦功']['method']
        self.assertEqual(stats['opportunities'][2]['stage'], 'interval_unverified')

    def test_reused_question_is_not_fresh_on_a_new_dimension(self):
        seq = [row('P01', help='solution'), dict(row('P01', '2025-01-04', 'transfer'), observed={'conditions':'correct'})]
        stats = learn.summarize([dict(x, sequence=i, source=str(i)) for i,x in enumerate(seq)])['摩擦功']
        self.assertEqual(stats['conditions']['counts']['repeat']['total'], 1)

    def test_mixed_exam_provenance(self):
        paper = exam.paper()
        for extra in (dict(material_id='ID1', material_sha256='e'*64), dict(paper_locator='pages 1-2')):
            with self.assertRaisesRegex(ValueError, 'Duplicate paper source'):
                exam.stats.summarize({'papers':[paper,dict(paper,id='copy',**extra)]})

    def test_predict_compare_explain_without_forced_answer(self):
        data = so.plot_fixture()
        plot = data['items'][0]['parameter_plot']
        plot.update(caption='衰减曲线', prediction='起点会改变吗？', explanation='两条曲线初值相等。')
        html = so.front.notes.render(data, so.ROOT)
        self.assertLess(html.index(plot['prediction']), html.index('<svg viewBox="0 0 620 260"'))
        self.assertLess(html.index('<details class="plot-explain">'), html.index(plot['explanation']))
        del plot['prediction']
        with self.assertRaises(ValueError):
            so.front.notes.render(data, so.ROOT)

    def test_evidence_rejects_print_preview_prelocked_unattempted_and_separates_quizzes(self):
        ref = [{'id': 'Q', 'html_qids': ['P01'], 'path': 'quizzes/Q.html'}]
        for marker in (
            'assistance=print_preview',
            'assistance=print_preview+hint(1)',
            'solution_exposed=print_possible',
            'prior_practice_locked=true',
            'attempted=false',
            'retry_count=1',
        ):
            with self.assertRaises(ValueError, msg=marker):
                learn.observations(f'- 1. [P01] (摩擦) | {marker}\n<!-- learning: ' + json.dumps(row('P01')) + ' -->', ref)
        # Same bare question ID across two distinct quiz files must not collapse into repeat.
        seq = [
            dict(row('q1', '2025-01-01', 'baseline', 'incorrect'), sequence=1, source='practice/Q1.md', question_ref='quizzes/Q1.html'),
            dict(row('q1', '2025-01-02', 'parallel', 'correct'), sequence=2, source='practice/Q2.md', question_ref='quizzes/Q2.html'),
        ]
        stats = learn.summarize(seq)['摩擦功']['method']
        self.assertEqual(stats['counts'].get('repeat', {}).get('total', 0), 0)
        self.assertEqual(stats['comparison']['before']['result'], 'incorrect')
        self.assertEqual(stats['comparison']['later']['result'], 'correct')

    def test_navigation_revisit_order_priority_and_chapter_reconciliation(self):
        from datetime import date, timedelta
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        root = self.restart()
        write(root, '# 断点\n## 待回访\n'
              '- [ ] 拖后项（下学期）\n'
              '- [ ] 普通无日期项\n'
              f'- [ ] 明天到期项（到期 {tomorrow}）\n'
              '- [ ] 额外项1\n- [ ] 额外项2\n- [ ] 同文件先未完成\n- [x] 同文件先未完成\n')
        state = self.status()
        self.assertNotIn('同文件先未完成', state['revisit_items'])
        self.assertLess(state['revisit_items'].index(f'明天到期项（到期 {tomorrow}）'),
                        state['revisit_items'].index('普通无日期项'))
        self.assertLess(state['revisit_items'].index('普通无日期项'),
                        state['revisit_items'].index('拖后项（下学期）'))
        keys = files.INDEX_PATHS
        versions = {k: files.sha_file(root / k) for k in keys}
        files.build_indexes(root, files.sha_file(root / 'materials.json'), versions, course_home=self.home)
        html = (root / 'index.html').read_text(encoding='utf-8')
        self.assertLess(html.index('<span class="resume-k">待回访</span>'), html.index('<summary>其余回访'))

        # Equal-timestamp checked-off item on Main must not be resurrected by chapter handoff.
        branch = self.restart(chapter='第三章')
        write(branch, '# 断点\n## 待回访\n- [ ] 第三章：边界条件 <!-- review:R01 2026-12-12T10:00:00Z -->\n')
        self.restart(return_main=True)
        self.assertTrue(any('边界条件' in item for item in self.status()['revisit_items']))
        write(root, '# 断点\n## 待回访\n- [x] 第三章：边界条件 <!-- review:R01 2026-12-12T10:00:00Z -->\n')
        self.assertFalse(any('边界条件' in item for item in self.status()['revisit_items']))

    def test_output_tree_allows_raw_file_named_output_and_shared_ancestor(self):
        raw_named = self.t.materials / '学习产出要求.pdf'
        raw_named.write_bytes(b'%PDF-1.4\n')
        self.assertFalse(files.output_tree(raw_named, self.base))
        sibling = self.home / '另一课' / '学习产出' / 'notes' / 'C01.html'
        sibling.parent.mkdir(parents=True)
        sibling.write_text('foreign')
        self.assertTrue(files.output_tree(sibling, self.base))

    def test_render_notes_publish_is_tracked_for_purge_and_legacy_purge_works(self):
        root = self.restart()
        r.write_record(root, 'lessons/L01.md', 'main', 'absent', '# 第一课\n动能与做功。')
        lesson_sha = files.sha_file(root / 'lessons/L01.md')
        draft = so.front.fixture_v3()
        draft['sources'] = [{'module': 'course-study', 'path': 'lessons/L01.md', 'sha256': lesson_sha}]
        for item in draft['items']:
            item['source_refs'] = ['lessons/L01.md']
        for cov in draft['coverage']:
            cov['source_refs'] = ['lessons/L01.md']
        html = so.front.notes.render(draft, so.ROOT, dest_path='notes/chapters/C01.html')
        html = r.bind_page(root, html)
        so.front.notes.publish(root, 'notes/chapters/C01.html', 'absent', draft, html)
        self.restart()
        preview = d.rounds.purge_archive(self.base, root.name)
        self.assertIn('notes/chapters/C01.html', preview['files'])
        self.assertNotIn('notes/chapters/C01.html', preview['preserved'])
        # Bogus inactive round path must not create orphan directory or lock file.
        bogus = self.base / r.ROUND_FOLDER / ('第999轮-' + 'a' * 32)
        with self.assertRaises(ValueError):
            r.write_record(bogus, 'current.md', 'main', 'absent', '# bad')
        self.assertFalse(bogus.exists())

    def test_exam_date_kind_detection_and_state_management(self):
        self.assertEqual(files._detect_exam_kind('- 期中考试 2027-05-01'), 'midterm')
        self.assertEqual(files._detect_exam_kind('- 期末考试 2027年6月15日'), 'final')
        self.assertEqual(files._detect_exam_kind('- 期中考试 5月10日'), 'midterm')
        self.assertEqual(files._detect_exam_kind('- Midterm 5/10'), 'midterm')
        self.assertEqual(files._detect_exam_kind('- 测验 10：2027-05-01'), 'quiz:10')
        self.t.output('course.md', '## 考试日期\n- 期中考试：2027-04-10、2027-04-12\n- 2027-05-01（暂定）\n- 2027-06-15（暂定）\n- 期末考试：2027-06-20（暂定）\n')
        self.t.output('current.md', '## 考试日期\n- 期中考试：2027-04-15\n- 2027-05-01\n- [x] 期末考试：2027-06-20\n')
        cues = files.extract_study_cues(self.base)
        self.assertEqual([e['date'] for e in cues['exam_dates']], ['2027-04-15', '2027-05-01'])
        self.assertEqual([e['date'] for e in cues['unconfirmed_exam_dates']], ['2027-06-15'])

    def test_feedback_pipe_topic_and_resume_anchors_and_data_scheme_blocked(self):
        qids = d._extract_feedback_question_ids('- 1. [Q1] (条件概率 P(A|B)) | attempted=true\n- 2. [Q2] (绝对值 |x|) | attempted=true\n')
        self.assertEqual(qids, ['Q1', 'Q2'])
        self.t.output('notes/chapters/C01.html', '<html><body><h2 id="s1">S1</h2><h2 id="s2">S2</h2></body></html>')
        self.t.output('current.md', '# 断点\n- 续学链接：[S1](notes/chapters/C01.html#s1) · [S2](notes/chapters/C01.html#s2) · [坏锚点](notes/chapters/C01.html#missing)\n')
        summary = files._extract_resume_summary(self.base)
        self.assertEqual(len(summary['next_links']), 3)
        self.assertEqual([b['fragment'] for b in summary['broken_anchors']], ['missing'])
        err = d._check_artifact_local_links(self.base, 'notes/chapters/C01.html', '<a href="data:text/html,hi">x</a>')
        self.assertIn('Unsupported link scheme', err or '')
        win_slash_err = d._check_artifact_local_links(self.base, 'notes/chapters/C01.html', '<a href="..\\lessons\\L01.md">x</a>')
        self.assertIn('must stay relative', win_slash_err or '')

    def test_student_report_prioritizes_dimension_repair_on_failed_assisted_or_repeat_and_rejects_empty_goal(self):
        import subprocess, sys
        for seq in (
            [row('P01', '2025-01-02', 'parallel', 'incorrect', 'hint')],
            [row('P01', '2025-01-01', 'baseline', 'incorrect', 'solution'),
             row('P01', '2025-01-02', 'repeat', 'partial', 'none')],
        ):
            stats = learn.summarize([dict(x, sequence=i, source=str(i)) for i, x in enumerate(seq)])
            summary = learn.student_report(dict(goals=stats))
            self.assertIn('指出题目里哪条信息决定用什么方法', summary)
            self.assertNotIn('换一道难度相近', summary)
        with self.assertRaises(ValueError):
            learn.student_report(dict(goals={}), goal='')
        with self.assertRaises(ValueError):
            learn.student_report(dict(goals={}), goal='   ')
        cmd = [sys.executable, '-B', str(td.SCRIPTS / 'course_delivery.py'), 'evidence', '--root', str(self.base)]
        for extra in (['--goal', ''], ['--student', '--goal', ''], ['--student', '--goal', '   ']):
            proc = subprocess.run(cmd + extra, capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0, extra)

    def test_math_checker_bold_currency_code_fence_and_exam_stats_guards(self):
        self.assertFalse(d.math_text.student_issues('费用是 **$5** 或 *$10*。'))
        self.assertFalse(d.math_text.student_issues('```python\nm = re.search(r"\\bword", s)\n```\n'))
        self.assertTrue(d.math_text.student_issues('```python```\nF_net = ma\n'))
        tok = d.math_text.find_raw_math_token('Cost is $10 and force is $F = ma$', strict=True)
        self.assertIn('F = ma', tok or '')
        import importlib.util
        spec = importlib.util.spec_from_file_location('cm', so.ROOT / 'skills/course-study/scripts/check_math.py')
        cm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cm)
        self.assertEqual(cm.check(r'Price \$$x$'), [])
        self.assertTrue(any(i['kind'] == 'delimiter' for i in cm.check('$$a + $b$ + c$$')))
        self.assertEqual(cm.check(r'Path C:\alpha\beta and \\frac{1}{2}'), [])
        # Exam statistics guards
        paper = exam.paper()
        partial_over = dict(paper, scope_complete=False, expected_available_marks=1)
        with self.assertRaisesRegex(ValueError, 'exceed'):
            exam.stats.analyze_paper(partial_over)
        bad_ab = dict(paper, questions=[dict(paper['questions'][0], parts=[dict(paper['questions'][0]['parts'][0], abilities=None)])])
        with self.assertRaisesRegex(ValueError, 'abilities'):
            exam.stats.analyze_paper(bad_ab)
        exam.stats.summarize({'papers': [dict(paper, paper_locator=None)]})
        with self.assertRaisesRegex(ValueError, 'exam_year'):
            exam.stats.analyze_paper(dict(paper, exam_year=-1))
        # Lesson vs chapter notes get distinct storage keys and collect_anchors rejects non-dict.
        import re
        ch = so.front.notes_behavior_fixture()
        les = dict(ch, kind='lesson')
        self.assertNotEqual(
            re.search(r'data-storage-key="([^"]+)"', so.front.notes.render(ch, so.ROOT))[1],
            re.search(r'data-storage-key="([^"]+)"', so.front.notes.render(les, so.ROOT))[1],
        )
        with self.assertRaises(ValueError):
            so.front.notes.collect_anchors([])
