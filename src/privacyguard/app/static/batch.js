// Batch list: many files or a folder, checked or protected in one queue.
import {
  $, api, categoryLabel, confirmDialog, el, FORMAT, go, icon, job, lang, localizedError, MAX_FILE, num, once,
  onOpen, readFile, RESULT_MS, saveDownload, setText, setupDrop, show, showError, state, SUPPORTED, t, toast,
} from "./core.js";
import { openReview } from "./review.js";

const POLL_MS = 700, LOST_MS = 2000, UNREAD_SHOWN = 10;

// Files on their way to the program. New files join the same queue.
let adding = null;
let timer = 0;

const running = () => state.batch?.state === "running";
const outputs = () => (state.batch ? state.batch.items.filter((item) => item.download) : []);
// What closing the window would lose: work in progress and results the browser was never asked to save.
export const batchAtRisk = () => running() || Boolean(adding) || outputs().some((item) => !state.batchTaken.has(item.id));

// Every answer about the list goes through here: it is shown and, while files are processed, polled.
function adopt(snapshot) {
  const finished = running() && snapshot?.id === state.batch.id && snapshot.state !== "running";
  state.batch = snapshot;
  clearTimeout(timer);
  // An idle list expires on the server; the last check tells the person instead of a failing button.
  if (snapshot) timer = setTimeout(pollBatch, running() ? POLL_MS : RESULT_MS + 1000);
  if (state.view === "batch") renderBatch();
  else if (finished) toast(t("batchFinished"));
  renderReturn();
}

function dropBatch() {
  state.batchSelected.clear();
  state.batchTaken.clear();
  adopt(null);
}

async function pollBatch() {
  clearTimeout(timer);
  const asked = state.batch;
  if (!asked) return;
  try {
    const snapshot = await api("GET", `/api/batch/${asked.id}`);
    if (state.batch === asked) adopt(snapshot);
  } catch (error) {
    if (state.batch !== asked) return;
    // Without an answer the list stays: the program may reply again.
    if (error?.lost) { timer = setTimeout(pollBatch, LOST_MS); return; }
    dropBatch();
    if (state.view === "batch") showError(error);
  }
}

// A list handed over by Explorer replaces the one in the window.
export function replaceBatch(snapshot) {
  const old = state.batch;
  if (old && old.id !== snapshot.id) api("DELETE", `/api/batch/${old.id}`).catch(() => { /* It expires by itself. */ });
  state.batchFilter = "all";
  dropBatch();
  adopt(snapshot);
}

// The list that takes the files. A list that was closed or replaced while the program answered stays so.
async function ensureBatch() {
  const asked = state.batch;
  if (asked) {
    try {
      const snapshot = await api("GET", `/api/batch/${asked.id}`);
      if (state.batch?.id === asked.id) state.batch = snapshot;
      return asked.id;
    } catch (error) {
      if (error?.lost) throw error;
      if (state.batch?.id !== asked.id) return asked.id;
      dropBatch();
    }
  }
  const mode = document.querySelector('input[name="batch-mode"]:checked').value;
  const created = await api("POST", "/api/batch", { mode, reversible: $("batch-reversible").checked });
  if (state.batch) api("DELETE", `/api/batch/${created.id}`).catch(() => { /* It expires by itself. */ });
  else state.batch = created;
  return created.id;
}

// An unsupported or too large file stays in the list and the report with its reason (PG-QA-18).
async function send(run, { file, path }) {
  const headers = { "X-File-Name": encodeURIComponent(file.name), "X-Relative-Path": encodeURIComponent(path) };
  if (!SUPPORTED.test(file.name) || file.size > MAX_FILE) {
    headers["X-Skip-Reason"] = SUPPORTED.test(file.name) ? "size" : "type";
    await api("POST", `/api/batch/${run.id}/skipped`, undefined, headers);
    run.skipped += 1;
    return;
  }
  let data;
  try { data = await readFile(file); } catch { run.unread.push(file.name); return; }
  await api("POST", `/api/batch/${run.id}/files`, data, headers);
  run.added += 1;
}

