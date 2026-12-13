(() => {
  "use strict";

  const content = document.getElementById("chapter-content");
  if (!content) return;

  content.querySelectorAll(".parameter-plot").forEach(plot => {
    const slider = plot.querySelector("input");
    const output = plot.querySelector("output");
    const curves = [...plot.querySelectorAll("[data-curve]")];
    if (!slider || !output || !curves.length) return;
    function draw() {
      const index = Math.max(0, Math.min(curves.length - 1, Number(slider.value) || 0));
      curves.forEach((curve, i) => curve.setAttribute("opacity", i === index ? "1" : "0"));
      const baseline = plot.querySelector("[data-baseline]");
      if (baseline) {
        baseline.setAttribute("opacity", index === 0 ? "0" : "0.65");
        const comp = plot.querySelector("[data-comparison]");
        if (comp) comp.hidden = index === 0;
      }
      output.textContent = curves[index].dataset.curve;
      slider.setAttribute("aria-valuetext", output.textContent);
    }
    slider.addEventListener("input", draw);
    slider.hidden = false;
    draw();
  });

  const panels = [...content.querySelectorAll(".view-panel[data-panel]")];
  const viewButtons = [...document.querySelectorAll("button[data-view-choice]")];
  const fullPanel = panels.find(panel => panel.dataset.panel === "full");
  const sections = fullPanel ? [...fullPanel.querySelectorAll(".note-section")] : [];
  const readingLocations = fullPanel ? [...fullPanel.querySelectorAll(".note-section, .term-index")] : [];
  const tools = document.getElementById("reading-tools");
  const contents = document.getElementById("chapter-contents");
  const navigation = document.getElementById("chapter-nav");
  const sidebar = navigation?.closest(".sidebar");
  const search = document.getElementById("chapter-search");
  const searchStatus = document.getElementById("search-status");
  const initialStatus = searchStatus?.textContent.trim() || "输入关键词筛选本章小节；清空搜索可恢复全文。";
  const hintButtons = [...content.querySelectorAll("button[data-reveal-hint]")];
  const hintLabels = new Map(hintButtons.map(button => [button, button.textContent]));
  const initiallyDisabled = new Map(hintButtons.map(button => [button, button.disabled]));
  const mobileLayout = window.matchMedia("(max-width: 52rem)");
  const printMedia = window.matchMedia("print");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const progressBar = document.getElementById("reading-progress-bar");
  const backToTop = document.getElementById("back-to-top");
  const themeBtn = document.getElementById("theme-toggle");
  const fontDecBtn = document.getElementById("font-dec");
  const fontIncBtn = document.getElementById("font-inc");
  let printSnapshot = null;
  let locationObserver = null;
  let observedHeight = 0;
  let locationFrame = 0;

  function readStorage(key) {
    try { return window.localStorage.getItem(key); } catch { return null; }
  }
  function writeStorage(key, value) {
    try { window.localStorage.setItem(key, value); } catch { /* Ignore restricted storage. */ }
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
      if (label) label.textContent = isDark ? "浅色" : "深色";
    }
  }
  applyTheme(readStorage("botanical-studio-theme"));
  themeBtn?.addEventListener("click", () => {
    const isDark = document.documentElement.dataset.theme === "dark" ||
      (!document.documentElement.dataset.theme && window.matchMedia("(prefers-color-scheme: dark)").matches);
    applyTheme(isDark ? "light" : "dark");
  });

  const scales = [0.92, 1, 1.08, 1.18];
  let scaleIndex = 1;
  const savedScale = Number(readStorage("botanical-note-scale"));
  if (scales.includes(savedScale)) scaleIndex = scales.indexOf(savedScale);
  function applyFontScale() {
    document.documentElement.style.setProperty("--note-scale", String(scales[scaleIndex]));
    writeStorage("botanical-note-scale", String(scales[scaleIndex]));
    if (fontDecBtn) fontDecBtn.disabled = scaleIndex === 0;
    if (fontIncBtn) fontIncBtn.disabled = scaleIndex === scales.length - 1;
  }
  applyFontScale();
  fontDecBtn?.addEventListener("click", () => {
    if (scaleIndex > 0) { scaleIndex -= 1; applyFontScale(); }
  });
  fontIncBtn?.addEventListener("click", () => {
    if (scaleIndex < scales.length - 1) { scaleIndex += 1; applyFontScale(); }
  });

  const normalize = value => value.normalize("NFKC").toLocaleLowerCase().replace(/\s+/g, " ").trim();
  const searchIndex = new Map(sections.map(section => [
    section,
    normalize(`${section.textContent} ${section.dataset.searchAliases || ""}`)
  ]));

  function hintsFor(button) {
    const task = button.closest(".recall-task");
    return task ? [...task.querySelectorAll(".hint")] : [];
  }

  hintButtons.forEach((button, index) => {
    const hints = hintsFor(button);
    hints.forEach((hint, number) => {
      if (!hint.id) hint.id = `recall-hint-${index + 1}-${number + 1}`;
    });
    button.setAttribute("aria-controls", hints.map(hint => hint.id).join(" "));
    button.setAttribute("aria-expanded", String(hints.some(hint => !hint.hidden)));
  });
  navigation?.querySelectorAll("a[data-recall-label]").forEach(link => {
    link.dataset.fullTitle = link.textContent;
  });

  panels.forEach(panel => {
    if (!panel.id) panel.id = `view-${panel.dataset.panel}`;
    viewButtons.filter(button => button.dataset.viewChoice === panel.dataset.panel)
      .forEach(button => button.setAttribute("aria-controls", panel.id));
  });

  function clearTutorDraft(area) {
    area.hidden = true;
    area.value = "";
  }

  function resetRecall() {
    content.querySelectorAll(".recall-task [data-note-tutor-fallback]").forEach(clearTutorDraft);
    content.querySelectorAll(".recall-task details.answer").forEach(answer => { answer.open = false; });
    content.querySelectorAll(".recall-task .hint").forEach(hint => { hint.hidden = true; });
    hintButtons.forEach(button => {
      button.disabled = initiallyDisabled.get(button);
      button.textContent = hintLabels.get(button);
      button.setAttribute("aria-expanded", "false");
    });
  }

  function setView(choice) {
    const next = panels.some(panel => panel.dataset.panel === choice) ? choice : "full";
    if (next === "recall" && document.body.dataset.view !== "recall") resetRecall();
    panels.forEach(panel => { panel.hidden = panel.dataset.panel !== next; });
    viewButtons.forEach(button => button.setAttribute("aria-pressed", String(button.dataset.viewChoice === next)));
    document.body.dataset.view = next;
    navigation?.querySelectorAll("a[data-recall-label]").forEach(link => {
      link.textContent = next === "recall" ? link.dataset.recallLabel : link.dataset.fullTitle;
    });
    if (next !== "full") markLocation("");
    else queueLocationRefresh();
    updateReadingProgress();
  }

  function markLocation(id) {
    let activeLink = null;
    let changed = false;
    navigation?.querySelectorAll("a[href^='#']").forEach(link => {
      if (link.getAttribute("href") === `#${id}`) {
        changed = link.getAttribute("aria-current") !== "location";
        link.setAttribute("aria-current", "location");
        activeLink = link;
      } else link.removeAttribute("aria-current");
    });
    if (!changed || !activeLink || !sidebar || mobileLayout.matches || !contents?.open) return;
    const container = sidebar.getBoundingClientRect();
    const link = activeLink.getBoundingClientRect();
    if (link.top < container.top) sidebar.scrollTop += link.top - container.top;
    else if (link.bottom > container.bottom) sidebar.scrollTop += link.bottom - container.bottom;
  }

  function updateReadingProgress() {
    const doc = document.documentElement;
    const scrollTop = window.scrollY || doc.scrollTop || 0;
    const maxScroll = Math.max(1, doc.scrollHeight - window.innerHeight);
    if (progressBar) {
      const pct = document.body.dataset.view === "full"
        ? Math.min(100, Math.max(0, Math.round((scrollTop / maxScroll) * 100)))
        : 0;
      progressBar.style.inlineSize = `${pct}%`;
    }
    if (backToTop) backToTop.hidden = scrollTop < 420;
  }

  function queueLocationRefresh() {
    updateReadingProgress();
    if (printSnapshot || printMedia.matches || locationFrame) return;
    locationFrame = window.requestAnimationFrame(() => {
      locationFrame = 0;
      if (printSnapshot || printMedia.matches) return;
      const height = Math.max(2, window.innerHeight);
      const readingLine = Math.max(1, Math.min(120, Math.round(height * 0.2)));
      if (typeof window.IntersectionObserver === "function" && (!locationObserver || height !== observedHeight)) {
        locationObserver?.disconnect();
        observedHeight = height;
        locationObserver = new IntersectionObserver(queueLocationRefresh, {
          rootMargin: `-${readingLine}px 0px -${Math.max(0, height - readingLine - 1)}px 0px`,
          threshold: 0
        });
        readingLocations.forEach(section => locationObserver.observe(section));
      }
      if (document.body.dataset.view !== "full") {
        markLocation("");
        return;
      }
      const visible = readingLocations.filter(section => !section.hidden);
      let current = visible[0];
      for (const section of visible) {
        if (section.getBoundingClientRect().top <= readingLine) current = section;
        else break;
      }
      markLocation(current?.id || "");
    });
  }

  function updateSearchHighlights(terms) {
    if (typeof window.Highlight !== "function" || !CSS?.highlights) return;
    CSS.highlights.delete("note-search");
    if (!terms.length || !fullPanel) return;
    const ranges = [];
    const walker = document.createTreeWalker(fullPanel, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        const el = node.parentElement;
        if (!el || el.closest("math, script, style, [hidden]")) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      }
    });
    let node;
    while ((node = walker.nextNode())) {
      const text = node.nodeValue || "";
      const lower = text.toLocaleLowerCase();
      for (const term of terms) {
        if (!term) continue;
        let idx = lower.indexOf(term);
        while (idx !== -1 && ranges.length < 250) {
          const end = Math.min(text.length, idx + term.length);
          if (idx >= 0 && idx < end && end <= text.length) {
            try {
              const range = document.createRange();
              range.setStart(node, idx);
              range.setEnd(node, end);
              ranges.push(range);
            } catch { /* Skip text node if locale case-mapping shifts UTF-16 offsets. */ }
          }
          idx = lower.indexOf(term, idx + term.length);
        }
      }
    }
    if (ranges.length) CSS.highlights.set("note-search", new Highlight(...ranges));
  }

  function filterSections() {
    const query = normalize(search?.value || "");
    const terms = query.split(" ").filter(Boolean);
    let matches = 0;
    sections.forEach(section => {
      const matched = terms.every(term => searchIndex.get(section).includes(term));
      section.hidden = !matched;
      if (matched) matches += 1;
    });
    if (searchStatus) {
      searchStatus.textContent = !query ? initialStatus : matches
        ? `找到 ${matches} / ${sections.length} 个相关小节。清空搜索可恢复全文。`
        : "没有找到匹配小节。请换一个关键词，或清空搜索恢复全文。";
    }
    const glossary = fullPanel?.querySelector(".term-index");
    if (glossary) glossary.hidden = Boolean(query);
    if (query) markLocation("");
    updateSearchHighlights(terms);
    queueLocationRefresh();
  }

  function clearSearch() {
    if (search) search.value = "";
    filterSections();
  }

  function openSection(id, updateHash = true) {
    const section = sections.find(item => item.id === id);
    if (!section) return;
    clearSearch();
    setView("full");
    if (mobileLayout.matches && contents) contents.open = false;
    markLocation(id);
    const heading = section.querySelector("h2, h3") || section;
    if (!heading.hasAttribute("tabindex")) heading.setAttribute("tabindex", "-1");
    heading.focus({ preventScroll: true });
    section.scrollIntoView({ block: "start", behavior: "auto" });
    if (updateHash) {
      try { window.history.replaceState(null, "", `#${encodeURIComponent(id)}`); }
      catch { /* Reading still works when the host disallows history changes. */ }
    }
  }

  function noteTarget(id) {
    const target = document.getElementById(id);
    if (!target || !fullPanel?.contains(target)) return null;
    return id === "note-terms" || target.matches(".numbered-equation, .term-index tr[id]") ? target : null;
  }

  function openNoteTarget(id, updateHash = true) {
    const target = noteTarget(id);
    if (!target) return;
    clearSearch();
    setView("full");
    for (let ancestor = target.parentElement; ancestor && ancestor !== fullPanel; ancestor = ancestor.parentElement) {
      if (ancestor.tagName === "DETAILS") ancestor.open = true;
    }
    if (target.id === "note-terms") target.querySelector("details")?.setAttribute("open", "");
    if (mobileLayout.matches && contents) contents.open = false;
    if (!target.hasAttribute("tabindex")) target.setAttribute("tabindex", "-1");
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "start", behavior: "auto" });
    queueLocationRefresh();
    if (updateHash) {
      try { window.history.replaceState(null, "", `#${encodeURIComponent(id)}`); }
      catch { /* Reading still works when the host disallows history changes. */ }
    }
  }

  viewButtons.forEach(button => button.addEventListener("click", () => setView(button.dataset.viewChoice)));
  search?.addEventListener("input", () => {
    setView("full");
    filterSections();
  });

  navigation?.addEventListener("click", event => {
    const link = event.target.closest("a[href^='#']");
    if (!link || !navigation.contains(link) || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const id = link.getAttribute("href").slice(1);
    if (!sections.some(section => section.id === id)) return;
    event.preventDefault();
    openSection(id);
  });

  document.querySelectorAll("a[data-open-section]").forEach(link => link.addEventListener("click", event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const id = link.dataset.openSection;
    if (!sections.some(section => section.id === id)) return;
    event.preventDefault();
    openSection(id);
  }));

  let refPeek = null;
  let refPeekOpener = null;

  function ensureRefPeek() {
    if (refPeek || typeof document.createElement !== "function") return refPeek;
    const aside = document.createElement("aside");
    aside.className = "ref-peek";
    aside.id = "ref-peek";
    aside.setAttribute("role", "dialog");
    aside.setAttribute("aria-label", "公式与术语速览");
    aside.hidden = true;

    const head = document.createElement("div");
    head.className = "ref-peek-head";
    const titleEl = document.createElement("strong");
    titleEl.className = "ref-peek-title";
    titleEl.dataset.peekTitle = "";
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "ghost-btn ref-peek-close";
    closeBtn.dataset.peekClose = "";
    closeBtn.textContent = "关闭";
    head.append(titleEl, closeBtn);

    const bodyEl = document.createElement("div");
    bodyEl.className = "ref-peek-body";
    bodyEl.dataset.peekBody = "";

    const foot = document.createElement("div");
    foot.className = "ref-peek-foot";
    const jumpBtn = document.createElement("button");
    jumpBtn.type = "button";
    jumpBtn.className = "ghost-btn";
    jumpBtn.dataset.peekJump = "";
    jumpBtn.textContent = "跳转到原文位置";
    const hintEl = document.createElement("span");
    hintEl.className = "ref-peek-hint";
    hintEl.textContent = "Esc 关闭";
    foot.append(jumpBtn, hintEl);

    aside.append(head, bodyEl, foot);
    document.body.appendChild(aside);

    closeBtn.addEventListener("click", () => closeRefPeek(true));
    jumpBtn.addEventListener("click", () => {
      const targetId = aside.dataset.targetId || "";
      closeRefPeek(false);
      if (targetId) openNoteTarget(targetId);
    });
    refPeek = aside;
    return refPeek;
  }

  function closeRefPeek(restoreFocus = false) {
    if (!refPeek || refPeek.hidden) return;
    refPeek.hidden = true;
    delete refPeek.dataset.targetId;
    if (restoreFocus && refPeekOpener && typeof refPeekOpener.focus === "function") {
      refPeekOpener.focus();
    }
    refPeekOpener = null;
  }

  function appendClonedChildren(container, source, skipOpenSection = false) {
    if (!source) return false;
    let added = false;
    const nodes = source.childNodes ? [...source.childNodes] : [...(source.children || [])];
    nodes.forEach(child => {
      if (child.nodeType === 3) {
        if ((child.nodeValue || "").trim()) {
          container.appendChild(document.createTextNode(child.nodeValue));
          added = true;
        }
        return;
      }
      if (child.nodeType !== 1) return;
      if (skipOpenSection && child.tagName === "P" && child.querySelector("[data-open-section]")) return;
      const clone = child.cloneNode(true);
      container.appendChild(clone);
      added = true;
    });
    return added;
  }

  function openRefPeek(id, opener) {
    const target = noteTarget(id);
    if (!target) return false;
    const peek = ensureRefPeek();
    if (!peek) return false;
    if (!peek.hidden && peek.dataset.targetId === id) {
      closeRefPeek(true);
      return true;
    }
    const titleEl = peek.querySelector("[data-peek-title]");
    const bodyEl = peek.querySelector("[data-peek-body]");
    bodyEl.textContent = "";

    if (target.matches(".numbered-equation")) {
      titleEl.textContent = target.getAttribute("aria-label") || "公式速览";
      const eqClone = target.cloneNode(true);
      eqClone.removeAttribute("id");
      eqClone.removeAttribute("tabindex");
      bodyEl.appendChild(eqClone);
      if (target.nextElementSibling?.matches(".equation-conditions")) {
        bodyEl.appendChild(target.nextElementSibling.cloneNode(true));
      }
    } else {
      const zh = target.querySelector(".term-name strong")?.textContent || "术语速览";
      const en = target.querySelector(".term-name small")?.textContent || "";
      titleEl.textContent = en ? `${zh} · ${en}` : zh;
      const sym = target.querySelector(".term-symbol");
      const symText = (sym?.textContent || "").trim();
      if (sym && symText && symText !== "—") {
        const block = document.createElement("div");
        block.className = "ref-peek-section";
        const lbl = document.createElement("strong");
        lbl.textContent = "符号与单位：";
        block.appendChild(lbl);
        if (!appendClonedChildren(block, sym)) {
          const span = document.createElement("span");
          span.textContent = symText;
          block.appendChild(span);
        }
        bodyEl.appendChild(block);
      }
      const meaning = target.querySelector(".term-meaning");
      if (meaning) {
        const block = document.createElement("div");
        block.className = "ref-peek-section";
        appendClonedChildren(block, meaning, true);
        bodyEl.appendChild(block);
      }
      const cond = target.querySelector(".term-condition");
      const condText = (cond?.textContent || "").trim();
      if (cond && condText && condText !== "—") {
        const block = document.createElement("div");
        block.className = "ref-peek-section ref-peek-cond";
        const lbl = document.createElement("strong");
        lbl.textContent = "条件与范围：";
        block.appendChild(lbl);
        appendClonedChildren(block, cond);
        bodyEl.appendChild(block);
      }
    }

    peek.dataset.targetId = id;
    peek.hidden = false;
    refPeekOpener = opener || null;
    peek.querySelector("[data-peek-close]")?.focus?.();
    return true;
  }

  document.addEventListener("click", event => {
    const link = event.target.closest("a[data-note-target]");
    if (link && !event.defaultPrevented && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
      const id = link.dataset.noteTarget;
      if (!noteTarget(id)) return;
      event.preventDefault();
      if (id === "note-terms" || navigation?.contains(link)) {
        closeRefPeek(false);
        openNoteTarget(id);
      } else {
        openRefPeek(id, link);
      }
      return;
    }
    if (refPeek && !refPeek.hidden && !refPeek.contains(event.target)) {
      closeRefPeek(false);
    }
  });

  hintButtons.forEach(button => button.addEventListener("click", () => {
    const hints = hintsFor(button);
    const nextHint = hints.find(hint => hint.hidden);
    if (!nextHint) return;
    nextHint.hidden = false;
    const complete = hints.every(hint => !hint.hidden);
    button.disabled = complete;
    button.textContent = complete ? "已显示全部提示" : "再看一条提示";
    button.setAttribute("aria-expanded", "true");
  }));

  // Recall Focus-Card Deck & Triage
  const recallTasks = [...content.querySelectorAll(".recall-task")];
  const recallLayoutBtns = [...content.querySelectorAll("[data-recall-layout]")];
  const recallFilterBtn = content.querySelector("[data-recall-filter]");
  const recallProgress = content.querySelector("[data-recall-progress]");
  const recallDeckNav = content.querySelector("[data-recall-deck-nav]");
  const recallDeckPos = content.querySelector("[data-recall-deck-pos]");
  const recallPrevBtn = content.querySelector("[data-recall-prev]");
  const recallNextBtn = content.querySelector("[data-recall-next]");
  const recallMarks = new Map();
  const recallStorageKey = `${document.body.dataset.storageKey || "lecture-notes-default"}:recall`;
  let recallLayout = "list";
  let recallOnlyReview = false;
  let recallDeckIndex = 0;

  function recallTaskKey(task, idx) {
    const base = task.dataset.recallId || `recall-${idx}`;
    const ver = task.dataset.recallVersion || "";
    return ver ? `${base}@${ver}` : base;
  }
  function restoreRecallMarks() {
    const raw = readStorage(recallStorageKey);
    if (!raw) return;
    try {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") {
        recallTasks.forEach((task, idx) => {
          const val = parsed[recallTaskKey(task, idx)];
          if (val === "review" || val === "known") recallMarks.set(task, val);
        });
      }
    } catch { /* Ignore corrupted local storage. */ }
  }
  function saveRecallMarks() {
    const payload = {};
    recallTasks.forEach((task, idx) => {
      const val = recallMarks.get(task);
      if (val === "review" || val === "known") payload[recallTaskKey(task, idx)] = val;
    });
    writeStorage(recallStorageKey, JSON.stringify(payload));
  }
  restoreRecallMarks();

  function renderRecallState() {
    if (!recallTasks.length) return;
    let known = 0;
    const visible = [];
    recallTasks.forEach(task => {
      const mark = recallMarks.get(task) || "";
      if (mark === "known") known += 1;
      task.querySelectorAll("[data-recall-mark]").forEach(btn => {
        btn.setAttribute("aria-pressed", String(btn.dataset.recallMark === mark));
      });
      const match = !recallOnlyReview || mark !== "known";
      if (match) visible.push(task);
    });
    if (recallProgress) {
      recallProgress.textContent = recallOnlyReview && visible.length === 0
        ? "全部已标记为顺畅复述（点击筛选按钮恢复查看全部）"
        : `${known} / ${recallTasks.length} 顺畅复述`;
    }
    if (recallDeckIndex >= visible.length) recallDeckIndex = Math.max(0, visible.length - 1);
    recallTasks.forEach(task => {
      if (recallLayout === "deck") {
        task.hidden = visible[recallDeckIndex] !== task;
      } else {
        task.hidden = !visible.includes(task);
      }
    });
    if (recallDeckNav) recallDeckNav.hidden = recallLayout !== "deck" || visible.length === 0;
    if (recallDeckPos) recallDeckPos.textContent = `${visible.length ? recallDeckIndex + 1 : 0} / ${visible.length}`;
    if (recallPrevBtn) recallPrevBtn.disabled = recallDeckIndex <= 0;
    if (recallNextBtn) recallNextBtn.disabled = recallDeckIndex >= visible.length - 1;
  }

  recallLayoutBtns.forEach(btn => btn.addEventListener("click", () => {
    recallLayout = btn.dataset.recallLayout;
    recallLayoutBtns.forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
    renderRecallState();
  }));
  recallFilterBtn?.addEventListener("click", () => {
    recallOnlyReview = !recallOnlyReview;
    recallFilterBtn.setAttribute("aria-pressed", String(recallOnlyReview));
    recallDeckIndex = 0;
    renderRecallState();
  });
  recallPrevBtn?.addEventListener("click", () => {
    if (recallDeckIndex > 0) { recallDeckIndex -= 1; renderRecallState(); }
  });
  recallNextBtn?.addEventListener("click", () => {
    recallDeckIndex += 1;
    renderRecallState();
  });
  recallTasks.forEach(task => {
    task.querySelectorAll("[data-recall-mark]").forEach(btn => {
      btn.addEventListener("click", () => {
        const markValue = btn.dataset.recallMark;
        const next = recallMarks.get(task) === markValue ? "" : markValue;
        recallMarks.set(task, next);
        saveRecallMarks();
        const leavesFilteredDeck = recallOnlyReview && next === "known";
        if (recallLayout === "deck" && next && !leavesFilteredDeck) recallDeckIndex += 1;
        renderRecallState();
      });
    });
  });

  // Optional Note Concept-Check Quiz
  const nqItems = [...content.querySelectorAll("[data-nq-item]")];
  const nqScore = content.querySelector("[data-nq-score]");
  const nqShowAllBtn = content.querySelector("[data-nq-show-all]");
  const nqResults = new Map();
  // Session-only context. Reloading a note cannot establish a first independent attempt.
  const nqHinted = new Set();
  const nqReviewed = new Set();
  const nqAnswers = new Map();

  function copyTutorPrompt(btn, text, fallbackArea) {
    if (fallbackArea) {
      fallbackArea.value = text;
      fallbackArea.hidden = false;
    }
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(text).then(() => {
        const span = btn.querySelector("span");
        if (span) {
          span.textContent = "已复制追问提示词";
          window.setTimeout(() => { span.textContent = "复制追问给 AI 教师"; }, 2200);
        }
      }).catch(() => { fallbackArea?.select?.(); });
    } else {
      fallbackArea?.select?.();
    }
  }

  content.querySelectorAll("[data-note-tutor-prompt]").forEach(btn => {
    btn.addEventListener("click", () => {
      const docTitle = document.querySelector("h1")?.textContent || "章节笔记";
      const recallCard = btn.closest(".recall-task");
      const quizCard = btn.closest("[data-nq-item]");
      let prompt = "";
      let fallback = null;
      if (recallCard) {
        const title = recallCard.querySelector("h2")?.textContent || "回忆题";
        const source = recallCard.dataset.recallSource || "";
        const promptsText = [...recallCard.querySelectorAll("[data-recall-question]")].map(node => studentText(node)).join("；");
        prompt = [
          `请用 course-study 帮我解惑。我在复习「${docTitle}」的「${title}」（来源：${source}）回忆自检时卡住了：`,
          `回忆问题：${promptsText}`,
          "请不要直接把结论整段贴给我，先用直觉和一步步提问帮我把关键条件和推导串起来。",
        ].join("\n");
        fallback = recallCard.querySelector("[data-note-tutor-fallback]");
      } else if (quizCard) {
        const qid = quizCard.dataset.nqId || "";
        const answer = nqAnswers.get(quizCard);
        const sec = quizCard.querySelector(".nq-sec")?.textContent || "";
        const stem = studentText(quizCard.querySelector(".nq-prompt")).replace(/\s+/g, " ");
        prompt = [
          `请用 course-study 帮我解惑。我在做「${docTitle}」小节「${sec}」的概念自测（${qid}）时还没完全吃透：`,
          `题干要点：${stem}`,
          ...(answer ? [answer.context + "选择了“" + answer.choice + "”，" + (nqResults.get(quizCard) ? "答对了。" : "答错了。")] : []),
          "请结合我的选择，帮我判断这里最值得核对的条件。",
        ].join("\n");
        fallback = quizCard.querySelector("[data-note-tutor-fallback]");
      }
      if (prompt) copyTutorPrompt(btn, prompt, fallback);
    });
  });

  function updateNoteQuizScore() {
    if (!nqScore || !nqItems.length) return;
    const scope = nqItems.filter(item => !item.hidden);
    const done = scope.filter(item => nqResults.has(item));
    const right = done.filter(item => nqResults.get(item));
    const repeated = right.filter(item => nqAnswers.get(item).repeat).length;
    const hinted = right.filter(item => nqAnswers.get(item).hinted && !nqAnswers.get(item).repeat).length;
    const parts = [(scope.length < nqItems.length ? "错题重做" : "已完成") + ` ${done.length} / ${scope.length}`];
    if (right.length > hinted + repeated) parts.push(`本页未用提示答对 ${right.length - hinted - repeated}`);
    if (hinted) parts.push(`提示后答对 ${hinted}`);
    if (repeated) parts.push(`重做答对 ${repeated}`);
    nqScore.textContent = parts.join(" · ");
  }

  nqItems.forEach(item => {
    const opts = [...item.querySelectorAll(".nq-opt")];
    const explain = item.querySelector("[data-nq-explain]");
    const verdict = item.querySelector("[data-nq-verdict]");
    const hintBtn = item.querySelector("[data-nq-hint]");
    const hints = [...item.querySelectorAll(".hint")];

    if (hintBtn) hintBtn.setAttribute("aria-expanded", "false");
    hintBtn?.addEventListener("click", () => {
      if (nqResults.has(item)) return;
      const next = hints.find(h => h.hidden);
      if (!next) return;
      next.hidden = false;
      nqHinted.add(item);
      const allShown = hints.every(h => !h.hidden);
      hintBtn.disabled = allShown;
      hintBtn.setAttribute("aria-expanded", "true");
      hintBtn.textContent = allShown ? "已显示全部提示" : "再看一条提示";
    });

    opts.forEach(opt => {
      opt.querySelector("[data-nq-pick]")?.addEventListener("click", () => {
        if (nqResults.has(item)) return;
        const isCorrect = opt.dataset.correct === "true";
        const repeat = nqReviewed.has(item);
        const hinted = nqHinted.has(item);
        const context = repeat ? "看过解析后重做，" : hinted ? "看过提示后，" : "这次未用本题提示，";
        const choice = studentText(opt.querySelector(".nq-label")).replace(/\s+/g, " ").trim();
        nqAnswers.set(item, { repeat, hinted, context, choice });
        nqReviewed.add(item);
        nqResults.set(item, isCorrect);
        item.querySelector(".nq-sec").hidden = false;
        opts.forEach(other => {
          other.dataset.locked = "true";
          const otherCorrect = other.dataset.correct === "true";
          const badge = other.querySelector("[data-nq-badge]");
          const rationale = other.querySelector("[data-nq-rationale]");
          const btn = other.querySelector("[data-nq-pick]");
          if (btn) {
            btn.setAttribute("aria-pressed", String(other === opt));
            btn.disabled = true;
          }
          if (other === opt && isCorrect) {
            other.dataset.judge = "correct";
            if (badge) { badge.textContent = "正确"; badge.hidden = false; }
          } else if (other === opt && !isCorrect) {
            other.dataset.judge = "wrong";
            if (badge) { badge.textContent = "误选"; badge.hidden = false; }
          } else if (otherCorrect) {
            other.dataset.judge = "correct";
            if (badge) { badge.textContent = "正确答案"; badge.hidden = false; }
          }
          if (rationale && (other === opt || otherCorrect)) rationale.hidden = false;
        });
        if (verdict) {
          verdict.textContent = isCorrect
            ? (repeat ? "重做答对了。下次换个情境试试。" : hinted ? "借助提示答对了。可以回想一下提示帮你补了哪一步。" : "回答正确")
            : "先对照所选项和正确项，找出两者判断不同的条件。";
          verdict.dataset.tone = isCorrect ? "ok" : "err";
        }
        if (hintBtn) hintBtn.disabled = true;
        if (explain) explain.hidden = false;
        updateNoteQuizScore();
      });
    });
  });

  function resetNoteQuizItem(item) {
    item.querySelectorAll("[data-note-tutor-fallback]").forEach(clearTutorDraft);
    nqResults.delete(item);
    nqAnswers.delete(item);
    item.querySelector(".nq-sec").hidden = true;
    item.hidden = false;
    item.querySelectorAll(".nq-opt").forEach(opt => {
      delete opt.dataset.locked;
      delete opt.dataset.judge;
      const btn = opt.querySelector("[data-nq-pick]");
      if (btn) {
        btn.setAttribute("aria-pressed", "false");
        btn.disabled = false;
      }
      const badge = opt.querySelector("[data-nq-badge]");
      if (badge) badge.hidden = true;
      const rationale = opt.querySelector("[data-nq-rationale]");
      if (rationale) rationale.hidden = true;
    });
    const explain = item.querySelector("[data-nq-explain]");
    if (explain) explain.hidden = true;
    item.querySelectorAll(".hint").forEach(h => { h.hidden = true; });
    const hintBtn = item.querySelector("[data-nq-hint]");
    if (hintBtn) { hintBtn.disabled = false; hintBtn.setAttribute("aria-expanded", "false"); hintBtn.textContent = "看一条提示"; }
  }

  content.querySelector("[data-nq-reset]")?.addEventListener("click", () => {
    nqItems.forEach(resetNoteQuizItem);
    if (nqShowAllBtn) nqShowAllBtn.hidden = true;
    updateNoteQuizScore();
  });
  nqShowAllBtn?.addEventListener("click", () => {
    nqItems.forEach(item => { item.hidden = false; });
    nqShowAllBtn.hidden = true;
    updateNoteQuizScore();
  });
  content.querySelector("[data-nq-retry-missed]")?.addEventListener("click", () => {
    const missed = nqItems.filter(item => nqResults.get(item) === false);
    if (!missed.length) {
      updateNoteQuizScore();
      if (nqScore) nqScore.textContent += " · 当前没有错题可重做";
      return;
    }
    let hidAny = false;
    nqItems.forEach(item => {
      if (nqResults.get(item) === false) resetNoteQuizItem(item);
      else { item.hidden = true; hidAny = true; }
    });
    if (nqShowAllBtn) nqShowAllBtn.hidden = !hidAny;
    updateNoteQuizScore();
  });

  backToTop?.addEventListener("click", () => {
    window.scrollTo({ top: 0, behavior: reducedMotion.matches ? "auto" : "smooth" });
  });

  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && refPeek && !refPeek.hidden) {
      event.preventDefault();
      closeRefPeek(true);
      return;
    }
    if ((event.ctrlKey || event.metaKey) && event.key.toLocaleLowerCase() === "k" && search) {
      event.preventDefault();
      if (tools) tools.open = true;
      search.focus();
      return;
    }
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    const activeEl = document.activeElement;
    if (activeEl && (activeEl.tagName === "TEXTAREA" || activeEl.tagName === "INPUT" || activeEl.tagName === "SELECT")) {
      return;
    }
    if (document.body.dataset.view === "recall" && recallLayout === "deck") {
      const visible = recallTasks.filter(t => !recallOnlyReview || (recallMarks.get(t) || "") !== "known");
      const activeTask = visible[recallDeckIndex];
      if (!activeTask) return;
      if (event.key === "ArrowLeft") {
        recallPrevBtn?.click();
      } else if (event.key === "ArrowRight") {
        recallNextBtn?.click();
      } else if (event.key.toLocaleLowerCase() === "h") {
        activeTask.querySelector("button[data-reveal-hint]")?.click();
      } else if (event.key === " ") {
        const isInteractiveFocus = Boolean(
          activeEl && (
            activeEl.tagName === "BUTTON" || activeEl.tagName === "A" || activeEl.tagName === "SUMMARY" ||
            activeEl.closest?.("button, a, summary")
          )
        );
        if (isInteractiveFocus) return;
        const answer = activeTask.querySelector("details.answer");
        if (answer) {
          event.preventDefault();
          answer.open = !answer.open;
        }
      }
    }
  });

  function applyLayoutDefaults() {
    if (contents) contents.open = !mobileLayout.matches;
    if (mobileLayout.matches && tools) tools.open = false;
    queueLocationRefresh();
  }
  if (tools) tools.open = false;
  applyLayoutDefaults();
  if (mobileLayout.addEventListener) mobileLayout.addEventListener("change", applyLayoutDefaults);
  else mobileLayout.addListener(applyLayoutDefaults);

  function preparePrint() {
    if (printSnapshot) return;
    const disclosures = fullPanel ? [...fullPanel.querySelectorAll("details")] : [];
    printSnapshot = {
      view: document.body.dataset.view,
      panels: panels.map(panel => [panel, panel.hidden]),
      sections: readingLocations.map(section => [section, section.hidden]),
      disclosures: disclosures.map(detail => [detail, detail.open]),
      buttons: viewButtons.map(button => [button, button.getAttribute("aria-pressed")])
    };
    document.body.dataset.view = "full";
    panels.forEach(panel => { panel.hidden = panel.dataset.panel !== "full"; });
    readingLocations.forEach(section => { section.hidden = false; });
    disclosures.forEach(detail => { detail.open = true; });
    viewButtons.forEach(button => button.setAttribute("aria-pressed", String(button.dataset.viewChoice === "full")));
    if (typeof CSS !== "undefined" && CSS?.highlights) CSS.highlights.delete("note-search");
  }

  function restoreAfterPrint() {
    if (!printSnapshot) return;
    const saved = printSnapshot;
    printSnapshot = null;
    document.body.dataset.view = saved.view;
    saved.panels.forEach(([panel, hidden]) => { panel.hidden = hidden; });
    saved.sections.forEach(([section, hidden]) => { section.hidden = hidden; });
    saved.disclosures.forEach(([detail, open]) => { detail.open = open; });
    saved.buttons.forEach(([button, pressed]) => {
      if (pressed === null) button.removeAttribute("aria-pressed");
      else button.setAttribute("aria-pressed", pressed);
    });
    if (search?.value?.trim()) {
      updateSearchHighlights(search.value.normalize("NFKC").toLocaleLowerCase().trim().split(/\s+/).filter(Boolean));
    }
  }

  document.getElementById("print-notes")?.addEventListener("click", () => window.print());
  window.addEventListener("beforeprint", preparePrint);
  window.addEventListener("afterprint", restoreAfterPrint);
  const printChange = event => event.matches ? preparePrint() : restoreAfterPrint();
  if (printMedia.addEventListener) printMedia.addEventListener("change", printChange);
  else printMedia.addListener(printChange);

  function followCurrentHash() {
    let id;
    try { id = decodeURIComponent(window.location.hash.slice(1)); }
    catch { return; }
    if (sections.some(section => section.id === id)) openSection(id, false);
    else if (noteTarget(id)) openNoteTarget(id, false);
  }
  window.addEventListener("hashchange", followCurrentHash);
  window.addEventListener("resize", queueLocationRefresh);
  window.addEventListener("scroll", updateReadingProgress, { passive: true });
  window.addEventListener("load", queueLocationRefresh);
  document.addEventListener("toggle", queueLocationRefresh, true);
  setView(document.body.dataset.view || "full");
  filterSections();
  renderRecallState();
  if (window.location.hash) window.requestAnimationFrame(followCurrentHash);
})();
