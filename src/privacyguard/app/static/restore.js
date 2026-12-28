// Return of the original values, and the history of protected documents.
import {
  $, api, confirmDialog, date, el, FORMAT, go, hideError, icon, job, menuButton, num, onLeave, onOpen, renderNotice,
  saveDownload, setupDrop, show, showError, state, t, textMode, toast,
} from "./core.js";

function renderRestoreRights() {
  const org = state.organization;
  const box = $("restore-forbidden");
  const denied = Boolean(org && org.restore && !org.restore.allowed);
  if (denied) renderNotice(box, { title: t("restoreForbiddenTitle"), detail: t("restoreForbiddenDetail") });
  else box.hidden = true;
  $("restore-file-pane").classList.toggle("is-disabled", denied);
}

// A late history response must never replace a newer restoration choice.
let historyRequest = 0;

async function loadRecords(selected, showChoice = false) {
  const request = ++historyRequest;
  for (const id of ["restore-record", "restore-file-record"]) {
    $(id).replaceChildren(el("option", { value: "", text: t("loading") }));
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

export function showRestored(title, note, text, action) {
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

export async function restoreFile(file, confirmed = false) {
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
      { icon: "download", label: t("restoreSave"), run: (event) => saveDownload(event.currentTarget, () => result, result.download) });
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
  if (state.view !== "history") return;
  const request = ++historyRequest;
  historyRecords = [];
  $("history-tools").hidden = true;
  $("history-count").textContent = t("loading");
  $("history").replaceChildren();
  try {
    const data = await api("GET", "/api/history");
    if (request !== historyRequest) return;
    historyRecords = data.records;
    restoreAllowed = data.restore_allowed !== false;
    $("history-tools").hidden = !historyRecords.length;
    renderHistory();
  } catch (error) {
    if (request !== historyRequest) return;
    $("history-count").textContent = "";
    showError(error);
  }
}

function renderHistory() {
  const target = $("history");
  if (!historyRecords.length) {
    $("history-count").textContent = "";
    target.replaceChildren(el("div", { class: "records-empty" }, icon("history"), el("p", { text: t("historyEmpty") }),
      el("button", { type: "button", class: "button primary", text: t("historyEmptyAction"), onclick: () => go("start") })));
    return;
  }
  const query = $("history-filter").value.trim().toLocaleLowerCase(t("locale"));
  const records = historyRecords.filter((record) => !query || (record.name || "").toLocaleLowerCase(t("locale")).includes(query));
  $("history-count").textContent = query ? t("historyMatches", num(records.length), num(historyRecords.length)) : num(records.length);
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
  if (button.hasAttribute("aria-busy")) return;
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

export function setupRestore() {
  const restorePane = $("restore-file-pane"), restoreForm = $("restore-text-form");
  $("restore-text-open").addEventListener("click", () => textMode(restorePane, restoreForm, true));
  $("restore-text-cancel").addEventListener("click", () => { $("restore-text").value = ""; textMode(restorePane, restoreForm, false); });
  restoreForm.addEventListener("submit", restoreText);
  setupDrop($("restore-drop"), $("restore-file"), (files) => files.length && restoreFile(files[0].file));
  $("history-filter").addEventListener("input", renderHistory);
  $("history-clear").addEventListener("click", clearHistory);
}

onOpen.restore = () => {
  renderRestoreRights();
  loadRecords(state.pendingRecord, state.showRecords);
  state.pendingRecord = null;
  state.showRecords = false;
};
onLeave.push(() => {
  historyRequest += 1;
  if (!$("restore-output").hidden) clearRestored();
});
onOpen.history = loadHistory;
