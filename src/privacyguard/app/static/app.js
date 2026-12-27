// PrivacyGuard window: settings, start-up and the link to the program. Talks only to the local loopback server;
// keeps no document data after the window closes. Interface text lives in i18n.js (Kazakh, Russian, English).
import { I18N } from "./i18n.js";
import {
  $, activeJob, api, applyI18n, el, go, icon, lang, loadCategories, loadOrganization, localizedError, menu, onOpen,
  renderNotice, REVIEW_IDLE_MS, saveDownload, selectedProfile, setLang, show, showError, sleep, state, t, toast,
} from "./core.js";
import { closeSession, copyResult, renderExpiry, renderSave, setupReview } from "./review.js";
import { renderBatch, setupBatch } from "./batch.js";
import { setupRestore } from "./restore.js";
import { checkIntake, setupIntake } from "./intake.js";
import { setupAdmin } from "./admin.js";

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
  setLang(value);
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

onOpen.settings = renderSettings;

// Wiring --------------------------------------------------------------------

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
  setupRestore();
  setupAdmin();
  $("result-again").addEventListener("click", () => go("start"));
  $("save").addEventListener("click", async (event) => {
    const result = state.result;
    if (!result) return;
    const outcome = await saveDownload(event.currentTarget, () => result);
    if (outcome && state.result === result) {
      result.outcome = outcome;
      renderSave();
    }
  });
  $("copy-result").addEventListener("click", copyResult);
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
      setLang(state.settings.language);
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
