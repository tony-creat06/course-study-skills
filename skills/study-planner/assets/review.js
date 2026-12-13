(() => {
  "use strict";

  const cards = [...document.querySelectorAll("article[data-outcome]")];
  const filterBtns = [...document.querySelectorAll("[data-review-filter]")];
  const blindToggle = document.getElementById("blind-mode-toggle");
  const blindExportBtn = document.getElementById("blind-export-btn");
  const blindExportBox = document.getElementById("blind-export-box");
  const blindExportText = document.getElementById("blind-export-text");
  const blindResetBtn = document.getElementById("blind-reset-btn");
  const searchInput = document.getElementById("review-search");
  const statusEl = document.getElementById("review-status");
  const emptyBox = document.getElementById("review-empty");
  const clearFiltersBtn = document.getElementById("review-clear-filters");
  const themeBtn = document.getElementById("theme-toggle");
  const printBtn = document.getElementById("print-review");
  const tocLinks = [...document.querySelectorAll('.review-toc a[href^="#"]')];
  const tocItemById = new Map(
    tocLinks.map(link => [link.getAttribute("href").slice(1), link.closest("li")])
  );

  const storageKey = document.body.dataset.storageKey || "review-studio-default";
  let activeFilter = "all";
  let blindMode = false;
  const blindDone = new Set();

  function readStorage(key) {
    try { return window.localStorage.getItem(key); } catch { return null; }
  }
  function writeStorage(key, value) {
    try { window.localStorage.setItem(key, value); } catch { /* Ignore restricted storage. */ }
  }
  function removeStorage(key) {
    try { window.localStorage.removeItem(key); } catch { /* Ignore restricted storage. */ }
  }

  function cardStorageId(card) {
    const base = card.dataset.itemId || card.id;
    const ver = card.dataset.itemVersion || "";
    return ver ? `${base}@${ver}` : base;
  }

  const knownIds = new Set(cards.map(cardStorageId));

  function restoreBlindDone() {
    const raw = readStorage(storageKey);
    if (!raw) return;
    try {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        parsed.forEach(id => {
          if (typeof id === "string" && knownIds.has(id)) blindDone.add(id);
        });
      }
    } catch { /* Ignore corrupted local storage. */ }
  }

  function saveBlindDone() {
    if (!blindDone.size) removeStorage(storageKey);
    else writeStorage(storageKey, JSON.stringify([...blindDone]));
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
  printBtn?.addEventListener("click", () => window.print());

  function matchesFilter(card) {
    const outcome = card.dataset.outcome;
    const assistance = card.dataset.assistance;
    const isRepro = card.dataset.reproduction === "true";
    if (activeFilter === "needs-work") {
      return outcome === "incorrect" || outcome === "partial" || outcome === "mixed";
    }
    if (activeFilter === "assisted") {
      return assistance === "hint" || assistance === "solution" || assistance === "mixed" ||
        (assistance === "unknown" && outcome === "correct") || isRepro;
    }
    if (activeFilter === "independent") {
      return outcome === "correct" && assistance === "none" && !isRepro;
    }
    return true;
  }

  function syncBlindChecks() {
    cards.forEach(card => {
      const done = blindDone.has(cardStorageId(card));
      const checkBtn = card.querySelector("[data-blind-check]");
      const sol = card.querySelector(".solution");
      if (checkBtn) {
        checkBtn.setAttribute("aria-pressed", String(done));
        checkBtn.textContent = done ? "已标为重做已过" : "标为本轮重做已过";
        checkBtn.hidden = !blindMode || Boolean(sol?.hidden);
      }
    });
    if (blindResetBtn) {
      blindResetBtn.hidden = !blindMode || blindDone.size === 0;
    }
    if (blindExportBtn) {
      blindExportBtn.hidden = !blindMode || blindDone.size === 0;
    }
    if (blindExportBox && (!blindMode || blindDone.size === 0)) {
      blindExportBox.hidden = true;
      if (blindExportText) blindExportText.value = "";
    } else if (blindExportBox && !blindExportBox.hidden && blindExportText) {
      blindExportText.value = buildBlindSummary();
    }
  }

  function buildBlindSummary() {
    const title = document.querySelector("h1")?.textContent || "课程题解集";
    const lines = [
      `### 题解集遮答重做摘要：${title}`,
      `统计口径：本轮遮答重做已过=${blindDone.size} / ${cards.length}（基于已展示解析的题解集重做，计为再现/回访证据，待规划器核对）`,
      "",
    ];
    let n = 0;
    cards.forEach(card => {
      const itemId = card.dataset.itemId || card.id;
      if (!blindDone.has(cardStorageId(card))) return;
      n += 1;
      const itemTitle = (card.dataset.title || card.querySelector("h2")?.textContent || itemId).replace(/\s+/g, " ").trim();
      const source = (card.dataset.source || "").replace(/\s+/g, " ").trim();
      lines.push(`- ${n}. [${itemId}] (${itemTitle}；来源：${source}) | blind_redo=passed | reproduction=true | grading=self_eval`);
    });
    return lines.join("\n");
  }

  function searchableCardText(card) {
    if (!blindMode) return card.textContent;
    const sol = card.querySelector(".solution");
    if (!sol || !sol.hidden) return card.textContent;
    const parts = [];
    for (const child of card.children) {
      if (child.hidden) continue;
      if (child === sol || child.classList?.contains?.("personal") || (child.getAttribute?.("class") || "").split(/\s+/).includes("personal")) {
        continue;
      }
      parts.push(child.textContent || "");
    }
    return parts.join(" ");
  }

  function applyFilters() {
    const query = (searchInput?.value || "").normalize("NFKC").toLocaleLowerCase().trim();
    const terms = query.split(/\s+/).filter(Boolean);
    let shown = 0;
    let doneShown = 0;
    cards.forEach(card => {
      const text = searchableCardText(card).normalize("NFKC").toLocaleLowerCase();
      const matched = matchesFilter(card) && terms.every(t => text.includes(t));
      card.hidden = !matched;
      const tocLi = tocItemById.get(card.id);
      if (tocLi) tocLi.hidden = !matched;
      if (matched) {
        shown += 1;
        if (blindDone.has(cardStorageId(card))) doneShown += 1;
      }
    });
    if (statusEl) {
      statusEl.textContent = blindMode
        ? `显示 ${shown} / ${cards.length} 题 · 本轮重做已过 ${doneShown} / ${shown}`
        : `显示 ${shown} / ${cards.length} 题`;
    }
    if (emptyBox) {
      emptyBox.hidden = shown > 0;
    }
  }

  function applyBlindMode() {
    cards.forEach(card => {
      const sol = card.querySelector(".solution");
      const pers = card.querySelector(".personal");
      const cover = card.querySelector("[data-blind-cover]");
      const btn = card.querySelector("[data-reveal-solution]");
      if (blindMode) {
        if (sol) sol.hidden = true;
        if (pers) pers.hidden = true;
        if (cover) cover.hidden = false;
        if (btn) btn.setAttribute("aria-expanded", "false");
      } else {
        if (sol) sol.hidden = false;
        if (pers) pers.hidden = false;
        if (cover) cover.hidden = true;
      }
    });
    syncBlindChecks();
    applyFilters();
  }

  function buildTutorPrompt(card) {
    const courseTitle = document.querySelector("h1")?.textContent || "课程题解";
    const itemId = card.dataset.itemId || card.id;
    const title = card.dataset.title || card.querySelector("h2")?.textContent || "";
    const source = card.dataset.source || "";
    const reviewText = (card.querySelector(".personal")?.textContent || "").replace(/^本题复盘\s*/, "").replace(/\s+/g, " ").trim().slice(0, 120);
    const lines = [
      `请用 course-study 帮我解惑。我在重做「${courseTitle}」中的「${title}」（${itemId}，来源：${source}）时还不够顺：`,
    ];
    if (reviewText) lines.push(`当时记录的复盘：${reviewText}`);
    lines.push("请先不要重头照抄解答，帮我定位关键一步容易卡住的前提或变式切入点。");
    return lines.join("\n");
  }

  filterBtns.forEach(btn => btn.addEventListener("click", () => {
    activeFilter = btn.dataset.reviewFilter;
    filterBtns.forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
    applyFilters();
  }));

  blindToggle?.addEventListener("click", () => {
    blindMode = !blindMode;
    blindToggle.setAttribute("aria-pressed", String(blindMode));
    const span = blindToggle.querySelector("span");
    if (span) span.textContent = blindMode ? "退出遮答重做" : "遮住解析重做";
    applyBlindMode();
  });

  blindExportBtn?.addEventListener("click", () => {
    const text = buildBlindSummary();
    if (blindExportBox && blindExportText) {
      blindExportText.value = text;
      blindExportBox.hidden = false;
    }
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(text).then(() => {
        blindExportBtn.textContent = "已复制重做摘要";
        window.setTimeout(() => { blindExportBtn.textContent = "复制重做摘要"; }, 2200);
      }).catch(() => { blindExportText?.select?.(); });
    } else {
      blindExportText?.select?.();
    }
  });

  blindResetBtn?.addEventListener("click", () => {
    blindDone.clear();
    saveBlindDone();
    syncBlindChecks();
    applyFilters();
  });

  cards.forEach(card => {
    const storeId = cardStorageId(card);
    card.querySelector("[data-reveal-solution]")?.addEventListener("click", event => {
      const sol = card.querySelector(".solution");
      const pers = card.querySelector(".personal");
      const cover = card.querySelector("[data-blind-cover]");
      if (sol) sol.hidden = false;
      if (pers) pers.hidden = false;
      if (cover) cover.hidden = true;
      event.currentTarget.setAttribute("aria-expanded", "true");
      syncBlindChecks();
    });

    card.querySelector("[data-blind-check]")?.addEventListener("click", () => {
      if (blindDone.has(storeId)) blindDone.delete(storeId);
      else blindDone.add(storeId);
      saveBlindDone();
      syncBlindChecks();
      applyFilters();
    });

    card.querySelector("[data-review-tutor-prompt]")?.addEventListener("click", event => {
      const btn = event.currentTarget;
      const text = buildTutorPrompt(card);
      const area = card.querySelector("[data-review-tutor-fallback]");
      if (area) {
        area.value = text;
        area.hidden = false;
      }
      if (navigator.clipboard?.writeText) {
        navigator.clipboard.writeText(text).then(() => {
          const span = btn.querySelector("span");
          if (span) {
            span.textContent = "已复制追问提示词";
            window.setTimeout(() => { span.textContent = "复制追问给 AI 教师"; }, 2200);
          }
        }).catch(() => { area?.select(); });
      } else {
        area?.select();
      }
    });
  });

  searchInput?.addEventListener("input", applyFilters);
  clearFiltersBtn?.addEventListener("click", () => {
    activeFilter = "all";
    filterBtns.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.reviewFilter === "all")));
    if (searchInput) searchInput.value = "";
    applyFilters();
  });
  document.addEventListener("keydown", event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLocaleLowerCase() === "k" && searchInput) {
      event.preventDefault();
      searchInput.focus();
    }
  });

  restoreBlindDone();
  syncBlindChecks();
  applyFilters();
})();