export async function addToBatch(entries, open) {
  // Office lock files (~$name.docx) are not documents.
  const files = entries.filter((entry) => !entry.file.name.startsWith("~$"));
  if (!files.length) { showError({ title: t("noFilesTitle"), action: t("noFilesAction") }); return; }
  if (open) show("batch");
  if (running()) { showError({ title: t("batchBusyTitle"), action: t("batchBusyAction") }); return; }
  if (adding) {
    adding.queue.push(...files);
    adding.total += files.length;
    renderBatch();
    return;
  }
  const run = adding = { id: null, queue: [...files], done: 0, total: files.length, added: 0, skipped: 0, unread: [] };
  renderBatch();
  let failure = null;
  try {
    run.id = await ensureBatch();
    while (run.queue.length && state.batch?.id === run.id) {
      await send(run, run.queue[0]);
      run.queue.shift();
      run.done += 1;
      renderProgress();
    }
  } catch (error) { failure = error; }
  adding = null;
  if (run.id && state.batch?.id !== run.id) { renderBatch(); return; } // The list was closed meanwhile.
  await pollBatch();
  renderBatch();
  const left = run.queue.length;
  if (failure) {
    showError(failure.title && left ? { ...failure, items: [t("batchNotAdded", left)] } : failure);
  } else if (run.unread.length) {
    const more = run.unread.length - UNREAD_SHOWN;
    showError({ title: t("unreadTitle"), action: t("unreadableAction"),
      items: [...run.unread.slice(0, UNREAD_SHOWN), ...(more > 0 ? [t("moreItems", more)] : [])] });
  }
  if (run.added || run.skipped) {
    toast([t("batchAdded", run.added), run.skipped ? t("batchSkipped", run.skipped) : ""].filter(Boolean).join(" · "));
  }
}

// The list -------------------------------------------------------------------------------

const count = (...statuses) => (state.batch ? state.batch.items.filter((item) => statuses.includes(item.status)).length : 0);

function renderProgress() {
  const batch = state.batch;
  const box = $("batch-progress");
  box.hidden = !adding && !running();
  if (box.hidden) return;
  const share = adding ? adding.done / adding.total : batch.progress;
  const percent = Math.round(share * 100);
  $("batch-bar").style.width = `${Math.max(2, percent)}%`;
  box.querySelector(".meter").setAttribute("aria-valuenow", String(percent));
  const current = adding ? null : batch.items.find((item) => item.id === batch.current);
  setText($("batch-progress-text"), adding ? t("batchAdding", adding.done, adding.total)
    : [t("batchProgress", batch.finished, batch.total), current ? t("batchCurrent", current.name) : ""].filter(Boolean).join(" · "));
}

// The start page keeps the way back to an open list.
export function renderReturn() {
  const batch = state.batch;
  const button = $("batch-return");
  button.hidden = !batch || !batch.items.length;
  if (!button.hidden) {
    setText($("batch-return-text"), [t("backToBatch"), running() ? t("batchProgress", batch.finished, batch.total)
      : t("batchCount", batch.items.length)].join(" · "));
  }
}

