// Documents enter here: one file, many files, a folder, pasted text or files handed over by Explorer.
import {
  $, api, confirmDialog, job, loadOrganization, MAX_FILE, pickedFiles, saveDownload, setupDrop, show, showError,
  state, t, textMode, toast,
} from "./core.js";
import { openReview } from "./review.js";
import { addToBatch, startBatch } from "./batch.js";
import { restoreFile, showRestored } from "./restore.js";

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

export function setupIntake() {
  const pane = $("start-file"), form = $("text-form");
  $("text-open").addEventListener("click", () => textMode(pane, form, true));
  $("text-cancel").addEventListener("click", () => { $("text-input").value = ""; textMode(pane, form, false); });
  form.addEventListener("submit", analyzeText);
  form.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) form.requestSubmit();
  });
  setupDrop($("drop"), $("file"), takeFiles);
  $("folder").addEventListener("change", (event) => {
    const files = pickedFiles(event.currentTarget);
    if (files.length) addToBatch(files, true);
  });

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
      textMode($("restore-file-pane"), $("restore-text-form"), true);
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

// Explorer intake: files handed over while the window is open ------------------------

export async function checkIntake() {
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
          { icon: "download", label: t("restoreSave"), run: (event) => saveDownload(event.currentTarget, () => result, result.download) });
      }
    } catch (error) { showError(error, "start"); }
  }
}
