"""Behavioral tests executing the real embedded lecture.js and review.js scripts in Node.js."""
import base64
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from test_study_notes_v3 import fixture_v3
from test_study_notes_references import MATH

NODE = shutil.which('node')


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


notes = load('render_notes_behavior', ROOT / 'skills/study-notes/scripts/render_notes.py')
review = load('render_review_behavior', ROOT / 'skills/study-planner/scripts/render_review.py')

from test_quiz_behavior import DomTreeBuilder


def notes_behavior_fixture():
    data = fixture_v3()
    s1 = data['items'][0]
    s2 = data['items'][1]
    s3 = copy.deepcopy(s2)
    s3['id'] = 'third-check'
    s3['title'] = '第三节：典型边界条件'
    s3['recall'] = ['边界条件何时必须代入？']
    s3['answer_html'] = '<p>求得通解后立即代入初值。</p>'
    s3['summary_html'] = '<p>边界条件确定唯一解。</p>'
    s3['body_html'] = '<p>第三节正文讲解初值与 <note-ref kind="term" ref="force"/>。</p>'
    s3['related'] = [s1['id']]
    data['items'].append(s3)
    data['coverage'].append({
        'id': 'input-third-check',
        'topic': s3['title'],
        'source_refs': s3['source_refs'],
        'status': 'included',
        'item_ids': [s3['id']],
    })
    data['terms'] = [{
        'id': 'force',
        'term_zh': '衰变驱动因子',
        'term_en': 'decay driver',
        'meaning_html': '<p>刻画单位时间衰变倾向的参数。</p>',
        'section_id': s1['id'],
        'source_refs': s1['source_refs'],
        'symbol_html': '<math><mi>λ</mi></math>',
        'units_html': '<p><math><msup><mi mathvariant="normal">s</mi><mrow><mo>−</mo><mn>1</mn></mrow></msup></math></p>',
        'conditions_html': '<p>粒子相互独立。</p>',
        'aliases': ['Driver'],
    }]
    data['equations'] = [{
        'id': 'decay-rate',
        'title': '衰变率方程',
        'section_id': s1['id'],
        'source_refs': s1['source_refs'],
        'math_html': MATH,
        'conditions_html': '<p>常数系与大样本条件。</p>',
    }]
    s1['body_html'] = (
        '<p>引入 <note-ref kind="term" ref="force"/>，见 <note-ref kind="equation" ref="decay-rate"/>。</p>'
        '<note-equation ref="decay-rate"/>' + s1['body_html']
    )
    data['quiz'] = [
        {
            'id': 'nq-1',
            'section_id': s1['id'],
            'source_refs': s1['source_refs'],
            'prompt_html': '<p>概念测验 1：<math><mi>λ</mi></math> 的单位？</p>',
            'options': [
                {'id': 'A', 'html': '<p><math><msup><mi mathvariant="normal">s</mi><mrow><mo>−</mo><mn>1</mn></mrow></msup></math></p>', 'correct': True, 'rationale_html': '<p>对。</p>'},
                {'id': 'B', 'html': '<p><math><mi mathvariant="normal">s</mi></math></p>', 'correct': False, 'rationale_html': '<p>错。</p>'},
            ],
            'explanation_html': '<p>由指数无量纲可知。</p>',
        },
        {
            'id': 'nq-2',
            'section_id': s2['id'],
            'source_refs': s2['source_refs'],
            'prompt_html': '<p>概念测验 2：是否需要初始条件？</p>',
            'options': [
                {'id': 'A', 'html': '<p>需要</p>', 'correct': True, 'rationale_html': '<p>确定积分常数。</p>'},
                {'id': 'B', 'html': '<p>不需要</p>', 'correct': False, 'rationale_html': '<p>通解含待定常数。</p>'},
            ],
            'explanation_html': '<p>通解到特解必须代入初值。</p>',
        },
    ]
    return data


