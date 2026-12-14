"""Synthetic lessons only. Test what reaches the learner and what gets saved."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

if __package__:
    from . import test_course_delivery as td
else:
    import test_course_delivery as td

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/study-notes/scripts'))
sys.path.insert(0, str(ROOT / 'skills/study-planner/scripts'))
import archive_lesson as archive
import lesson_math
import math_text
import submit_task

delivery = td.delivery


class Typesetting(unittest.TestCase):
    def test_equations_leave_plain_fields_strict(self):
        for value in (r'$x_i$', r'$$\frac{\partial L}{\partial\dot q_j}$$',
                      '$$\n' + r'\begin{aligned}y&=x\\x&=2\end{aligned}' + '\n$$',
                      r'$$\begin{pmatrix}2&1\\1&2\end{pmatrix}$$',
                      r'$$\begin{cases}0 & x<0\\ x^2 & x\ge 0\end{cases}$$',
                      r'$\dot{\mathbf r} \cdot \mathbf e_r$'):
            self.assertFalse(math_text.markdown_math_issues(value), value)
            for path in ('lessons/L.md', 'practice/A.md', 'questions/prompts/P.md',
                         'questions/solutions/P.md', 'exam/brief.md', 'side-notes/01.md'):
                self.assertIsNone(delivery._check_student_text(path, value), path)
            for path in ('current.md', 'study-plan.md', 'index.md', 'course.md'):
                self.assertTrue(delivery._check_student_text(path, '下一步 ' + value), path)

    def test_boundaries(self):
        for body in (r'$x^2', r'$x}}$', r'$$x$', r'$frac{x}{y}$', r'\frac{a}{b}', '`$x$`',
                     r'$$\begin{aligned}x&=2\end{matrix}$$', '$x\nx$', '$ x $', '$$$$',
                     '```tex\n$$x$$\n```', '$m_inline(x)$', 'm_block(x)', '<math><mi>x</mi></math>',
                     r'$x$ and \theta', r'$\alpha$ $\sqrt{x$'):
            issues = math_text.markdown_math_issues('first\n' + body)
            self.assertTrue(issues, body)
            self.assertGreaterEqual(issues[0]['line'], 2)
        for body in (r'价格 $5 到 $10，另有 \$5。$course-study 与 $x$。', r'C:\Users\me\a_1.pdf',
                     r'$PATH 和 $x$', r'$AB$ 和 $PATH', '$PATH $x$', r'$AB + 2$',
                     '~~~python\nx_0 = 1\nprint(x_0)\n~~~', '用 $x$。\n<!-- $unfinished -->',
                     r'$$\{x\mid x>0\}$$'):
            self.assertFalse(math_text.markdown_math_issues(body), body)
        self.assertFalse(math_text.markdown_math_issues(r'\[x^2\]', chat=True))
        self.assertTrue(math_text.markdown_math_issues(r'\[x^2\]'))

    def test_chat_spaces_and_quoted_display(self):
        self.assertEqual(archive.as_markdown(r'这里 \( x^2 \) 是平方。'), '这里 $x^2$ 是平方。')
        for text in ('$ x $', r'\(   \)', '\\(x\ny\\)'):
            with self.assertRaises(ValueError):
                archive.as_markdown(text)
        for start, end in [('$$', '$$'), (r'\[', r'\]')]:
            text = f'> 推导\n> {start}\n> x=1\n> {end}'
            with self.assertRaisesRegex(ValueError, 'line 2.*quote'):
                archive.as_markdown(text)
        with self.assertRaisesRegex(ValueError, 'line 2.*quote'):
            lesson_math.convert('推导\n  >> $$\n  >> x=1\n  >> $$')
        for text in ('> $a>b$', '> $$a>b$$', '$$\nx\n> y\n$$'):
            self.assertEqual(archive.as_markdown(text), text)

    def test_only_decorative_enclosure_is_flattened(self):
        node = lesson_math.ET.fromstring(
            '<math display="block"><semantics><menclose notation="updiagonalstrike"><mi>x</mi>'
            '</menclose><annotation>x</annotation></semantics></math>')
        with self.assertRaisesRegex(ValueError, 'menclose'):
            lesson_math.native_fragment(node)

    def test_without_converter(self):
        with patch.object(lesson_math.shutil, 'which', return_value=None):
            self.assertEqual(lesson_math.convert('没有公式。'), [])
            with self.assertRaisesRegex(ValueError, 'manually'):
                lesson_math.convert('$a$')

    @unittest.skipUnless(shutil.which('pandoc'), 'optional local Pandoc')
    def test_native_round_trip(self):
        source = '系数 $a$。价格 $5。\n\n' + r'$$\begin{pmatrix}1&2\\3&4\end{pmatrix}$$'
        source += '\n\n' + r'$$\frac{\partial L}{\partial\dot q}$$'
        source += '\n\n' + r'$$\tfrac12m\dot x^2$$'
        source += '\n\n' + r'$$\boxed{m\ddot x=F_x}$$' + '\n\n' + r'$$x>1$$'
        parts = lesson_math.convert(source)
        self.assertEqual([p['line'] for p in parts], [1, 3, 5, 7, 9, 11])
        self.assertIn('<mtable>', parts[1]['mathml'])
        self.assertIn('<mfrac>', parts[2]['mathml'])
        self.assertIn('<mfrac>', parts[3]['mathml'])
        self.assertNotIn('<mstyle', parts[3]['mathml'])
        self.assertNotIn('menclose', parts[4]['mathml'])
        self.assertIn('<mover>', parts[4]['mathml'])
        self.assertIn('<msub>', parts[4]['mathml'])
        self.assertIn('<mo>&gt;</mo>', parts[5]['mathml'])
        for part in parts:
            self.assertNotIn('annotation', part['mathml'])
            self.assertNotIn('\\', part['mathml'])
            self.assertTrue(lesson_math.notes.fragment(part['mathml'], ROOT))


class LessonRecords(unittest.TestCase):
    def setUp(self):
        t = self.t = td.CourseDeliveryTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.setup()
        self.root = t.root

    def begin(self, name):
        return self.t.begin('lesson', [dict(kind='lesson', path=name, freshness='new')],
                            material_ids=[self.t.first['id']])['run']

    def test_rapid_review_and_explicit_pace(self):
        for pace, expected in [('按当前要求', '快速复习'), ('零基础细步', '零基础细步')]:
            result = delivery.rounds.restart(self.t.home, mode='快速复习', pace=pace)
            state = delivery.course_status(Path(result['root']))
            self.assertEqual(state['round']['mode'], '快速复习')
            self.assertEqual(state['round']['pace'], expected)
        info = dict(mode='系统精讲', pace='标准大学步幅')
        active = delivery.files.effective_round(info, '## 当前生效讲法约束\n- 本轮讲法：快速复习\n')
        self.assertEqual(active, dict(mode='快速复习', pace='快速复习'))
        self.assertEqual(info['mode'], '系统精讲')

    def test_leaving_quick_review_clears_only_its_default_pace(self):
        result = delivery.rounds.restart(self.t.home, mode='快速复习')
        root = Path(result['root'])
        checkpoint = root / 'current.md'
        old = checkpoint.read_text(encoding='utf-8')
        changed = old.replace('本轮讲法：快速复习', '本轮讲法：系统精讲')
        self.assertNotEqual(old, changed)
        checkpoint.write_text(changed, encoding='utf-8')
        current = delivery.course_status(root)['round']
        self.assertEqual((current['mode'], current['pace']), ('系统精讲', '按当前要求'))

        for prior, line, expected in [
                ('考前速览', '当前模式：系统精讲', '按当前要求'),
                ('快速复习', '本轮讲法：连续授课，快速复习', '快速复习'),
                ('快速复习', '本轮讲法：系统精讲\n- 当前步幅：零基础细步', '零基础细步'),
                ('标准大学步幅', '本轮讲法：系统精讲', '标准大学步幅'),
                ('快速复习', '保留当前讲法', '快速复习')]:
            info = dict(mode='快速复习', pace=prior)
            active = delivery.files.effective_round(info, '## 当前生效讲法约束\n- ' + line)
            self.assertEqual(active['pace'], expected, line)
            self.assertEqual(info['pace'], prior)

    def test_legacy_paces_and_named_fields(self):
        info = dict(mode='系统精讲', pace='大学常速')
        for line, mode, pace in [
                ('当前步幅：初学', '系统精讲', '零基础细步'),
                ('本轮讲法：连续授课，快速复习', '连续授课', '快速复习'),
                ('本轮讲法：快速复习，零基础细步', '快速复习', '零基础细步'),
                ('本轮讲法：考前冲刺，考前速览', '考前冲刺', '快速复习'),
                ('本轮讲法：快速复习，考前速览', '快速复习', '快速复习'),
                ('当前步幅：考前速览', '系统精讲', '快速复习'),
                ('本轮讲法：考前速览', '系统精讲', '快速复习'),
                ('当前模式：连续授课，当前步幅：快速复习', '连续授课', '快速复习'),
                ('本轮讲法：系统精讲，大学常速\n~~~\n- 本轮讲法：考前冲刺\n~~~', '系统精讲', '标准大学步幅')]:
            text = '## 当前生效讲法约束\n- ' + line
            self.assertEqual(delivery.files.effective_round(info, text), dict(mode=mode, pace=pace), line)
            self.assertNotIn('考前速览', str(delivery._extract_teaching_constraints(text)))
        self.assertEqual(info['pace'], '大学常速')
        result = delivery.rounds.restart(self.t.home, mode='连续授课', pace='考前速览')
        self.assertEqual(delivery.course_status(Path(result['root']))['round']['pace'], '快速复习')

    def test_declared_notes_and_old_plan_still_required(self):
        self.assertEqual(delivery.required_outputs('lesson', None), {'lesson', 'notes'})
        spec = [dict(kind='lesson', path='lessons/L01.md', freshness='new')]
        with self.assertRaisesRegex(ValueError, 'notes'):
            self.t.begin('lesson', spec, allow_deferred_notes=False)
        run = self.t.begin('lesson', spec + self.t.notes_expectation(), material_ids=[self.t.first['id']])['run']
        archive.archive(self.root, run, '课堂正文中解释了向量的长度。')
        self.t.output('current.md', '下一步：比较两支向量的夹角')
        result = delivery.finish_course(self.root, run)
        self.assertEqual(result['status'], 'incomplete')
        self.assertIn('notes/chapters/C01.html', str(result['errors']))

    def test_final_reply_selection_and_archive(self):
        def event(kind, **fields):
            return json.dumps(dict(type='event_msg', payload=dict(type=kind, **fields)))
        reply = '比较两个输入。\n\n' + r'\[\frac{1}{2}x^2\]' + '\n\n原式中哪一项变了？'
        rows = [json.dumps(dict(type='session_meta', payload=dict(id='abc'))),
                event('task_started', turn_id='x'), event('user_message', message='Private question'),
                event('agent_message', phase='commentary', message='Not a lesson'),
                event('agent_message', phase='final_answer', message=reply),
                event('task_complete', turn_id='x', last_agent_message=reply),
                event('task_started', turn_id='y'), event('agent_message', phase='final_answer', message='Other')]
        self.assertEqual(archive.selected_reply(rows, 'abc', 'x'), reply)
        for events, session, turn in [(rows, 'wrong', 'x'), (rows, 'abc', 'y'),
                                      (rows[:5], 'abc', 'x'), (rows[:5]+rows[4:], 'abc', 'x')]:
            with self.assertRaises(ValueError):
                archive.selected_reply(events, session, turn)
        name = 'lessons/L01-01.md'
        run = self.begin(name)
        with self.assertRaises(ValueError):
            archive.archive(self.root, run, reply, check=True)
        self.assertFalse((self.root / name).exists())
        self.assertTrue(archive.archive(self.root, run, reply)['created'])
        self.assertEqual((self.root / name).read_text(), reply.replace(r'\[', '$$').replace(r'\]', '$$'))
        self.assertFalse(archive.archive(self.root, run, reply)['created'])
        changed = reply.replace('原式', '另一式')
        with self.assertRaisesRegex(ValueError, 'paragraph 3'):
            archive.archive(self.root, run, changed)
        self.assertTrue(archive.archive(self.root, run, reply, check=True)['content_matches'])
        with self.assertRaises(ValueError):
            archive.archive(self.root, run, '正文 $x')

    def test_multiple_lessons_and_one_chapter(self):
        sources = []
        for i in (1, 2, 3):
            name = f'lessons/L0{i}.md'
            run = self.begin(name)
            result = archive.archive(self.root, run, f'课节 {i} 给出向量 $v_{i}$ 的求法。')
            self.t.output('current.md', f'下一步：从第 {i} 课的向量继续')
            receipt = delivery.finish_course(self.root, run)
            self.assertEqual(receipt['status'], 'verified_with_pending', receipt.get('errors'))
            sources.append(dict(module='course-study', path=name, sha256=result['sha256']))
        refs = [x['path'] for x in sources[:2]]
        coverage = [dict(source_refs=refs, status='merged', item_ids=['vectors'])]
        chapter = 'notes/chapters/C01.html'
        run = self.t.begin('notes', [dict(kind='notes', path=chapter)])
        self.t.output(chapter, "<html><head><meta name='feedback-versions' content='" +
                      json.dumps(sources[:2]) + "'><meta name='note-coverage' content='" +
                      json.dumps(coverage) + "'></head><body><p id='vectors'>两节课的向量求法。</p></body></html>")
        delivery.finish_course(self.root, run['run'])
        self.assertEqual(delivery.course_status(self.root)['deferred_notes'], [sources[2]['path']])
        self.t.output(refs[1], '更正了第二课。')
        self.assertEqual(delivery.course_status(self.root)['deferred_notes'], [refs[1], sources[2]['path']])

    def test_fast_submit_and_cli(self):
        draft = self.t.home / 'draft.md'
        draft.write_text(r'写出 $\partial_x L$。')
        cmd = [sys.executable, '-B', str(ROOT/'skills/course-study/scripts/check_math.py'), '--chat-math']
        self.assertEqual(subprocess.run(cmd+[str(draft)], capture_output=True).returncode, 0)
        draft.write_text(r'写出 \partial_x L。')
        self.assertEqual(subprocess.run(cmd+[str(draft)], capture_output=True).returncode, 2)
        task = dict(id='Q7', checkpoint_sha256=td.files.sha_file(self.root/'current.md'),
                    checkpoint='下一步：自己求导', round_token=delivery.rounds.token(self.root),
                    source_paths=[self.t.first['path']], prompt=r'求 $x^2$ 的导数。', solution=r'导数为 $2x$。')
        receipt = submit_task.submit(self.t.home, self.root, task)
        self.assertNotEqual(receipt['status'], 'incomplete', receipt.get('errors'))


if __name__ == '__main__':
    unittest.main()
