// Shared by every view of the window: language, server requests, jobs, dialogs, navigation and notices.
// A view module imports this one; this one knows no view (`onOpen`, `onLeave`, `leaving`, `drops`).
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
  nameWindow();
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

// An unreachable program is announced once, here, and the notice goes away with the next answer.
async function request(path, init) {
  let response;
  try {
    response = await fetch(path, { ...init, cache: "no-store" });
  } catch {
    connectionLost();
    throw lost();
  }
  $("connection").hidden = true;
  return response;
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

// The content of a chosen file. A file that was moved or is held by another program is named as such.
export async function readFile(file) {
  try {
    return await file.arrayBuffer();
  } catch { throw { title: t("unreadableTitle", file.name), action: t("unreadableAction") }; }
}

// Long operations run as server jobs, one at a time. The ticket exists before the first request, so that
// leaving during an upload cancels it and a late answer never opens over another page.
const CANCELLED = { cancelled: true };
const BUSY = { busy: true };
const POLL_MS = 300;
const LOST_POLLS = 10;
export let activeJob = null;

export async function job(start, { title, cancellable = false }) {
  if (activeJob) throw BUSY;
  const ticket = { cancellable };
  const stopped = new Promise((_, reject) => { ticket.cancel = () => reject(CANCELLED); });
  stopped.catch(() => { /* Handled by the race below. */ });
  activeJob = ticket;
  const cancel = $("progress-cancel");
  const slow = $("progress-slow");
  let slowTimer = 0, started, asked;
  try {
    $("progress-title").textContent = title;
    show("progress");
    setProgress(0.02, "prepare");
    cancel.hidden = !cancellable;
    cancel.onclick = ticket.cancel;
    slow.hidden = true;
    // The note about long work appears only when the work is actually long.
    slowTimer = setTimeout(() => { slow.hidden = false; }, SLOW_MS);
    started = Promise.resolve().then(start);
    const { job: id } = await Promise.race([started, stopped]);
    for (let misses = 0; ;) {
      await Promise.race([sleep(POLL_MS), stopped]);
      asked = api("GET", `/api/jobs/${id}`);
      let status;
      try {
        status = await Promise.race([asked, stopped]);
      } catch (error) {
        // One lost answer is not a lost result: the program keeps it until it was sent.
        if (!error?.lost || (misses += 1) > LOST_POLLS) throw error;
        continue;
      }
      misses = 0;
      setProgress(status.progress, status.stage_code, status.stage);
      if (status.state === "done") return status.result;
      if (status.state === "failed") throw status.error;
    }
  } catch (error) {
    if (error === CANCELLED) abandon(started, asked);
    throw error;
  } finally {
    activeJob = null;
    clearTimeout(slowTimer);
    cancel.hidden = true;
    cancel.onclick = null;
  }
}

// Nobody waits for this job any more: stop it and release a document that is already on its way.
function abandon(started, asked) {
  started.then(({ job: id }) => api("POST", `/api/jobs/${id}/cancel`)).catch(() => { /* Already finished or never started. */ });
  asked?.then((status) => { if (status.result?.session) closeSessionById(status.result.session); }).catch(() => {});
}

export function setText(node, text) {
  if (node.textContent !== text) node.textContent = text; // A live region repeats even an unchanged text.
}

function setProgress(value, code, fallback) {
  const percent = Math.max(2, Math.min(100, Math.round(value * 100)));
  $("progress-bar").style.width = `${percent}%`;
  $("progress-percent").textContent = t("percent", percent);
  const stage = code ? t(`stage_${code}`) : fallback;
  if (stage) setText($("progress-stage"), stage);
  document.querySelector("#view-progress .meter").setAttribute("aria-valuenow", String(percent));
}

// The live region stays in the page and only its text changes, otherwise screen readers miss it.
let toastTimer = 0;
export function toast(text) {
  const node = $("toast");
  node.textContent = text;
  clearTimeout(toastTimer);
  if (text) toastTimer = setTimeout(() => { node.textContent = ""; }, Math.max(4000, 1500 + text.length * 70));
}

// One run of an action at a time: a second press before the answer does nothing.
const acting = new Set();
export async function once(action, run) {
  if (acting.has(action)) return;
  acting.add(action);
  try { return await run(); } finally { acting.delete(action); }
}

export function confirmDialog(title, text, ok, danger = false) {
  const trigger = document.activeElement;
  const dialog = $("confirm");
  if (dialog.open) return Promise.resolve(false);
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
  session: null, kept: new Set(), edits: 0, categories: [], marks: [], marksById: new Map(), markIndex: -1,
  nextPage: null, collapsed: new Set(), filteredCollapsed: new Set(), filter: "", only: "all", result: null, reviewActivity: 0,
  view: "start", settings: {}, organization: null, pendingRecord: null, showRecords: false, items: new Map(),
  groupLimit: new Map(), groupBoxes: new Map(), status: null, batch: null, batchFilter: "all", reviewTarget: null,
  batchSelected: new Set(), batchTaken: new Set(), undo: [], redo: [], editing: false,
  admin: null, adminTab: "policy", adminProfile: null, audit: { offset: 0, filters: {} },
};
const NAV = { progress: "start", review: "start", result: "start", batch: "start", admin: "settings" };

// What a view adds to `show`: `onOpen[view]` fills it, `onLeave` gets the next view and drops what must not outlive the old one.
export const onOpen = {};
export const onLeave = [];
// What would be lost by leaving a view: `leaving[view]()` returns the question to ask, or nothing.
export const leaving = {};

// The window is named after its page. A document name is never part of it: the title shows in the taskbar.
function nameWindow() {
  const page = { start: "", progress: "", review: t("reviewTitle") }[state.view]
    ?? document.querySelector(`#view-${state.view} h1`).textContent;
  document.title = page ? `PrivacyGuard — ${page}` : "PrivacyGuard";
}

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
  nameWindow();
  window.scrollTo({ top: 0 });
  if (focus) {
    const heading = document.querySelector(`#view-${view} h1`);
    heading.tabIndex = -1;
    heading.focus({ preventScroll: true });
  }
}

