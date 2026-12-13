"""End-to-end checks for the dual-agent classroom regressions."""
import json
import subprocess
import sys
import unittest

if __package__:
    from . import test_course_delivery as td
else:
    import test_course_delivery as td

d = td.delivery
evidence = d.learning_evidence


class ClassroomTests(unittest.TestCase):
    def setUp(self):
        self.t = td.CourseDeliveryTests()
        self.t.setUp()
        self.addCleanup(self.t.doCleanups)
        self.t.setup()
        self.home, self.root = self.t.home, self.t.root

    def record(self, q, chapter=None, goal='稳定性', tagged=True, stage='baseline'):
        p, f = 'questions/prompts/' + q + '.md', 'practice/' + q + '.md'
        self.t.output(p, '判断原点附近轨道的长期行为，并写明依据。')
        run = self.t.begin('feedback', [dict(path=f, kind='feedback', freshness='new')],
                           question_refs=[dict(id=q, path=p)], round_token=d.rounds.token(self.root))
        row = dict(question=q, date='2026-01-01', stage=stage, help='none', goal=goal,
                   observed={'method': 'incorrect'})
        if chapter:
            row['chapter'] = chapter
        note = '本题 ' + q + ' 只考察了线性部分，没有判断高次项。'
        if tagged:
            note += '\n<!-- learning: ' + json.dumps(row) + ' -->\n'
        self.t.output(f, note)
        out = d.finish_course(self.root, run['run'], checkpoint_draft='下一步：检查非线性项。' + q)
        self.assertEqual(out['status'], 'verified', out['errors'])

    def test_return_excludes_old_and_uncertain_chapter_from_current_recommendations(self):
        self.record('OLD', chapter='C06')
        self.record('LEGACY', goal='第六章·稳定性')
        self.record('UNKNOWN')
        self.record('OTHER', chapter='第七章', goal='守恒量')
        d.rounds.restart(self.home, chapter='第 6 章')
        self.assertEqual(evidence.report(self.home)['observations'], 0)
        d.rounds.restart(self.home, return_main=True)
        data = evidence.report(self.home)
        self.assertEqual(data['observations'], 1)
        self.assertEqual(len(data['historical_observations']), 3)
        summary = evidence.student_report(data)
        self.assertIn('OTHER', summary)
        for qid in ('OLD', 'LEGACY', 'UNKNOWN'):
            self.assertNotIn(qid, summary)
        self.assertNotIn('下一步建议', evidence.student_report(data, '稳定性'))
        self.record('NEW', chapter='第六章', stage='delayed')
        out = evidence.report(self.home)
        self.assertEqual(out['goals']['稳定性']['method']['opportunities'][0]['stage'], 'interval_unverified')
        self.assertIn('NEW', evidence.student_report(out, '稳定性'))
        d.rounds.restart(self.home, chapter='第七章')
        d.rounds.restart(self.home, return_main=True)
        self.assertEqual(evidence.report(self.home)['observations'], 1)
        d.rounds.restart(self.home)
        self.assertFalse(evidence.report(self.home)['historical_observations'])

    def test_unannotated_wrong_goal_and_empty_are_distinct(self):
        self.assertIn('尚无', evidence.student_report(evidence.report(self.home)))
        self.record('Q01', tagged=False)
        out = evidence.student_report(evidence.report(self.home))
        self.assertIn('已核对 1 份反馈', out)
        self.assertIn('标注', out)
        self.record('Q02', chapter='第六章')
        self.assertIn('指定目标', evidence.student_report(evidence.report(self.home), '别的主题'))
        (self.root / 'practice/Q02.md').write_text('修改稿')
        self.assertIn('待核对', evidence.student_report(evidence.report(self.home)))
        with self.assertRaises(ValueError):
            evidence.observations('Q\n<!-- learning: {"chapter": 1} -->', [dict(id='Q',path='questions/prompts/Q.md')])

    def test_revisit_checkbox_standalone_without_swallowing_general_tasks(self):
        tag = '<!-- review:R01 2026-12-13T02:31:00Z -->'
        body = ('# 断点\n- 下一步：接上次内容。\n- [ ] 下次课前，换一种表示检验能否自行排除正极限。\n'
                '- [ ] 确认何时适用 ' + tag + '\n- [ ] 上传讲义\n> - [ ] 下次课前，引用旧题\n'
                '```\n- [ ] 下次课前，代码示例\n```\n')
        self.t.output('current.md', body)
        cues = d.course_status(self.home)['revisit_items']
        self.assertEqual(len(cues), 2)
        self.assertIn('排除正极限', cues[0])
        self.assertIn('确认何时适用', cues)
        self.t.output('current.md', body.replace('- [ ] 确认', '- [x] 确认'))
        self.assertEqual(len(d.course_status(self.home)['revisit_items']), 1)

    def test_expected_review_missing_or_done_prevents_publish(self):
        cp = self.root / 'current.md'
        previous = cp.read_bytes()
        p = 'questions/prompts/Q1.md'
        self.t.output(p, '给定平面系统，证明稳定或给出反例。')
        run = self.t.begin('feedback', [dict(path='practice/P01.md', kind='feedback', freshness='new')],
                           question_refs=[dict(id='Q1', path=p)], review_ids=['R01'])
        self.t.output('practice/P01.md', 'Q1 列式正确，检查能否证明收敛。')
        draft = '下一步：区分稳定和渐近稳定。\n- [x] 复核导数 <!-- review:R01 2026-12-13T02:31:00Z -->'
        out = d.finish_course(self.root, run['run'], checkpoint_draft=draft)
        self.assertEqual(out['status'], 'incomplete')
        self.assertIn('R01', str(out['errors']))
        self.assertEqual(cp.read_bytes(), previous)
        out = d.finish_course(self.root, run['run'], checkpoint_draft=draft.replace('[x]', '[ ]'))
        self.assertEqual(out['status'], 'verified', out['errors'])
        self.assertIn('复核导数', (self.root / 'index.html').read_text())
        self.assertEqual(out['review_ids_checked'], ['R01'])

    def test_one_command_commits_practice_before_feedback_and_preserves_versions(self):
        def send(task, good=True):
            p = subprocess.run([sys.executable, '-B', str(td.SCRIPTS / 'submit_task.py'),
                                '--course-home', str(self.home), '--root', str(self.root)],
                               input=json.dumps(task), text=True, capture_output=True)
            self.assertEqual(p.returncode == 0, good, p.stderr + p.stdout)
            if good:
                self.assertNotIn('作者私有解析', p.stdout)
                return json.loads(p.stdout)
        practice = dict(id='P01', round_token=d.rounds.token(self.root),
                        checkpoint_sha256=d.files.sha_file(self.root / 'current.md'),
                        checkpoint='下一步：试答新题。\n续学链接：[题目](questions/prompts/P01.md)',
                        source_paths=[self.t.first['path']], prompt='从原点附近出发，轨道会怎样变化？',
                        solution='作者私有解析。沿轨迹的距离平方严格递减，得到渐近稳定。')
        send(dict(practice, solution=r'泄漏 \frac{1}{2}'), False)
        self.assertFalse((self.root / 'questions/prompts/P01.md').exists())
        out = send(practice)
        self.assertEqual(out['checkpoint_sha256'], d.files.sha_file(self.root / 'current.md'))
        send(dict(practice, checkpoint_sha256=out['checkpoint_sha256'], checkpoint='下一步：禁止重新交付。'), False)
        task = dict(id='P01', round_token=practice['round_token'], attempt='01',
                    checkpoint_sha256=out['checkpoint_sha256'], question_sha256=out['question_sha256'],
                    review_ids=['R1'], feedback='P01 正确地计算了导数，尚未独立判断符号。',
                    checkpoint='下一步：检查符号。\n- [ ] 判断导数 <!-- review:R1 2026-01-01T00:00:00Z -->')
        send(dict(task, question_sha256='0'*64), False)
        send(dict(task, round_token='stale'), False)
        self.assertFalse((self.root / 'practice/P01-01.md').exists())
        self.assertEqual(send(task)['review_ids_checked'], ['R1'])
        self.assertEqual(evidence.report(self.home)['unannotated_feedback_files'], 1)
        self.assertIn('判断导数', (self.root / 'index.html').read_text())
        self.assertNotIn('作者私有解析', (self.root / 'index.html').read_text())
