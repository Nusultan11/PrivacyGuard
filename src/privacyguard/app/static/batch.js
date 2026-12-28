// Batch list: many files or a folder, checked or protected in one queue.
import {
  $, api, categoryLabel, confirmDialog, droppedFiles, el, FORMAT, go, icon, job, localizedError, MAX_FILE, num,
  onOpen, pickedFiles, saveDownload, show, showError, state, SUPPORTED, t, toast,
} from "./core.js";
import { openReview } from "./review.js";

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

export async function addToBatch(entries, open) {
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

export function renderBatch() {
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
  const active = document.activeElement;
  const filterFocus = $("batch-filter").contains(active);
  const rowFocus = active.closest("#batch-list .record");
  const statuses = [...new Set(items.map((item) => item.status))];
  if (state.batchFilter !== "all" && !statuses.includes(state.batchFilter)) state.batchFilter = "all";
  $("batch-filter").replaceChildren(...(statuses.length > 1 ? ["all", ...statuses] : []).map((status) => el("button", {
    type: "button", class: "filter", "data-status": status, "aria-pressed": String(state.batchFilter === status),
    onclick: () => { state.batchFilter = status; renderBatch(); } },
  status === "all" ? t("filterAll") : t(`status_${status}`), " ", el("b", { class: "num", text: num(status === "all" ? items.length : count(status)) }))));
  if (filterFocus) {
    const filters = $("batch-filter");
    (filters.querySelector(`[data-status="${CSS.escape(active.dataset.status)}"]`) ||
      filters.querySelector("button") || $("batch-all")).focus();
  }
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
    return el("div", { class: "record", "data-id": item.id }, pick,
      el("span", { class: "format", "aria-hidden": "true", "data-format": extension, text: FORMAT[extension] || "" }),
      el("div", {},
        el("div", { class: "record-name", text: item.reference + " · " + item.name }),
        el("div", { class: "record-meta", text: [item.folder, details.join(" · ")].filter(Boolean).join(" — ") })),
      el("span", { class: `status ${{ failed: "bad", rejected: "bad", text: "warn", duplicate: "off", queued: "off", cancelled: "off", running: "busy" }[item.status] || ""}`,
        text: t(`status_${item.status}`) }),
      el("div", { class: "record-actions" },
        canReview ? el("button", { type: "button", class: "button quiet small", "aria-label": t("batchReviewName", item.name),
          onclick: () => reviewBatchItem(item) }, t("batchReview")) : null,
        item.download ? el("button", { type: "button", class: "icon-button quiet", "aria-label": t("batchDownloadName", item.name),
          title: t("batchDownloadName", item.name), onclick: (event) => downloadBatchItem(item, event.currentTarget) }, icon("download")) : null));
  }));
  if (rowFocus) {
    const row = list.querySelector(`[data-id="${CSS.escape(rowFocus.dataset.id)}"]`);
    const selector = active.matches("input") ? "input" : active.matches(".icon-button") ? ".icon-button" : ".button";
    (row?.querySelector(selector) || row?.querySelector("input") || $("batch-all")).focus();
  }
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
  const previous = state.batch;
  if (!previous) return;
  try {
    const snapshot = await api("GET", `/api/batch/${previous.id}`);
    if (state.batch !== previous) return;
    state.batch = snapshot;
  } catch (error) {
    if (state.batch !== previous) return;
    state.batch = null;
    if (state.view === "batch") showError(error);
    renderBatch();
    return;
  }
  if (state.view === "batch") renderBatch();
  if (state.batch.state === "running") batchTimer = setTimeout(pollBatch, 700);
}

export async function startBatch(retry) {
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

function downloadBatchItem(item, button) {
  return saveDownload(button, () => api("POST", `/api/batch/${state.batch.id}/items/${item.id}/download`), item.id);
}

export function setupBatch() {
  $("batch-add").addEventListener("click", () => $("batch-file").click());
  $("batch-file").addEventListener("change", (event) => addToBatch(pickedFiles(event.currentTarget), false));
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
  $("batch-export").addEventListener("click", (event) =>
    saveDownload(event.currentTarget, () => api("POST", `/api/batch/${state.batch.id}/export`)));
  $("batch-clear").addEventListener("click", async () => {
    if (!state.batch || !(await confirmDialog(t("batchClearTitle"), t("batchClearText"), t("batchClearOk"), true))) return;
    const id = state.batch.id;
    try {
      await api("DELETE", `/api/batch/${id}`);
      if (state.batch?.id !== id) return;
      clearTimeout(batchTimer);
      state.batch = null;
      renderBatch();
      if (state.view === "batch") $("batch-add").focus();
    } catch (error) { showError(error); }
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

onOpen.batch = renderBatch;