def review_behavior_fixture():
    return {
        'course': 'PHAS0042',
        'unit': 'Unit 2 · Operators',
        'items': [
            {
                'id': 'rev-q1',
                'title': '错题：本征值正交性',
                'source': '2024 Exam Q1',
                'question_html': '<p>Prove orthogonality for distinct eigenvalues.</p>',
                'solution_html': '<p>Use <math><mi>A</mi><mo>=</mo><msup><mi>A</mi><mo>†</mo></msup></math>.</p>',
                'personal_review': '漏写了非简并前提。',
                'evidence': {'assistance': 'none', 'outcome': 'incorrect'},
            },
            {
                'id': 'rev-q2',
                'title': '提示题：算符对易子',
                'source': 'Tutorial 2 Q3',
                'question_html': '<p>Compute <math><mo>[</mo><mi>x</mi><mo>,</mo><mi>p</mi><mo>]</mo></math>.</p>',
                'solution_html': '<p>Apply to test function.</p>',
                'personal_review': '用了测试函数提示后做完。',
                'evidence': {'assistance': 'hint', 'outcome': 'partial'},
            },
            {
                'id': 'rev-q3',
                'title': '独立题：归一化常数',
                'source': 'Homework 1 Q1',
                'question_html': '<p>Find normalization constant.</p>',
                'solution_html': '<p>Integrate modulus squared to 1. SECRET_SOL_TOKEN</p>',
                'personal_review': '一次独立写对。',
                'evidence': {'assistance': 'none', 'outcome': 'correct'},
            },
            {
                'id': 'rev-q4',
                'title': '再现题：波函数边界',
                'source': 'Tutorial 3 Q2',
                'question_html': '<p>Reproduce boundary continuity proof.</p>',
                'solution_html': '<p>Match value and first derivative.</p>',
                'personal_review': '看过解法后独立再现。',
                'evidence': {'assistance': 'none', 'outcome': 'correct', 'reproduction': True},
            },
        ],
    }


