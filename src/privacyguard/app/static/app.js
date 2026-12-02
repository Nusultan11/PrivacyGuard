"use strict";

// PrivacyGuard window. Talks only to the local loopback server; keeps no data after the window closes.
(() => {
  // Text ----------------------------------------------------------------------
  // Dynamic interface strings live here so the window can be localised in one place.
  const T = {
    lostTitle: "PrivacyGuard закрыт",
    lostDetail: "Связь с программой потеряна.",
    lostAction: "Запустите PrivacyGuard снова с рабочего стола.",
    failTitle: "Не удалось выполнить действие",
    failAction: "Попробуйте ещё раз.",
    tooBigTitle: "Документ слишком большой",
    tooBigDetail: "Предел — 16 МБ.",
    tooBigAction: "Разделите документ на несколько частей.",
    checkingFile: (name) => `Проверяем «${name}»`,
    checkingText: "Проверяем текст",
    protecting: (name) => `Защищаем «${name}»`,
    restoring: (name) => `Восстанавливаем «${name}»`,
    preparing: "Подготовка",
    chars: (n) => `${n.toLocaleString("ru-RU")} ${plural(n, "символ", "символа", "символов")}`,
    fragments: (n) => plural(n, "фрагмент", "фрагмента", "фрагментов"),
    willHide: (hidden, total) => total
      ? `из ${total} ${plural(total, "найденного", "найденных", "найденных")} будет скрыто`
      : "ничего не найдено",
    summaryFound: (hidden, total) => `Будет скрыто ${hidden} ${T.fragments(hidden)} из ${total}.`,
    summaryNone: "Автоматический поиск ничего не нашёл. Просмотрите документ и отметьте вручную то, что нужно скрыть.",
    nothingMarked: "Пока ничего не отмечено.",
    nothingMatches: "Ничего не нашлось по этому запросу.",
    reason: { high: "точно", medium: "вероятно", low: "возможно", column: "по столбцу", manual: "вручную" },
    alwaysHidden: "скрывается всегда",
    remove: "Убрать",
    hideAll: (label) => `Скрыть все: ${label}`,
    hideOne: (value) => `Скрыть: ${value}`,
    collapse: (label) => `Свернуть или развернуть: ${label}`,
    markHint: "Щёлкните, чтобы оставить открытым",
    markHintKept: "Щёлкните, чтобы снова скрыть",
    markHintLocked: "Эти данные скрываются всегда",
    markPos: (i, n) => n ? `${i} из ${n}` : "нет отметок",
    loading: "Загружаем документ…",
    showMore: "Показать дальше",
    noText: "В документе нет текста, который можно проверить.",
    incompleteTitle: "Документ проверен не полностью",
    incompleteDetail: "Эти части PrivacyGuard не умеет надёжно читать, поэтому не выдаст документ в исходном формате:",
    incompleteAction: "Можно сохранить проверенный текст без форматирования. Нечитаемые части в него не войдут.",
    notesTitle: "Обратите внимание",
    notes: {
      ENCODING_CP1251: "Текст прочитан в кодировке Windows-1251.",
      DELIMITER_GUESSED: "Разделитель столбцов определён по первой строке. Проверьте, что столбцы показаны правильно.",
    },
    modePdf: "В PDF скрытые данные удаляются из файла, поэтому вернуть их нельзя.",
    modePartial: "Для документа, проверенного не полностью, доступно только удаление без возврата.",
    protect: "Защитить документ",
    protectText: "Сохранить проверенный текст",
    confirmKeptTitle: "Оставить данные открытыми?",
    confirmKept: (n) => `${n} ${T.fragments(n)} ${plural(n, "останется", "останутся", "останутся")} в документе как есть. Убедитесь, что эти данные можно передавать.`,
    confirmKeptOk: "Да, оставить",
    confirmFinalTitle: "Удалить данные без возврата?",
    confirmFinal: "Найденные данные будут заменены метками, и вернуть исходные значения будет нельзя. Сами метки сохраняют тип данных и контекст документа.",
    confirmFinalOk: "Удалить без возврата",
    confirmPartialTitle: "Сохранить только проверенный текст?",
    confirmPartial: "Форматирование, картинки и непроверенные части в файл не войдут. Исходный документ не изменится.",
    confirmPartialOk: "Сохранить текст",
    resultDone: "Документ защищён",
    resultText: "Проверенный текст готов",
    resultHidden: (total, parts) => `Скрыто ${total} ${T.fragments(total)}: ${parts}.`,
    resultNothing: "Скрывать было нечего: файл не изменён.",
    resultKept: (n) => `Оставлено открытым по вашему выбору: ${n}.`,
    resultMeta: "Удалены сведения об авторе: свойства файла, авторы примечаний, папка, где файл был сохранён.",
    resultVerified: "Готовый файл открыт заново и проверен: все отмеченные значения заменены. Перед передачей убедитесь, что не осталось пропусков или косвенных сведений.",
    resultPdf: "В PDF скрытый текст удалён из файла, на его месте чёрная полоса.",
    saveTextInstead: "Сохранить проверенный текст (TXT)",
    resultFormulas: "Сохранённые результаты формул удалены: Excel пересчитает их при открытии.",
    resultReversible: "Метки можно заменить обратно на исходные данные в разделе «Восстановить».",
    resultFinal: "Вернуть скрытые данные нельзя.",
    resultTextOnly: "Сохраняется только текст без форматирования. Непроверенные части в него не вошли.",
    compareBefore: "Было",
    compareAfter: "Стало",
    compareNone: "Текст не изменился.",
    compareMore: (shown, total) => `Показаны первые ${shown} из ${total} изменённых фрагментов. В файле изменены все.`,
    download: "Скачать защищённый файл",
    downloadText: "Скачать проверенный текст",
    saved: (name) => `Файл «${name}» скачан в папку загрузок.`,
    expiredTitle: "Файл больше недоступен",
    expiredAction: "Защитите документ ещё раз.",
    reviewExpired: { title: "Документ больше не открыт", action: "Выберите документ заново." },
    restoreConfirmTitle: "Показать исходные данные?",
    restoreConfirmFile: "Метки в файле будут заменены исходными значениями. Сохраняйте восстановленный файл только там, где это безопасно.",
    restoreConfirmText: "Метки будут заменены исходными значениями прямо на экране.",
    restoreOk: "Восстановить",
    restoreShow: "Показать",
    restoreFileDone: (n, name) => `Восстановлено значений: ${n}. Файл «${name}» готов.`,
    restoreTextDone: (n) => `Восстановлено значений: ${n}.`,
    restoreSave: "Скачать восстановленный файл",
    restoreCopy: "Копировать",
    restoreCopied: "Текст скопирован",
    copyFailedTitle: "Не удалось скопировать текст",
    copyFailedAction: "Выделите текст мышью и нажмите Ctrl+C.",
    restoreNotFoundAction: "Если файл изменяли после защиты, выберите нужный документ в списке «Запись истории» выше и загрузите файл снова.",
    restoreAutoRecord: "Определить автоматически по файлу",
    restoreNoRecords: "Нет документов, которые можно восстановить",
    restoreChoose: "Выберите документ",
    restoreNeedRecord: "Выберите, из какого документа метки.",
    restoreNeedText: "Вставьте текст с метками.",
    historyEmpty: "Здесь появятся документы, защищённые способом «Заменить метками». Из них можно будет вернуть исходные данные.",
    historyEmptyAction: "Защитить документ",
    historyActive: (date) => `можно восстановить до ${date}`,
    historyExpired: "срок истёк",
    historyValues: (n) => `${n} ${plural(n, "значение", "значения", "значений")}`,
    historyProtected: (date) => `защищён ${date}`,
    historyRestore: "Восстановить текст",
    historyDelete: "Удалить ключи",
    historyDeleteTitle: "Удалить ключи восстановления?",
    historyDeleteText: (name) => `Метки в файле «${name}» и его копиях больше нельзя будет заменить исходными данными. Это действие нельзя отменить.`,
    historyDeleteOk: "Удалить",
    historyDeleted: "Ключи удалены",
    historyNoMatch: "Нет документов с таким названием.",
    untitled: "Без названия",
    selfcheckRunning: "Проверяем…",
    selfcheckOk: "Готово",
    selfcheckBad: "Проблема",
    version: (v) => `PrivacyGuard ${v}`,
  };
  const plural = (n, one, few, many) => {
    const m10 = n % 10, m100 = n % 100;
    if (m10 === 1 && m100 !== 11) return one;
    if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
    return many;
  };
  const date = (seconds, withTime = false) => new Date(seconds * 1000)
    .toLocaleString("ru-RU", withTime ? { dateStyle: "long", timeStyle: "short" } : { dateStyle: "long" });
  const FORMAT = { pdf: "PDF", docx: "DOCX", xlsx: "XLSX", pptx: "PPTX", csv: "CSV", text: "TXT" };
  const LABEL = /\[(?:ИМЯ|ТЕЛЕФОН|ПОЧТА|АДРЕС|ОРГАНИЗАЦИЯ|ИИН_БИН|ИИН|БИН|ИНН|ОГРН|БИК|СЧЁТ_РФ|СЧЁТ|ДОКУМЕНТ|СНИЛС|КАРТА|КОШЕЛЁК|IP|СУММА|УСЛОВИЯ|СКРЫТО)-[1-9][0-9]{0,5}(?:#[0-9a-f]{4})?\]/g;

  // Plumbing ------------------------------------------------------------------

  // Hold launch token strictly in closure memory (never persisted to sessionStorage/disk).
  const token = (() => {
    const fromHash = location.hash.slice(1);
    if (fromHash) {
      history.replaceState(null, "", location.pathname);
      return fromHash;
    }
    return "";
  })();

  const $ = (id) => document.getElementById(id);
  const el = (tag, props = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else if (value === true) node.setAttribute(key, "");
      else if (value !== false && value != null) node.setAttribute(key, value);
    }
    for (const child of children) if (child != null && child !== false) node.append(child);
    return node;
  };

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
      throw { title: T.lostTitle, detail: T.lostDetail, action: T.lostAction };
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw data.error || { title: T.failTitle, detail: "", action: T.failAction };
    return data;
  }

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  async function job(start, title) {
    show("progress");
    $("progress-title").textContent = title;
    $("progress-stage").textContent = T.preparing;
    setProgress(0.02);
    const { job: id } = await start;
    for (;;) {
      await sleep(300);
      const status = await api("GET", `/api/jobs/${id}`);
      $("progress-stage").textContent = status.stage;
      setProgress(status.progress);
      if (status.state === "done") return status.result;
      if (status.state === "failed") throw status.error;
    }
  }
  function setProgress(value) {
    const percent = Math.max(2, Math.round(value * 100));
    $("progress-bar").style.width = `${percent}%`;
    document.querySelector("#view-progress .meter").setAttribute("aria-valuenow", String(percent));
  }

  let toastTimer = 0;
  function toast(text) {
    const node = $("toast");
    node.textContent = text;
    node.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { node.hidden = true; }, 3200);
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
    button.focus();
    return new Promise((resolve) => dialog.addEventListener("close", () => {
      if (trigger && typeof trigger.focus === "function" && trigger.isConnected) trigger.focus();
      resolve(dialog.returnValue === "ok");
    }, { once: true }));
  }

  // Views ---------------------------------------------------------------------

  const state = {
    session: null, kept: new Set(), categories: [], marks: [], markIndex: -1,
    nextPage: null, collapsed: new Set(), filter: "", result: null, reviewActivity: 0,
  };
  const REVIEW_IDLE_MS = 30 * 60 * 1000;
  const RESULT_MS = 15 * 60 * 1000;

  function show(view) {
    if (!$("view-review").hidden && view !== "review" && view !== "progress") closeSession();
    if (state.result && view !== "result") {
      state.result = null;
      for (const id of ["compare", "result-list", "result-lead", "save-note"]) $(id).replaceChildren();
    }
    if (!$("restore-output").hidden) {
      $("restore-output").hidden = true;
      for (const id of ["restore-result", "restore-output-title", "restore-output-note"]) $(id).replaceChildren();
      $("restore-action").onclick = null;
    }
    for (const section of document.querySelectorAll(".view")) section.hidden = section.id !== `view-${view}`;
    const tab = { progress: null, review: "start", result: "start" }[view] ?? view;
    for (const button of document.querySelectorAll(".tab")) {
      if (button.dataset.go === tab) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    }
    hideError();
    $("pick").hidden = true;
    if (view === "history") loadHistory();
    if (view === "restore") { $("restore-output").hidden = true; loadRecords(); }
    window.scrollTo({ top: 0 });
  }

  function renderNotice(target, error) {
    target.replaceChildren(...[
      el("h3", { text: error.title || T.failTitle }),
      error.detail ? el("p", { text: error.detail }) : null,
      error.items && error.items.length ? el("ul", {}, ...error.items.map((item) => el("li", { text: item }))) : null,
      error.action ? el("p", { class: "action", text: error.action }) : null,
    ].filter(Boolean));
    target.hidden = false;
  }
  function showError(error, back) {
    if (back) show(back);
    const box = $("error");
    const current = document.querySelector(".view:not([hidden])");
    if (current) current.prepend(box);
    renderNotice(box, error || {});
    box.focus({ preventScroll: true });
    box.scrollIntoView({ block: "nearest" });
  }
  function hideError() { $("error").hidden = true; }

  // Start ---------------------------------------------------------------------

  async function analyzeFile(file) {
    if (!file) return;
    if (file.size > 16 * 1024 * 1024) {
      showError({ title: T.tooBigTitle, detail: T.tooBigDetail, action: T.tooBigAction }, "start");
      return;
    }
    try {
      const data = await file.arrayBuffer();
      const view = await job(api("POST", "/api/analyze", data, { "X-File-Name": encodeURIComponent(file.name) }),
        T.checkingFile(file.name));
      await openReview(view);
    } catch (error) {
      showError(error, "start");
    }
  }

  function setupDrop(zone, input, handler) {
    input.addEventListener("change", () => { const file = input.files[0]; input.value = ""; handler(file); });
    for (const type of ["dragenter", "dragover"]) zone.addEventListener(type, (event) => { event.preventDefault(); zone.classList.add("is-over"); });
    for (const type of ["dragleave", "drop"]) zone.addEventListener(type, () => zone.classList.remove("is-over"));
    zone.addEventListener("drop", (event) => { event.preventDefault(); handler(event.dataTransfer.files[0]); });
  }

  function setupIntakeTabs() {
    const tabs = [$("tab-file"), $("tab-text")];
    const select = (tab, focus) => {
      for (const item of tabs) {
        const on = item === tab;
        item.setAttribute("aria-selected", String(on));
        item.tabIndex = on ? 0 : -1;
        $(item.getAttribute("aria-controls")).hidden = !on;
      }
      if (focus) tab.focus();
      if (tab.id === "tab-text") $("text-input").focus();
    };
    for (const tab of tabs) {
      tab.addEventListener("click", () => select(tab));
      tab.addEventListener("keydown", (event) => {
        if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
          select(tabs[(tabs.indexOf(tab) + 1) % 2], true);
          event.preventDefault();
        }
      });
    }
    // A file dropped anywhere on the start view goes to the drop zone.
    const start = $("view-start");
    start.addEventListener("dragover", (event) => event.preventDefault());
    start.addEventListener("drop", (event) => {
      if (event.defaultPrevented) return;
      event.preventDefault();
      analyzeFile(event.dataTransfer.files[0]);
    });
    const input = $("text-input");
    input.addEventListener("input", () => { $("text-count").textContent = T.chars(input.value.length); });
  }

  // Review --------------------------------------------------------------------

  async function openReview(view) {
    state.session = view;
    state.reviewActivity = Date.now();
    state.kept = new Set();
    state.filter = "";
    state.collapsed = new Set();
    $("filter").value = "";
    $("review-title").textContent = view.name;
    $("review-format").textContent = FORMAT[view.format] || view.format.toUpperCase();
    const warning = $("review-warning");
    if (!view.complete) {
      renderNotice(warning, { title: T.incompleteTitle, detail: T.incompleteDetail, items: view.issues, action: T.incompleteAction });
    } else if (view.notes.length) {
      renderNotice(warning, { title: T.notesTitle, items: view.notes.map((note) => T.notes[note] || note) });
    } else warning.hidden = true;
    const reversible = view.reversible_available;
    for (const radio of document.querySelectorAll('input[name="mode"]')) {
      if (radio.value === "reversible") {
        radio.disabled = !reversible;
        radio.closest(".choice").classList.toggle("is-disabled", !reversible);
        radio.checked = reversible;
      } else radio.checked = !reversible;
    }
    $("mode-note").hidden = reversible;
    $("mode-note").textContent = view.format === "pdf" ? T.modePdf : T.modePartial;
    $("protect").textContent = view.complete ? T.protect : T.protectText;
    $("filter-wrap").hidden = view.items.length < 10;
    renderGroups();
    show("review");
    $("sheet").replaceChildren(el("p", { class: "empty", text: T.loading }));
    try {
      const page = await api("GET", `/api/sessions/${view.session}/preview`);
      if (state.session?.session === view.session) renderSheet(page, false);
    } catch (error) {
      if (state.session?.session === view.session) showError(error);
    }
  }

  const itemById = (id) => state.session.items.find((item) => item.id === id);

  function renderSummary() {
    const view = state.session;
    const total = view.items.reduce((sum, item) => sum + item.count, 0);
    const hidden = view.items.filter((item) => !state.kept.has(item.id)).reduce((sum, item) => sum + item.count, 0);
    $("tally-text").replaceChildren(el("strong", { text: String(hidden) }), T.willHide(hidden, total));
    $("tally-fill").style.width = total ? `${Math.round((hidden / total) * 100)}%` : "0";
    $("review-summary").textContent = total ? T.summaryFound(hidden, total) : T.summaryNone;
  }

  function renderGroups() {
    const view = state.session;
    const query = state.filter.trim().toLocaleLowerCase("ru-RU");
    const groups = new Map();
    for (const item of view.items) {
      if (query && !item.value.toLocaleLowerCase("ru-RU").includes(query) && !item.label.toLocaleLowerCase("ru-RU").includes(query)) continue;
      if (!groups.has(item.category)) groups.set(item.category, { label: item.label, items: [] });
      groups.get(item.category).items.push(item);
    }
    const nodes = [];
    for (const [category, group] of groups) {
      const count = group.items.reduce((sum, item) => sum + item.count, 0);
      const editable = group.items.filter((item) => !item.locked);
      const groupBox = el("input", { type: "checkbox", disabled: !editable.length });
      const sync = () => {
        const states = group.items.map((item) => !state.kept.has(item.id));
        groupBox.checked = states.every(Boolean);
        groupBox.indeterminate = !groupBox.checked && states.some(Boolean);
      };
      groupBox.addEventListener("change", () => {
        for (const item of editable) groupBox.checked ? state.kept.delete(item.id) : state.kept.add(item.id);
        refreshMarks();
        renderGroups();
      });
      const list = el("ul", { class: "values" });
      for (const item of group.items) {
        const kept = state.kept.has(item.id);
        const box = el("input", { type: "checkbox", checked: !kept, disabled: item.locked, "data-item": item.id, "aria-label": T.hideOne(item.value) });
        box.addEventListener("change", () => setKept(item.id, !box.checked));
        const reason = item.source === "column" ? T.reason.column : item.source === "manual" ? T.reason.manual : T.reason[item.confidence];
        const detail = item.hint ? `${reason} · ${item.hint}` : reason;
        const meta = item.locked
          ? el("span", { class: "lock", text: T.alwaysHidden })
          : el("span", { class: `meta${item.confidence === "low" && item.source === "detector" ? " is-low" : ""}`,
            text: `${detail}${item.count > 1 ? `, ×${item.count}` : ""}` });
        const row = el("li", { class: kept ? "is-kept" : "", "data-item": item.id,
          onmouseenter: () => focusItem(item.id, false), onmouseleave: () => focusItem(null, false) },
        el("label", {}, box, el("span", { class: "value", text: item.value })), meta);
        if (item.manual) row.append(el("button", { type: "button", class: "button quiet small unmark", text: T.remove, onclick: () => unmark(item.id) }));
        list.append(row);
      }
      const collapsed = state.collapsed.has(category) && !query;
      const toggle = el("button", { type: "button", class: "group-toggle", "aria-expanded": String(!collapsed), "aria-label": T.collapse(group.label),
        onclick: () => {
          state.collapsed.has(category) ? state.collapsed.delete(category) : state.collapsed.add(category);
          renderGroups();
        } }, svgChevron());
      groupBox.setAttribute("aria-label", T.hideAll(group.label));
      nodes.push(el("div", { class: `group${collapsed ? " is-collapsed" : ""}` },
        el("div", { class: "group-head" }, toggle, el("label", {}, groupBox, el("span", { text: group.label })),
          el("span", { class: "group-count", text: String(count) })), list));
      sync();
    }
    if (!nodes.length) nodes.push(el("p", { class: "empty", text: query ? T.nothingMatches : T.nothingMarked }));
    $("groups").replaceChildren(...nodes);
    renderSummary();
  }

  function svgChevron() {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 16 16");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(ns, "path");
    path.setAttribute("d", "M4 6l4 4 4-4");
    svg.append(path);
    return svg;
  }

  function setKept(id, kept) {
    const item = itemById(id);
    if (!item || item.locked) return;
    kept ? state.kept.add(id) : state.kept.delete(id);
    refreshMarks();
    const row = $("groups").querySelector(`li[data-item="${CSS.escape(id)}"]`);
    if (row) {
      row.classList.toggle("is-kept", kept);
      const box = row.querySelector("input");
      if (box) box.checked = !kept;
      const group = row.closest(".group");
      const head = group && group.querySelector(".group-head input");
      if (head) {
        const states = [...group.querySelectorAll(".values input")].map((input) => input.checked);
        head.checked = states.every(Boolean);
        head.indeterminate = !head.checked && states.some(Boolean);
      }
    }
    renderSummary();
  }

  function marked(tag, item, props = {}) {
    const node = el(tag, props);
    if (item.formula) node.append(el("span", { class: "formula-sign", text: "=" }));
    let cursor = 0;
    for (const [start, end, id] of item.marks) {
      if (start < cursor) continue;
      node.append(item.text.slice(cursor, start));
      node.append(el("mark", { "data-item": id, tabindex: "-1", text: item.text.slice(start, end) }));
      cursor = end;
    }
    node.append(item.text.slice(cursor));
    return node;
  }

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
      const where = item.where || "";
      const isLine = where.startsWith("Строка");
      if (where && where !== lastWhere && !isLine) {
        nodes.push(el("span", { class: "where", text: where }));
        lastWhere = where;
      }
      nodes.push(marked("p", item, { class: item.hidden ? "para meta" : "para", title: isLine ? where : null }));
    }
    sheet.dataset.lastWhere = lastWhere;
    const more = sheet.querySelector(".more");
    if (more) more.remove();
    if (!append) sheet.replaceChildren();
    if (!append && !page.elements.length) nodes.push(el("p", { class: "empty", text: T.noText }));
    sheet.append(...nodes);
    state.nextPage = page.next;
    if (page.next !== null && page.next !== undefined) {
      sheet.append(el("div", { class: "more" }, el("button", { type: "button", class: "button", text: T.showMore, onclick: loadMore })));
    }
    refreshMarks();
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

  function refreshMarks() {
    state.marks = [...$("sheet").querySelectorAll("mark")];
    for (const mark of state.marks) {
      const item = itemById(mark.dataset.item);
      const kept = state.kept.has(mark.dataset.item);
      mark.classList.toggle("is-kept", kept);
      mark.classList.toggle("is-manual", Boolean(item && item.manual));
      mark.classList.toggle("is-locked", Boolean(item && item.locked));
      mark.title = !item ? "" : item.locked ? `${item.label}. ${T.markHintLocked}` : `${item.label}. ${kept ? T.markHintKept : T.markHint}`;
    }
    if (state.markIndex >= state.marks.length) state.markIndex = -1;
    updateMarkPosition();
  }

  function updateMarkPosition() {
    const n = state.marks.length;
    $("mark-pos").textContent = T.markPos(state.markIndex + 1, n);
    $("prev-mark").disabled = !n;
    $("next-mark").disabled = !n;
  }

  function stepMark(delta) {
    const n = state.marks.length;
    if (!n) return;
    state.markIndex = (state.markIndex + delta + n) % n;
    const mark = state.marks[state.markIndex];
    for (const item of state.marks) item.classList.remove("is-focus");
    mark.classList.add("is-focus");
    mark.focus({ preventScroll: true });
    mark.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    focusRow(mark.dataset.item);
    updateMarkPosition();
  }

  function focusRow(id) {
    for (const row of $("groups").querySelectorAll("li.is-focus")) row.classList.remove("is-focus");
    if (!id) return;
    const row = $("groups").querySelector(`li[data-item="${CSS.escape(id)}"]`);
    if (row) { row.classList.add("is-focus"); row.scrollIntoView({ block: "nearest" }); }
  }

  function focusItem(id, scroll) {
    let first = null;
    for (const mark of state.marks) {
      const on = id !== null && mark.dataset.item === id;
      mark.classList.toggle("is-focus", on);
      if (on && !first) first = mark;
    }
    if (first && scroll !== false) first.scrollIntoView({ block: "nearest" });
    else if (first) {
      const sheet = $("sheet");
      const box = sheet.getBoundingClientRect(), r = first.getBoundingClientRect();
      if (r.top < box.top || r.bottom > box.bottom) sheet.scrollTop += r.top - box.top - box.height / 3;
    }
  }

  async function reloadAfterChange(data) {
    const session = data.session.session;
    if (state.session?.session !== session) return;
    const loadedCount = state.nextPage || 120;
    state.session = data.session;
    for (const id of [...state.kept]) if (!itemById(id)) state.kept.delete(id);
    $("filter-wrap").hidden = state.session.items.length < 10;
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

  async function markManual(text, category) {
    const session = state.session.session;
    try {
      const data = await api("POST", `/api/sessions/${session}/manual`, { text, category });
      if (state.session?.session !== session) return false;
      hideError();
      await reloadAfterChange(data);
      return true;
    } catch (error) {
      if (state.session?.session === session) showError(error);
      return false;
    }
  }
  async function unmark(id) {
    const session = state.session.session;
    try {
      const data = await api("POST", `/api/sessions/${session}/unmark`, { item: id });
      if (state.session?.session !== session) return;
      state.kept.delete(id);
      await reloadAfterChange(data);
    } catch (error) {
      if (state.session?.session === session) showError(error);
    }
  }

  function setupSheet() {
    const pick = $("pick");
    const sheet = $("sheet");
    const showPick = () => {
      const selection = window.getSelection();
      const text = selection && selection.rangeCount ? selection.toString().trim() : "";
      if (!text || text.length > 500 || !sheet.contains(selection.anchorNode)) { pick.hidden = true; return; }
      const rect = selection.getRangeAt(0).getBoundingClientRect();
      const host = sheet.parentElement.getBoundingClientRect();
      pick.style.left = `${Math.min(Math.max(0, rect.left - host.left), Math.max(0, host.width - 300))}px`;
      pick.style.top = `${rect.bottom - host.top + 8}px`;
      pick.dataset.text = text;
      pick.hidden = false;
    };
    sheet.addEventListener("mouseup", () => setTimeout(showPick, 0));
    sheet.addEventListener("keyup", (event) => { if (event.shiftKey) showPick(); });
    sheet.addEventListener("click", (event) => {
      const mark = event.target.closest("mark");
      if (!mark || (window.getSelection() && window.getSelection().toString())) return;
      setKept(mark.dataset.item, !state.kept.has(mark.dataset.item));
      state.markIndex = state.marks.indexOf(mark);
      updateMarkPosition();
      focusRow(mark.dataset.item);
    });
    sheet.addEventListener("keydown", (event) => {
      const mark = event.target.closest && event.target.closest("mark");
      if (mark && (event.key === "Enter" || event.key === " ")) {
        event.preventDefault();
        setKept(mark.dataset.item, !state.kept.has(mark.dataset.item));
      } else if (event.key === "ArrowDown" && event.altKey) { event.preventDefault(); stepMark(1); }
      else if (event.key === "ArrowUp" && event.altKey) { event.preventDefault(); stepMark(-1); }
    });
    document.addEventListener("mousedown", (event) => { if (!pick.contains(event.target) && !sheet.contains(event.target)) pick.hidden = true; });
    document.addEventListener("keydown", (event) => { if (event.key === "Escape") pick.hidden = true; });
    $("pick-hide").addEventListener("click", async () => {
      pick.hidden = true;
      window.getSelection().removeAllRanges();
      await markManual(pick.dataset.text, $("pick-category").value);
    });
    $("prev-mark").addEventListener("click", () => stepMark(-1));
    $("next-mark").addEventListener("click", () => stepMark(1));
    $("filter").addEventListener("input", (event) => { state.filter = event.target.value; renderGroups(); });
  }

  async function protect() {
    const view = state.session;
    const mode = document.querySelector('input[name="mode"]:checked').value;
    const kept = view.items.filter((item) => state.kept.has(item.id)).reduce((sum, item) => sum + item.count, 0);
    if (!view.complete && !(await confirmDialog(T.confirmPartialTitle, T.confirmPartial, T.confirmPartialOk))) return;
    if (kept && !(await confirmDialog(T.confirmKeptTitle, T.confirmKept(kept), T.confirmKeptOk))) return;
    if (view.complete && mode === "final" && view.reversible_available
        && !(await confirmDialog(T.confirmFinalTitle, T.confirmFinal, T.confirmFinalOk, true))) return;
    if (state.session === view) await runProtect(view, mode === "reversible", !view.complete);
  }

  async function runProtect(view, reversible, textOnly) {
    try {
      const result = await job(api("POST", `/api/sessions/${view.session}/protect`, {
        kept: [...state.kept], reversible, text_only: textOnly,
      }), T.protecting(view.name));
      openResult(result);
    } catch (error) {
      showError(error, "review");
      if (!textOnly && error && (error.code === "OUTPUT_UNSUPPORTED" || error.code === "OUTPUT_UNVERIFIED")) {
        // The original format cannot be released; the checked text can.
        $("error").append(el("button", { type: "button", class: "button", text: T.saveTextInstead,
          onclick: () => { hideError(); runProtect(view, false, true); } }));
      }
    }
  }

  // Result --------------------------------------------------------------------

  function stamped(text, pdf) {
    const nodes = [];
    let cursor = 0;
    for (const match of text.matchAll(LABEL)) {
      nodes.push(text.slice(cursor, match.index));
      nodes.push(el("span", { class: pdf ? "gone" : "stamp", text: pdf ? "████" : match[0], title: pdf ? match[0] : null }));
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

  function openResult(result) {
    const summary = result.summary;
    const pdf = state.session && state.session.format === "pdf";
    closeSession();
    state.result = { download: result.download, name: result.name, expires: Date.now() + RESULT_MS };
    $("result-title").textContent = summary.text_only ? T.resultText : T.resultDone;
    $("result-lead").textContent = result.name;
    const facts = [];
    const lower = (label) => (label.length > 1 && label[1] === label[1].toLowerCase() ? label[0].toLowerCase() + label.slice(1) : label);
    const parts = Object.entries(summary.protected).map(([label, count]) => `${lower(label)} (${count})`).join(", ");
    facts.push(el("li", { text: summary.total ? T.resultHidden(summary.total, parts) : T.resultNothing }));
    if (summary.kept) facts.push(el("li", { class: "is-warning", text: T.resultKept(summary.kept) }));
    if (summary.metadata_cleared) facts.push(el("li", { text: T.resultMeta }));
    if (summary.formulas_recalculated) facts.push(el("li", { text: T.resultFormulas }));
    if (!summary.text_only && summary.total) facts.push(el("li", { text: T.resultVerified }));
    if (pdf && !summary.text_only && summary.total) facts.push(el("li", { text: T.resultPdf }));
    if (summary.total) facts.push(el("li", summary.reversible ? { text: T.resultReversible } : { class: "is-warning", text: T.resultFinal }));
    if (summary.text_only) facts.push(el("li", { class: "is-warning", text: T.resultTextOnly }));
    $("result-list").replaceChildren(...facts);
    $("save").textContent = summary.text_only ? T.downloadText : T.download;
    $("save").removeAttribute("aria-busy");
    $("save-note").textContent = "";

    const changes = summary.changes || { items: [], total: 0 };
    const compare = $("compare");
    const rows = changes.items.map((item) => el("div", { class: "compare-row" },
      item.where ? el("div", { class: "compare-where", text: item.where }) : null,
      el("div", {}, ...struck(item.before, item.removed)),
      el("div", {}, ...stamped(item.after, pdf && !summary.text_only))));
    compare.replaceChildren(...[
      el("div", { class: "compare-head" }, el("span", { text: T.compareBefore }), el("span", { text: T.compareAfter })),
      ...(rows.length ? rows : [el("p", { class: "empty", text: T.compareNone })]),
      changes.total > changes.items.length ? el("p", { class: "more", text: T.compareMore(changes.items.length, changes.total) }) : null,
    ].filter(Boolean));
    compare.scrollTop = 0;
    compare.classList.remove("is-revealing");
    show("result");
    void compare.offsetWidth;
    compare.classList.add("is-revealing");
  }

  async function saveDownload(id, name, button, note) {
    if (button) button.setAttribute("aria-busy", "true");
    try {
      const response = await fetch(`/api/downloads/${id}`, { headers: { "X-PrivacyGuard-Token": token }, cache: "no-store" });
      if (!response.ok) throw (await response.json().catch(() => ({}))).error;
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = el("a", { href: url, download: name });
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
      if (note) note.textContent = T.saved(name);
      toast(T.saved(name));
    } catch (error) {
      showError(error || { title: T.expiredTitle, action: T.expiredAction });
    } finally {
      if (button) button.removeAttribute("aria-busy");
    }
  }

  // Restore -------------------------------------------------------------------

  async function loadRecords(selected) {
    try {
      const { records } = await api("GET", "/api/history");
      const active = records.filter((record) => record.active);
      const select = $("restore-record");
      const fileSelect = $("restore-file-record");
      const makeOptions = () => active.map((record) => el("option", { value: record.id,
        text: `${record.name || T.untitled}, ${date(record.created, true)}` }));
      select.replaceChildren(...(active.length
        ? [el("option", { value: "", text: T.restoreChoose }), ...makeOptions()]
        : [el("option", { value: "", text: T.restoreNoRecords })]));
      select.disabled = !active.length;
      if (selected) select.value = selected;
      else if (active.length === 1) select.value = active[0].id;
      if (fileSelect) {
        fileSelect.replaceChildren(
          el("option", { value: "", text: T.restoreAutoRecord }),
          ...makeOptions(),
        );
        fileSelect.disabled = !active.length;
        if (selected) fileSelect.value = selected;
      }
    } catch (error) { showError(error); }
  }

  function showRestored(title, note, text, action) {
    $("restore-output").hidden = false;
    $("restore-output-title").textContent = title;
    $("restore-output-note").textContent = note;
    const pre = $("restore-result");
    pre.hidden = text === null;
    pre.textContent = text || "";
    const button = $("restore-action");
    button.textContent = action.label;
    button.onclick = action.run;
    $("restore-output").scrollIntoView({ block: "nearest" });
  }

  async function restoreFile(file) {
    if (!file) return;
    if (!(await confirmDialog(T.restoreConfirmTitle, T.restoreConfirmFile, T.restoreOk))) return;
    try {
      const data = await file.arrayBuffer();
      const headers = { "X-File-Name": encodeURIComponent(file.name) };
      const chosenRecord = $("restore-file-record")?.value;
      if (chosenRecord) headers["X-Record"] = chosenRecord;
      const result = await job(api("POST", "/api/restore", data, headers), T.restoring(file.name));
      show("restore");
      showRestored(T.restoreFileDone(result.summary.restored, result.name), "", null,
        { label: T.restoreSave, run: (event) => saveDownload(result.download, result.name, event.currentTarget, $("restore-output-note")) });
    } catch (error) {
      if (error && error.code === "RESTORE_NOT_FOUND") error.action = T.restoreNotFoundAction;
      showError(error, "restore");
    }
  }

  async function restoreText(event) {
    event.preventDefault();
    const record = $("restore-record").value;
    const text = $("restore-text").value;
    if (!record) { showError({ title: T.restoreNeedRecord }); $("restore-record").focus(); return; }
    if (!text.trim()) { showError({ title: T.restoreNeedText }); $("restore-text").focus(); return; }
    if (!(await confirmDialog(T.restoreConfirmTitle, T.restoreConfirmText, T.restoreShow))) return;
    try {
      const result = await api("POST", "/api/restore-text", { text, record });
      hideError();
      showRestored(T.restoreTextDone(result.count), "", result.text, {
        label: T.restoreCopy,
        run: async () => {
          try {
            await navigator.clipboard.writeText(result.text);
            toast(T.restoreCopied);
          } catch {
            showError({ title: T.copyFailedTitle, action: T.copyFailedAction });
          }
        },
      });
    } catch (error) { showError(error); }
  }

  // History -------------------------------------------------------------------

  let historyRecords = [];
  async function loadHistory() {
    try {
      const { records } = await api("GET", "/api/history");
      historyRecords = records;
      $("history-tools").hidden = records.length < 6;
      renderHistory();
    } catch (error) { showError(error); }
  }

  function renderHistory() {
    const target = $("history");
    if (!historyRecords.length) {
      target.replaceChildren(el("div", { class: "records-empty" }, el("p", { text: T.historyEmpty }),
        el("button", { type: "button", class: "button primary", text: T.historyEmptyAction, onclick: () => show("start") })));
      return;
    }
    const query = $("history-filter").value.trim().toLocaleLowerCase("ru-RU");
    const records = historyRecords.filter((record) => !query || (record.name || "").toLocaleLowerCase("ru-RU").includes(query));
    if (!records.length) { target.replaceChildren(el("div", { class: "records-empty" }, el("p", { text: T.historyNoMatch }))); return; }
    target.replaceChildren(...records.map((record) => el("div", { class: "record" },
      el("div", {},
        el("div", { class: "record-name", text: record.name || T.untitled }),
        el("div", { class: "record-meta", text: `${T.historyProtected(date(record.created, true))}, ${T.historyValues(record.count)}` })),
      el("span", { class: `badge ${record.active ? "ok" : "off"}`, text: record.active ? T.historyActive(date(record.expires)) : T.historyExpired }),
      el("div", { class: "record-actions" },
        record.active ? el("button", { type: "button", class: "button small", text: T.historyRestore, onclick: async () => {
          show("restore");
          await loadRecords(record.id);
          $("restore-text").focus();
        } }) : null,
        el("button", { type: "button", class: "button quiet small", text: T.historyDelete, onclick: async () => {
          if (!(await confirmDialog(T.historyDeleteTitle, T.historyDeleteText(record.name || T.untitled), T.historyDeleteOk, true))) return;
          try { await api("DELETE", `/api/history/${record.id}`); toast(T.historyDeleted); loadHistory(); } catch (error) { showError(error); }
        } })))));
  }

  // Help ----------------------------------------------------------------------

  async function selfcheck(event) {
    const button = event.currentTarget;
    const list = $("checks");
    button.setAttribute("aria-busy", "true");
    list.replaceChildren(el("li", { text: T.selfcheckRunning }));
    try {
      const { job: id } = await api("POST", "/api/selfcheck");
      let status;
      do {
        await sleep(400);
        status = await api("GET", `/api/jobs/${id}`);
      } while (status.state === "running");
      if (status.state === "failed") throw status.error;
      list.replaceChildren(...status.result.checks.map((check) => el("li", {},
        el("span", {}, el("span", { class: check.ok ? "ok" : "bad", text: `${check.ok ? T.selfcheckOk : T.selfcheckBad}: ` }), el("strong", { text: check.name })),
        el("span", { class: "hint", text: check.ok ? check.detail : check.fix }))));
    } catch (error) { list.replaceChildren(); showError(error); }
    finally { button.removeAttribute("aria-busy"); }
  }

  // Wiring --------------------------------------------------------------------

  function closeSession() {
    if (state.session) {
      const session = state.session.session;
      state.session = null;
      state.marks = [];
      state.markIndex = -1;
      state.nextPage = null;
      state.kept.clear();
      state.filter = "";
      for (const id of ["sheet", "groups", "review-title", "review-warning"]) $(id).replaceChildren();
      for (const id of ["filter", "manual-text"]) $(id).value = "";
      delete $("pick").dataset.text;
      delete $("sheet").dataset.lastWhere;
      window.getSelection()?.removeAllRanges();
      fetch(`/api/sessions/${session}/close`, { method: "POST", keepalive: true, headers: { "X-PrivacyGuard-Token": token } }).catch(() => {});
    }
  }

  async function boot() {
    for (const button of document.querySelectorAll("[data-go]")) {
      button.addEventListener("click", (event) => { event.preventDefault(); show(button.dataset.go); });
    }
    show("start");
    setupDrop($("drop"), $("file"), analyzeFile);
    setupDrop($("restore-drop"), $("restore-file"), restoreFile);
    setupIntakeTabs();
    setupSheet();
    $("text-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const text = $("text-input").value;
      if (!text.trim()) { $("text-input").focus(); return; }
      try {
        const view = await job(api("POST", "/api/analyze-text", { text }), T.checkingText);
        if ($("text-input").value === text) {
          $("text-input").value = "";
          $("text-count").textContent = T.chars(0);
        }
        await openReview(view);
      } catch (error) { showError(error, "start"); }
    });
    $("manual-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const text = $("manual-text").value.trim();
      if (!text) { $("manual-text").focus(); return; }
      if (await markManual(text, $("manual-category").value)) $("manual-text").value = "";
    });
    $("protect").addEventListener("click", protect);
    $("review-back").addEventListener("click", () => show("start"));
    $("result-again").addEventListener("click", () => show("start"));
    $("save").addEventListener("click", (event) => {
      if (state.result) saveDownload(state.result.download, state.result.name, event.currentTarget, $("save-note"));
    });
    $("restore-text-form").addEventListener("submit", restoreText);
    $("history-filter").addEventListener("input", renderHistory);
    $("selfcheck").addEventListener("click", selfcheck);
    // Review choices stay in the window, so the ping tells the program that the person is still
    // working on the open document. Without keyboard or mouse activity it expires after 30 minutes.
    let active = false;
    for (const type of ["pointerdown", "keydown", "wheel", "input"]) {
      document.addEventListener(type, () => {
        active = true;
        if (!$("view-review").hidden) state.reviewActivity = Date.now();
      }, { capture: true, passive: true });
    }
    setInterval(async () => {
      if (state.session && !$("view-review").hidden && Date.now() - state.reviewActivity >= REVIEW_IDLE_MS) {
        if ($("confirm").open) $("confirm").close("cancel");
        showError(T.reviewExpired, "start");
      }
      if (state.result && Date.now() >= state.result.expires) {
        showError({ title: T.expiredTitle, action: T.expiredAction }, "start");
      }
      const session = state.session && !$("view-review").hidden && active ? state.session.session : null;
      active = false;
      try {
        const answer = await api("POST", "/api/ping", session ? { session } : undefined);
        if (answer.session === "expired" && state.session && state.session.session === session) {
          if ($("confirm").open) $("confirm").close("cancel");
          showError(answer.error, "start");
        }
      } catch { /* The connection-lost message appears with the next action. */ }
    }, 15000);
    window.addEventListener("pagehide", closeSession);
    try {
      const status = await api("GET", "/api/status");
      $("version").textContent = T.version(status.version);
      if (!status.ready) renderNotice($("startup"), status.error);
      state.categories = await api("GET", "/api/categories");
      const options = () => state.categories.map((item) => el("option", { value: item.id, text: item.label }));
      for (const id of ["manual-category", "pick-category"]) {
        $(id).replaceChildren(...options());
        $(id).value = "SENSITIVE_OTHER";
      }
    } catch (error) {
      renderNotice($("startup"), error);
    }
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
