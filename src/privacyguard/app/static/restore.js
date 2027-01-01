// Return of the original values, and the history of protected documents.
import {
  $, api, confirmDialog, date, el, FORMAT, go, hideError, icon, job, MAX_FILE, menuButton, num, once, onLeave, onOpen, readFile,
  renderNotice, saveDownload, setupDrop, show, showError, state, t, textMode, toast,
} from "./core.js";

const denied = () => Boolean(state.organization?.restore && !state.organization.restore.allowed);

function renderRestoreRights() {
  const box = $("restore-forbidden"), pane = $("restore-file-pane");
  if (denied()) {
    renderNotice(box, { title: t("restoreForbiddenTitle"), detail: t("restoreForbiddenDetail") });
    textMode(pane, $("restore-text-form"), false, false);
  } else box.hidden = true;
  pane.inert = denied();
}

// Typed labels or restored values on screen are not replaced by files that arrive on their own.
export const restoreBusy = () => Boolean($("restore-text").value.trim()) || !$("restore-output").hidden;

// A late history response must never replace a newer restoration choice.
let historyRequest = 0;

async function loadRecords(selected, showChoice = false) {
  const request = ++historyRequest;
  for (const id of ["restore-record", "restore-file-record"]) {
    $(id).replaceChildren(el("option", { value: "", text: t("loadingList") }));
    $(id).disabled = true;
  }
  try {
    const { records } = await api("GET", "/api/history");
    if (request !== historyRequest) return;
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
  } catch (error) {
    if (request !== historyRequest) return;
    for (const id of ["restore-record", "restore-file-record"]) $(id).replaceChildren();
    showError(error);
  }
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

// A restored file waits for its download; labels without a key are named.
export function showRestoredFile(result) {
  show("restore");
  textMode($("restore-file-pane"), $("restore-text-form"), false, false);
  const notes = [t("restoreFileReady")];
  if (result.summary.missing) notes.push(t("restoreMissing", result.summary.missing));
  showRestored(t("restoreDone", result.summary.restored), `${result.name}. ${notes.join(" ")}`, null,
    { icon: "download", label: t("restoreSave"), run: (event) => saveDownload(event.currentTarget, () => result, result.download) });
}

export function restoreFiles(entries) {
  if (denied() || !entries.length) return;
  if (entries.length > 1) { showError({ title: t("restoreOneTitle"), action: t("restoreOneAction") }); return; }
  const [{ file }] = entries;
  if (file.size > MAX_FILE) {
    showError({ title: t("tooBigTitle"), detail: t("tooBigDetail") });
    return;
  }
  restoreFile(file);
}

async function restoreFile(file, confirmed = false) {
  if (!confirmed && !(await confirmDialog(t("restoreConfirmTitle"), t("restoreConfirmFile"), t("restoreOk")))) return;
  const chosen = $("restore-file-record").value;
  const source = recordName("restore-file-record");
  const headers = { "X-File-Name": encodeURIComponent(file.name) };
  if (chosen) headers["X-Record"] = chosen;
  if (confirmed) headers["X-Confirm-Record"] = "1";
  try {
    const result = await job(async () => api("POST", "/api/restore", await readFile(file), headers), { title: t("restoring", file.name) });
    state.pendingRecord = chosen || null;
    showRestoredFile(result);
  } catch (error) {
    if (error?.code === "RESTORE_RECORD_UNVERIFIED" && chosen && !confirmed
        && (await confirmDialog(t("restoreUnboundTitle"), t("restoreUnboundText", source), t("restoreOk")))) {
      return restoreFile(file, true);
    }
    const missed = ["RESTORE_NOT_FOUND", "RESTORE_RECORD_MISMATCH"].includes(error?.code);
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

async function copyRestored(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast(t("copied"));
  } catch { showError({ title: t("copyFailedTitle"), action: t("copyFailedAction") }); }
}

// An answer that arrives after the page was left would put original values on a page nobody watches.
let textRequest = 0;
async function restoreText(confirmed) {
  const record = $("restore-record").value;
  const text = $("restore-text").value;
  if (!text.trim()) { showError({ title: t("restoreNeedText") }); $("restore-text").focus(); return; }
  if (!confirmed && !(await confirmDialog(t("restoreConfirmTitle"), t("restoreConfirmText"), t("restoreShow")))) return;
  const request = ++textRequest;
  const button = $("restore-text-form").querySelector("[type=submit]");
  const body = { text, confirm: confirmed };
  if (record) body.record = record;
  let result = null, error = null;
  button.setAttribute("aria-busy", "true");
  try { result = await api("POST", "/api/restore-text", body); } catch (failure) { error = failure; }
  button.removeAttribute("aria-busy");
  if (request !== textRequest) return;
  if (!error) {
    hideError();
    showRestored(t("restoreDone", result.count), result.left > 0 ? t("restoreLeft", result.left) : "", result.text,
      { icon: "copy", label: t("restoreCopy"), run: () => copyRestored(result.text) });
    return;
  }
  if (error.code === "RESTORE_RECORD_UNVERIFIED" && record && !confirmed
      && (await confirmDialog(t("restoreUnboundTitle"), t("restoreUnboundText", recordName("restore-record")), t("restoreShow")))) {
    await restoreText(true);
    return;
  }
  showError(error);
  if (["RESTORE_RECORD_REQUIRED", "RESTORE_RECORD_MISMATCH", "RESTORE_RECORD_UNVERIFIED"].includes(error.code)) $("restore-record").focus();
}

// History -------------------------------------------------------------------

let historyRecords = [];
let historyRows = new Map();
let restoreAllowed = true;

// `next` is the record to return the focus to after a change of the list, or null for the page heading.
async function loadHistory(next) {
  if (state.view !== "history") return;
  const request = ++historyRequest;
  if (next === undefined) {
    historyRecords = [];
    $("history-tools").hidden = true;
    $("history-count").textContent = t("loadingList");
    $("history").replaceChildren();
  }
  try {
    const data = await api("GET", "/api/history");
    if (request !== historyRequest) return;
    historyRecords = data.records;
    restoreAllowed = data.restore_allowed !== false;
    $("history-tools").hidden = !historyRecords.length;
    renderHistory();
    if (next !== undefined) (historyRows.get(next)?.querySelector(".icon-button") || $("history-title")).focus();
  } catch (error) {
    if (request !== historyRequest) return;
    $("history-count").textContent = "";
    showError(error);
  }
}

function renderHistory() {
  historyRows = new Map();
  if (!historyRecords.length) {
    $("history-count").textContent = "";
    $("history").replaceChildren(el("div", { class: "records-empty" }, icon("history"), el("p", { text: t("historyEmpty") }),
      el("button", { type: "button", class: "button primary", text: t("historyEmptyAction"), onclick: () => go("start") })));
    return;
  }
  const org = state.organization;
  const profiles = new Map(((org && org.source !== "built-in" && org.profiles) || []).map((profile) => [profile.id, profile.name]));
  for (const record of historyRecords) historyRows.set(record.id, historyRow(record, profiles.get(record.profile)));
  $("history").replaceChildren(el("div", { class: "records-empty", hidden: true }, el("p", { text: t("historyNoMatch") })),
    ...historyRows.values());
  filterHistory();
}

// Rows are built once; a search only hides them.
function filterHistory() {
  if (!historyRecords.length) return;
  const fold = (text) => text.toLocaleLowerCase(t("locale"));
  const query = fold($("history-filter").value.trim());
  let shown = 0;
  for (const record of historyRecords) {
    const match = !query || fold(record.name || t("untitled")).includes(query);
    historyRows.get(record.id).hidden = !match;
    if (match) shown += 1;
  }
  $("history").querySelector(".records-empty").hidden = shown > 0;
  $("history-count").textContent = query ? t("historyMatches", num(shown), num(historyRecords.length)) : num(shown);
  // «Delete all» means every record, so it is not offered next to a part of them.
  $("history-clear").hidden = Boolean(query);
}

function historyRow(record, profile) {
  const name = record.name || t("untitled");
  const meta = [date(record.created, true), t("historyValues", record.count)];
  if (profile) meta.push(t("historyProfile", profile));
  return el("div", { class: "record" },
    el("span", { class: "format", "aria-hidden": "true", "data-format": record.format, text: FORMAT[record.format] || "" }),
    el("div", {},
      el("div", { class: "record-name", text: name }),
      el("div", { class: "record-meta", text: meta.join(" · ") })),
    el("span", { class: `status${record.active ? "" : " off"}`, text: record.active ? t("historyActive", date(record.expires)) : t(`state_${record.state}`) }),
    el("div", { class: "record-actions" },
      record.active && restoreAllowed ? el("button", { type: "button", class: "button small", "aria-label": t("historyRestoreName", name),
        onclick: () => { state.pendingRecord = record.id; go("restore"); } }, icon("restore"), t("historyRestore")) : null,
      menuButton(t("moreActions", name), [
        record.active ? { label: t("historyRevoke"), icon: "ban", run: () => revokeRecord(record, name) } : null,
        { label: t("historyDelete"), icon: "trash", run: () => deleteRecord(record, name) },
      ].filter(Boolean))));
}

async function revokeRecord(record, name) {
  if (!(await confirmDialog(t("historyRevokeTitle"), t("historyRevokeText", name), t("historyRevokeOk"), true))) return;
  try {
    await api("POST", `/api/history/${record.id}/revoke`);
    toast(t("historyRevoked"));
    await loadHistory(record.id);
  } catch (error) { showError(error); }
}

async function deleteRecord(record, name) {
  if (!(await confirmDialog(t("historyDeleteTitle"), t("historyDeleteText", name), t("historyDeleteOk"), true))) return;
  const visible = historyRecords.filter((entry) => !historyRows.get(entry.id).hidden).map((entry) => entry.id);
  const index = visible.indexOf(record.id);
  try {
    await api("DELETE", `/api/history/${record.id}`);
    toast(t("historyDeleted"));
    await loadHistory(visible[index + 1] ?? visible[index - 1] ?? null);
  } catch (error) { showError(error); }
}

async function clearHistory() {
  const records = [...historyRecords];
  if (!records.length) return;
  if (!(await confirmDialog(t("historyClearTitle"), t("historyClearText", records.length), t("historyClearOk"), true))) return;
  const button = $("history-clear");
  button.setAttribute("aria-busy", "true");
  let removed = 0, failure = null;
  try {
    for (const record of records) {
      await api("DELETE", `/api/history/${record.id}`);
      removed += 1;
    }
  } catch (error) { failure = error; }
  button.removeAttribute("aria-busy");
  await loadHistory(null);
  if (failure) showError(failure);
  else toast(t("historyCleared", removed));
}

export function setupRestore() {
  const pane = $("restore-file-pane"), form = $("restore-text-form");
  $("restore-text-open").addEventListener("click", () => textMode(pane, form, true));
  $("restore-text-cancel").addEventListener("click", () => { $("restore-text").value = ""; textMode(pane, form, false); });
  form.addEventListener("submit", (event) => { event.preventDefault(); once("restore-text", () => restoreText(false)); });
  form.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) form.requestSubmit();
  });
  setupDrop($("restore-drop"), $("restore-file"), restoreFiles);
  $("history-filter").addEventListener("input", filterHistory);
  $("history-clear").addEventListener("click", () => once("history-clear", clearHistory));
}

onOpen.restore = () => {
  renderRestoreRights();
  loadRecords(state.pendingRecord, state.showRecords);
  state.pendingRecord = null;
  state.showRecords = false;
};
onLeave.push(() => {
  historyRequest += 1;
  textRequest += 1;
  if (!$("restore-output").hidden) clearRestored();
});
onOpen.history = () => loadHistory();
