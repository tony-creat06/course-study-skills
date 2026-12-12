"""Synthetic regressions for interactive exam-prep quizzes, flashcards, and delivery integration."""
import base64
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
sys.path.insert(0, str(ROOT / 'skills/study-planner/scripts'))
from test_study_notes_v2 import Page

QUIZ_SCRIPT = ROOT / 'skills/practice-builder/scripts/render_quiz.py'
DELIVERY_SCRIPT = ROOT / 'skills/study-planner/scripts/course_delivery.py'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


quiz = load('render_quiz', QUIZ_SCRIPT)
delivery = load('course_delivery_quiz', ROOT / 'skills/study-planner/scripts/course_delivery.py')
files = load('course_files_quiz', ROOT / 'skills/study-planner/scripts/course_files.py')

PNG_1X1 = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=')


def quiz_fixture():
    return {
        'schema_version': 1,
        'course': 'PHAS0042',
        'unit': 'Unit 1 · Decay & Operators',
        'scope': '覆盖 Lecture 1–2 与 2024 真题 Q1。',
        'mode_default': 'practice',
        'time_limit_minutes': 15,
        'note_href': '../notes/chapters/C01.html',
        'intro_html': '<p>独立尝试后再核对解析；展开提示会单独记为使用提示。</p>',
        'questions': [
            {
                'id': 'q-decay-const',
                'type': 'single_choice',
                'topic': '指数衰减',
                'ability': '辨别参数定义与单位',
                'difficulty': 'standard',
                'origin': 'past-paper',
                'source': '2024 真题 Q1(a)',
                'note_anchor': 'sec-decay-constant',
                'prompt_html': '<p>对于未衰变粒子数 <math><mi>N</mi><mo>(</mo><mi>t</mi><mo>)</mo></math>，衰变常数 <math><mi>λ</mi></math> 的正确物理意义与单位是？</p>',
                'options': [
                    {
                        'id': 'A',
                        'html': '<p>尚未衰变粒子在单位时间内的衰变概率，单位 <math><msup><mi mathvariant="normal">s</mi><mrow><mo>−</mo><mn>1</mn></mrow></msup></math>。</p>',
                        'correct': True,
                        'rationale_html': '<p>符合定义，且满足 <math><mi>λ</mi><mi>t</mi></math> 无量纲。</p>',
                    },
                    {
                        'id': 'B',
                        'html': '<p>粒子平均数量减半所需的时间，单位 <math><mi mathvariant="normal">s</mi></math>。</p>',
                        'correct': False,
                        'misconception': '混淆衰变常数与半衰期',
                        'rationale_html': '<p>这是半衰期 <math><msub><mi>t</mi><mrow><mn>1</mn><mo>/</mo><mn>2</mn></mrow></msub></math> 的定义，而非 <math><mi>λ</mi></math>。</p>',
                    },
                ],
                'hints': [
                    {'level': 'L1', 'title': '检查量纲', 'html': '<p>指数函数 <math><msup><mi>e</mi><mrow><mo>−</mo><mi>λ</mi><mi>t</mi></mrow></msup></math> 的幂次必须无量纲。</p>'},
                ],
                'explanation_html': '<p>由 <math display="block"><mfrac><mrow><mi>d</mi><mi>N</mi></mrow><mrow><mi>d</mi><mi>t</mi></mrow></mfrac><mo>=</mo><mo>−</mo><mi>λ</mi><mi>N</mi></math> 可直接读出量纲。</p>',
                'citation_excerpt_html': '<p>Lecture 1 Slide 4: decay constant = probability per unit time per undecayed nucleus.</p>',
            },
            {
                'id': 'q-conditions',
                'type': 'multi_select',
                'topic': '模型条件',
                'difficulty': 'exam',
                'origin': 'variant',
                'source': '基于老师习题 T1 改编',
                'prompt_html': '<p>下列哪些条件是推导 <math><mi>N</mi><mo>(</mo><mi>t</mi><mo>)</mo><mo>=</mo><msub><mi>N</mi><mn>0</mn></msub><msup><mi>e</mi><mrow><mo>−</mo><mi>λ</mi><mi>t</mi></mrow></msup></math> 所需的？</p>',
                'options': [
                    {'id': 'A', 'html': '<p>衰变常数 <math><mi>λ</mi></math> 不随时间变化。</p>', 'correct': True, 'rationale_html': '<p>常数才能直接提出积分外。</p>'},
                    {'id': 'B', 'html': '<p>各粒子衰变事件相互独立。</p>', 'correct': True, 'rationale_html': '<p>保证平均变化率正比于当前剩余数。</p>'},
                    {'id': 'C', 'html': '<p>仅适用于离散少数 2–3 个粒子。</p>', 'correct': False, 'misconception': '误把统计平均规律套用到极少粒子', 'rationale_html': '<p>连续平均模型在大样本期望意义下成立。</p>'},
                ],
                'explanation_html': '<p>两个前提均缺一不可。</p>',
            },
            {
                'id': 'q-derive',
                'type': 'short_answer',
                'topic': '指数衰减',
                'origin': 'teacher-exercise',
                'source': 'Tutorial 1 Q2',
                'prompt_html': '<p>从微分方程出发写出分离变量并代入初值 <math><mi>N</mi><mo>(</mo><mn>0</mn><mo>)</mo><mo>=</mo><msub><mi>N</mi><mn>0</mn></msub></math> 的核心步骤。</p>',
                'key_points': ['<p>写出 <math><mfrac><mrow><mi>d</mi><mi>N</mi></mrow><mi>N</mi></mfrac><mo>=</mo><mo>−</mo><mi>λ</mi><mspace width="0.16em"/><mi>d</mi><mi>t</mi></math></p>', '<p>由 <math><mi>N</mi><mo>(</mo><mn>0</mn><mo>)</mo><mo>=</mo><msub><mi>N</mi><mn>0</mn></msub></math> 确定积分下限或常数</p>'],
                'model_answer_html': '<p>分离变量后从 <math><mn>0</mn></math> 到 <math><mi>t</mi></math> 定积分并取指数即可。</p>',
                'explanation_html': '<p>定积分边界能同时编码初始条件，避免漏掉积分常数。</p>',
            },
        ],
        'flashcards': [
            {
                'id': 'fc-1',
                'topic': '半衰期',
                'source': 'Lecture 1 Slide 6',
                'note_anchor': 'sec-half-life',
                'front_html': '<p>半衰期与衰变常数的关系是什么？</p>',
                'hint_html': '<p>令 <math><mi>N</mi><mo>=</mo><msub><mi>N</mi><mn>0</mn></msub><mo>/</mo><mn>2</mn></math>。</p>',
                'back_html': '<p><math><msub><mi>t</mi><mrow><mn>1</mn><mo>/</mo><mn>2</mn></mrow></msub><mo>=</mo><mfrac><mrow><mi>ln</mi><mn>2</mn></mrow><mi>λ</mi></mfrac></math></p>',
            }
        ],
    }


class InteractiveQuizTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.base = Path(self.folder.name).resolve()

    def test_valid_render_deterministic_csp_and_offline_isolation(self):
        data = quiz_fixture()
        img = self.base / 'diagram.png'
        img.write_bytes(PNG_1X1)
        data['questions'][0]['prompt_html'] += '<figure><img src="diagram.png" alt="Decay diagram"/><figcaption>Synthetic curve</figcaption></figure>'
        html = quiz.render(data, self.base)
        self.assertEqual(html, quiz.render(data, self.base))
        self.assertIn('data:image/png;base64,', html)
        self.assertIn("script-src &#x27;sha256-", html)
        self.assertIn('href="../notes/chapters/C01.html#sec-decay-constant"', html)
        self.assertIn('data-misconception="混淆衰变常数与半衰期"', html)
        self.assertIn('复制反馈摘要给 AI 规划器', html)
        parsed = Page(html)
        self.assertEqual(parsed.externals, [])

    def test_validation_rejects_bad_math_markup_and_schema(self):
        mutations = {
            'bad schema': lambda d: d.update(schema_version=2),
            'unknown root field': lambda d: d.update(mastery='high'),
            'empty content': lambda d: (d.update(questions=[]), d.update(flashcards=[])),
            'raw tex prompt': lambda d: d['questions'][0].update(prompt_html=r'<p>\frac{1}{2}</p>'),
            'raw tex code': lambda d: d['questions'][0].update(explanation_html=r'<code>\lambda</code>'),
            'script injection': lambda d: d['questions'][0].update(prompt_html='<script>alert(1)</script>'),
            'remote img': lambda d: d['questions'][0].update(prompt_html='<img src="https://example.com/a.png" alt="bad"/>'),
            'two correct in single': lambda d: d['questions'][0]['options'][1].update(correct=True),
            'zero correct in multi': lambda d: [o.update(correct=False) for o in d['questions'][1]['options']],
            'unsafe note_href': lambda d: d.update(note_href='../../secret.html'),
            'http note_href': lambda d: d.update(note_href='https://example.com/note.html'),
            'bad origin': lambda d: d['questions'][0].update(origin='random'),
            'duplicate qid': lambda d: d['questions'].append(copy.deepcopy(d['questions'][0])),
            'duplicate oid': lambda d: d['questions'][0]['options'].append(copy.deepcopy(d['questions'][0]['options'][0])),
            'choice with model_answer': lambda d: d['questions'][0].update(model_answer_html='<p>x</p>'),
            'short with options': lambda d: d['questions'][2].update(options=[]),
        }
        for label, mutate in mutations.items():
            with self.subTest(label=label):
                data = quiz_fixture()
                mutate(data)
                with self.assertRaises(ValueError):
                    quiz.render(data, self.base)

    def test_preview_preservation_and_protected_publication_under_questions_role(self):
        draft = self.base / 'draft.json'
        draft.write_text(json.dumps(quiz_fixture(), ensure_ascii=False), encoding='utf-8')
        existing = self.base / 'existing.html'
        existing.write_text('Keep user file untouched', encoding='utf-8')
        rej = subprocess.run([sys.executable, '-B', str(QUIZ_SCRIPT), '--input', str(draft), '--output', str(existing)],
                             text=True, capture_output=True)
        self.assertEqual(rej.returncode, 2)
        self.assertEqual(existing.read_text(encoding='utf-8'), 'Keep user file untouched')

        preview = self.base / 'preview.html'
        ok = subprocess.run([sys.executable, '-B', str(QUIZ_SCRIPT), '--input', str(draft), '--output', str(preview)],
                            text=True, capture_output=True)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertTrue(preview.read_text(encoding='utf-8').startswith('<!doctype html>'))

        # Protected course publication under questions role + stale version rejection
        home = self.base / 'CourseHome'
        materials = home / '资料'
        materials.mkdir(parents=True)
        raw = self.base / 'lec1.md'
        raw.write_text('Lecture 1 content.', encoding='utf-8')
        root = home / '学习产出'
        run = delivery.begin_course(home, activity='setup', request={'sources': [str(raw)]})
        reg_sha = quiz.records.read_record(root, 'materials.json')['sha256']
        files.import_material(root, {
            'path': str(raw), 'sha256': files.sha_file(raw), 'category': 'lectures',
            'chapters': [{'chapter': 'C01', 'locator': 'all'}], 'inspection': 'Read',
        }, reg_sha)
        for name in delivery.SETUP_FILES:
            quiz.records.write_record(root, name, 'main', 'absent', f'# {name}')
        self.assertEqual(delivery.finish_course(root, run['run'])['status'], 'verified')

        quiz_run = delivery.begin_course(home, activity='quiz', request={
            'expected': [{'path': 'quizzes/Q01.html', 'kind': 'quiz', 'freshness': 'new'}]
        })
        pub = subprocess.run([
            sys.executable, '-B', str(QUIZ_SCRIPT),
            '--input', str(draft), '--root', str(root), '--path', 'quizzes/Q01.html', '--expected', 'absent'
        ], text=True, capture_output=True)
        self.assertEqual(pub.returncode, 0, pub.stderr)
        receipt = json.loads(pub.stdout)
        self.assertEqual(receipt['questions'], 3)
        self.assertEqual(receipt['flashcards'], 1)
        self.assertRegex(receipt['content_version'], r'^[0-9a-f]{12}$')

        # Stale expected SHA is rejected without touching published quiz
        stale = subprocess.run([
            sys.executable, '-B', str(QUIZ_SCRIPT),
            '--input', str(draft), '--root', str(root), '--path', 'quizzes/Q01.html', '--expected', 'absent'
        ], text=True, capture_output=True)
        self.assertEqual(stale.returncode, 2)

        # Broken note_href target (notes/chapters/C01.html not yet generated) is caught by finish
        missing_link = delivery.finish_course(root, quiz_run['run'])
        self.assertEqual(missing_link['status'], 'incomplete')
        self.assertTrue(any('Broken local link' in e and 'notes/chapters/C01.html' in e
                            for e in missing_link['errors']), missing_link['errors'])

        # Existing chapter note without the referenced section anchors is also caught by finish
        quiz.records.write_record(root, 'notes/chapters/C01.html', 'notes', 'absent',
                                  '<html><body><main>Chapter 1 notes without section anchors.</main></body></html>')
        missing_anchor = delivery.finish_course(root, quiz_run['run'])
        self.assertEqual(missing_anchor['status'], 'incomplete')
        self.assertTrue(any('Broken local anchor' in e and '#sec-decay-constant' in e
                            for e in missing_anchor['errors']), missing_anchor['errors'])

        # Once the linked chapter note defines the referenced section anchors, delivery finish succeeds
        quiz.records.write_record(root, 'notes/chapters/C01.html', 'notes',
                                  quiz.records.read_record(root, 'notes/chapters/C01.html')['sha256'],
                                  '<html><body><main><section id="sec-decay-constant">Decay</section><section id="sec-half-life">Half-life</section></main></body></html>')
        fin = delivery.finish_course(root, quiz_run['run'])
        self.assertEqual(fin['status'], 'verified', fin)
        index_html = (root / 'index.html').read_text(encoding='utf-8')
        self.assertIn('quizzes/Q01.html', index_html)
        self.assertIn('备考交互测验与闪卡', index_html)

    def test_content_version_changes_on_question_revision_and_isolates_storage_key(self):
        v1_data = quiz_fixture()
        v2_data = copy.deepcopy(v1_data)
        v2_data['questions'][0]['prompt_html'] = '<p>修订后的题干：以下哪项描述正确？</p>'
        v2_data['questions'][0]['options'][0]['correct'] = False
        v2_data['questions'][0]['options'][1]['correct'] = True

        html_v1_a, ver_v1_a = quiz.render_with_meta(v1_data, self.base)
        html_v1_b, ver_v1_b = quiz.render_with_meta(v1_data, self.base)
        html_v2, ver_v2 = quiz.render_with_meta(v2_data, self.base)

        self.assertEqual(ver_v1_a, ver_v1_b)
        self.assertEqual(html_v1_a, html_v1_b)
        self.assertNotEqual(ver_v1_a, ver_v2)
        self.assertIn(f'data-quiz-version="{ver_v1_a}"', html_v1_a)
        self.assertIn(f'data-quiz-version="{ver_v2}"', html_v2)
        self.assertIn(f':{ver_v1_a}"', html_v1_a)
        self.assertIn(f':{ver_v2}"', html_v2)

    def test_worksheet_print_css_hides_ability_spoilers_and_placeholders_with_lined_writing_space(self):
        html_out = quiz.render(quiz_fixture(), self.base)
        self.assertIn('body[data-print-mode="worksheet"] .q-ability', html_out)
        self.assertIn('body[data-exam-active="true"] .q-ability', html_out)
        self.assertIn('body[data-exam-active="true"] .q-explain', html_out)
        blank = 'body:is([data-print-mode="worksheet"], [data-exam-active="true"])'
        self.assertIn(blank + ' [data-sa-input] {\n    display: none !important;', html_out)
        self.assertIn(blank + ' .sa-box::before', html_out)
        self.assertIn('min-block-size: 13rem;', html_out)
        self.assertIn('repeating-linear-gradient', html_out)

    def test_per_question_and_flashcard_note_href_override_and_print_version_stamp(self):
        data = copy.deepcopy(quiz_fixture())
        data['mode_default'] = 'exam'
        data['questions'][2]['note_href'] = '../notes/chapters/C02.html'
        data['questions'][2]['note_anchor'] = 'sec-c2-derive'
        data['flashcards'].append({
            'id': 'fc-c2',
            'topic': '第二章边界',
            'source': 'Lecture 2 · Slide 9',
            'note_href': '../notes/chapters/C02.html',
            'note_anchor': 'sec-c2-boundary',
            'front_html': '<p>写出第二章的边界条件。</p>',
            'back_html': '<p>在边界处连续且一阶导数连续。</p>',
        })
        html_out, version = quiz.render_with_meta(data, self.base)
        self.assertIn('data-exam-active="true"', html_out)
        self.assertIn('href="../notes/chapters/C01.html#sec-decay-constant"', html_out)
        self.assertIn('href="../notes/chapters/C02.html#sec-c2-derive"', html_out)
        self.assertIn('href="../notes/chapters/C02.html#sec-c2-boundary"', html_out)
        self.assertIn(f'quiz_version={version}', html_out)
        self.assertIn('class="print-version-stamp"', html_out)
        self.assertIn('data-paper-code="Q01"', html_out)
        self.assertIn('data-paper-code="Q03"', html_out)
        self.assertIn('class="q-code-tag" data-q-paper-code>[Q01]</span>', html_out)
        self.assertIn('class="q-id-tag" data-q-id-tag hidden>[q-decay-const]</span>', html_out)
        self.assertIn('class="q-id-tag" data-q-id-tag hidden>[q-derive]</span>', html_out)
        self.assertIn('body[data-print-mode="worksheet"] .q-id-tag', html_out)
        self.assertIn('body[data-exam-active="true"] .q-id-tag', html_out)

        bad_data = copy.deepcopy(data)
        bad_data['questions'][2]['note_href'] = 'https://evil.example/C02.html'
        with self.assertRaisesRegex(ValueError, 'relative'):
            quiz.render(bad_data, self.base)

    def test_minimal_short_answer_requires_explanation_html_and_renders(self):
        minimal_sa = {
            'schema_version': 1,
            'course': 'PHAS0042',
            'unit': 'Unit 2 · Short Answer Check',
            'scope': 'Minimal short_answer fixture',
            'questions': [
                {
                    'id': 'SA-01',
                    'type': 'short_answer',
                    'topic': '边界条件',
                    'difficulty': 'exam',
                    'origin': 'variant',
                    'source': 'Lecture 2 Example',
                    'prompt_html': '<p>写出该结论成立的两个前提。</p>',
                    'model_answer_html': '<p>前提一与前提二。</p>',
                    'key_points': ['写明前提一', '写明前提二'],
                    'explanation_html': '<p>缺少任一前提都会导致结论失效。</p>',
                }
            ],
        }
        rendered = quiz.render(minimal_sa, self.base)
        self.assertIn('data-qid="SA-01"', rendered)
        self.assertIn('缺少任一前提都会导致结论失效', rendered)

        missing_exp = copy.deepcopy(minimal_sa)
        del missing_exp['questions'][0]['explanation_html']
        with self.assertRaisesRegex(ValueError, 'explanation_html'):
            quiz.render(missing_exp, self.base)


    def test_printed_codes_do_not_collide_with_other_question_ids(self):
        data = quiz_fixture()
        data['questions'][0]['id'] = 'Q02'
        with tempfile.TemporaryDirectory() as folder:
            html, version = quiz.render_with_meta(data, Path(folder))
        self.assertIn('data-qid="Q02" data-paper-code="PQ01"', html)
        self.assertNotIn('data-paper-code="Q02"', html)
        self.assertNotEqual(version, quiz.content_version(quiz.validate_and_prepare(data, Path(folder))))

    def test_multihop_note_href_chinese_paths_code_escapes_option_links_and_dark_print_css(self):
        data = copy.deepcopy(quiz_fixture())
        data['note_href'] = '../../notes/chapters/第一章.html'
        data['questions'][0]['note_href'] = '../notes/chapters/ch1.2.html'
        data['questions'][0]['prompt_html'] = (
            r'<p>读取 <code>\n</code> 与环境变量 <code>$PATH</code>，对应 <math><mi>λ</mi></math>。</p>'
        )
        html_out = quiz.render(data, self.base)
        self.assertIn('href="../../notes/chapters/第一章.html"', html_out)
        self.assertIn('href="../notes/chapters/ch1.2.html#sec-decay-constant"', html_out)
        self.assertIn(r'<code>\n</code>', html_out)
        self.assertIn('<code>$PATH</code>', html_out)
        # Print CSS fixes: dark-mode specificity, auto break-inside, and worksheet quiz stage visibility.
        print_block = html_out.split('@media print {', 1)[1]
        self.assertIn(':root:not([data-theme="light"])', print_block)
        self.assertIn('break-inside: auto;', print_block)
        self.assertIn('body[data-print-mode="worksheet"] #quiz-stage', print_block)

        # Multi-hop escape outside notes/ is still rejected.
        bad_escape = copy.deepcopy(data)
        bad_escape['note_href'] = '../../secret.html'
        with self.assertRaisesRegex(ValueError, 'notes/'):
            quiz.render(bad_escape, self.base)

        # Nested <a> inside a choice button is rejected.
        bad_link = copy.deepcopy(quiz_fixture())
        bad_link['questions'][0]['options'][0]['html'] = '<p><a href="#x">嵌套链接</a></p>'
        with self.assertRaisesRegex(ValueError, 'Interactive links|not allowed'):
            quiz.render(bad_link, self.base)

        # Raw TeX inside <code> is still rejected.
        bad_tex = copy.deepcopy(quiz_fixture())
        bad_tex['questions'][0]['prompt_html'] = r'<p><code>\alpha</code></p>'
        with self.assertRaises(ValueError):
            quiz.render(bad_tex, self.base)


if __name__ == '__main__':
    unittest.main(verbosity=2)
