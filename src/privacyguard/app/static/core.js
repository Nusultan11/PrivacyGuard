// Shared by every view of the window: language, server requests, jobs, dialogs, navigation and notices.
// A view module imports this one; this one knows no view (`onOpen`, `onLeave`).
import { I18N } from "./i18n.js";

export let lang = I18N[document.documentElement.lang] ? document.documentElement.lang : "ru";
export function setLang(code) {
  lang = I18N[code] ? code : "ru";
}
export const t = (key, ...args) => {
  const value = key in I18N[lang] ? I18N[lang][key] : I18N.ru[key];
  if (typeof value === "function") return value(...args);
  return value === undefined ? key : value;
};
export const num = (n) => Number(n).toLocaleString(t("locale"));
export const date = (seconds, withTime = false) => t("date", new Date(seconds * 1000), withTime);
export const FORMAT = { pdf: "PDF", docx: "DOCX", xlsx: "XLSX", pptx: "PPTX", csv: "CSV", txt: "TXT" };
const PLACE = {
  ru: { page: "Страница {0}", notes: "Заметки к слайду {0}", slide_comment: "Примечание к слайду {0}", slide: "Слайд {0}",
    master: "Образец слайдов", cell: "Строка {0}, столбец {1}", line: "Строка {0}", comment: "Примечание", properties: "Свойства документа" },
  kk: { page: "{0}-бет", notes: "{0}-слайдқа жазба", slide_comment: "{0}-слайдқа ескертпе", slide: "{0}-слайд",
    master: "Слайд үлгісі", cell: "{0}-жол, {1}-баған", line: "{0}-жол", comment: "Ескертпе", properties: "Құжат қасиеттері" },
  en: { page: "Page {0}", notes: "Notes to slide {0}", slide_comment: "Comment on slide {0}", slide: "Slide {0}",
    master: "Slide master", cell: "Row {0}, column {1}", line: "Line {0}", comment: "Comment", properties: "Document properties" },
};
export const place = (value) => {
  if (!Array.isArray(value) || !value.length) return "";
  const pattern = (PLACE[lang] || PLACE.ru)[value[0]];
  return pattern ? pattern.replace(/\{(\d)\}/g, (_, index) => value[1 + Number(index)] ?? "") : "";
};
export let LABEL = /\[(?:ИМЯ|ТЕЛЕФОН|ПОЧТА|АДРЕС|ОРГАНИЗАЦИЯ|ИИН_БИН|ИИН|БИН|ИНН|ОГРН|БИК|СЧЁТ_РФ|СЧЁТ|ДОКУМЕНТ|СНИЛС|КАРТА|КОШЕЛЁК|IP|ДЕЛО|ДОГОВОР|СУММА|УСЛОВИЯ|ПРОЕКТ|ПРОДУКТ|ТЕРМИН|КОД|СКРЫТО)-[1-9][0-9]{0,5}(?:\.[1-9][0-9]{0,2})?(?:#[0-9a-f]{4}(?:[0-9a-f]{12})?)?\]/g;
export const REVIEW_IDLE_MS = 30 * 60 * 1000;
export const RESULT_MS = 15 * 60 * 1000;
const SLOW_MS = 8000;
export const MAX_FILE = 16 * 1024 * 1024;
export const SUPPORTED = /\.(pdf|docx|xlsx|pptx|csv|txt)$/i;

// Page elements -------------------------------------------------------------

export const $ = (id) => document.getElementById(id);
export const el = (tag, props = {}, ...children) => {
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
export const icon = (name) => {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(SVG, "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
};

// Plumbing ------------------------------------------------------------------

// The launch token stays in this module's memory only (never in storage, history or the address bar).
const token = (() => {
  const fromHash = location.hash.slice(1);
  if (fromHash) history.replaceState(null, "", location.pathname);
  return fromHash;
})();

// Static text: data-i18n sets textContent, data-i18n-attr sets "attribute:key;attribute:key".
export function applyI18n() {
  document.documentElement.lang = lang;
  for (const node of document.querySelectorAll("[data-i18n]")) node.textContent = t(node.dataset.i18n);
  for (const node of document.querySelectorAll("[data-i18n-attr]")) {
    for (const pair of node.dataset.i18nAttr.split(";")) {
      const [attribute, key] = pair.split(":");
      node.setAttribute(attribute, t(key));
    }
  }
  renderFaq();
}

function renderFaq() {
  const faq = $("faq");
  if (!faq) return;
  faq.replaceChildren(...t("faq").map(([question, answer], index) =>
    el("details", { open: index === 0 }, el("summary", { text: question }), el("p", { text: answer }))));
}

const lost = () => ({ title: t("lostTitle"), detail: t("lostDetail"), action: t("lostAction"), lost: true });
function connectionLost() {
  const box = $("connection");
  if (box.hidden) renderNotice(box, lost());
}

// An unreachable program is announced once, here.
async function request(path, init) {
  try {
    return await fetch(path, { ...init, cache: "no-store" });
  } catch {
    connectionLost();
    throw lost();
  }
}

export async function api(method, path, body, headers = {}) {
  const init = { method, headers: { "X-PrivacyGuard-Token": token, ...headers } };
  if (body instanceof Blob || body instanceof ArrayBuffer) init.body = body;
  else if (body !== undefined) {
    init.body = JSON.stringify(body);
    init.headers["Content-Type"] = "application/json";
  }
  const response = await request(path, init);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw data.error || { title: t("failTitle"), detail: "", action: t("failAction") };
  return data;
}

export const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// Long operations run as server jobs; the window polls them and can cancel an analysis.
const CANCELLED = { cancelled: true };
export let activeJob = null;

export async function job(start, { title, cancellable = false }) {
  $("progress-title").textContent = title;
  show("progress");
  setProgress(0.02, "prepare");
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
        setProgress(status.progress, status.stage_code, status.stage);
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
  $("progress-stage").textContent = t("cancelling");
  api("POST", `/api/jobs/${ticket.id}/cancel`).catch(() => { /* Already finished: the poll releases it. */ });
}

function setProgress(value, code, fallback) {
  const percent = Math.max(2, Math.min(100, Math.round(value * 100)));
  $("progress-bar").style.width = `${percent}%`;
  $("progress-percent").textContent = t("percent", percent);
  if (code) $("progress-stage").textContent = t(`stage_${code}`);
  else if (fallback) $("progress-stage").textContent = fallback;
  document.querySelector("#view-progress .meter").setAttribute("aria-valuenow", String(percent));
}

let toastTimer = 0;
export function toast(text) {
  const node = $("toast");
  node.replaceChildren(text);
  node.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { node.hidden = true; }, 3600);
}

export function confirmDialog(title, text, ok, danger = false) {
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

// Rare actions of one row, named in words. The browser closes the menu and returns focus.
export const menu = el("div", { class: "menu", popover: "auto" });
export function menuButton(label, items) {
  const button = el("button", { type: "button", class: "icon-button quiet", "aria-label": label, title: label }, icon("more"));
  button.popoverTargetElement = menu;
  button.addEventListener("click", () => {
    const box = button.getBoundingClientRect();
    const below = box.bottom + 110 < innerHeight;
    menu.style.top = below ? `${box.bottom + 4}px` : "auto";
    menu.style.bottom = below ? "auto" : `${innerHeight - box.top + 4}px`;
    menu.style.right = `${document.documentElement.clientWidth - box.right}px`;
    menu.replaceChildren(...items.map(({ label: text, icon: sign, run }) => el("button", { type: "button", class: "button quiet danger-text",
      onclick: () => { menu.hidePopover(); run(); } }, icon(sign), text)));
  });
  return button;
}

export function closeSessionById(session) {
  fetch(`/api/sessions/${session}/close`, { method: "POST", keepalive: true, headers: { "X-PrivacyGuard-Token": token } }).catch(() => {});
}

// Views ---------------------------------------------------------------------

export const state = {
  session: null, kept: new Set(), dirty: false, categories: [], marks: [], marksById: new Map(), markIndex: -1,
  nextPage: null, collapsed: new Set(), filteredCollapsed: new Set(), filter: "", only: "all", result: null, reviewActivity: 0,
  view: "start", settings: {}, organization: null, pendingRecord: null, showRecords: false, items: new Map(),
  groupLimit: new Map(), groupBoxes: new Map(), status: null, batch: null, batchFilter: "all", reviewTarget: null,
  batchSelected: new Set(), undo: [], redo: [], editing: false,
  admin: null, adminTab: "policy", adminProfile: null, audit: { offset: 0, entries: [] },
};
const NAV = { progress: "start", review: "start", result: "start", batch: "start", admin: "settings" };

// What a view adds to `show`: `onOpen[view]` fills it, `onLeave` gets the next view and drops what must not outlive the old one.
export const onOpen = {};
export const onLeave = [];

// Every change of the page moves focus to its heading, so a keyboard or a screen reader never loses its place.
export function show(view, focus = true) {
  for (const leave of onLeave) leave(view);
  for (const section of document.querySelectorAll(".view")) section.hidden = section.id !== `view-${view}`;
  const tab = NAV[view] ?? view;
  for (const button of document.querySelectorAll(".nav-item")) {
    if (button.dataset.go === tab) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  state.view = view;
  hideError();
  onOpen[view]?.();
  window.scrollTo({ top: 0 });
  if (focus) {
    const heading = document.querySelector(`#view-${view} h1`);
    heading.tabIndex = -1;
    heading.focus({ preventScroll: true });
  }
}

// Navigation started by the person: protects an edited review and a running job.
export async function go(view) {
  if (state.view === "progress" && activeJob) {
    if (!activeJob.cancellable) { toast(t("waitJob")); return; }
    cancelJob(activeJob);
  }
  if (state.view === "review" && view !== "review" && state.dirty
      && !(await confirmDialog(t("leaveTitle"), t("leaveText"), t("leaveOk")))) return;
  show(view);
}

// A server error carries its texts in every language; a window key (actionKey) is translated here.
export function localizedError(error) {
  const texts = (error && error.languages && error.languages[lang]) || error || {};
  return { ...error, ...texts, action: error && error.actionKey ? t(error.actionKey) : texts.action };
}

export function renderNotice(target, raw) {
  const error = localizedError(raw);
  target.replaceChildren(...[
    el("h3", { text: error.title || t("failTitle") }),
    error.detail ? el("p", { text: error.detail }) : null,
    error.items && error.items.length ? el("ul", {}, ...error.items.map((item) => el("li", { text: item }))) : null,
    error.action ? el("p", { class: "action", text: error.action }) : null,
  ].filter(Boolean));
  target.hidden = false;
}
export function showError(error, back) {
  if (error === CANCELLED) {
    // Cancelled from the progress screen: back to the start. Cancelled by leaving it: stay there.
    if (state.view === "progress") show(state.reviewTarget ? "batch" : "start");
    toast(t("cancelled"));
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
  state.error = error || {};
  renderNotice(box, state.error);
  box.focus({ preventScroll: true });
  box.scrollIntoView({ block: "nearest" });
}
export function hideError() { $("error").hidden = true; }

// Downloads -----------------------------------------------------------------

export async function fetchDownload(id) {
  const response = await request(`/api/downloads/${id}`, { headers: { "X-PrivacyGuard-Token": token } });
  if (!response.ok) throw (await response.json().catch(() => ({}))).error || { title: t("expiredTitle"), action: t("expiredAction") };
  const blob = await response.blob();
  if (blob.size !== Number(response.headers.get("Content-Length"))) throw new Error();
  return blob;
}

// Hold the lock across preparation too. A browser may silently deny the request
// even after click returns. Only the browser knows the final filesystem outcome.
const downloading = new Set();
export async function saveDownload(button, prepare, key = button) {
  if (downloading.has(key)) return;
  downloading.add(key);
  button.setAttribute("aria-busy", "true");
  hideError();
  $("toast").hidden = true;
  try {
    const result = await prepare();
    if (!result) return;
    const blob = await fetchDownload(result.download);
    const url = URL.createObjectURL(blob);
    let link, click;
    try {
      link = el("a", { href: url, download: result.name });
      link.addEventListener("click", (event) => { click = event; });
      document.body.append(link);
      link.click();
    } finally {
      link?.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    }
    if (!click) throw new Error();
    const outcome = click.defaultPrevented ? "downloadCancelled" : "downloadRequested";
    if (button !== $("save")) toast(t(outcome));
    return outcome;
  } catch (error) {
    if (error?.name === "AbortError") {
      toast(t("downloadCancelled"));
      return "downloadCancelled";
    }
    showError(error?.title || error?.lost ? error : { title: t("downloadFailed"), action: t("downloadRetry") });
    return "downloadFailed";
  } finally {
    downloading.delete(key);
    button.removeAttribute("aria-busy");
  }
}

// Categories and organization policy: loaded once, shown by several views --------

export const categoryLabel = (id) => state.categories.find((entry) => entry.id === id)?.label || id;
export const fact = (text, warning = false) => el("li", { class: warning ? "is-warning" : null }, icon(warning ? "alert" : "check"), el("span", { text }));

export async function loadCategories() {
  state.categories = await api("GET", "/api/categories");
  const tags = state.categories.map((item) => item.tag.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).sort((a, b) => b.length - a.length);
  LABEL = new RegExp(`\\[(?:${tags.join("|")})-[1-9][0-9]{0,5}(?:\\.[1-9][0-9]{0,2})?(?:#[0-9a-f]{4}(?:[0-9a-f]{12})?)?\\]`, "g");
  const options = () => state.categories.filter((item) => item.selectable || item.id === "SENSITIVE_OTHER")
    .map((item) => el("option", { value: item.id, text: item.label }));
  for (const id of ["manual-category", "pick-category"]) {
    const value = $(id).value;
    $(id).replaceChildren(...options());
    $(id).value = value || "SENSITIVE_OTHER";
  }
}

export async function loadOrganization() {
  try {
    state.organization = await api("GET", "/api/organization");
  } catch { state.organization = null; }
  renderProfileBar();
}

function renderProfileBar() {
  const org = state.organization;
  const bar = $("profile-bar");
  if (!org || !org.profiles || org.source === "built-in") { bar.hidden = true; return; }
  bar.hidden = false;
  const select = $("profile-select"), fixed = $("profile-fixed");
  const current = org.profiles.find((profile) => profile.id === org.selected) || org.profiles[0];
  if (org.allow_choice && org.profiles.length > 1) {
    select.hidden = false;
    fixed.hidden = true;
    select.previousElementSibling.hidden = false;
    select.replaceChildren(...org.profiles.map((profile) => el("option", { value: profile.id, text: profile.name })));
    select.value = org.selected;
  } else {
    select.hidden = true;
    select.previousElementSibling.hidden = true;
    fixed.hidden = false;
    fixed.textContent = t("profileFixed", current.name);
  }
}

export const selectedProfile = () => {
  const org = state.organization;
  return org && org.profiles ? org.profiles.find((profile) => profile.id === org.selected) : null;
};

// File intake (start, restore and batch share one pattern: a drop zone, text on demand) ---

// Switches an intake between its file pane and its text form.
export function textMode(filePane, form, on, focus = true) {
  filePane.hidden = on;
  form.hidden = !on;
  if (focus) (on ? form.querySelector("textarea") : filePane.querySelector(".drop input")).focus();
}

// Files from a drop: plain files keep their names; folders are walked (webkitGetAsEntry).
export async function droppedFiles(transfer) {
  const entries = [...(transfer.items || [])].map((item) => item.webkitGetAsEntry && item.webkitGetAsEntry()).filter(Boolean);
  if (!entries.length || entries.every((entry) => entry.isFile)) {
    return [...transfer.files].map((file) => ({ file, path: file.name }));
  }
  const result = [];
  const walk = async (entry, prefix, depth) => {
    if (result.length > 400 || depth > 16) return;
    if (entry.isFile) {
      const file = await new Promise((resolve) => entry.file(resolve, () => resolve(null)));
      if (file) result.push({ file, path: `${prefix}${file.name}` });
      return;
    }
    const reader = entry.createReader();
    for (;;) {
      const batch = await new Promise((resolve) => reader.readEntries(resolve, () => resolve([])));
      if (!batch.length) break;
      for (const child of batch) await walk(child, `${prefix}${entry.name}/`, depth + 1);
    }
  };
  for (const entry of entries) await walk(entry, "", 0);
  return result;
}

// The files a person chose in a file field, with their folder path; the field is ready for the same choice again.
export function pickedFiles(input) {
  const files = [...input.files].map((file) => ({ file, path: file.webkitRelativePath || file.name }));
  input.value = "";
  return files;
}

export function setupDrop(zone, input, handler) {
  input.addEventListener("change", () => handler(pickedFiles(input)));
  for (const type of ["dragenter", "dragover"]) zone.addEventListener(type, (event) => { event.preventDefault(); zone.classList.add("is-over"); });
  for (const type of ["dragleave", "drop"]) zone.addEventListener(type, () => zone.classList.remove("is-over"));
  zone.addEventListener("drop", async (event) => { event.preventDefault(); handler(await droppedFiles(event.dataTransfer)); });
  // Files dropped anywhere on the view are taken as well.
  const view = zone.closest(".view");
  view.addEventListener("dragover", (event) => event.preventDefault());
  view.addEventListener("drop", async (event) => {
    if (event.defaultPrevented) return;
    event.preventDefault();
    handler(await droppedFiles(event.dataTransfer));
  });
}