function renderPanel(items) {
  const batch = state.batch;
  const busy = running() || Boolean(adding);
  const inspect = Boolean(batch && batch.mode === "inspect");
  const queued = count("queued"), retry = count("failed", "cancelled"), ready = outputs().length;
  const inspected = inspect ? count("inspected") : 0;
  $("batch-count").textContent = items.length ? t("batchCount", items.length) : "";
  if (batch && !configuring) {
    for (const radio of document.querySelectorAll('input[name="batch-mode"]')) radio.checked = radio.value === batch.mode;
    $("batch-reversible").checked = batch.reversible;
  }
  // What to do is chosen before a start. With finished files in the list it stays as it was: another
  // mode would discard their results.
  $("batch-setup").hidden = busy || !queued;
  $("batch-mode").hidden = ready > 0 || inspected > 0;
  $("batch-reversible-line").hidden = inspect;
  $("batch-start").hidden = busy || !queued;
  $("batch-protect").hidden = busy || queued > 0 || !inspected;
  $("batch-cancel").hidden = !running();
  $("batch-retry").hidden = busy || !retry;
  $("batch-export").hidden = busy || !ready;
  $("batch-export").classList.toggle("primary", !queued);
  $("batch-add").disabled = running();
  $("batch-clear").hidden = !batch;
  $("batch-note").hidden = !items.length;
  $("batch-panel").hidden = !items.length && !adding;
  renderProgress();
  const summary = $("batch-summary");
  summary.hidden = busy || !(ready + inspected + count("failed"));
  if (summary.hidden) return;
  if (inspect) {
    const found = items.reduce((sum, item) => sum + ((item.summary && item.summary.findings) || 0), 0);
    const partial = items.filter((item) => item.summary && !item.summary.complete).length;
    setText(summary, t("batchInspectSummary", inspected, found, partial));
  } else setText(summary, t("batchSummary", count("done"), count("text"), count("failed", "rejected")));
}

let filtersShown = "";
function renderFilters(items) {
  const statuses = [...new Set(items.map((item) => item.status))];
  if (state.batchFilter !== "all" && !statuses.includes(state.batchFilter)) state.batchFilter = "all";
  const shown = JSON.stringify([lang, state.batchFilter, ...statuses.map((status) => [status, count(status)])]);
  if (shown === filtersShown) return;
  filtersShown = shown;
  const box = $("batch-filter");
  const focused = box.contains(document.activeElement) ? document.activeElement.dataset.status : null;
  box.replaceChildren(...(statuses.length > 1 ? ["all", ...statuses] : []).map((status) => el("button", {
    type: "button", class: "filter", "data-status": status, "aria-pressed": String(state.batchFilter === status),
    onclick: () => { state.batchFilter = status; renderBatch(); } },
  status === "all" ? t("filterAll") : t(`status_${status}`), " ", el("b", { class: "num", text: num(status === "all" ? items.length : count(status)) }))));
  if (focused) (box.querySelector(`[data-status="${CSS.escape(focused)}"]`) || box.querySelector("button") || $("batch-all")).focus();
}

const TONE = { failed: "bad", rejected: "bad", text: "warn", duplicate: "off", queued: "off", cancelled: "off", running: "busy" };

function itemRow(item, canReview) {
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
    details.push(Object.entries(s.categories).map(([category, found]) => `${categoryLabel(category)} ${num(found)}`).join(", "));
  }
  return el("div", { class: "record", role: "listitem", "data-id": item.id },
    el("input", { type: "checkbox", class: "batch-pick", "aria-label": t("batchSelectName", item.name),
      onchange: (event) => {
        event.target.checked ? state.batchSelected.add(item.id) : state.batchSelected.delete(item.id);
        renderSelection();
      } }),
    el("span", { class: "format", "aria-hidden": "true", "data-format": extension, text: FORMAT[extension] || "" }),
    el("div", {},
      el("div", { class: "record-name", text: item.reference + " · " + item.name }),
      el("div", { class: "record-meta", text: [item.folder, details.join(" · ")].filter(Boolean).join(" — ") })),
    el("span", { class: `status ${TONE[item.status] || ""}`, text: t(`status_${item.status}`) }),
    el("div", { class: "record-actions" },
      canReview ? el("button", { type: "button", class: "button quiet small", "aria-label": t("batchReviewName", item.name),
        onclick: () => reviewBatchItem(item) }, t("batchReview")) : null,
      item.download ? el("button", { type: "button", class: "icon-button quiet", "aria-label": t("batchDownloadName", item.name),
        title: t("batchDownloadName", item.name), onclick: (event) => downloadBatchItem(item, event.currentTarget) }, icon("download")) : null));
}

