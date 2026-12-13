(() => {
  "use strict";

  const body = document.body;
  const storageKey = body.dataset.storageKey || "quiz-studio-default";
  const quizVersion = body.dataset.quizVersion || "";
  const themeBtn = document.getElementById("theme-toggle");
  const printBtn = document.getElementById("print-quiz");
  const printWorksheetBtn = document.getElementById("print-worksheet");
  const resetBtn = document.getElementById("reset-progress");

  let storageUnavailable = false;
  function readStorage(key) {
    try { return window.localStorage.getItem(key); } catch { storageUnavailable = true; return null; }
  }
  function writeStorage(key, value) {
    try {
      window.localStorage.setItem(key, value);
      return true;
    } catch {
      storageUnavailable = true;
      return false;
    }
  }
  function removeStorage(key) {
    try { window.localStorage.removeItem(key); } catch { /* Ignore restricted storage. */ }
  }

  function applyTheme(theme) {
    if (theme === "dark" || theme === "light") {
      document.documentElement.dataset.theme = theme;
      writeStorage("botanical-studio-theme", theme);
    } else {
      delete document.documentElement.dataset.theme;
    }
    const isDark = document.documentElement.dataset.theme === "dark" ||
      (!document.documentElement.dataset.theme && window.matchMedia("(prefers-color-scheme: dark)").matches);
    if (themeBtn) {
      themeBtn.setAttribute("aria-pressed", String(isDark));
      const label = themeBtn.querySelector("span");
      if (label) label.textContent = isDark ? "浅色模式" : "深色模式";
    }
  }

  applyTheme(readStorage("botanical-studio-theme"));
  themeBtn?.addEventListener("click", () => {
    const isDark = document.documentElement.dataset.theme === "dark" ||
      (!document.documentElement.dataset.theme && window.matchMedia("(prefers-color-scheme: dark)").matches);
    applyTheme(isDark ? "light" : "dark");
  });
  let printDraftStash = null;
  let printDetailsStash = null;

  function preparePrintDOM() {
    if (body.dataset.printMode === "worksheet" || isExamActive()) {
      if (!printDraftStash) {
        printDraftStash = new Map();
        document.querySelectorAll("[data-sa-input]").forEach(ta => {
          printDraftStash.set(ta, ta.value);
          ta.value = "";
        });
      }
    } else if (!printDetailsStash) {
      printDetailsStash = new Map();
      document.querySelectorAll("details.citation-box").forEach(det => {
        printDetailsStash.set(det, det.open);
        det.open = true;
      });
    }
  }

  function restorePrintDOM() {
    delete body.dataset.printMode;
    if (printDraftStash) {
      printDraftStash.forEach((val, ta) => { ta.value = val; });
      printDraftStash = null;
    }
    if (printDetailsStash) {
      printDetailsStash.forEach((wasOpen, det) => { det.open = wasOpen; });
      printDetailsStash = null;
    }
  }

  printBtn?.addEventListener("click", () => {
    if (isExamActive()) {
      body.dataset.printMode = "worksheet";
    } else {
      delete body.dataset.printMode;
      recordSolutionPrintExposure();
    }
    preparePrintDOM();
    window.print();
  });
  printWorksheetBtn?.addEventListener("click", () => {
    body.dataset.printMode = "worksheet";
    preparePrintDOM();
    window.print();
  });
  window.addEventListener?.("beforeprint", () => {
    if (!isExamActive() && body.dataset.printMode !== "worksheet") {
      recordSolutionPrintExposure();
    }
    preparePrintDOM();
  });
  window.addEventListener?.("afterprint", restorePrintDOM);
  window.matchMedia?.("print")?.addEventListener?.("change", event => {
    if (!event.matches) restorePrintDOM();
  });

  const cards = [...document.querySelectorAll("[data-question-card]")];
  const container = document.getElementById("questions-container");
  const quizStage = document.getElementById("quiz-stage");
  const fcStage = document.getElementById("flashcards-stage");
  const studioTabs = [...document.querySelectorAll("[data-studio-tab]")];
  const modeButtons = [...document.querySelectorAll("[data-mode-choice]")];
  const layoutButtons = [...document.querySelectorAll("[data-layout-choice]")];
  const shuffleQuizBtn = document.querySelector("[data-shuffle-quiz]");
  const examSubmitBtn = document.querySelector("[data-exam-submit]");
  const openSummaryBtn = document.querySelector("[data-open-summary]");
  const reviewCorrection = document.querySelector("[data-review-correction]");
  const closeSummaryBtn = document.querySelector("[data-close-summary]");
  const summaryPanel = document.getElementById("diagnostic-summary");
  const summaryToast = document.querySelector("[data-summary-toast]");
  const focusFooter = document.querySelector("[data-focus-footer]");
  const prevQBtn = document.querySelector("[data-prev-q]");
  const nextQBtn = document.querySelector("[data-next-q]");
  const topicFilter = document.querySelector("[data-topic-filter]");
  const statusButtons = [...document.querySelectorAll("[data-status-filter]")];
  const navGrid = document.querySelector("[data-nav-grid]");
  const progressText = document.querySelector("[data-progress-text]");
  const progressFill = document.querySelector("[data-progress-fill]");
  const timerToggle = document.querySelector("[data-timer-toggle]");
  const timerDisplay = document.querySelector("[data-timer-display]");
  const timerCue = document.querySelector("[data-timer-cue]");
  const examBanner = document.querySelector("[data-exam-banner]");
  const retryBanner = document.querySelector("[data-retry-banner]");
  const retryBannerText = document.querySelector("[data-retry-banner-text]");
  const exitRetryBtn = document.querySelector("[data-exit-retry]");
  const examConfirm = document.querySelector("[data-exam-confirm]");
  const examConfirmText = document.querySelector("[data-exam-confirm-text]");
  const confirmExamBtn = document.querySelector("[data-confirm-exam-submit]");
  const cancelExamBtn = document.querySelector("[data-cancel-exam-submit]");
  const quizEmpty = document.querySelector("[data-quiz-empty]");
  const clearFiltersBtn = document.querySelector("[data-clear-filters]");
  const headerNoteLink = document.querySelector("[data-header-note-link]");

  const initialTimerSeconds = timerToggle ? Number(timerToggle.dataset.minutes || 0) * 60 : 0;
  let timerSeconds = initialTimerSeconds;
  let timerHandle = 0;

  const state = {
    studio: body.dataset.studio || (cards.length ? "quiz" : "flashcards"),
    mode: body.dataset.mode || "practice",
    layout: body.dataset.layout || "focus",
    examSubmitted: false,
    examPriorSubmitted: false,
    examPriorTimerPaused: false,
    examPriorTimerSeconds: null,
    examPriorOvertimeContinued: false,
    overtimeContinued: false,
    solutionsPrinted: false,
    examInterrupted: false,
    examTimerPaused: false,
    practiceTopicsViewed: false,
    flashcardsViewed: false,
    notesOpened: false,
    topic: "all",
    status: "all",
    retryQueue: [],
    retryOriginals: {},
    currentId: cards[0]?.dataset.qid || "",
    questions: {},
    fcIndex: 0,
    fcFilter: "all",
    flashcards: {},
  };

  function defaultQState() {
    return {
      selected: [],
      submitted: false,
      attempted: false,
      hintsShown: 0,
      flagged: false,
      uncertain: false,
      draft: "",
      solutionViewed: false,
      exposedViaPrint: false,
      examInterrupted: false,
      timerPaused: false,
      topicsExposed: false,
      flashcardsViewed: false,
      notesOpened: false,
      grading: "none",
      selfEval: "",
      outcome: "",
      checkedKeyPoints: [],
      firstAttempt: null,
      retryCount: 0,
      answeredInMode: "",
    };
  }

  function normalizeQState(raw) {
    const base = defaultQState();
    if (!raw || typeof raw !== "object") return base;
    return {
      ...base,
      ...raw,
      selected: Array.isArray(raw.selected) ? raw.selected : [],
      checkedKeyPoints: Array.isArray(raw.checkedKeyPoints) ? raw.checkedKeyPoints : [],
      attempted: Boolean(raw.attempted),
      submitted: Boolean(raw.submitted),
      solutionViewed: Boolean(raw.solutionViewed),
      exposedViaPrint: Boolean(raw.exposedViaPrint),
      examInterrupted: Boolean(raw.examInterrupted),
      timerPaused: Boolean(raw.timerPaused),
      topicsExposed: Boolean(raw.topicsExposed),
      flashcardsViewed: Boolean(raw.flashcardsViewed),
      notesOpened: Boolean(raw.notesOpened),
      practiceStarted: Boolean(raw.practiceStarted),
      flagged: Boolean(raw.flagged),
      uncertain: Boolean(raw.uncertain),
      hintsShown: Number(raw.hintsShown) || 0,
      retryCount: Number(raw.retryCount) || 0,
      draft: typeof raw.draft === "string" ? raw.draft : "",
      grading: typeof raw.grading === "string" ? raw.grading : "none",
      selfEval: typeof raw.selfEval === "string" ? raw.selfEval : "",
      outcome: typeof raw.outcome === "string" ? raw.outcome : "",
      firstAttempt: raw.firstAttempt && typeof raw.firstAttempt === "object" ? raw.firstAttempt : null,
      answeredInMode: typeof raw.answeredInMode === "string" ? raw.answeredInMode : "",
    };
  }

  let historyUnknown = false;
  let pinnedFilterQid = "";
  function restoreState() {
    const raw = readStorage(storageKey);
    if (!raw) return;
    try {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") {
        if (quizVersion && parsed.quizVersion && parsed.quizVersion !== quizVersion) return;
        historyUnknown = parsed.historyUnknown === true;
        if (parsed.questions && typeof parsed.questions === "object") {
          Object.keys(parsed.questions).forEach(qid => {
            state.questions[qid] = normalizeQState(parsed.questions[qid]);
          });
        }
        if (parsed.flashcards && typeof parsed.flashcards === "object") state.flashcards = parsed.flashcards;
        if (parsed.mode === "practice" || parsed.mode === "exam") state.mode = parsed.mode;
        if (typeof parsed.examSubmitted === "boolean") state.examSubmitted = parsed.examSubmitted;
        if (typeof parsed.examPriorSubmitted === "boolean") state.examPriorSubmitted = parsed.examPriorSubmitted;
        if (typeof parsed.examPriorTimerPaused === "boolean") state.examPriorTimerPaused = parsed.examPriorTimerPaused;
        if (typeof parsed.examPriorTimerSeconds === "number" && Number.isFinite(parsed.examPriorTimerSeconds)) {
          state.examPriorTimerSeconds = Math.max(0, Math.min(initialTimerSeconds || parsed.examPriorTimerSeconds, Math.floor(parsed.examPriorTimerSeconds)));
        }
        if (typeof parsed.examPriorOvertimeContinued === "boolean") state.examPriorOvertimeContinued = parsed.examPriorOvertimeContinued;
        if (typeof parsed.overtimeContinued === "boolean") state.overtimeContinued = parsed.overtimeContinued;
        if (typeof parsed.solutionsPrinted === "boolean") state.solutionsPrinted = parsed.solutionsPrinted;
        if (typeof parsed.examInterrupted === "boolean") state.examInterrupted = parsed.examInterrupted;
        if (typeof parsed.practiceTopicsViewed === "boolean") state.practiceTopicsViewed = parsed.practiceTopicsViewed;
        if (typeof parsed.flashcardsViewed === "boolean") state.flashcardsViewed = parsed.flashcardsViewed;
        if (typeof parsed.notesOpened === "boolean") state.notesOpened = parsed.notesOpened;
        if (Array.isArray(parsed.retryQueue)) {
          state.retryQueue = parsed.retryQueue.filter(id => cards.some(card => card.dataset.qid === id));
          state.retryQueue.forEach(id => {
            const original = parsed.retryOriginals?.[id];
            if (original && typeof original === "object") state.retryOriginals[id] = normalizeQState(original);
          });
        }
        if (initialTimerSeconds > 0 && typeof parsed.timerSeconds === "number" && Number.isFinite(parsed.timerSeconds)) {
          timerSeconds = Math.max(0, Math.min(initialTimerSeconds, Math.floor(parsed.timerSeconds)));
          state.examTimerPaused = Boolean(parsed.examTimerPaused) ||
            (state.mode === "exam" && !state.examSubmitted && Boolean(parsed.timerRunning));
        }
        if (state.mode === "exam" && !state.examSubmitted) {
          Object.values(state.questions).forEach(qs => {
            if (qs.solutionViewed && !qs.answeredInMode) qs.answeredInMode = "practice";
          });
        }
      }
    } catch { /* Ignore corrupted local storage. */ }
  }

  function saveState() {
    writeStorage(storageKey, JSON.stringify({
      quizVersion, historyUnknown,
      mode: state.mode,
      examSubmitted: state.examSubmitted,
      examPriorSubmitted: state.examPriorSubmitted,
      examPriorTimerPaused: state.examPriorTimerPaused,
      examPriorTimerSeconds: state.examPriorTimerSeconds,
      examPriorOvertimeContinued: state.examPriorOvertimeContinued,
      overtimeContinued: state.overtimeContinued,
      solutionsPrinted: state.solutionsPrinted,
      examInterrupted: state.examInterrupted,
      practiceTopicsViewed: state.practiceTopicsViewed,
      flashcardsViewed: state.flashcardsViewed,
      notesOpened: state.notesOpened,
      retryQueue: state.retryQueue,
      retryOriginals: state.retryOriginals,
      timerSeconds,
      timerRunning: Boolean(timerHandle),
      examTimerPaused: state.examTimerPaused,
      questions: state.questions,
      flashcards: state.flashcards,
    }));
  }

  const { prepareRetry, resetCardPreservingExposure } = createQuizRetry({
    state, qState, normalizeQState, collectMisconceptions,
  });

  function qState(qid) {
    if (!state.questions[qid]) state.questions[qid] = defaultQState();
    return state.questions[qid];
  }

  function cardById(qid) {
    return cards.find(c => c.dataset.qid === qid);
  }

  function isExamActive() {
    return cards.length > 0 && state.mode === "exam" && !state.examSubmitted;
  }

  function isExamTimedOut() {
    return initialTimerSeconds > 0 && timerSeconds <= 0 && isExamActive();
  }

  function markOvertimeIfNeeded() {
    if (isExamTimedOut() && !state.overtimeContinued) {
      state.overtimeContinued = true;
    }
  }

  function isExamLocked() {
    return state.mode === "exam" && state.examSubmitted;
  }

  function recordSolutionPrintExposure() {
    if (isExamActive() || body.dataset.printMode === "worksheet") return;
    state.solutionsPrinted = true;
    cards.forEach(card => {
      const qs = qState(card.dataset.qid);
      if (!qs.solutionViewed) {
        qs.exposedViaPrint = true;
      }
    });
    saveState();
    renderAllQuestions();
    if (summaryPanel && !summaryPanel.hidden) buildSummary();
  }

  function showExamTimeoutPrompt() {
    if (!isExamTimedOut() || !examConfirm || !examConfirmText) return;
    examConfirmText.textContent = "倒计时已结束，确认交卷并锁定全卷以查看解析。";
    examConfirm.hidden = false;
  }

  function isCardRevealed(qs) {
    if (isExamActive()) return false;
    return qs.solutionViewed || isExamLocked();
  }

  function isCardLocked(qs) {
    return isExamLocked() || qs.solutionViewed;
  }

  function isPrelockedFromPractice(qs) {
    return state.mode === "exam" && qs.solutionViewed && qs.answeredInMode === "practice";
  }

  function isReproduction(qs) {
    return Boolean(qs.retryCount > 0 && qs.firstAttempt && qs.firstAttempt.solutionViewed);
  }

  function classifyQuestionEvidence(qs) {
    if (isPrelockedFromPractice(qs)) {
      return {
        bucket: "prior_practice",
        isPriorPractice: true,
        isRepro: isReproduction(qs),
        isSelfEval: qs.grading === "self_eval",
        revealed: true,
      };
    }
    const revealed = isCardRevealed(qs);
    const repro = isReproduction(qs);
    const selfEval = qs.grading === "self_eval";
    const exposedOrInterrupted = Boolean(
      qs.exposedViaPrint || qs.examInterrupted || qs.timerPaused || qs.topicsExposed || qs.flashcardsViewed || qs.notesOpened || qs.practiceStarted
    );
    if (!revealed || (!qs.attempted && qs.outcome !== "incorrect")) {
      return { bucket: "unattempted", isPriorPractice: false, isRepro: repro, isSelfEval: false, revealed };
    }
    if (qs.outcome === "incorrect") {
      return { bucket: "incorrect", isPriorPractice: false, isRepro: repro, isSelfEval: selfEval, revealed };
    }
    if (qs.outcome === "partial" || qs.outcome === "ungraded" || (qs.outcome === "correct" && (qs.hintsShown > 0 || qs.uncertain))) {
      return { bucket: "assisted_or_partial", isPriorPractice: false, isRepro: repro, isSelfEval: selfEval, revealed };
    }
    if (qs.outcome === "correct" && qs.hintsShown === 0 && !qs.uncertain) {
      if (repro) {
        return { bucket: "reproduction_correct", isPriorPractice: false, isRepro: true, isSelfEval: selfEval, revealed };
      }
      if (selfEval) {
        return { bucket: "self_eval_correct", isPriorPractice: false, isRepro: false, isSelfEval: true, revealed };
      }
      if (qs.grading === "auto") {
        if (exposedOrInterrupted || historyUnknown) {
          return { bucket: "assisted_or_partial", isPriorPractice: false, isRepro: false, isSelfEval: false, revealed };
        }
        return { bucket: "first_independent_auto", isPriorPractice: false, isRepro: false, isSelfEval: false, revealed };
      }
    }
    return { bucket: "unattempted", isPriorPractice: false, isRepro: repro, isSelfEval: false, revealed };
  }

  function summarizeEvidence(scopeCards) {
    const counts = {
      firstAuto: 0,
      selfOk: 0,
      reproOk: 0,
      assisted: 0,
      incorrect: 0,
      unattempted: 0,
      priorPractice: 0,
    };
    const byTopic = new Map();
    const misconceptions = [];

    scopeCards.forEach((card, idx) => {
      const qs = qState(card.dataset.qid);
      const topic = card.dataset.topic;
      if (!byTopic.has(topic)) {
        byTopic.set(topic, {
          total: 0,
          attempted: 0,
          pending: 0,
          firstAuto: 0,
          selfOk: 0,
          reproOk: 0,
          priorPractice: 0,
          miss: 0,
        });
      }
      const tStat = byTopic.get(topic);
      tStat.total += 1;

      const ev = classifyQuestionEvidence(qs);
      if (ev.bucket === "prior_practice") {
        counts.priorPractice += 1;
        tStat.priorPractice += 1;
      } else {
        if (ev.bucket === "unattempted") tStat.pending += 1;
        else tStat.attempted += 1;
        if (ev.bucket === "first_independent_auto") {
          counts.firstAuto += 1;
          tStat.firstAuto += 1;
        } else if (ev.bucket === "self_eval_correct") {
          counts.selfOk += 1;
          tStat.selfOk += 1;
          tStat.miss += 1;
        } else if (ev.bucket === "reproduction_correct") {
          counts.reproOk += 1;
          tStat.reproOk += 1;
          tStat.miss += 1;
        } else if (ev.bucket === "assisted_or_partial") {
          counts.assisted += 1;
          tStat.miss += 1;
        } else if (ev.bucket === "incorrect") {
          counts.incorrect += 1;
          tStat.miss += 1;
        } else {
          counts.unattempted += 1;
        }
      }

      if (ev.revealed && !ev.isPriorPractice && (card.dataset.type === "single_choice" || card.dataset.type === "multi_select")) {
        collectMisconceptions(card, qs).forEach(msg => {
          misconceptions.push(`第 ${card.dataset.index || (idx + 1)} 题（${topic}）：${msg}`);
        });
      }
    });

    return { counts, byTopic, misconceptions };
  }

  function activeScopeCards() {
    if (state.retryQueue.length) {
      const allowed = new Set(state.retryQueue);
      return cards.filter(c => allowed.has(c.dataset.qid));
    }
    return cards;
  }

  function evaluateChoiceOutcome(card, qs) {
    const options = [...card.querySelectorAll(".opt-item")];
    const correctIds = options.filter(o => o.dataset.correct === "true").map(o => o.dataset.optId);
    const chosen = new Set(qs.selected);
    const exact = chosen.size === correctIds.length && correctIds.every(id => chosen.has(id));
    return exact ? "correct" : "incorrect";
  }

  function collectMisconceptions(card, qs) {
    const out = [];
    qs.selected.forEach(oid => {
      const opt = card.querySelector(`.opt-item[data-opt-id="${CSS.escape(oid)}"]`);
      if (opt && opt.dataset.correct === "false" && opt.dataset.misconception) {
        out.push(opt.dataset.misconception);
      }
    });
    return out;
  }

  function formatAssistance(attempted, solutionViewed, hintsShown, exposedViaPrint) {
    if (!attempted && solutionViewed) return "solution";
    if (exposedViaPrint) return hintsShown > 0 ? `print_preview+hint(${hintsShown})` : "print_preview";
    if (hintsShown > 0) return `hint(${hintsShown})`;
    return "none";
  }

  function assistanceLabel(qs) {
    return formatAssistance(qs.attempted, qs.solutionViewed, qs.hintsShown, qs.exposedViaPrint);
  }

  function outcomeText(outcome) {
    const map = {
      correct: "正确",
      partial: "部分正确",
      incorrect: "作答有误",
      not_attempted: "未作答直接看解析",
      ungraded: "待自评",
    };
    return map[outcome] || outcome || "未记录";
  }

  function renderQuestionCard(card) {
    const qid = card.dataset.qid;
    const qtype = card.dataset.type;
    const qs = qState(qid);
    const revealed = isCardRevealed(qs);
    const locked = isCardLocked(qs);

    const abilityTag = card.querySelector("[data-q-ability]");
    if (abilityTag) abilityTag.hidden = !revealed;
    const idTag = card.querySelector("[data-q-id-tag]");
    if (idTag) idTag.hidden = !revealed;
    const topicTag = card.querySelector("[data-q-topic]");
    if (topicTag) topicTag.hidden = isExamActive();

    const flagBtn = card.querySelector("[data-flag-btn]");
    if (flagBtn) flagBtn.setAttribute("aria-pressed", String(Boolean(qs.flagged)));

    const uncertainBtn = card.querySelector("[data-uncertain-btn]");
    if (uncertainBtn) {
      uncertainBtn.setAttribute("aria-pressed", String(Boolean(qs.uncertain)));
      uncertainBtn.disabled = locked;
    }

    const prelockedNote = card.querySelector("[data-exam-prelocked-note]");
    if (prelockedNote) {
      const prelocked = isPrelockedFromPractice(qs);
      prelockedNote.hidden = !prelocked;
      if (prelocked) {
        prelockedNote.textContent = isExamLocked()
          ? "本题为先前练习模式已锁定记录，未计入本轮模考独立答对统计。"
          : "本题此前已在练习模式展开解析，已锁定不计入本次模考独立尝试；如需整卷重考可点击顶部「重新做题」。";
      }
    }

    const retryHist = card.querySelector("[data-retry-history]");
    if (retryHist) {
      if (qs.firstAttempt) {
        retryHist.hidden = false;
        retryHist.textContent = `重练第 ${qs.retryCount} 次 · 首轮记录：${outcomeText(qs.firstAttempt.outcome)}`;
      } else {
        retryHist.hidden = true;
      }
    }

    const hintsBox = card.querySelector(".q-hints");
    if (hintsBox) hintsBox.hidden = isExamActive();

    const hintItems = [...card.querySelectorAll("[data-hint-item]")];
    const hintBtn = card.querySelector("[data-hint-btn]");
    hintItems.forEach((item, idx) => { item.hidden = idx >= qs.hintsShown; });
    if (hintBtn) {
      const span = hintBtn.querySelector("span");
      if (span) span.textContent = qs.hintsShown >= hintItems.length
        ? `已显示全部提示 (${qs.hintsShown}/${hintItems.length})`
        : `提示 (${qs.hintsShown}/${hintItems.length})`;
      hintBtn.disabled = qs.hintsShown >= hintItems.length || locked;
      hintBtn.setAttribute("aria-expanded", String(qs.hintsShown > 0));
    }

    if (qtype === "single_choice" || qtype === "multi_select") {
      const options = [...card.querySelectorAll(".opt-item")];
      const chosen = new Set(qs.selected);
      const showAllBtn = card.querySelector("[data-toggle-all-rationales]");
      const showAll = showAllBtn?.getAttribute("aria-pressed") === "true";

      options.forEach(opt => {
        const oid = opt.dataset.optId;
        const isCorrect = opt.dataset.correct === "true";
        const isPicked = chosen.has(oid);
        const btn = opt.querySelector("[data-opt-btn]");
        const badge = opt.querySelector("[data-opt-badge]");
        const rationale = opt.querySelector("[data-opt-rationale]");

        btn?.setAttribute("aria-pressed", String(isPicked));
        if (btn) btn.disabled = locked;
        opt.dataset.selected = String(isPicked && !revealed);
        opt.dataset.locked = String(locked);

        if (revealed) {
          if (isPicked && isCorrect) {
            opt.dataset.judge = "correct";
            if (badge) { badge.textContent = "正确"; badge.hidden = false; }
          } else if (isPicked && !isCorrect) {
            opt.dataset.judge = "wrong";
            if (badge) { badge.textContent = "误选"; badge.hidden = false; }
          } else if (!isPicked && isCorrect) {
            opt.dataset.judge = qtype === "multi_select" ? "missed" : "correct";
            if (badge) { badge.textContent = qtype === "multi_select" ? "漏选" : "正确答案"; badge.hidden = false; }
          } else {
            delete opt.dataset.judge;
            if (badge) badge.hidden = true;
          }
          if (rationale) rationale.hidden = !(showAll || isPicked || isCorrect);
        } else {
          delete opt.dataset.judge;
          if (badge) badge.hidden = true;
          if (rationale) rationale.hidden = true;
        }
      });

      const extraBar = card.querySelector("[data-extra-rationales]");
      if (extraBar) {
        const hasHiddenRationale = options.some(opt => !(chosen.has(opt.dataset.optId) || opt.dataset.correct === "true"));
        extraBar.hidden = !revealed || !hasHiddenRationale;
      }

      const explain = card.querySelector("[data-q-explain]");
      const verdict = card.querySelector("[data-q-verdict]");
      if (explain && verdict) {
        explain.hidden = !revealed;
        if (revealed) {
          if (!qs.attempted) {
            qs.grading = "none";
            qs.outcome = "not_attempted";
            verdict.textContent = "交卷时未作答（记为未尝试直接看解析）";
            verdict.dataset.tone = "warn";
          } else {
            const outcome = evaluateChoiceOutcome(card, qs);
            qs.grading = "auto";
            qs.outcome = outcome;
            if (outcome === "correct" && qs.hintsShown === 0 && !qs.uncertain) {
              if (isReproduction(qs)) {
                verdict.textContent = qs.exposedViaPrint
                  ? "重练答对（记为已见解析后再现；此前亦触发过解析打印）"
                  : "重练答对（记为已见解析后再现）";
                verdict.dataset.tone = "info";
              } else if (historyUnknown) {
                verdict.textContent = "本次答对，清除记录前的接触情况未知";
                verdict.dataset.tone = "info";
              } else if (qs.exposedViaPrint) {
                verdict.textContent = "答对（可能已接触解析打印预览，不计为首次独立答对）";
                verdict.dataset.tone = "warn";
              } else if (qs.examInterrupted || qs.timerPaused || qs.topicsExposed || qs.flashcardsViewed || qs.notesOpened || qs.practiceStarted) {
                verdict.textContent = "答对（有先前练习、主题/闪卡/笔记辅助或计时中断记录，不计为首次独立答对）";
                verdict.dataset.tone = "warn";
              } else {
                verdict.textContent = "独立答对";
                verdict.dataset.tone = "ok";
              }
            } else if (outcome === "correct" && qs.uncertain) {
              verdict.textContent = "答对但标记为不稳/猜测（建议核对依据并重练）";
              verdict.dataset.tone = "warn";
            } else if (outcome === "correct") {
              verdict.textContent = "使用提示后答对（计为提示后完成）";
              verdict.dataset.tone = "warn";
            } else {
              verdict.textContent = "需要订正：请对照下方误区与课程依据";
              verdict.dataset.tone = "err";
            }
          }
        }
      }

      const multiSubmit = card.querySelector("[data-submit-multi]");
      if (multiSubmit) multiSubmit.hidden = state.mode === "exam" || revealed;
    } else {
      const textarea = card.querySelector("[data-sa-input]");
      if (textarea) {
        if (textarea.value !== qs.draft) textarea.value = qs.draft;
        textarea.readOnly = locked;
      }
      const examSaNote = card.querySelector("[data-exam-sa-note]");
      if (examSaNote) examSaNote.hidden = !isExamActive();

      const revealBtn = card.querySelector("[data-reveal-sa]");
      if (revealBtn) {
        revealBtn.hidden = isExamActive();
        revealBtn.disabled = revealed;
        revealBtn.textContent = revealed ? "已展开参考解析" : "核对参考解析与评分点";
      }

      const revealBox = card.querySelector("[data-sa-reveal]");
      const unattemptedNote = card.querySelector("[data-sa-unattempted-note]");
      const kpChecks = [...card.querySelectorAll("[data-kp-check]")];
      const evalButtons = [...card.querySelectorAll("[data-self-eval]")];
      const explain = card.querySelector("[data-q-explain]");
      const verdict = card.querySelector("[data-q-verdict]");

      kpChecks.forEach((chk, idx) => {
        chk.checked = qs.checkedKeyPoints.includes(idx);
      });

      if (revealBox) revealBox.hidden = !revealed;
      if (unattemptedNote) unattemptedNote.hidden = !(revealed && !qs.attempted);

      evalButtons.forEach(btn => {
        const val = btn.dataset.selfEval;
        btn.setAttribute("aria-pressed", String(val === qs.selfEval));
        btn.disabled = revealed && !qs.attempted && val !== "incorrect";
      });

      if (explain && verdict) {
        explain.hidden = !revealed;
        if (revealed) {
          if (!qs.attempted) {
            if (qs.selfEval === "incorrect") {
              qs.grading = "self_eval";
              qs.outcome = "incorrect";
              verdict.textContent = "未填写草稿并标为需要订正";
              verdict.dataset.tone = "err";
            } else {
              qs.grading = "none";
              qs.outcome = "not_attempted";
              verdict.textContent = "未尝试作答，直接查看参考解析（不计为答对）";
              verdict.dataset.tone = "warn";
            }
          } else if (qs.selfEval === "correct") {
            qs.grading = "self_eval";
            qs.outcome = "correct";
            if (qs.uncertain) {
              verdict.textContent = "自评正确（标记为不稳/猜测 · 建议重练）";
              verdict.dataset.tone = "warn";
            } else if (qs.hintsShown > 0) {
              verdict.textContent = "自评正确（使用过提示 · 非独立答对）";
              verdict.dataset.tone = "warn";
            } else if (isReproduction(qs)) {
              verdict.textContent = qs.exposedViaPrint
                ? "重练自评正确（已见解析后再现；此前亦触发过解析打印）"
                : "重练自评正确（已见解析后再现 · 待回传核对）";
              verdict.dataset.tone = "info";
            } else if (qs.exposedViaPrint) {
              verdict.textContent = "学生自评正确（可能已接触解析打印预览 · 待核对）";
              verdict.dataset.tone = "warn";
            } else {
              verdict.textContent = "学生自评：思路与结论均对（待回传核对）";
              verdict.dataset.tone = "info";
            }
          } else if (qs.selfEval === "partial") {
            qs.grading = "self_eval";
            qs.outcome = "partial";
            verdict.textContent = "学生自评：部分正确，留意漏掉的条件或步骤";
            verdict.dataset.tone = "warn";
          } else if (qs.selfEval === "incorrect") {
            qs.grading = "self_eval";
            qs.outcome = "incorrect";
            verdict.textContent = "学生自评：需要订正，建议重看对应笔记后再独立推一遍";
            verdict.dataset.tone = "err";
          } else {
            qs.grading = "pending";
            qs.outcome = "ungraded";
            verdict.textContent = "已提交草稿并展开参考解析，请勾选评分要点后完成自评";
            verdict.dataset.tone = "warn";
          }
        }
      }
    }
  }

  function visibleQuestionCards() {
    return activeScopeCards().filter(card => {
      const qs = qState(card.dataset.qid);
      if (state.topic !== "all" && card.dataset.topic !== state.topic) return false;
      if (state.status === "unanswered") {
        if (isExamActive()) return !qs.attempted || card.dataset.qid === pinnedFilterQid;
        return !qs.submitted;
      }
      if (state.status === "flagged") {
        const revealed = isCardRevealed(qs);
        return qs.flagged || qs.uncertain || (revealed && (qs.outcome === "incorrect" || qs.outcome === "partial" || qs.outcome === "not_attempted"));
      }
      return true;
    });
  }

  function updateBanners() {
    const scopeCards = activeScopeCards();
    const prelockedCount = state.mode === "exam"
      ? scopeCards.filter(c => isPrelockedFromPractice(qState(c.dataset.qid))).length
      : 0;
    const printExposedCount = state.mode === "exam"
      ? scopeCards.filter(c => !isPrelockedFromPractice(qState(c.dataset.qid)) && qState(c.dataset.qid).exposedViaPrint).length
      : 0;
    const extraNotices = [];
    if (state.mode === "exam" && state.examTimerPaused && !state.examInterrupted) {
      extraNotices.push(timerHandle
        ? "已恢复计时，本轮有暂停记录"
        : "本轮曾暂停计时，已计时间仅供参考");
    }
    if (state.mode === "exam" && state.examInterrupted) {
      const pausedHint = (initialTimerSeconds > 0 && timerSeconds > 0 && timerSeconds < initialTimerSeconds && !timerHandle && !state.examSubmitted)
        ? `计时已暂停在 ${timerDisplay?.textContent || ""}，点击上方计时器可恢复，或点「重新做题」重新开始连续限时模考`
        : "本次交卷将标明曾切出中断，不计为连续限时独立成绩";
      extraNotices.push(`本轮模考曾切回练习模式中断（${pausedHint}）`);
    }
    if (state.mode === "exam" && state.practiceTopicsViewed) {
      extraNotices.push("交卷前曾在练习模式查看按主题分布，相关题目不计入首次独立答对");
    }
    if (state.mode === "exam" && state.flashcardsViewed) {
      extraNotices.push("交卷前曾翻看同套记忆闪卡，相关题目不计入首次独立答对");
    }
    if (state.mode === "exam" && state.notesOpened) {
      extraNotices.push("交卷前曾打开对应章节笔记，相关题目不计入首次独立答对");
    }
    if (printExposedCount > 0) {
      extraNotices.push(`本卷此前已触发打印解析版，涉及 ${printExposedCount} 题可能已接触解析，不计入首次独立答对`);
    }
    if (storageUnavailable) {
      extraNotices.push("浏览器当前禁用本地存储，刷新后进度不会保留");
    }
    const printNotice = extraNotices.length ? `（注意：${extraNotices.join("；")}）` : "";
    if (examBanner) {
      if (isExamActive()) {
        examBanner.hidden = false;
        if (isExamTimedOut()) {
          if (state.overtimeContinued) {
            examBanner.textContent = (prelockedCount > 0
              ? `模考倒计时已结束（已超时继续作答，导出将标明超时状态）：请尽快确认交卷（另有 ${prelockedCount} 题为先前练习已锁定，不计入本轮模考独立答对统计）。`
              : "模考倒计时已结束（已超时继续作答，导出将标明超时状态）：请尽快确认交卷并锁定全卷。") + printNotice;
          } else {
            examBanner.textContent = (prelockedCount > 0
              ? `模考倒计时已结束：请确认交卷并锁定全卷以查看解析（另有 ${prelockedCount} 题为先前练习已锁定，不计入本轮模考独立答对统计）。`
              : "模考倒计时已结束：请确认交卷并锁定全卷以查看解析与自评。") + printNotice;
          }
        } else {
          examBanner.textContent = (prelockedCount > 0
            ? `模考进行中：答案与草稿自动保存；另有 ${prelockedCount} 题为先前练习已锁定，不计入本轮模考独立答对统计。`
            : "模考进行中：答案与草稿自动保存；全卷统一交卷后锁定答案并开放解析与自评。") + printNotice;
        }
      } else if (isExamLocked()) {
        examBanner.hidden = false;
        examBanner.textContent = (prelockedCount > 0
          ? `模考已交卷并锁定：以下显示批改结果与解析（另有 ${prelockedCount} 题为先前练习已锁定，未计入本轮模考）。`
          : "模考已交卷并锁定：以下显示批改结果、解析及草稿自评状态。") + printNotice;
      } else {
        examBanner.hidden = true;
      }
    }
    if (retryBanner && retryBannerText) {
      if (state.retryQueue.length) {
        retryBanner.hidden = false;
        retryBannerText.textContent = `错题重练轮次（共 ${state.retryQueue.length} 题 · 首轮作答记录已保留）`;
      } else {
        retryBanner.hidden = true;
      }
    }
  }

  function updateRailAndVisibility() {
    const examActive = isExamActive();
    studioTabs.forEach(tab => {
      if (tab.dataset.studioTab === "flashcards") {
        tab.disabled = examActive;
        tab.title = examActive ? "交卷或切到练习后可看闪卡" : "";
      }
    });
    body.dataset.examActive = examActive ? "true" : "false";
    if (printBtn) {
      printBtn.disabled = examActive;
      printBtn.title = examActive ? "模考未交卷前不可打印解析版；如需纸笔作答请点击「打印空白卷」" : "";
    }
    if (headerNoteLink) {
      if (examActive) {
        headerNoteLink.setAttribute("aria-disabled", "true");
        headerNoteLink.setAttribute("tabindex", "-1");
        headerNoteLink.title = "模考进行中已锁定章节笔记，交卷后开放";
      } else {
        headerNoteLink.removeAttribute("aria-disabled");
        headerNoteLink.removeAttribute("tabindex");
        headerNoteLink.title = "";
      }
    }
    if (topicFilter) {
      if (examActive && state.topic !== "all") {
        state.topic = "all";
        topicFilter.value = "all";
      }
      topicFilter.disabled = examActive;
    }
    const scopeCards = activeScopeCards();
    const visible = visibleQuestionCards();
    if (!visible.some(c => c.dataset.qid === state.currentId)) {
      state.currentId = visible[0]?.dataset.qid || "";
    }

    let answeredCount = 0;
    let eligibleTotal = 0;
    const scopeIds = new Set(scopeCards.map(c => c.dataset.qid));

    cards.forEach((card, idx) => {
      const qid = card.dataset.qid;
      const qs = qState(qid);
      card.dataset.index = String(idx + 1);
      const posSpan = card.querySelector(".q-pos");
      if (posSpan) posSpan.textContent = String(idx + 1);
      if (scopeIds.has(qid) && !isPrelockedFromPractice(qs)) {
        eligibleTotal += 1;
        if (qs.attempted) answeredCount += 1;
      }

      const isMatch = visible.includes(card);
      if (!summaryPanel?.hidden) {
        card.hidden = true;
      } else if (state.layout === "focus") {
        card.hidden = !isMatch || qid !== state.currentId;
      } else {
        card.hidden = !isMatch;
      }

      const pill = navGrid?.querySelector(`[data-nav-qid="${CSS.escape(qid)}"]`);
      if (pill) {
        pill.textContent = String(idx + 1);
        pill.setAttribute("aria-label", `第 ${idx + 1} 题`);
        pill.hidden = !isMatch;
        pill.dataset.current = String(qid === state.currentId && summaryPanel?.hidden);
        pill.dataset.flagged = String(Boolean(qs.flagged));
        const ev = classifyQuestionEvidence(qs);
        if (ev.bucket === "prior_practice") {
          pill.dataset.state = "prelocked";
        } else if (ev.bucket === "first_independent_auto") {
          pill.dataset.state = "correct";
        } else if (ev.bucket === "reproduction_correct" || ev.bucket === "self_eval_correct") {
          pill.dataset.state = "repro";
        } else if (ev.bucket === "assisted_or_partial") {
          pill.dataset.state = qs.outcome === "ungraded" ? "partial" : "hinted";
        } else if (ev.bucket === "incorrect") {
          pill.dataset.state = "incorrect";
        } else if (ev.revealed && qs.outcome === "not_attempted") {
          pill.dataset.state = "incorrect";
        } else if (qs.attempted) {
          pill.dataset.state = "answered";
        } else {
          delete pill.dataset.state;
        }
      }
    });

    if (quizEmpty) quizEmpty.hidden = !summaryPanel?.hidden || visible.length > 0;
    if (progressText) progressText.textContent = `${answeredCount} / ${eligibleTotal}`;
    if (progressFill) progressFill.style.inlineSize = `${eligibleTotal ? Math.round((answeredCount / eligibleTotal) * 100) : 0}%`;

    if (examSubmitBtn) {
      examSubmitBtn.hidden = !isExamActive();
    }
    if (timerToggle) {
      timerToggle.disabled = isExamLocked();
    }
    if (openSummaryBtn) {
      openSummaryBtn.textContent = examActive ? "查看答题进度" : "查看诊断报告";
    }

    if (focusFooter) {
      focusFooter.hidden = state.layout !== "focus" || !summaryPanel?.hidden || visible.length === 0;
      const curIdx = visible.findIndex(c => c.dataset.qid === state.currentId);
      if (prevQBtn) prevQBtn.disabled = curIdx <= 0;
      if (nextQBtn) nextQBtn.textContent = curIdx >= visible.length - 1
        ? (examActive ? "去交卷并批改" : "完成 · 看诊断报告")
        : "下一题 (→)";
    }

    updateBanners();
  }

  function renderAllQuestions() {
    cards.forEach(renderQuestionCard);
    updateRailAndVisibility();
  }

  function buildSummary() {
    const statGrid = document.querySelector("[data-stat-grid]");
    const topicBox = document.querySelector("[data-topic-breakdown]");
    const miscBox = document.querySelector("[data-misconception-list]");
    const summaryTitle = document.querySelector("[data-summary-title]");
    const summaryNote = document.querySelector("[data-summary-note]");
    const summaryCols = document.querySelector("[data-summary-cols]");
    const examLockNotice = document.querySelector("[data-summary-exam-lock-notice]");
    const retryMissedBtn = document.querySelector("[data-retry-missed]");
    const retryAllBtn = document.querySelector("[data-retry-all]");
    const copyFeedbackBtn = document.querySelector("[data-copy-feedback]");
    const fbBox = document.querySelector("[data-feedback-export]");
    const fbArea = document.querySelector("[data-feedback-textarea]");
    if (!statGrid || !topicBox || !miscBox) return;

    const scopeCards = activeScopeCards();
    if (reviewCorrection) {
      reviewCorrection.hidden = true;
      reviewCorrection.dataset.targetId = "";
      reviewCorrection.textContent = "回看原题";
    }
    if (isExamActive()) {
      if (summaryTitle) summaryTitle.textContent = "模考答题进度";
      if (summaryNote) summaryNote.textContent = "模考尚未交卷：当前仅显示答题进度；按主题分布、误区诊断与逐题反馈摘要将在交卷并锁定后开放。";
      if (summaryCols) summaryCols.hidden = true;
      if (examLockNotice) examLockNotice.hidden = false;
      if (retryMissedBtn) retryMissedBtn.hidden = true;
      if (retryAllBtn) retryAllBtn.hidden = true;
      if (copyFeedbackBtn) copyFeedbackBtn.hidden = true;
      if (fbBox) fbBox.hidden = true;
      if (fbArea) fbArea.value = "";
      topicBox.textContent = "";
      miscBox.textContent = "";

      let answered = 0;
      let unanswered = 0;
      let flagged = 0;
      let prelocked = 0;
      scopeCards.forEach(card => {
        const qs = qState(card.dataset.qid);
        if (isPrelockedFromPractice(qs)) {
          prelocked += 1;
          return;
        }
        if (qs.attempted) answered += 1; else unanswered += 1;
        if (qs.flagged || qs.uncertain) flagged += 1;
      });
      const progressItems = [
        { kind: "exam_answered", label: "已作答", value: answered, tone: "info" },
        { kind: "exam_unanswered", label: "未作答", value: unanswered, tone: "warn" },
        { kind: "exam_flagged", label: "标星 / 标记不稳", value: flagged, tone: "neutral" },
      ];
      if (prelocked > 0) {
        progressItems.push({ kind: "prior_practice", label: "先前练习已锁定（不计本轮）", value: prelocked, tone: "neutral" });
      }
      statGrid.textContent = "";
      progressItems.forEach(item => {
        const cell = document.createElement("div");
        cell.className = "stat-cell";
        cell.dataset.tone = item.tone;
        cell.dataset.statKind = item.kind;
        const val = document.createElement("span");
        val.className = "stat-value";
        val.textContent = String(item.value);
        const lbl = document.createElement("span");
        lbl.className = "stat-label";
        lbl.textContent = item.label;
        cell.append(val, lbl);
        statGrid.appendChild(cell);
      });
      return;
    }

    if (summaryTitle) summaryTitle.textContent = "本次测验诊断报告";
    if (summaryCols) summaryCols.hidden = false;
    if (examLockNotice) examLockNotice.hidden = true;
    if (retryMissedBtn) retryMissedBtn.hidden = false;
    if (retryAllBtn) retryAllBtn.hidden = false;
    if (copyFeedbackBtn) copyFeedbackBtn.hidden = false;
    if (fbBox && !fbBox.hidden && fbArea) {
      fbArea.value = buildFeedbackMarkdown();
    }

    const { counts, byTopic, misconceptions } = summarizeEvidence(scopeCards);
    if (summaryNote) {
      const correction = scopeCards.find(card => classifyQuestionEvidence(qState(card.dataset.qid)).bucket === "incorrect");
      let next;
      if (correction) {
        if (reviewCorrection) {
          reviewCorrection.dataset.targetId = correction.dataset.qid;
          reviewCorrection.textContent = `回看第 ${correction.dataset.index} 题和解析`;
          reviewCorrection.hidden = false;
        }
        next = `先看第 ${correction.dataset.index} 题，对照解析找出第一处不同的判断，再试着自己修正这一步。`;
      } else if (counts.assisted || counts.selfOk || counts.reproOk) {
        next = "挑一道用过提示、重做或还拿不准的题，合上解析说说关键条件。下次换一道新题检验。";
        if (counts.selfOk && !counts.assisted && !counts.reproOk) next = "把自评正确的简答和评分要点对照，核对关键依据是否写清。";
      } else if (counts.unattempted) {
        next = "未作答的题先留空，不计入已作答题数。可以从一道没做过的题继续。";
      } else if (counts.firstAuto) {
        next = "本次已独立答对。下次可以换个条件或换种表示，再试着判断原方法是否适用。";
      } else {
        next = "这些题此前已在练习中看过解析。本轮没有新的独立作答记录。";
      }
      summaryNote.textContent = next;
    }
    const hasShortAnswer = scopeCards.some(c => c.dataset.type === "short_answer");
    const hasAnyRetry = scopeCards.some(c => Boolean(qState(c.dataset.qid).firstAttempt))
      || state.retryQueue.length > 0 || counts.reproOk > 0;

    const statItems = [
      { kind: "first_independent_auto", label: "本轮首次独立答对", value: counts.firstAuto, tone: "ok" },
      { kind: "assisted_or_partial", label: "用过帮助或待核对", value: counts.assisted, tone: "warn" },
    ];
    if (hasShortAnswer || counts.selfOk > 0) {
      statItems.push({ kind: "self_eval_correct", label: "自评正确，待核对", value: counts.selfOk, tone: "info" });
    }
    if (hasAnyRetry) {
      statItems.push({ kind: "reproduction_correct", label: "看解析后重练答对", value: counts.reproOk, tone: "info" });
    }
    statItems.push(
      { kind: "incorrect", label: "需订正", value: counts.incorrect, tone: "err" },
      { kind: "unattempted", label: "未尝试 / 未交卷", value: counts.unattempted, tone: "neutral" }
    );
    if (counts.priorPractice > 0) {
      statItems.push({ kind: "prior_practice", label: "先前练习已锁定（不计本轮）", value: counts.priorPractice, tone: "neutral" });
    }

    statGrid.textContent = "";
    statItems.forEach(item => {
      const cell = document.createElement("div");
      cell.className = "stat-cell";
      cell.dataset.tone = item.tone;
      cell.dataset.statKind = item.kind;
      const val = document.createElement("span");
      val.className = "stat-value";
      val.textContent = String(item.value);
      const lbl = document.createElement("span");
      lbl.className = "stat-label";
      lbl.textContent = item.label;
      cell.append(val, lbl);
      statGrid.appendChild(cell);
    });

    topicBox.textContent = "";
    [...byTopic.entries()]
      .sort((a, b) => (b[1].miss - a[1].miss) || a[0].localeCompare(b[0]))
      .forEach(([topic, st]) => {
        const row = document.createElement("div");
        row.className = "topic-row";
        const name = document.createElement("span");
        name.textContent = topic;
        const count = document.createElement("strong");
        const parts = st.attempted ? [`${st.firstAuto}/${st.attempted} 首次独立对`] : [];
        if (st.pending) parts.push(`${st.pending} 未作答或未提交`);
        if (st.selfOk > 0) parts.push(`${st.selfOk} 自评对`);
        if (st.reproOk > 0) parts.push(`${st.reproOk} 重练对`);
        if (st.priorPractice > 0) parts.push(`${st.priorPractice} 先前练习锁定`);
        count.textContent = parts.join(" · ");
        row.append(name, count);
        topicBox.appendChild(row);
      });

    miscBox.textContent = "";
    if (!misconceptions.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "暂时没有可从所选选项判断的易错点。";
      miscBox.appendChild(empty);
    } else {
      misconceptions.forEach(msg => {
        const row = document.createElement("div");
        row.className = "misconception-item";
        row.textContent = msg;
        miscBox.appendChild(row);
      });
    }
  }

  function buildFeedbackMarkdown() {
    if (isExamActive()) {
      return "模考尚未交卷，请在交卷并锁定后再导出逐题反馈摘要。";
    }
    const title = document.querySelector("h1")?.textContent || "Quiz";
    const modeLine = state.mode === "exam"
      ? `模拟考（${state.examSubmitted ? "已交卷锁定" : "未交卷"}）`
      : "练习";
    const scopeCards = activeScopeCards();
    const { counts } = summarizeEvidence(scopeCards);
    let summaryLine = `统计口径：本轮首次独立对=${counts.firstAuto} | 自评对=${counts.selfOk} | 看解析后重练对=${counts.reproOk} | 提示/不稳/部分/待自评=${counts.assisted} | 需订正=${counts.incorrect} | 未尝试/未交卷=${counts.unattempted}`;
    if (counts.priorPractice > 0) {
      summaryLine += ` | 先前练习锁定（不计本轮）=${counts.priorPractice}`;
    }
    const lines = [`### 交互测验反馈：${title}`];
    if (quizVersion) lines.push(`测验版本：quiz_version=${quizVersion}`);
    lines.push(`模式：${modeLine}`);
    if (state.retryQueue.length > 0) {
      lines.push(`当前范围：错题重练子集（共 ${scopeCards.length} / ${cards.length} 题；退出重练可导出全卷）`);
    }
    lines.push(summaryLine);
    const scopePrintExposed = state.solutionsPrinted || scopeCards.some(c => Boolean(qState(c.dataset.qid).exposedViaPrint));
    if (scopePrintExposed) {
      lines.push("解析接触记录：已触发打印解析版（可能已接触解析，打印时未完成题目不计为本轮首次独立答对）");
    }
    const scopeInterrupted = state.examInterrupted || scopeCards.some(c => Boolean(qState(c.dataset.qid).examInterrupted));
    const scopeTimerPaused = state.examTimerPaused || scopeCards.some(c => Boolean(qState(c.dataset.qid).timerPaused));
    const scopeTopicsViewed = state.practiceTopicsViewed || scopeCards.some(c => Boolean(qState(c.dataset.qid).topicsExposed));
    const scopeFlashcardsViewed = state.flashcardsViewed || scopeCards.some(c => Boolean(qState(c.dataset.qid).flashcardsViewed));
    const scopeNotesOpened = state.notesOpened || scopeCards.some(c => Boolean(qState(c.dataset.qid).notesOpened));
    if (state.mode === "exam" && (scopeInterrupted || scopeTopicsViewed || scopeTimerPaused || scopeFlashcardsViewed || scopeNotesOpened)) {
      const notes = [];
      if (scopeInterrupted) notes.push("曾切至练习模式中断");
      if (scopeTimerPaused) notes.push("曾暂停计时");
      if (scopeTopicsViewed) notes.push("交卷前曾在练习模式查看主题分布");
      if (scopeFlashcardsViewed) notes.push("交卷前曾翻看同套记忆闪卡");
      if (scopeNotesOpened) notes.push("交卷前曾打开对应章节笔记");
      lines.push(`模考连续性与接触记录：${notes.join("；")}（非连续独立限时模考）`);
    }
    if (initialTimerSeconds > 0 && timerSeconds < initialTimerSeconds) {
      const elapsed = initialTimerSeconds - timerSeconds;
      const mins = String(Math.floor(elapsed / 60)).padStart(2, "0");
      const secs = String(elapsed % 60).padStart(2, "0");
      const limitMins = String(Math.floor(initialTimerSeconds / 60)).padStart(2, "0");
      lines.push(`计时用时：${mins}:${secs}`);
      if (state.mode === "exam" && scopeInterrupted) {
        lines.push(`计时状态：模考曾中断（切出练习后计时暂停，已计 ${mins}:${secs} 仅供参考，非连续限时作答；限时 ${limitMins}:00）`);
      } else if (state.mode === "exam" && scopeTimerPaused) {
        const tail = state.overtimeContinued ? "，恢复后超时继续作答" : "";
        lines.push(`计时状态：曾暂停计时（已计 ${mins}:${secs} 仅供参考，非连续限时作答${tail}；限时 ${limitMins}:00）`);
      } else if (state.overtimeContinued) {
        lines.push(`计时状态：已超时继续作答（限时 ${limitMins}:00）`);
      } else if (timerSeconds <= 0) {
        lines.push(`计时状态：到达限时（限时 ${limitMins}:00）`);
      } else {
        lines.push(`计时状态：限时内作答（限时 ${limitMins}:00）`);
      }
    }
    lines.push("");
    scopeCards.forEach((card, idx) => {
      const qid = card.dataset.qid;
      const qs = qState(qid);
      const revealed = isCardRevealed(qs);
      const prelocked = isPrelockedFromPractice(qs);
      const assistance = assistanceLabel(qs);
      const outcome = revealed ? (qs.outcome || "ungraded") : (qs.attempted ? "submitted_ungraded" : "not_attempted");
      const grading = revealed ? qs.grading : "none";
      const extra = [];

      if (historyUnknown) extra.push("history_unknown=true");
      if (qs.flagged) extra.push("标星");
      if (qs.uncertain) extra.push("confidence=uncertain");
      if (qs.exposedViaPrint) extra.push("solution_exposed=print_possible");
      if (qs.examInterrupted) extra.push("exam_interrupted=true");
      if (qs.timerPaused) extra.push("timer_paused=true");
      if (qs.topicsExposed) extra.push("topics_exposed=true");
      if (qs.flashcardsViewed) extra.push("flashcards_viewed=true");
      if (qs.notesOpened) extra.push("notes_opened=true");
      if (qs.practiceStarted) extra.push("prior_practice_work=true");
      if (qs.retryCount > 0) extra.push(`retry_count=${qs.retryCount}`);
      if (prelocked) {
        extra.push("prior_practice_locked=true");
        extra.push("counted_in_current_exam=false");
      }

      if (card.dataset.type === "short_answer") {
        const totalKp = card.querySelectorAll("[data-kp-check]").length;
        if (totalKp > 0 && revealed) {
          extra.unshift(`key_points=${qs.checkedKeyPoints.length}/${totalKp}`);
        }
        if (qs.draft.trim()) {
          extra.push(`草稿摘要：${qs.draft.trim().slice(0, 80)}`);
        }
      } else if (revealed) {
        collectMisconceptions(card, qs).forEach(m => extra.push(`误区：${m}`));
      }

      if (qs.firstAttempt) {
        const fa = qs.firstAttempt;
        const faAssist = formatAssistance(fa.attempted, fa.solutionViewed, fa.hintsShown, Boolean(fa.exposedViaPrint));
        const faMisc = Array.isArray(fa.misconceptions) && fa.misconceptions.length
          ? `, 误区：${fa.misconceptions.join("、")}`
          : "";
        const faUncertain = fa.uncertain ? ", confidence=uncertain" : "";
        const faExposed = fa.exposedViaPrint ? ", solution_exposed=print_possible" : "";
        const faInterrupted = fa.examInterrupted ? ", exam_interrupted=true" : "";
        const faTimerPaused = fa.timerPaused ? ", timer_paused=true" : "";
        const faTopics = fa.topicsExposed ? ", topics_exposed=true" : "";
        const faFlashcards = fa.flashcardsViewed ? ", flashcards_viewed=true" : "";
        const faNotes = (fa.notesOpened ? ", notes_opened=true" : "") + (fa.practiceStarted ? ", prior_practice_work=true" : "");
        if (revealed && qs.outcome === "correct" && isReproduction(qs)) extra.push("reproduction=true");
        extra.push(`first_attempt=(attempted=${fa.attempted}, assistance=${faAssist}, grading=${fa.grading}, outcome=${fa.outcome}${faExposed}${faInterrupted}${faTimerPaused}${faTopics}${faFlashcards}${faNotes}${faUncertain}${faMisc})`);
      }

      lines.push(
        `- ${idx + 1}. [${qid}] (${card.dataset.topic}) | attempted=${qs.attempted} | assistance=${assistance} | solution_viewed=${qs.solutionViewed} | grading=${grading} | outcome=${outcome}${extra.length ? " | " + extra.join("；") : ""}`
      );
    });
    return lines.join("\n");
  }

  function buildTutorPromptForQuestion(card) {
    const title = document.querySelector("h1")?.textContent || "课程测验";
    const qid = card.dataset.qid;
    const qs = qState(qid);
    const topic = card.dataset.topic || "";
    const source = card.dataset.source || "";
    const promptText = studentText(card.querySelector(".q-prompt")).replace(/\s+/g, " ");
    const misc = collectMisconceptions(card, qs);
    const parts = [
      `请用 course-study 帮我解惑。我在做「${title}」第 ${card.dataset.index} 题（${qid}，主题：${topic}，来源：${source}）时还不够清晰：`,
      `题干要点：${promptText}`,
    ];
    const selected = [...card.querySelectorAll(".opt-item")]
      .filter(opt => qs.selected.includes(opt.dataset.optId))
      .map(opt => studentText(opt.querySelector(".opt-label")).replace(/\s+/g, " ").trim());
    if (selected.length) parts.push("我选了“" + selected.join("”“") + "”。");
    if (qs.hintsShown) parts.push("我用过本题提示。");
    if (isReproduction(qs)) parts.push("这是看过解析后的重做。");
    if (misc.length) parts.push(`请帮我核对是否涉及这些问题：${misc.join("；")}。`);
    else if (qs.draft.trim()) parts.push(`我的简答草稿是：${qs.draft.trim()}。`);
    parts.push("请结合课程原讲义帮我定位关键前提或思路卡点，不要只报最终答案。");
    return parts.join("\n");
  }

  function buildTutorPromptForFlashcard(card) {
    const title = document.querySelector("h1")?.textContent || "记忆闪卡";
    const fid = card.dataset.fcId;
    const topic = card.dataset.topic || "";
    const front = studentText(card.querySelector(".fc-front")).replace(/\s+/g, " ");
    return [
      `请用 course-study 帮我解惑。我在复习「${title}」闪卡 ${fid}（主题：${topic}）时有些卡住：`,
      `卡面问题：${front}`,
      "请用直觉和课程里的具体例子帮我重新串一遍它的条件与用途。",
    ].join("\n");
  }

  function copyWithFallback(btn, text, fallbackArea, defaultLabel) {
    if (fallbackArea) {
      fallbackArea.value = text;
      fallbackArea.hidden = false;
    }
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(text).then(() => {
        const span = btn.querySelector("span");
        if (span) {
          span.textContent = "已复制追问提示词";
          window.setTimeout(() => { span.textContent = defaultLabel; }, 2200);
        }
      }).catch(() => { fallbackArea?.select(); });
    } else {
      fallbackArea?.select();
    }
  }

  function openSummary() {
    if (!summaryPanel) return;
    if (state.mode === "practice" && !state.examSubmitted) {
      state.practiceTopicsViewed = true;
      saveState();
    }
    summaryPanel.hidden = false;
    if (summaryToast) summaryToast.hidden = true;
    buildSummary();
    updateRailAndVisibility();
    summaryPanel.scrollIntoView({ block: "start", behavior: "auto" });
  }

  function closeSummary() {
    if (!summaryPanel) return;
    summaryPanel.hidden = true;
    const fbBox = document.querySelector("[data-feedback-export]");
    const fbArea = document.querySelector("[data-feedback-textarea]");
    if (fbBox) fbBox.hidden = true;
    if (fbArea) fbArea.value = "";
    updateRailAndVisibility();
  }

  function finalizeExamSubmit() {
    pinnedFilterQid = "";
    const wasTimerRunning = Boolean(timerHandle);
    if (initialTimerSeconds > 0 && timerSeconds > 0 && timerSeconds < initialTimerSeconds && !wasTimerRunning && !state.examInterrupted) {
      state.examTimerPaused = true;
    }
    if (timerHandle) {
      window.clearInterval(timerHandle);
      timerHandle = 0;
      timerToggle?.setAttribute("aria-pressed", "false");
    }
    if (examConfirm) examConfirm.hidden = true;
    state.examSubmitted = true;

    activeScopeCards().forEach(card => {
      const qs = qState(card.dataset.qid);
      if (isPrelockedFromPractice(qs)) return;
      const qtype = card.dataset.type;
      qs.answeredInMode = "exam";
      qs.submitted = true;
      qs.solutionViewed = true;
      if (state.examInterrupted) qs.examInterrupted = true;
      if (state.examTimerPaused) qs.timerPaused = true;
      if (state.practiceTopicsViewed) qs.topicsExposed = true;
      stampStudyAids(qs);
      if (qtype === "single_choice" || qtype === "multi_select") {
        qs.attempted = qs.selected.length > 0;
        if (qs.attempted) {
          qs.grading = "auto";
          qs.outcome = evaluateChoiceOutcome(card, qs);
        } else {
          qs.grading = "none";
          qs.outcome = "not_attempted";
        }
      } else {
        qs.attempted = Boolean(qs.draft.trim());
        if (qs.attempted) {
          qs.grading = qs.selfEval ? "self_eval" : "pending";
          qs.outcome = qs.selfEval || "ungraded";
        } else {
          qs.grading = "none";
          qs.selfEval = "";
          qs.outcome = "not_attempted";
        }
      }
    });

    saveState();
    renderAllQuestions();
    openSummary();
  }

  // Studio & mode bindings
  function trackNote(event) {
    if (event.type === "auxclick" && event.button !== 1) return;
    if (isExamActive()) {
      event.preventDefault();
      return;
    }
    if (!state.notesOpened) {
      state.notesOpened = true;
      saveState();
      updateBanners();
    }
  }
  document.querySelectorAll(".note-backlink").forEach(link => {
    link.addEventListener("click", trackNote);
    link.addEventListener("auxclick", trackNote);
  });

  function stampStudyAids(qs) {
    if (state.flashcardsViewed) qs.flashcardsViewed = true;
    if (state.notesOpened) qs.notesOpened = true;
  }

  studioTabs.forEach(tab => tab.addEventListener("click", () => {
    if (isExamActive() && tab.dataset.studioTab === "flashcards") return;
    state.studio = tab.dataset.studioTab;
    body.dataset.studio = state.studio;
    studioTabs.forEach(t => t.setAttribute("aria-pressed", String(t === tab)));
    if (quizStage) quizStage.hidden = state.studio !== "quiz";
    if (fcStage) fcStage.hidden = state.studio !== "flashcards";
  }));

  modeButtons.forEach(btn => btn.addEventListener("click", () => {
    const prevMode = state.mode;
    const nextMode = btn.dataset.modeChoice;
    pinnedFilterQid = "";
    if (prevMode === "exam" && nextMode === "practice" && !state.examSubmitted) {
      const hadTimerProgress = initialTimerSeconds > 0 && timerSeconds < initialTimerSeconds;
      const hadExamWork = cards.some(card => {
        const qs = qState(card.dataset.qid);
        return !isPrelockedFromPractice(qs) && (qs.attempted || Boolean(qs.draft.trim()));
      });
      if (hadTimerProgress || hadExamWork || timerHandle) {
        state.examInterrupted = true;
      } else {
        state.practiceTopicsViewed = true;
      }
      stopTimer();
    }
    if (prevMode === "practice" && nextMode === "exam" && !state.examSubmitted && !state.examInterrupted) {
      const hadExamWork = cards.some(card => {
        const qs = qState(card.dataset.qid);
        return qs.answeredInMode === "exam" && (qs.attempted || Boolean(qs.draft.trim()));
      });
      if (!hadExamWork && initialTimerSeconds > 0 && (timerHandle || timerSeconds < initialTimerSeconds)) {
        stopTimer();
        timerSeconds = initialTimerSeconds;
        updateTimerDisplay();
      }
    }
    state.mode = nextMode;
    body.dataset.mode = state.mode;
    if (isExamActive() && state.studio === "flashcards") {
      studioTabs.find(tab => tab.dataset.studioTab === "quiz")?.click();
    }
    if (examConfirm) examConfirm.hidden = true;
    if (state.mode === "exam" && !state.examSubmitted) {
      cards.forEach(card => {
        const qs = qState(card.dataset.qid);
        if (qs.solutionViewed && !qs.answeredInMode) qs.answeredInMode = "practice";
        if (prevMode === "practice" && !qs.solutionViewed && (qs.selected.length || qs.draft.trim())) {
          qs.practiceStarted = true;
        }
      });
    }
    modeButtons.forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
    saveState();
    renderAllQuestions();
    showExamTimeoutPrompt();
    if (summaryPanel && !summaryPanel.hidden) buildSummary();
  }));

  layoutButtons.forEach(btn => btn.addEventListener("click", () => {
    state.layout = btn.dataset.layoutChoice;
    body.dataset.layout = state.layout;
    layoutButtons.forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
    closeSummary();
    updateRailAndVisibility();
  }));

  topicFilter?.addEventListener("change", () => {
    if (isExamActive()) {
      topicFilter.value = "all";
      state.topic = "all";
      return;
    }
    pinnedFilterQid = "";
    state.topic = topicFilter.value;
    if (state.topic !== "all" && !state.practiceTopicsViewed) {
      state.practiceTopicsViewed = true;
      saveState();
    }
    closeSummary();
    updateRailAndVisibility();
  });

  statusButtons.forEach(btn => btn.addEventListener("click", () => {
    pinnedFilterQid = "";
    state.status = btn.dataset.statusFilter;
    statusButtons.forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
    closeSummary();
    updateRailAndVisibility();
  }));

  clearFiltersBtn?.addEventListener("click", () => {
    pinnedFilterQid = "";
    state.topic = "all";
    state.status = "all";
    if (topicFilter) topicFilter.value = "all";
    statusButtons.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.statusFilter === "all")));
    updateRailAndVisibility();
  });

  exitRetryBtn?.addEventListener("click", () => {
    pinnedFilterQid = "";
    Object.entries(state.retryOriginals).forEach(([id, original]) => {
      if (!qState(id).solutionViewed) state.questions[id] = original;
    });
    state.retryQueue = [];
    state.retryOriginals = {};
    if (state.examPriorSubmitted || (state.mode === "exam" && cards.some(c => {
      const qs = qState(c.dataset.qid);
      return qs.solutionViewed && qs.answeredInMode === "exam";
    }))) {
      stopTimer();
      state.examSubmitted = true;
      if (state.examPriorTimerPaused) state.examTimerPaused = true;
      if (typeof state.examPriorTimerSeconds === "number" && initialTimerSeconds > 0) {
        timerSeconds = state.examPriorTimerSeconds;
        updateTimerDisplay();
      }
      if (state.examPriorOvertimeContinued) state.overtimeContinued = true;
    }
    state.examPriorSubmitted = false;
    state.examPriorTimerPaused = false;
    state.examPriorTimerSeconds = null;
    state.examPriorOvertimeContinued = false;
    clearTransientPanels();
    state.topic = "all";
    state.status = "all";
    if (topicFilter) topicFilter.value = "all";
    statusButtons.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.statusFilter === "all")));
    saveState();
    renderAllQuestions();
    if (summaryPanel && !summaryPanel.hidden) buildSummary();
  });

  navGrid?.addEventListener("click", event => {
    const pill = event.target.closest("[data-nav-qid]");
    if (!pill) return;
    pinnedFilterQid = "";
    state.currentId = pill.dataset.navQid;
    closeSummary();
    if (state.layout === "all") {
      cardById(state.currentId)?.scrollIntoView({ block: "start", behavior: "auto" });
    }
  });

  prevQBtn?.addEventListener("click", () => {
    const visible = visibleQuestionCards();
    const idx = visible.findIndex(c => c.dataset.qid === state.currentId);
    if (idx > 0) {
      pinnedFilterQid = "";
      state.currentId = visible[idx - 1].dataset.qid;
      updateRailAndVisibility();
    }
  });

  nextQBtn?.addEventListener("click", () => {
    const visible = visibleQuestionCards();
    const idx = visible.findIndex(c => c.dataset.qid === state.currentId);
    if (idx >= 0 && idx < visible.length - 1) {
      pinnedFilterQid = "";
      state.currentId = visible[idx + 1].dataset.qid;
      updateRailAndVisibility();
    } else if (isExamActive()) {
      examSubmitBtn?.click();
    } else {
      openSummary();
    }
  });

  examSubmitBtn?.addEventListener("click", () => {
    if (!isExamActive()) return;
    const scopeCards = activeScopeCards();
    const examEligible = scopeCards.filter(card => !isPrelockedFromPractice(qState(card.dataset.qid)));
    const prelockedCount = scopeCards.length - examEligible.length;
    const unanswered = examEligible.filter(card => !qState(card.dataset.qid).attempted);
    if (examEligible.length === 0 && examConfirm && examConfirmText) {
      examConfirmText.textContent = "本轮所有题目均已在练习模式展开解析并锁定（计为 0 题独立模考作答），确认交卷仅查看诊断统计。";
      examConfirm.hidden = false;
      closeSummary();
      examConfirm.scrollIntoView({ block: "nearest", behavior: "auto" });
      return;
    }
    if (unanswered.length > 0 && examConfirm && examConfirmText) {
      const nums = unanswered.map(c => `第 ${c.dataset.index} 题`).join("、");
      const extraNote = prelockedCount > 0 ? `（另有 ${prelockedCount} 题为先前练习已锁定，不计入本轮模考）` : "";
      examConfirmText.textContent = `还有 ${unanswered.length} 题未作答（${nums}），交卷后将锁定全卷并展开解析。${extraNote}`;
      examConfirm.hidden = false;
      closeSummary();
      examConfirm.scrollIntoView({ block: "nearest", behavior: "auto" });
      return;
    }
    finalizeExamSubmit();
  });

  confirmExamBtn?.addEventListener("click", finalizeExamSubmit);
  cancelExamBtn?.addEventListener("click", () => {
    if (examConfirm) examConfirm.hidden = true;
    if (isExamTimedOut()) {
      markOvertimeIfNeeded();
      saveState();
      updateBanners();
    }
  });

  openSummaryBtn?.addEventListener("click", openSummary);
  closeSummaryBtn?.addEventListener("click", closeSummary);
  reviewCorrection?.addEventListener("click", () => {
    if (isExamActive() || summaryPanel?.hidden) return;
    const card = activeScopeCards().find(c => c.dataset.qid === reviewCorrection.dataset.targetId);
    if (!card || classifyQuestionEvidence(qState(card.dataset.qid)).bucket !== "incorrect") return;
    if (!visibleQuestionCards().includes(card)) clearFiltersBtn?.click();
    state.currentId = card.dataset.qid;
    closeSummary();
    card.focus({ preventScroll: true });
    card.scrollIntoView({ block: "start", behavior: "auto" });
  });
  document.querySelector("[data-summary-go-submit]")?.addEventListener("click", () => {
    closeSummary();
    examSubmitBtn?.click();
  });

  shuffleQuizBtn?.addEventListener("click", () => {
    if (!container) return;
    for (let i = cards.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [cards[i], cards[j]] = [cards[j], cards[i]];
    }
    cards.forEach(card => {
      container.appendChild(card);
      const pill = navGrid?.querySelector(`[data-nav-qid="${CSS.escape(card.dataset.qid)}"]`);
      if (pill) navGrid.appendChild(pill);
    });
    state.currentId = visibleQuestionCards()[0]?.dataset.qid || cards[0]?.dataset.qid || "";
    closeSummary();
    updateRailAndVisibility();
  });

  cards.forEach(card => {
    const qid = card.dataset.qid;
    const qtype = card.dataset.type;

    card.querySelector("[data-flag-btn]")?.addEventListener("click", () => {
      const qs = qState(qid);
      qs.flagged = !qs.flagged;
      saveState();
      renderQuestionCard(card);
      updateRailAndVisibility();
    });

    card.querySelector("[data-uncertain-btn]")?.addEventListener("click", () => {
      const qs = qState(qid);
      if (isCardLocked(qs)) return;
      qs.uncertain = !qs.uncertain;
      saveState();
      renderQuestionCard(card);
      updateRailAndVisibility();
    });

    card.querySelector("[data-hint-btn]")?.addEventListener("click", () => {
      const qs = qState(qid);
      if (isExamActive() || isCardLocked(qs)) return;
      const total = card.querySelectorAll("[data-hint-item]").length;
      if (qs.hintsShown < total) {
        qs.hintsShown += 1;
        saveState();
        renderQuestionCard(card);
        updateRailAndVisibility();
      }
    });

    card.querySelector("[data-toggle-all-rationales]")?.addEventListener("click", event => {
      const btn = event.currentTarget;
      const next = btn.getAttribute("aria-pressed") !== "true";
      btn.setAttribute("aria-pressed", String(next));
      btn.textContent = next ? "收起其余选项分析" : "展开其余选项分析";
      renderQuestionCard(card);
    });

    card.querySelectorAll("[data-opt-btn]").forEach(btn => {
      btn.addEventListener("click", () => {
        const qs = qState(qid);
        if (isCardLocked(qs)) return;
        const opt = btn.closest(".opt-item");
        const oid = opt.dataset.optId;
        if (qtype === "single_choice") {
          qs.selected = [oid];
          qs.attempted = true;
          qs.submitted = true;
          if (state.mode === "practice") {
            stampStudyAids(qs);
            qs.answeredInMode = "practice";
            qs.solutionViewed = true;
            qs.grading = "auto";
            qs.outcome = evaluateChoiceOutcome(card, qs);
          } else if (isExamActive()) {
            if (state.status === "unanswered") pinnedFilterQid = qid;
            markOvertimeIfNeeded();
            qs.answeredInMode = "exam";
          }
        } else {
          const set = new Set(qs.selected);
          if (set.has(oid)) set.delete(oid); else set.add(oid);
          qs.selected = [...set];
          qs.attempted = qs.selected.length > 0;
          if (isExamActive()) {
            if (state.status === "unanswered") pinnedFilterQid = qid;
            markOvertimeIfNeeded();
            qs.submitted = qs.attempted;
            qs.answeredInMode = qs.attempted ? "exam" : "";
          }
        }
        saveState();
        renderQuestionCard(card);
        updateRailAndVisibility();
      });
    });

    card.querySelector("[data-submit-multi]")?.addEventListener("click", () => {
      const qs = qState(qid);
      if (isExamActive() || isCardLocked(qs) || !qs.selected.length) return;
      qs.attempted = true;
      qs.submitted = true;
      stampStudyAids(qs);
      qs.answeredInMode = "practice";
      qs.solutionViewed = true;
      qs.grading = "auto";
      qs.outcome = evaluateChoiceOutcome(card, qs);
      saveState();
      renderQuestionCard(card);
      updateRailAndVisibility();
    });

    const saInput = card.querySelector("[data-sa-input]");
    saInput?.addEventListener("input", () => {
      const qs = qState(qid);
      if (isCardLocked(qs)) {
        saInput.value = qs.draft;
        return;
      }
      qs.draft = saInput.value;
      qs.attempted = Boolean(qs.draft.trim());
      if (isExamActive()) {
        if (state.status === "unanswered") pinnedFilterQid = qid;
        markOvertimeIfNeeded();
        qs.submitted = qs.attempted;
        qs.answeredInMode = qs.attempted ? "exam" : "";
      }
      saveState();
      updateRailAndVisibility();
    });

    card.querySelector("[data-reveal-sa]")?.addEventListener("click", () => {
      const qs = qState(qid);
      if (isExamActive() || isCardLocked(qs)) return;
      qs.attempted = Boolean(qs.draft.trim());
      qs.submitted = true;
      stampStudyAids(qs);
      qs.answeredInMode = "practice";
      qs.solutionViewed = true;
      if (!qs.attempted) {
        qs.grading = "none";
        qs.selfEval = "";
        qs.outcome = "not_attempted";
      } else {
        qs.grading = qs.selfEval ? "self_eval" : "pending";
        qs.outcome = qs.selfEval || "ungraded";
      }
      saveState();
      renderQuestionCard(card);
      updateRailAndVisibility();
    });

    card.querySelectorAll("[data-kp-check]").forEach((chk, idx) => {
      chk.addEventListener("change", () => {
        const qs = qState(qid);
        const set = new Set(qs.checkedKeyPoints);
        if (chk.checked) set.add(idx); else set.delete(idx);
        qs.checkedKeyPoints = [...set].sort((a, b) => a - b);
        saveState();
      });
    });

    card.querySelectorAll("[data-self-eval]").forEach(btn => {
      btn.addEventListener("click", () => {
        const qs = qState(qid);
        if (!isCardRevealed(qs)) return;
        const val = btn.dataset.selfEval;
        if (!qs.attempted && val !== "incorrect") return;
        qs.submitted = true;
        qs.selfEval = val;
        qs.grading = "self_eval";
        qs.outcome = val;
        saveState();
        renderQuestionCard(card);
        updateRailAndVisibility();
      });
    });

    card.querySelector("[data-copy-tutor-prompt]")?.addEventListener("click", event => {
      copyWithFallback(
        event.currentTarget,
        buildTutorPromptForQuestion(card),
        card.querySelector("[data-tutor-fallback]"),
        "复制追问给 AI 教师"
      );
    });
  });

  document.querySelector("[data-retry-missed]")?.addEventListener("click", () => {
    const targets = [];
    cards.forEach(card => {
      const qid = card.dataset.qid;
      const qs = qState(qid);
      const revealed = isCardRevealed(qs);
      const needsRetry = qs.flagged || qs.uncertain || (revealed && (
        qs.outcome === "incorrect" ||
        qs.outcome === "partial" ||
        qs.outcome === "not_attempted" ||
        qs.outcome === "ungraded"
      ));
      if (needsRetry) targets.push(qid);
    });

    if (!targets.length) {
      if (summaryToast) {
        summaryToast.textContent = "当前没有错题、部分正确、未作答或标星题需要重练。";
        summaryToast.hidden = false;
      }
      return;
    }

    clearTransientPanels();
    targets.forEach(qid => {
      const qs = qState(qid);
      if (!state.retryOriginals[qid] || qs.solutionViewed) {
        state.retryOriginals[qid] = normalizeQState(qs);
      }
      prepareRetry(cardById(qid), qs);
    });

    if (state.mode === "exam" && state.examSubmitted) {
      state.examPriorSubmitted = true;
      state.examPriorTimerPaused = Boolean(state.examTimerPaused);
      state.examPriorTimerSeconds = timerSeconds;
      state.examPriorOvertimeContinued = Boolean(state.overtimeContinued);
    }
    state.retryQueue = targets;
    state.examSubmitted = false;
    state.examTimerPaused = false;
    state.topic = "all";
    state.status = "all";
    state.currentId = targets[0];
    if (topicFilter) topicFilter.value = "all";
    statusButtons.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.statusFilter === "all")));
    if (examConfirm) examConfirm.hidden = true;
    if (timerSeconds <= 0 && initialTimerSeconds > 0) {
      timerSeconds = initialTimerSeconds;
      state.overtimeContinued = false;
      updateTimerDisplay();
    }
    saveState();
    closeSummary();
    renderAllQuestions();
  });

  function stopTimer() {
    if (timerHandle) {
      window.clearInterval(timerHandle);
      timerHandle = 0;
      timerToggle?.setAttribute("aria-pressed", "false");
    }
    updateTimerDisplay();
  }

  function clearTransientPanels() {
    const fbBox = document.querySelector("[data-feedback-export]");
    const fbArea = document.querySelector("[data-feedback-textarea]");
    if (fbBox) fbBox.hidden = true;
    if (fbArea) fbArea.value = "";
    cards.forEach(card => {
      const fb = card.querySelector("[data-tutor-fallback]");
      if (fb) { fb.hidden = true; fb.value = ""; }
      const toggleAll = card.querySelector("[data-toggle-all-rationales]");
      if (toggleAll) {
        toggleAll.setAttribute("aria-pressed", "false");
        toggleAll.textContent = "展开其余选项分析";
      }
    });
  }

  document.querySelector("[data-retry-all]")?.addEventListener("click", () => {
    if (isExamActive()) return;
    pinnedFilterQid = "";
    stopTimer();
    clearTransientPanels();
    cards.forEach(resetCardPreservingExposure);
    state.retryQueue = [];
    state.retryOriginals = {};
    state.examSubmitted = false;
    state.examPriorSubmitted = false;
    state.examPriorTimerPaused = false;
    state.examPriorTimerSeconds = null;
    state.examPriorOvertimeContinued = false;
    state.overtimeContinued = false;
    state.examInterrupted = false;
    state.examTimerPaused = false;
    state.topic = "all";
    state.status = "all";
    if (topicFilter) topicFilter.value = "all";
    statusButtons.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.statusFilter === "all")));
    if (examConfirm) examConfirm.hidden = true;
    timerSeconds = initialTimerSeconds;
    updateTimerDisplay();
    saveState();
    shuffleQuizBtn?.click();
    renderAllQuestions();
  });

  document.querySelector("[data-copy-feedback]")?.addEventListener("click", event => {
    if (isExamActive()) return;
    const btn = event.currentTarget;
    const text = buildFeedbackMarkdown();
    const box = document.querySelector("[data-feedback-export]");
    const area = document.querySelector("[data-feedback-textarea]");
    if (box && area) {
      area.value = text;
      box.hidden = false;
    }
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(text).then(() => {
        const label = btn.querySelector("span");
        if (label) {
          label.textContent = "已复制反馈摘要";
          window.setTimeout(() => { label.textContent = "复制反馈摘要给 AI 规划器"; }, 2200);
        }
      }).catch(() => { area?.select(); });
    } else {
      area?.select();
    }
  });

  // Optional countdown timer
  function updateTimerDisplay() {
    if (timerDisplay) {
      const mins = Math.floor(timerSeconds / 60);
      const secs = timerSeconds % 60;
      timerDisplay.textContent = `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
    }
    if (timerCue) {
      if (timerHandle) timerCue.textContent = "暂停";
      else if (timerSeconds <= 0 && initialTimerSeconds > 0) timerCue.textContent = "已到时";
      else if (timerSeconds < initialTimerSeconds) timerCue.textContent = "继续";
      else timerCue.textContent = "计时";
    }
  }
  timerToggle?.addEventListener("click", () => {
    if (isExamLocked()) return;
    if (timerHandle) {
      if (isExamActive()) state.examTimerPaused = true;
      stopTimer();
      saveState();
      updateBanners();
    } else if (timerSeconds <= 0) {
      stopTimer();
      updateTimerDisplay();
      updateBanners();
      showExamTimeoutPrompt();
    } else {
      timerToggle.setAttribute("aria-pressed", "true");
      timerHandle = window.setInterval(() => {
        if (timerSeconds > 0) {
          timerSeconds -= 1;
          updateTimerDisplay();
          saveState();
        }
        if (timerSeconds <= 0) {
          stopTimer();
          saveState();
          updateBanners();
          showExamTimeoutPrompt();
        }
      }, 1000);
      updateTimerDisplay();
      saveState();
      updateBanners();
    }
  });
  window.addEventListener?.("pagehide", () => { if (timerHandle) saveState(); });
  document.addEventListener?.("visibilitychange", () => { if (document.visibilityState === "hidden" && timerHandle) saveState(); });

  // Flashcards Studio
  const fcCards = [...document.querySelectorAll("[data-fc-card]")];
  const fcStats = document.querySelector("[data-fc-stats]");
  const fcFilterBtns = [...document.querySelectorAll("[data-fc-filter]")];
  const fcDeck = document.querySelector(".fc-deck");
  const fcEmpty = document.querySelector("[data-fc-empty]");
  const fcShowAllBtn = document.querySelector("[data-fc-show-all]");
  const fcPrevBtn = document.querySelector("[data-fc-prev]");
  const fcNextBtn = document.querySelector("[data-fc-next]");

  function visibleFlashcards() {
    return fcCards.filter(card => {
      if (state.fcFilter === "review") {
        return state.flashcards[card.dataset.fcId] !== "known";
      }
      return true;
    });
  }

  function renderFlashcards() {
    if (!fcCards.length) return;
    let known = 0;
    let review = 0;
    fcCards.forEach(card => {
      const mark = state.flashcards[card.dataset.fcId];
      if (mark === "known") known += 1;
      if (mark === "review") review += 1;
      card.querySelectorAll("[data-fc-mark]").forEach(b => {
        b.setAttribute("aria-pressed", String(b.dataset.fcMark === mark));
      });
    });
    if (fcStats) fcStats.textContent = `已熟悉 ${known} / ${fcCards.length} · 待加强 ${review}`;

    const visible = visibleFlashcards();
    if (state.fcIndex >= visible.length) state.fcIndex = Math.max(0, visible.length - 1);
    fcCards.forEach(card => { card.hidden = true; });
    if (fcEmpty) fcEmpty.hidden = visible.length > 0;
    if (fcPrevBtn) fcPrevBtn.disabled = state.fcIndex <= 0 || visible.length === 0;
    if (fcNextBtn) fcNextBtn.disabled = state.fcIndex >= visible.length - 1 || visible.length === 0;
    if (visible.length) {
      const active = visible[state.fcIndex];
      active.hidden = false;
      const pos = active.querySelector(".fc-pos");
      if (pos) pos.textContent = `${state.fcIndex + 1} / ${visible.length}`;
    }
  }

  fcCards.forEach(card => {
    const fid = card.dataset.fcId;
    const flipBtn = card.querySelector("[data-fc-flip]");
    const back = card.querySelector("[data-fc-back]");
    const hintBtn = card.querySelector("[data-fc-hint-btn]");
    const hintBody = card.querySelector("[data-fc-hint-body]");

    hintBtn?.addEventListener("click", () => {
      if (isExamActive() || !hintBody) return;
      hintBody.hidden = !hintBody.hidden;
      hintBtn.setAttribute("aria-expanded", String(!hintBody.hidden));
      if (!hintBody.hidden && !state.flashcardsViewed) {
        state.flashcardsViewed = true;
        saveState();
      }
    });

    flipBtn?.addEventListener("click", () => {
      if (isExamActive() || !back) return;
      back.hidden = !back.hidden;
      flipBtn.setAttribute("aria-expanded", String(!back.hidden));
      flipBtn.textContent = back.hidden ? "显示答案与来源" : "收起答案";
      if (!back.hidden && !state.flashcardsViewed) {
        state.flashcardsViewed = true;
        saveState();
      }
    });

    card.querySelectorAll("[data-fc-mark]").forEach(btn => {
      btn.addEventListener("click", () => {
        const nextMark = btn.dataset.fcMark;
        state.flashcards[fid] = nextMark;
        saveState();
        const stayInFilter = !(state.fcFilter === "review" && nextMark === "known");
        const visible = visibleFlashcards();
        if (stayInFilter && state.fcIndex < visible.length - 1) state.fcIndex += 1;
        renderFlashcards();
      });
    });

    card.querySelector("[data-fc-tutor-prompt]")?.addEventListener("click", event => {
      copyWithFallback(
        event.currentTarget,
        buildTutorPromptForFlashcard(card),
        card.querySelector("[data-fc-tutor-fallback]"),
        "复制追问给 AI 教师"
      );
    });
  });

  fcFilterBtns.forEach(btn => btn.addEventListener("click", () => {
    state.fcFilter = btn.dataset.fcFilter;
    state.fcIndex = 0;
    fcFilterBtns.forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
    renderFlashcards();
  }));

  fcShowAllBtn?.addEventListener("click", () => {
    state.fcFilter = "all";
    state.fcIndex = 0;
    fcFilterBtns.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.fcFilter === "all")));
    renderFlashcards();
  });

  document.querySelector("[data-fc-shuffle]")?.addEventListener("click", () => {
    if (!fcDeck) return;
    for (let i = fcCards.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [fcCards[i], fcCards[j]] = [fcCards[j], fcCards[i]];
    }
    fcCards.forEach(c => fcDeck.appendChild(c));
    state.fcIndex = 0;
    renderFlashcards();
  });

  fcPrevBtn?.addEventListener("click", () => {
    if (state.fcIndex > 0) { state.fcIndex -= 1; renderFlashcards(); }
  });
  fcNextBtn?.addEventListener("click", () => {
    const visible = visibleFlashcards();
    if (state.fcIndex < visible.length - 1) { state.fcIndex += 1; renderFlashcards(); }
  });

  function restartQuiz(erase) {
    pinnedFilterQid = "";
    stopTimer();
    clearTransientPanels();
    if (erase) {
      removeStorage(storageKey);
      historyUnknown = true;
      state.questions = {};
    } else {
      // A new worksheet keeps exposure evidence, including page-level aids and any pending retry's original attempt.
      cards.forEach(resetCardPreservingExposure);
    }
    state.flashcards = {};
    state.retryQueue = [];
    state.retryOriginals = {};
    state.examSubmitted = false;
    state.examPriorSubmitted = false;
    state.examPriorTimerPaused = false;
    state.examPriorTimerSeconds = null;
    state.examPriorOvertimeContinued = false;
    state.overtimeContinued = false;
    state.solutionsPrinted = false;
    state.examInterrupted = false;
    state.examTimerPaused = false;
    state.practiceTopicsViewed = false;
    state.flashcardsViewed = false;
    state.notesOpened = false;
    state.topic = "all";
    state.status = "all";
    state.fcIndex = 0;
    if (topicFilter) topicFilter.value = "all";
    statusButtons.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.statusFilter === "all")));
    if (examConfirm) examConfirm.hidden = true;
    fcCards.forEach(card => {
      const back = card.querySelector("[data-fc-back]");
      const flip = card.querySelector("[data-fc-flip]");
      const hintBody = card.querySelector("[data-fc-hint-body]");
      const hintBtn = card.querySelector("[data-fc-hint-btn]");
      const fb = card.querySelector("[data-fc-tutor-fallback]");
      if (back) back.hidden = true;
      if (flip) { flip.setAttribute("aria-expanded", "false"); flip.textContent = "显示答案与来源"; }
      if (hintBody) hintBody.hidden = true;
      if (hintBtn) hintBtn.setAttribute("aria-expanded", "false");
      if (fb) { fb.hidden = true; fb.value = ""; }
    });
    timerSeconds = initialTimerSeconds;
    updateTimerDisplay();
    closeSummary();
    renderAllQuestions();
    renderFlashcards();
    saveState();
  }

  resetBtn?.addEventListener("click", () => restartQuiz(false));
  document.getElementById("erase-progress")?.addEventListener("click", () => {
    if (window.confirm("清除这份测验在本机的全部答案、草稿和闪卡记录？此操作无法撤销。只想重练请选「重新做题」。")) restartQuiz(true);
  });

  // Keyboard shortcuts
  document.addEventListener("keydown", event => {
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    const activeEl = document.activeElement;
    if (activeEl && (activeEl.tagName === "TEXTAREA" || activeEl.tagName === "INPUT" || activeEl.tagName === "SELECT")) {
      return;
    }
    const isInteractiveFocus = Boolean(
      activeEl && (
        activeEl.tagName === "BUTTON" || activeEl.tagName === "A" || activeEl.tagName === "SUMMARY" ||
        activeEl.closest?.("button, a, summary")
      )
    );
    if (state.studio === "quiz" && summaryPanel?.hidden && state.layout === "focus") {
      const card = cardById(state.currentId);
      if (!card || card.hidden) return;
      if (event.key === "ArrowLeft") {
        prevQBtn?.click();
      } else if (event.key === "ArrowRight") {
        nextQBtn?.click();
      } else if (event.key.toLowerCase() === "f") {
        card.querySelector("[data-flag-btn]")?.click();
      } else if (event.key.toLowerCase() === "g") {
        card.querySelector("[data-uncertain-btn]")?.click();
      } else if (event.key.toLowerCase() === "h") {
        card.querySelector("[data-hint-btn]")?.click();
      } else if (/^[1-8]$/.test(event.key)) {
        const idx = Number(event.key) - 1;
        const btns = [...card.querySelectorAll("[data-opt-btn]")];
        if (btns[idx]) btns[idx].click();
      }
    } else if (state.studio === "flashcards") {
      const visible = visibleFlashcards();
      const activeCard = visible[state.fcIndex];
      if (!activeCard) return;
      if (event.key === " ") {
        if (isInteractiveFocus) return;
        event.preventDefault();
        activeCard.querySelector("[data-fc-flip]")?.click();
      } else if (event.key.toLowerCase() === "h") {
        activeCard.querySelector("[data-fc-hint-btn]")?.click();
      } else if (event.key === "1") {
        activeCard.querySelector('[data-fc-mark="review"]')?.click();
      } else if (event.key === "2") {
        activeCard.querySelector('[data-fc-mark="known"]')?.click();
      } else if (event.key === "ArrowLeft") {
        fcPrevBtn?.click();
      } else if (event.key === "ArrowRight") {
        fcNextBtn?.click();
      }
    }
  });

  restoreState();
  updateTimerDisplay();
  modeButtons.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.modeChoice === state.mode)));
  body.dataset.mode = state.mode;
  if (cards.length) renderAllQuestions();
  showExamTimeoutPrompt();
  if (fcCards.length) renderFlashcards();
})();