JS_HARNESS = r"""
const fs = require("fs");
const assert = require("assert");
const { runPage } = require(process.argv[2]);

const payload = JSON.parse(fs.readFileSync(0, "utf8"));

function runScenario(fn) {
  return runPage(payload.tree, payload.script, new Map(), fn);
}

const scenario = process.argv[1];
const scenarios = {
  lecture_recall_deck_no_skip() {
    runScenario(({ document }) => {
      document.querySelector('[data-view-choice="recall"]').click();
      assert.strictEqual(document.body.dataset.view, "recall");
      document.querySelector('[data-recall-layout="deck"]').click();
      document.querySelector('[data-recall-filter="review"]').click();
      const tasks = document.querySelectorAll(".recall-task");
      assert.strictEqual(tasks.length, 3);
      assert.strictEqual(tasks[0].hidden, false);

      tasks[0].querySelector('[data-recall-mark="known"]').click();
      assert.strictEqual(tasks[0].hidden, true, "Marked known recall task must leave review filter");
      assert.strictEqual(tasks[1].hidden, false, "Task 2 must appear next without skipping to task 3");
      assert.strictEqual(tasks[2].hidden, true);

      // Modifier shortcuts (Cmd+H / Ctrl+ArrowLeft) must NOT reveal hints or navigate cards.
      const task2Hints = tasks[1].querySelectorAll(".hint");
      document.dispatchDocEvent("keydown", { key: "h", metaKey: true, preventDefault() {} });
      document.dispatchDocEvent("keydown", { key: "ArrowLeft", ctrlKey: true, preventDefault() {} });
      assert.strictEqual(tasks[1].hidden, false, "Ctrl+ArrowLeft must not leave current recall card");
      if (task2Hints.length) {
        assert.strictEqual(task2Hints[0].hidden, true, "Cmd+H must not reveal recall hint");
      }
    });
  },
  lecture_ref_peek_and_jump() {
    runScenario(({ document }) => {
      const termLink = document.querySelector('a[data-note-target^="term-"]');
      assert.ok(termLink, "Expected inline term reference link");
      termLink.click();

      const peek = document.getElementById("ref-peek");
      assert.ok(peek, "Inline peek dialog must be created");
      assert.strictEqual(peek.hidden, false, "Clicking inline term ref opens peek dialog");
      assert.ok(peek.querySelector("[data-peek-title]").textContent.includes("衰变驱动因子"));
      assert.ok(peek.querySelector("[data-peek-body]").textContent.includes("刻画单位时间衰变倾向的参数"));

      document.dispatchDocEvent("keydown", { key: "Escape" });
      assert.strictEqual(peek.hidden, true, "Escape key closes peek dialog");

      const eqLink = document.querySelector('a[data-note-target^="eq-"]');
      eqLink.click();
      assert.strictEqual(peek.hidden, false, "Equation ref opens peek dialog");
      assert.ok(peek.querySelector("[data-peek-body]").textContent.includes("常数系与大样本条件"));

      peek.querySelector("[data-peek-jump]").click();
      assert.strictEqual(peek.hidden, true, "Jump closes peek dialog");
      assert.strictEqual(document.body.dataset.view, "full");
    });
  },
  lecture_concept_map_and_quiz_retry() {
    runScenario(({ document }) => {
      document.querySelector('[data-view-choice="summary"]').click();
      const mapLinks = document.querySelectorAll(".concept-map a[data-open-section]");
      assert.ok(mapLinks.length >= 3, "Concept map must include section jump links");
      mapLinks[1].click();
      assert.strictEqual(document.body.dataset.view, "full", "Clicking concept map node jumps back to full view");

      document.querySelector('[data-view-choice="quiz"]').click();
      const items = document.querySelectorAll("[data-nq-item]");
      assert.strictEqual(items.length, 2);
      items[0].querySelector('[data-nq-opt="A"] [data-nq-pick]').click();
      items[1].querySelector('[data-nq-opt="B"] [data-nq-pick]').click();
      document.querySelector("[data-nq-retry-missed]").click();
      assert.strictEqual(items[0].hidden, true, "Correct item hides during retry-missed");
      assert.strictEqual(items[1].hidden, false, "Missed item remains visible for retry");
    });
  },
  review_filter_toc_sync_and_blind_progress() {
    runScenario(({ document, storageMap }) => {
      const tocItems = document.querySelectorAll(".review-toc li");
      assert.strictEqual(tocItems.length, 4);
      document.querySelector('[data-review-filter="needs-work"]').click();
      assert.strictEqual(tocItems[0].hidden, false);
      assert.strictEqual(tocItems[1].hidden, false);
      assert.strictEqual(tocItems[2].hidden, true, "Independent Q3 must hide in TOC under needs-work filter");
      assert.strictEqual(tocItems[3].hidden, true);

      // Reproduction item (rev-q4) must NOT appear under "无提示正确" (independent), and MUST appear under "曾用提示 / 解析" (assisted).
      document.querySelector('[data-review-filter="independent"]').click();
      assert.strictEqual(tocItems[2].hidden, false, "First-time independent Q3 appears under independent filter");
      assert.strictEqual(tocItems[3].hidden, true, "Reproduction Q4 must NOT appear under independent filter");

      document.querySelector('[data-review-filter="assisted"]').click();
      assert.strictEqual(tocItems[1].hidden, false, "Hinted Q2 appears under assisted filter");
      assert.strictEqual(tocItems[3].hidden, false, "Reproduction Q4 appears under assisted filter");

      document.querySelector('[data-review-filter="all"]').click();
      assert.strictEqual(tocItems[2].hidden, false);
      assert.strictEqual(tocItems[3].hidden, false);

      document.getElementById("blind-mode-toggle").click();
      const cards = document.querySelectorAll("article[data-outcome]");
      assert.strictEqual(cards[0].querySelector(".solution").hidden, true);
      assert.strictEqual(cards[0].querySelector("[data-blind-check]").hidden, true);

      // Searching a word that only exists inside hidden solution must NOT match while blind mode hides it.
      const searchInput = document.getElementById("review-search");
      searchInput.value = "SECRET_SOL_TOKEN";
      searchInput.dispatchEvent("input");
      assert.strictEqual(cards[2].hidden, true, "Hidden solution text must not leak via blind-mode search");
      searchInput.value = "";
      searchInput.dispatchEvent("input");

      cards[0].querySelector("[data-reveal-solution]").click();
      assert.strictEqual(cards[0].querySelector(".solution").hidden, false);
      assert.strictEqual(cards[0].querySelector("[data-blind-check]").hidden, false);

      cards[0].querySelector("[data-blind-check]").click();
      assert.strictEqual(cards[0].querySelector("[data-blind-check]").getAttribute("aria-pressed"), "true");
      assert.ok(document.getElementById("review-status").textContent.includes("1 / 4"));
      assert.strictEqual(document.getElementById("blind-reset-btn").hidden, false);
      assert.strictEqual(storageMap.size, 1, "Blind re-practice progress persisted to localStorage");

      cards[0].querySelector("[data-review-tutor-prompt]").click();
      const prompt = cards[0].querySelector("[data-review-tutor-fallback]").value;
      assert.ok(prompt.includes("请用 course-study"));
      assert.ok(prompt.includes("错题：本征值正交性"));
      assert.ok(prompt.includes("漏写了非简并前提"));
    });
  },
  lecture_peek_text_node_recall_persist_quiz_show_all_and_tutor_prompt() {
    const sharedStorage = new Map();
    runPage(payload.tree, payload.script, sharedStorage, ({ document }) => {
      // 1) Bare text symbol + units preserved in ref-peek; focus moves to close button.
      const termLinks = document.querySelectorAll('a[data-note-target^="term-"]');
      const kLink = termLinks.find(a => a.textContent.includes("玻尔兹曼常数"));
      assert.ok(kLink);
      kLink.click();
      const peek = document.getElementById("ref-peek");
      assert.strictEqual(peek.hidden, false);
      const bodyText1 = peek.querySelector("[data-peek-body]").textContent;
      assert.ok(bodyText1.includes("k"), "Bare text symbol k must be preserved: " + bodyText1);
      assert.ok(bodyText1.includes("J/K"), "Term units must be preserved: " + bodyText1);
      assert.strictEqual(document.activeElement, peek.querySelector("[data-peek-close]"), "Opening ref-peek must move focus into dialog");
      peek.querySelector("[data-peek-close]").click();

      // 2) Bare text-only symbol (no units) must not duplicate symbol text.
      const etaLink = termLinks.find(a => a.textContent.includes("效率因子"));
      assert.ok(etaLink);
      etaLink.click();
      const bodyText2 = peek.querySelector("[data-peek-body]").textContent;
      const etaMatches = bodyText2.match(/η/g) || [];
      assert.strictEqual(etaMatches.length, 1, "Bare text-only symbol must appear once without duplication: " + bodyText2);
      peek.querySelector("[data-peek-close]").click();

      // 3) Mark recall task known -> check Space guard on focused button -> verify localStorage persistence.
      document.querySelector('[data-view-choice="recall"]').click();
      document.querySelector('[data-recall-layout="deck"]').click();
      const tasks = document.querySelectorAll(".recall-task");
      const markBtn = tasks[0].querySelector('[data-recall-mark="review"]');
      markBtn.focus();
      const ans = tasks[0].querySelector("details.answer");
      assert.strictEqual(ans.open, false);
      document.dispatchDocEvent("keydown", { key: " " });
      assert.strictEqual(ans.open, false, "Space on focused recall button must not toggle answer details");
      tasks[0].querySelector('[data-recall-mark="known"]').click();

      // 4) Concept quiz locks buttons with disabled=true and [data-nq-show-all] restores hidden correct items.
      document.querySelector('[data-view-choice="quiz"]').click();
      const items = document.querySelectorAll("[data-nq-item]");
      items[0].querySelector('[data-nq-opt="A"] [data-nq-pick]').click();
      assert.strictEqual(items[0].querySelector('[data-nq-opt="A"] [data-nq-pick]').disabled, true, "Locked concept-quiz option must be disabled");
      items[1].querySelector('[data-nq-opt="B"] [data-nq-pick]').click();
      document.querySelector("[data-nq-retry-missed]").click();
      assert.strictEqual(items[0].hidden, true);
      const showAllBtn = document.querySelector("[data-nq-show-all]");
      assert.strictEqual(showAllBtn.hidden, false);
      showAllBtn.click();
      assert.strictEqual(items[0].hidden, false, "Show-all must unhide correct items");
      assert.strictEqual(items[0].querySelector('[data-nq-opt="A"] [data-nq-pick]').disabled, true, "Show-all must preserve answered Q1 state");

      // 5) Note tutor prompt buttons on both concept quiz and recall card build portable course-study prompts.
      const quizTutorBtn = items[0].querySelector("[data-note-tutor-prompt]");
      assert.ok(quizTutorBtn);
      quizTutorBtn.click();
      const quizFb = items[0].querySelector("[data-note-tutor-fallback]");
      assert.strictEqual(quizFb.hidden, false);
      assert.ok(quizFb.value.includes("请用 course-study"), quizFb.value);

      const recallTutorBtn = tasks[0].querySelector("[data-note-tutor-prompt]");
      assert.ok(recallTutorBtn);
      recallTutorBtn.click();
      const recallFb = tasks[0].querySelector("[data-note-tutor-fallback]");
      assert.strictEqual(recallFb.hidden, false);
      assert.ok(recallFb.value.includes("请用 course-study"), recallFb.value);
    });

    // Reload with same storage: recallMarks persistence keeps task 0 marked known.
    runPage(payload.tree, payload.script, sharedStorage, ({ document }) => {
      document.querySelector('[data-view-choice="recall"]').click();
      document.querySelector('[data-recall-filter="review"]').click();
      const tasks = document.querySelectorAll(".recall-task");
      assert.strictEqual(tasks[0].hidden, true, "Persisted known recall task must remain hidden in review filter after reload");
      assert.strictEqual(tasks[1].hidden, false);
    });
  },
  review_unknown_assistance_filter_and_blind_redo_export() {
    runScenario(({ document }) => {
      const tocItems = document.querySelectorAll(".review-toc li");
      assert.strictEqual(tocItems.length, 5);
      // Item 5 (assistance=unknown, outcome=correct) is excluded from independent and included in assisted.
      document.querySelector('[data-review-filter="independent"]').click();
      assert.strictEqual(tocItems[4].hidden, true, "Unknown assistance must not appear under independent filter");
      document.querySelector('[data-review-filter="assisted"]').click();
      assert.strictEqual(tocItems[4].hidden, false, "Unknown assistance correct item must appear under assisted filter");
      document.querySelector('[data-review-filter="all"]').click();

      // Blind redo export button appears once an item is marked passed and emits structured summary.
      document.getElementById("blind-mode-toggle").click();
      const cards = document.querySelectorAll("article[data-outcome]");
      assert.strictEqual(document.getElementById("blind-export-btn").hidden, true);
      cards[0].querySelector("[data-reveal-solution]").click();
      cards[0].querySelector("[data-blind-check]").click();
      const exportBtn = document.getElementById("blind-export-btn");
      assert.strictEqual(exportBtn.hidden, false);
      exportBtn.click();
      const box = document.getElementById("blind-export-box");
      const text = document.getElementById("blind-export-text").value;
      assert.strictEqual(box.hidden, false);
      assert.ok(text.includes("[rev-q1]"), text);
      assert.ok(text.includes("blind_redo=passed"), text);
      assert.ok(text.includes("reproduction=true"), text);
      // Toggling a second blind check while export box is open refreshes the textarea immediately (never stale).
      cards[1].querySelector("[data-reveal-solution]").click();
      cards[1].querySelector("[data-blind-check]").click();
      const refreshed = document.getElementById("blind-export-text").value;
      assert.ok(refreshed.includes("[rev-q2]"), refreshed);
      assert.ok(refreshed.includes("本轮遮答重做已过=2"), refreshed);
    });
  },
  lecture_recall_version_resets_only_edited_task() {
    const sharedStorage = new Map();
    runPage(payload.tree, payload.script, sharedStorage, ({ document }) => {
      document.querySelector('[data-view-choice="recall"]').click();
      const tasks = document.querySelectorAll(".recall-task");
      tasks[0].querySelector('[data-recall-mark="known"]').click();
      tasks[1].querySelector('[data-recall-mark="known"]').click();
    });
    runPage(payload.revisedTree, payload.revisedScript, sharedStorage, ({ document }) => {
      document.querySelector('[data-view-choice="recall"]').click();
      document.querySelector('[data-recall-filter="review"]').click();
      const tasks = document.querySelectorAll(".recall-task");
      assert.strictEqual(tasks[0].hidden, false, "Edited recall task 1 must reset to review");
      assert.strictEqual(tasks[1].hidden, true, "Unchanged recall task 2 must retain known mark");
    });
  },
  review_item_version_resets_only_edited_item() {
    const sharedStorage = new Map();
    runPage(payload.tree, payload.script, sharedStorage, ({ document }) => {
      document.getElementById("blind-mode-toggle").click();
      const cards = document.querySelectorAll("article[data-outcome]");
      cards[0].querySelector("[data-reveal-solution]").click();
      cards[0].querySelector("[data-blind-check]").click();
      cards[1].querySelector("[data-reveal-solution]").click();
      cards[1].querySelector("[data-blind-check]").click();
    });
    runPage(payload.revisedTree, payload.revisedScript, sharedStorage, ({ document }) => {
      document.getElementById("blind-mode-toggle").click();
      const cards = document.querySelectorAll("article[data-outcome]");
      cards[0].querySelector("[data-reveal-solution]").click();
      cards[1].querySelector("[data-reveal-solution]").click();
      assert.strictEqual(cards[0].querySelector("[data-blind-check]").getAttribute("aria-pressed"), "false", "Edited review item 1 must reset blind-done mark");
      assert.strictEqual(cards[1].querySelector("[data-blind-check]").getAttribute("aria-pressed"), "true", "Unchanged review item 2 must retain blind-done mark");
    });
  },
  index_live_exam_countdown() {
    const cases = [
      ["2029-05-07T12:00:00Z", "（还有 3 天）"],
      ["2029-05-10T12:00:00Z", "（今天）"],
      ["2029-05-12T12:00:00Z", "（已过去 2 天）"],
    ];
    for (const [fakeNow, expected] of cases) {
      const wrapped = `const _RealDate = Date; class FakeDate extends _RealDate { constructor(...a) { super(...(a.length ? a : [${JSON.stringify(fakeNow)}])); } } Date = FakeDate;\n` + payload.script;
      runPage(payload.tree, wrapped, new Map(), ({ document }) => {
        const badge = document.querySelector("[data-exam-countdown]");
        assert.ok(badge);
        assert.strictEqual(badge.textContent, expected, `Countdown for ${fakeNow} was ${badge.textContent}`);
      });
    }
  },
};

assert.ok(scenarios[scenario], "Unknown scenario: " + scenario);
scenarios[scenario]();
console.log("PASSED:" + scenario);
"""


