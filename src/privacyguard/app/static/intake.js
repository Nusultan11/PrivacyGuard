// Documents enter here: one file, many files, a folder, pasted text or files handed over by Explorer.
import {
  $, activeJob, api, confirmDialog, job, leaving, loadOrganization, MAX_FILE, mayLeave, once, pickedFiles, readFile, setupDrop,
  show, showError, state, t, textMode, toast,
} from "./core.js";
import { openReview } from "./review.js";
import { addToBatch, batchAtRisk, replaceBatch, startBatch } from "./batch.js";
import { restoreBusy, restoreFiles, showRestoredFile } from "./restore.js";

// One file opens for review; several files or a folder go to the batch list.
function takeFiles(entries) {
  if (entries.length === 1 && !entries[0].path.includes("/")) return analyzeFile(entries[0].file);
  return addToBatch(entries, true);
}

async function analyzeFile(file) {
  if (file.size > MAX_FILE) {
    showError({ title: t("tooBigTitle"), detail: t("tooBigDetail"), action: t("tooBigAction") }, "start");
    return;
  }
  try {
    const view = await job(async () =>
      api("POST", "/api/analyze", await readFile(file), { "X-File-Name": encodeURIComponent(file.name) }),
    { title: t("checkingFile", file.name), cancellable: true });
    await openReview(view);
  } catch (error) { showError(error, "start"); }
}

async function analyzeText(event) {
  event.preventDefault();
  const input = $("text-input");
  const text = input.value;
  if (!text.trim()) { input.focus(); return; }
  try {
    const view = await job(() => api("POST", "/api/analyze-text", { text }), { title: t("checkingText"), cancellable: true });
    input.value = "";
    textMode($("start-file"), $("text-form"), false, false);
    view.pasted = true;
    await openReview(view);
  } catch (error) { showError(error, "start"); }
}

// Pasted text joins what is already typed: nothing the person wrote is replaced.
function pasteInto(input, pane, form, text) {
  input.value = input.value.trim() ? `${input.value}\n${text}` : text;
  textMode(pane, form, true);
}

// Explorer intake ------------------------------------------------------------------------
// Files handed over while the window is open. They open by themselves only when nothing is at stake; otherwise
// a line under the top bar offers them, and the person decides when to leave the current work.

const declined = new Set();
let waiting = [];
let checking = false;

const FREE = {
  start: () => !$("text-input").value.trim(),
  restore: () => !restoreBusy(),
  result: () => !leaving.result(),
  batch: () => !state.batch,
  history: () => true, settings: () => true, help: () => true,
};
const replacesList = (entry) => entry.kind === "batch" && (Boolean(state.batch?.items.length) || batchAtRisk());
const opensByItself = (entry) => Boolean(FREE[state.view]?.()) && !replacesList(entry);

// `count` is the number of entries the last ping reported.
export async function checkIntake(count) {
  if (checking || activeJob || $("confirm").open || (!count && !waiting.length)) return;
  checking = true;
  try {
    const { entries } = await api("GET", "/api/intake");
    waiting = entries.filter((entry) => !declined.has(entry.id));
    if (waiting.length && !activeJob && !$("confirm").open && opensByItself(waiting[0])) await openIntake(waiting.shift());
  } catch { /* Announced by `api`; the next ping asks again. */ } finally { checking = false; }
  const box = $("waiting");
  if (box.hidden && waiting.length) toast(t("intakeWaiting"));
  box.hidden = !waiting.length;
}

async function openWaiting() {
  const entry = waiting[0];
  if (!entry) return;
  if (activeJob) { toast(t("waitJob")); return; }
  if (!(await mayLeave())) return;
  if (replacesList(entry) && !(await confirmDialog(t("replaceBatchTitle"), t("replaceBatchText"), t("intakeOpen"), true))) return;
  waiting.shift();
  $("waiting").hidden = !waiting.length;
  await openIntake(entry);
}

async function openIntake(entry) {
  const open = () => api("POST", `/api/intake/${entry.id}/open`);
  const received = () => toast([t("intakeOpened"), entry.skipped ? t("batchSkipped", entry.skipped) : ""].filter(Boolean).join(" · "));
  try {
    if (entry.kind === "batch") {
      const { batch } = await open();
      replaceBatch(batch);
      show("batch");
      received();
      if (batch.mode === "inspect") await startBatch(true);
    } else if (entry.kind === "single") {
      const view = await job(open, { title: t("checkingFile", entry.name), cancellable: true });
      await openReview(view);
      received();
    } else {
      // Nothing is restored before the person agrees.
      if (!(await confirmDialog(t("restoreConfirmTitle"), t("restoreConfirmFile"), t("restoreOk")))) { declined.add(entry.id); return; }
      showRestoredFile(await job(open, { title: t("restoring", entry.name) }));
    }
  } catch (error) { showError(error, entry.kind === "restore" ? "restore" : "start"); }
}

export function setupIntake() {
  const pane = $("start-file"), form = $("text-form");
  $("text-open").addEventListener("click", () => textMode(pane, form, true));
  $("text-cancel").addEventListener("click", () => { $("text-input").value = ""; textMode(pane, form, false); });
  form.addEventListener("submit", analyzeText);
  form.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) form.requestSubmit();
  });
  setupDrop($("drop"), $("file"), takeFiles);
  $("folder").addEventListener("change", (event) => addToBatch(pickedFiles(event.currentTarget), true));
  $("waiting-open").addEventListener("click", () => once("waiting", openWaiting));

  // Ctrl+V outside a text field: copied files are opened, copied text goes to the text form.
  document.addEventListener("paste", (event) => {
    const target = event.target;
    if (target.closest && target.closest("input, textarea, select, dialog")) return;
    const data = event.clipboardData;
    if (!data || (state.view !== "start" && state.view !== "restore")) return;
    const files = [...(data.files || [])].map((file) => ({ file, path: file.name }));
    const text = data.getData("text/plain");
    if (!files.length && !text.trim()) return;
    event.preventDefault();
    if (state.view === "start") {
      if (files.length) takeFiles(files);
      else pasteInto($("text-input"), pane, form, text);
    } else if (files.length) restoreFiles(files);
    else pasteInto($("restore-text"), $("restore-file-pane"), $("restore-text-form"), text);
  });
  $("profile-select").addEventListener("change", async (event) => {
    try {
      state.settings = await api("POST", "/api/settings", { profile: event.target.value });
      toast(t("profileSaved"));
    } catch (error) { showError(error); }
    await loadOrganization(); // After a failure the list shows the profile that still applies.
  });
}
