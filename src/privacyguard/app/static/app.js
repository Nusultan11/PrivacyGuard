"use strict";

// PrivacyGuard window. Talks only to the local loopback server; keeps no document data after the window closes.
// Interface text lives in i18n.js (Kazakh, Russian, English); `t(key, …)` reads the chosen language.
(() => {
  const I18N = window.PG_I18N;
  let lang = I18N[document.documentElement.lang] ? document.documentElement.lang : "ru";
  const t = (key, ...args) => {
    const value = key in I18N[lang] ? I18N[lang][key] : I18N.ru[key];
    if (typeof value === "function") return value(...args);
    return value === undefined ? key : value;
  };
  const num = (n) => Number(n).toLocaleString(t("locale"));
  const date = (seconds, withTime = false) => t("date", new Date(seconds * 1000), withTime);
  const FORMAT = { pdf: "PDF", docx: "DOCX", xlsx: "XLSX", pptx: "PPTX", csv: "CSV", txt: "TXT" };
  const PLACE = {
    ru: { page: "Страница {0}", notes: "Заметки к слайду {0}", slide_comment: "Примечание к слайду {0}", slide: "Слайд {0}",
      master: "Образец слайдов", cell: "Строка {0}, столбец {1}", line: "Строка {0}", comment: "Примечание", properties: "Свойства документа" },
    kk: { page: "{0}-бет", notes: "{0}-слайдқа жазба", slide_comment: "{0}-слайдқа ескертпе", slide: "{0}-слайд",
      master: "Слайд үлгісі", cell: "{0}-жол, {1}-баған", line: "{0}-жол", comment: "Ескертпе", properties: "Құжат қасиеттері" },
    en: { page: "Page {0}", notes: "Notes to slide {0}", slide_comment: "Comment on slide {0}", slide: "Slide {0}",
      master: "Slide master", cell: "Row {0}, column {1}", line: "Line {0}", comment: "Comment", properties: "Document properties" },
  };
  const place = (value) => {
    if (!Array.isArray(value) || !value.length) return "";
    const pattern = (PLACE[lang] || PLACE.ru)[value[0]];
    return pattern ? pattern.replace(/\{(\d)\}/g, (_, index) => value[1 + Number(index)] ?? "") : "";
  };
  let LABEL = /\[(?:ИМЯ|ТЕЛЕФОН|ПОЧТА|АДРЕС|ОРГАНИЗАЦИЯ|ИИН_БИН|ИИН|БИН|ИНН|ОГРН|БИК|СЧЁТ_РФ|СЧЁТ|ДОКУМЕНТ|СНИЛС|КАРТА|КОШЕЛЁК|IP|ДЕЛО|ДОГОВОР|СУММА|УСЛОВИЯ|ПРОЕКТ|ПРОДУКТ|ТЕРМИН|КОД|СКРЫТО)-[1-9][0-9]{0,5}(?:\.[1-9][0-9]{0,2})?(?:#[0-9a-f]{4}(?:[0-9a-f]{12})?)?\]/g;
  const REVIEW_IDLE_MS = 30 * 60 * 1000;
  const RESULT_MS = 15 * 60 * 1000;
  const SLOW_MS = 8000;
  const MAX_FILE = 16 * 1024 * 1024;
  const SUPPORTED = /\.(pdf|docx|xlsx|pptx|csv|txt)$/i;

  // Plumbing ------------------------------------------------------------------

  // The launch token stays in closure memory only (never in storage, history or the address bar).
  const token = (() => {
    const fromHash = location.hash.slice(1);
    if (fromHash) history.replaceState(null, "", location.pathname);
    return fromHash;
  })();

  const { $, el, icon } = window.PG_DOM;

  // Static text: data-i18n sets textContent, data-i18n-attr sets "attribute:key;attribute:key".
  function applyI18n() {
    document.documentElement.lang = lang;
    for (const node of document.querySelectorAll("[data-i18n]")) node.textContent = t(node.dataset.i18n);
    for (const node of document.querySelectorAll("[data-i18n-attr]")) {
      for (const pair of node.dataset.i18nAttr.split(";")) {
        const [attribute, key] = pair.split(":");
        node.setAttribute(attribute, t(key));
      }
    }
    renderFaq();
  }

  const lost = () => ({ title: t("lostTitle"), detail: t("lostDetail"), action: t("lostAction"), lost: true });
  function connectionLost() {
    const box = $("connection");
    if (box.hidden) renderNotice(box, lost());
  }

  async function api(method, path, body, headers = {}) {
    const init = { method, headers: { "X-PrivacyGuard-Token": token, ...headers }, cache: "no-store" };
    if (body instanceof Blob || body instanceof ArrayBuffer) init.body = body;
    else if (body !== undefined) {
      init.body = JSON.stringify(body);
      init.headers["Content-Type"] = "application/json";
    }
    let response;
    try {
      response = await fetch(path, init);
    } catch {
      connectionLost();
      throw lost();
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw data.error || { title: t("failTitle"), detail: "", action: t("failAction") };
    return data;
  }

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  // Long operations run as server jobs; the window polls them and can cancel an analysis.
  const CANCELLED = { cancelled: true };
  let activeJob = null;

  async function job(start, { title, cancellable = false }) {
    $("progress-title").textContent = title;
    show("progress");
    setProgress(0.02, "prepare");
    const cancel = $("progress-cancel");
    const slow = $("progress-slow");
    cancel.hidden = true;
    slow.hidden = true;
    // The note about long work appears only when the work is actually long.
    const slowTimer = setTimeout(() => { slow.hidden = false; }, SLOW_MS);
    try {
      const { job: id } = await start;
      const ticket = { id, cancellable, cancelled: false };
      activeJob = ticket;
      if (cancellable) {
        cancel.hidden = false;
        cancel.removeAttribute("aria-busy");
        cancel.onclick = () => cancelJob(ticket);
      }
      try {
        for (;;) {
          await sleep(300);
          if (ticket.cancelled) throw CANCELLED;
          const status = await api("GET", `/api/jobs/${id}`);
          if (ticket.cancelled) {
            // The result arrived together with the cancellation: release it, never show it.
            if (status.state === "done" && status.result && status.result.session) closeSessionById(status.result.session);
            throw CANCELLED;
          }
          setProgress(status.progress, status.stage_code, status.stage);
          if (status.state === "done") return status.result;
          if (status.state === "failed") throw status.error;
        }
      } finally {
        if (activeJob === ticket) activeJob = null;
      }
    } finally {
      clearTimeout(slowTimer);
      cancel.hidden = true;
      cancel.onclick = null;
    }
  }

  function cancelJob(ticket) {
    if (ticket.cancelled) return;
    ticket.cancelled = true;
    $("progress-cancel").setAttribute("aria-busy", "true");
    $("progress-stage").textContent = t("cancelling");
    api("POST", `/api/jobs/${ticket.id}/cancel`).catch(() => { /* Already finished: the poll releases it. */ });
  }

  function setProgress(value, code, fallback) {
    const percent = Math.max(2, Math.min(100, Math.round(value * 100)));
    $("progress-bar").style.width = `${percent}%`;
    $("progress-percent").textContent = t("percent", percent);
    if (code) $("progress-stage").textContent = t(`stage_${code}`);
    else if (fallback) $("progress-stage").textContent = fallback;
    document.querySelector("#view-progress .meter").setAttribute("aria-valuenow", String(percent));
  }

  let toastTimer = 0;
  function toast(text) {
    const node = $("toast");
    node.replaceChildren(text);
    node.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { node.hidden = true; }, 3600);
  }

  function confirmDialog(title, text, ok, danger = false) {
    const trigger = document.activeElement;
    const dialog = $("confirm");
    $("confirm-title").textContent = title;
    $("confirm-text").textContent = text;
    const button = $("confirm-ok");
    button.textContent = ok;
    button.classList.toggle("danger", danger);
    button.classList.toggle("primary", !danger);
    dialog.returnValue = "";
    dialog.showModal();
    // A destructive choice is never the default focus.
    (danger ? dialog.querySelector('button[value="cancel"]') : button).focus();
    return new Promise((resolve) => dialog.addEventListener("close", () => {
      if (trigger && typeof trigger.focus === "function" && trigger.isConnected) trigger.focus();
      resolve(dialog.returnValue === "ok");
    }, { once: true }));
  }

  // Rare actions of one row, named in words. The browser closes the menu and returns focus.
  const menu = el("div", { class: "menu", popover: "auto" });
  function menuButton(label, items) {
    const button = el("button", { type: "button", class: "icon-button quiet", "aria-label": label, title: label }, icon("more"));
    button.popoverTargetElement = menu;
    button.addEventListener("click", () => {
      const box = button.getBoundingClientRect();
      const below = box.bottom + 110 < innerHeight;
      menu.style.top = below ? `${box.bottom + 4}px` : "auto";
      menu.style.bottom = below ? "auto" : `${innerHeight - box.top + 4}px`;
      menu.style.right = `${document.documentElement.clientWidth - box.right}px`;
      menu.replaceChildren(...items.map(({ label: text, icon: sign, run }) => el("button", { type: "button", class: "button quiet danger-text",
        onclick: () => { menu.hidePopover(); run(); } }, icon(sign), text)));
    });
    return button;
  }

  // Views ---------------------------------------------------------------------

  const state = {
    session: null, kept: new Set(), dirty: false, categories: [], marks: [], marksById: new Map(), markIndex: -1,
    nextPage: null, collapsed: new Set(), filter: "", only: "all", result: null, reviewActivity: 0,
    view: "start", settings: {}, organization: null, pendingRecord: null, showRecords: false, items: new Map(),
    groupLimit: new Map(), groupBoxes: new Map(), status: null, batch: null, batchFilter: "all", reviewTarget: null,
    batchSelected: new Set(), undo: [], redo: [], editing: false,
    admin: null, adminTab: "policy", adminProfile: null, audit: { offset: 0, entries: [] },
  };
  const NAV = { progress: "start", review: "start", result: "start", batch: "start", admin: "settings" };

  // Every change of the page moves focus to its heading, so a keyboard or a screen reader never loses its place.
  function show(view, focus = true) {
    if (state.view === "review" && view !== "review" && view !== "progress") closeSession();
    if (state.result && view !== "result") {
      state.result = null;
      for (const id of ["compare", "result-tally", "result-list", "result-cats", "result-lead", "save-note"]) $(id).replaceChildren();
    }
    if (!$("restore-output").hidden) clearRestored();
    for (const section of document.querySelectorAll(".view")) section.hidden = section.id !== `view-${view}`;
    const tab = NAV[view] ?? view;
    for (const button of document.querySelectorAll(".nav-item")) {
      if (button.dataset.go === tab) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    }
    state.view = view;
    hideError();
    $("pick").hidden = true;
    if (view === "history") loadHistory();
    if (view === "restore") {
      renderRestoreRights();
      loadRecords(state.pendingRecord, state.showRecords);
      state.pendingRecord = null;
      state.showRecords = false;
    }
    if (view === "settings") renderSettings();
    if (view === "batch") renderBatch();
    window.scrollTo({ top: 0 });
    if (focus) {
      const heading = document.querySelector(`#view-${view} h1`);
      heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
    }
  }

  // Navigation started by the person: protects an edited review and a running job.
  async function go(view) {
    if (state.view === "progress" && activeJob) {
      if (!activeJob.cancellable) { toast(t("waitJob")); return; }
      cancelJob(activeJob);
    }
    if (state.view === "review" && view !== "review" && state.dirty
        && !(await confirmDialog(t("leaveTitle"), t("leaveText"), t("leaveOk")))) return;
    show(view);
    if (view === "admin") await openAdmin();
  }

  // A server error carries its texts in every language; a window key (actionKey) is translated here.
  function localizedError(error) {
    const texts = (error && error.languages && error.languages[lang]) || error || {};
    return { ...error, ...texts, action: error && error.actionKey ? t(error.actionKey) : texts.action };
  }

  function renderNotice(target, raw) {
    const error = localizedError(raw);
    target.replaceChildren(...[
      el("h3", { text: error.title || t("failTitle") }),
      error.detail ? el("p", { text: error.detail }) : null,
      error.items && error.items.length ? el("ul", {}, ...error.items.map((item) => el("li", { text: item }))) : null,
      error.action ? el("p", { class: "action", text: error.action }) : null,
    ].filter(Boolean));
    target.hidden = false;
  }
  function showError(error, back) {
    if (error === CANCELLED) {
      // Cancelled from the progress screen: back to the start. Cancelled by leaving it: stay there.
      if (state.view === "progress") show(state.reviewTarget ? "batch" : "start");
      toast(t("cancelled"));
      return;
    }
    if (back) show(back);
    if (error && error.lost) return; // The connection notice is already on screen.
    const box = $("error");
    const current = document.querySelector(".view:not([hidden])");
    if (current) {
      const anchor = current.querySelector(".page-bar, .workbar");
      anchor ? anchor.after(box) : current.prepend(box);
    }
    state.error = error || {};
    renderNotice(box, state.error);
    box.focus({ preventScroll: true });
    box.scrollIntoView({ block: "nearest" });
  }
  function hideError() { $("error").hidden = true; }

  // Intake (start and restore share one pattern: a drop zone, text on demand) ---

  // Switches an intake between its file pane and its text form.
  function textMode(filePane, form, on, focus = true) {
    filePane.hidden = on;
    form.hidden = !on;
    if (focus) (on ? form.querySelector("textarea") : filePane.querySelector(".drop input")).focus();
  }

  // Files from a drop: plain files keep their names; folders are walked (webkitGetAsEntry).
  async function droppedFiles(transfer) {
    const entries = [...(transfer.items || [])].map((item) => item.webkitGetAsEntry && item.webkitGetAsEntry()).filter(Boolean);
    if (!entries.length || entries.every((entry) => entry.isFile)) {
      return [...transfer.files].map((file) => ({ file, path: file.name }));
    }
    const result = [];
    const walk = async (entry, prefix, depth) => {
      if (result.length > 400 || depth > 16) return;
      if (entry.isFile) {
        const file = await new Promise((resolve) => entry.file(resolve, () => resolve(null)));
        if (file) result.push({ file, path: `${prefix}${file.name}` });
        return;
      }
      const reader = entry.createReader();
      for (;;) {
        const batch = await new Promise((resolve) => reader.readEntries(resolve, () => resolve([])));
        if (!batch.length) break;
        for (const child of batch) await walk(child, `${prefix}${entry.name}/`, depth + 1);
      }
    };
    for (const entry of entries) await walk(entry, "", 0);
    return result;
  }

  function setupDrop(zone, input, handler) {
    input.addEventListener("change", () => {
      const files = [...input.files].map((file) => ({ file, path: file.webkitRelativePath || file.name }));
      input.value = "";
      handler(files);
    });
    for (const type of ["dragenter", "dragover"]) zone.addEventListener(type, (event) => { event.preventDefault(); zone.classList.add("is-over"); });
    for (const type of ["dragleave", "drop"]) zone.addEventListener(type, () => zone.classList.remove("is-over"));
    zone.addEventListener("drop", async (event) => { event.preventDefault(); handler(await droppedFiles(event.dataTransfer)); });
    // Files dropped anywhere on the view are taken as well.
    const view = zone.closest(".view");
    view.addEventListener("dragover", (event) => event.preventDefault());
    view.addEventListener("drop", async (event) => {
      if (event.defaultPrevented) return;
      event.preventDefault();
      handler(await droppedFiles(event.dataTransfer));
    });
  }

  // Start ---------------------------------------------------------------------

  // One file opens for review; several files or a folder go to the batch list.
  async function takeFiles(entries) {
    if (!entries || !entries.length) return;
    if (entries.length === 1 && !entries[0].path.includes("/")) { analyzeFile(entries[0].file); return; }
    await addToBatch(entries, true);
  }

  async function analyzeFile(file) {
    if (!file) return;
    if (file.size > MAX_FILE) {
      showError({ title: t("tooBigTitle"), detail: t("tooBigDetail"), action: t("tooBigAction") }, "start");
      return;
    }
    try {
      const data = await file.arrayBuffer();
      const view = await job(api("POST", "/api/analyze", data, { "X-File-Name": encodeURIComponent(file.name) }),
        { title: t("checkingFile", file.name), cancellable: true });
      await openReview(view);
    } catch (error) {
      showError(error, "start");
    }
  }

  async function analyzeText(event) {
    event.preventDefault();
    const input = $("text-input");
    const text = input.value;
    if (!text.trim()) { input.focus(); return; }
    try {
      const view = await job(api("POST", "/api/analyze-text", { text }), { title: t("checkingText"), cancellable: true });
      if (input.value === text) {
        input.value = "";
        textMode($("start-file"), $("text-form"), false, false);
      }
      view.pasted = true;
      await openReview(view);
    } catch (error) { showError(error, "start"); }
  }

  function setupIntake() {
    const pane = $("start-file"), form = $("text-form");
    $("text-open").addEventListener("click", () => textMode(pane, form, true));
    $("text-cancel").addEventListener("click", () => { $("text-input").value = ""; textMode(pane, form, false); });
    form.addEventListener("submit", analyzeText);
    form.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) form.requestSubmit();
    });
    setupDrop($("drop"), $("file"), takeFiles);
    $("folder").addEventListener("change", (event) => {
      const input = event.currentTarget;
      const files = [...input.files].map((file) => ({ file, path: file.webkitRelativePath || file.name }));
      input.value = "";
      if (files.length) addToBatch(files, true);
    });

    const restorePane = $("restore-file-pane"), restoreForm = $("restore-text-form");
    $("restore-text-open").addEventListener("click", () => textMode(restorePane, restoreForm, true));
    $("restore-text-cancel").addEventListener("click", () => { $("restore-text").value = ""; textMode(restorePane, restoreForm, false); });
    restoreForm.addEventListener("submit", restoreText);
    setupDrop($("restore-drop"), $("restore-file"), (files) => files.length && restoreFile(files[0].file));

    // Ctrl+V outside a text field: a copied file is opened, copied text goes to the text form.
    document.addEventListener("paste", (event) => {
      const target = event.target;
      if (target.closest && target.closest("input, textarea, select, dialog")) return;
      const data = event.clipboardData;
      if (!data || (state.view !== "start" && state.view !== "restore")) return;
      const file = data.files && data.files[0];
      const text = data.getData("text/plain");
      if (!file && !text.trim()) return;
      event.preventDefault();
      if (state.view === "start") {
        if (file) { analyzeFile(file); return; }
        $("text-input").value = text;
        textMode(pane, form, true);
      } else {
        if (file) { restoreFile(file); return; }
        $("restore-text").value = text;
        textMode(restorePane, restoreForm, true);
      }
    });
    $("profile-select").addEventListener("change", async (event) => {
      try {
        state.settings = await api("POST", "/api/settings", { profile: event.target.value });
        await loadOrganization();
        toast(t("profileSaved"));
      } catch (error) { showError(error); }
    });
  }

  // Organization policy ---------------------------------------------------------

  async function loadOrganization() {
    try {
      state.organization = await api("GET", "/api/organization");
    } catch { state.organization = null; }
    renderProfileBar();
  }

  function renderProfileBar() {
    const org = state.organization;
    const bar = $("profile-bar");
    if (!org || !org.profiles || org.source === "built-in") { bar.hidden = true; return; }
    bar.hidden = false;
    const select = $("profile-select"), fixed = $("profile-fixed");
    const current = org.profiles.find((profile) => profile.id === org.selected) || org.profiles[0];
    if (org.allow_choice && org.profiles.length > 1) {
      select.hidden = false;
      fixed.hidden = true;
      select.previousElementSibling.hidden = false;
      select.replaceChildren(...org.profiles.map((profile) => el("option", { value: profile.id, text: profile.name })));
      select.value = org.selected;
    } else {
      select.hidden = true;
      select.previousElementSibling.hidden = true;
      fixed.hidden = false;
      fixed.textContent = t("profileFixed", current.name);
    }
  }

  const selectedProfile = () => {
    const org = state.organization;
    return org && org.profiles ? org.profiles.find((profile) => profile.id === org.selected) : null;
  };

  // Review --------------------------------------------------------------------

  async function openReview(view) {
    state.session = view;
    // Only a file opened from a batch belongs to it; the server says which (BUG-021).
    state.reviewTarget = view.batch || null;
    state.undo = [];
    state.redo = [];
    updateUndo();
    state.reviewActivity = Date.now();
    // The organization profile may keep some categories readable by default (optional).
    state.kept = new Set(view.items.filter((item) => item.default_keep && !item.locked).map((item) => item.id));
    state.dirty = false;
    state.filter = "";
    state.only = "all";
    state.collapsed = new Set();
    state.groupLimit = new Map();
    state.items = new Map(view.items.map((item) => [item.id, item]));
    state.markIndex = -1;
    $("filter").value = "";
    $("filter-wrap").hidden = view.items.length <= SEARCH_FROM;
    explainItem(null);
    $("review-title").textContent = view.name;
    const chip = $("review-profile");
    chip.hidden = !view.profile || !state.organization || state.organization.source === "built-in";
    if (view.profile) chip.textContent = t("profileFixed", view.profile.name);
    const warning = $("review-warning");
    if (!view.complete) {
      renderNotice(warning, { title: t("incompleteTitle"), detail: t("incompleteDetail"), items: view.issues, action: t("incompleteAction") });
    } else if (view.notes.length) {
      renderNotice(warning, { title: t("notesTitle"), items: view.notes.map((note) => t(`note_${note}`)) });
    } else warning.hidden = true;
    const reversible = view.reversible_available;
    for (const radio of document.querySelectorAll('input[name="mode"]')) {
      if (radio.value === "reversible") {
        radio.disabled = !reversible;
        radio.checked = reversible;
      } else radio.checked = !reversible;
    }
    renderGroups();
    show("review");
    for (const part of ["sheet", "groups"]) $(part).parentElement.scrollTop = 0;
    $("sheet").scrollTop = 0;
    $("sheet").replaceChildren(el("p", { class: "empty", text: t("loading") }));
    try {
      const page = await api("GET", `/api/sessions/${view.session}/preview`);
      if (state.session?.session === view.session) renderSheet(page, false);
    } catch (error) {
      if (state.session?.session === view.session) showError(error);
    }
  }

  // The choice is offered only when there is one; the note describes only what is selected.
  function renderMode(hidden = hiddenCount()) {
    const view = state.session;
    if (!view) return;
    const nothing = !hidden && view.complete;
    const forced = !view.reversible_available;
    const final = document.querySelector('input[name="mode"]:checked').value === "final";
    const days = view.profile ? view.profile.retention_days : 365;
    $("mode-choice").hidden = nothing || forced;
    $("mode-note").textContent = nothing ? t("modeNone")
      : forced ? (!view.reversible_policy ? t("modePolicy") : view.complete ? t("modePdf") : t("modePartial"))
        : final ? t("modeFinal") : t("modeReversible", days);
    $("mode-note").classList.toggle("is-warn", nothing || forced || final);
    $("protect").textContent = !view.complete ? t("protectText") : nothing ? t("protectNone") : t("protect");
  }

  const itemById = (id) => state.items.get(id);
  const GROUP_PAGE = 100;
  const SEARCH_FROM = 12;
  const occurrences = (items) => items.reduce((sum, item) => sum + item.count, 0);
  const hiddenCount = () => occurrences(state.session ? state.session.items.filter((item) => !state.kept.has(item.id)) : []);
  // Findings a person should look at: model guesses, shape-only matches and repeats.
  // The organization's own dictionary and patterns, labels and checksums are statements, not guesses.
  const needsAttention = (item) => !item.locked && item.source === "detector"
    && (item.confidence === "low" || ["model", "repeat", "format", "grammar"].includes(item.reason));

  const ONLY = { all: () => true, attention: needsAttention, kept: (item) => state.kept.has(item.id) };

  function renderSummary() {
    const items = state.session.items;
    const total = occurrences(items), hidden = hiddenCount();
    $("tally-text").replaceChildren(...(total ? [el("strong", { text: num(hidden) }), " ", t("tally", hidden, total)] : [t("tallyNone")]));
    let choices = 0;
    for (const button of $("review-filters").children) {
      const count = occurrences(items.filter(ONLY[button.dataset.only]));
      button.querySelector("b").textContent = num(count);
      button.hidden = !count && state.only !== button.dataset.only;
      button.setAttribute("aria-pressed", String(state.only === button.dataset.only));
      if (!button.hidden) choices += 1;
    }
    $("review-filters").hidden = choices < 2;
    renderMode(hidden);
  }

  // The panel keeps one place for the reason of a finding, so the list never jumps under the pointer.
  function explainItem(item) {
    const box = $("explain");
    if (!item) { box.textContent = t("caveat"); return; }
    const sure = item.source === "detector" && !item.locked && !["dictionary", "pattern"].includes(item.reason);
    const rule = item.mandatory ? "mandatoryTitle" : item.locked ? "alwaysHiddenTitle" : item.default_keep ? "optionalTitle" : "";
    box.replaceChildren(el("strong", { text: item.label }), sure ? `, ${t(`conf_${item.confidence}`)}` : "", ". ", t(`reason_${item.reason}`),
      item.hint ? ` (${item.hint}).` : ".", rule ? ` ${t(rule)}.` : "");
  }

  function renderGroups() {
    const view = state.session;
    const query = state.filter.trim().toLocaleLowerCase(t("locale"));
    const groups = new Map();
    for (const item of view.items) {
      if (query && !item.value.toLocaleLowerCase(t("locale")).includes(query) && !item.label.toLocaleLowerCase(t("locale")).includes(query)) continue;
      if (!ONLY[state.only](item)) continue;
      if (!groups.has(item.category)) groups.set(item.category, { label: item.label, items: [] });
      groups.get(item.category).items.push(item);
    }
    const filtered = Boolean(query || state.only !== "all");
    const nodes = [];
    state.groupBoxes = new Map();
    for (const [category, group] of groups) {
      const editable = group.items.filter((item) => !item.locked && !item.manual);
      const groupBox = el("input", { type: "checkbox", disabled: !editable.length, "aria-label": t("hideAll", group.label) });
      state.groupBoxes.set(category, { box: groupBox, items: group.items });
      syncGroup(category);
      groupBox.addEventListener("change", () => {
        const changes = editable.map((item) => [item.id, state.kept.has(item.id), !groupBox.checked]);
        for (const item of editable) groupBox.checked ? state.kept.delete(item.id) : state.kept.add(item.id);
        record({ type: "keep", changes });
        state.dirty = true;
        for (const item of editable) paintMarks(item.id);
        renderGroups();
      });
      const list = el("ul", { class: "values" });
      // Long groups render in pages so that a choice in a large table stays instant.
      const limit = state.groupLimit.get(category) || GROUP_PAGE;
      for (const item of group.items.slice(0, limit)) {
        const kept = state.kept.has(item.id);
        const box = el("input", { type: "checkbox", checked: !kept, disabled: item.locked || item.manual, "aria-label": t("hideOne", item.value) });
        box.addEventListener("change", () => toggleKept(item.id, !box.checked));
        box.addEventListener("focus", () => explainItem(item));
        const side = el("span", { class: "side" }, item.count > 1 ? el("span", { class: "num", text: t("occurrences", item.count) }) : null);
        if (item.locked) {
          side.append(icon("lock"), item.mandatory ? t("mandatory") : t("alwaysHidden"));
          side.title = item.mandatory ? t("mandatoryTitle") : t("alwaysHiddenTitle");
        } else if (needsAttention(item)) {
          side.append(el("i", { class: "dot", title: t(`reason_${item.reason}`) }), el("span", { class: "visually-hidden", text: t("needsAttention") }));
        }
        const classes = [kept ? "is-kept" : "", item.manual ? "is-manual" : ""].filter(Boolean).join(" ");
        const row = el("li", { class: classes || null, "data-item": item.id,
          onmouseenter: () => { focusItem(item.id); explainItem(item); }, onmouseleave: () => { focusItem(null); explainItem(null); } },
        el("label", {}, box, el("span", { class: "value", text: item.value })), side);
        if (item.manual) row.append(el("button", { type: "button", class: "button quiet small unmark", text: t("remove"), onclick: () => unmark(item.id) }));
        list.append(row);
      }
      if (group.items.length > limit) {
        list.append(el("li", { class: "values-more" }, el("button", { type: "button", class: "button quiet small",
          text: t("moreItems", Math.min(GROUP_PAGE, group.items.length - limit)),
          onclick: () => { state.groupLimit.set(category, limit + GROUP_PAGE); renderGroups(); } })));
      }
      const collapsed = state.collapsed.has(category) && !filtered;
      const toggle = el("button", { type: "button", class: "group-toggle", "aria-expanded": String(!collapsed), "aria-label": t("collapse", group.label),
        onclick: () => {
          state.collapsed.has(category) ? state.collapsed.delete(category) : state.collapsed.add(category);
          renderGroups();
        } }, icon("down"));
      const description = state.categories.find((entry) => entry.id === category)?.description;
      nodes.push(el("div", { class: `group${collapsed ? " is-collapsed" : ""}` },
        el("div", { class: "group-head" },
          el("label", { title: description || null }, groupBox, el("span", { text: group.label })),
          el("span", { class: "group-count", text: num(occurrences(group.items)) }), toggle), list));
    }
    if (!nodes.length) nodes.push(el("p", { class: "empty", text: filtered ? t("nothingMatches") : t("nothingFound") }));
    $("groups").replaceChildren(...nodes);
    renderSummary();
  }

  // A person's choice to keep or hide, recorded for undo.
  function toggleKept(id, kept) {
    const item = itemById(id);
    if (!item || item.locked || item.manual || state.kept.has(id) === kept) return;
    record({ type: "keep", changes: [[id, !kept, kept]] });
    setKept(id, kept);
  }

  function setKept(id, kept) {
    const item = itemById(id);
    if (!item || item.locked || item.manual) return;
    kept ? state.kept.add(id) : state.kept.delete(id);
    state.dirty = true;
    paintMarks(id);
    const row = $("groups").querySelector(`li[data-item="${CSS.escape(id)}"]`);
    if (row) {
      row.classList.toggle("is-kept", kept);
      const box = row.querySelector("input");
      if (box) box.checked = !kept;
    }
    syncGroup(item.category);
    renderSummary();
  }

  function syncGroup(category) {
    const entry = state.groupBoxes.get(category);
    if (!entry) return;
    const hidden = entry.items.filter((item) => !state.kept.has(item.id)).length;
    entry.box.checked = hidden === entry.items.length;
    entry.box.indeterminate = hidden > 0 && hidden < entry.items.length;
  }

  function marked(tag, item, props = {}) {
    const node = el(tag, props);
    node.dataset.index = String(item.index);
    if (item.formula) node.append(el("span", { class: "formula-sign", text: "=" }));
    let cursor = 0;
    for (const [start, end, id] of item.marks) {
      if (start < cursor) continue;
      node.append(item.text.slice(cursor, start));
      node.append(el("mark", { "data-item": id, role: "button", tabindex: "-1", text: item.text.slice(start, end) }));
      cursor = end;
    }
    node.append(item.text.slice(cursor));
    return node;
  }

  let moreObserver = null;
  function renderSheet(page, append) {
    const sheet = $("sheet");
    const nodes = [];
    let lastWhere = append ? sheet.dataset.lastWhere || "" : "";
    let grid = null, gridKey = null, gridRow = null, rowNode = null, rowCol = 0;
    for (const item of page.elements) {
      if (item.table !== undefined) {
        if (gridKey !== item.table) {
          grid = el("tbody");
          nodes.push(el("div", { class: "grid-wrap" }, el("table", { class: "grid" }, grid)));
          gridKey = item.table; gridRow = null;
        }
        if (gridRow !== item.row) {
          rowNode = el("tr", {}, el("th", { scope: "row", text: String(item.row) }));
          grid.append(rowNode);
          gridRow = item.row; rowCol = 0;
        }
        while (++rowCol < item.col) rowNode.append(el("td"));
        rowNode.append(marked("td", item));
        continue;
      }
      gridKey = null;
      const where = place(item.place);
      const isLine = Array.isArray(item.place) && item.place[0] === "line";
      if (where && where !== lastWhere && !isLine) {
        nodes.push(el("span", { class: "where", text: where }));
        lastWhere = where;
      }
      nodes.push(marked("p", item, { class: item.hidden ? "para meta" : "para", title: isLine ? where : null }));
    }
    sheet.dataset.lastWhere = lastWhere;
    sheet.querySelector(".more")?.remove();
    if (!append) sheet.replaceChildren();
    if (!append && !page.elements.length) nodes.push(el("p", { class: "empty", text: t("noText") }));
    sheet.append(...nodes);
    state.nextPage = page.next;
    if (moreObserver) moreObserver.disconnect();
    if (page.next !== null && page.next !== undefined) {
      const button = el("button", { type: "button", class: "button", text: t("showMore"), onclick: loadMore });
      const more = el("div", { class: "more" }, button);
      sheet.append(more);
      // Long documents load the next page as the person scrolls; the button stays for keyboard use.
      moreObserver = new IntersectionObserver((entries) => {
        if (entries.some((entry) => entry.isIntersecting) && button.getAttribute("aria-busy") !== "true") button.click();
      }, { root: sheet, rootMargin: "400px" });
      moreObserver.observe(more);
    }
    indexMarks();
  }

  async function loadMore(event) {
    const button = event.currentTarget;
    const session = state.session.session;
    button.setAttribute("aria-busy", "true");
    try {
      const page = await api("GET", `/api/sessions/${session}/preview?offset=${state.nextPage}`);
      if (state.session?.session === session) renderSheet(page, true);
    } catch (error) {
      button.removeAttribute("aria-busy");
      if (state.session?.session === session) showError(error);
    }
  }

  // Marks are indexed by item so that a choice repaints only that item's occurrences.
  function indexMarks() {
    state.marks = [...$("sheet").querySelectorAll("mark")];
    state.marksById = new Map();
    for (const mark of state.marks) {
      const id = mark.dataset.item;
      if (!state.marksById.has(id)) state.marksById.set(id, []);
      state.marksById.get(id).push(mark);
    }
    for (const id of state.marksById.keys()) paintMarks(id);
    if (state.markIndex >= state.marks.length) state.markIndex = -1;
    updateMarkPosition();
  }

  function paintMarks(id) {
    const item = itemById(id);
    const kept = state.kept.has(id);
    const title = !item ? "" : `${item.label}: ${item.locked ? t("markHintLocked") : kept ? t("markHintKept") : t("markHint")}`;
    for (const mark of state.marksById.get(id) || []) {
      mark.classList.toggle("is-kept", kept);
      mark.classList.toggle("is-manual", Boolean(item && item.manual));
      mark.classList.toggle("is-locked", Boolean(item && item.locked));
      mark.setAttribute("aria-pressed", String(!kept));
      if (item && (item.locked || item.manual)) mark.setAttribute("aria-disabled", "true");
      mark.title = title;
    }
  }

  function updateMarkPosition() {
    const n = state.marks.length;
    $("mark-pos").textContent = t("markPos", state.markIndex + 1, n);
    $("prev-mark").disabled = !n;
    $("next-mark").disabled = !n;
  }

  function stepMark(delta) {
    const n = state.marks.length;
    if (!n) return;
    state.markIndex = (state.markIndex + delta + n) % n;
    const mark = state.marks[state.markIndex];
    for (const item of document.querySelectorAll("#sheet mark.is-focus")) item.classList.remove("is-focus");
    mark.classList.add("is-focus");
    mark.focus({ preventScroll: true });
    mark.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    focusRow(mark.dataset.item);
    explainItem(itemById(mark.dataset.item));
    updateMarkPosition();
  }

  function focusRow(id) {
    for (const row of $("groups").querySelectorAll("li.is-focus")) row.classList.remove("is-focus");
    if (!id) return;
    const row = $("groups").querySelector(`li[data-item="${CSS.escape(id)}"]`);
    if (row) { row.classList.add("is-focus"); row.scrollIntoView({ block: "nearest" }); }
  }

  // The document follows the list only when the pointer rests on a value.
  let focusedItem = null, dwell = 0;
  function focusItem(id) {
    clearTimeout(dwell);
    for (const mark of state.marksById.get(focusedItem) || []) mark.classList.remove("is-focus");
    focusedItem = id;
    const marks = state.marksById.get(id) || [];
    for (const mark of marks) mark.classList.add("is-focus");
    const first = marks[0];
    if (first) dwell = setTimeout(() => {
      const sheet = $("sheet");
      const box = sheet.getBoundingClientRect(), r = first.getBoundingClientRect();
      if (r.top < box.top || r.bottom > box.bottom) sheet.scrollTop += r.top - box.top - box.height / 3;
    }, 220);
  }

  async function reloadAfterChange(data) {
    const session = data.session.session;
    if (state.session?.session !== session) return;
    const loadedCount = state.nextPage || 120;
    const { profile, pasted } = state.session;
    state.session = data.session;
    state.session.profile = data.session.profile || profile;
    // Pasted text keeps «Копировать защищённый текст» after marks are changed (PG-QA-12).
    state.session.pasted = pasted;
    state.items = new Map(data.session.items.map((item) => [item.id, item]));
    for (const id of [...state.kept]) if (!itemById(id)) state.kept.delete(id);
    renderGroups();
    const sheet = $("sheet");
    const scroll = sheet.scrollTop;
    let offset = 0;
    let first = true;
    while (offset < loadedCount) {
      const page = await api("GET", `/api/sessions/${session}/preview?offset=${offset}`);
      if (state.session?.session !== session) return;
      renderSheet(page, !first);
      first = false;
      if (page.next == null) break;
      offset = page.next;
    }
    sheet.scrollTop = scroll;
  }

  // Edits of the review go to the server, which checks every range; each one can be undone.
  async function reviewEdit(action, body) {
    const session = state.session.session;
    if (state.editing) return null;
    state.editing = true;
    updateUndo();
    try {
      const data = await api("POST", `/api/sessions/${session}/${action}`, body);
      if (state.session?.session !== session) return null;
      hideError();
      state.dirty = true;
      if (action === "unmark") state.kept.delete(body.item);
      await reloadAfterChange(data);
      return data;
    } catch (error) {
      if (state.session?.session === session) showError(error);
      return null;
    } finally {
      state.editing = false;
      updateUndo();
    }
  }

  function record(entry) {
    state.undo.push(entry);
    if (state.undo.length > 200) state.undo.shift();
    state.redo = [];
    updateUndo();
  }

  function updateUndo() {
    if (!$("undo")) return;
    $("undo").disabled = Boolean(state.editing) || !(state.undo && state.undo.length);
    $("redo").disabled = Boolean(state.editing) || !(state.redo && state.redo.length);
  }

  async function markManual(text, category) {
    const data = await reviewEdit("manual", { text, category });
    if (data) record({ type: "mark", id: data.added, spans: data.spans, category: data.category });
    return Boolean(data);
  }

  async function markRange(spans, category, everywhere) {
    const data = await reviewEdit("mark", { spans, category, everywhere });
    if (data) record({ type: "mark", id: data.added, spans: data.spans, category: data.category });
    return Boolean(data);
  }

  async function unmark(id) {
    const data = await reviewEdit("unmark", { item: id });
    if (data && data.spans) record({ type: "unmark", id, spans: data.spans, category: data.category });
  }

  // Undo applies the opposite of the last change; redo repeats it. Ranges are re-checked by the server.
  async function applyEntry(entry, reverse) {
    if (entry.type === "keep") {
      for (const [id, before, after] of entry.changes) setKept(id, reverse ? before : after);
      renderGroups();
      return true;
    }
    const add = (entry.type === "mark") !== reverse;
    if (add) {
      const data = await reviewEdit("mark", { spans: entry.spans, category: entry.category, everywhere: false });
      if (data) entry.id = data.added;
      return Boolean(data);
    }
    return Boolean(await reviewEdit("unmark", { item: entry.id }));
  }

  async function stepHistory(reverse) {
    const from = reverse ? state.undo : state.redo;
    const to = reverse ? state.redo : state.undo;
    if (state.editing || !from.length) return;
    const entry = from.pop();
    if (await applyEntry(entry, reverse)) {
      to.push(entry);
      state.dirty = true;
      toast(t(reverse ? "undone" : "redone"));
    } else from.push(entry);
    updateUndo();
  }

  // The selected range as [element index, start, end] in the element's own text, or null.
  function selectedRange() {
    const selection = window.getSelection();
    if (!selection || !selection.rangeCount || selection.isCollapsed) return null;
    const range = selection.getRangeAt(0);
    const host = (node) => (node.nodeType === 1 ? node : node.parentElement)?.closest("[data-index]");
    const root = host(range.startContainer);
    if (!root || root !== host(range.endContainer) || !$("sheet").contains(root)) return { outside: true };
    const offset = (container, position) => {
      const part = document.createRange();
      part.setStart(root, 0);
      part.setEnd(container, position);
      const copy = part.cloneContents();
      for (const sign of copy.querySelectorAll(".formula-sign")) sign.remove();
      return copy.textContent.length;
    };
    const start = offset(range.startContainer, range.startOffset);
    const end = offset(range.endContainer, range.endOffset);
    return end > start ? { span: [Number(root.dataset.index), start, end] } : null;
  }

  function setupReview() {
    const pick = $("pick");
    const sheet = $("sheet");
    const closePick = () => { pick.hidden = true; };
    const showPick = () => {
      const selection = window.getSelection();
      const text = selection && selection.rangeCount ? selection.toString().trim() : "";
      if (!text || text.length > 500 || !sheet.contains(selection.anchorNode)) { closePick(); return; }
      const chosen = selectedRange();
      if (!chosen || chosen.outside) { closePick(); if (chosen) toast(t("selectOneElement")); return; }
      pick.dataset.span = JSON.stringify(chosen.span);
      // A selection inside one mark keeps that mark's category unless the person picks another.
      const range = selection.getRangeAt(0);
      const markOf = (node) => (node.nodeType === 1 ? node : node.parentElement)?.closest("mark");
      const inside = markOf(range.startContainer);
      const category = inside && inside === markOf(range.endContainer) && itemById(inside.dataset.item)?.category;
      if (category && [...$("pick-category").options].some((option) => option.value === category)) $("pick-category").value = category;
      const rect = selection.getRangeAt(0).getBoundingClientRect();
      const host = sheet.parentElement.getBoundingClientRect();
      pick.hidden = false;
      const width = pick.offsetWidth;
      pick.style.left = `${Math.min(Math.max(0, rect.left - host.left), Math.max(0, host.width - width))}px`;
      // Near the lower edge the choice opens above the selection.
      const below = rect.bottom - host.top + 8;
      pick.style.top = `${below + pick.offsetHeight > host.height ? Math.max(0, rect.top - host.top - pick.offsetHeight - 8) : below}px`;
      pick.dataset.text = text;
    };
    sheet.addEventListener("mouseup", () => setTimeout(showPick, 0));
    sheet.addEventListener("keyup", (event) => { if (event.shiftKey) showPick(); });
    sheet.addEventListener("click", (event) => {
      const mark = event.target.closest("mark");
      if (!mark || (window.getSelection() && window.getSelection().toString())) return;
      toggleKept(mark.dataset.item, !state.kept.has(mark.dataset.item));
      state.markIndex = state.marks.indexOf(mark);
      updateMarkPosition();
      focusRow(mark.dataset.item);
      explainItem(itemById(mark.dataset.item));
    });
    sheet.addEventListener("keydown", (event) => {
      const mark = event.target.closest && event.target.closest("mark");
      if (mark && (event.key === "Enter" || event.key === " ")) {
        event.preventDefault();
        toggleKept(mark.dataset.item, !state.kept.has(mark.dataset.item));
      }
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closePick();
      if (state.view === "review" && (event.ctrlKey || event.metaKey) && !$("confirm").open
          && !event.target.closest("input, textarea, select")) {
        const key = event.key.toLowerCase();
        if (key === "z" || key === "я" || key === "y" || key === "н") {
          event.preventDefault();
          stepHistory((key === "z" || key === "я") && !event.shiftKey);
          return;
        }
      }
      if (state.view !== "review" || !event.altKey || $("confirm").open) return;
      if (event.key === "ArrowDown") { event.preventDefault(); stepMark(1); }
      else if (event.key === "ArrowUp") { event.preventDefault(); stepMark(-1); }
    });
    document.addEventListener("mousedown", (event) => { if (!pick.contains(event.target) && !sheet.contains(event.target)) closePick(); });
    $("pick-close").addEventListener("click", closePick);
    const pickMark = async (everywhere) => {
      closePick();
      window.getSelection().removeAllRanges();
      await markRange([JSON.parse(pick.dataset.span)], $("pick-category").value, everywhere);
    };
    $("pick-here").addEventListener("click", () => pickMark(false));
    $("pick-hide").addEventListener("click", () => pickMark(true));
    $("undo").addEventListener("click", () => stepHistory(true));
    $("redo").addEventListener("click", () => stepHistory(false));
    $("prev-mark").addEventListener("click", () => stepMark(-1));
    $("next-mark").addEventListener("click", () => stepMark(1));
    $("filter").addEventListener("input", (event) => { state.filter = event.target.value; renderGroups(); });
    for (const button of $("review-filters").children) {
      button.addEventListener("click", () => { state.only = button.dataset.only; renderGroups(); });
    }
    $("manual-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const text = $("manual-text").value.trim();
      if (!text) { $("manual-text").focus(); return; }
      if (await markManual(text, $("manual-category").value)) $("manual-text").value = "";
    });
    for (const radio of document.querySelectorAll('input[name="mode"]')) radio.addEventListener("change", () => renderMode());
    $("protect").addEventListener("click", protect);
    $("review-back").addEventListener("click", () => go(state.reviewTarget ? "batch" : "start"));
  }

  async function protect() {
    const view = state.session;
    const reversible = hiddenCount() > 0 && document.querySelector('input[name="mode"]:checked').value === "reversible";
    const kept = occurrences(view.items.filter((item) => state.kept.has(item.id)));
    if (!view.complete && !(await confirmDialog(t("confirmPartialTitle"), t("confirmPartial"), t("confirmPartialOk")))) return;
    if (kept && !(await confirmDialog(t("confirmKeptTitle"), t("confirmKept", kept), t("confirmKeptOk")))) return;
    if (view.complete && !reversible && hiddenCount() > 0 && view.reversible_available
        && !(await confirmDialog(t("confirmFinalTitle"), t("confirmFinal"), t("confirmFinalOk"), true))) return;
    if (state.session === view) await runProtect(view, reversible, !view.complete);
  }

  async function runProtect(view, reversible, textOnly) {
    const body = { kept: [...state.kept], reversible, text_only: textOnly };
    try {
      const result = await job(api("POST", `/api/sessions/${view.session}/protect`, body), { title: t("protecting", view.name) });
      if (result.batch === "gone") {
        state.reviewTarget = null;
        toast(t("reviewBatchGone"));
      }
      openResult(result, view);
    } catch (error) {
      showError(error, "review");
      if (!textOnly && error && (error.code === "OUTPUT_UNSUPPORTED" || error.code === "OUTPUT_UNVERIFIED")) {
        // The original format cannot be released; the checked text can.
        $("error").append(el("button", { type: "button", class: "button", text: t("saveTextInstead"),
          onclick: () => { hideError(); runProtect(view, false, true); } }));
      }
    }
  }

  // Result --------------------------------------------------------------------

  // The long code of a label is shortened on screen only: the text and a copied selection keep it whole.
  function stamp(label) {
    const [name, code] = label.slice(0, -1).split("#");
    return el("span", { class: "stamp", title: code ? label : null }, name, code ? "#" : null, code ? el("i", { text: code }) : null, "]");
  }

  function stamped(text, pdf) {
    const nodes = [];
    let cursor = 0;
    for (const match of text.matchAll(LABEL)) {
      nodes.push(text.slice(cursor, match.index));
      nodes.push(pdf ? el("span", { class: "gone", text: "████", title: match[0] }) : stamp(match[0]));
      cursor = match.index + match[0].length;
    }
    nodes.push(text.slice(cursor));
    return nodes;
  }

  // Highlight the ranges of `before` that protection replaced (exact offsets from the server).
  function struck(before, removed) {
    const nodes = [];
    let cursor = 0;
    for (const [start, end] of removed || []) {
      if (start < cursor || end <= start) continue;
      nodes.push(before.slice(cursor, start), el("del", { text: before.slice(start, end) }));
      cursor = end;
    }
    nodes.push(before.slice(cursor));
    return nodes;
  }

  const fact = (text, warning = false) => el("li", { class: warning ? "is-warning" : null }, icon(warning ? "alert" : "check"), el("span", { text }));
  const categoryLabel = (id) => state.categories.find((entry) => entry.id === id)?.label || id;

  function renderExpiry() {
    if (!state.result || state.result.saved) return;
    const minutes = Math.max(1, Math.ceil((state.result.expires - Date.now()) / 60000));
    $("save-note").textContent = t("left", minutes);
  }

  // One main action at a time: the download first, the next document after it.
  function renderSave() {
    const { saved, name, text } = state.result;
    $("save-label").textContent = saved ? t("saveAgain") : text ? t("downloadText") : t("download");
    $("save").classList.toggle("primary", !saved);
    for (const id of ["result-batch", "result-again"]) $(id).classList.toggle("primary", saved);
    if (saved) $("save-note").textContent = t("saved", name);
    else renderExpiry();
  }

  function openResult(result, view) {
    const summary = result.summary;
    const pdf = view && view.format === "pdf";
    const fromText = Boolean(view && view.pasted);
    const days = view && view.profile ? view.profile.retention_days : 365;
    const target = state.reviewTarget;
    closeSession();
    state.result = { download: result.download, name: result.name, expires: Date.now() + RESULT_MS, saved: false, text: summary.text_only };
    $("result-title").textContent = summary.text_only ? t("resultText") : summary.total ? t("resultDone") : t("resultNone");
    $("result-mark").classList.toggle("is-text", Boolean(summary.text_only));
    $("result-mark").classList.toggle("is-plain", !summary.text_only && !summary.total);
    $("result-tally").replaceChildren(...(summary.total ? [el("strong", { text: num(summary.total) }), " ", t("hiddenDone", summary.total)] : [t("resultNothing")]));
    $("result-lead").textContent = result.name;
    $("result-cats").replaceChildren(...Object.entries(summary.categories || {})
      .map(([category, count]) => el("li", {}, categoryLabel(category), el("b", { text: num(count) }))));
    const facts = [];
    if (summary.kept) facts.push(fact(t("resultKept", summary.kept), true));
    if (!summary.text_only && summary.total) facts.push(fact(t("resultVerified")));
    if (pdf && !summary.text_only && summary.total) facts.push(fact(t("resultPdf")));
    if (summary.metadata_cleared) facts.push(fact(t("resultMeta")));
    if (summary.formulas_recalculated) facts.push(fact(t("resultFormulas")));
    if (summary.total) facts.push(summary.reversible ? fact(t("resultReversible", days)) : fact(t("resultFinal"), true));
    if (summary.text_only) facts.push(fact(t("resultTextOnly"), true));
    if (summary.total) facts.push(fact(t("resultNotComplete"), true));
    const org = state.organization;
    if (org && org.source && org.source !== "built-in") facts.push(fact(t("resultPolicy", org.name, org.version)));
    $("result-list").replaceChildren(...facts);
    $("save").removeAttribute("aria-busy");
    $("copy-result").hidden = !(fromText || (summary.text_only && result.size < 2 * 1024 * 1024));
    $("result-batch").hidden = !target;
    $("result-again").hidden = Boolean(target);
    renderSave();

    const changes = summary.changes || { items: [], total: 0 };
    const rows = changes.items.map((item) => el("div", { class: "compare-row" },
      place(item.place) ? el("div", { class: "compare-where", text: place(item.place) }) : null,
      el("div", {}, ...struck(item.before, item.removed)),
      el("div", {}, ...stamped(item.after, pdf && !summary.text_only))));
    $("compare").replaceChildren(...[
      el("div", { class: "compare-head" }, el("span", { text: t("compareBefore") }), el("span", { text: t("compareAfter") })),
      ...(rows.length ? rows : [el("p", { class: "empty", text: t("compareNone") })]),
      changes.total > changes.items.length ? el("p", { class: "more", text: t("compareMore", changes.items.length, changes.total) }) : null,
    ].filter(Boolean));
    $("compare").scrollTop = 0;
    show("result", false);
    $("save").focus({ preventScroll: true });
  }

  async function fetchDownload(id) {
    let response;
    try {
      response = await fetch(`/api/downloads/${id}`, { headers: { "X-PrivacyGuard-Token": token }, cache: "no-store" });
    } catch {
      connectionLost();
      throw lost();
    }
    if (!response.ok) throw (await response.json().catch(() => ({}))).error || { title: t("expiredTitle"), action: t("expiredAction") };
    return response.blob();
  }

  async function saveDownload(id, name, button, quiet = false) {
    if (button) button.setAttribute("aria-busy", "true");
    try {
      const url = URL.createObjectURL(await fetchDownload(id));
      const link = el("a", { href: url, download: name });
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
      if (!quiet) toast(t("saved", name));
      return true;
    } catch (error) {
      showError(error);
      return false;
    } finally {
      if (button) button.removeAttribute("aria-busy");
    }
  }

  async function copyResult(event) {
    const result = state.result;
    if (!result) return;
    const button = event.currentTarget;
    button.setAttribute("aria-busy", "true");
    try {
      const text = await (await fetchDownload(result.download)).text();
      await navigator.clipboard.writeText(text.replace(/^PrivacyGuard:[^\n]*\n\n/, ""));
      toast(t("copied"));
    } catch (error) {
      showError(error && error.title ? error : { title: t("copyFailedTitle"), action: t("copyFailedAction") });
    } finally { button.removeAttribute("aria-busy"); }
  }

  // Batch -----------------------------------------------------------------------

  let batchTimer = 0;

  async function ensureBatch() {
    if (state.batch) {
      try {
        state.batch = await api("GET", `/api/batch/${state.batch.id}`);
        return state.batch;
      } catch { state.batch = null; }
    }
    const mode = document.querySelector('input[name="batch-mode"]:checked').value;
    state.batch = await api("POST", "/api/batch", { mode, reversible: $("batch-reversible").checked });
    return state.batch;
  }

  async function addToBatch(entries, open) {
    // Office lock files (~$name.docx) are not documents. Every other file is listed: an unsupported or
    // too large one stays in the list and the report with its reason (PG-QA-18).
    const files = entries.filter((entry) => !entry.file.name.startsWith("~$"));
    let skipped = 0;
    if (open) show("batch");
    try {
      await ensureBatch();
      let added = 0;
      for (const { file, path } of files) {
        const headers = { "X-File-Name": encodeURIComponent(file.name), "X-Relative-Path": encodeURIComponent(path) };
        if (!SUPPORTED.test(file.name) || file.size > MAX_FILE) {
          headers["X-Skip-Reason"] = SUPPORTED.test(file.name) ? "size" : "type";
          await api("POST", `/api/batch/${state.batch.id}/skipped`, undefined, headers);
          skipped += 1;
          continue;
        }
        await api("POST", `/api/batch/${state.batch.id}/files`, await file.arrayBuffer(), headers);
        added += 1;
      }
      state.batch = await api("GET", `/api/batch/${state.batch.id}`);
      renderBatch();
      toast([t("batchAdded", added), skipped ? t("batchSkipped", skipped) : ""].filter(Boolean).join(" · "));
    } catch (error) { showError(error); renderBatch(); }
  }

  function renderBatch() {
    const batch = state.batch;
    const list = $("batch-list");
    const running = Boolean(batch && batch.state === "running");
    const items = batch ? batch.items : [];
    $("batch-count").textContent = items.length ? t("batchCount", items.length) : "";
    for (const radio of document.querySelectorAll('input[name="batch-mode"]')) if (batch) radio.checked = radio.value === batch.mode;
    const count = (...statuses) => items.filter((item) => statuses.includes(item.status)).length;
    const queued = count("queued"), retry = count("failed", "cancelled"), outputs = items.filter((item) => item.download).length;
    const inspected = Boolean(batch && batch.mode === "inspect" && count("inspected"));
    // What to do is chosen before a start. With finished files in the list it stays as it was: another
    // mode would discard their results.
    $("batch-setup").hidden = running || !queued;
    $("batch-mode").hidden = outputs > 0 || inspected;
    $("batch-reversible-line").hidden = Boolean(batch && batch.mode === "inspect");
    $("batch-start").hidden = running || !queued;
    $("batch-protect").hidden = running || Boolean(queued) || !inspected;
    $("batch-cancel").hidden = !running;
    $("batch-retry").hidden = running || !retry;
    $("batch-export").hidden = running || !outputs;
    $("batch-export").classList.toggle("primary", !queued);
    $("batch-clear").hidden = !batch;
    $("batch-note").hidden = !items.length;
    $("batch-panel").hidden = !items.length;
    const progress = $("batch-progress");
    progress.hidden = !running;
    if (running) {
      const percent = Math.round(batch.progress * 100);
      $("batch-bar").style.width = `${Math.max(2, percent)}%`;
      progress.querySelector(".meter").setAttribute("aria-valuenow", String(percent));
      const current = items.find((item) => item.id === batch.current);
      $("batch-progress-text").textContent = [t("batchProgress", batch.finished, batch.total), current ? t("batchCurrent", current.name) : ""].filter(Boolean).join(" · ");
    }
    const summary = $("batch-summary");
    const failed = count("failed", "rejected");
    summary.hidden = running || !(outputs + inspected + count("failed"));
    if (!summary.hidden) {
      if (batch.mode === "inspect") {
        const found = items.reduce((sum, item) => sum + ((item.summary && item.summary.findings) || 0), 0);
        const partial = items.filter((item) => item.summary && !item.summary.complete).length;
        summary.textContent = t("batchInspectSummary", count("inspected"), found, partial);
      } else summary.textContent = t("batchSummary", count("done"), count("text"), failed);
    }
    // Status filters.
    const statuses = [...new Set(items.map((item) => item.status))];
    if (state.batchFilter !== "all" && !statuses.includes(state.batchFilter)) state.batchFilter = "all";
    $("batch-filter").replaceChildren(...(statuses.length > 1 ? ["all", ...statuses] : []).map((status) => el("button", {
      type: "button", class: "filter", "aria-pressed": String(state.batchFilter === status),
      onclick: () => { state.batchFilter = status; renderBatch(); } },
    status === "all" ? t("filterAll") : t(`status_${status}`), " ", el("b", { class: "num", text: num(status === "all" ? items.length : count(status)) }))));
    // Selection for removal keeps only files still in the list.
    const present = new Set(items.map((item) => item.id));
    for (const id of [...state.batchSelected]) if (!present.has(id)) state.batchSelected.delete(id);
    $("batch-select").hidden = !items.length;
    if (!items.length) {
      list.replaceChildren(el("div", { class: "records-empty" }, icon("folder"), el("p", { text: t("batchEmpty") }),
        el("button", { type: "button", class: "button primary", text: t("addFiles"), onclick: () => $("batch-file").click() })));
      return;
    }
    const visible = items.filter((item) => state.batchFilter === "all" || item.status === state.batchFilter);
    syncBatchSelection(visible);
    list.replaceChildren(...visible.map((item) => {
      const extension = (item.name.split(".").pop() || "").toLowerCase();
      const s = item.summary || {};
      const details = [];
      if (item.error) details.push(localizedError(item.error).title);
      if (item.duplicate_of) details.push(t("batchDuplicateOf", item.duplicate_of));
      if (s.findings !== undefined) details.push(t("batchFound", s.findings));
      if (s.kept) details.push(t("batchKept", s.kept));
      if (s.complete === false) details.push(t("batchPartial"));
      if (s.fallback) details.push(t("batchFallback"));
      if (item.reviewed) details.push(t("batchReviewed"));
      if (s.categories && Object.keys(s.categories).length) {
        details.push(Object.entries(s.categories).map(([category, count]) => `${categoryLabel(category)} ${num(count)}`).join(", "));
      }
      const canReview = !running && batch.mode === "protect" && ["done", "text", "failed", "cancelled"].includes(item.status);
      const pick = el("input", { type: "checkbox", class: "batch-pick", checked: state.batchSelected.has(item.id),
        "aria-label": t("batchSelectName", item.name) });
      pick.addEventListener("change", () => {
        pick.checked ? state.batchSelected.add(item.id) : state.batchSelected.delete(item.id);
        syncBatchSelection(visible);  // The list stays as it is, so keyboard focus stays on the box.
      });
      return el("div", { class: "record" }, pick,
        el("span", { class: "format", "aria-hidden": "true", "data-format": extension, text: FORMAT[extension] || "" }),
        el("div", {},
          el("div", { class: "record-name", text: item.name }),
          el("div", { class: "record-meta", text: [item.folder, details.join(" · ")].filter(Boolean).join(" — ") })),
        el("span", { class: `status ${{ failed: "bad", rejected: "bad", text: "warn", duplicate: "off", queued: "off", cancelled: "off", running: "busy" }[item.status] || ""}`,
          text: t(`status_${item.status}`) }),
        el("div", { class: "record-actions" },
          canReview ? el("button", { type: "button", class: "button quiet small", "aria-label": t("batchReviewName", item.name),
            onclick: () => reviewBatchItem(item) }, t("batchReview")) : null,
          item.download ? el("button", { type: "button", class: "icon-button quiet", "aria-label": t("batchDownloadName", item.name),
            title: t("batchDownloadName", item.name), onclick: (event) => downloadBatchItem(item, event.currentTarget) }, icon("download")) : null));
    }));
  }

  function syncBatchSelection(visible) {
    const all = $("batch-all");
    const chosen = visible.filter((item) => state.batchSelected.has(item.id)).length;
    all.checked = visible.length > 0 && chosen === visible.length;
    all.indeterminate = chosen > 0 && chosen < visible.length;
    $("batch-selected").textContent = t("batchSelected", state.batchSelected.size);
    $("batch-remove").hidden = !state.batchSelected.size;
  }

  async function pollBatch() {
    clearTimeout(batchTimer);
    if (!state.batch) return;
    try {
      state.batch = await api("GET", `/api/batch/${state.batch.id}`);
    } catch (error) {
      state.batch = null;
      if (state.view === "batch") showError(error);
      renderBatch();
      return;
    }
    if (state.view === "batch") renderBatch();
    if (state.batch.state === "running") batchTimer = setTimeout(pollBatch, 700);
  }

  async function startBatch(retry) {
    const batch = state.batch;
    if (!batch) return;
    const queued = batch.items.filter((item) => item.status === "queued").length;
    if (!retry && batch.mode === "protect" && !(await confirmDialog(t("batchStartTitle", queued), t("batchStartText"), t("batchStart")))) return;
    try {
      state.batch = await api("POST", `/api/batch/${batch.id}/${retry ? "retry" : "start"}`);
      renderBatch();
      pollBatch();
    } catch (error) { showError(error); }
  }

  // After a check of the files the same list is protected: the check keeps no results to lose.
  async function protectInspected() {
    const files = state.batch.items.filter((item) => ["inspected", "failed", "cancelled"].includes(item.status)).length;
    if (!(await confirmDialog(t("batchStartTitle", files), t("batchStartText"), t("batchProtect")))) return;
    try {
      state.batch = await api("POST", `/api/batch/${state.batch.id}/configure`, { mode: "protect", reversible: $("batch-reversible").checked });
      state.batch = await api("POST", `/api/batch/${state.batch.id}/start`);
      renderBatch();
      pollBatch();
    } catch (error) { showError(error); }
  }

  async function reviewBatchItem(item) {
    try {
      const view = await job(api("POST", `/api/batch/${state.batch.id}/items/${item.id}/review`),
        { title: t("checkingFile", item.name), cancellable: true });
      await openReview(view);
    } catch (error) {
      showError(error, "batch");
    }
  }

  async function downloadBatchItem(item, button) {
    try {
      const result = await api("POST", `/api/batch/${state.batch.id}/items/${item.id}/download`);
      await saveDownload(result.download, result.name, button);
    } catch (error) { showError(error); }
  }

  function setupBatch() {
    $("batch-add").addEventListener("click", () => $("batch-file").click());
    $("batch-file").addEventListener("change", (event) => {
      const input = event.currentTarget;
      const files = [...input.files].map((file) => ({ file, path: file.name }));
      input.value = "";
      addToBatch(files, false);
    });
    $("batch-all").addEventListener("change", (event) => {
      const items = state.batch ? state.batch.items : [];
      for (const item of items.filter((entry) => state.batchFilter === "all" || entry.status === state.batchFilter)) {
        event.currentTarget.checked ? state.batchSelected.add(item.id) : state.batchSelected.delete(item.id);
      }
      renderBatch();
    });
    $("batch-remove").addEventListener("click", async () => {
      const ids = [...state.batchSelected];
      if (!state.batch || !ids.length
          || !(await confirmDialog(t("batchRemoveTitle", ids.length), t("batchRemoveText"), t("batchRemoveOk")))) return;
      try {
        state.batch = await api("POST", `/api/batch/${state.batch.id}/remove`, { items: ids });
        state.batchSelected.clear();
        toast(t("batchRemoved", ids.length));
      } catch (error) { showError(error); }
      renderBatch();
      if (state.batch && state.batch.state === "running") pollBatch();
    });
    $("batch-start").addEventListener("click", () => startBatch(false));
    $("batch-protect").addEventListener("click", protectInspected);
    $("batch-retry").addEventListener("click", () => startBatch(true));
    $("batch-cancel").addEventListener("click", async () => {
      try { await api("POST", `/api/batch/${state.batch.id}/cancel`); } catch (error) { showError(error); }
    });
    $("batch-export").addEventListener("click", async (event) => {
      try {
        const result = await api("POST", `/api/batch/${state.batch.id}/export`);
        await saveDownload(result.download, result.name, event.currentTarget);
      } catch (error) { showError(error); }
    });
    $("batch-clear").addEventListener("click", async () => {
      if (!state.batch || !(await confirmDialog(t("batchClearTitle"), t("batchClearText"), t("batchClearOk"), true))) return;
      api("DELETE", `/api/batch/${state.batch.id}`).catch(() => {});
      state.batch = null;
      renderBatch();
    });
    for (const radio of document.querySelectorAll('input[name="batch-mode"]')) radio.addEventListener("change", configureBatch);
    $("batch-reversible").addEventListener("change", configureBatch);
    // More files can be dropped anywhere on the batch view.
    const view = $("view-batch");
    const list = $("batch-list");
    view.addEventListener("dragover", (event) => { event.preventDefault(); list.classList.add("is-over"); });
    view.addEventListener("dragleave", (event) => { if (event.target === view) list.classList.remove("is-over"); });
    view.addEventListener("drop", async (event) => {
      event.preventDefault();
      list.classList.remove("is-over");
      addToBatch(await droppedFiles(event.dataTransfer), false);
    });
    $("result-batch").addEventListener("click", () => {
      state.reviewTarget = null;
      go("batch");
      pollBatch();
    });
  }

  // The mode and the protection choice apply to a list until it starts.
  async function configureBatch() {
    const mode = document.querySelector('input[name="batch-mode"]:checked').value;
    if (!state.batch || state.batch.state === "running") return;
    try {
      state.batch = await api("POST", `/api/batch/${state.batch.id}/configure`, { mode, reversible: $("batch-reversible").checked });
      renderBatch();
    } catch (error) { showError(error); }
  }

  // Explorer intake: files handed over while the window is open ------------------------

  async function checkIntake() {
    let entries;
    try { ({ entries } = await api("GET", "/api/intake")); } catch { return; }
    for (const entry of entries) {
      if (state.view === "review" && state.dirty) return; // Never interrupt an edited review.
      try {
        const opened = await api("POST", `/api/intake/${entry.id}/open`);
        toast([t("intakeOpened"), entry.skipped ? t("batchSkipped", entry.skipped) : ""].filter(Boolean).join(" · "));
        if (opened.kind === "batch") {
          state.batch = opened.batch;
          show("batch");
          if (state.batch.mode === "inspect") startBatch(true).catch(() => {});
        } else if (opened.kind === "single") {
          const view = await job(Promise.resolve(opened), { title: t("checkingFile", entry.name), cancellable: true });
          await openReview(view);
        } else {
          if (!(await confirmDialog(t("restoreConfirmTitle"), t("restoreConfirmFile"), t("restoreOk")))) continue;
          const result = await job(Promise.resolve(opened), { title: t("restoring", entry.name) });
          show("restore");
          showRestored(t("restoreDone", result.summary.restored), `${result.name}. ${t("restoreFileReady")}`, null,
            { icon: "download", label: t("restoreSave"), run: (event) => saveDownload(result.download, result.name, event.currentTarget) });
        }
      } catch (error) { showError(error, "start"); }
    }
  }

  // Restore -------------------------------------------------------------------

  function renderRestoreRights() {
    const org = state.organization;
    const box = $("restore-forbidden");
    const denied = Boolean(org && org.restore && !org.restore.allowed);
    if (denied) renderNotice(box, { title: t("restoreForbiddenTitle"), detail: t("restoreForbiddenDetail") });
    else box.hidden = true;
    $("restore-file-pane").classList.toggle("is-disabled", denied);
  }

  async function loadRecords(selected, showChoice = false) {
    try {
      const { records } = await api("GET", "/api/history");
      const active = records.filter((record) => record.active);
      const options = () => active.map((record) => el("option", { value: record.id,
        text: `${record.name || t("untitled")} · ${date(record.created, true)}` }));
      const select = $("restore-record");
      // Labels made since 1.20 name their document; the record is then found from the labels.
      select.replaceChildren(...(active.length
        ? [el("option", { value: "", text: t("restoreAutoLabels") }), ...options()]
        : [el("option", { value: "", text: t("restoreNoRecords") })]));
      select.disabled = !active.length;
      select.value = selected || "";
      const fileSelect = $("restore-file-record");
      fileSelect.replaceChildren(el("option", { value: "", text: active.length ? t("restoreAutoRecord") : t("restoreNoRecords") }), ...options());
      fileSelect.disabled = !active.length;
      fileSelect.value = selected || "";
      // A record chosen in History, or needed after a miss, stays visible next to the drop zone.
      $("restore-record-box").open = Boolean(selected) || showChoice;
    } catch (error) { showError(error); }
  }

  function clearRestored() {
    $("restore-output").hidden = true;
    for (const id of ["restore-result", "restore-output-title", "restore-output-note"]) $(id).replaceChildren();
    $("restore-result").hidden = true;
    $("restore-action").onclick = null;
  }

  function showRestored(title, note, text, action) {
    $("restore-output").hidden = false;
    $("restore-output-title").textContent = title;
    $("restore-output-note").textContent = note;
    const pre = $("restore-result");
    pre.hidden = text === null;
    pre.textContent = text || "";
    const button = $("restore-action");
    button.replaceChildren(icon(action.icon), action.label);
    button.onclick = action.run;
    $("restore-output").scrollIntoView({ block: "nearest" });
    button.focus({ preventScroll: true });
  }

  async function restoreFile(file, confirmed = false) {
    if (!file) return;
    if (!confirmed && !(await confirmDialog(t("restoreConfirmTitle"), t("restoreConfirmFile"), t("restoreOk")))) return;
    const chosen = $("restore-file-record").value;
    try {
      const data = await file.arrayBuffer();
      const headers = { "X-File-Name": encodeURIComponent(file.name) };
      if (chosen) headers["X-Record"] = chosen;
      if (confirmed) headers["X-Confirm-Record"] = "1";
      const result = await job(api("POST", "/api/restore", data, headers), { title: t("restoring", file.name) });
      state.pendingRecord = chosen || null;
      show("restore");
      textMode($("restore-file-pane"), $("restore-text-form"), false, false);
      const notes = [t("restoreFileReady")];
      if (result.summary.missing) notes.push(t("restoreMissing", result.summary.missing));
      showRestored(t("restoreDone", result.summary.restored), `${result.name}. ${notes.join(" ")}`, null,
        { icon: "download", label: t("restoreSave"), run: (event) => saveDownload(result.download, result.name, event.currentTarget) });
    } catch (error) {
      if (error && error.code === "RESTORE_RECORD_UNVERIFIED" && chosen && !confirmed
          && (await confirmDialog(t("restoreUnboundTitle"), t("restoreUnboundText", recordName("restore-file-record")), t("restoreOk")))) {
        return restoreFile(file, true);
      }
      const missed = Boolean(error && ["RESTORE_NOT_FOUND", "RESTORE_RECORD_MISMATCH"].includes(error.code));
      if (missed) error.actionKey = "restoreNotFoundAction";
      state.pendingRecord = chosen || null;
      state.showRecords = missed;
      showError(error, "restore");
    }
  }

  function recordName(id) {
    const select = $(id);
    return select.selectedIndex >= 0 ? select.options[select.selectedIndex].textContent : "";
  }

  async function restoreText(event, confirmed = false) {
    if (event) event.preventDefault();
    const record = $("restore-record").value;
    const text = $("restore-text").value;
    if (!text.trim()) { showError({ title: t("restoreNeedText") }); $("restore-text").focus(); return; }
    if (!confirmed && !(await confirmDialog(t("restoreConfirmTitle"), t("restoreConfirmText"), t("restoreShow")))) return;
    try {
      const body = { text, confirm: confirmed };
      if (record) body.record = record;
      const result = await api("POST", "/api/restore-text", body);
      hideError();
      showRestored(t("restoreDone", result.count), result.left > 0 ? t("restoreLeft", result.left) : "", result.text, {
        icon: "copy",
        label: t("restoreCopy"),
        run: async () => {
          try {
            await navigator.clipboard.writeText(result.text);
            toast(t("copied"));
          } catch {
            showError({ title: t("copyFailedTitle"), action: t("copyFailedAction") });
          }
        },
      });
    } catch (error) {
      if (error && error.code === "RESTORE_RECORD_UNVERIFIED" && record && !confirmed
          && (await confirmDialog(t("restoreUnboundTitle"), t("restoreUnboundText", recordName("restore-record")), t("restoreShow")))) {
        return restoreText(null, true);
      }
      showError(error);
      if (error && ["RESTORE_RECORD_REQUIRED", "RESTORE_RECORD_MISMATCH", "RESTORE_RECORD_UNVERIFIED"].includes(error.code)) {
        $("restore-record").focus();
      }
    }
  }

  // History -------------------------------------------------------------------

  let historyRecords = [];
  let restoreAllowed = true;
  async function loadHistory() {
    try {
      const data = await api("GET", "/api/history");
      historyRecords = data.records;
      restoreAllowed = data.restore_allowed !== false;
      $("history-tools").hidden = !historyRecords.length;
      $("history-count").textContent = historyRecords.length ? num(historyRecords.length) : "";
      renderHistory();
    } catch (error) { showError(error); }
  }

  function renderHistory() {
    const target = $("history");
    if (!historyRecords.length) {
      target.replaceChildren(el("div", { class: "records-empty" }, icon("history"), el("p", { text: t("historyEmpty") }),
        el("button", { type: "button", class: "button primary", text: t("historyEmptyAction"), onclick: () => go("start") })));
      return;
    }
    const query = $("history-filter").value.trim().toLocaleLowerCase(t("locale"));
    const records = historyRecords.filter((record) => !query || (record.name || "").toLocaleLowerCase(t("locale")).includes(query));
    if (!records.length) { target.replaceChildren(el("div", { class: "records-empty" }, el("p", { text: t("historyNoMatch") }))); return; }
    const org = state.organization;
    const profiles = new Map(((org && org.source !== "built-in" && org.profiles) || []).map((profile) => [profile.id, profile.name]));
    target.replaceChildren(...records.map((record) => {
      const name = record.name || t("untitled");
      const meta = [date(record.created, true), t("historyValues", record.count)];
      if (record.profile && profiles.has(record.profile)) meta.push(t("historyProfile", profiles.get(record.profile)));
      return el("div", { class: "record" },
        el("span", { class: "format", "aria-hidden": "true", "data-format": record.format, text: FORMAT[record.format] || "" }),
        el("div", {},
          el("div", { class: "record-name", text: name }),
          el("div", { class: "record-meta", text: meta.join(" · ") })),
        el("span", { class: `status${record.active ? "" : " off"}`, text: record.active ? t("historyActive", date(record.expires)) : t(`state_${record.state}`) }),
        el("div", { class: "record-actions" },
          record.active && restoreAllowed ? el("button", { type: "button", class: "button small", "aria-label": t("historyRestoreName", name), onclick: async () => {
            state.pendingRecord = record.id;
            await go("restore");
          } }, icon("restore"), t("historyRestore")) : null,
          menuButton(t("moreActions", name), [
            record.active ? { label: t("historyRevoke"), icon: "ban", run: async () => {
              if (!(await confirmDialog(t("historyRevokeTitle"), t("historyRevokeText", name), t("historyRevokeOk"), true))) return;
              try { await api("POST", `/api/history/${record.id}/revoke`); toast(t("historyRevoked")); loadHistory(); } catch (error) { showError(error); }
            } } : null,
            { label: t("historyDelete"), icon: "trash", run: async () => {
              if (!(await confirmDialog(t("historyDeleteTitle"), t("historyDeleteText", name), t("historyDeleteOk"), true))) return;
              try { await api("DELETE", `/api/history/${record.id}`); toast(t("historyDeleted")); loadHistory(); } catch (error) { showError(error); }
            } },
          ].filter(Boolean))));
    }));
  }

  async function clearHistory(event) {
    const button = event.currentTarget;
    const records = [...historyRecords];
    if (!records.length) return;
    if (!(await confirmDialog(t("historyClearTitle"), t("historyClearText", records.length), t("historyClearOk"), true))) return;
    button.setAttribute("aria-busy", "true");
    let removed = 0;
    try {
      for (const record of records) {
        await api("DELETE", `/api/history/${record.id}`);
        removed += 1;
      }
      toast(t("historyCleared", removed));
    } catch (error) {
      showError(error);
    } finally {
      button.removeAttribute("aria-busy");
      await loadHistory();
    }
  }

  // Settings ------------------------------------------------------------------

  function applyTheme(theme) {
    document.documentElement.dataset.theme = theme;
    for (const radio of document.querySelectorAll('input[name="theme"]')) radio.checked = radio.value === theme;
    paintTitleBar();
  }

  // The Edge app window colours its title bar from theme-color: keep it the colour of the top bar.
  function paintTitleBar() {
    const chrome = getComputedStyle(document.documentElement).getPropertyValue("--chrome").trim();
    if (chrome) document.querySelector('meta[name="theme-color"]').setAttribute("content", chrome);
  }

  async function saveSetting(changes) {
    try {
      state.settings = await api("POST", "/api/settings", changes);
      toast(t("settingSaved"));
    } catch (error) { showError(error); }
  }

  async function setLanguage(value) {
    lang = I18N[value] ? value : "ru";
    for (const radio of document.querySelectorAll('input[name="language"]')) radio.checked = radio.value === lang;
    await saveSetting({ language: lang });
    // Categories, organization names and error texts come from the server in the new language.
    await loadCategories();
    await loadOrganization();
    applyI18n();
    renderSettings();
    renderChecks();
    if (!$("error").hidden && state.error) renderNotice($("error"), state.error);
    if (state.batch) renderBatch();
    if (state.status) $("version").textContent = t("version", state.status.version);
  }

  function renderSettings() {
    const org = state.organization;
    const facts = [];
    const add = (term, value) => facts.push(el("div", {}, el("dt", { text: term }), el("dd", { text: value })));
    if (org && org.error) {
      add(t("orgPolicy"), localizedError(org.error).title);
    } else if (org && org.source) {
      add(t("orgPolicy"), org.source === "built-in" ? t("orgSource_builtin")
        : `${t("orgVersion", org.name, org.version)} — ${t(`orgSource_${org.source}`)}`);
      const profile = selectedProfile();
      if (profile && org.source !== "built-in") add(t("orgProfile"), profile.name);
      add(t("orgRestore"), org.restore.mode === "none" ? t("orgRestoreNone") : org.restore.allowed ? t("orgRestoreAllowed") : t("orgRestoreDenied"));
      if (org.dictionary_entries || org.patterns) add(t("orgDictionary"), t("orgDictionaryValue", org.dictionary_entries, org.patterns));
    }
    $("org-facts").replaceChildren(...facts);
    const profile = selectedProfile();
    $("store-keys").textContent = t("storeKeysValue", profile ? profile.retention_days : 365);
    $("store-log").textContent = t("storeLogValue", org && org.audit_days ? org.audit_days : 180);
    if (state.status) $("about-sandbox").textContent = t(`sandbox_${state.status.sandbox}`) || t("sandbox_none");
    for (const radio of document.querySelectorAll('input[name="language"]')) radio.checked = radio.value === lang;
  }

  async function selfcheck(event) {
    const button = event.currentTarget;
    const list = $("checks");
    button.setAttribute("aria-busy", "true");
    list.replaceChildren(el("li", { class: "pending", text: t("selfcheckRunning") }));
    try {
      const { job: id } = await api("POST", "/api/selfcheck");
      let status;
      do {
        await sleep(400);
        status = await api("GET", `/api/jobs/${id}`);
      } while (status.state === "running");
      if (status.state === "failed") throw status.error;
      state.checks = status.result.languages || { [lang]: status.result.checks };
      renderChecks();
    } catch (error) { state.checks = null; list.replaceChildren(); showError(error); }
    finally { button.removeAttribute("aria-busy"); }
  }

  // Results of the last self-check in the current window language (PG-QA-14).
  function renderChecks() {
    if (!state.checks) return;
    const checks = state.checks[lang] || state.checks.ru || [];
    $("checks").replaceChildren(...checks.map((check) => el("li", { class: check.ok ? "" : "bad" },
      icon(check.ok ? "check" : "alert"),
      el("span", {}, check.ok ? null : el("strong", { text: `${t("selfcheckBad")}: ` }), check.name),
      el("span", { class: "hint", text: check.ok ? check.detail : check.fix }))));
  }

  function renderFaq() {
    const faq = $("faq");
    if (!faq) return;
    faq.replaceChildren(...t("faq").map(([question, answer], index) =>
      el("details", { open: index === 0 }, el("summary", { text: question }), el("p", { text: answer }))));
  }

  // Administration ------------------------------------------------------------------

  const MODES = ["mandatory", "protect", "optional"];

  async function openAdmin() {
    try {
      state.admin = await api("GET", "/api/admin");
    } catch (error) { showError(error); return; }
    const draft = state.admin.draft;
    state.adminProfile = draft.profiles.some((profile) => profile.id === state.adminProfile) ? state.adminProfile : draft.profiles[0].id;
    renderAdmin();
    selectAdminTab(state.adminTab, false);
  }

  function renderAdmin() {
    const admin = state.admin;
    const org = admin.organization;
    const draft = admin.draft;
    $("admin-state").textContent = org.managed ? t("adminState_managed") : org.source === "local" ? t("adminState_local") : t("adminState_builtin");
    const notice = $("admin-notice");
    if (org.error) renderNotice(notice, org.error);
    else if (!admin.can_apply_local) renderNotice(notice, { title: t("adminState_managed"), detail: t("adminManagedNotice") });
    else notice.hidden = true;
    $("deed-apply").hidden = !admin.can_apply_local;
    $("deed-remove").hidden = !(admin.can_apply_local && org.source === "local");
    $("deed-install").hidden = !admin.machine;
    // Policy fields
    $("pol-name").value = draft.name;
    $("pol-id").value = draft.policy_id;
    $("pol-version").value = draft.version;
    $("pol-default").replaceChildren(...draft.profiles.map((profile) => el("option", { value: profile.id, text: profileName(profile) })));
    $("pol-default").value = draft.default_profile || draft.profiles[0].id;
    $("pol-choice").checked = draft.allow_profile_choice !== false;
    const restore = draft.restore || { mode: "all" };
    $("pol-restore").value = restore.mode;
    $("pol-group").value = restore.group_name || restore.group_sid || "";
    $("pol-group-sid").dataset.sid = restore.group_sid || "";
    $("pol-group-sid").textContent = restore.group_sid ? t("groupFound", restore.group_sid) : "";
    $("pol-group-field").hidden = restore.mode !== "group";
    $("pol-audit").value = (draft.retention && draft.retention.audit_days) || 180;
    renderProfileEditor();
    renderTerms();
    renderPatterns();
    const categories = state.categories.filter((entry) => entry.selectable);
    for (const id of ["term-category", "pattern-category"]) {
      const select = $(id);
      const value = select.value;
      select.replaceChildren(...categories.map((entry) => el("option", { value: entry.id, text: entry.label })));
      select.value = value || (id === "term-category" ? "CORPORATE_PROJECT" : "CORPORATE_ID");
    }
  }

  const profileName = (profile) => profile.names[lang] || profile.names.ru || profile.id;

  function readPolicyForm() {
    const draft = state.admin.draft;
    draft.name = $("pol-name").value.trim();
    draft.policy_id = $("pol-id").value.trim();
    draft.version = Number($("pol-version").value) || 1;
    draft.default_profile = $("pol-default").value;
    draft.allow_profile_choice = $("pol-choice").checked;
    const mode = $("pol-restore").value;
    draft.restore = { mode };
    if (mode === "group") {
      draft.restore.group_sid = $("pol-group-sid").dataset.sid || "";
      draft.restore.group_name = $("pol-group").value.trim();
    }
    draft.retention = { audit_days: Number($("pol-audit").value) || 180 };
    readProfileForm();
  }

  function currentProfile() {
    return state.admin.draft.profiles.find((profile) => profile.id === state.adminProfile);
  }

  function renderProfileEditor() {
    const draft = state.admin.draft;
    $("prof-select").replaceChildren(...draft.profiles.map((profile) => el("option", { value: profile.id, text: profileName(profile) })));
    $("prof-select").value = state.adminProfile;
    const profile = currentProfile();
    $("prof-name-ru").value = profile.names.ru || "";
    $("prof-name-kk").value = profile.names.kk || "";
    $("prof-name-en").value = profile.names.en || "";
    $("prof-reversible").checked = profile.reversible !== false;
    $("prof-days").value = profile.retention_days || 365;
    const body = $("prof-table").querySelector("tbody");
    body.replaceChildren(...state.categories.filter((entry) => entry.selectable).map((entry) => {
      const mode = entry.locked ? "mandatory" : (profile.categories[entry.id] || "protect");
      const select = el("select", { "aria-label": `${entry.label}: ${t("colMode")}`, disabled: entry.locked, "data-category": entry.id },
        ...MODES.map((value) => el("option", { value, text: t(`mode${value[0].toUpperCase()}${value.slice(1)}`) })));
      select.value = mode;
      return el("tr", {}, el("th", { scope: "row" }, entry.label, entry.locked ? el("span", { class: "lock", title: t("alwaysHiddenTitle") }, icon("lock")) : null),
        el("td", {}, select));
    }));
  }

  function readProfileForm() {
    const profile = currentProfile();
    if (!profile) return;
    profile.names = { ru: $("prof-name-ru").value.trim() || profile.id };
    if ($("prof-name-kk").value.trim()) profile.names.kk = $("prof-name-kk").value.trim();
    if ($("prof-name-en").value.trim()) profile.names.en = $("prof-name-en").value.trim();
    profile.reversible = $("prof-reversible").checked;
    profile.retention_days = Math.min(365, Math.max(1, Number($("prof-days").value) || 365));
    for (const select of $("prof-table").querySelectorAll("select")) profile.categories[select.dataset.category] = select.value;
  }

  function renderTerms() {
    const dictionary = state.admin.draft.dictionary;
    const query = $("term-filter").value.trim().toLocaleLowerCase(t("locale"));
    const terms = dictionary.terms.map((term, index) => ({ ...term, index }))
      .filter((term) => !query || term.term.toLocaleLowerCase(t("locale")).includes(query));
    document.querySelector(".dictionary-head").hidden = !dictionary.terms.length;
    $("term-count").textContent = t("termCount", dictionary.terms.length + dictionary.sealed.length);
    const body = $("term-table").querySelector("tbody");
    if (!terms.length) {
      body.replaceChildren(el("tr", {}, el("td", { colspan: "4", class: "empty", text: query ? t("nothingMatches") : t("termsNone") })));
    } else {
      body.replaceChildren(...terms.slice(0, 500).map((term) => el("tr", {},
        el("td", { text: term.term }), el("td", { text: categoryLabel(term.category) }),
        el("td", { text: term.forms ? "✓" : "" }),
        el("td", {}, el("button", { type: "button", class: "icon-button quiet danger-text", "aria-label": t("termRemove", term.term), title: t("termRemove", term.term),
          onclick: () => { dictionary.terms.splice(term.index, 1); renderTerms(); saveDraft(); } }, icon("trash"))))));
      if (terms.length > 500) body.append(el("tr", {}, el("td", { colspan: "4", class: "hint", text: t("termsHidden") })));
    }
    const sealed = $("sealed-note");
    sealed.hidden = !dictionary.sealed.length;
    if (dictionary.sealed.length) sealed.textContent = t("sealedNote", dictionary.sealed.length);
  }

  function renderPatterns() {
    const patterns = state.admin.draft.patterns || [];
    const body = $("pattern-table").querySelector("tbody");
    body.replaceChildren(...(patterns.length ? patterns.map((pattern, index) => el("tr", {},
      el("td", { text: pattern.name || pattern.id }), el("td", {}, el("code", { text: pattern.regex })),
      el("td", { text: categoryLabel(pattern.category) }),
      el("td", {}, el("button", { type: "button", class: "icon-button quiet danger-text", "aria-label": t("patternRemove", pattern.name || pattern.id),
        title: t("patternRemove", pattern.name || pattern.id), onclick: () => { patterns.splice(index, 1); renderPatterns(); saveDraft(); } }, icon("trash")))))
      : [el("tr", {}, el("td", { colspan: "4", class: "empty", text: t("patternsNone") }))]));
  }

  async function saveDraft(quiet = true) {
    readPolicyForm();
    // A field the browser already knows is wrong is named before anything is sent.
    const invalid = ["pol-name", "pol-id", "pol-version", "pol-audit"].map($).find((input) => !input.checkValidity());
    if (invalid) {
      selectAdminTab("policy", false);
      const label = document.querySelector(`label[for="${invalid.id}"]`)?.textContent || "";
      showError({ title: t("draftFieldTitle", label), detail: invalid.id === "pol-id" ? t("polIdRule") : t("draftFieldDetail") });
      invalid.focus();
      return false;
    }
    try {
      const data = await api("POST", "/api/admin/draft", state.admin.draft);
      state.admin.draft = data.draft;
      // A saved draft is valid: an earlier error about it no longer applies (PG-QA-19).
      hideError();
      if (!quiet) toast(t("draftSaved"));
      return true;
    } catch (error) {
      showError(error);
      return false;
    }
  }

  function selectAdminTab(name, focus = true) {
    state.adminTab = name;
    for (const tab of document.querySelectorAll(".admin-tabs [role=tab]")) {
      const selected = tab.dataset.tab === name;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      if (selected && focus) tab.focus();
    }
    for (const panel of document.querySelectorAll(".admin-panel")) panel.hidden = panel.id !== `panel-${name}`;
    $("pol-save").hidden = name === "test" || name === "audit";
    if (name === "audit") loadAudit(true);
  }

  async function exportAdmin(kind, button) {
    if (!(await saveDraft())) return;
    try {
      const result = await api("POST", "/api/admin/export", { kind });
      await saveDownload(result.download, result.name, button);
    } catch (error) { showError(error); }
  }

  async function adminReload(message) {
    await loadOrganization();
    await openAdmin();
    hideError();
    if (message) toast(message);
  }

  function setupAdmin() {
    $("open-admin").addEventListener("click", () => go("admin"));
    const tabs = [...document.querySelectorAll(".admin-tabs [role=tab]")];
    for (const tab of tabs) {
      tab.addEventListener("click", () => { readPolicyForm(); selectAdminTab(tab.dataset.tab); });
      tab.addEventListener("keydown", (event) => {
        const index = tabs.indexOf(tab);
        const next = event.key === "ArrowRight" ? index + 1 : event.key === "ArrowLeft" ? index - 1 : event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 : null;
        if (next === null) return;
        event.preventDefault();
        const target = tabs[(next + tabs.length) % tabs.length];
        readPolicyForm();
        selectAdminTab(target.dataset.tab);
      });
    }
    $("pol-restore").addEventListener("change", (event) => { $("pol-group-field").hidden = event.target.value !== "group"; });
    // Another name is another group: it has to be found again.
    $("pol-group").addEventListener("input", () => { $("pol-group-sid").dataset.sid = ""; $("pol-group-sid").textContent = ""; });
    $("pol-group-check").addEventListener("click", async () => {
      const name = $("pol-group").value.trim();
      if (!name) { $("pol-group-sid").textContent = t("groupNeeded"); return; }
      try {
        const { sid } = await api("POST", "/api/admin/group", { name });
        $("pol-group-sid").dataset.sid = sid;
        $("pol-group-sid").textContent = t("groupFound", sid);
        state.admin.draft.restore = { mode: "group", group_sid: sid, group_name: name };
      } catch (error) { showError(error); }
    });
    $("pol-save").addEventListener("click", () => saveDraft(false));
    $("pol-apply").addEventListener("click", async () => {
      if (!(await saveDraft())) return;
      if (!(await confirmDialog(t("applyTitle"), t("applyText", state.admin.draft.version), t("applyOk")))) return;
      try { await api("POST", "/api/admin/apply"); await adminReload(t("applied")); } catch (error) { showError(error); }
    });
    $("pol-install").addEventListener("click", async () => {
      if (!(await saveDraft())) return;
      if (!(await confirmDialog(t("installTitle"), t("installText"), t("installOk")))) return;
      try {
        await job(api("POST", "/api/admin/install"), { title: t("installMachine") });
        show("admin");
        await adminReload(t("installed"));
      } catch (error) { showError(error, "admin"); }
    });
    $("pol-export").addEventListener("click", (event) => exportAdmin("deploy", event.currentTarget));
    $("pol-export-source").addEventListener("click", (event) => exportAdmin("source", event.currentTarget));
    $("pol-import").addEventListener("change", async (event) => {
      const file = event.currentTarget.files[0];
      event.currentTarget.value = "";
      if (!file) return;
      try {
        const data = await api("POST", "/api/admin/import", await file.arrayBuffer());
        state.admin.draft = data.draft;
        state.adminProfile = data.draft.profiles[0].id;
        renderAdmin();
        toast(t("draftSaved"));
      } catch (error) { showError(error); }
    });
    $("pol-remove-local").addEventListener("click", async () => {
      if (!(await confirmDialog(t("removeLocalTitle"), t("removeLocalText"), t("removeLocalOk"), true))) return;
      try { await api("POST", "/api/admin/remove-local"); await adminReload(t("removedLocal")); } catch (error) { showError(error); }
    });
    $("pol-reset").addEventListener("click", async () => {
      if (!(await confirmDialog(t("resetTitle"), t("resetText"), t("resetOk"), true))) return;
      try {
        const data = await api("POST", "/api/admin/reset");
        state.admin.draft = data.draft;
        state.adminProfile = data.draft.profiles[0].id;
        renderAdmin();
      } catch (error) { showError(error); }
    });
    // Profiles
    $("prof-select").addEventListener("change", (event) => { readProfileForm(); state.adminProfile = event.target.value; renderProfileEditor(); });
    $("prof-add").addEventListener("click", () => {
      readProfileForm();
      const draft = state.admin.draft;
      let index = draft.profiles.length + 1;
      while (draft.profiles.some((profile) => profile.id === `profile_${index}`)) index += 1;
      const base = currentProfile();
      const profile = { id: `profile_${index}`, names: { ru: `${t("profileNew")} ${index}` }, categories: { ...base.categories },
        reversible: true, retention_days: 365 };
      draft.profiles.push(profile);
      state.adminProfile = profile.id;
      renderAdmin();
      $("prof-name-ru").focus();
    });
    $("prof-remove").addEventListener("click", () => {
      const draft = state.admin.draft;
      if (draft.profiles.length < 2) { showError({ title: t("profileRemoveLast") }); return; }
      draft.profiles = draft.profiles.filter((profile) => profile.id !== state.adminProfile);
      if (!draft.profiles.some((profile) => profile.id === draft.default_profile)) draft.default_profile = draft.profiles[0].id;
      state.adminProfile = draft.profiles[0].id;
      renderAdmin();
    });
    // Dictionary
    $("term-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const term = $("term-text").value.trim();
      if (!term) { showError({ title: t("termEmpty") }); $("term-text").focus(); return; }
      const category = $("term-category").value;
      const terms = state.admin.draft.dictionary.terms;
      if (terms.some((item) => item.term.toLocaleLowerCase() === term.toLocaleLowerCase() && item.category === category)) {
        showError({ title: t("termDuplicate") });
        return;
      }
      terms.push({ term, category, forms: $("term-forms").checked });
      if (await saveDraft()) {
        $("term-text").value = "";
        hideError();
        renderTerms();
        $("term-text").focus();
      } else terms.pop();
    });
    $("term-filter").addEventListener("input", renderTerms);
    $("bulk-file").addEventListener("change", async (event) => {
      const file = event.currentTarget.files[0];
      event.currentTarget.value = "";
      if (file) $("bulk-text").value = await file.text();
    });
    $("bulk-add").addEventListener("click", async () => {
      const text = $("bulk-text").value;
      if (!text.trim()) return;
      if (!(await saveDraft())) return;
      try {
        const data = await api("POST", "/api/admin/terms", { text, category: $("term-category").value, forms: $("term-forms").checked });
        state.admin.draft = data.draft;
        $("bulk-text").value = "";
        renderTerms();
        toast(t("termsAdded", data.added, data.skipped, data.invalid));
      } catch (error) { showError(error); }
    });
    // Patterns
    $("pattern-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const name = $("pattern-name").value.trim(), regex = $("pattern-regex").value;
      if (!name || !regex) { showError({ title: t("patternNeeded") }); return; }
      const patterns = state.admin.draft.patterns = state.admin.draft.patterns || [];
      let index = patterns.length + 1;
      while (patterns.some((pattern) => pattern.id === `p${index}`)) index += 1;
      patterns.push({ id: `p${index}`, name, category: $("pattern-category").value, regex });
      if (await saveDraft()) {
        $("pattern-name").value = "";
        $("pattern-regex").value = "";
        hideError();
        renderPatterns();
      } else patterns.pop();
    });
    // Test
    $("test-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const text = $("test-text").value;
      if (!text.trim()) { showError({ title: t("testNeedText") }); return; }
      if (!(await saveDraft())) return;
      try {
        const { findings } = await api("POST", "/api/admin/test", { text });
        const result = $("test-result");
        if (!findings.length) { result.replaceChildren(el("p", { class: "empty", text: t("testNothing") })); return; }
        const marked = el("p", { class: "paper test-paper" });
        let cursor = 0;
        for (const finding of findings) {
          if (finding.start < cursor) continue;
          marked.append(text.slice(cursor, finding.start), el("mark", { class: finding.source === "builtin" ? "" : "is-manual",
            title: `${finding.label} · ${t(`testSource_${finding.source}`)}`, text: text.slice(finding.start, finding.end) }));
          cursor = finding.end;
        }
        marked.append(text.slice(cursor));
        result.replaceChildren(marked, el("ul", { class: "facts" }, ...findings.map((finding) =>
          fact(`${finding.value} — ${finding.label} (${t(`testSource_${finding.source}`)})`, finding.source === "builtin"))));
      } catch (error) { showError(error); }
    });
    // Audit
    $("audit-event").replaceChildren(...["all", "analyze", "protect", "restore", "delete", "revoke", "expire", "policy"]
      .map((value) => el("option", { value: value === "all" ? "" : value, "data-i18n": `event_${value}`, text: t(`event_${value}`) })));
    $("audit-outcome").replaceChildren(...["all", "ok", "failed", "denied"]
      .map((value) => el("option", { value: value === "all" ? "" : value, "data-i18n": `outcome_${value}`, text: t(`outcome_${value}`) })));
    $("audit-form").addEventListener("submit", (event) => { event.preventDefault(); loadAudit(true); });
    $("audit-more").addEventListener("click", () => loadAudit(false));
    $("audit-export").addEventListener("click", async (event) => {
      try {
        const filters = auditFilters();
        const result = await api("POST", "/api/audit/export", filters);
        await saveDownload(result.download, result.name, event.currentTarget);
      } catch (error) { showError(error); }
    });
  }

  function auditFilters() {
    const day = (id, end) => {
      const value = $(id).value;
      if (!value) return null;
      const time = new Date(`${value}T00:00:00`).getTime() / 1000 + (end ? 86400 : 0);
      return String(Math.floor(time));
    };
    return { from: day("audit-from", false), to: day("audit-to", true), event: $("audit-event").value || null, outcome: $("audit-outcome").value || null };
  }

  const query = (filters, extra = {}) => {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries({ ...filters, ...extra })) if (value !== null && value !== undefined && value !== "") params.set(key, value);
    const text = params.toString();
    return text ? `?${text}` : "";
  };

  async function loadAudit(reset) {
    const filters = auditFilters();
    if (reset) state.audit = { offset: 0, entries: [] };
    try {
      const page = await api("GET", `/api/audit${query(filters, { offset: state.audit.offset })}`);
      state.audit.entries.push(...page.entries);
      state.audit.offset += page.entries.length;
      $("audit-more").hidden = state.audit.offset >= page.total;
      renderAuditRows();
      if (reset) {
        const report = await api("GET", `/api/audit/report${query({ from: filters.from, to: filters.to })}`);
        renderReport(report);
        const integrity = await api("GET", "/api/audit/verify");
        const parts = [integrity.ok ? t("auditIntegrityOk", integrity.entries) : t("auditIntegrityBad")];
        if (integrity.write_failures) parts.push(t("auditWriteFailures", integrity.write_failures));
        $("audit-integrity").textContent = parts.join(" ");
        $("audit-integrity").classList.toggle("is-bad", !integrity.ok);
      }
    } catch (error) { showError(error); }
  }

  function renderAuditRows() {
    const body = $("audit-table").querySelector("tbody");
    if (!state.audit.entries.length) {
      body.replaceChildren(el("tr", {}, el("td", { colspan: "5", class: "empty", text: t("auditEmpty") })));
      return;
    }
    body.replaceChildren(...state.audit.entries.map((entry) => {
      const details = [];
      if (entry.format) details.push(FORMAT[entry.format] || entry.format);
      if (entry.mode) details.push(t(`mode_${entry.mode}`));
      if (entry.coverage === "partial") details.push(t("coverage_partial"));
      if (entry.verified) details.push(t("verified_yes"));
      if (entry.findings) details.push(t("detailsFound", entry.findings));
      if (entry.kept) details.push(t("detailsKept", entry.kept));
      if (entry.code) details.push(entry.code);
      const policy = entry.policy_id ? `${entry.policy_id} v${entry.policy_version}${entry.profile ? ` · ${entry.profile}` : ""}` : "";
      return el("tr", { class: entry.outcome === "ok" ? "" : "is-bad" },
        el("td", { class: "num", text: date(entry.ts, true) }), el("td", { text: t(`event_${entry.event}`) }),
        el("td", { text: t(`outcome_${entry.outcome}`) }), el("td", { text: details.join(" · ") }), el("td", { class: "hint", text: policy }));
    }));
  }

  function renderReport(report) {
    const operations = report.operations || {};
    const sum = (event, outcome) => (operations[event] || {})[outcome] || 0;
    const failures = Object.values(operations).reduce((total, outcomes) => total + (outcomes.failed || 0) + (outcomes.denied || 0), 0);
    const figure = (label, value) => el("div", { class: "report-figure" }, el("span", { class: "hint", text: label }), el("strong", { class: "num", text: num(value) }));
    const list = (title, entries, label) => entries.length ? el("div", { class: "report-list" }, el("h3", { text: title }),
      el("ul", {}, ...entries.sort((a, b) => b[1] - a[1]).slice(0, 12).map(([key, value]) => el("li", {}, el("span", { text: label(key) }), el("b", { class: "num", text: num(value) }))))) : null;
    $("audit-report").replaceChildren(...[
      figure(t("reportDocuments"), sum("protect", "ok")), figure(t("reportVerified"), report.verified || 0),
      figure(t("reportPartial"), report.partial || 0), figure(t("reportRestores"), sum("restore", "ok")), figure(t("reportFailures"), failures),
      el("div", { class: "report-break" }),
      list(t("reportCategories"), Object.entries(report.categories || {}), categoryLabel),
      list(t("reportFailureCodes"), Object.entries(report.failures || {}), (code) => code),
    ].filter(Boolean));
  }

  // Wiring --------------------------------------------------------------------

  function closeSessionById(session) {
    fetch(`/api/sessions/${session}/close`, { method: "POST", keepalive: true, headers: { "X-PrivacyGuard-Token": token } }).catch(() => {});
  }

  function closeSession() {
    if (!state.session) return;
    const session = state.session.session;
    state.session = null;
    state.dirty = false;
    state.marks = [];
    state.marksById = new Map();
    state.items = new Map();
    state.groupBoxes = new Map();
    state.markIndex = -1;
    state.nextPage = null;
    state.kept.clear();
    state.filter = "";
    if (moreObserver) { moreObserver.disconnect(); moreObserver = null; }
    for (const id of ["sheet", "groups", "review-title", "review-warning", "explain"]) $(id).replaceChildren();
    for (const id of ["filter", "manual-text"]) $(id).value = "";
    $("manual").open = false;
    delete $("pick").dataset.text;
    delete $("sheet").dataset.lastWhere;
    window.getSelection()?.removeAllRanges();
    closeSessionById(session);
  }

  function startPing() {
    // Review choices stay in the window, so the ping tells the program that the person is still
    // working on the open document. Without keyboard or mouse activity it expires after 30 minutes.
    let active = false;
    for (const type of ["pointerdown", "keydown", "wheel", "input"]) {
      document.addEventListener(type, () => {
        active = true;
        if (state.view === "review") state.reviewActivity = Date.now();
      }, { capture: true, passive: true });
    }
    const tick = async () => {
      if (state.session && state.view === "review" && Date.now() - state.reviewActivity >= REVIEW_IDLE_MS) {
        if ($("confirm").open) $("confirm").close("cancel");
        showError({ title: t("reviewExpiredTitle"), detail: t("reviewExpiredDetail"), action: t("reviewExpiredAction") }, "start");
      }
      if (state.result && Date.now() >= state.result.expires) {
        showError({ title: t("expiredTitle"), action: t("expiredAction") }, "start");
      }
      renderExpiry();
      const session = state.session && state.view === "review" && active ? state.session.session : null;
      active = false;
      try {
        const answer = await api("POST", "/api/ping", session ? { session } : undefined);
        if (answer.session === "expired" && state.session && state.session.session === session) {
          if ($("confirm").open) $("confirm").close("cancel");
          showError(answer.error, "start");
        }
        if (answer.intake && !activeJob && !$("confirm").open) await checkIntake();
      } catch { /* A lost connection is announced by `api`. */ }
    };
    setInterval(tick, 15000);
    // Files from Explorer should open at once, not after the next quarter minute.
    setInterval(async () => {
      if (activeJob || $("confirm").open) return;
      try {
        const answer = await api("POST", "/api/ping");
        if (answer.intake) await checkIntake();
      } catch { /* Announced by `api`. */ }
    }, 2000);
  }

  async function loadCategories() {
    state.categories = await api("GET", "/api/categories");
    const tags = state.categories.map((item) => item.tag.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).sort((a, b) => b.length - a.length);
    LABEL = new RegExp(`\\[(?:${tags.join("|")})-[1-9][0-9]{0,5}(?:\\.[1-9][0-9]{0,2})?(?:#[0-9a-f]{4}(?:[0-9a-f]{12})?)?\\]`, "g");
    const options = () => state.categories.filter((item) => item.selectable || item.id === "SENSITIVE_OTHER")
      .map((item) => el("option", { value: item.id, text: item.label }));
    for (const id of ["manual-category", "pick-category"]) {
      const value = $(id).value;
      $(id).replaceChildren(...options());
      $(id).value = value || "SENSITIVE_OTHER";
    }
  }

  async function boot() {
    for (const control of document.querySelectorAll("[data-go]")) {
      control.addEventListener("click", (event) => { event.preventDefault(); go(control.dataset.go); });
    }
    applyI18n();
    document.body.append(menu);
    show("start", false);
    applyTheme(document.documentElement.dataset.theme || "system");
    setupIntake();
    setupReview();
    setupBatch();
    setupAdmin();
    $("result-again").addEventListener("click", () => go("start"));
    $("save").addEventListener("click", async (event) => {
      const result = state.result;
      if (!result) return;
      if (await saveDownload(result.download, result.name, event.currentTarget, true) && state.result === result) {
        result.saved = true;
        renderSave();
      }
    });
    $("copy-result").addEventListener("click", copyResult);
    $("history-filter").addEventListener("input", renderHistory);
    $("history-clear").addEventListener("click", clearHistory);
    for (const radio of document.querySelectorAll('input[name="theme"]')) {
      radio.addEventListener("change", (event) => { applyTheme(event.target.value); saveSetting({ theme: event.target.value }); });
    }
    for (const radio of document.querySelectorAll('input[name="language"]')) radio.addEventListener("change", (event) => setLanguage(event.target.value));
    $("selfcheck").addEventListener("click", selfcheck);
    startPing();
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", paintTitleBar);
    window.addEventListener("pagehide", closeSession);
    // Reloading would drop the launch token and the open review: keep the window on its page.
    document.addEventListener("keydown", (event) => {
      if (event.key === "F5" || ((event.ctrlKey || event.metaKey) && (event.key === "r" || event.key === "R" || event.key === "к" || event.key === "К"))) event.preventDefault();
    });
    window.addEventListener("beforeunload", (event) => {
      if ((state.view === "review" && state.dirty) || activeJob || (state.batch && state.batch.state === "running")) event.preventDefault();
    });
    try {
      const status = await api("GET", "/api/status");
      state.status = status;
      $("version").textContent = t("version", status.version);
      if (!status.ready && status.error) renderNotice($("startup"), status.error);
      state.settings = await api("GET", "/api/settings");
      applyTheme(state.settings.theme);
      if (state.settings.language && state.settings.language !== lang && I18N[state.settings.language]) {
        lang = state.settings.language;
        applyI18n();
        $("version").textContent = t("version", status.version);
      }
      await loadCategories();
      await loadOrganization();
      renderSettings();
      await checkIntake();
    } catch (error) {
      if (!error.lost) renderNotice($("startup"), error);
    }
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