// A row is built again only when what it shows has changed: the list is refreshed several times a second.
let rows = new Map();
function renderRows(items) {
  const list = $("batch-list");
  const active = document.activeElement;
  const focusedRow = active.closest("#batch-list .record");
  const fixed = running() || Boolean(adding) || state.batch.mode !== "protect";
  const kept = new Map();
  for (const item of items) {
    const canReview = !fixed && ["done", "text", "failed", "cancelled"].includes(item.status);
    const key = JSON.stringify([lang, canReview, item]);
    const old = rows.get(item.id);
    const row = old && old.key === key ? old : { key, node: itemRow(item, canReview) };
    row.node.querySelector(".batch-pick").checked = state.batchSelected.has(item.id);
    kept.set(item.id, row);
  }
  rows = kept;
  const nodes = [...kept.values()].map((row) => row.node);
  if (nodes.length !== list.children.length || nodes.some((node, index) => list.children[index] !== node)) list.replaceChildren(...nodes);
  if (focusedRow && document.activeElement !== active) {
    const row = list.querySelector(`[data-id="${CSS.escape(focusedRow.dataset.id)}"]`);
    const selector = active.matches("input") ? "input" : active.matches(".icon-button") ? ".icon-button" : ".button";
    (row?.querySelector(selector) || row?.querySelector("input") || $("batch-all")).focus();
  }
}

const visibleItems = () => (state.batch ? state.batch.items : [])
  .filter((item) => state.batchFilter === "all" || item.status === state.batchFilter);

export function renderBatch() {
  const items = state.batch ? state.batch.items : [];
  const list = $("batch-list");
  renderPanel(items);
  renderFilters(items);
  // Selection for removal keeps only files still in the list.
  const present = new Set(items.map((item) => item.id));
  for (const id of [...state.batchSelected]) if (!present.has(id)) state.batchSelected.delete(id);
  $("batch-select").hidden = !items.length;
  list.hidden = !items.length && Boolean(adding);
  if (items.length) {
    list.setAttribute("role", "list");
    renderRows(visibleItems());
    renderSelection();
    return;
  }
  rows = new Map();
  list.removeAttribute("role");
  list.replaceChildren(el("div", { class: "records-empty" }, icon("folder"), el("p", { text: t("batchEmpty") }),
    el("button", { type: "button", class: "button primary", text: t("addFiles"), onclick: () => $("batch-file").click() })));
}

function renderSelection() {
  const visible = visibleItems();
  const all = $("batch-all");
  const chosen = visible.filter((item) => state.batchSelected.has(item.id)).length;
  all.checked = visible.length > 0 && chosen === visible.length;
  all.indeterminate = chosen > 0 && chosen < visible.length;
  setText($("batch-selected"), t("batchSelected", state.batchSelected.size));
  $("batch-remove").hidden = !state.batchSelected.size;
}

// Actions ----------------------------------------------------------------------------------

// A change of the list by the person. An answer about a list that was closed meanwhile is dropped.
async function change(path, body) {
  const { id } = state.batch;
  const snapshot = await api("POST", `/api/batch/${id}/${path}`, body);
  if (state.batch?.id === id) adopt(snapshot);
}

export async function startBatch(retry) {
  await configuring;
  const batch = state.batch;
  if (!batch) return;
  if (!retry && batch.mode === "protect"
      && !(await confirmDialog(t("batchStartTitle", count("queued")), t("batchStartText"), t("batchStart")))) return;
  try { await change(retry ? "retry" : "start"); } catch (error) { showError(error); }
}

// After a check of the files the same list is protected: the check keeps no results to lose.
async function protectInspected() {
  const files = count("inspected", "failed", "cancelled");
  if (!(await confirmDialog(t("batchStartTitle", files), t("batchStartText"), t("batchProtect")))) return;
  try {
    await change("configure", { mode: "protect", reversible: $("batch-reversible").checked });
    await change("start");
  } catch (error) { showError(error); }
}