@unittest.skipIf(NODE is None, 'Node.js runtime required to verify embedded frontend behavior')
class FrontendBehaviorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            cls.notes_html = notes.render(notes_behavior_fixture(), Path(folder))
            cls.review_html = review.render(review_behavior_fixture(), Path(folder))
        cls.parsed_notes = DomTreeBuilder(cls.notes_html)
        cls.parsed_review = DomTreeBuilder(cls.review_html)

    def _run_js(self, parsed, name, revised_parsed=None):
        payload = {'tree': parsed.root, 'script': parsed.scripts[0]}
        if revised_parsed is not None:
            payload['revisedTree'] = revised_parsed.root
            payload['revisedScript'] = revised_parsed.scripts[0]
        body = json.dumps(payload, ensure_ascii=False)
        harness_path = str(ROOT / 'tests' / '_dom_harness.js')
        proc = subprocess.run([NODE, '-e', JS_HARNESS, name, harness_path], input=body, text=True, capture_output=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn(f'PASSED:{name}', proc.stdout)

    def test_csp_hashes_match_embedded_notes_and_review_scripts(self):
        for parsed in (self.parsed_notes, self.parsed_review):
            self.assertEqual(len(parsed.scripts), 1)
            digest = base64.b64encode(hashlib.sha256(parsed.scripts[0].encode('utf-8')).digest()).decode()
            self.assertIn(f"script-src 'sha256-{digest}'", parsed.csp)

    def test_lecture_recall_deck_only_review_no_skip(self):
        self._run_js(self.parsed_notes, 'lecture_recall_deck_no_skip')

    def test_lecture_inline_reference_peek_and_jump(self):
        self._run_js(self.parsed_notes, 'lecture_ref_peek_and_jump')

    def test_lecture_concept_map_and_concept_quiz_retry(self):
        self._run_js(self.parsed_notes, 'lecture_concept_map_and_quiz_retry')

    def test_review_filter_syncs_sidebar_toc_and_blind_progress(self):
        self._run_js(self.parsed_review, 'review_filter_toc_sync_and_blind_progress')

    def test_lecture_peek_text_node_recall_persist_quiz_show_all_and_tutor_prompt(self):
        data = copy.deepcopy(notes_behavior_fixture())
        s1 = data['items'][0]
        s1['answer_html'] = '<p>尚未衰变粒子在单位时间内的衰变概率。</p>'
        data['terms'].extend([
            {
                'id': 'bare-unit',
                'term_zh': '玻尔兹曼常数',
                'term_en': 'Boltzmann constant',
                'meaning_html': '<p>联系温度与能量。</p>',
                'section_id': s1['id'],
                'source_refs': s1['source_refs'],
                'symbol_html': 'k',
                'units_html': '<p>J/K</p>',
            },
            {
                'id': 'bare-only',
                'term_zh': '效率因子',
                'term_en': 'efficiency factor',
                'meaning_html': '<p>无量纲比例系数。</p>',
                'section_id': s1['id'],
                'source_refs': s1['source_refs'],
                'symbol_html': 'η',
            },
        ])
        s1['body_html'] += '<p>另见 <note-ref kind="term" ref="bare-unit"/> 与 <note-ref kind="term" ref="bare-only"/>。</p>'
        with tempfile.TemporaryDirectory() as folder:
            html = notes.render(data, Path(folder))
        self._run_js(DomTreeBuilder(html), 'lecture_peek_text_node_recall_persist_quiz_show_all_and_tutor_prompt')

    def test_review_unknown_assistance_filter_and_blind_redo_export(self):
        data = copy.deepcopy(review_behavior_fixture())
        data['items'].append({
            'id': 'rev-q5',
            'title': '未说明协助题：能量守恒',
            'source': 'Quiz 4 Q1',
            'question_html': '<p>State energy conservation condition.</p>',
            'solution_html': '<p>Hamiltonian has no explicit time dependence.</p>',
            'personal_review': '旧记录未登记是否使用提示。',
            'evidence': {'assistance': 'unknown', 'outcome': 'correct'},
        })
        with tempfile.TemporaryDirectory() as folder:
            html = review.render(data, Path(folder))
        print_block = html.split('@media print {', 1)[1]
        self.assertIn(':root:not([data-theme="light"])', print_block)
        self._run_js(DomTreeBuilder(html), 'review_unknown_assistance_filter_and_blind_redo_export')

    def test_versioned_recall_and_review_marks_reset_only_edited_items_and_index_countdown_updates(self):
        # 1) Lecture notes: editing task 1 recall prompt resets ONLY task 1's known mark.
        n1 = notes_behavior_fixture()
        n2 = copy.deepcopy(n1)
        n2['items'][0]['recall'] = ['全新回忆题：推导出半衰期与衰变常数的严格关系。']
        with tempfile.TemporaryDirectory() as folder:
            h1 = notes.render(n1, Path(folder))
            h2 = notes.render(n2, Path(folder))
        self._run_js(DomTreeBuilder(h1), 'lecture_recall_version_resets_only_edited_task', revised_parsed=DomTreeBuilder(h2))

        # 2) Review sheet: editing rev-q1 question_html resets ONLY rev-q1's blind-done mark.
        r1 = review_behavior_fixture()
        r2 = copy.deepcopy(r1)
        r2['items'][0]['question_html'] = '<p>Revised problem: prove Hermitian operators have real eigenvalues.</p>'
        with tempfile.TemporaryDirectory() as folder:
            rh1 = review.render(r1, Path(folder))
            rh2 = review.render(r2, Path(folder))
        self._run_js(DomTreeBuilder(rh1), 'review_item_version_resets_only_edited_item', revised_parsed=DomTreeBuilder(rh2))

        # 3) Index HTML live exam countdown recalculates relative days when opened on future dates.
        cf = load('course_files_countdown', ROOT / 'skills/study-planner/scripts/course_files.py')
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            root = base / 'Course' / '学习产出'
            mats = base / 'Course' / '资料'
            mats.mkdir(parents=True)
            cf.init_course(root, mats, 'CD-101', course_home=base / 'Course')
            cf.records.write_record(root, 'course.md', 'main', 'absent', '# CD-101\n\n- 期中考试：2029-05-10\n')
            cf.records.write_record(root, 'current.md', 'main', 'absent', '# 当前断点\n\n- 当前停在：C01\n- 下一步：继续 C02\n')
            _, sha = cf.registry(root)
            cf.build_indexes(root, sha, {p: 'absent' for p in cf.INDEX_PATHS})
            idx_html = (root / 'index.html').read_text(encoding='utf-8')
        self._run_js(DomTreeBuilder(idx_html), 'index_live_exam_countdown')


if __name__ == '__main__':
    unittest.main(verbosity=2)
