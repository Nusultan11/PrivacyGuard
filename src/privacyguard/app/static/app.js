"use strict";

(() => {
  const token = (() => {
    const fromHash = location.hash.slice(1);
    if (fromHash) {
      sessionStorage.setItem("pg-token", fromHash);
      history.replaceState(null, "", location.pathname);
    }
    return sessionStorage.getItem("pg-token") || "";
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
    for (const child of children) if (child != null) node.append(child);
    return node;
  };

  const state = { session: null, kept: new Set(), categories: [], focusItem: null };
  const plural = (n, one, few, many) => {
    const m10 = n % 10, m100 = n % 100;
    if (m10 === 1 && m100 !== 11) return one;
    if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
    return many;
  };
  const CONFIDENCE = { high: "точно", medium: "вероятно", low: "возможно" };

  // API -----------------------------------------------------------------------

  async function api(method, path, body, headers = {}) {
    const init = { method, headers: { "X-PrivacyGuard-Token": token, ...headers } };
    if (body instanceof Blob || body instanceof ArrayBuffer) init.body = body;
    else if (body !== undefined) {
      init.body = JSON.stringify(body);
      init.headers["Content-Type"] = "application/json";
    }
    let response;
    try {
      response = await fetch(path, init);
    } catch {
      throw { title: "PrivacyGuard закрыт", detail: "Связь с программой потеряна.", action: "Запустите PrivacyGuard снова с рабочего стола." };
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw data.error || { title: "Не удалось выполнить действие", detail: "", action: "Попробуйте ещё раз." };
    return data;
  }

  async function job(start, title) {
    show("progress");
    $("progress-title").textContent = title;
    $("progress-stage").textContent = "Подготовка";
    $("progress-bar").style.width = "2%";
    const { job: id } = await start;
    for (;;) {
      await new Promise((resolve) => setTimeout(resolve, 350));
      const status = await api("GET", `/api/jobs/${id}`);
      $("progress-stage").textContent = status.stage;
      $("progress-bar").style.width = `${Math.max(2, Math.round(status.progress * 100))}%`;
      if (status.state === "done") return status.result;
      if (status.state === "failed") throw status.error;
    }
  }

  // Views ---------------------------------------------------------------------

  let currentView = "start";
  function show(view) {
    currentView = view;
    for (const section of document.querySelectorAll(".view")) section.hidden = section.id !== `view-${view}`;
    const tab = { progress: null, review: "start", result: "start" }[view] ?? view;
    for (const button of document.querySelectorAll(".nav")) {
      button.classList.toggle("is-current", button.dataset.go === tab);
      button.toggleAttribute("aria-current", button.dataset.go === tab);
    }
    hideError();
    if (view === "history") loadHistory();
    if (view === "restore") loadRecords();
  }

  function renderNotice(target, error) {
    target.replaceChildren(...[
      el("h3", { text: error.title || "Не удалось выполнить действие" }),
      error.detail ? el("p", { text: error.detail }) : null,
      error.items && error.items.length ? el("ul", {}, ...error.items.map((item) => el("li", { text: item }))) : null,
      error.action ? el("p", { class: "action", text: error.action }) : null,
    ].filter(Boolean));
    target.hidden = false;
  }
  function showError(error, back) {
    if (back) show(back);
    renderNotice($("error"), error || {});
    $("error").scrollIntoView({ block: "nearest" });
  }
  function hideError() { $("error").hidden = true; }

  function confirmDialog(title, text, ok = "Продолжить") {
    const dialog = $("confirm");
    $("confirm-title").textContent = title;
    $("confirm-text").textContent = text;
    $("confirm-ok").textContent = ok;
    dialog.returnValue = "";
    dialog.showModal();
    return new Promise((resolve) => dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok"), { once: true }));
  }

  // Start ---------------------------------------------------------------------

  async function analyzeFile(file) {
    if (!file) return;
    if (file.size > 16 * 1024 * 1024) {
      showError({ title: "Документ слишком большой", detail: "Предел — 16 МБ.", action: "Разделите документ на несколько частей." }, "start");
      return;
    }
    try {
      const data = await file.arrayBuffer();
      const view = await job(api("POST", "/api/analyze", data, { "X-File-Name": encodeURIComponent(file.name) }), `Проверяем «${file.name}»`);
      await openReview(view);
    } catch (error) {
      showError(error, "start");
    }
  }

  function setupDrop(zone, input, handler) {
    input.addEventListener("change", () => { handler(input.files[0]); input.value = ""; });
    for (const type of ["dragenter", "dragover"]) zone.addEventListener(type, (event) => { event.preventDefault(); zone.classList.add("is-over"); });
    for (const type of ["dragleave", "drop"]) zone.addEventListener(type, () => zone.classList.remove("is-over"));
    zone.addEventListener("drop", (event) => { event.preventDefault(); handler(event.dataTransfer.files[0]); });
  }

  // Review --------------------------------------------------------------------

  async function openReview(view) {
    state.session = view;
    state.kept = new Set();
    $("review-title").textContent = view.name;
    const warning = $("review-warning");
    if (!view.complete) {
      renderNotice(warning, {
        title: "Документ проверен не полностью",
        detail: "Эти части PrivacyGuard не умеет надёжно читать, поэтому не может выдать документ в исходном формате как безопасный:",
        items: view.issues,
        action: "Можно сохранить проверенный текст без форматирования. Нечитаемые части в него не войдут.",
      });
    } else if (view.notes.length) {
      const notes = { ENCODING_CP1251: "Текст прочитан в кодировке Windows-1251.", DELIMITER_GUESSED: "Разделитель столбцов определён по первой строке." };
      renderNotice(warning, { title: "Обратите внимание", items: view.notes.map((note) => notes[note] || note) });
    } else warning.hidden = true;
    const reversible = view.reversible_available;
    const modeNote = $("mode-note");
    for (const radio of document.querySelectorAll('input[name="mode"]')) {
      if (radio.value === "reversible") {
        radio.disabled = !reversible;
        radio.closest(".choice").classList.toggle("is-disabled", !reversible);
        radio.checked = reversible;
      } else radio.checked = !reversible;
    }
    modeNote.hidden = reversible;
    modeNote.textContent = view.format === "pdf"
      ? "В PDF скрытые данные удаляются из файла, поэтому вернуть их нельзя."
      : "Для частично проверенного документа доступно только безвозвратное удаление.";
    $("protect").textContent = view.complete ? "Защитить документ" : "Сохранить проверенный текст";
    renderGroups();
    show("review");
    $("sheet").replaceChildren(el("p", { class: "muted", text: "Загружаем документ…" }));
    try {
      const { elements } = await api("GET", `/api/sessions/${view.session}/preview`);
      renderSheet(elements);
    } catch (error) {
      showError(error);
    }
  }

  function renderSummary() {
    const view = state.session;
    const total = view.items.reduce((sum, item) => sum + item.count, 0);
    const hidden = view.items.filter((item) => !state.kept.has(item.id)).reduce((sum, item) => sum + item.count, 0);
    $("found-title").textContent = total ? `Найдено: ${total}` : "Ничего не найдено";
    $("review-summary").textContent = total
      ? `Будет скрыто ${hidden} ${plural(hidden, "фрагмент", "фрагмента", "фрагментов")} из ${total}.`
      : "Автоматический поиск ничего не нашёл. Просмотрите документ и отметьте вручную то, что нужно скрыть.";
  }

  function renderGroups() {
    const view = state.session;
    const groups = new Map();
    for (const item of view.items) {
      if (!groups.has(item.category)) groups.set(item.category, { label: item.label, items: [] });
      groups.get(item.category).items.push(item);
    }
    const nodes = [];
    for (const [category, group] of groups) {
      const count = group.items.reduce((sum, item) => sum + item.count, 0);
      const lockedAll = group.items.every((item) => item.locked);
      const groupBox = el("input", { type: "checkbox", disabled: lockedAll, "aria-label": `Скрыть все: ${group.label}` });
      const sync = () => {
        const states = group.items.map((item) => !state.kept.has(item.id));
        groupBox.checked = states.every(Boolean);
        groupBox.indeterminate = !groupBox.checked && states.some(Boolean);
      };
      groupBox.addEventListener("change", () => {
        for (const item of group.items) if (!item.locked) groupBox.checked ? state.kept.delete(item.id) : state.kept.add(item.id);
        refreshMarks(); renderGroups();
      });
      const list = el("ul", { class: "values" });
      for (const item of group.items) {
        const box = el("input", { type: "checkbox", checked: !state.kept.has(item.id), disabled: item.locked });
        box.addEventListener("change", () => {
          box.checked ? state.kept.delete(item.id) : state.kept.add(item.id);
          refreshMarks(); sync(); renderSummary();
        });
        const reason = item.source === "column" ? "по столбцу" : item.source === "manual" ? "вручную" : CONFIDENCE[item.confidence];
        const meta = item.locked ? el("span", { class: "lock", text: "скрывается всегда" })
          : el("span", { class: `meta${item.confidence === "low" ? " quality-low" : ""}`,
            text: `${reason}${item.count > 1 ? ` · ×${item.count}` : ""}` });
        const row = el("li", { onmouseenter: () => focusMarks(item.id), onmouseleave: () => focusMarks(null) },
          el("label", {}, box, el("span", { class: "value", text: item.value })), meta);
        if (item.manual) row.append(el("button", { type: "button", class: "button quiet small", text: "Убрать",
          onclick: () => unmark(item.id) }));
        list.append(row);
      }
      nodes.push(el("div", { class: "group" },
        el("div", { class: "group-head" }, el("label", {}, groupBox, el("span", { text: group.label })),
          el("span", { class: "group-count", text: String(count) })), list));
      sync();
      void category;
    }
    if (!nodes.length) nodes.push(el("p", { class: "empty", text: "Пока ничего не отмечено." }));
    $("groups").replaceChildren(...nodes);
    renderSummary();
  }

  function marked(tag, item) {
    const node = el(tag, tag === "p" ? { class: "para" } : {});
    let cursor = 0;
    for (const [start, end, id] of item.marks) {
      if (start < cursor) continue;
      node.append(item.text.slice(cursor, start));
      node.append(el("mark", { "data-item": id, text: item.text.slice(start, end), title: "Нажмите, чтобы найти в списке" }));
      cursor = end;
    }
    node.append(item.text.slice(cursor));
    return node;
  }

  function renderSheet(elements) {
    const sheet = $("sheet");
    const nodes = [];
    let lastWhere = "";
    let grid = null, gridKey = null, gridRow = null, rowNode = null, rowCol = 0;
    for (const item of elements) {
      if (item.table !== undefined) {
        if (gridKey !== item.table) {
          grid = el("tbody");
          nodes.push(el("table", { class: "grid" }, grid));
          gridKey = item.table; gridRow = null;
        }
        if (gridRow !== item.row) {
          rowNode = el("tr", {}, el("th", { text: String(item.row) }));
          grid.append(rowNode);
          gridRow = item.row; rowCol = 0;
        }
        while (++rowCol < item.col) rowNode.append(el("td"));
        rowNode.append(marked("td", item));
        continue;
      }
      gridKey = null;
      if (item.where && item.where !== lastWhere && !item.where.startsWith("Строка")) {
        nodes.push(el("span", { class: "where", text: item.where }));
        lastWhere = item.where;
      }
      const para = marked("p", item);
      if (item.where && item.where.startsWith("Строка")) para.title = item.where;
      nodes.push(para);
    }
    if (elements.length >= 3000) nodes.push(el("p", { class: "more", text: "Показаны первые 3 000 фрагментов. Найденные данные учитываются во всём документе." }));
    if (!elements.length) nodes.push(el("p", { class: "muted", text: "В документе нет текста, который можно проверить." }));
    sheet.replaceChildren(...nodes);
    refreshMarks();
  }

  function refreshMarks() {
    for (const mark of $("sheet").querySelectorAll("mark")) mark.classList.toggle("is-kept", state.kept.has(mark.dataset.item));
  }
  function focusMarks(id) {
    let first = null;
    for (const mark of $("sheet").querySelectorAll("mark")) {
      const on = id !== null && mark.dataset.item === id;
      mark.classList.toggle("is-focus", on);
      if (on && !first) first = mark;
    }
    if (first) first.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  async function markManual(text, category) {
    try {
      const data = await api("POST", `/api/sessions/${state.session.session}/manual`, { text, category });
      hideError();
      state.session = data.session;
      renderGroups();
      const { elements } = await api("GET", `/api/sessions/${state.session.session}/preview`);
      renderSheet(elements);
    } catch (error) {
      showError(error);
    }
  }
  async function unmark(id) {
    try {
      const data = await api("POST", `/api/sessions/${state.session.session}/unmark`, { item: id });
      state.session = data.session;
      state.kept.delete(id);
      renderGroups();
      const { elements } = await api("GET", `/api/sessions/${state.session.session}/preview`);
      renderSheet(elements);
    } catch (error) {
      showError(error);
    }
  }

  function setupPick() {
    const pick = $("pick");
    const sheet = $("sheet");
    sheet.addEventListener("mouseup", () => {
      const selection = window.getSelection();
      const text = selection ? selection.toString().trim() : "";
      if (!text || text.length > 500 || !sheet.contains(selection.anchorNode)) { pick.hidden = true; return; }
      const rect = selection.getRangeAt(0).getBoundingClientRect();
      const host = sheet.parentElement.getBoundingClientRect();
      pick.style.left = `${Math.max(0, rect.left - host.left)}px`;
      pick.style.top = `${rect.bottom - host.top + 8}px`;
      pick.dataset.text = text;
      pick.hidden = false;
    });
    sheet.addEventListener("click", (event) => {
      const mark = event.target.closest("mark");
      if (!mark) return;
      const row = [...$("groups").querySelectorAll("li")].find((li) => li.textContent.includes(mark.textContent));
      if (row) { row.scrollIntoView({ block: "nearest" }); row.querySelector("input")?.focus(); }
    });
    document.addEventListener("mousedown", (event) => { if (!pick.contains(event.target) && !sheet.contains(event.target)) pick.hidden = true; });
    $("pick-hide").addEventListener("click", async () => {
      pick.hidden = true;
      await markManual(pick.dataset.text, $("pick-category").value);
    });
  }

  async function protect() {
    const view = state.session;
    const mode = document.querySelector('input[name="mode"]:checked').value;
    const textOnly = !view.complete;
    try {
      const result = await job(api("POST", `/api/sessions/${view.session}/protect`, {
        kept: [...state.kept], reversible: mode === "reversible", text_only: textOnly,
      }), `Защищаем «${view.name}»`);
      openResult(result);
    } catch (error) {
      showError(error, "review");
    }
  }

  // Result --------------------------------------------------------------------

  function renderProtected(target, lines, pdf) {
    const nodes = [];
    const pattern = /\[[A-ZА-ЯЁ_]+-[0-9]+(?:#[0-9a-f]{4})?\]/g;
    for (const line of lines) {
      const para = el("p", { class: "para" });
      let cursor = 0;
      for (const match of line.matchAll(pattern)) {
        para.append(line.slice(cursor, match.index));
        para.append(pdf ? el("span", { class: "blank", text: match[0] }) : el("span", { class: "stamp", text: match[0] }));
        cursor = match.index + match[0].length;
      }
      para.append(line.slice(cursor));
      nodes.push(para);
    }
    if (!nodes.length) nodes.push(el("p", { class: "muted", text: "В документе нет текста для просмотра." }));
    target.replaceChildren(...nodes);
    target.classList.remove("is-revealing");
    void target.offsetWidth;
    target.classList.add("is-revealing");
  }

  function openResult(result) {
    const summary = result.summary;
    const pdf = state.session && state.session.format === "pdf";
    $("result-title").textContent = summary.text_only ? "Проверенный текст готов" : "Документ защищён";
    $("result-lead").textContent = result.name;
    const facts = [];
    const lower = (label) => (label.length > 1 && label[1] === label[1].toLowerCase() ? label[0].toLowerCase() + label.slice(1) : label);
    const parts = Object.entries(summary.protected).map(([label, count]) => `${lower(label)} — ${count}`);
    facts.push(el("li", { text: summary.total ? `Скрыто ${summary.total} ${plural(summary.total, "фрагмент", "фрагмента", "фрагментов")}: ${parts.join(", ")}.` : "Скрывать было нечего: файл не изменён." }));
    if (summary.kept) facts.push(el("li", { class: "is-warning", text: `Оставлено открытым по вашему выбору: ${summary.kept}.` }));
    if (summary.metadata_cleared) facts.push(el("li", { text: "Удалены сведения об авторе из свойств файла." }));
    if (!summary.text_only && summary.total) facts.push(el("li", { text: "Готовый файл открыт повторно и проверен: исходные значения в нём не найдены." }));
    if (pdf) facts.push(el("li", { text: "В PDF скрытый текст удалён, на его месте пустое место." }));
    facts.push(el("li", summary.reversible
      ? { text: "Метки можно заменить обратно на исходные данные на вкладке «Восстановить»." }
      : { class: "is-warning", text: "Вернуть скрытые данные нельзя." }));
    if (summary.text_only) facts.push(el("li", { class: "is-warning", text: "Сохраняется только текст без форматирования. Непроверенные части в него не вошли." }));
    $("result-list").replaceChildren(...facts);
    const save = $("save");
    save.href = "#";
    save.dataset.download = result.download;
    save.textContent = "Сохранить файл";
    renderProtected($("result-sheet"), summary.preview || [], pdf);
    show("result");
  }

  async function saveDownload(id, name, button) {
    try {
      const response = await fetch(`/api/downloads/${id}`, { headers: { "X-PrivacyGuard-Token": token } });
      if (!response.ok) throw (await response.json()).error;
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = el("a", { href: url, download: name });
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
      if (button) button.textContent = "Сохранено в «Загрузки»";
    } catch (error) {
      showError(error || { title: "Файл больше недоступен", action: "Защитите документ ещё раз." });
    }
  }

  // Restore -------------------------------------------------------------------

  async function loadRecords() {
    try {
      const { records } = await api("GET", "/api/history");
      const active = records.filter((record) => record.active);
      const select = $("restore-record");
      select.replaceChildren(...(active.length ? active.map((record) => el("option", { value: record.id,
        text: `${record.name} — ${new Date(record.created * 1000).toLocaleString("ru-RU")}` }))
        : [el("option", { value: "", text: "Нет документов, которые можно восстановить" })]));
    } catch (error) { showError(error); }
  }

  async function restoreFile(file) {
    if (!file) return;
    const ok = await confirmDialog("Показать исходные данные?", "Метки в файле будут заменены исходными значениями. Сохраняйте восстановленный файл только там, где это безопасно.", "Восстановить");
    if (!ok) return;
    try {
      const data = await file.arrayBuffer();
      const result = await job(api("POST", "/api/restore", data, { "X-File-Name": encodeURIComponent(file.name) }), `Восстанавливаем «${file.name}»`);
      show("restore");
      const output = $("restore-output");
      output.hidden = false;
      $("restore-result").textContent = `Восстановлено значений: ${result.summary.restored}. Файл «${result.name}» готов.`;
      const copy = $("copy");
      copy.textContent = "Сохранить файл";
      copy.onclick = () => saveDownload(result.download, result.name, copy);
    } catch (error) {
      if (error && error.code === "RESTORE_NOT_FOUND") error.action = "Если файл изменяли после защиты, вставьте его текст в поле справа и выберите документ из списка.";
      showError(error, "restore");
    }
  }

  // History -------------------------------------------------------------------

  async function loadHistory() {
    const target = $("history");
    try {
      const { records } = await api("GET", "/api/history");
      if (!records.length) {
        target.replaceChildren(el("p", { class: "empty", text: "Пока нет защищённых документов, которые можно восстановить. Они появятся здесь, если выбрать способ «Заменить метками»." }));
        return;
      }
      const rows = records.map((record) => el("tr", {},
        el("td", { class: "name", text: record.name || "Без названия" }),
        el("td", { text: new Date(record.created * 1000).toLocaleString("ru-RU") }),
        el("td", { text: String(record.count) }),
        el("td", { text: record.active ? `до ${new Date(record.expires * 1000).toLocaleDateString("ru-RU")}` : "истёк срок" }),
        el("td", {}, el("button", { type: "button", class: "button quiet small", text: "Удалить ключи",
          onclick: async () => {
            const ok = await confirmDialog("Удалить ключи восстановления?", `Метки в файле «${record.name}» и его копиях больше нельзя будет заменить исходными данными. Это действие нельзя отменить.`, "Удалить");
            if (!ok) return;
            try { await api("DELETE", `/api/history/${record.id}`); loadHistory(); } catch (error) { showError(error); }
          } }))));
      target.replaceChildren(el("table", { class: "records" },
        el("thead", {}, el("tr", {}, ...["Документ", "Защищён", "Значений", "Можно восстановить", ""].map((text) => el("th", { text })))),
        el("tbody", {}, ...rows)));
    } catch (error) { showError(error); }
  }

  // Help ----------------------------------------------------------------------

  async function selfcheck() {
    const list = $("checks");
    list.replaceChildren(el("li", { text: "Проверяем…" }));
    try {
      const { job: id } = await api("POST", "/api/selfcheck");
      let status;
      do {
        await new Promise((resolve) => setTimeout(resolve, 400));
        status = await api("GET", `/api/jobs/${id}`);
      } while (status.state === "running");
      if (status.state === "failed") throw status.error;
      list.replaceChildren(...status.result.checks.map((check) => el("li", {},
        el("span", { class: check.ok ? "ok" : "bad", text: check.ok ? "Готово: " : "Проблема: " }),
        el("strong", { text: check.name }), el("br"), el("span", { class: "muted", text: check.ok ? check.detail : check.fix }))));
    } catch (error) { list.replaceChildren(); showError(error); }
  }

  // Wiring --------------------------------------------------------------------

  async function boot() {
    for (const button of document.querySelectorAll("[data-go]")) button.addEventListener("click", (event) => { event.preventDefault(); show(button.dataset.go); });
    setupDrop($("drop"), $("file"), analyzeFile);
    setupDrop($("restore-drop"), $("restore-file"), restoreFile);
    setupPick();
    $("text-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const text = $("text-input").value;
      if (!text.trim()) return;
      try {
        await openReview(await job(api("POST", "/api/analyze-text", { text }), "Проверяем текст"));
      } catch (error) { showError(error, "start"); }
    });
    $("manual-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const text = $("manual-text").value.trim();
      if (!text) return;
      await markManual(text, $("manual-category").value);
      $("manual-text").value = "";
    });
    $("protect").addEventListener("click", protect);
    $("save").addEventListener("click", (event) => { event.preventDefault(); saveDownload(event.currentTarget.dataset.download, $("result-lead").textContent, event.currentTarget); });
    $("restore-text-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const record = $("restore-record").value;
      const text = $("restore-text").value;
      if (!record || !text.trim()) return;
      const ok = await confirmDialog("Показать исходные данные?", "Метки будут заменены исходными значениями прямо на экране.", "Показать");
      if (!ok) return;
      try {
        const result = await api("POST", "/api/restore-text", { text, record });
        $("restore-output").hidden = false;
        $("restore-result").textContent = result.text;
        const copy = $("copy");
        copy.textContent = "Копировать";
        copy.onclick = async () => { await navigator.clipboard.writeText(result.text); copy.textContent = "Скопировано"; };
      } catch (error) { showError(error, "restore"); }
    });
    $("selfcheck").addEventListener("click", selfcheck);
    setInterval(() => api("POST", "/api/ping").catch(() => {}), 15000);
    window.addEventListener("beforeunload", () => {
      if (state.session) navigator.sendBeacon && fetch(`/api/sessions/${state.session.session}/close`, { method: "POST", keepalive: true, headers: { "X-PrivacyGuard-Token": token } });
    });
    try {
      const status = await api("GET", "/api/status");
      $("version").textContent = `PrivacyGuard ${status.version}`;
      if (!status.ready) renderNotice($("startup"), status.error);
      state.categories = await api("GET", "/api/categories");
      const options = () => state.categories.map((item) => el("option", { value: item.id, text: item.label }));
      $("manual-category").replaceChildren(...options());
      $("pick-category").replaceChildren(...options());
      $("manual-category").value = "SENSITIVE_OTHER";
      $("pick-category").value = "SENSITIVE_OTHER";
    } catch (error) {
      renderNotice($("startup"), error);
    }
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