// The mode and the protection choice apply to a list until it starts. A start waits for the last choice.
let configuring = null;
function configureBatch() {
  if (!state.batch || running()) return;
  const mode = document.querySelector('input[name="batch-mode"]:checked').value;
  const reversible = $("batch-reversible").checked;
  const previous = configuring;
  const current = configuring = (async () => {
    await previous;
    let failure = null;
    try { await change("configure", { mode, reversible }); } catch (error) { failure = error; }
    if (configuring !== current) return;
    configuring = null;
    renderBatch(); // After a failure the controls show what the list will really do.
    if (failure) showError(failure);
  })();
}

async function reviewBatchItem(item) {
  const { id } = state.batch;
  try {
    const view = await job(() => api("POST", `/api/batch/${id}/items/${item.id}/review`),
      { title: t("checkingFile", item.name), cancellable: true });
    await openReview(view);
  } catch (error) { showError(error, "batch"); }
}

async function downloadBatchItem(item, button) {
  const { id } = state.batch;
  const outcome = await saveDownload(button, () => api("POST", `/api/batch/${id}/items/${item.id}/download`), item.id);
  if (outcome === "downloadRequested") state.batchTaken.add(item.id);
}

async function exportBatch(event) {
  const { id } = state.batch;
  const ready = outputs();
  const outcome = await saveDownload(event.currentTarget, () => api("POST", `/api/batch/${id}/export`));
  if (outcome === "downloadRequested") for (const item of ready) state.batchTaken.add(item.id);
}

async function removeSelected() {
  const ids = [...state.batchSelected];
  if (!state.batch || !ids.length
      || !(await confirmDialog(t("batchRemoveTitle", ids.length), t("batchRemoveText"), t("batchRemoveOk")))) return;
  try {
    await change("remove", { items: ids });
    state.batchSelected.clear();
    renderSelection();
    toast(t("batchRemoved", ids.length));
  } catch (error) { showError(error); return; }
  // The button hides with the selection: the keyboard continues from the list.
  (state.batch?.items.length ? $("batch-all") : $("batch-add")).focus();
}

async function closeBatch() {
  if (!state.batch || !(await confirmDialog(t("batchClearTitle"), t("batchClearText"), t("batchClearOk"), true))) return;
  const { id } = state.batch;
  try {
    await api("DELETE", `/api/batch/${id}`);
    if (state.batch?.id !== id) return;
    dropBatch();
    if (state.view === "batch") $("batch-add").focus();
  } catch (error) { showError(error); }
}

export function setupBatch() {
  const act = (id, run) => $(id).addEventListener("click", () => once(id, run));
  $("batch-add").addEventListener("click", () => $("batch-file").click());
  // More files can be dropped anywhere on the batch view.
  setupDrop($("batch-list"), $("batch-file"), (files) => addToBatch(files, false));
  $("batch-all").addEventListener("change", (event) => {
    for (const item of visibleItems()) {
      event.currentTarget.checked ? state.batchSelected.add(item.id) : state.batchSelected.delete(item.id);
    }
    renderBatch();
  });
  act("batch-remove", removeSelected);
  act("batch-start", () => startBatch(false));
  act("batch-protect", protectInspected);
  act("batch-retry", () => startBatch(true));
  act("batch-cancel", async () => {
    try { await api("POST", `/api/batch/${state.batch.id}/cancel`); } catch (error) { showError(error); }
  });
  act("batch-clear", closeBatch);
  $("batch-export").addEventListener("click", exportBatch);
  for (const radio of document.querySelectorAll('input[name="batch-mode"]')) radio.addEventListener("change", configureBatch);
  $("batch-reversible").addEventListener("change", configureBatch);
  for (const id of ["batch-return", "result-batch"]) $(id).addEventListener("click", () => go("batch"));
}

onOpen.batch = () => {
  renderBatch();
  pollBatch();
};
onOpen.start = renderReturn;
