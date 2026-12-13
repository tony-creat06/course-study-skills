// Retry transitions preserve earlier exposure while clearing only the active attempt.
function createQuizRetry({ state, qState, normalizeQState, collectMisconceptions }) {
  function prepareRetry(card, qs) {
    const hadRevealedAttempt = Boolean(qs.solutionViewed);
    if (!qs.firstAttempt && hadRevealedAttempt) {
      qs.firstAttempt = {
        attempted: qs.attempted,
        hintsShown: qs.hintsShown,
        solutionViewed: qs.solutionViewed,
        exposedViaPrint: Boolean(qs.exposedViaPrint),
        examInterrupted: Boolean(qs.examInterrupted),
        timerPaused: Boolean(qs.timerPaused),
        topicsExposed: Boolean(qs.topicsExposed),
        flashcardsViewed: Boolean(qs.flashcardsViewed),
        notesOpened: Boolean(qs.notesOpened),
        practiceStarted: Boolean(qs.practiceStarted),
        grading: qs.grading,
        outcome: qs.outcome || "ungraded",
        uncertain: Boolean(qs.uncertain),
        selected: [...qs.selected],
        misconceptions: card ? collectMisconceptions(card, qs) : [],
      };
    }
    if (hadRevealedAttempt) {
      qs.retryCount += 1;
    }
    if (!qs.solutionViewed && (qs.selected.length || qs.draft.trim())) qs.practiceStarted = true;
    qs.answeredInMode = "";
    qs.selected = [];
    qs.submitted = false;
    qs.attempted = false;
    qs.uncertain = false;
    if (qs.solutionViewed) qs.hintsShown = 0;
    qs.draft = "";
    qs.solutionViewed = false;
    qs.grading = "none";
    qs.selfEval = "";
    qs.outcome = "";
    qs.checkedKeyPoints = [];
    qs.timerPaused = false;
  }

  function resetCardPreservingExposure(card) {
    const id = card.dataset.qid;
    const prev = qState(id);
    if (state.retryOriginals[id] && !prev.solutionViewed) {
      const restored = normalizeQState(state.retryOriginals[id]);
      if (prev.exposedViaPrint) restored.exposedViaPrint = true;
      if (prev.flashcardsViewed) restored.flashcardsViewed = true;
      if (prev.notesOpened) restored.notesOpened = true;
      if (prev.topicsExposed) restored.topicsExposed = true;
      if (prev.examInterrupted) restored.examInterrupted = true;
      state.questions[id] = restored;
    }
    const qs = qState(id);
    if (state.solutionsPrinted) qs.exposedViaPrint = true;
    if (state.flashcardsViewed) qs.flashcardsViewed = true;
    if (state.notesOpened) qs.notesOpened = true;
    if (state.practiceTopicsViewed) qs.topicsExposed = true;
    if (state.examInterrupted) qs.examInterrupted = true;
    prepareRetry(card, qs);
    qs.flagged = false;
  }

  return { prepareRetry, resetCardPreservingExposure };
}
