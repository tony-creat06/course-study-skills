"""Synthetic regression checks for review evidence and mathematical delivery."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


review = load('review', 'skills/study-planner/scripts/render_review.py')
math = load('math_check', 'skills/course-study/scripts/check_math.py')


class ReviewEvidenceTests(unittest.TestCase):
    def test_raw_math_commands_are_rejected_but_code_paths_and_mathml_work(self):
        for source in (r'\theta', r'\int_0^1 x dx', r'\sum_n a_n', r'\omega', r'\mathrm{e}', r'\Phi'):
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, 'Raw LaTeX'):
                review.render_fragment('<p>' + source + '</p>', ROOT)
        for fragment in (r'<pre>\int_0^1 x dx</pre>', r'<code>\theta</code>',
                         r'<p>C:\Users\theta\notes.txt</p>',
                         '<math><mi>θ</mi><mo>+</mo><munderover><mo>∫</mo><mn>0</mn><mn>1</mn></munderover><mi>x</mi></math>'):
            with self.subTest(fragment=fragment):
                self.assertTrue(review.render_fragment(fragment, ROOT))

    def setUp(self):
        self.item = {'id': 'synthetic-q1', 'title': 'Synthetic practice', 'source': 'Test fixture',
                     'question_html': '<p>Compute <math><mn>2</mn><mo>+</mo><mn>3</mn></math>.</p>',
                     'solution_html': '<p>The sum is <math><mn>5</mn></math>.</p>',
                     'personal_review': 'Synthetic observation, not a real student record.'}

    def render(self, evidence):
        self.item['evidence'] = evidence
        return review.render({'course': 'Synthetic', 'unit': 'Regression', 'items': [self.item]}, ROOT)

    def test_hint_does_not_imply_completion(self):
        self.item['personal_review'] = '获得提示后仍未完成。'
        html = self.render({'assistance': 'hint', 'outcome': 'partial'})
        self.assertIn('部分完成', html)
        self.assertIn('本次使用提示', html)
        self.assertNotIn('使用提示后完成', html)

    def test_hint_and_incorrect_answer_remain_distinct(self):
        html = self.render({'assistance': 'hint', 'outcome': 'incorrect'})
        self.assertIn('作答有误', html)
        self.assertNotIn('正确完成', html)

    def test_shown_solution_without_attempt_is_readable(self):
        html = self.render({'assistance': 'solution', 'outcome': 'not_attempted'})
        self.assertIn('未独立尝试', html)
        self.assertIn('本次已展示解析', html)

    def test_future_question_is_not_a_completed_review(self):
        for help_used in ('none', 'hint', 'unknown'):
            with self.subTest(help_used=help_used), self.assertRaisesRegex(ValueError, 'unattempted'):
                self.render({'assistance': help_used, 'outcome': 'not_attempted'})

    def test_correct_reproduction_is_not_labelled_independent_mastery(self):
        html = self.render({'assistance': 'none', 'outcome': 'correct', 'reproduction': True})
        self.assertIn('正确完成', html)
        self.assertIn('已见解法后的再现', html)
        self.assertNotIn('独立完成且正确', html)
        self.assertNotIn('已掌握', html)

    def test_delayed_observation_is_not_mastery(self):
        html = self.render({'assistance': 'none', 'outcome': 'correct', 'reproduction': False, 'delayed': True})
        self.assertIn('隔时回访', html)
        self.assertNotIn('已掌握', html)

    def test_mixed_parts_keep_detail(self):
        self.item['personal_review'] = 'a无提示正确；b获得提示但未完成。'
        html = self.render({'assistance': 'mixed', 'outcome': 'mixed'})
        self.assertIn(self.item['personal_review'], html)
        self.assertIn('各小问结果不同', html)
        self.item['personal_review'] = ''
        with self.assertRaisesRegex(ValueError, 'per-part'):
            self.render({'assistance': 'mixed', 'outcome': 'mixed'})

    def test_unknown_help_does_not_become_independent(self):
        html = self.render({'assistance': 'unknown', 'outcome': 'correct'})
        self.assertIn('帮助条件未知', html)
        self.assertNotIn('独立完成且正确', html)

    def test_invalid_or_ambiguous_versions_are_rejected(self):
        for evidence in ({'assistance': 'none'}, {'assistance': [], 'outcome': 'correct'},
                         {'assistance': 'none', 'outcome': 'mastered'},
                         {'assistance': 'none', 'outcome': 'correct', 'delayed': 'true'},
                         {'assistance': 'none', 'outcome': 'correct', 'help': 'hint'},
                         {'assistance': 'solution', 'outcome': 'not_attempted', 'reproduction': True}):
            with self.subTest(evidence=evidence), self.assertRaises(ValueError):
                self.render(evidence)
        self.item['attempt'] = 'independent_correct'
        with self.assertRaisesRegex(ValueError, 'not both'):
            self.render({'assistance': 'hint', 'outcome': 'partial'})

    def test_legacy_hint_does_not_assert_an_outcome(self):
        self.item['attempt'] = 'hinted'
        self.item['personal_review'] = '获得提示后仍未完成。'
        html = review.render({'course': 'Synthetic', 'unit': 'Legacy', 'items': [self.item]}, ROOT)
        self.assertIn('本题使用过提示（结果见复盘）', html)
        self.assertNotIn('使用提示后完成', html)

    def test_other_legacy_records_still_render(self):
        for status in ('independent_correct', 'independent_incorrect', 'partial', 'shown_solution'):
            with self.subTest(status=status):
                self.item['attempt'] = status
                self.assertIn('<mfrac>', review.render_fragment('<math><mfrac><mn>1</mn><mn>2</mn></mfrac></math>', ROOT))
                self.assertIn('完整解析', review.render({'course': 'Synthetic', 'unit': 'Legacy', 'items': [self.item]}, ROOT))

    def test_duplicate_question_is_not_silently_added(self):
        self.item['evidence'] = {'assistance': 'none', 'outcome': 'partial'}
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            review.render({'course': 'Synthetic', 'unit': 'Unit', 'items': [self.item, copy.deepcopy(self.item)]}, ROOT)

    def test_cli_keeps_shared_version_protection(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            self.item['evidence'] = {'assistance': 'hint', 'outcome': 'partial'}
            source = base / 'fixture.json'
            source.write_text(json.dumps({'course': 'Synthetic', 'unit': 'Unit', 'items': [self.item]}))
            script = ROOT / 'skills/study-planner/scripts/render_review.py'
            command = [sys.executable, '-B', str(script), '--input', str(source), '--root', str(base / 'records'),
                       '--path', 'reviews/unit.html', '--expected', 'absent']
            first = subprocess.run(command, text=True, capture_output=True)
            self.assertEqual(first.returncode, 0, first.stderr)
            destination = base / 'records/reviews/unit.html'
            destination.write_text('Manual annotation must survive')
            stale = subprocess.run(command, text=True, capture_output=True)
            self.assertEqual(stale.returncode, 2)
            self.assertEqual(destination.read_text(), 'Manual annotation must survive')


class ReviewCliPathTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.base = Path(self.folder.name)
        self.source = self.base / 'draft.json'
        self.source.write_text(json.dumps({'course': 'Synthetic', 'unit': 'Alias regression', 'items': [{'id': 'q1', 'title': 'Synthetic practice', 'source': 'Test fixture', 'question_html': '<p>State the result.</p>', 'solution_html': '<p>Synthetic solution.</p>', 'personal_review': 'Synthetic fixture only.', 'evidence': {'assistance': 'hint', 'outcome': 'partial'}}]}), encoding='utf-8')

    def run_cli(self, destination):
        return subprocess.run([sys.executable, '-B', str(ROOT / 'skills/study-planner/scripts/render_review.py'), '--input', str(self.source),
                               '--output', str(destination)], text=True, capture_output=True)

    def assert_alias_rejected(self, destination):
        before = self.source.read_bytes(), self.source.stat().st_mtime_ns
        alias_before = destination.read_bytes(), destination.stat().st_mtime_ns
        result = self.run_cli(destination)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('Output must not overwrite', result.stderr)
        self.assertEqual((self.source.read_bytes(), self.source.stat().st_mtime_ns), before)
        self.assertEqual((destination.read_bytes(), destination.stat().st_mtime_ns), alias_before)
        self.assertTrue(self.source.samefile(destination))

    def test_cli_rejects_hard_link_alias(self):
        alias = self.base / 'hard-link.json'
        alias.hardlink_to(self.source)
        self.assert_alias_rejected(alias)

    def test_cli_rejects_case_alias_on_case_insensitive_filesystem(self):
        alias = self.base / 'Draft.json'
        if not alias.exists() or not self.source.samefile(alias):
            self.skipTest('Case-insensitive filesystem required')
        self.assert_alias_rejected(alias)

    def test_cli_renders_distinct_output_and_preserves_input(self):
        before = self.source.read_bytes(), self.source.stat().st_mtime_ns
        destination = self.base / 'preview.html'
        result = self.run_cli(destination)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['items'], 1)
        self.assertTrue(destination.read_text(encoding='utf-8').startswith('<!doctype html>'))
        self.assertEqual((self.source.read_bytes(), self.source.stat().st_mtime_ns), before)


class RenderedDollarTextTests(unittest.TestCase):
    def test_prices_pass_review_fragments_but_raw_math_does_not(self):
        for value in ('成本从 $5 升到 $10。', 'The cost rose from $5 to $10.',
                      'Price is $20.', r'Escaped \$5 and \$10.'):
            with self.subTest(value=value):
                self.assertIn(value, review.render_fragment('<p>' + value + '</p>', ROOT))
        for value in ('$2x+1', '$2 x+1', '$2^2', '$2=3', '$2/3', '$20$', r'\frac{1}{2}'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                review.render_fragment('<p>' + value + '</p>', ROOT)
        self.assertIn('<math', review.render_fragment('<math><mi>x</mi></math>', ROOT))


class MathematicalDeliveryTests(unittest.TestCase):
    def test_numeric_unclosed_math_is_not_mistaken_for_price(self):
        for example in ('$2x+1', '$2 x+1', '$2^2', '$2=3', '$2/3'):
            with self.subTest(example=example):
                self.assertTrue(any(issue['severity'] == 'error' for issue in math.check(example)))
        for example in ('Price is $20.', '$20.', 'The cost is $20 per person.'):
            with self.subTest(example=example):
                self.assertEqual(math.check(example), [])

    def test_saved_baseline_command_typo_is_found(self):
        issues = math.check(r'The real amplitude is $A_{mathrm{real}}$.')
        self.assertTrue(any(x['kind'] == 'missing-backslash' for x in issues))
        self.assertEqual(math.check(r'The real amplitude is $A_{\mathrm{real}}$.'), [])

    def test_commands_in_plain_parentheses_need_inspection(self):
        issues = math.check(r'Frequency (\omega), wavefunction (\psi).')
        self.assertEqual(len(issues), 2)
        self.assertTrue(all(x['severity'] == 'warning' for x in issues))

    def test_valid_inline_display_and_escaped_delimiters(self):
        examples = [r'$\psi=Ae^{i(kx-\omega t)}$', r'\(\frac{1}{2}\)',
                    r'\[\partial_x(XT)=T\partial_xX\]', '$$\nx^{2}+y^{2}=1\n$$', r'$\{x\}$']
        for example in examples:
            with self.subTest(example=example):
                self.assertEqual(math.check(example), [])

    def test_unclosed_delimiters_and_braces_are_reported(self):
        for example in (r'$\psi', r'\(x', r'\[x\)', r'$x^{2$'):
            with self.subTest(example=example):
                self.assertTrue(any(x['severity'] == 'error' for x in math.check(example)))

    def test_code_and_prose_are_not_rewritten_or_flagged_as_math(self):
        for example in ('`A_{mathrm{real}}`', '```tex\n$\\psi\n```\nPlain text.',
                        '~~~python\n\\partial x\n~~~', r'Price is \$20.', 'Price is $20.', 'f(x) and a matrix.'):
            with self.subTest(example=example):
                self.assertEqual(math.check(example), [])

    def test_line_numbers_survive_code_masking(self):
        issues = math.check('```tex\n$bad\n```\n$A_{mathrm{real}}$')
        self.assertEqual(issues[0]['line'], 4)

    def test_recorded_skill_requests_do_not_open_math(self):
        for name in ('study-planner', 'course-study', 'exam-analysis', 'practice-builder', 'study-notes'):
            source = '$' + name + ' Continue studying.\n' + r'\(x^2\)'
            with self.subTest(name=name):
                self.assertEqual(math.check(source), [])
        issues = math.check('$study-planner Continue.\n' + r'$x-y')
        self.assertEqual(issues[0]['line'], 2)
        self.assertEqual(issues[0]['kind'], 'delimiter')

    def test_cli_is_read_only_and_returns_actionable_result(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'draft.md'
            path.write_text(r'$A_{mathrm{real}}$')
            before = (path.read_bytes(), path.stat().st_mtime_ns)
            result = subprocess.run([sys.executable, '-B', str(ROOT / 'skills/course-study/scripts/check_math.py'), str(path)],
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)
            self.assertEqual(json.loads(result.stdout)['files'][0]['issues'][0]['kind'], 'missing-backslash')


class ReviewUiTests(unittest.TestCase):
    def test_review_ui_attrs_csp_and_no_eyebrow_kicker(self):
        item = {
            'id': 'q-ui-1',
            'title': 'Ui Verification Question',
            'source': '2024 Exam Q2',
            'question_html': '<p>Solve <math><mi>x</mi><mo>+</mo><mn>1</mn><mo>=</mo><mn>2</mn></math>.</p>',
            'solution_html': '<p><math><mi>x</mi><mo>=</mo><mn>1</mn></math>.</p>',
            'personal_review': 'Checked sign carefully.',
            'evidence': {'assistance': 'hint', 'outcome': 'partial'},
        }
        html = review.render({'course': 'PHAS0042', 'unit': 'Unit 2', 'items': [item]}, ROOT)
        self.assertIn('data-outcome="partial"', html)
        self.assertIn('data-assistance="hint"', html)
        self.assertIn("script-src &#x27;sha256-", html)
        self.assertIn('遮住解析重做', html)
        self.assertNotIn('class="eyebrow"', html)
        repro_item = dict(item, id='q-ui-repro', evidence={'assistance': 'none', 'outcome': 'correct', 'reproduction': True})
        repro_html = review.render({'course': 'PHAS0042', 'unit': 'Unit 2', 'items': [repro_item]}, ROOT)
        self.assertIn('data-reproduction="true"', repro_html)
        with self.assertRaisesRegex(ValueError, 'Unsupported element: figure'):
            review.render_fragment('<figure><p>x</p></figure>', ROOT)

    def test_check_math_handles_double_backslash_parity_nested_backticks_and_inline_skills(self):
        self.assertEqual(math.check(r'$$a = b\\$$'), [])
        self.assertEqual(math.check(r'\[a = b\\\]'), [])
        self.assertEqual(math.check(r'先用 $course-study 补讲，再回 $study-planner 安排。'), [])
        self.assertEqual(math.check('```md\n```python\n$not_math\n```\n'), [])
        self.assertEqual(math.check('``code ` `` and plain text'), [])
        braces = math.check(r'$$a\\}$$')
        self.assertTrue(any(i['kind'] == 'unbalanced-brace' for i in braces), braces)

    def test_review_mathml_core_tags_raw_text_guard_and_protected_suffix(self):
        iso = '<p><math><mmultiscripts><mi>C</mi><none/><none/><mprescripts/><mn>6</mn><mn>14</mn></mmultiscripts></math></p>'
        self.assertIn('<mmultiscripts>', review.render_fragment(iso, ROOT))
        with self.assertRaisesRegex(ValueError, 'Unsupported element: mfenced'):
            review.render_fragment('<p><math><mfenced><mi>x</mi></mfenced></math></p>', ROOT)
        bad_item = {
            'id': 'q-raw', 'title': r'Solve $\frac{1}{2}$', 'source': 'Test',
            'question_html': '<p>Q</p>', 'solution_html': '<p>S</p>',
            'personal_review': 'Ok.', 'evidence': {'assistance': 'none', 'outcome': 'correct'},
        }
        with self.assertRaisesRegex(ValueError, 'Raw LaTeX'):
            review.render({'course': 'C', 'unit': 'U', 'items': [bad_item]}, ROOT)
        with tempfile.TemporaryDirectory() as td:
            draft = Path(td) / 'r.json'
            good_item = dict(bad_item, title='Clean title')
            draft.write_text(json.dumps({'course': 'C', 'unit': 'U', 'items': [good_item]}), encoding='utf-8')
            root = Path(td) / 'course'
            root.mkdir()
            proc = subprocess.run(
                [sys.executable, '-B', str(ROOT / 'skills/study-planner/scripts/render_review.py'),
                 '--input', str(draft), '--root', str(root), '--path', 'current.md', '--expected', 'absent'],
                text=True, capture_output=True,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn('reviews/', proc.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
