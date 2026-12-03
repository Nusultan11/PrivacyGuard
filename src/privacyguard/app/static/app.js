"use strict";

// PrivacyGuard window. Talks only to the local loopback server; keeps no document data after the window closes.
(() => {
  // Text ----------------------------------------------------------------------
  // Dynamic interface strings live here so the window can be localised in one place.
  const T = {
    lostTitle: "PrivacyGuard закрыт",
    lostDetail: "Связь с программой потеряна. Несохранённые результаты недоступны.",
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
    percent: (n) => `${n} %`,
    cancelling: "Отменяем…",
    cancelled: "Проверка отменена",
    waitJob: "Дождитесь окончания операции: она займёт несколько секунд.",
    fragments: (n) => plural(n, "фрагмент", "фрагмента", "фрагментов"),
    tally: (hidden, total) => total
      ? `из ${num(total)} ${plural(total, "найденного", "найденных", "найденных")} будет скрыто`
      : "ничего не найдено",
    moreItems: (n) => `Показать ещё ${num(n)}`,
    nothingFound: "Автопоиск ничего не нашёл. Выделите в документе то, что нужно скрыть.",
    nothingMatches: "Ничего не нашлось.",
    reason: { high: "точно", medium: "вероятно", low: "возможно", column: "по столбцу", manual: "добавлено вами" },
    alwaysHidden: "всегда",
    alwaysHiddenTitle: "Такие данные скрываются всегда",
    remove: "Убрать отметку",
    hideAll: (label) => `Скрыть все: ${label}`,
    hideOne: (value) => `Скрыть: ${value}`,
    collapse: (label) => `Свернуть или развернуть: ${label}`,
    markHint: "щёлкните, чтобы оставить открытым",
    markHintKept: "останется открытым; щёлкните, чтобы скрыть",
    markHintLocked: "скрывается всегда",
    markPos: (i, n) => n ? (i ? `${num(i)} из ${num(n)}` : `${num(n)} ${plural(n, "отметка", "отметки", "отметок")}`) : "нет отметок",
    loading: "Загружаем документ…",
    showMore: "Показать дальше",
    noText: "В документе нет текста, который можно проверить.",
    incompleteTitle: "Документ проверен не полностью",
    incompleteDetail: "Эти части программа надёжно прочитать не может, поэтому исходный формат не выдаётся:",
    incompleteAction: "Можно сохранить проверенный текст без форматирования.",
    notesTitle: "Обратите внимание",
    notes: {
      ENCODING_CP1251: "Текст прочитан в кодировке Windows-1251.",
      DELIMITER_GUESSED: "Разделитель столбцов определён по первой строке. Проверьте, что столбцы показаны правильно.",
    },
    modeReversible: "Вернуть данные можно на этом компьютере в течение 365 дней.",
    modeFinal: "Исходные данные нигде не сохраняются.",
    modePdf: "В PDF данные удаляются из файла — вернуть их нельзя.",
    modePartial: "Документ проверен не полностью — только без возврата.",
    protect: "Защитить",
    protectCount: (n) => `Защитить · скрыть ${num(n)}`,
    protectText: "Сохранить проверенный текст",
    leaveTitle: "Закрыть документ?",
    leaveText: "Ваши изменения в отметках не сохранятся.",
    leaveOk: "Закрыть документ",
    confirmKeptTitle: "Оставить данные открытыми?",
    confirmKept: (n) => `${num(n)} ${T.fragments(n)} ${plural(n, "останется", "останутся", "останутся")} в документе как есть. Убедитесь, что их можно передавать.`,
    confirmKeptOk: "Да, оставить",
    confirmFinalTitle: "Защитить без возврата?",
    confirmFinal: "Данные будут заменены метками, а исходные значения нигде не сохранятся. Вернуть их будет нельзя.",
    confirmFinalOk: "Без возврата",
    confirmPartialTitle: "Сохранить только проверенный текст?",
    confirmPartial: "Форматирование, картинки и непроверенные части в файл не войдут. Исходный документ не изменится.",
    confirmPartialOk: "Сохранить текст",
    resultDone: "Документ защищён",
    resultText: "Проверенный текст готов",
    resultNothing: "Скрывать было нечего: содержимое не изменилось.",
    resultKept: (n) => `Оставлено открытым по вашему выбору: ${num(n)}`,
    resultMeta: "Сведения об авторе удалены",
    resultVerified: "Проверено после записи: все отмеченные значения заменены",
    resultPdf: "Текст удалён из PDF, на его месте чёрные полосы",
    saveTextInstead: "Сохранить проверенный текст (TXT)",
    resultFormulas: "Результаты формул удалены: Excel пересчитает их при открытии",
    resultReversible: "Можно восстановить на этом компьютере в течение 365 дней",
    resultFinal: "Без возврата: исходные значения не сохранены",
    resultTextOnly: "Только текст: форматирование и непроверенные части не вошли",
    compareBefore: "Было",
    compareAfter: "Стало",
    compareNone: "Текст не изменился.",
    compareMore: (shown, total) => `Показаны первые ${shown} из ${total} изменённых фрагментов. В файле изменены все.`,
    download: "Скачать",
    downloadText: "Скачать текст",
    left: (minutes) => `Доступно для скачивания ещё ${minutes} мин`,
    saved: (name) => `«${name}» сохранён в «Загрузки»`,
    expiredTitle: "Файл больше недоступен",
    expiredAction: "Защитите документ ещё раз.",
    reviewExpired: { title: "Документ больше не открыт", detail: "Документ закрыт после 30 минут без действий.", action: "Выберите документ заново." },
    restoreConfirmTitle: "Показать исходные данные?",
    restoreConfirmFile: "Метки в файле будут заменены исходными значениями. Сохраняйте восстановленный файл только там, где это безопасно.",
    restoreConfirmText: "Метки будут заменены исходными значениями прямо на экране.",
    restoreOk: "Восстановить",
    restoreShow: "Показать",
    restoreDone: (n) => `Восстановлено ${n} ${plural(n, "значение", "значения", "значений")}`,
    restoreFileReady: "Файл доступен для скачивания 15 минут.",
    restoreMissing: (n) => `${n} ${plural(n, "метка оставлена", "метки оставлены", "меток оставлены")} как есть: в этой записи для них нет ключей.`,
    restoreSave: "Скачать",
    restoreCopy: "Копировать",
    restoreCopied: "Текст скопирован",
    copyFailedTitle: "Не удалось скопировать текст",
    copyFailedAction: "Выделите текст мышью и нажмите Ctrl+C.",
    restoreNotFoundAction: "Если файл изменяли после защиты, выберите документ в списке «Метки из документа» и загрузите файл снова.",
    restoreAutoRecord: "Определить по файлу",
    restoreNoRecords: "Нет документов, которые можно восстановить",
    restoreChoose: "Выберите документ",
    restoreNeedRecord: "Выберите, из какого документа метки.",
    restoreNeedText: "Вставьте текст с метками.",
    historyEmpty: "Здесь появятся документы, защищённые «С возвратом».",
    historyEmptyAction: "Защитить документ",
    historyActive: (date) => `до ${date}`,
    historyExpired: "срок истёк",
    historyValues: (n) => `${n} ${plural(n, "значение", "значения", "значений")}`,
    historyCount: (n) => num(n),
    historyRestore: "Восстановить",
    historyRestoreName: (name) => `Восстановить: ${name}`,
    historyDelete: (name) => `Удалить ключи: ${name}`,
    historyDeleteTitle: "Удалить ключи восстановления?",
    historyDeleteText: (name) => `Метки в «${name}» и его копиях больше нельзя будет заменить исходными данными. Это действие нельзя отменить.`,
    historyDeleteOk: "Удалить",
    historyDeleted: "Ключи удалены",
    historyClearTitle: "Удалить все ключи восстановления?",
    historyFor: (n) => `${num(n)} ${plural(n, "документа", "документов", "документов")}`,
    historyClearText: (n) => `Для ${T.historyFor(n)} больше нельзя будет вернуть исходные данные. Защищённые файлы останутся безопасными. Это действие нельзя отменить.`,
    historyClearOk: "Удалить все",
    historyCleared: (n) => `Удалены ключи для ${T.historyFor(n)}`,
    historyNoMatch: "Нет документов с таким названием.",
    untitled: "Без названия",
    selfcheckRunning: "Проверяем…",
    selfcheckBad: "Проблема",
    themeSaved: "Оформление сохранено",
    sandbox: {
      appcontainer: "В изолированной среде Windows (AppContainer) без доступа к интернету и к вашим файлам",
      docker: "В изолированном контейнере без доступа к сети",
      none: "Изолированная среда недоступна, поэтому документы не обрабатываются",
    },
    version: (v) => `PrivacyGuard ${v} · поиск на основе Microsoft Presidio и локальных моделей`,
  };
  const num = (n) => n.toLocaleString("ru-RU");
  const plural = (n, one, few, many) => {
    const m10 = n % 10, m100 = n % 100;
    if (m10 === 1 && m100 !== 11) return one;
    if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
    return many;
  };
  const date = (seconds, withTime = false) => new Date(seconds * 1000)
    .toLocaleString("ru-RU", withTime ? { dateStyle: "long", timeStyle: "short" } : { dateStyle: "long" });
  const FORMAT = { pdf: "PDF", docx: "DOCX", xlsx: "XLSX", pptx: "PPTX", csv: "CSV", txt: "TXT" };
  const LABEL = /\[(?:ИМЯ|ТЕЛЕФОН|ПОЧТА|АДРЕС|ОРГАНИЗАЦИЯ|ИИН_БИН|ИИН|БИН|ИНН|ОГРН|БИК|СЧЁТ_РФ|СЧЁТ|ДОКУМЕНТ|СНИЛС|КАРТА|КОШЕЛЁК|IP|СУММА|УСЛОВИЯ|СКРЫТО)-[1-9][0-9]{0,5}(?:#[0-9a-f]{4})?\]/g;
  const REVIEW_IDLE_MS = 30 * 60 * 1000;
  const RESULT_MS = 15 * 60 * 1000;
  const SLOW_MS = 8000;

  // Plumbing ------------------------------------------------------------------

  // The launch token stays in closure memory only (never in storage, history or the address bar).
  const token = (() => {
    const fromHash = location.hash.slice(1);
    if (fromHash) history.replaceState(null, "", location.pathname);
    return fromHash;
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
  const SVG = "http://www.w3.org/2000/svg";
  const icon = (name) => {
    const svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("aria-hidden", "true");
    const use = document.createElementNS(SVG, "use");
    use.setAttribute("href", `#i-${name}`);
    svg.append(use);
    return svg;
  };

  const LOST = { title: T.lostTitle, detail: T.lostDetail, action: T.lostAction, lost: true };
  function connectionLost() {
    const box = $("connection");
    if (box.hidden) renderNotice(box, LOST);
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
      throw LOST;
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw data.error || { title: T.failTitle, detail: "", action: T.failAction };
    return data;
  }

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  // Long operations run as server jobs; the window polls them and can cancel an analysis.
  const CANCELLED = { cancelled: true };
  let activeJob = null;

  async function job(start, { title, cancellable = false }) {
    show("progress");
    $("progress-title").textContent = title;
    setProgress(0.02, T.preparing);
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
          setProgress(status.progress, status.stage);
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
    $("progress-stage").textContent = T.cancelling;
    api("POST", `/api/jobs/${ticket.id}/cancel`).catch(() => { /* Already finished: the poll releases it. */ });
  }

  function setProgress(value, stage) {
    const percent = Math.max(2, Math.min(100, Math.round(value * 100)));
    $("progress-bar").style.width = `${percent}%`;
    $("progress-percent").textContent = T.percent(percent);
    if (stage) $("progress-stage").textContent = stage;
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

  // Views ---------------------------------------------------------------------

  const state = {
    session: null, kept: new Set(), dirty: false, categories: [], marks: [], marksById: new Map(), markIndex: -1,
    nextPage: null, collapsed: new Set(), filter: "", result: null, reviewActivity: 0, view: "start", settings: {},
    pendingRecord: null, showRecords: false, items: new Map(), groupLimit: new Map(), groupBoxes: new Map(),
  };
  const NAV = { progress: "start", review: "start", result: "start" };

  function show(view) {
    if (state.view === "review" && view !== "review" && view !== "progress") closeSession();
    if (state.result && view !== "result") {
      state.result = null;
      for (const id of ["compare", "result-list", "result-cats", "result-lead", "save-note"]) $(id).replaceChildren();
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
      loadRecords(state.pendingRecord, state.showRecords);
      state.pendingRecord = null;
      state.showRecords = false;
    }
    window.scrollTo({ top: 0 });
  }

  // Navigation started by the person: protects an edited review and a running job.
  async function go(view) {
    if (state.view === "progress" && activeJob) {
      if (!activeJob.cancellable) { toast(T.waitJob); return; }
      cancelJob(activeJob);
    }
    if (state.view === "review" && view !== "review" && state.dirty
        && !(await confirmDialog(T.leaveTitle, T.leaveText, T.leaveOk))) return;
    show(view);
    const heading = document.querySelector(`#view-${view} h1`);
    if (heading) {
      heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
    }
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
    if (error === CANCELLED) {
      // Cancelled from the progress screen: back to the start. Cancelled by leaving it: stay there.
      if (state.view === "progress") show("start");
      toast(T.cancelled);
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
    renderNotice(box, error || {});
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

  function setupDrop(zone, input, handler) {
    input.addEventListener("change", () => { const file = input.files[0]; input.value = ""; handler(file); });
    for (const type of ["dragenter", "dragover"]) zone.addEventListener(type, (event) => { event.preventDefault(); zone.classList.add("is-over"); });
    for (const type of ["dragleave", "drop"]) zone.addEventListener(type, () => zone.classList.remove("is-over"));
    zone.addEventListener("drop", (event) => { event.preventDefault(); handler(event.dataTransfer.files[0]); });
    // A file dropped anywhere on the view is taken as well.
    const view = zone.closest(".view");
    view.addEventListener("dragover", (event) => event.preventDefault());
    view.addEventListener("drop", (event) => {
      if (event.defaultPrevented) return;
      event.preventDefault();
      handler(event.dataTransfer.files[0]);
    });
  }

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
        { title: T.checkingFile(file.name), cancellable: true });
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
      const view = await job(api("POST", "/api/analyze-text", { text }), { title: T.checkingText, cancellable: true });
      if (input.value === text) {
        input.value = "";
        textMode($("start-file"), $("text-form"), false, false);
      }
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
    setupDrop($("drop"), $("file"), analyzeFile);

    const restorePane = $("restore-file-pane"), restoreForm = $("restore-text-form");
    $("restore-text-open").addEventListener("click", () => textMode(restorePane, restoreForm, true));
    $("restore-text-cancel").addEventListener("click", () => { $("restore-text").value = ""; textMode(restorePane, restoreForm, false); });
    restoreForm.addEventListener("submit", restoreText);
    setupDrop($("restore-drop"), $("restore-file"), restoreFile);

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
  }

  // Review --------------------------------------------------------------------

  async function openReview(view) {
    state.session = view;
    state.reviewActivity = Date.now();
    state.kept = new Set();
    state.dirty = false;
    state.filter = "";
    state.collapsed = new Set();
    state.groupLimit = new Map();
    state.items = new Map(view.items.map((item) => [item.id, item]));
    state.markIndex = -1;
    $("filter").value = "";
    $("review-title").textContent = view.name;
    $("review-format").textContent = FORMAT[view.format] || view.format.toUpperCase();
    $("review-format").dataset.format = view.format;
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
        radio.checked = reversible;
      } else radio.checked = !reversible;
    }
    renderMode();
    $("filter-wrap").hidden = view.items.length < 8;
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

  // The note under the protection choice describes only the choice that is selected.
  function renderMode() {
    const view = state.session;
    if (!view) return;
    const note = $("mode-note");
    const mode = document.querySelector('input[name="mode"]:checked').value;
    const forced = !view.reversible_available;
    note.textContent = forced ? (view.complete ? T.modePdf : T.modePartial)
      : mode === "reversible" ? T.modeReversible : T.modeFinal;
    note.classList.toggle("is-warn", forced || mode === "final");
  }

  const itemById = (id) => state.items.get(id);
  const GROUP_PAGE = 100;
  const occurrences = (items) => items.reduce((sum, item) => sum + item.count, 0);

  function renderSummary() {
    const view = state.session;
    const total = occurrences(view.items);
    const hidden = occurrences(view.items.filter((item) => !state.kept.has(item.id)));
    $("tally-text").replaceChildren(el("strong", { text: num(hidden) }), T.tally(hidden, total));
    $("tally-fill").style.width = total ? `${Math.round((hidden / total) * 100)}%` : "0";
    $("protect").textContent = !view.complete ? T.protectText : hidden ? T.protectCount(hidden) : T.protect;
  }

  function reasonOf(item) {
    const reason = item.source === "column" ? T.reason.column : item.source === "manual" ? T.reason.manual : T.reason[item.confidence];
    const detail = item.hint ? `${reason} · ${item.hint}` : reason;
    return `${detail}${item.count > 1 ? ` · ×${item.count}` : ""}`;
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
    state.groupBoxes = new Map();
    for (const [category, group] of groups) {
      const editable = group.items.filter((item) => !item.locked);
      const groupBox = el("input", { type: "checkbox", disabled: !editable.length, "aria-label": T.hideAll(group.label) });
      state.groupBoxes.set(category, { box: groupBox, items: group.items });
      syncGroup(category);
      groupBox.addEventListener("change", () => {
        for (const item of editable) groupBox.checked ? state.kept.delete(item.id) : state.kept.add(item.id);
        state.dirty = true;
        for (const item of editable) paintMarks(item.id);
        renderGroups();
      });
      const list = el("ul", { class: "values" });
      // Long groups render in pages so that a choice in a large table stays instant.
      const limit = state.groupLimit.get(category) || GROUP_PAGE;
      for (const item of group.items.slice(0, limit)) {
        const kept = state.kept.has(item.id);
        const box = el("input", { type: "checkbox", checked: !kept, disabled: item.locked, "aria-label": T.hideOne(item.value) });
        box.addEventListener("change", () => setKept(item.id, !box.checked));
        const meta = item.locked
          ? el("span", { class: "lock", title: T.alwaysHiddenTitle }, icon("lock"), T.alwaysHidden)
          : el("span", { class: `meta${item.confidence === "low" && item.source === "detector" ? " is-low" : ""}`, text: reasonOf(item) });
        const classes = [kept ? "is-kept" : "", item.manual ? "is-manual" : ""].filter(Boolean).join(" ");
        const row = el("li", { class: classes || null, "data-item": item.id,
          onmouseenter: () => focusItem(item.id), onmouseleave: () => focusItem(null) },
        el("label", {}, box, el("span", { class: "value", text: item.value })), meta);
        if (item.manual) row.append(el("button", { type: "button", class: "button quiet small unmark", text: T.remove, onclick: () => unmark(item.id) }));
        list.append(row);
      }
      if (group.items.length > limit) {
        list.append(el("li", { class: "values-more" }, el("button", { type: "button", class: "button quiet small",
          text: T.moreItems(Math.min(GROUP_PAGE, group.items.length - limit)),
          onclick: () => { state.groupLimit.set(category, limit + GROUP_PAGE); renderGroups(); } })));
      }
      const collapsed = state.collapsed.has(category) && !query;
      const toggle = el("button", { type: "button", class: "group-toggle", "aria-expanded": String(!collapsed), "aria-label": T.collapse(group.label),
        onclick: () => {
          state.collapsed.has(category) ? state.collapsed.delete(category) : state.collapsed.add(category);
          renderGroups();
        } }, icon("down"));
      const description = state.categories.find((entry) => entry.id === category)?.description;
      nodes.push(el("div", { class: `group${collapsed ? " is-collapsed" : ""}` },
        el("div", { class: "group-head" }, toggle,
          el("label", { title: description || null }, groupBox, el("span", { text: group.label })),
          el("span", { class: "group-count", text: num(occurrences(group.items)) })), list));
    }
    if (!nodes.length) nodes.push(el("p", { class: "empty", text: query ? T.nothingMatches : T.nothingFound }));
    $("groups").replaceChildren(...nodes);
    renderSummary();
  }

  function setKept(id, kept) {
    const item = itemById(id);
    if (!item || item.locked) return;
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
      const where = item.where || "";
      const isLine = where.startsWith("Строка");
      if (where && where !== lastWhere && !isLine) {
        nodes.push(el("span", { class: "where", text: where }));
        lastWhere = where;
      }
      nodes.push(marked("p", item, { class: item.hidden ? "para meta" : "para", title: isLine ? where : null }));
    }
    sheet.dataset.lastWhere = lastWhere;
    sheet.querySelector(".more")?.remove();
    if (!append) sheet.replaceChildren();
    if (!append && !page.elements.length) nodes.push(el("p", { class: "empty", text: T.noText }));
    sheet.append(...nodes);
    state.nextPage = page.next;
    if (moreObserver) moreObserver.disconnect();
    if (page.next !== null && page.next !== undefined) {
      const button = el("button", { type: "button", class: "button", text: T.showMore, onclick: loadMore });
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
    const title = !item ? "" : `${item.label}: ${item.locked ? T.markHintLocked : kept ? T.markHintKept : T.markHint}`;
    for (const mark of state.marksById.get(id) || []) {
      mark.classList.toggle("is-kept", kept);
      mark.classList.toggle("is-manual", Boolean(item && item.manual));
      mark.classList.toggle("is-locked", Boolean(item && item.locked));
      mark.title = title;
    }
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
    for (const item of document.querySelectorAll("#sheet mark.is-focus")) item.classList.remove("is-focus");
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

  let focusedItem = null;
  function focusItem(id) {
    for (const mark of state.marksById.get(focusedItem) || []) mark.classList.remove("is-focus");
    focusedItem = id;
    const marks = state.marksById.get(id) || [];
    for (const mark of marks) mark.classList.add("is-focus");
    const first = marks[0];
    if (first) {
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
    state.items = new Map(data.session.items.map((item) => [item.id, item]));
    for (const id of [...state.kept]) if (!itemById(id)) state.kept.delete(id);
    $("filter-wrap").hidden = state.session.items.length < 8;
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
      state.dirty = true;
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
      state.dirty = true;
      await reloadAfterChange(data);
    } catch (error) {
      if (state.session?.session === session) showError(error);
    }
  }

  function setupReview() {
    const pick = $("pick");
    const sheet = $("sheet");
    const closePick = () => { pick.hidden = true; };
    const showPick = () => {
      const selection = window.getSelection();
      const text = selection && selection.rangeCount ? selection.toString().trim() : "";
      if (!text || text.length > 500 || !sheet.contains(selection.anchorNode)) { closePick(); return; }
      const rect = selection.getRangeAt(0).getBoundingClientRect();
      const host = sheet.parentElement.getBoundingClientRect();
      pick.hidden = false;
      const width = pick.offsetWidth;
      pick.style.left = `${Math.min(Math.max(0, rect.left - host.left), Math.max(0, host.width - width))}px`;
      pick.style.top = `${rect.bottom - host.top + 8}px`;
      pick.dataset.text = text;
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
      }
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closePick();
      if (state.view !== "review" || !event.altKey || $("confirm").open) return;
      if (event.key === "ArrowDown") { event.preventDefault(); stepMark(1); }
      else if (event.key === "ArrowUp") { event.preventDefault(); stepMark(-1); }
    });
    document.addEventListener("mousedown", (event) => { if (!pick.contains(event.target) && !sheet.contains(event.target)) closePick(); });
    $("pick-close").addEventListener("click", closePick);
    $("pick-hide").addEventListener("click", async () => {
      closePick();
      window.getSelection().removeAllRanges();
      await markManual(pick.dataset.text, $("pick-category").value);
    });
    $("prev-mark").addEventListener("click", () => stepMark(-1));
    $("next-mark").addEventListener("click", () => stepMark(1));
    $("filter").addEventListener("input", (event) => { state.filter = event.target.value; renderGroups(); });
    $("manual-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const text = $("manual-text").value.trim();
      if (!text) { $("manual-text").focus(); return; }
      if (await markManual(text, $("manual-category").value)) $("manual-text").value = "";
    });
    for (const radio of document.querySelectorAll('input[name="mode"]')) radio.addEventListener("change", renderMode);
    $("protect").addEventListener("click", protect);
    $("review-back").addEventListener("click", () => go("start"));
  }

  async function protect() {
    const view = state.session;
    const mode = document.querySelector('input[name="mode"]:checked').value;
    const kept = occurrences(view.items.filter((item) => state.kept.has(item.id)));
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
      }), { title: T.protecting(view.name) });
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

  const fact = (text, warning = false) => el("li", { class: warning ? "is-warning" : null }, icon(warning ? "alert" : "check"), el("span", { text }));

  function renderExpiry() {
    if (!state.result || state.result.saved) return;
    const minutes = Math.max(1, Math.ceil((state.result.expires - Date.now()) / 60000));
    $("save-note").textContent = T.left(minutes);
  }

  function openResult(result) {
    const summary = result.summary;
    const pdf = state.session && state.session.format === "pdf";
    closeSession();
    state.result = { download: result.download, name: result.name, expires: Date.now() + RESULT_MS, saved: false };
    $("result-title").textContent = summary.text_only ? T.resultText : T.resultDone;
    $("result-mark").classList.toggle("is-text", Boolean(summary.text_only));
    $("result-lead").textContent = result.name;
    $("result-cats").replaceChildren(...Object.entries(summary.protected)
      .map(([label, count]) => el("li", {}, label, el("b", { text: num(count) }))));
    const facts = [];
    if (!summary.total) facts.push(fact(T.resultNothing));
    if (summary.kept) facts.push(fact(T.resultKept(summary.kept), true));
    if (!summary.text_only && summary.total) facts.push(fact(T.resultVerified));
    if (pdf && !summary.text_only && summary.total) facts.push(fact(T.resultPdf));
    if (summary.metadata_cleared) facts.push(fact(T.resultMeta));
    if (summary.formulas_recalculated) facts.push(fact(T.resultFormulas));
    if (summary.total) facts.push(summary.reversible ? fact(T.resultReversible) : fact(T.resultFinal, true));
    if (summary.text_only) facts.push(fact(T.resultTextOnly, true));
    $("result-list").replaceChildren(...facts);
    $("save-label").textContent = summary.text_only ? T.downloadText : T.download;
    $("save").removeAttribute("aria-busy");
    renderExpiry();

    const changes = summary.changes || { items: [], total: 0 };
    const rows = changes.items.map((item) => el("div", { class: "compare-row" },
      item.where ? el("div", { class: "compare-where", text: item.where }) : null,
      el("div", {}, ...struck(item.before, item.removed)),
      el("div", {}, ...stamped(item.after, pdf && !summary.text_only))));
    $("compare").replaceChildren(...[
      el("div", { class: "compare-head" }, el("span", { text: T.compareBefore }), el("span", { text: T.compareAfter })),
      ...(rows.length ? rows : [el("p", { class: "empty", text: T.compareNone })]),
      changes.total > changes.items.length ? el("p", { class: "more", text: T.compareMore(changes.items.length, changes.total) }) : null,
    ].filter(Boolean));
    $("compare").scrollTop = 0;
    show("result");
    $("save").focus({ preventScroll: true });
  }

  async function saveDownload(id, name, button) {
    if (button) button.setAttribute("aria-busy", "true");
    try {
      let response;
      try {
        response = await fetch(`/api/downloads/${id}`, { headers: { "X-PrivacyGuard-Token": token }, cache: "no-store" });
      } catch {
        connectionLost();
        throw LOST;
      }
      if (!response.ok) throw (await response.json().catch(() => ({}))).error || { title: T.expiredTitle, action: T.expiredAction };
      const url = URL.createObjectURL(await response.blob());
      const link = el("a", { href: url, download: name });
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
      toast(T.saved(name));
      return true;
    } catch (error) {
      showError(error);
      return false;
    } finally {
      if (button) button.removeAttribute("aria-busy");
    }
  }

  // Restore -------------------------------------------------------------------

  async function loadRecords(selected, showChoice = false) {
    try {
      const { records } = await api("GET", "/api/history");
      const active = records.filter((record) => record.active);
      const options = () => active.map((record) => el("option", { value: record.id,
        text: `${record.name || T.untitled} · ${date(record.created, true)}` }));
      const select = $("restore-record");
      select.replaceChildren(...(active.length
        ? [el("option", { value: "", text: T.restoreChoose }), ...options()]
        : [el("option", { value: "", text: T.restoreNoRecords })]));
      select.disabled = !active.length;
      if (selected) select.value = selected;
      else if (active.length === 1) select.value = active[0].id;
      const fileSelect = $("restore-file-record");
      fileSelect.replaceChildren(el("option", { value: "", text: active.length ? T.restoreAutoRecord : T.restoreNoRecords }), ...options());
      fileSelect.disabled = !active.length;
      fileSelect.value = selected || "";
      // A record chosen in «История», or needed after a miss, stays visible next to the drop zone.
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

  async function restoreFile(file) {
    if (!file) return;
    if (!(await confirmDialog(T.restoreConfirmTitle, T.restoreConfirmFile, T.restoreOk))) return;
    const chosen = $("restore-file-record").value;
    try {
      const data = await file.arrayBuffer();
      const headers = { "X-File-Name": encodeURIComponent(file.name) };
      if (chosen) headers["X-Record"] = chosen;
      const result = await job(api("POST", "/api/restore", data, headers), { title: T.restoring(file.name) });
      state.pendingRecord = chosen || null;
      show("restore");
      textMode($("restore-file-pane"), $("restore-text-form"), false, false);
      const notes = [T.restoreFileReady];
      if (result.summary.missing) notes.push(T.restoreMissing(result.summary.missing));
      showRestored(T.restoreDone(result.summary.restored), `${result.name}. ${notes.join(" ")}`, null,
        { icon: "download", label: T.restoreSave, run: (event) => saveDownload(result.download, result.name, event.currentTarget) });
    } catch (error) {
      const missed = Boolean(error && error.code === "RESTORE_NOT_FOUND");
      if (missed) error.action = T.restoreNotFoundAction;
      state.pendingRecord = chosen || null;
      state.showRecords = missed;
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
      const missing = [...text.matchAll(LABEL)].length - result.count;
      showRestored(T.restoreDone(result.count), missing > 0 ? T.restoreMissing(missing) : "", result.text, {
        icon: "copy",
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
      $("history-tools").hidden = !records.length;
      $("history-count").textContent = records.length ? T.historyCount(records.length) : "";
      renderHistory();
    } catch (error) { showError(error); }
  }

  function renderHistory() {
    const target = $("history");
    if (!historyRecords.length) {
      target.replaceChildren(el("div", { class: "records-empty" }, icon("history"), el("p", { text: T.historyEmpty }),
        el("button", { type: "button", class: "button primary", text: T.historyEmptyAction, onclick: () => go("start") })));
      return;
    }
    const query = $("history-filter").value.trim().toLocaleLowerCase("ru-RU");
    const records = historyRecords.filter((record) => !query || (record.name || "").toLocaleLowerCase("ru-RU").includes(query));
    if (!records.length) { target.replaceChildren(el("div", { class: "records-empty" }, el("p", { text: T.historyNoMatch }))); return; }
    target.replaceChildren(...records.map((record) => {
      const name = record.name || T.untitled;
      return el("div", { class: "record" },
        el("span", { class: "format", "aria-hidden": "true", "data-format": record.format, text: FORMAT[record.format] || "" }),
        el("div", {},
          el("div", { class: "record-name", text: name }),
          el("div", { class: "record-meta", text: `${date(record.created, true)} · ${T.historyValues(record.count)}` })),
        el("span", { class: `status${record.active ? "" : " off"}`, text: record.active ? T.historyActive(date(record.expires)) : T.historyExpired }),
        el("div", { class: "record-actions" },
          record.active ? el("button", { type: "button", class: "button small", "aria-label": T.historyRestoreName(name), onclick: async () => {
            state.pendingRecord = record.id;
            await go("restore");
          } }, icon("restore"), T.historyRestore) : null,
          el("button", { type: "button", class: "icon-button quiet danger-text", "aria-label": T.historyDelete(name), title: T.historyDelete(name), onclick: async () => {
            if (!(await confirmDialog(T.historyDeleteTitle, T.historyDeleteText(name), T.historyDeleteOk, true))) return;
            try { await api("DELETE", `/api/history/${record.id}`); toast(T.historyDeleted); loadHistory(); } catch (error) { showError(error); }
          } }, icon("trash"))));
    }));
  }

  async function clearHistory(event) {
    const button = event.currentTarget;
    const records = [...historyRecords];
    if (!records.length) return;
    if (!(await confirmDialog(T.historyClearTitle, T.historyClearText(records.length), T.historyClearOk, true))) return;
    button.setAttribute("aria-busy", "true");
    let removed = 0;
    try {
      for (const record of records) {
        await api("DELETE", `/api/history/${record.id}`);
        removed += 1;
      }
      toast(T.historyCleared(removed));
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

  async function saveTheme(event) {
    const theme = event.target.value;
    applyTheme(theme);
    try {
      state.settings = await api("POST", "/api/settings", { theme });
      toast(T.themeSaved);
    } catch (error) { showError(error); }
  }

  async function selfcheck(event) {
    const button = event.currentTarget;
    const list = $("checks");
    button.setAttribute("aria-busy", "true");
    list.replaceChildren(el("li", { class: "pending", text: T.selfcheckRunning }));
    try {
      const { job: id } = await api("POST", "/api/selfcheck");
      let status;
      do {
        await sleep(400);
        status = await api("GET", `/api/jobs/${id}`);
      } while (status.state === "running");
      if (status.state === "failed") throw status.error;
      list.replaceChildren(...status.result.checks.map((check) => el("li", { class: check.ok ? "" : "bad" },
        icon(check.ok ? "check" : "alert"),
        el("span", {}, check.ok ? null : el("strong", { text: `${T.selfcheckBad}: ` }), check.name),
        el("span", { class: "hint", text: check.ok ? check.detail : check.fix }))));
    } catch (error) { list.replaceChildren(); showError(error); }
    finally { button.removeAttribute("aria-busy"); }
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
    for (const id of ["sheet", "groups", "review-title", "review-warning"]) $(id).replaceChildren();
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
    setInterval(async () => {
      if (state.session && state.view === "review" && Date.now() - state.reviewActivity >= REVIEW_IDLE_MS) {
        if ($("confirm").open) $("confirm").close("cancel");
        showError(T.reviewExpired, "start");
      }
      if (state.result && Date.now() >= state.result.expires) {
        showError({ title: T.expiredTitle, action: T.expiredAction }, "start");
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
      } catch { /* A lost connection is announced by `api`. */ }
    }, 15000);
  }

  async function boot() {
    for (const control of document.querySelectorAll("[data-go]")) {
      control.addEventListener("click", (event) => { event.preventDefault(); go(control.dataset.go); });
    }
    show("start");
    applyTheme(document.documentElement.dataset.theme || "system");
    setupIntake();
    setupReview();
    $("result-again").addEventListener("click", () => go("start"));
    $("save").addEventListener("click", async (event) => {
      const result = state.result;
      if (!result) return;
      if (await saveDownload(result.download, result.name, event.currentTarget) && state.result === result) {
        result.saved = true;
        $("save-note").textContent = T.saved(result.name);
      }
    });
    $("history-filter").addEventListener("input", renderHistory);
    $("history-clear").addEventListener("click", clearHistory);
    for (const radio of document.querySelectorAll('input[name="theme"]')) radio.addEventListener("change", saveTheme);
    $("selfcheck").addEventListener("click", selfcheck);
    startPing();
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", paintTitleBar);
    window.addEventListener("pagehide", closeSession);
    // Reloading would drop the launch token and the open review: keep the window on its page.
    document.addEventListener("keydown", (event) => {
      if (event.key === "F5" || ((event.ctrlKey || event.metaKey) && (event.key === "r" || event.key === "R" || event.key === "к" || event.key === "К"))) event.preventDefault();
    });
    window.addEventListener("beforeunload", (event) => {
      if ((state.view === "review" && state.dirty) || activeJob) event.preventDefault();
    });
    try {
      const status = await api("GET", "/api/status");
      $("version").textContent = T.version(status.version);
      $("about-sandbox").textContent = T.sandbox[status.sandbox] || T.sandbox.none;
      if (!status.ready) renderNotice($("startup"), status.error);
      state.settings = await api("GET", "/api/settings");
      applyTheme(state.settings.theme);
      state.categories = await api("GET", "/api/categories");
      const options = () => state.categories.map((item) => el("option", { value: item.id, text: item.label }));
      for (const id of ["manual-category", "pick-category"]) {
        $(id).replaceChildren(...options());
        $(id).value = "SENSITIVE_OTHER";
      }
    } catch (error) {
      if (!error.lost) renderNotice($("startup"), error);
    }
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
