"""Behavioral tests executing the real embedded quiz.js from render_quiz.render(...) in Node.js."""
import base64
import hashlib
from html.parser import HTMLParser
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
from test_interactive_quiz import quiz_fixture

NODE = shutil.which('node')


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


quiz = load('render_quiz_behavior', ROOT / 'skills/practice-builder/scripts/render_quiz.py')

VOID_TAGS = {'meta', 'link', 'img', 'br', 'hr', 'input'}


class DomTreeBuilder(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.root = {'tag': '#document', 'attrs': {}, 'children': [], 'text': ''}
        self.stack = [self.root]
        self.scripts = []
        self.csp = ''
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attr_dict = {k: ('' if v is None else v) for k, v in attrs}
        if tag == 'meta' and attr_dict.get('http-equiv') == 'Content-Security-Policy':
            self.csp = attr_dict.get('content', '')
        node = {'tag': tag.lower(), 'attrs': attr_dict, 'children': [], 'text': ''}
        self.stack[-1]['children'].append(node)
        if tag.lower() not in VOID_TAGS:
            self.stack.append(node)

    def handle_endtag(self, tag):
        tag = tag.lower()
        for idx in range(len(self.stack) - 1, 0, -1):
            if self.stack[idx]['tag'] == tag:
                if tag == 'script':
                    self.scripts.append(self.stack[idx]['text'])
                del self.stack[idx:]
                break

    def handle_data(self, data):
        if len(self.stack) > 1:
            self.stack[-1]['text'] += data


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
  reset_preserves_exposure_and_erase_is_unknown() {
    for (const erase of [true, false]) {
      const store = new Map();
      runPage(payload.tree, payload.script, store, ({document, windowObj}) => {
        document.querySelector('[data-qid="q-decay-const"] [data-opt-id="B"] [data-opt-btn]').click();
        windowObj.confirm = () => true;
        document.getElementById(erase ? "erase-progress" : "reset-progress").click();
      });
      runPage(payload.tree, payload.script, store, ({document}) => {
        document.querySelector('[data-qid="q-decay-const"] [data-opt-id="A"] [data-opt-btn]').click();
        document.querySelector("[data-open-summary]").click();
        document.querySelector("[data-copy-feedback]").click();
        const feedback = document.querySelector("[data-feedback-textarea]").value;
        assert.strictEqual(document.querySelector('[data-stat-kind="first_independent_auto"] .stat-value').textContent, "0");
        assert.strictEqual(feedback.includes("history_unknown=true"), erase);
        assert.strictEqual(feedback.includes("reproduction=true"), !erase);
        assert.strictEqual(feedback.includes("first_attempt="), !erase);
      });
    }
  },

  abandon_retry_after_reload() {
    const store = new Map();
    runPage(payload.tree, payload.script, store, ({document}) => {
      const click = s => document.querySelector(s).click();
      click('[data-mode-choice="exam"]');
      click('[data-qid="q-decay-const"] [data-opt-id="B"] [data-opt-btn]');
      for (const id of ["A", "B"]) click('[data-qid="q-conditions"] [data-opt-id="' + id + '"] [data-opt-btn]');
      const draft = document.querySelector("[data-sa-input]");
      draft.value = "original derivation";
      draft.dispatchEvent("input");
      click("[data-exam-submit]");
      click("[data-retry-missed]");
    });
    runPage(payload.tree, payload.script, store, ({document}) => {
      const q = s => document.querySelector(s);
      assert.strictEqual(q("[data-sa-input]").value, "");
      q("[data-exit-retry]").click();
      assert.strictEqual(q("[data-sa-input]").value, "original derivation");
      q("[data-open-summary]").click();
      q("[data-copy-feedback]").click();
      const fb = q("[data-feedback-textarea]").value;
      assert.match(fb, /q-decay-const.*attempted=true.*outcome=incorrect/);
      assert.match(fb, /q-derive.*original derivation/);
      assert.ok(!fb.includes("错题重练子集"));
    });
  },

  aid_history_and_unsubmitted_practice() {
    for (const [action, token] of [
      ["[data-header-note-link]", "notes_opened=true"],
      [".quiz-card .note-backlink", "notes_opened=true"],
      ["[data-fc-hint-btn]", "flashcards_viewed=true"],
      ["[data-hint-btn]", "assistance=hint(1)"],
    ]) runScenario(({document}) => {
      const click = s => document.querySelector(s).click();
      if (action.includes("fc-hint")) click('[data-studio-tab="flashcards"]');
      if (action.includes(".quiz-card")) click('[data-qid="q-decay-const"] [data-opt-id="B"] [data-opt-btn]');
      click(action);
      if (action.includes("fc-hint")) click('[data-studio-tab="quiz"]');
      if (action === "[data-hint-btn]") {
        click('[data-open-summary]');
        click('[data-retry-all]');
      }
      if (action.includes(".quiz-card")) {
        click('[data-mode-choice="exam"]');
        for (const id of ["A", "B"]) click('[data-qid="q-conditions"] [data-opt-id="' + id + '"] [data-opt-btn]');
        click("[data-exam-submit]");
        click("[data-confirm-exam-submit]");
      } else {
        click('[data-qid="q-decay-const"] [data-opt-id="A"] [data-opt-btn]');
        click("[data-open-summary]");
      }
      click("[data-copy-feedback]");
      const fb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb.includes(token), fb);
      assert.ok(fb.includes("本轮首次独立对=0"), fb);
    });
    runScenario(({document}) => {
      const click = s => document.querySelector(s).click();
      for (const id of ["A", "B"]) click('[data-qid="q-conditions"] [data-opt-id="' + id + '"] [data-opt-btn]');
      const draft = document.querySelector("[data-sa-input]");
      draft.value = "practice work";
      draft.dispatchEvent("input");
      click('[data-mode-choice="exam"]');
      click("[data-exam-submit]");
      click("[data-confirm-exam-submit]");
      click("[data-copy-feedback]");
      const fb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb.includes("本轮首次独立对=0"), fb);
      assert.match(fb, /q-conditions.*prior_practice_work=true/);
      assert.match(fb, /q-derive.*prior_practice_work=true/);
      click("[data-retry-missed]");
      click("[data-exam-submit]");
      click("[data-confirm-exam-submit]");
      click("[data-copy-feedback]");
      click("[data-exit-retry]");
      assert.strictEqual(document.querySelector("[data-feedback-textarea]").value, "");
      assert.ok(document.querySelector("[data-feedback-export]").hidden);
    });
  },

  flashcards_only_can_flip_with_exam_default() {
    runScenario(({ document }) => {
      document.querySelector('[data-fc-flip]').click();
      assert.strictEqual(document.querySelector('[data-fc-back]').hidden, false);
    });
  },

  paused_exam_locks_flashcards_and_reports_resumed_timer() {
    runScenario(({ document, tickIntervals }) => {
      document.querySelector('[data-mode-choice="exam"]').click();
      const flashcards = document.querySelector('[data-studio-tab="flashcards"]');
      assert.strictEqual(flashcards.disabled, true);
      flashcards.click();
      document.querySelector('[data-fc-flip]').click();
      assert.strictEqual(document.querySelector('[data-fc-back]').hidden, true);
      assert.strictEqual(document.body.dataset.studio, "quiz");
      const timer = document.querySelector('[data-timer-toggle]');
      timer.click();
      tickIntervals(10);
      timer.click();
      tickIntervals(90);
      assert.match(document.querySelector('[data-exam-banner]').textContent, /暂停/);
      timer.click();
      assert.match(document.querySelector('[data-exam-banner]').textContent, /已恢复计时/);
      tickIntervals(3);
      document.querySelector('[data-qid="q-decay-const"] [data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector('[data-exam-submit]').click();
      document.querySelector('[data-confirm-exam-submit]').click();
      document.querySelector('[data-copy-feedback]').click();
      assert.match(document.querySelector('[data-feedback-textarea]').value, /计时状态：曾暂停计时/);
      assert.strictEqual(flashcards.disabled, false);
    });
  },

  exam_consistency() {
    runScenario(({ document }) => {
      document.querySelector('[data-mode-choice="exam"]').click();
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      const q2 = document.querySelector('[data-qid="q-conditions"]');
      const q3 = document.querySelector('[data-qid="q-derive"]');

      assert.strictEqual(document.body.dataset.mode, "exam");
      assert.strictEqual(q3.querySelector("[data-reveal-sa]").hidden, true, "Reveal button hidden during active exam");
      assert.strictEqual(q3.querySelector("[data-exam-sa-note]").hidden, false, "Exam note visible on short answer");

      q3.querySelector("[data-reveal-sa]").click();
      assert.strictEqual(q3.querySelector("[data-sa-reveal]").hidden, true);

      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      const saInput = q3.querySelector("[data-sa-input]");
      saInput.value = "分离变量后定积分";
      saInput.dispatchEvent("input");

      document.querySelector("[data-exam-submit]").click();
      const confirmBanner = document.querySelector("[data-exam-confirm]");
      assert.strictEqual(confirmBanner.hidden, false, "Inline confirmation required when Q2 is blank");
      assert.ok(confirmBanner.textContent.includes("第 2 题"));

      document.querySelector("[data-confirm-exam-submit]").click();
      assert.strictEqual(saInput.readOnly, true, "Q3 draft must be readOnly after submit");
      assert.strictEqual(q3.querySelector("[data-sa-reveal]").hidden, false, "Q3 solution must open on submit");
      assert.strictEqual(q3.querySelector("[data-q-explain]").hidden, false, "Q3 explain must open on submit");
      assert.strictEqual(q2.querySelector('[data-opt-id="A"]').dataset.locked, "true", "Blank Q2 must be locked");
      assert.strictEqual(q2.querySelector('[data-opt-id="A"] [data-opt-btn]').disabled, true);
      q2.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      assert.strictEqual(q2.querySelector('[data-opt-id="A"] [data-opt-btn]').getAttribute("aria-pressed"), "false");
    });
  },
  retry_missed_preserves_unflagged_and_history() {
    runScenario(({ document }) => {
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      const q2 = document.querySelector('[data-qid="q-conditions"]');
      const q3 = document.querySelector('[data-qid="q-derive"]');

      q1.querySelector('[data-opt-id="B"] [data-opt-btn]').click();
      assert.strictEqual(q1.querySelector('[data-flag-btn]').getAttribute("aria-pressed"), "false");

      q2.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      q2.querySelector('[data-opt-id="B"] [data-opt-btn]').click();
      q2.querySelector("[data-submit-multi]").click();

      const saInput = q3.querySelector("[data-sa-input]");
      saInput.value = "写了分离变量";
      saInput.dispatchEvent("input");
      q3.querySelector("[data-reveal-sa]").click();
      q3.querySelector('[data-self-eval="partial"]').click();

      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-retry-missed]").click();

      const visibleNav = document.querySelectorAll("[data-nav-qid]").filter(p => !p.hidden).map(p => p.dataset.navQid);
      assert.deepStrictEqual(visibleNav, ["q-decay-const", "q-derive"], "Unflagged wrong Q1 and partial Q3 must remain in retry queue");
      assert.strictEqual(document.querySelector("[data-retry-banner]").hidden, false);
      assert.strictEqual(q1.querySelector("[data-retry-history]").hidden, false);

      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-copy-feedback]").click();
      const feedback = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(feedback.includes("reproduction=true"), "Retry correct should mark reproduction=true");
      assert.ok(feedback.includes("first_attempt=(attempted=true, assistance=none, grading=auto, outcome=incorrect, 误区：混淆衰变常数与半衰期)"), "First attempt error and misconception must survive retry");
    });
  },
  honest_evidence_export() {
    runScenario(({ document }) => {
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      const q3 = document.querySelector('[data-qid="q-derive"]');

      q3.querySelector("[data-reveal-sa]").click();
      assert.strictEqual(q3.querySelector('[data-self-eval="correct"]').disabled, true);
      assert.strictEqual(q3.querySelector('[data-self-eval="partial"]').disabled, true);
      assert.strictEqual(q3.querySelector("[data-sa-unattempted-note]").hidden, false);
      q3.querySelector('[data-self-eval="correct"]').click();

      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-copy-feedback]").click();
      const blankFeedback = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(
        blankFeedback.includes("[q-derive] (指数衰减) | attempted=false | assistance=solution | solution_viewed=true | grading=none | outcome=not_attempted"),
        "Blank SA peek must export attempted=false and assistance=solution: " + blankFeedback
      );

      document.getElementById("reset-progress").click();
      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      const saInput = q3.querySelector("[data-sa-input]");
      saInput.value = "dN/N = -lambda dt，积分边界 0 到 t";
      saInput.dispatchEvent("input");
      q3.querySelector("[data-reveal-sa]").click();
      const kpChecks = q3.querySelectorAll("[data-kp-check]");
      kpChecks[0].checked = true;
      kpChecks[0].dispatchEvent("change");
      q3.querySelector('[data-self-eval="correct"]').click();

      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-copy-feedback]").click();
      const realFeedback = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(realFeedback.includes("[q-decay-const] (指数衰减) | attempted=true | assistance=none | solution_viewed=true | grading=auto | outcome=correct"));
      assert.ok(realFeedback.includes("[q-derive] (指数衰减) | attempted=true | assistance=none | solution_viewed=true | grading=self_eval | outcome=correct | key_points=1/2"));
    });
  },
  copy_structured_math() {
    runScenario(({ document }) => {
      const q = document.querySelector('[data-qid="q-decay-const"]');
      q.querySelector('[data-opt-id="B"] [data-opt-btn]').click();
      q.querySelector("[data-copy-tutor-prompt]").click();
      assert.ok(q.querySelector("[data-tutor-fallback]").value.includes("½v²"));
      document.querySelector('[data-studio-tab="flashcards"]').click();
      const fc = document.querySelector('[data-fc-card]');
      fc.querySelector('[data-fc-flip]').click();
      fc.querySelector('[data-fc-tutor-prompt]').click();
      assert.ok(fc.querySelector('[data-fc-tutor-fallback]').value.includes("½v²"));
    });
  },
  tutor_prompt_and_empty_filter() {
    runScenario(({ document }) => {
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      q1.querySelector('[data-opt-id="B"] [data-opt-btn]').click();
      q1.querySelector("[data-copy-tutor-prompt]").click();
      const prompt = q1.querySelector("[data-tutor-fallback]").value;
      assert.ok(prompt.includes("请用 course-study"));
      assert.ok(prompt.includes("混淆衰变常数与半衰期"));

      document.querySelector('[data-status-filter="unanswered"]').click();
      const topicSel = document.querySelector("[data-topic-filter]");
      topicSel.value = "模型条件";
      topicSel.dispatchEvent("change");
      assert.strictEqual(document.querySelector("[data-quiz-empty]").hidden, true);
      const q2 = document.querySelector('[data-qid="q-conditions"]');
      q2.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      q2.querySelector('[data-opt-id="B"] [data-opt-btn]').click();
      q2.querySelector("[data-submit-multi]").click();
      assert.strictEqual(document.querySelector("[data-quiz-empty]").hidden, false, "Empty filter state should appear");
      document.querySelector("[data-clear-filters]").click();
      assert.strictEqual(document.querySelector("[data-quiz-empty]").hidden, true, "Clear filters button restores questions");
    });
  },
  uncertain_confidence_tracking() {
    runScenario(({ document }) => {
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      q1.querySelector("[data-uncertain-btn]").click();
      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      assert.ok(q1.querySelector("[data-q-verdict]").textContent.includes("不稳/猜测"));

      document.querySelector("[data-open-summary]").click();
      const cells = document.querySelectorAll(".stat-cell");
      assert.strictEqual(cells[0].querySelector(".stat-value").textContent, "0", "Uncertain correct must not count as solid independent");
      assert.strictEqual(cells[1].querySelector(".stat-value").textContent, "1", "Uncertain correct moves into assisted/uncertain bucket");

      document.querySelector("[data-copy-feedback]").click();
      const feedback = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(feedback.includes("confidence=uncertain"), "Export must tag confidence=uncertain");

      document.querySelector("[data-retry-missed]").click();
      const visibleNav = document.querySelectorAll("[data-nav-qid]").filter(p => !p.hidden).map(p => p.dataset.navQid);
      assert.deepStrictEqual(visibleNav, ["q-decay-const"], "Uncertain question must be included in retry queue");
      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-copy-feedback]").click();
      const retryFeedback = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(retryFeedback.includes("confidence=uncertain"), "First attempt uncertain tag must persist in retry feedback");
    });
  },
  flashcard_review_filter_no_skip() {
    runScenario(({ document }) => {
      document.querySelector('[data-studio-tab="flashcards"]').click();
      document.querySelector('[data-fc-filter="review"]').click();
      const cards = document.querySelectorAll("[data-fc-card]");
      assert.strictEqual(cards.length, 3);
      assert.strictEqual(cards[0].hidden, false);

      cards[0].querySelector('[data-fc-mark="known"]').click();
      assert.strictEqual(cards[0].hidden, true, "Marked known card should leave review queue");
      assert.strictEqual(cards[1].hidden, false, "Next card fc-2 must appear without skipping to fc-3");
      assert.strictEqual(cards[2].hidden, true);
    });
  },
  practice_to_exam_prelocked_notice() {
    runScenario(({ document }) => {
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      const q2 = document.querySelector('[data-qid="q-conditions"]');
      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector('[data-mode-choice="exam"]').click();
      assert.strictEqual(q1.querySelector("[data-exam-prelocked-note]").hidden, false, "Prelocked note visible in exam mode for already-revealed Q1");
      assert.strictEqual(q1.querySelector('[data-opt-id="A"]').dataset.locked, "true");
      assert.strictEqual(q2.querySelector("[data-exam-prelocked-note]").hidden, true);
      assert.strictEqual(q2.querySelector('[data-opt-id="A"] [data-opt-btn]').disabled, false);
    });
  },
  print_worksheet_mode_toggles_cleanly() {
    runScenario(({ document, windowObj, getPrintCallMode }) => {
      document.getElementById("print-worksheet").click();
      assert.strictEqual(getPrintCallMode(), "worksheet");
      windowObj.dispatchEvent("afterprint");
      assert.strictEqual(document.body.dataset.printMode, undefined);
      document.getElementById("print-quiz").click();
      assert.strictEqual(getPrintCallMode(), "solutions");
    });
  },
  feedback_uses_answered_denominator_and_next_step() {
    runScenario(({ document }) => {
      const q = document.querySelector('[data-qid="q-decay-const"]');
      q.querySelector('[data-opt-id="B"] [data-opt-btn]').click();
      document.querySelector("[data-open-summary]").click();
      const text = document.querySelector("[data-topic-breakdown]").textContent;
      assert.ok(text.includes("0/1 首次独立对") && text.includes("未作答") && !text.includes("0/2"), text);
      const note = document.querySelector("[data-summary-note]").textContent;
      assert.ok(note.includes("第 1 题"), note);
      const jump = document.querySelector("[data-review-correction]");
      assert.strictEqual(jump.hidden, false);
      jump.click();
      assert.strictEqual(q.hidden, false);
      assert.strictEqual(document.getElementById("diagnostic-summary").hidden, true);
      document.querySelector('[data-mode-choice="exam"]').click();
      document.querySelector("[data-open-summary]").click();
      assert.ok(jump.hidden && !jump.dataset.targetId && !jump.textContent.includes("第 1 题"));
    });
  },
  retry_reproduction_not_counted_as_independent() {
    runScenario(({ document }) => {
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      q1.querySelector('[data-opt-id="B"] [data-opt-btn]').click();
      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-retry-missed]").click();

      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-open-summary]").click();

      assert.strictEqual(
        document.querySelector('[data-stat-kind="first_independent_auto"] .stat-value').textContent,
        "0",
        "Retry reproduction must NOT count as first independent correct"
      );
      assert.strictEqual(
        document.querySelector('[data-stat-kind="reproduction_correct"] .stat-value').textContent,
        "1",
        "Retry reproduction must count in reproduction_correct"
      );
      const topicText = document.querySelector("[data-topic-breakdown]").textContent;
      assert.ok(topicText.includes("0/1 首次独立对"), "Topic row should show 0/1 首次独立对: " + topicText);
      assert.ok(topicText.includes("1 重练对"), "Topic row should show 1 重练对: " + topicText);

      document.querySelector("[data-copy-feedback]").click();
      const feedback = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(feedback.includes("本轮首次独立对=0"), feedback);
      assert.ok(feedback.includes("看解析后重练对=1"), feedback);
      assert.ok(feedback.includes("reproduction=true"), feedback);
      assert.ok(feedback.includes("first_attempt=("), feedback);
    });
  },
  practice_to_exam_zero_attempts_not_counted_as_independent() {
    runScenario(({ document }) => {
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector('[data-mode-choice="exam"]').click();

      document.querySelector("[data-exam-submit]").click();
      const confirmBanner = document.querySelector("[data-exam-confirm]");
      assert.strictEqual(confirmBanner.hidden, false);
      assert.ok(confirmBanner.textContent.includes("先前练习已锁定"), confirmBanner.textContent);
      document.querySelector("[data-confirm-exam-submit]").click();

      assert.strictEqual(
        document.querySelector('[data-stat-kind="first_independent_auto"] .stat-value').textContent,
        "0",
        "Prior practice answer must NOT count in current exam independent correct"
      );
      assert.strictEqual(
        document.querySelector('[data-stat-kind="prior_practice"] .stat-value').textContent,
        "1",
        "Prior practice answer must be isolated in prior_practice"
      );
      assert.strictEqual(
        document.querySelector('[data-stat-kind="unattempted"] .stat-value').textContent,
        "2",
        "Remaining 2 exam questions should count as unattempted"
      );
      assert.strictEqual(q1.querySelector("[data-exam-prelocked-note]").hidden, false);

      const topicText = document.querySelector("[data-topic-breakdown]").textContent;
      assert.ok(topicText.includes("1 未作答或未提交"), topicText);
      assert.ok(!topicText.includes("0/1 首次独立对"), topicText);
      assert.ok(topicText.includes("1 先前练习锁定"), topicText);

      document.querySelector("[data-copy-feedback]").click();
      const feedback = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(feedback.includes("本轮首次独立对=0"), feedback);
      assert.ok(feedback.includes("先前练习锁定（不计本轮）=1"), feedback);
      assert.ok(feedback.includes("prior_practice_locked=true"), feedback);
      assert.ok(feedback.includes("counted_in_current_exam=false"), feedback);
    });
  },
  self_eval_correct_separated_from_auto_independent() {
    runScenario(({ document }) => {
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      const q3 = document.querySelector('[data-qid="q-derive"]');
      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      const saInput = q3.querySelector("[data-sa-input]");
      saInput.value = "分离变量并利用初始条件确定积分边界";
      saInput.dispatchEvent("input");
      q3.querySelector("[data-reveal-sa]").click();
      q3.querySelector('[data-self-eval="correct"]').click();

      document.querySelector("[data-open-summary]").click();
      assert.strictEqual(
        document.querySelector('[data-stat-kind="first_independent_auto"] .stat-value').textContent,
        "1"
      );
      assert.strictEqual(
        document.querySelector('[data-stat-kind="self_eval_correct"] .stat-value').textContent,
        "1"
      );
      const topicText = document.querySelector("[data-topic-breakdown]").textContent;
      assert.ok(topicText.includes("1/2 首次独立对"), topicText);
      assert.ok(topicText.includes("1 自评对"), topicText);

      document.querySelector("[data-copy-feedback]").click();
      const feedback = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(feedback.includes("本轮首次独立对=1 | 自评对=1"), feedback);
    });
  },

  revision_isolates_old_attempts_and_exports_version() {
    const sharedStorage = new Map();
    let v1Version = "";
    let v2Version = "";

    // 1) Initial attempt on v1: answer q-decay-const with A (correct in v1).
    runPage(payload.tree, payload.script, sharedStorage, ({ document }) => {
      v1Version = document.body.dataset.quizVersion;
      assert.ok(v1Version && v1Version.length === 12, "Missing v1 version");
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      q1.querySelector('.opt-item[data-opt-id="A"] [data-opt-btn]').click();
      assert.strictEqual(q1.querySelector("[data-q-verdict]").textContent, "独立答对");
      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-copy-feedback]").click();
      const fb1 = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb1.includes("quiz_version=" + v1Version), fb1);
    });

    // 2) Refresh same v1: progress must resume seamlessly.
    runPage(payload.tree, payload.script, sharedStorage, ({ document }) => {
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      assert.strictEqual(q1.querySelector('.opt-item[data-opt-id="A"]').dataset.judge, "correct");
      assert.strictEqual(q1.querySelector('.opt-item[data-opt-id="A"] [data-opt-btn]').disabled, true);
      assert.strictEqual(q1.querySelector("[data-q-verdict]").textContent, "独立答对");
    });

    // 3) Open revised v2 (same course, unit, qid; changed stem & B is now correct):
    //    must NOT lock onto v1's selection A or re-grade A as wrong!
    runPage(payload.revisedTree, payload.revisedScript, sharedStorage, ({ document }) => {
      v2Version = document.body.dataset.quizVersion;
      assert.ok(v2Version && v2Version.length === 12, "Missing v2 version");
      assert.notStrictEqual(v1Version, v2Version);
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      assert.strictEqual(q1.querySelector("[data-q-explain]").hidden, true);
      assert.strictEqual(q1.querySelector('.opt-item[data-opt-id="A"] [data-opt-btn]').disabled, false);
      assert.strictEqual(q1.querySelector('.opt-item[data-opt-id="A"]').dataset.judge, undefined);

      // Answering B (correct in v2) yields independent correct and exports v2 version.
      q1.querySelector('.opt-item[data-opt-id="B"] [data-opt-btn]').click();
      assert.strictEqual(q1.querySelector("[data-q-verdict]").textContent, "独立答对");
      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-copy-feedback]").click();
      const fb2 = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb2.includes("quiz_version=" + v2Version), fb2);
      assert.ok(!fb2.includes("quiz_version=" + v1Version), fb2);
    });

    // 4) Re-opening v1 still preserves v1's original selection A independently.
    runPage(payload.tree, payload.script, sharedStorage, ({ document }) => {
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      assert.strictEqual(q1.querySelector('.opt-item[data-opt-id="A"]').dataset.judge, "correct");
      assert.strictEqual(q1.querySelector("[data-q-verdict]").textContent, "独立答对");
    });
  },

  modifier_shortcuts_and_clean_reset() {
    runScenario(({ document, getClearIntervalCalls }) => {
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      // Cmd+F / Ctrl+G / Cmd+H / Cmd+1 must NOT hijack browser shortcuts into flag/uncertain/hint/answer.
      document.dispatchDocEvent("keydown", { key: "f", metaKey: true });
      document.dispatchDocEvent("keydown", { key: "g", ctrlKey: true });
      document.dispatchDocEvent("keydown", { key: "h", metaKey: true });
      document.dispatchDocEvent("keydown", { key: "1", metaKey: true });
      assert.strictEqual(q1.querySelector("[data-flag-btn]").getAttribute("aria-pressed"), "false");
      assert.strictEqual(q1.querySelector("[data-uncertain-btn]").getAttribute("aria-pressed"), "false");
      assert.strictEqual(q1.querySelector("[data-hint-btn]").getAttribute("aria-expanded"), "false");
      assert.strictEqual(q1.querySelector("[data-q-explain]").hidden, true);

      // Start timer, answer Q1, open feedback export, flip flashcard, then click reset.
      const timerBtn = document.querySelector("[data-timer-toggle]");
      timerBtn.click();
      assert.strictEqual(timerBtn.getAttribute("aria-pressed"), "true");
      q1.querySelector('.opt-item[data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-copy-feedback]").click();
      assert.strictEqual(document.querySelector("[data-feedback-export]").hidden, false);

      const fcFlip = document.querySelector("[data-fc-flip]");
      fcFlip.click();
      assert.strictEqual(document.querySelector("[data-fc-back]").hidden, false);

      document.getElementById("reset-progress").click();
      assert.ok(getClearIntervalCalls() >= 1, "Reset must stop running timer");
      assert.strictEqual(timerBtn.getAttribute("aria-pressed"), "false");
      assert.strictEqual(document.querySelector("[data-feedback-export]").hidden, true);
      assert.strictEqual(document.querySelector("[data-feedback-textarea]").value, "");
      assert.strictEqual(document.querySelector("[data-fc-back]").hidden, true, "Reset must refold flashcards");
    });
  },

  timer_persists_paused_across_refresh() {
    const sharedStorage = new Map();
    runPage(payload.tree, payload.script, sharedStorage, ({ document, tickIntervals }) => {
      const display = document.querySelector("[data-timer-display]");
      assert.strictEqual(display.textContent, "15:00");
      document.querySelector("[data-timer-toggle]").click();
      tickIntervals(5);
      assert.strictEqual(display.textContent, "14:55");
    });

    // Reload same version: timer restores 14:55 paused and exports accurate elapsed time (00:05).
    runPage(payload.tree, payload.script, sharedStorage, ({ document }) => {
      const toggle = document.querySelector("[data-timer-toggle]");
      const display = document.querySelector("[data-timer-display]");
      assert.strictEqual(display.textContent, "14:55");
      assert.strictEqual(toggle.getAttribute("aria-pressed"), "false");
      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-copy-feedback]").click();
      const fb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb.includes("计时用时：00:05"), fb);
    });

    // Revised version starts fresh at 15:00 without inheriting v1's remaining timer.
    runPage(payload.revisedTree, payload.revisedScript, sharedStorage, ({ document }) => {
      assert.strictEqual(document.querySelector("[data-timer-display]").textContent, "15:00");
    });
  },

  exam_timer_zero_prompts_immediately_and_persists_across_refresh() {
    const sharedStorage = new Map();
    runPage(payload.tree, payload.script, sharedStorage, ({ document, tickIntervals }) => {
      document.querySelector('[data-mode-choice="exam"]').click();
      const toggle = document.querySelector("[data-timer-toggle]");
      const display = document.querySelector("[data-timer-display]");
      const confirmBox = document.querySelector("[data-exam-confirm]");
      const confirmText = document.querySelector("[data-exam-confirm-text]");
      const banner = document.querySelector("[data-exam-banner]");

      assert.strictEqual(display.textContent, "01:00");
      toggle.click();
      tickIntervals(59);
      assert.strictEqual(display.textContent, "00:01");
      assert.strictEqual(confirmBox.hidden, true, "Must not prompt before hitting 00:00");
      assert.ok(banner.textContent.includes("模考进行中"), banner.textContent);

      // Exact 60th tick hits 00:00 and immediately stops timer, updates banner, and shows submit prompt.
      tickIntervals(1);
      assert.strictEqual(display.textContent, "00:00");
      assert.strictEqual(toggle.getAttribute("aria-pressed"), "false");
      assert.strictEqual(confirmBox.hidden, false, "Submit prompt must appear immediately on reaching 00:00");
      assert.ok(confirmText.textContent.includes("倒计时已结束"), confirmText.textContent);
      assert.ok(banner.textContent.includes("模考倒计时已结束"), banner.textContent);
      assert.ok(!banner.textContent.includes("模考进行中"), banner.textContent);
    });

    // Reloading an unsubmitted timed-out exam restores 00:00 with submit prompt & timed-out banner visible.
    runPage(payload.tree, payload.script, sharedStorage, ({ document }) => {
      const toggle = document.querySelector("[data-timer-toggle]");
      const display = document.querySelector("[data-timer-display]");
      const confirmBox = document.querySelector("[data-exam-confirm]");
      const banner = document.querySelector("[data-exam-banner]");
      assert.strictEqual(display.textContent, "00:00");
      assert.strictEqual(toggle.getAttribute("aria-pressed"), "false");
      assert.strictEqual(confirmBox.hidden, false, "Reload at 00:00 unsubmitted exam must re-show submit prompt");
      assert.ok(banner.textContent.includes("模考倒计时已结束"), banner.textContent);
      assert.ok(!banner.textContent.includes("模考进行中"), banner.textContent);

      // Clicking timer pill at 00:00 must not resume counting; it keeps prompt visible.
      toggle.click();
      assert.strictEqual(toggle.getAttribute("aria-pressed"), "false");
      assert.strictEqual(confirmBox.hidden, false);

      // Submitting locks the exam and dismisses the timeout prompt permanently.
      document.querySelector("[data-confirm-exam-submit]").click();
      assert.strictEqual(confirmBox.hidden, true);
      assert.ok(banner.textContent.includes("模考已交卷并锁定"), banner.textContent);
    });

    // Reloading after submission must NOT re-show timeout submit prompt.
    runPage(payload.tree, payload.script, sharedStorage, ({ document }) => {
      assert.strictEqual(document.querySelector("[data-exam-confirm]").hidden, true);
      assert.ok(document.querySelector("[data-exam-banner]").textContent.includes("模考已交卷并锁定"));
    });
  },

  ability_hidden_until_reveal_and_topic_hidden_in_active_exam() {
    runPage(payload.tree, payload.script, new Map(), ({ document }) => {
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      const ability = q1.querySelector("[data-q-ability]");
      const topic = q1.querySelector("[data-q-topic]");
      assert.ok(ability, "Expected q-ability tag in fixture");
      assert.ok(topic, "Expected q-topic tag in fixture");

      // Practice mode before answering: ability is hidden (no spoiler), topic is visible.
      assert.strictEqual(ability.hidden, true, "Ability tag must be hidden before reveal");
      assert.strictEqual(topic.hidden, false, "Topic tag stays visible in practice mode");

      // Switch to active exam mode before answering: BOTH ability and topic are hidden.
      document.querySelector('[data-mode-choice="exam"]').click();
      assert.strictEqual(ability.hidden, true, "Ability tag must stay hidden in active exam");
      assert.strictEqual(topic.hidden, true, "Topic tag must be hidden in active exam");

      // Submit exam: both ability and topic reveal for post-exam review.
      document.querySelector("[data-exam-submit]").click();
      document.querySelector("[data-confirm-exam-submit]").click();
      assert.strictEqual(ability.hidden, false, "Ability tag reveals after exam submission");
      assert.strictEqual(topic.hidden, false, "Topic tag reveals after exam submission");
    });

    // Practice mode: ability reveals once single-choice question is answered.
    runPage(payload.tree, payload.script, new Map(), ({ document }) => {
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      const ability = q1.querySelector("[data-q-ability]");
      assert.strictEqual(ability.hidden, true);
      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      assert.strictEqual(ability.hidden, false, "Ability tag reveals after checking in practice mode");
    });
  },

  exam_locks_solution_print_and_topic_filter_until_submit() {
    runPage(payload.tree, payload.script, new Map(), ({ document, windowObj, getPrintCallMode }) => {
      const printBtn = document.getElementById("print-quiz");
      const topicFilter = document.querySelector("[data-topic-filter]");

      // Practice mode starts unlocked.
      assert.strictEqual(document.body.dataset.examActive, "false");
      assert.strictEqual(printBtn.disabled, false);
      assert.strictEqual(topicFilter.disabled, false);

      // Apply a topic filter in practice mode.
      topicFilter.value = "指数衰减";
      topicFilter.dispatchEvent("change");
      assert.strictEqual(topicFilter.value, "指数衰减");

      // Switch to active unsubmitted exam: solution print & topic filter lock and filter resets to all.
      document.querySelector('[data-mode-choice="exam"]').click();
      assert.strictEqual(document.body.dataset.examActive, "true");
      assert.strictEqual(printBtn.disabled, true, "Solution print button must be disabled in active exam");
      assert.strictEqual(topicFilter.disabled, true, "Topic filter must be disabled in active exam");
      assert.strictEqual(topicFilter.value, "all", "Topic filter must reset to all on entering active exam");
      const visibleNavInExam = document.querySelectorAll("[data-nav-qid]").filter(p => !p.hidden);
      assert.strictEqual(visibleNavInExam.length, 3, "All questions must remain visible in active exam");

      // Defense-in-depth: even programmatic click on #print-quiz during active exam forces worksheet mode.
      printBtn.disabled = false;
      printBtn.click();
      assert.strictEqual(getPrintCallMode(), "worksheet", "Active exam print must never leak solutions");
      windowObj.dispatchEvent("afterprint");

      // Switching back to practice re-enables both controls.
      document.querySelector('[data-mode-choice="practice"]').click();
      assert.strictEqual(document.body.dataset.examActive, "false");
      assert.strictEqual(printBtn.disabled, false);
      assert.strictEqual(topicFilter.disabled, false);

      // Re-enter exam and submit -> controls unlock and solution print works normally.
      document.querySelector('[data-mode-choice="exam"]').click();
      assert.strictEqual(printBtn.disabled, true);
      assert.strictEqual(topicFilter.disabled, true);
      document.querySelector("[data-exam-submit]").click();
      document.querySelector("[data-confirm-exam-submit]").click();
      assert.strictEqual(document.body.dataset.examActive, "false");
      assert.strictEqual(printBtn.disabled, false, "Solution print unlocks after exam submission");
      assert.strictEqual(topicFilter.disabled, false, "Topic filter unlocks after exam submission");
      printBtn.click();
      assert.strictEqual(getPrintCallMode(), "solutions");
    });
  },

  exam_soft_timer_overtime_continuation_tracks_and_exports_honestly() {
    // Subcase A: hit 00:00 -> click cancel ("继续作答") -> answer Q1 -> persist across reload -> submit -> overtime exported.
    const sharedStorage = new Map();
    runPage(payload.tree, payload.script, sharedStorage, ({ document, tickIntervals }) => {
      document.querySelector('[data-mode-choice="exam"]').click();
      document.querySelector("[data-timer-toggle]").click();
      tickIntervals(60);
      assert.strictEqual(document.querySelector("[data-timer-display]").textContent, "00:00");
      assert.strictEqual(document.querySelector("[data-exam-confirm]").hidden, false);

      // Choose to continue answering after timeout.
      document.querySelector("[data-cancel-exam-submit]").click();
      assert.strictEqual(document.querySelector("[data-exam-confirm]").hidden, true);
      const banner = document.querySelector("[data-exam-banner]");
      assert.ok(banner.textContent.includes("已超时继续作答"), banner.textContent);

      // Answer Q1 while overtime.
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
    });

    // Reload: overtime state persists, then submit and verify exported feedback status.
    runPage(payload.tree, payload.script, sharedStorage, ({ document }) => {
      assert.ok(document.querySelector("[data-exam-banner]").textContent.includes("已超时继续作答"));
      document.querySelector("[data-exam-submit]").click();
      document.querySelector("[data-confirm-exam-submit]").click();
      document.querySelector("[data-copy-feedback]").click();
      const fb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb.includes("计时用时：01:00"), fb);
      assert.ok(fb.includes("计时状态：已超时继续作答（限时 01:00）"), fb);
      assert.ok(fb.includes("quiz_version="), fb);

      // Reset clears overtime state cleanly.
      document.getElementById("reset-progress").click();
      assert.strictEqual(document.querySelector("[data-timer-display]").textContent, "01:00");
    });

    // Subcase B: on-time submission exports 限时内作答.
    runPage(payload.tree, payload.script, new Map(), ({ document, tickIntervals }) => {
      document.querySelector('[data-mode-choice="exam"]').click();
      document.querySelector("[data-timer-toggle]").click();
      tickIntervals(10);
      document.querySelector('[data-qid="q-decay-const"] [data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-exam-submit]").click();
      document.querySelector("[data-confirm-exam-submit]").click();
      document.querySelector("[data-copy-feedback]").click();
      const fb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb.includes("计时用时：00:10"), fb);
      assert.ok(fb.includes("计时状态：限时内作答（限时 01:00）"), fb);
    });

    // Subcase C: immediate submission at 00:00 (without continuing) exports 到达限时.
    runPage(payload.tree, payload.script, new Map(), ({ document, tickIntervals }) => {
      document.querySelector('[data-mode-choice="exam"]').click();
      document.querySelector("[data-timer-toggle]").click();
      tickIntervals(60);
      document.querySelector("[data-confirm-exam-submit]").click();
      document.querySelector("[data-copy-feedback]").click();
      const fb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb.includes("计时用时：01:00"), fb);
      assert.ok(fb.includes("计时状态：到达限时（限时 01:00）"), fb);
    });
  },

  exam_mode_switch_solution_print_and_presubmit_summary_locks() {
    // 1) Pre-submit exam summary shows ONLY progress (no topics, misconceptions, or feedback export).
    // 2) Switching to practice -> printing solutions -> returning to exam -> answering & submitting
    //    must NEVER count as first_independent_auto!
    const sharedStorage = new Map();
    runPage(payload.tree, payload.script, sharedStorage, ({ document, windowObj, getPrintCallMode }) => {
      document.querySelector('[data-mode-choice="exam"]').click();
      assert.strictEqual(document.querySelector("[data-open-summary]").textContent, "查看答题进度");

      document.querySelector("[data-open-summary]").click();
      assert.strictEqual(document.querySelector("[data-summary-title]").textContent, "模考答题进度");
      assert.strictEqual(document.querySelector("[data-summary-cols]").hidden, true, "Topic/misconception columns must stay hidden before exam submit");
      assert.strictEqual(document.querySelector("[data-topic-breakdown]").textContent, "", "Topic breakdown must be empty before exam submit");
      assert.strictEqual(document.querySelector("[data-copy-feedback]").hidden, true, "Feedback export button must be hidden before exam submit");
      assert.strictEqual(document.querySelector("[data-summary-exam-lock-notice]").hidden, false, "Pre-submit lock notice must be shown");

      // Defense in depth: programmatic click on copy-feedback during active exam exports nothing.
      document.querySelector("[data-copy-feedback]").click();
      assert.strictEqual(document.querySelector("[data-feedback-textarea]").value, "");
      document.querySelector("[data-close-summary]").click();

      // Switch to practice, print solutions, then switch back to exam.
      document.querySelector('[data-mode-choice="practice"]').click();
      document.getElementById("print-quiz").click();
      assert.strictEqual(getPrintCallMode(), "solutions");
      windowObj.dispatchEvent("afterprint");

      document.querySelector('[data-mode-choice="exam"]').click();
      const banner = document.querySelector("[data-exam-banner]");
      assert.ok(banner.textContent.includes("打印解析版"), banner.textContent);

      // Answer Q1 correctly and submit exam.
      document.querySelector('[data-qid="q-decay-const"] [data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-exam-submit]").click();
      document.querySelector("[data-confirm-exam-submit]").click();

      // Summary unlocks post-submit, and Q1 is counted in assisted_or_partial (NOT first_independent_auto, NOT false retry!).
      assert.strictEqual(document.querySelector("[data-summary-cols]").hidden, false);
      assert.strictEqual(document.querySelector('[data-stat-kind="first_independent_auto"] .stat-value').textContent, "0");
      assert.strictEqual(document.querySelector('[data-stat-kind="assisted_or_partial"] .stat-value').textContent, "1");
      assert.strictEqual(document.querySelector('[data-stat-kind="reproduction_correct"]'), null, "First attempt after print preview must not claim retry");

      document.querySelector("[data-copy-feedback]").click();
      const fb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb.includes("解析接触记录：已触发打印解析版"), fb);
      assert.ok(fb.includes("本轮首次独立对=0"), fb);
      assert.ok(fb.includes("看解析后重练对=0"), fb);
      assert.ok(fb.includes("assistance=print_preview"), fb);
      assert.ok(fb.includes("solution_exposed=print_possible"), fb);
      assert.ok(!fb.includes("reproduction=true"), "First attempt without retry must NOT emit reproduction=true: " + fb);
    });

    // Reload preserves solution-print exposure cleanly.
    runPage(payload.tree, payload.script, sharedStorage, ({ document }) => {
      document.querySelector("[data-open-summary]").click();
      assert.strictEqual(document.querySelector('[data-stat-kind="first_independent_auto"] .stat-value').textContent, "0");
      assert.strictEqual(document.querySelector('[data-stat-kind="assisted_or_partial"] .stat-value').textContent, "1");
    });

    // 3) Honest attempt finished BEFORE solution print stays independent; questions unanswered at print time do not.
    runPage(payload.tree, payload.script, new Map(), ({ document, windowObj }) => {
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      document.getElementById("print-quiz").click();
      windowObj.dispatchEvent("afterprint");

      const q2 = document.querySelector('[data-qid="q-conditions"]');
      q2.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      q2.querySelector('[data-opt-id="B"] [data-opt-btn]').click();
      q2.querySelector("[data-submit-multi]").click();

      document.querySelector("[data-open-summary]").click();
      assert.strictEqual(document.querySelector('[data-stat-kind="first_independent_auto"] .stat-value').textContent, "1");
      assert.strictEqual(document.querySelector('[data-stat-kind="assisted_or_partial"] .stat-value').textContent, "1");
    });
  },

  exam_mode_switch_interruption_timer_topics_and_neutral_codes() {
    // 1) Timed exam -> 10s elapsed -> switch to practice -> return to exam -> answer & submit:
    //    timer stays paused at 00:50 with warning, export must NOT claim 限时内作答 or first_independent_auto!
    runPage(payload.tree, payload.script, new Map(), ({ document, tickIntervals }) => {
      document.querySelector('[data-mode-choice="exam"]').click();
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      assert.strictEqual(q1.querySelector("[data-q-paper-code]").textContent, "[Q01]");
      assert.strictEqual(q1.querySelector("[data-q-id-tag]").hidden, true, "Internal spoiler ID must stay hidden before reveal");

      document.querySelector("[data-timer-toggle]").click();
      tickIntervals(10);
      assert.strictEqual(document.querySelector("[data-timer-display]").textContent, "00:50");

      // Leave exam to practice -> pauses timer and marks examInterrupted.
      document.querySelector('[data-mode-choice="practice"]').click();
      assert.strictEqual(document.querySelector("[data-timer-toggle]").getAttribute("aria-pressed"), "false");

      // Return to exam -> banner shows interrupted/paused warning; answer Q1 & submit.
      document.querySelector('[data-mode-choice="exam"]').click();
      const banner = document.querySelector("[data-exam-banner]");
      assert.ok(banner.textContent.includes("切回练习模式中断"), banner.textContent);
      assert.ok(banner.textContent.includes("00:50"), banner.textContent);

      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-exam-submit]").click();
      document.querySelector("[data-confirm-exam-submit]").click();

      assert.strictEqual(q1.querySelector("[data-q-id-tag]").hidden, false, "Internal ID reveals after exam submit");
      assert.strictEqual(document.querySelector('[data-stat-kind="first_independent_auto"] .stat-value').textContent, "0");
      assert.strictEqual(document.querySelector('[data-stat-kind="assisted_or_partial"] .stat-value').textContent, "1");

      document.querySelector("[data-copy-feedback]").click();
      const fb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb.includes("模考连续性与接触记录：曾切至练习模式中断"), fb);
      assert.ok(fb.includes("计时状态：模考曾中断"), fb);
      assert.ok(!fb.includes("计时状态：限时内作答"), fb);
      assert.ok(fb.includes("exam_interrupted=true"), fb);
    });

    // 2) Opening summary in practice (seeing topic distribution) then taking exam must NOT count as independent.
    runPage(payload.tree, payload.script, new Map(), ({ document }) => {
      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-close-summary]").click();
      document.querySelector('[data-mode-choice="exam"]').click();
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-exam-submit]").click();
      document.querySelector("[data-confirm-exam-submit]").click();

      assert.strictEqual(document.querySelector('[data-stat-kind="first_independent_auto"] .stat-value').textContent, "0");
      document.querySelector("[data-copy-feedback]").click();
      const fb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb.includes("查看主题分布"), fb);
      assert.ok(fb.includes("topics_exposed=true"), fb);
    });
  },

  print_preview_separates_self_eval_and_preserves_first_attempt_exposure_on_retry() {
    // 1) Print solutions -> short-answer self-eval correct (NO retry):
    //    must count in self_eval_correct (1), NOT reproduction_correct, and NO reproduction=true!
    runPage(payload.tree, payload.script, new Map(), ({ document, windowObj }) => {
      document.getElementById("print-quiz").click();
      windowObj.dispatchEvent("afterprint");

      const q3 = document.querySelector('[data-qid="q-derive"]');
      const ta = q3.querySelector("[data-sa-input]");
      ta.value = "分离变量后从 0 到 t 积分";
      ta.dispatchEvent("input");
      q3.querySelector("[data-reveal-sa]").click();
      q3.querySelector('[data-self-eval="correct"]').click();

      document.querySelector("[data-open-summary]").click();
      assert.strictEqual(document.querySelector('[data-stat-kind="self_eval_correct"] .stat-value').textContent, "1");
      assert.strictEqual(document.querySelector('[data-stat-kind="reproduction_correct"]'), null);

      document.querySelector("[data-copy-feedback]").click();
      const fb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb.includes("自评对=1"), fb);
      assert.ok(fb.includes("看解析后重练对=0"), fb);
      assert.ok(fb.includes("assistance=print_preview"), fb);
      assert.ok(fb.includes("grading=self_eval"), fb);
      assert.ok(fb.includes("solution_exposed=print_possible"), fb);
      assert.ok(!fb.includes("reproduction=true"), fb);
    });

    // 2) Print solutions -> Q1 wrong on 1st attempt -> retry -> Q1 right:
    //    first_attempt MUST preserve assistance=print_preview and solution_exposed=print_possible!
    runPage(payload.tree, payload.script, new Map(), ({ document, windowObj }) => {
      document.getElementById("print-quiz").click();
      windowObj.dispatchEvent("afterprint");

      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      q1.querySelector('[data-opt-id="B"] [data-opt-btn]').click();
      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-retry-missed]").click();
      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-open-summary]").click();

      assert.strictEqual(document.querySelector('[data-stat-kind="first_independent_auto"] .stat-value').textContent, "0");
      assert.strictEqual(document.querySelector('[data-stat-kind="reproduction_correct"] .stat-value').textContent, "1");

      document.querySelector("[data-copy-feedback]").click();
      const fb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb.includes("retry_count=1"), fb);
      assert.ok(fb.includes("reproduction=true"), fb);
      assert.ok(fb.includes("first_attempt=(attempted=true, assistance=print_preview, grading=auto, outcome=incorrect, solution_exposed=print_possible"), fb);
    });
  },

  exam_manual_pause_flashcards_and_retry_exit_integrity() {
    // 1) Manual timer pause in exam disqualifies first_independent_auto and includes 限时 in status.
    runPage(payload.tree, payload.script, new Map(), ({ document, tickIntervals }) => {
      document.querySelector('[data-mode-choice="exam"]').click();
      const timer = document.querySelector("[data-timer-toggle]");
      assert.strictEqual(document.querySelector("[data-timer-cue]").textContent, "计时");
      timer.click();
      assert.strictEqual(document.querySelector("[data-timer-cue]").textContent, "暂停");
      tickIntervals(5);
      timer.click(); // manual pause
      assert.strictEqual(document.querySelector("[data-timer-cue]").textContent, "继续");
      timer.click(); // resume
      tickIntervals(3);
      document.querySelector('[data-qid="q-decay-const"] [data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-exam-submit]").click();
      document.querySelector("[data-confirm-exam-submit]").click();
      assert.strictEqual(document.querySelector('[data-stat-kind="first_independent_auto"] .stat-value').textContent, "0");
      assert.strictEqual(document.querySelector('[data-stat-kind="assisted_or_partial"] .stat-value').textContent, "1");
      document.querySelector("[data-copy-feedback]").click();
      const fb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb.includes("计时状态：曾暂停计时"), fb);
      assert.ok(fb.includes("限时 01:00"), fb);
      assert.ok(fb.includes("timer_paused=true"), fb);
      // Entering retry-missed and exiting back to full exam must keep 曾暂停计时 in header (not flip to 限时内作答).
      document.querySelector("[data-retry-missed]").click();
      document.querySelector("[data-exit-retry]").click();
      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-copy-feedback]").click();
      const fbAfterExit = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fbAfterExit.includes("计时状态：曾暂停计时"), fbAfterExit);
      assert.ok(!fbAfterExit.includes("计时状态：限时内作答"), fbAfterExit);
    });

    // 2) Viewing flashcard back before entering exam marks flashcards_viewed=true and disqualifies independent auto.
    runPage(payload.tree, payload.script, new Map(), ({ document }) => {
      document.querySelector('[data-studio-tab="flashcards"]').click();
      document.querySelector("[data-fc-flip]").click();
      document.querySelector('[data-studio-tab="quiz"]').click();
      document.querySelector('[data-mode-choice="exam"]').click();
      document.querySelector('[data-qid="q-decay-const"] [data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-exam-submit]").click();
      document.querySelector("[data-confirm-exam-submit]").click();
      assert.strictEqual(document.querySelector('[data-stat-kind="first_independent_auto"] .stat-value').textContent, "0");
      document.querySelector("[data-copy-feedback]").click();
      const fb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb.includes("翻看同套记忆闪卡"), fb);
      assert.ok(fb.includes("flashcards_viewed=true"), fb);
    });

    // 3) Exam submit -> retry-missed -> exit-retry restores examSubmitted=true cleanly (no zombie cards).
    runPage(payload.tree, payload.script, new Map(), ({ document }) => {
      document.querySelector('[data-mode-choice="exam"]').click();
      document.querySelector('[data-qid="q-decay-const"] [data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector('[data-qid="q-conditions"] [data-opt-id="C"] [data-opt-btn]').click();
      document.querySelector("[data-exam-submit]").click();
      document.querySelector("[data-confirm-exam-submit]").click();
      assert.strictEqual(document.body.dataset.examActive, "false");
      document.querySelector("[data-retry-missed]").click();
      assert.strictEqual(document.querySelector("[data-retry-banner]").hidden, false);
      document.querySelector("[data-exit-retry]").click();
      assert.strictEqual(document.body.dataset.examActive, "false", "Exiting retry must restore submitted exam state");
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      assert.strictEqual(q1.querySelector("[data-q-explain]").hidden, false, "Q1 explanation must remain revealed after exit-retry");
      assert.strictEqual(document.getElementById("print-quiz").disabled, false, "Controls must stay unlocked after exit-retry");
    });
  },

  retry_all_preserves_reproduction_scope_tally_print_draft_and_space_focus() {
    runPage(payload.tree, payload.script, new Map(), ({ document, windowObj, getPrintCallMode }) => {
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      const q2 = document.querySelector('[data-qid="q-conditions"]');
      const q3 = document.querySelector('[data-qid="q-derive"]');

      // Answer Q1 wrong, Q2 right, Q3 self-eval right -> retry-missed contains ONLY Q1.
      q1.querySelector('[data-opt-id="B"] [data-opt-btn]').click();
      q2.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      q2.querySelector('[data-opt-id="B"] [data-opt-btn]').click();
      q2.querySelector("[data-submit-multi]").click();
      const sa = q3.querySelector("[data-sa-input]");
      sa.value = "我的草稿步骤";
      sa.dispatchEvent("input");
      q3.querySelector("[data-reveal-sa]").click();
      q3.querySelector('[data-self-eval="correct"]').click();

      // Worksheet print hides typed draft during print and restores on afterprint.
      document.getElementById("print-worksheet").click();
      assert.strictEqual(getPrintCallMode(), "worksheet");
      assert.strictEqual(sa.value, "", "Short-answer draft must be cleared during worksheet print");
      windowObj.dispatchEvent("afterprint");
      assert.strictEqual(sa.value, "我的草稿步骤", "Short-answer draft must restore after worksheet print");

      // Retry-missed -> feedback header tally matches scoped retry queue (1 question, not 3).
      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-retry-missed]").click();
      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-copy-feedback]").click();
      const scopedFb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(scopedFb.includes("错题重练子集（共 1 / 3 题"), scopedFb);
      assert.ok(scopedFb.includes("看解析后重练对=1"), scopedFb);
      assert.ok(scopedFb.includes("本轮首次独立对=0"), scopedFb);
      assert.strictEqual((scopedFb.match(/^- \d+\. \[/gm) || []).length, 1, scopedFb);
      document.querySelector("[data-close-summary]").click();

      // Retry-all preserves firstAttempt and retryCount so answering Q1 right stays reproduction=true.
      document.querySelector("[data-retry-all]").click();
      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-open-summary]").click();
      assert.strictEqual(document.querySelector('[data-stat-kind="first_independent_auto"] .stat-value').textContent, "0");
      assert.strictEqual(document.querySelector('[data-stat-kind="reproduction_correct"] .stat-value').textContent, "1");
      document.querySelector("[data-copy-feedback]").click();
      const retryAllFb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(retryAllFb.includes("reproduction=true"), retryAllFb);
      assert.ok(retryAllFb.includes("first_attempt=(attempted=true"), retryAllFb);
      document.querySelector("[data-close-summary]").click();

      // Space on focused button in flashcards does not hijack flip.
      document.querySelector('[data-studio-tab="flashcards"]').click();
      const hintBtn = document.querySelector("[data-fc-hint-btn]");
      hintBtn.focus();
      assert.strictEqual(document.activeElement, hintBtn);
      document.dispatchDocEvent("keydown", { key: " " });
      assert.strictEqual(document.querySelector("[data-fc-back]").hidden, true, "Space on focused button must not flip flashcard");
    });
  },

  exam_locks_header_note_link_and_tracks_practice_note_exposure() {
    // 1) Active exam locks the header chapter-note link and blocks clicks; submission unlocks it.
    runPage(payload.tree, payload.script, new Map(), ({ document }) => {
      const noteLink = document.querySelector("[data-header-note-link]");
      assert.ok(noteLink, "Header note link must have data-header-note-link");
      assert.strictEqual(noteLink.getAttribute("aria-disabled"), null);

      document.querySelector('[data-mode-choice="exam"]').click();
      assert.strictEqual(noteLink.getAttribute("aria-disabled"), "true", "Active exam must lock header note link");
      assert.strictEqual(noteLink.getAttribute("tabindex"), "-1");
      const ev = noteLink.dispatchEvent("click");
      assert.strictEqual(ev.defaultPrevented, true, "Clicking locked header note link in active exam must be prevented");

      document.querySelector("[data-exam-submit]").click();
      document.querySelector("[data-confirm-exam-submit]").click();
      assert.strictEqual(noteLink.getAttribute("aria-disabled"), null, "Submitting exam unlocks header note link");
    });

    // 2) Opening header note link in practice before switching to exam records notes_opened=true and disqualifies independent auto.
    runPage(payload.tree, payload.script, new Map(), ({ document }) => {
      const noteLink = document.querySelector("[data-header-note-link]");
      const ev = noteLink.dispatchEvent("click");
      assert.strictEqual(ev.defaultPrevented, false);

      document.querySelector('[data-mode-choice="exam"]').click();
      assert.ok(document.querySelector("[data-exam-banner]").textContent.includes("打开对应章节笔记"));
      document.querySelector('[data-qid="q-decay-const"] [data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-exam-submit]").click();
      document.querySelector("[data-confirm-exam-submit]").click();
      assert.strictEqual(document.querySelector('[data-stat-kind="first_independent_auto"] .stat-value').textContent, "0");
      assert.strictEqual(document.querySelector('[data-stat-kind="assisted_or_partial"] .stat-value').textContent, "1");
      const verdict = document.querySelector('[data-qid="q-decay-const"] [data-q-verdict]');
      assert.strictEqual(verdict.dataset.tone, "warn", "Card verdict must match non-independent notesOpened evidence");
      assert.ok(verdict.textContent.includes("笔记"), verdict.textContent);
      document.querySelector("[data-copy-feedback]").click();
      const fb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb.includes("交卷前曾打开对应章节笔记"), fb);
      assert.ok(fb.includes("notes_opened=true"), fb);
      // Closing summary clears and hides the exported feedback textarea so stale text cannot linger.
      document.querySelector("[data-close-summary]").click();
      assert.strictEqual(document.querySelector("[data-feedback-export]").hidden, true);
      assert.strictEqual(document.querySelector("[data-feedback-textarea]").value, "");
    });
  },
  retry_missed_clears_transient_panels_and_preserves_zero_retry_for_unattempted_flag() {
    runPage(payload.tree, payload.script, new Map(), ({ document }) => {
      // Star Q1 without attempting it, attempt Q2 wrong, open tutor fallback & summary feedback export.
      document.querySelector('[data-qid="q-decay-const"] [data-flag-btn]').click();
      document.querySelector('[data-qid="q-conditions"] [data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector('[data-qid="q-conditions"] [data-submit-multi]').click();
      document.querySelector('[data-qid="q-conditions"] [data-copy-tutor-prompt]').click();
      assert.strictEqual(document.querySelector('[data-qid="q-conditions"] [data-tutor-fallback]').hidden, false);

      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-copy-feedback]").click();
      assert.strictEqual(document.querySelector("[data-feedback-export]").hidden, false);

      document.querySelector("[data-retry-missed]").click();
      assert.strictEqual(document.querySelector("[data-feedback-export]").hidden, true);
      assert.strictEqual(document.querySelector('[data-qid="q-conditions"] [data-tutor-fallback]').hidden, true);

      // Now answer Q1 (previously starred but never attempted) cleanly: retry_count must stay 0 (absent from export).
      document.querySelector('[data-qid="q-decay-const"] [data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-copy-feedback]").click();
      const fb = document.querySelector("[data-feedback-textarea]").value;
      const q1Line = fb.split("\n").find(l => l.includes("[q-decay-const]")) || "";
      assert.ok(q1Line.includes("outcome=correct"), q1Line);
      assert.ok(!q1Line.includes("retry_count="), "Never-attempted starred question must not get bogus retry_count: " + q1Line);
    });
  },

  audit_fixes_filters_retry_exposure_and_timer_guards() {
    // 1) "未答" filter does not hide multi_select / short_answer mid-input in practice or exam mode.
    runPage(payload.tree, payload.script, new Map(), ({ document }) => {
      document.querySelector('[data-status-filter="unanswered"]').click();
      const q2 = document.querySelector('[data-qid="q-conditions"]');
      const q3 = document.querySelector('[data-type="short_answer"]');
      document.querySelector('[data-nav-qid="q-conditions"]').click();
      q2.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      assert.strictEqual(q2.hidden, false, "Multi-select must stay visible before submit under unanswered filter");
      document.querySelector(`[data-nav-qid="${q3.dataset.qid}"]`).click();
      const ta = q3.querySelector("[data-sa-input]");
      ta.value = "N";
      ta.dispatchEvent("input");
      assert.strictEqual(q3.hidden, false, "Short-answer must stay visible while typing under unanswered filter");

      // 2-option single_choice answered correctly still exposes "展开其余选项分析".
      document.querySelector('[data-status-filter="all"]').click();
      document.querySelector('[data-nav-qid="q-decay-const"]').click();
      const q1 = document.querySelector('[data-qid="q-decay-const"]');
      q1.querySelector('[data-opt-id="A"] [data-opt-btn]').click();
      assert.strictEqual(q1.querySelector("[data-extra-rationales]").hidden, false, "2-option single_choice must expose distractor rationale button");
    });

    // 2) restartQuiz(false) preserves flashcardsViewed/notesOpened/solutionsPrinted and repeated resets don't inflate retryCount.
    runPage(payload.tree, payload.script, new Map(), ({ document, windowObj }) => {
      document.querySelector('[data-studio-tab="flashcards"]').click();
      document.querySelector("[data-fc-flip]").click();
      document.querySelector('[data-studio-tab="quiz"]').click();
      document.getElementById("print-quiz").click();
      windowObj.dispatchEvent("afterprint");
      document.getElementById("reset-progress").click();
      document.getElementById("reset-progress").click();
      document.querySelector('[data-qid="q-decay-const"] [data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-open-summary]").click();
      assert.strictEqual(document.querySelector('[data-stat-kind="first_independent_auto"] .stat-value').textContent, "0");
      document.querySelector("[data-copy-feedback]").click();
      const fb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb.includes("解析接触记录：已触发打印解析版"), fb);
      assert.ok(fb.includes("flashcards_viewed=true"), fb);
      assert.ok(!fb.includes("retry_count="), "Unrevealed resets must not inflate retry_count: " + fb);
    });

    // 3) Active exam hides & blocks [data-retry-all]; practice paused timer resets cleanly on entering exam;
    //    locked exam disables timer toggle; retry-missed exit restores submitted exam overtime/timer.
    runPage(payload.tree, payload.script, new Map(), ({ document, tickIntervals }) => {
      document.querySelector("[data-timer-toggle]").click();
      tickIntervals(5);
      document.querySelector("[data-timer-toggle]").click();
      assert.strictEqual(document.querySelector("[data-timer-display]").textContent, "00:55");
      document.querySelector('[data-mode-choice="exam"]').click();
      assert.strictEqual(document.querySelector("[data-timer-display]").textContent, "01:00", "Practice timer must reset when entering fresh exam");
      document.querySelector("[data-open-summary]").click();
      assert.strictEqual(document.querySelector("[data-retry-all]").hidden, true, "retry-all must be hidden during active exam");
      document.querySelector("[data-close-summary]").click();

      // Run exam to timeout, continue overtime, miss Q1, submit, enter retry-missed, exit back -> overtime preserved.
      document.querySelector("[data-timer-toggle]").click();
      tickIntervals(60);
      document.querySelector("[data-cancel-exam-submit]").click();
      document.querySelector('[data-qid="q-decay-const"] [data-opt-id="B"] [data-opt-btn]').click();
      document.querySelector("[data-exam-submit]").click();
      document.querySelector("[data-confirm-exam-submit]").click();
      assert.strictEqual(document.querySelector("[data-timer-toggle]").disabled, true, "Timer must lock after exam submit");
      document.querySelector("[data-retry-missed]").click();
      document.querySelector("[data-exit-retry]").click();
      document.querySelector("[data-open-summary]").click();
      document.querySelector("[data-copy-feedback]").click();
      const fb = document.querySelector("[data-feedback-textarea]").value;
      assert.ok(fb.includes("已超时继续作答"), "Exiting retry-missed must restore submitted exam overtime state: " + fb);
    });

    // 4) exam -> practice -> exam before starting marks practiceTopicsViewed and never says obsolete 清空进度.
    runPage(payload.tree, payload.script, new Map(), ({ document }) => {
      document.querySelector('[data-mode-choice="exam"]').click();
      document.querySelector('[data-mode-choice="practice"]').click();
      document.querySelector('[data-mode-choice="exam"]').click();
      document.querySelector('[data-qid="q-decay-const"] [data-opt-id="A"] [data-opt-btn]').click();
      document.querySelector("[data-exam-submit]").click();
      document.querySelector("[data-confirm-exam-submit]").click();
      assert.strictEqual(document.querySelector('[data-stat-kind="first_independent_auto"] .stat-value').textContent, "0");
      document.querySelector("[data-copy-feedback]").click();
      assert.ok(document.querySelector("[data-feedback-textarea]").value.includes("topics_exposed=true"));
    });
  },
};

