(() => {
  "use strict";

  const PAGE_SIZE = 48;
  const TIER_RANK = { official: 0, curated: 1, community: 2, local: 3 };

  const state = {
    data: null,
    agent: "npx",
    query: "",
    tier: "all",
    category: "all",
    type: "all",
    sort: "tier",
    visibleCount: PAGE_SIZE,
    filtered: [],
  };

  const els = {
    statTotal: document.getElementById("stat-total"),
    statOfficial: document.getElementById("stat-official"),
    statSources: document.getElementById("stat-sources"),
    statPrompt: document.getElementById("stat-prompt"),
    agentSelect: document.getElementById("agent-select"),
    agentHint: document.getElementById("agent-hint"),
    quickstartCmd: document.getElementById("quickstart-cmd"),
    quickstartCopy: document.getElementById("quickstart-copy"),
    presetsGrid: document.getElementById("presets-grid"),
    searchInput: document.getElementById("search-input"),
    tierPills: document.getElementById("tier-pills"),
    categorySelect: document.getElementById("category-select"),
    typeSelect: document.getElementById("type-select"),
    sortSelect: document.getElementById("sort-select"),
    resetFilters: document.getElementById("reset-filters"),
    emptyReset: document.getElementById("empty-reset"),
    resultMeta: document.getElementById("result-meta"),
    catalogError: document.getElementById("catalog-error"),
    emptyState: document.getElementById("empty-state"),
    skillsGrid: document.getElementById("skills-grid"),
    loadMore: document.getElementById("load-more"),
    vendorsCount: document.getElementById("vendors-count"),
    vendorsTbody: document.getElementById("vendors-tbody"),
    footerUpdated: document.getElementById("footer-updated"),
    toast: document.getElementById("toast"),
    themeToggle: document.getElementById("theme-toggle"),
    topbar: document.getElementById("topbar"),
    primaryNav: document.getElementById("primary-nav"),
    menuToggle: document.getElementById("menu-toggle"),
    catalogControls: document.getElementById("catalog-controls"),
    searchClear: document.getElementById("search-clear"),
    filtersToggle: document.getElementById("filters-toggle"),
    mobileResetFilters: document.getElementById("mobile-reset-filters"),
  };

  let toastTimer = null;

  function showToast(message) {
    els.toast.textContent = message;
    els.toast.classList.add("show");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      els.toast.classList.remove("show");
    }, 2400);
  }

  async function copyText(text, label) {
    try {
      await navigator.clipboard.writeText(text);
      showToast(`Copied ${label}`);
    } catch (_) {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
      showToast(`Copied ${label}`);
    }
  }

  function getAgentHint(agent) {
    switch (agent) {
      case "npx":
        return "Installs single skills directly without cloning this repository.";
      case "claude-plugin":
        return "Run this once in Claude Code, then copy any preset command below.";
      case "cursor-plugin":
        return "Add this GitHub repo as a plugin marketplace in Cursor to install any of the 5 presets.";
      case "codex-plugin":
        return "Adds the 5 lean presets via .agents/plugins/marketplace.json in Codex.";
      case "claude":
        return "Symlinks selected skills into ~/.claude/skills via install.sh.";
      case "antigravity":
        return "Symlinks selected skills for Antigravity via install.sh.";
      case "cursor":
        return "Symlinks selected skills for Cursor via install.sh.";
      case "codex":
        return "Symlinks selected skills for OpenAI Codex via install.sh.";
      case "gemini":
        return "Symlinks selected skills for Gemini CLI via install.sh.";
      default:
        return "";
    }
  }

  function buildQuickstartCommand(agent) {
    const repo = state.data ? state.data.repo : "beginwithu/agent-skills";
    if (agent === "npx") {
      return `npx skills add ${repo}`;
    }
    if (agent === "claude-plugin") {
      return `/plugin marketplace add ${repo}`;
    }
    if (agent === "cursor-plugin") {
      return `https://github.com/${repo}`;
    }
    if (agent === "codex-plugin") {
      return `codex plugin marketplace add ${repo}`;
    }
    return `./scripts/install.sh --target ${agent} --preset core-swe`;
  }

  function updateQuickstart() {
    const cmd = buildQuickstartCommand(state.agent);
    els.quickstartCmd.textContent = cmd;
    els.quickstartCmd.title = cmd;
    els.agentHint.textContent = getAgentHint(state.agent);
  }

  function buildPresetCommand(preset) {
    const repo = state.data ? state.data.repo : "beginwithu/agent-skills";
    if (state.agent === "claude-plugin") {
      return `/plugin install ${preset.plugin_name}@beginwithu-agent-skills`;
    }
    if (state.agent === "cursor-plugin") {
      return `https://github.com/${repo}  # select ${preset.plugin_name}`;
    }
    if (state.agent === "codex-plugin") {
      return `codex plugin marketplace add ${repo}  # select ${preset.plugin_name}`;
    }
    if (state.agent === "npx") {
      const flags = preset.skills.map((s) => `--skill ${s}`).join(" ");
      return `npx skills add ${repo} ${flags}`;
    }
    return `./scripts/install.sh --target ${state.agent} --preset ${preset.id}`;
  }

  function buildSkillCommand(skill) {
    const repo = state.data ? state.data.repo : "beginwithu/agent-skills";
    if (
      state.agent === "npx" ||
      state.agent === "claude-plugin" ||
      state.agent === "cursor-plugin" ||
      state.agent === "codex-plugin"
    ) {
      return `npx skills add ${repo} --skill ${skill.name}`;
    }
    return `./scripts/install.sh --target ${state.agent} --skill ${skill.name}`;
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function syncThemeAria() {
    const current = document.documentElement.getAttribute("data-theme");
    const prefersLight =
      window.matchMedia &&
      window.matchMedia("(prefers-color-scheme: light)").matches;
    const isLight = current === "light" || (!current && prefersLight);
    els.themeToggle.setAttribute("aria-pressed", String(isLight));
    els.themeToggle.title = isLight ? "Switch to dark theme" : "Switch to light theme";
  }

  function initTheme() {
    const saved = localStorage.getItem("agent-skills-theme");
    if (saved === "light" || saved === "dark") {
      document.documentElement.setAttribute("data-theme", saved);
    }
    syncThemeAria();
    els.themeToggle.addEventListener("click", () => {
      const current = document.documentElement.getAttribute("data-theme");
      const prefersLight =
        window.matchMedia &&
        window.matchMedia("(prefers-color-scheme: light)").matches;
      const isCurrentlyLight =
        current === "light" || (!current && prefersLight);
      const next = isCurrentlyLight ? "dark" : "light";
      document.documentElement.setAttribute("data-theme", next);
      localStorage.setItem("agent-skills-theme", next);
      syncThemeAria();
    });
  }

  function readQueryParams() {
    const params = new URLSearchParams(window.location.search);
    if (params.get("q")) state.query = params.get("q");
    if (params.get("tier")) state.tier = params.get("tier");
    if (params.get("cat")) state.category = params.get("cat");
    if (params.get("type")) state.type = params.get("type");
    if (params.get("sort")) state.sort = params.get("sort");
  }

  function syncQueryParams() {
    const params = new URLSearchParams();
    if (state.query.trim()) params.set("q", state.query.trim());
    if (state.tier !== "all") params.set("tier", state.tier);
    if (state.category !== "all") params.set("cat", state.category);
    if (state.type !== "all") params.set("type", state.type);
    if (state.sort !== "tier") params.set("sort", state.sort);
    const qs = params.toString();
    const nextUrl = qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
    window.history.replaceState(null, "", nextUrl);
  }

  function syncFilterControls() {
    if (els.searchInput.value !== state.query) {
      els.searchInput.value = state.query;
    }
    els.categorySelect.value = state.category;
    els.typeSelect.value = state.type;
    els.sortSelect.value = state.sort;
    for (const btn of els.tierPills.querySelectorAll(".pill")) {
      btn.classList.toggle("active", btn.dataset.tier === state.tier);
    }
    if (els.searchClear) {
      els.searchClear.classList.toggle("hidden", state.query.length === 0);
    }
    const extraFilterCount =
      (state.category !== "all" ? 1 : 0) +
      (state.type !== "all" ? 1 : 0) +
      (state.sort !== "tier" ? 1 : 0);
    if (els.filtersToggle) {
      els.filtersToggle.textContent =
        extraFilterCount > 0
          ? `Filters & sort (${extraFilterCount})`
          : "Filters & sort";
    }
    const hasAnyFilter =
      state.query.trim().length > 0 ||
      state.tier !== "all" ||
      extraFilterCount > 0;
    if (els.mobileResetFilters) {
      els.mobileResetFilters.classList.toggle("hidden", !hasAnyFilter);
    }
  }

  function resetAllFilters() {
    state.query = "";
    state.tier = "all";
    state.category = "all";
    state.type = "all";
    state.sort = "tier";
    state.visibleCount = PAGE_SIZE;
    syncFilterControls();
    applyFilters();
  }

  function renderStats() {
    const stats = state.data.stats;
    els.statTotal.textContent = stats.total_skills.toLocaleString();
    els.statOfficial.textContent = stats.official_count.toLocaleString();
    els.statSources.textContent = stats.total_sources.toLocaleString();
    els.statPrompt.textContent = stats.prompt_only_count.toLocaleString();
    els.footerUpdated.textContent = `Catalog built ${state.data.generated_at}`;
  }

  function renderCategoryOptions() {
    els.categorySelect.replaceChildren();
    const allOpt = el("option", "", "All categories");
    allOpt.value = "all";
    els.categorySelect.appendChild(allOpt);
    for (const cat of state.data.categories) {
      const opt = el("option", "", `${cat.title} (${cat.count})`);
      opt.value = cat.id;
      els.categorySelect.appendChild(opt);
    }
  }

  function renderPresets() {
    els.presetsGrid.replaceChildren();
    for (const preset of state.data.presets) {
      const card = el("article", "preset-card");

      const top = el("div", "preset-top");
      const titles = el("div");
      titles.appendChild(el("h3", "preset-title", preset.title));
      titles.appendChild(el("div", "preset-id", preset.plugin_name));
      top.appendChild(titles);
      top.appendChild(el("span", "badge badge-neutral", `${preset.skills.length} skills`));
      card.appendChild(top);

      card.appendChild(el("p", "preset-desc", preset.description));

      const chips = el("div", "chip-list");
      for (const skillName of preset.skills) {
        const chip = el("button", "skill-chip", skillName);
        chip.type = "button";
        chip.title = `Inspect ${skillName} in the catalog`;
        chip.addEventListener("click", () => {
          state.query = skillName;
          state.tier = "all";
          state.category = "all";
          state.type = "all";
          state.visibleCount = PAGE_SIZE;
          syncFilterControls();
          applyFilters();
          document.getElementById("catalog").scrollIntoView({ behavior: "smooth" });
        });
        chips.appendChild(chip);
      }
      card.appendChild(chips);

      const cmdText = buildPresetCommand(preset);
      const cmdBox = el("div", "cmd-box");
      const code = el("code", "", cmdText);
      code.title = cmdText;
      cmdBox.appendChild(code);

      const copyBtn = el("button", "btn btn-sm btn-primary", "Copy");
      copyBtn.type = "button";
      copyBtn.addEventListener("click", () => copyText(cmdText, preset.plugin_name));
      cmdBox.appendChild(copyBtn);

      card.appendChild(cmdBox);
      els.presetsGrid.appendChild(card);
    }
  }

  function renderVendors() {
    const vendors = state.data.official_repos || [];
    els.vendorsCount.textContent = `${vendors.length} official repos`;
    els.vendorsTbody.replaceChildren();

    for (const v of vendors) {
      const tr = el("tr");

      const tdRepo = el("td");
      tdRepo.dataset.label = "Repository";
      const link = el("a", "", v.repo);
      link.href = `https://github.com/${v.repo}`;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      tdRepo.appendChild(link);
      tr.appendChild(tdRepo);

      const tdCount = el("td", "", v.count);
      tdCount.dataset.label = "Skills";
      tr.appendChild(tdCount);

      const tdSynced = el("td", "", v.last_synced || "-");
      tdSynced.dataset.label = "Last synced";
      tr.appendChild(tdSynced);

      const tdLic = el("td", "", v.license);
      tdLic.dataset.label = "License";
      tr.appendChild(tdLic);

      const tdCmd = el("td");
      tdCmd.dataset.label = "Direct install";
      const copyBtn = el("button", "btn btn-sm btn-outline", v.direct_install);
      copyBtn.type = "button";
      copyBtn.addEventListener("click", () => copyText(v.direct_install, v.repo));
      tdCmd.appendChild(copyBtn);
      tr.appendChild(tdCmd);

      els.vendorsTbody.appendChild(tr);
    }
  }

  function buildSkillCard(skill, categoryTitles) {
    const card = el("article", "skill-card");

    const header = el("div", "skill-header");
    const nameLink = el("a", "skill-name", skill.name);
    nameLink.href = skill.github_url;
    nameLink.target = "_blank";
    nameLink.rel = "noopener noreferrer";
    header.appendChild(nameLink);

    const tierBadge = el("span", `badge badge-${skill.tier}`, skill.tier);
    header.appendChild(tierBadge);
    card.appendChild(header);

    const badges = el("div", "badge-row");
    badges.appendChild(
      el("span", "badge badge-neutral", categoryTitles[skill.category] || skill.category)
    );
    badges.appendChild(el("span", "badge badge-neutral", skill.license));
    badges.appendChild(el("span", "badge badge-neutral", skill.size_label));
    if (skill.scripts > 0) {
      badges.appendChild(
        el("span", "badge badge-script", `scripts (${skill.scripts})`)
      );
    } else {
      badges.appendChild(el("span", "badge badge-neutral", "prompt"));
    }
    card.appendChild(badges);

    card.appendChild(
      el("p", "skill-desc", skill.description || "No description provided in SKILL.md.")
    );

    const meta = el("div", "skill-meta");
    if (skill.repo === "local") {
      meta.appendChild(el("span", "", "Source: local"));
    } else {
      const srcWrap = el("span");
      srcWrap.appendChild(document.createTextNode("Source: "));
      const repoLink = el("a", "", skill.repo);
      repoLink.href = `https://github.com/${skill.repo}`;
      repoLink.target = "_blank";
      repoLink.rel = "noopener noreferrer";
      srcWrap.appendChild(repoLink);
      meta.appendChild(srcWrap);
    }
    if (skill.last_synced) {
      meta.appendChild(el("span", "", `Synced ${skill.last_synced}`));
    }
    card.appendChild(meta);

    const actions = el("div", "skill-actions");
    const cmd = buildSkillCommand(skill);
    const copyBtn = el("button", "btn btn-sm btn-primary", "Copy install");
    copyBtn.type = "button";
    copyBtn.title = cmd;
    copyBtn.addEventListener("click", () => copyText(cmd, skill.name));

    const viewLink = el("a", "btn btn-sm btn-outline", "Inspect SKILL.md");
    viewLink.href = skill.github_url;
    viewLink.target = "_blank";
    viewLink.rel = "noopener noreferrer";

    actions.appendChild(copyBtn);
    actions.appendChild(viewLink);
    card.appendChild(actions);

    return card;
  }

  function applyFilters() {
    const q = state.query.trim().toLowerCase();
    const tokens = q ? q.split(/\s+/).filter(Boolean) : [];
    const categoryTitles = {};
    for (const c of state.data.categories) {
      categoryTitles[c.id] = c.id;
    }

    const filtered = state.data.skills.filter((skill) => {
      if (state.tier !== "all" && skill.tier !== state.tier) return false;
      if (state.category !== "all" && skill.category !== state.category) return false;
      if (state.type === "prompt" && skill.scripts > 0) return false;
      if (state.type === "scripts" && skill.scripts === 0) return false;
      if (tokens.length > 0) {
        const hay = skill._search;
        for (const tok of tokens) {
          if (!hay.includes(tok)) return false;
        }
      }
      return true;
    });

    filtered.sort((a, b) => {
      if (state.sort === "name") {
        return a.name.localeCompare(b.name);
      }
      if (state.sort === "smallest") {
        return a.bytes - b.bytes || a.name.localeCompare(b.name);
      }
      if (state.sort === "largest") {
        return b.bytes - a.bytes || a.name.localeCompare(b.name);
      }
      const rankDiff = (TIER_RANK[a.tier] ?? 9) - (TIER_RANK[b.tier] ?? 9);
      if (rankDiff !== 0) return rankDiff;
      return a.name.localeCompare(b.name);
    });

    state.filtered = filtered;
    renderSkillsList(categoryTitles);
    syncQueryParams();
  }

  function renderSkillsList(categoryTitles) {
    const total = state.filtered.length;
    const showing = Math.min(state.visibleCount, total);

    els.resultMeta.textContent =
      total === state.data.stats.total_skills
        ? `Showing ${showing.toLocaleString()} of ${total.toLocaleString()} skills`
        : `${total.toLocaleString()} matching skills (showing ${showing.toLocaleString()})`;

    els.emptyState.classList.toggle("hidden", total > 0);
    els.skillsGrid.replaceChildren();

    const frag = document.createDocumentFragment();
    for (let i = 0; i < showing; i += 1) {
      frag.appendChild(buildSkillCard(state.filtered[i], categoryTitles));
    }
    els.skillsGrid.appendChild(frag);

    const remaining = total - showing;
    if (remaining > 0) {
      els.loadMore.textContent = `Show more (${remaining.toLocaleString()} remaining)`;
      els.loadMore.classList.remove("hidden");
    } else {
      els.loadMore.classList.add("hidden");
    }
  }

  function bindEvents() {
    els.agentSelect.addEventListener("change", () => {
      state.agent = els.agentSelect.value;
      updateQuickstart();
      renderPresets();
      applyFilters();
    });

    els.quickstartCopy.addEventListener("click", () => {
      copyText(buildQuickstartCommand(state.agent), "install command");
    });

    els.searchInput.addEventListener("input", () => {
      state.query = els.searchInput.value;
      state.visibleCount = PAGE_SIZE;
      syncFilterControls();
      applyFilters();
    });

    if (els.searchClear) {
      els.searchClear.addEventListener("click", () => {
        state.query = "";
        state.visibleCount = PAGE_SIZE;
        syncFilterControls();
        applyFilters();
        els.searchInput.focus();
      });
    }

    els.tierPills.addEventListener("click", (evt) => {
      const btn = evt.target.closest(".pill");
      if (!btn) return;
      state.tier = btn.dataset.tier;
      state.visibleCount = PAGE_SIZE;
      syncFilterControls();
      applyFilters();
    });

    els.categorySelect.addEventListener("change", () => {
      state.category = els.categorySelect.value;
      state.visibleCount = PAGE_SIZE;
      syncFilterControls();
      applyFilters();
    });

    els.typeSelect.addEventListener("change", () => {
      state.type = els.typeSelect.value;
      state.visibleCount = PAGE_SIZE;
      syncFilterControls();
      applyFilters();
    });

    els.sortSelect.addEventListener("change", () => {
      state.sort = els.sortSelect.value;
      state.visibleCount = PAGE_SIZE;
      syncFilterControls();
      applyFilters();
    });

    els.resetFilters.addEventListener("click", resetAllFilters);
    if (els.mobileResetFilters) {
      els.mobileResetFilters.addEventListener("click", resetAllFilters);
    }
    els.emptyReset.addEventListener("click", resetAllFilters);

    if (els.filtersToggle && els.catalogControls) {
      els.filtersToggle.addEventListener("click", () => {
        const isOpen = els.catalogControls.classList.toggle("filters-open");
        els.filtersToggle.setAttribute("aria-expanded", String(isOpen));
      });
    }

    if (els.menuToggle && els.topbar && els.primaryNav) {
      const closeNav = () => {
        els.topbar.classList.remove("nav-open");
        els.menuToggle.setAttribute("aria-expanded", "false");
        els.menuToggle.setAttribute("aria-label", "Open navigation menu");
      };

      els.menuToggle.addEventListener("click", () => {
        const isOpen = els.topbar.classList.toggle("nav-open");
        els.menuToggle.setAttribute("aria-expanded", String(isOpen));
        els.menuToggle.setAttribute(
          "aria-label",
          isOpen ? "Close navigation menu" : "Open navigation menu"
        );
      });

      els.primaryNav.addEventListener("click", (evt) => {
        if (evt.target.closest("a")) {
          closeNav();
        }
      });

      document.addEventListener("click", (evt) => {
        if (
          els.topbar.classList.contains("nav-open") &&
          !els.topbar.contains(evt.target)
        ) {
          closeNav();
        }
      });

      document.addEventListener("keydown", (evt) => {
        if (evt.key === "Escape" && els.topbar.classList.contains("nav-open")) {
          closeNav();
          els.menuToggle.focus();
        }
      });

      window.addEventListener("resize", () => {
        if (window.innerWidth > 680 && els.topbar.classList.contains("nav-open")) {
          closeNav();
        }
      });
    }

    els.loadMore.addEventListener("click", () => {
      state.visibleCount += PAGE_SIZE;
      applyFilters();
    });

    document.addEventListener("keydown", (evt) => {
      if (
        evt.key === "/" &&
        document.activeElement !== els.searchInput &&
        !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)
      ) {
        evt.preventDefault();
        els.searchInput.focus();
      }
    });
  }

  async function init() {
    initTheme();
    readQueryParams();
    updateQuickstart();

    try {
      const res = await fetch("./catalog.json");
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      state.data = await res.json();
      for (const skill of state.data.skills) {
        skill._search = `${skill.name} ${skill.description} ${skill.repo} ${skill.category}`.toLowerCase();
      }
    } catch (err) {
      els.catalogError.textContent =
        "Could not load catalog.json. Run `python3 scripts/build-site-data.py` before previewing locally.";
      els.catalogError.classList.remove("hidden");
      els.resultMeta.textContent = "Catalog unavailable";
      return;
    }

    updateQuickstart();
    renderStats();
    renderCategoryOptions();
    renderPresets();
    renderVendors();
    syncFilterControls();
    bindEvents();
    applyFilters();
  }

  init();
})();