// Asks before edits or a result that exists nowhere else are dropped.
export async function mayLeave() {
  const from = state.view;
  const question = leaving[from]?.();
  if (!question) return true;
  return (await confirmDialog(question.title, question.text, question.ok, question.danger)) && state.view === from;
}

// Navigation started by the person. Returns whether the page changed.
export async function go(view) {
  if (state.view === "progress" && activeJob) {
    if (!activeJob.cancellable) { toast(t("waitJob")); return false; }
    activeJob.cancel();
  }
  if (view !== state.view && !(await mayLeave())) return false;
  show(view);
  return true;
}

// A server error carries its texts in every language; a window key (actionKey) is translated here.
export function localizedError(error) {
  const texts = (error && error.languages && error.languages[lang]) || error || {};
  return { ...error, ...texts, action: error && error.actionKey ? t(error.actionKey) : texts.action };
}

export function renderNotice(target, raw) {
  const error = localizedError(raw);
  target.replaceChildren(...[
    el("h2", { text: error.title || t("failTitle") }),
    error.detail ? el("p", { text: error.detail }) : null,
    error.items && error.items.length ? el("ul", {}, ...error.items.map((item) => el("li", { text: item }))) : null,
    error.action ? el("p", { class: "action", text: error.action }) : null,
  ].filter(Boolean));
  target.hidden = false;
}
export function showError(error, back) {
  if (error === BUSY) { toast(t("waitJob")); return; }
  if (error === CANCELLED) {
    // Cancelled from the progress screen: back to where it began. Cancelled by leaving it: stay there.
    if (state.view === "progress") show(back || "start");
    toast(t("cancelled"));
    return;
  }
  if (back) show(back);
  if (error && error.lost) { // The connection notice is already on screen.
    $("connection").scrollIntoView({ block: "nearest" });
    return;
  }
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
  toast("");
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
const MAX_LISTED = 5000, MAX_DEPTH = 16;
export async function droppedFiles(transfer) {
  const entries = [...(transfer.items || [])].map((item) => item.webkitGetAsEntry && item.webkitGetAsEntry()).filter(Boolean);
  if (!entries.length || entries.every((entry) => entry.isFile)) {
    return [...transfer.files].map((file) => ({ file, path: file.name }));
  }
  const result = [];
  const walk = async (entry, prefix, depth) => {
    if (result.length >= MAX_LISTED || depth > MAX_DEPTH) return;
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

// What a view does with dropped files: `drops[view]` is its drop zone and its handler.
export const drops = {};
export function setupDrop(zone, input, take) {
  drops[zone.closest(".view").id.slice("view-".length)] = { zone, take };
  input?.addEventListener("change", () => take(pickedFiles(input)));
}

// Files are accepted anywhere on a view that takes them. Elsewhere the drop is refused: the browser would
// open the file in place of PrivacyGuard.
export function setupDrops() {
  const receiver = () => (activeJob || $("confirm").open ? null : drops[state.view]);
  const light = (zone) => {
    for (const entry of Object.values(drops)) entry.zone.classList.toggle("is-over", entry.zone === zone);
  };
  const files = (event) => Boolean(event.dataTransfer && event.dataTransfer.types.includes("Files"));
  for (const type of ["dragenter", "dragover"]) document.addEventListener(type, (event) => {
    if (!files(event)) return;
    event.preventDefault();
    const target = receiver();
    event.dataTransfer.dropEffect = target ? "copy" : "none";
    light(target?.zone);
  });
  document.addEventListener("dragleave", (event) => { if (!event.relatedTarget) light(null); });
  document.addEventListener("drop", async (event) => {
    if (!files(event)) return;
    event.preventDefault();
    light(null);
    const target = receiver();
    if (target) target.take(await droppedFiles(event.dataTransfer));
  });
}
