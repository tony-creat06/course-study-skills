"""End-to-end cases for student-facing output."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_course_delivery as td
import test_frontend_behavior as front
from test_teaching_helpers import review, math
from test_interactive_quiz import quiz
from test_course_delivery import delivery, files

ROOT = Path(__file__).resolve().parents[1]


class Presentation(unittest.TestCase):
    def test_all_renderers(self):
        for render in (review.render_fragment, front.notes.fragment, quiz.fragment):
            for source in (r'<code>\frac{a}{b}</code>', r'<p>\boxed{E}</p>', r'<p>\lvert x\rvert</p>',
                           r'<p>E_{n}</p>', r'<p>公式:\nabla</p>', r'<a href="https://example.org" title="\vec{a}">a</a>',
                           '<math><mfrac><mn>1</mn></mfrac></math>', '<math><msup><mi>x</mi></msup></math>',
                           '<math><mtext>1/(x^2+1)</mtext></math>', '<math><mi>x^2</mi></math>',
                           '<math><mfrac><mi>a</mi><mrow/></mfrac></math>'):
                with self.subTest(render=render, source=source), self.assertRaises(ValueError):
                    render(source, ROOT)
            for value in ('动能 E = ½mv²', '价格 $5 到 $10', r'<code>C:\Users\me $PATH \n</code>',
                          '<math><msub><mi>v</mi><mn>0</mn></msub></math>'):
                self.assertTrue(render(value, ROOT))

    def test_student_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            draft = Path(tmp) / 'reply.md'
            for body, ok in [(r'$\frac{1}{2}$', False), (r'\ket{0}', False), (r'\nabla ⋅ E', False),
                             ('用 '+chr(96)+r'\dfrac{a}{b}'+chr(96), False),
                             ('速度 v₀，E = ½mv²。$course-study，价格 $5。', True)]:
                draft.write_text(body)
                proc = subprocess.run([sys.executable, '-B', math.__file__, '--student', str(draft)],
                                      capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0 if ok else 2, proc.stderr)
                self.assertEqual(bool(json.loads(proc.stdout)['files'][0]['issues']), not ok)

    def test_default_cli_rejects_balanced_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'reply.md'
            path.write_text(r'动能为 $\frac{1}{2}mv^2$。')
            cmd = [sys.executable, '-B', math.__file__, str(path)]
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 2)
            self.assertEqual(subprocess.run(cmd + ['--syntax-only'], capture_output=True).returncode, 0)

    def test_indices_files_and_source_residue(self):
        check = files.math_text.student_issues
        for text in ('ΔE = E_n − E_m', r'角动量 \hslash', 'm_inline("x")', '<math><mi>x</mi></math>',
                     '~~~python\nprint(r"\\frac{x}{y}")\n~~~'):
            self.assertTrue(check(text), text)
        for text in ('[第一课](notes/chapters/C_01.html)', 'https://example.org/x_0/a.pdf',
                     '~~~python\nx_0 = 1.0\nprint(x_0)\n~~~'):
            self.assertFalse(check(text), text)
        for render in (review.render_fragment, front.notes.fragment, quiz.fragment):
            html = render('<p>角动量 p_θ 与 F_t</p>', ROOT)
            self.assertIn('<msub><mi>p</mi><mi>θ</mi></msub>', html)
            self.assertNotIn('F_t', html)
            self.assertIn('C_n.pdf', render('<p>C_n.pdf</p>', ROOT))
            with self.assertRaises(ValueError):
                render('<p>E_n^2</p>', ROOT)

    def test_spaced_exponents_and_tex_spacing_in_prose(self):
        for text in (r'速率 v ^ 2', r'时间 t _ 0', r'质量 1.2\,kg', r'长度 3\;m'):
            self.assertTrue(files.math_text.student_issues(text), text)
            for render in (review.render_fragment, front.notes.fragment, quiz.fragment):
                with self.assertRaises(ValueError):
                    render('<p>' + text + '</p>', ROOT)
        for text in ('速率 v²，时间 t₀，质量 1.2 kg', '~~~python\nvalue = x ^ 2\n~~~',
                     r'路径 C:\temp\file_1.pdf', '正文有 _强调_ 和 **重点**。'):
            self.assertFalse(files.math_text.student_issues(text), text)

    def test_html_error_is_located(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'reply.html'
            path.write_text('<html>\n<p>\\hslash</p></html>')
            proc = subprocess.run([sys.executable, '-B', math.__file__, str(path)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(json.loads(proc.stdout)['files'][0]['issues'][0]['line'], 2)

    def test_dated_round_order_archive_and_revisit_grouping(self):
        shared = '## 待回访\n- 虚功\n  - 触发时机：章末\n- [x] 旧难点\n  - 过时细节'
        cp = ('# 当前断点\n## 2026-12-10 复习\n- 下一步：过期\n'
              '## 2026年12月12日 微课\n- 下一步：推导广义力\n'
              '## 归档\n### 2026-12-13 复习\n- 下一步：已归档\n' + shared)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'study-plan.md').write_text(shared)
            self.assertEqual(files._extract_resume_summary(root, checkpoint=cp)['next_step'], '推导广义力')
            result = files.extract_study_cues(root, checkpoint=cp)
            self.assertEqual(result['revisit_items'], ['虚功（章末）'])
            self.assertEqual([x['text'] for x in result['revisit_entries']], result['revisit_items'])

    def test_current_round(self):
        cp = '''# 当前断点
## 2026-12-09 重新讲授 L02
- 当前所在单元：单摆
- 下次最优一步：理解广义力
## 2026-12-08 重新讲授 L01
- 当前所在单元：过去的位置
- 下一步：过去的安排
## 上一轮教学记录
- 下一步：旧课
## 待回访
- 虚功
  - 原卡点 / 现状：旧细节
  - 触发时机：章末
'''
        with tempfile.TemporaryDirectory() as tmp:
            result = files._extract_resume_summary(Path(tmp), checkpoint=cp)
            self.assertEqual(result['where'], '单摆')
            self.assertEqual(result['next_step'], '理解广义力')
            self.assertEqual(len(result['revisit_items']), 1)
            self.assertIn('章末', result['revisit_items'][0])


class Delivery(unittest.TestCase):
    def setUp(self):
        self.t = td.CourseDeliveryTests()
        self.t.setUp()
        self.addCleanup(self.t.doCleanups)
        self.t.setup()
        self.root = self.t.root

    def short(self, body, cp='下一步：计算弹性势能'):
        run = self.t.begin('lesson', [{'kind': 'lesson', 'path': 'lessons/short.md'}], allow_deferred_notes=True)
        self.t.output('lessons/short.md', body)
        self.t.output('current.md', cp)
        return delivery.finish_course(self.root, run['run'])

    def test_bad_markdown(self):
        result = self.short(r'动能是 $\frac{1}{2}mv^2 。')
        self.assertEqual(result['status'], 'incomplete')
        self.assertIn('lessons/short.md', str(result['errors']))

    def test_bad_checkpoint(self):
        self.assertEqual(self.short('学习动能与速度的关系。', r'下一步：计算 \frac{1}{2}mv^2')['status'], 'incomplete')

    def notes(self, content):
        run = self.t.begin('notes', [{'kind': 'notes', 'path': 'notes/chapters/C01.html'}])
        self.t.output('notes/chapters/C01.html', '<html><head>'+content+'</head><body>动能随速度的平方变化。</body></html>')
        return delivery.finish_course(self.root, run['run'])

    def test_notes_update_checks_resume_link_even_without_checkpoint_task(self):
        self.t.output('current.md', '# 当前断点\n- 下一步：接上推导\n- 续学链接：[公式](notes/chapters/C01.html#energy)\n')
        result = self.notes('<title>改过标题</title>')
        self.assertEqual(result['status'], 'incomplete')
        self.assertIn('#energy', str(result['errors']))
        self.assertNotIn('#energy', str(self.notes('<title id="energy">修正</title>')['errors']))

    def test_bad_html(self):
        for source in (r'<p>\nabla</p>', '<math><mfrac><mi>x</mi></mfrac></math>'):
            self.assertEqual(self.notes(source)['status'], 'incomplete')

    def test_deferred_tracks_exact_source(self):
        result = self.short('动能 E = ½mv²。')
        self.assertEqual(result['status'], 'verified_with_pending')
        self.assertIn('待补', (self.root/'delivery.md').read_text())
        self.assertEqual(delivery.course_status(self.root)['deferred_notes'], ['lessons/short.md'])
        self.notes('<title>无关章节</title>')
        self.assertTrue(delivery.course_status(self.root)['deferred_notes'])
        for digest in ['0'*64, files.sha_file(self.root/'lessons/short.md')]:
            values = [{'module':'course-study','path':'lessons/short.md','sha256':digest}]
            versions = ("<meta name='feedback-versions' content='"+json.dumps(values)+"'>")
            self.notes(versions)
            self.assertTrue(delivery.course_status(self.root)['deferred_notes'])
            omitted = [{'source_refs':['lessons/short.md'], 'item_ids':[], 'status':'unresolved'}]
            self.notes(versions + "<meta name='note-coverage' content='"+json.dumps(omitted)+"'>")
            self.assertTrue(delivery.course_status(self.root)['deferred_notes'])
            included = [{'source_refs':['lessons/short.md'], 'item_ids':['kinetic'], 'status':'included'}]
            self.notes(versions + "<meta name='note-coverage' content='"+json.dumps(included)+"'>")
            self.assertEqual(bool(delivery.course_status(self.root)['deferred_notes']), digest=='0'*64)

        chapter = self.root/'notes/chapters/C01.html'
        original = chapter.read_text()
        chapter.write_text('<html><body>内容已替换</body></html>')
        self.assertEqual(delivery.course_status(self.root)['deferred_notes'], ['lessons/short.md'])
        chapter.write_text(original)
        self.assertFalse(delivery.course_status(self.root)['deferred_notes'])
        (self.root/'lessons/short.md').write_text('新增内容')
        self.assertEqual(delivery.course_status(self.root)['deferred_notes'], ['lessons/short.md'])


@unittest.skipUnless(front.NODE, 'requires node')
class Tutor(unittest.TestCase):
    def run_js(self, data, checks):
        page = front.DomTreeBuilder(front.notes.render(data, ROOT))
        js = front.JS_HARNESS.split('const scenario =')[0] + 'runScenario(({document})=>{' + checks + '});'
        proc = subprocess.run([front.NODE, '-e', js, 'student', str(ROOT/'tests/_dom_harness.js')],
                              input=json.dumps(dict(tree=page.root, script=page.scripts[0])),
                              text=True, capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_closed_solution_and_math(self):
        data = front.notes_behavior_fixture()
        data['items'][1]['answer_html']='<ol><li>隐藏答案</li></ol>'
        data['items'][1]['hints'][0]['html']='<ol><li>隐藏提示</li></ol>'
        data['quiz'][0]['prompt_html']='<p>求 <math><mfrac><mn>1</mn><mn>2</mn></mfrac><msup><mi>x</mi><mn>2</mn></msup></math> 的导数。</p>'
        self.run_js(data, '''
        document.querySelector('[data-view-choice="recall"]').click();
        const card = document.querySelectorAll('.recall-task')[1];
        card.querySelector('[data-note-tutor-prompt]').click();
        const prompt = card.querySelector('[data-note-tutor-fallback]').value;
        assert.ok(prompt.includes("分离变量") && !prompt.includes("隐藏"), prompt);
        document.querySelector('[data-view-choice="quiz"]').click();
        const q = document.querySelector('[data-nq-item]');
        q.querySelector('[data-nq-opt="A"] [data-nq-pick]').click();
        q.querySelector('[data-note-tutor-prompt]').click();
        const ask = q.querySelector('[data-note-tutor-fallback]').value;
        assert.ok(ask.includes("½x²") && !ask.includes("12x2"),ask);
        ''')

    def test_quiz_retry_only_missed_and_reset_tutor_draft(self):
        self.run_js(front.notes_behavior_fixture(), '''
        const click = s => document.querySelector(s).click();
        click('[data-view-choice="recall"]');
        const card = document.querySelector(".recall-task");
        card.querySelector("[data-note-tutor-prompt]").click();
        click('[data-view-choice="full"]');
        click('[data-view-choice="recall"]');
        assert.strictEqual(card.querySelector("[data-note-tutor-fallback]").value, "");
        click('[data-view-choice="quiz"]');
        const items = document.querySelectorAll("[data-nq-item]");
        items[0].querySelector('[data-nq-opt="B"] [data-nq-pick]').click();
        items[0].querySelector('[data-note-tutor-prompt]').click();
        click("[data-nq-retry-missed]");
        assert.ok(!items[0].hidden && items[1].hidden);
        assert.ok(items[0].querySelector("[data-note-tutor-fallback]").hidden);
        click("[data-nq-show-all]");
        assert.ok(!items[1].hidden);
        ''')

    def test_notes_scope_hint_retry_and_tutor_context(self):
        data = front.notes_behavior_fixture()
        data['quiz'][0]['hints'] = [{'title':'提示', 'html':'<p>先看指数。</p>'}]
        self.run_js(data, '''
        const click = s => document.querySelector(s).click();
        click('[data-view-choice="quiz"]');
        const [a,b] = document.querySelectorAll('[data-nq-item]');
        const score = () => document.querySelector('[data-nq-score]').textContent;
        const pick = (el,id) => el.querySelector('[data-nq-opt="'+id+'"] [data-nq-pick]').click();
        assert.ok(a.querySelector('.nq-sec').hidden);
        a.querySelector('[data-nq-hint]').click();
        pick(a,"A"); pick(b,"B");
        assert.ok(!a.querySelector('.nq-sec').hidden);
        assert.ok(score().includes('提示后答对 1'), score());
        a.querySelector('[data-note-tutor-prompt]').click();
        const ask = a.querySelector('[data-note-tutor-fallback]').value;
        assert.ok(ask.includes('提示后') && ask.includes('s⁻¹'), ask);
        click('[data-nq-retry-missed]');
        assert.ok(score().includes('0 / 1') && b.querySelector('.nq-sec').hidden, score());
        pick(b,"A");
        assert.ok(score().includes('重做答对 1') && !score().includes('提示后答对 1'), score());
        click('[data-nq-show-all]');
        assert.ok(score().includes('2 / 2') && score().includes('重做答对 1'), score());
        click('[data-nq-reset]'); pick(a,"A");
        assert.ok(score().includes('重做答对 1'),score());
        ''')

    def test_interactive_curve(self):
        data = plot_fixture()
        self.run_js(data, '''
        const plot = document.querySelector(".parameter-plot");
        const slider = plot.querySelector("input");
        const lines = plot.querySelectorAll("[data-curve]");
        assert.strictEqual(slider.hidden, false);
        assert.notStrictEqual(lines[0].getAttribute("points"),lines[1].getAttribute("points"));
        slider.value = "1";
        slider.dispatchEvent("input");
        assert.strictEqual(lines[1].getAttribute("opacity"), "1");
        assert.strictEqual(lines[0].getAttribute("opacity"), "0");
        assert.strictEqual(plot.querySelector("output").textContent, "1 s⁻¹");
        ''')

    def test_matrix_and_indices(self):
        data = front.notes_behavior_fixture()
        data['quiz'][0]['prompt_html'] = (
            '<p>读出 <math><msub><mi>A</mi><mn>0</mn></msub><mo>=</mo>'
            '<mtable><mtr><mtd><mn>2</mn></mtd><mtd><mn>1</mn></mtd></mtr>'
            '<mtr><mtd><mn>0</mn></mtd><mtd><msqrt><mn>2</mn></msqrt></mtd></mtr></mtable></math></p>')
        self.run_js(data, '''
        document.querySelector('[data-view-choice="quiz"]').click();
        const q = document.querySelector('[data-nq-item]');
        q.querySelector('[data-nq-opt="A"] [data-nq-pick]').click();
        q.querySelector('[data-note-tutor-prompt]').click();
        const ask = q.querySelector('[data-note-tutor-fallback]').value;
        assert.ok(ask.includes("A₀=[[2, 1], [0, √(2)]]"), ask);
        ''')


def plot_fixture():
    import math as numbers
    data = front.notes_behavior_fixture()
    x = [i / 40 for i in range(81)]
    data['items'][0]['parameter_plot'] = {
        'caption': '相同初始比例下，衰变常数越大，剩余比例下降越快。',
        'x_label': '时间 t（s）', 'y_label': '剩余比例', 'parameter': '衰变常数 λ',
        'x': x, 'series': [{'label': str(k)+' s⁻¹', 'y': [numbers.exp(-k*t) for t in x]}
                            for k in (0.5, 1, 2)]}
    return data


class Notes(unittest.TestCase):
    def test_coverage_requires_every_claimed_source(self):
        data = front.fixture_v3()
        data['coverage'][0]['source_refs'] = ['lessons/L01.md', 'course.md']
        with self.assertRaisesRegex(ValueError, 'Each covered'):
            front.notes.render(data, ROOT)
        data['items'][1]['source_refs'] = ['lessons/L01.md', 'course.md']
        data['coverage'][0]['item_ids'].append(data['items'][1]['id'])
        self.assertIn('note-coverage', front.notes.render(data, ROOT))

    def test_plot_rejects_bad_series(self):
        for change in ({'x': [2, 1]}, {'series': []}, {'series': [{'label':'1','y':[0,float('nan')]}]*2},
                       {'caption': r'\boxed{t}'}):
            data = plot_fixture()
            data['items'][0]['parameter_plot'].update(change)
            with self.assertRaises(ValueError):
                front.notes.render(data, ROOT)

    def test_symbol_context(self):
        data = front.notes_behavior_fixture()
        first = data['terms'][0]
        first.update(quantity_type='标量', context='指数衰减')
        data['terms'].append(dict(first, id='wavelength', term_zh='波长', term_en='wavelength',
                                  context='波动模型', units_html='<p>m</p>', meaning_html='<p>空间周期</p>'))
        html = front.notes.render(data, ROOT)
        self.assertIn('标量 · 指数衰减 · 本章同符号另指波长', html)
        self.assertIn('波动模型 · 本章同符号另指衰变驱动因子', html)

    def test_audit_css_and_anchor_spacing(self):
        lecture_css = (ROOT / 'skills/study-notes/assets/lecture.css').read_text(encoding='utf-8')
        self.assertIn('.nq-opt-btn:disabled', lecture_css)
        quiz_css = (ROOT / 'skills/practice-builder/assets/quiz.css').read_text(encoding='utf-8')
        self.assertIn('--on-accent-solid', quiz_css)
        self.assertNotIn('.opt-item[data-locked="true"]:hover', quiz_css)
        review_css = (ROOT / 'skills/study-planner/assets/review.css').read_text(encoding='utf-8')
        self.assertIn('.review-empty', review_css.split('@media print')[1])
        html = front.notes.render(front.notes_behavior_fixture(), ROOT)
        parser = front.notes._HtmlAnchorExtractor()
        parser.feed(html)
        self.assertTrue(any(' ' in t['term'] for t in parser.terms), parser.terms)

    def test_math_copy_prescripts_mtext_and_choice_buttons(self):
        if not front.NODE:
            self.skipTest('requires node')
        data = front.notes_behavior_fixture()
        data['quiz'][0]['hints'] = [{'title': '提示 1', 'html': '<p>注意左下标顺序</p>'}]
        data['quiz'][0]['prompt_html'] = (
            '<p><math><mmultiscripts><mi>X</mi><mprescripts/><mn>1</mn><mn>2</mn><mn>3</mn><mn>4</mn></mmultiscripts>'
            '<mtext> for </mtext><mi>x</mi></math></p>'
        )
        page = front.DomTreeBuilder(front.notes.render(data, ROOT))
        js = (
            front.JS_HARNESS.split('const scenario =')[0]
            + 'runScenario(({document})=>{'
            + 'document.querySelector(\'[data-view-choice="quiz"]\').click();'
            + 'const q = document.querySelector("[data-nq-item]");'
            + 'q.querySelector(\'[data-nq-opt="A"] [data-nq-pick]\').click();'
            + 'assert.strictEqual(q.querySelector("[data-nq-hint]").disabled, true);'
            + 'q.querySelector("[data-note-tutor-prompt]").click();'
            + 'const ask = q.querySelector("[data-note-tutor-fallback]").value;'
            + 'assert.ok(ask.includes("₁²₃⁴X for x"), ask);'
            + '});'
        )
        proc = subprocess.run([front.NODE, '-e', js, 'student', str(ROOT / 'tests/_dom_harness.js')],
                              input=json.dumps(dict(tree=page.root, script=page.scripts[0])),
                              text=True, capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