assert.ok(scenarios[scenario], "Unknown scenario: " + scenario);
scenarios[scenario]();
console.log("PASSED:" + scenario);
"""


@unittest.skipIf(NODE is None, 'Node.js runtime required to verify embedded quiz behavior')
class QuizBehaviorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            cls.html = quiz.render(quiz_fixture(), Path(folder))
        cls.parsed = DomTreeBuilder(cls.html)

    def _run_js_scenario(self, name, html_override=None, revised_html=None):
        parsed = DomTreeBuilder(html_override) if html_override is not None else self.parsed
        payload = {'tree': parsed.root, 'script': parsed.scripts[0]}
        if revised_html is not None:
            revised_parsed = DomTreeBuilder(revised_html)
            payload['revisedTree'] = revised_parsed.root
            payload['revisedScript'] = revised_parsed.scripts[0]
        body = json.dumps(payload, ensure_ascii=False)
        harness_path = str(ROOT / 'tests' / '_dom_harness.js')
        proc = subprocess.run([NODE, '-e', JS_HARNESS, name, harness_path], input=body, text=True, capture_output=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn(f'PASSED:{name}', proc.stdout)

    def test_feedback_uses_answered_denominator_and_next_step(self):
        self._run_js_scenario('feedback_uses_answered_denominator_and_next_step')

    def test_reset_vs_erase_after_reload(self):
        self._run_js_scenario('reset_preserves_exposure_and_erase_is_unknown')

    def test_abandon_retry_after_reload(self):
        self._run_js_scenario('abandon_retry_after_reload')

    def test_aid_history_and_unsubmitted_practice(self):
        self._run_js_scenario('aid_history_and_unsubmitted_practice')

    def test_csp_hash_matches_embedded_quiz_script(self):
        self.assertEqual(len(self.parsed.scripts), 1)
        expected_hash = base64.b64encode(hashlib.sha256(self.parsed.scripts[0].encode('utf-8')).digest()).decode()
        self.assertIn(f"script-src 'sha256-{expected_hash}'", self.parsed.csp)

    def test_exam_mode_consistency_and_locking(self):
        self._run_js_scenario('exam_consistency')

    def test_retry_missed_preserves_unflagged_wrong_and_first_attempt_history(self):
        self._run_js_scenario('retry_missed_preserves_unflagged_and_history')

    def test_honest_evidence_export_for_blank_peek_and_self_eval(self):
        self._run_js_scenario('honest_evidence_export')

    def test_math_in_prompts_and_flashcards(self):
        data = quiz_fixture()
        stem = '<p>' + '推导。' * 50 + '<math><mfrac><mn>1</mn><mn>2</mn></mfrac><msup><mi>v</mi><mn>2</mn></msup></math></p>'
        data['questions'][0]['prompt_html'] = data['flashcards'][0]['front_html'] = stem
        self._run_js_scenario('copy_structured_math', quiz.render(data, ROOT))

    def test_followup_tutor_prompt_and_empty_filter_state(self):
        self._run_js_scenario('tutor_prompt_and_empty_filter')

    def test_uncertain_guess_not_counted_as_independent_and_in_retry(self):
        self._run_js_scenario('uncertain_confidence_tracking')

    def test_flashcard_review_filter_no_skip(self):
        import copy
        data = copy.deepcopy(quiz_fixture())
        data['flashcards'] = [
            dict(data['flashcards'][0], id='fc-1', front_html='<p>Card 1</p>'),
            dict(data['flashcards'][0], id='fc-2', front_html='<p>Card 2</p>'),
            dict(data['flashcards'][0], id='fc-3', front_html='<p>Card 3</p>'),
        ]
        with tempfile.TemporaryDirectory() as folder:
            html = quiz.render(data, Path(folder))
        self._run_js_scenario('flashcard_review_filter_no_skip', html)

    def test_practice_to_exam_switch_shows_prelocked_notice(self):
        self._run_js_scenario('practice_to_exam_prelocked_notice')

    def test_print_worksheet_mode_toggles_cleanly(self):
        self._run_js_scenario('print_worksheet_mode_toggles_cleanly')

    def test_retry_reproduction_not_counted_as_independent(self):
        self._run_js_scenario('retry_reproduction_not_counted_as_independent')

    def test_practice_to_exam_zero_attempts_not_counted_as_independent(self):
        self._run_js_scenario('practice_to_exam_zero_attempts_not_counted_as_independent')

    def test_self_eval_correct_separated_from_auto_independent(self):
        self._run_js_scenario('self_eval_correct_separated_from_auto_independent')

    def test_quiz_revision_isolates_old_attempts_and_exports_content_version(self):
        import copy
        revised = copy.deepcopy(quiz_fixture())
        revised['questions'][0]['prompt_html'] = '<p>改版题干：选出半衰期定义对应的一项。</p>'
        revised['questions'][0]['options'][0]['correct'] = False
        revised['questions'][0]['options'][1]['correct'] = True
        with tempfile.TemporaryDirectory() as folder:
            revised_html = quiz.render(revised, Path(folder))
        self._run_js_scenario('revision_isolates_old_attempts_and_exports_version', revised_html=revised_html)

    def test_modifier_shortcuts_ignored_and_reset_stops_timer_and_folds_panels(self):
        self._run_js_scenario('modifier_shortcuts_and_clean_reset')

    def test_timer_persists_paused_across_refresh_and_isolates_on_revision(self):
        import copy
        revised = copy.deepcopy(quiz_fixture())
        revised['questions'][0]['prompt_html'] = '<p>改版题干用于验证计时器版本隔离。</p>'
        with tempfile.TemporaryDirectory() as folder:
            revised_html = quiz.render(revised, Path(folder))
        self._run_js_scenario('timer_persists_paused_across_refresh', revised_html=revised_html)

    def test_exam_timer_zero_prompts_immediately_and_persists_across_refresh(self):
        import copy
        short_exam = copy.deepcopy(quiz_fixture())
        short_exam['time_limit_minutes'] = 1
        with tempfile.TemporaryDirectory() as folder:
            short_html = quiz.render(short_exam, Path(folder))
        self._run_js_scenario('exam_timer_zero_prompts_immediately_and_persists_across_refresh', html_override=short_html)

    def test_ability_hidden_until_reveal_and_topic_hidden_in_active_exam(self):
        self._run_js_scenario('ability_hidden_until_reveal_and_topic_hidden_in_active_exam')

    def test_exam_locks_solution_print_and_topic_filter_until_submit(self):
        self._run_js_scenario('exam_locks_solution_print_and_topic_filter_until_submit')

    def test_exam_soft_timer_overtime_continuation_tracks_and_exports_honestly(self):
        import copy
        short_exam = copy.deepcopy(quiz_fixture())
        short_exam['time_limit_minutes'] = 1
        with tempfile.TemporaryDirectory() as folder:
            short_html = quiz.render(short_exam, Path(folder))
        self._run_js_scenario('exam_soft_timer_overtime_continuation_tracks_and_exports_honestly', html_override=short_html)

    def test_exam_mode_switch_solution_print_and_presubmit_summary_locks(self):
        self._run_js_scenario('exam_mode_switch_solution_print_and_presubmit_summary_locks')

    def test_exam_mode_switch_interruption_timer_topics_and_neutral_codes(self):
        import copy
        short_exam = copy.deepcopy(quiz_fixture())
        short_exam['time_limit_minutes'] = 1
        with tempfile.TemporaryDirectory() as folder:
            short_html = quiz.render(short_exam, Path(folder))
        self._run_js_scenario('exam_mode_switch_interruption_timer_topics_and_neutral_codes', html_override=short_html)

    def test_print_preview_separates_self_eval_and_preserves_first_attempt_exposure_on_retry(self):
        self._run_js_scenario('print_preview_separates_self_eval_and_preserves_first_attempt_exposure_on_retry')


    def test_flashcards_only_can_flip_with_exam_default(self):
        fixture = quiz_fixture()
        fixture.update(questions=[], mode_default='exam')
        with tempfile.TemporaryDirectory() as folder:
            html = quiz.render(fixture, Path(folder))
        self._run_js_scenario('flashcards_only_can_flip_with_exam_default', html_override=html)

    def test_paused_exam_locks_flashcards_and_reports_resumed_timer(self):
        self._run_js_scenario('paused_exam_locks_flashcards_and_reports_resumed_timer')

    def test_exam_manual_pause_flashcards_and_retry_exit_integrity(self):
        import copy
        short_exam = copy.deepcopy(quiz_fixture())
        short_exam['time_limit_minutes'] = 1
        with tempfile.TemporaryDirectory() as folder:
            short_html = quiz.render(short_exam, Path(folder))
        self._run_js_scenario('exam_manual_pause_flashcards_and_retry_exit_integrity', html_override=short_html)

    def test_retry_all_preserves_reproduction_scope_tally_print_draft_and_space_focus(self):
        self._run_js_scenario('retry_all_preserves_reproduction_scope_tally_print_draft_and_space_focus')

    def test_exam_locks_header_note_link_and_tracks_practice_note_exposure(self):
        self._run_js_scenario('exam_locks_header_note_link_and_tracks_practice_note_exposure')

    def test_retry_missed_clears_transient_panels_and_avoids_bogus_retry_count(self):
        self._run_js_scenario('retry_missed_clears_transient_panels_and_preserves_zero_retry_for_unattempted_flag')

    def test_audit_fixes_filters_retry_exposure_and_timer_guards(self):
        import copy
        short_exam = copy.deepcopy(quiz_fixture())
        short_exam['time_limit_minutes'] = 1
        with tempfile.TemporaryDirectory() as folder:
            short_html = quiz.render(short_exam, Path(folder))
        self._run_js_scenario('audit_fixes_filters_retry_exposure_and_timer_guards', html_override=short_html)


if __name__ == '__main__':
    unittest.main(verbosity=2)
