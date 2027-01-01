// Review of one document, its protection and the result.
import {
  $, api, categoryLabel, closeSessionById, confirmDialog, el, fact, fetchDownload, go, hideError, icon, job, LABEL,
  leaving, num, onLeave, place, renderNotice, RESULT_MS, setText, show, showError, state, t, toast,
} from "./core.js";

// Review --------------------------------------------------------------------

export async function openReview(view) {
  closeSession(); // A file from Explorer can open over another review.
  state.session = view;
  // Only a file opened from a batch belongs to it; the server says which (BUG-021).
  state.reviewTarget = view.batch || null;
  state.undo = [];
  state.redo = [];
  state.edits = 0;
  updateUndo();
  state.reviewActivity = Date.now();
  // The organization profile may keep some categories readable by default (optional).
  state.kept = new Set(view.items.filter((item) => item.default_keep && !item.locked).map((item) => item.id));
  state.filter = "";
  state.only = "all";
  state.collapsed = new Set();
  state.groupLimit = new Map();
  state.items = new Map(view.items.map((item) => [item.id, item]));
  state.markIndex = -1;
  $("filter").value = "";
  state.filteredCollapsed = new Set();
  explainItem(null);
  $("review-title").textContent = view.name;
  const chip = $("review-profile");
  chip.hidden = !view.profile || !state.organization || state.organization.source === "built-in";
  if (view.profile) chip.textContent = t("profileFixed", view.profile.name);
  const warning = $("review-warning");
  if (!view.complete) {
    renderNotice(warning, { title: t("incompleteTitle"), detail: t("incompleteDetail"), items: view.issues, action: t("incompleteAction") });
  } else if (view.notes.length) {
    renderNotice(warning, { title: t("notesTitle"), items: view.notes.map((note) => t(`note_${note}`)) });
  } else warning.hidden = true;
  const reversible = view.reversible_available;
  for (const radio of document.querySelectorAll('input[name="mode"]')) {
    if (radio.value === "reversible") {
      radio.disabled = !reversible;
      radio.checked = reversible;
    } else radio.checked = !reversible;
  }
  renderGroups();
  show("review");
  for (const part of ["sheet", "groups"]) $(part).parentElement.scrollTop = 0;
  $("sheet").scrollTop = 0;
  await loadDocument();
}

// An error of the open document. When the program no longer holds it, its page would only fail again.
function failReview(error, back) {
  showError(error, error?.code === "SESSION_EXPIRED" ? "start" : back);
}

// The choice is offered only when there is one; the note describes only what is selected.
function renderMode(hidden = hiddenCount()) {
  const view = state.session;
  if (!view) return;
  const nothing = !hidden && view.complete;
  const forced = !view.reversible_available;
  const final = document.querySelector('input[name="mode"]:checked').value === "final";
  const days = view.profile ? view.profile.retention_days : 365;
  $("mode-choice").hidden = nothing || forced;
  setText($("mode-note"), nothing ? t("modeNone")
    : forced ? (!view.reversible_policy ? t("modePolicy") : view.complete ? t("modePdf") : t("modePartial"))
      : final ? t("modeFinal") : t("modeReversible", days));
  $("mode-note").classList.toggle("is-warn", nothing || forced || final);
  $("protect").textContent = !view.complete ? t("protectText") : nothing ? t("protectNone") : t("protect");
}

const itemById = (id) => state.items.get(id);
const GROUP_PAGE = 100;
const SEARCH_FROM = 12;
const occurrences = (items) => items.reduce((sum, item) => sum + item.count, 0);
const hiddenCount = () => occurrences(state.session ? state.session.items.filter((item) => !state.kept.has(item.id)) : []);
// Findings a person should look at: model guesses, shape-only matches and repeats.
// The organization's own dictionary and patterns, labels and checksums are statements, not guesses.
const needsAttention = (item) => !item.locked && item.source === "detector"
  && (item.confidence === "low" || ["model", "repeat", "format", "grammar"].includes(item.reason));

const ONLY = { all: () => true, attention: needsAttention, kept: (item) => state.kept.has(item.id) };

function renderSummary() {
  const items = state.session.items;
  const total = occurrences(items), hidden = hiddenCount();
  $("tally-text").replaceChildren(...(total ? [el("strong", { text: num(hidden) }), " ", t("tally", hidden, total)] : [t("tallyNone")]));
  let choices = 0;
  for (const button of $("review-filters").children) {
    const count = occurrences(items.filter(ONLY[button.dataset.only]));
    button.querySelector("b").textContent = num(count);
    button.hidden = !count && state.only !== button.dataset.only;
    button.setAttribute("aria-pressed", String(state.only === button.dataset.only));
    if (!button.hidden) choices += 1;
  }
  $("review-filters").hidden = choices < 2;
  renderMode(hidden);
}

// The panel keeps one place for the reason of a finding, so the list never jumps under the pointer.
function explainItem(item) {
  const box = $("explain");
  if (!item) { box.textContent = t("caveat"); return; }
  const sure = item.source === "detector" && !item.locked && !["dictionary", "pattern"].includes(item.reason);
  const rule = item.mandatory ? "mandatoryTitle" : item.locked ? "alwaysHiddenTitle" : item.default_keep ? "optionalTitle" : "";
  box.replaceChildren(el("strong", { text: item.label }), sure ? `, ${t(`conf_${item.confidence}`)}` : "", ". ", t(`reason_${item.reason}`),
    item.hint ? ` (${item.hint}).` : ".", rule ? ` ${t(rule)}.` : "");
}

function renderGroups() {
  const view = state.session;
  const query = state.filter.trim().toLocaleLowerCase(t("locale"));
  const groups = new Map();
  for (const item of view.items) {
    if (query && !item.value.toLocaleLowerCase(t("locale")).includes(query) && !item.label.toLocaleLowerCase(t("locale")).includes(query)) continue;
    if (!ONLY[state.only](item)) continue;
    if (!groups.has(item.category)) groups.set(item.category, { label: item.label, items: [] });
    groups.get(item.category).items.push(item);
  }
  const filtered = Boolean(query || state.only !== "all");
  $("filter-wrap").hidden = !state.filter && view.items.length <= SEARCH_FROM;
  const folds = filtered ? state.filteredCollapsed : state.collapsed;
  const nodes = [];
  state.groupBoxes = new Map();
  for (const [category, group] of groups) {
    const editable = group.items.filter((item) => !item.locked && !item.manual);
    const groupBox = el("input", { type: "checkbox", disabled: !editable.length, "aria-label": t("hideAll", group.label) });
    state.groupBoxes.set(category, { box: groupBox, items: group.items });
    syncGroup(category);
    groupBox.addEventListener("change", () => {
      const changes = editable.map((item) => [item.id, state.kept.has(item.id), !groupBox.checked]);
      for (const item of editable) groupBox.checked ? state.kept.delete(item.id) : state.kept.add(item.id);
      record({ type: "keep", changes });
      for (const item of editable) paintMarks(item.id);
      renderGroups();
      (state.groupBoxes.get(category)?.box || $("review-filters").querySelector('[aria-pressed="true"]')).focus();
    });
    const list = el("ul", { class: "values" });
    // Long groups render in pages so that a choice in a large table stays instant.
    const limit = state.groupLimit.get(category) || GROUP_PAGE;
    for (const item of group.items.slice(0, limit)) {
      const kept = state.kept.has(item.id);
      const box = el("input", { type: "checkbox", checked: !kept, disabled: item.locked || item.manual, "aria-label": t("hideOne", item.value) });
      box.addEventListener("change", () => toggleKept(item.id, !box.checked));
      box.addEventListener("focus", () => { focusItem(item.id); explainItem(item); });
      box.addEventListener("blur", () => focusItem(null));
      const side = el("span", { class: "side" }, item.count > 1 ? el("span", { class: "num", text: t("occurrences", item.count) }) : null);
      if (item.locked) {
        side.append(icon("lock"), item.mandatory ? t("mandatory") : t("alwaysHidden"));
        side.title = item.mandatory ? t("mandatoryTitle") : t("alwaysHiddenTitle");
      } else if (needsAttention(item)) {
        side.append(el("i", { class: "dot", title: t(`reason_${item.reason}`) }), el("span", { class: "visually-hidden", text: t("needsAttention") }));
      }
      side.append(el("button", { type: "button", class: "icon-button quiet locate", "aria-label": t("locateName", item.value), title: t("locate"),
        onclick: () => locate(item.id) }, icon("locate")));
      const classes = [kept ? "is-kept" : "", item.manual ? "is-manual" : ""].filter(Boolean).join(" ");
      const row = el("li", { class: classes || null, "data-item": item.id,
        onmouseenter: () => { focusItem(item.id); explainItem(item); }, onmouseleave: () => { focusItem(null); explainItem(null); } },
      el("label", {}, box, el("span", { class: "value", text: item.value })), side);
      if (item.manual) row.append(el("button", { type: "button", class: "button quiet small unmark", text: t("remove"), onclick: () => unmark(item.id) }));
      list.append(row);
    }
    if (group.items.length > limit) {
      list.append(el("li", { class: "values-more" }, el("button", { type: "button", class: "button quiet small",
        text: t("moreItems", Math.min(GROUP_PAGE, group.items.length - limit)),
        onclick: () => {
          state.groupLimit.set(category, limit + GROUP_PAGE);
          renderGroups();
          const next = state.groupBoxes.get(category).box.closest(".group").querySelector(".values").children[limit];
          next.tabIndex = -1;
          (next.querySelector("input:enabled, button") || next).focus();
        } })));
    }
    const collapsed = folds.has(category);
    const toggle = el("button", { type: "button", class: "group-toggle", "aria-expanded": String(!collapsed), "aria-label": t("collapse", group.label),
      onclick: () => {
        const closed = toggle.closest(".group").classList.toggle("is-collapsed");
        closed ? folds.add(category) : folds.delete(category);
        toggle.setAttribute("aria-expanded", String(!closed));
      } }, icon("down"));
    const description = state.categories.find((entry) => entry.id === category)?.description;
    nodes.push(el("div", { class: `group${collapsed ? " is-collapsed" : ""}` },
      el("div", { class: "group-head" },
        el("label", { title: description || null }, groupBox, el("span", { text: group.label })),
        el("span", { class: "group-count", text: num(occurrences(group.items)) }), toggle), list));
  }
  if (!nodes.length) nodes.push(el("p", { class: "empty", text: filtered ? t("nothingMatches") : t("nothingFound") }));
  const active = $("groups").contains(document.activeElement) ? document.activeElement : null;
  $("groups").replaceChildren(...nodes);
  renderSummary();
  // The list is built anew: the keyboard stays on the same value.
  const row = active?.closest("[data-item]");
  if (row) {
    const same = $("groups").querySelector(`[data-item="${CSS.escape(row.dataset.item)}"]`);
    (same?.querySelector(active.matches("input") ? "input:enabled" : ".locate") || $("sheet")).focus({ preventScroll: true });
  }
}

// A person's choice to keep or hide, recorded for undo.
function toggleKept(id, kept) {
  const item = itemById(id);
  if (!item || item.locked || item.manual || state.kept.has(id) === kept) return;
  record({ type: "keep", changes: [[id, !kept, kept]] });
  setKept(id, kept);
  if (state.only === "kept") {
    const boxes = () => [...$("groups").querySelectorAll(".values input:enabled")].filter((box) => box.checkVisibility());
    const index = boxes().indexOf(document.activeElement);
    renderGroups();
    if (index >= 0) {
      const remaining = boxes();
      (remaining[index] || remaining.at(-1) || $("review-filters").querySelector('[data-only="kept"]')).focus();
    }
  }
}

function setKept(id, kept, bulk = false) {
  const item = itemById(id);
  if (!item || item.locked || item.manual) return;
  kept ? state.kept.add(id) : state.kept.delete(id);
  paintMarks(id);
  if (bulk || state.only === "kept") return;
  const row = $("groups").querySelector(`li[data-item="${CSS.escape(id)}"]`);
  if (row) {
    row.classList.toggle("is-kept", kept);
    const box = row.querySelector("input");
    if (box) box.checked = !kept;
  }
  syncGroup(item.category);
  renderSummary();
}

function syncGroup(category) {
  const entry = state.groupBoxes.get(category);
  if (!entry) return;
  const hidden = entry.items.filter((item) => !state.kept.has(item.id)).length;
  entry.box.checked = hidden === entry.items.length;
  entry.box.indeterminate = hidden > 0 && hidden < entry.items.length;
}

// One paragraph or cell of the document with its marks.
function elementNode(item) {
  const line = Array.isArray(item.place) && item.place[0] === "line";
  const node = item.table !== undefined ? el("td")
    : el("p", { class: item.hidden ? "para meta" : "para", title: line ? place(item.place) : null });
  node.dataset.index = String(item.index);
  if (item.formula) node.append(el("span", { class: "formula-sign", text: "=" }));
  let cursor = 0;
  for (const [start, end, id] of item.marks) {
    if (start < cursor) continue;
    const mark = el("mark", { "data-item": id, role: "button", tabindex: "-1", text: item.text.slice(start, end) });
    paintMark(mark);
    node.append(item.text.slice(cursor, start), mark);
    cursor = end;
  }
  node.append(item.text.slice(cursor));
  return node;
}

// The document arrives in pages. `pages` remembers which elements each page holds, `tail` where the last one
// stopped, so that a table continues where it was cut.
let pages = [];
let tail = {};
let moreObserver = null;
let loading = null;

const previewPage = (offset) => api("GET", `/api/sessions/${state.session.session}/preview?offset=${offset}`);

async function loadDocument() {
  const sheet = $("sheet");
  const { session } = state.session;
  sheet.replaceChildren(el("p", { class: "empty", text: t("loading") }));
  resetSheet();
  try {
    const page = await previewPage(0);
    if (state.session?.session !== session) return;
    sheet.replaceChildren();
    appendPage(page, 0);
    if (!page.elements.length) sheet.append(el("p", { class: "empty", text: t("noText") }));
  } catch (error) {
    if (state.session?.session !== session) return;
    sheet.replaceChildren(el("div", { class: "more" }, el("button", { type: "button", class: "button", text: t("loadAgain"), onclick: () => { hideError(); loadDocument(); } })));
    failReview(error);
  }
}

function resetSheet() {
  moreObserver?.disconnect();
  moreObserver = null;
  pages = [];
  tail = {};
  loading = null;
  state.nextPage = null;
  state.markIndex = -1;
  indexMarks();
}

function appendPage(page, offset) {
  const sheet = $("sheet");
  const nodes = [];
  for (const item of page.elements) {
    if (item.table !== undefined) {
      if (tail.table !== item.table) {
        tail = { where: tail.where, table: item.table, wrap: el("div", { class: "grid-wrap" }), offset: null, row: null };
        nodes.push(tail.wrap);
      }
      if (tail.row !== item.row) {
        if (tail.offset !== offset) {
          tail.grid = el("tbody");
          const next = el("table", { class: "grid" });
          const box = el("div", { class: "grid-page" }, next);
          if (tail.offset !== null) continueGrid(tail.wrap.querySelector(".grid"), next);
          next.append(tail.grid);
          tail.wrap.append(box);
          tail.offset = offset;
        }
        tail.line = el("tr", {}, el("th", { scope: "row", text: String(item.row) }));
        tail.grid.append(tail.line);
        tail.row = item.row;
        tail.col = 0;
      }
      while (++tail.col < item.col) tail.line.append(el("td"));
      tail.line.append(elementNode(item));
      widenGrid(tail.grid.parentElement, tail.line.cells.length);
      continue;
    }
    tail.table = undefined;
    const where = place(item.place);
    if (where && where !== tail.where && item.place[0] !== "line") {
      nodes.push(el("span", { class: "where", text: where }));
      tail.where = where;
    }
    nodes.push(elementNode(item));
  }
  sheet.querySelector(".more")?.remove();
  sheet.append(...nodes);
  pages.push({ offset, indexes: page.elements.map((item) => item.index) });
  state.nextPage = page.next;
  offerMore();
  indexMarks();
}

// Each page of a long table is a table of its own, so that new rows never lay out the earlier ones again.
// The column widths of the first one are kept and repeated: the columns stay aligned.
const SPARE_COLUMN = 160;
function continueGrid(first, next) {
  if (!first.querySelector("colgroup")) {
    const widest = [...first.rows].reduce((row, other) => (other.cells.length > row.cells.length ? other : row));
    fixColumns(first, [...widest.cells].map((cell) => cell.getBoundingClientRect().width));
  }
  fixColumns(next, [...first.querySelectorAll("col")].map((column) => parseFloat(column.style.width)));
}

function fixColumns(table, widths) {
  table.classList.add("is-fixed");
  table.prepend(el("colgroup", {}, ...widths.map((width) => {
    const column = el("col");
    column.style.width = `${width}px`;
    return column;
  })));
  setGridWidth(table, widths.reduce((sum, width) => sum + width, 0));
}

// The page around the table is not painted while it is off screen, so it needs a width of its own.
function setGridWidth(table, width) {
  table.style.width = `${width}px`;
  table.parentElement.style.width = `${width}px`;
}

// A row wider than any row of the first page gets columns of an ordinary width.
function widenGrid(table, count) {
  const columns = table.querySelector("colgroup");
  if (!columns) return;
  while (columns.children.length < count) {
    const column = el("col");
    column.style.width = `${SPARE_COLUMN}px`;
    columns.append(column);
    setGridWidth(table, parseFloat(table.style.width) + SPARE_COLUMN);
  }
}

// Long documents load the next page as the person scrolls; the button stays for keyboard use.
function offerMore() {
  const sheet = $("sheet");
  moreObserver?.disconnect();
  if (state.nextPage == null) return;
  const more = el("div", { class: "more" }, el("button", { type: "button", class: "button", text: t("showMore"), onclick: loadMore }));
  sheet.append(more);
  moreObserver = new IntersectionObserver((entries) => {
    if (entries.some((entry) => entry.isIntersecting)) loadMore();
  }, { root: sheet, rootMargin: "800px" });
  moreObserver.observe(more);
}

// Loads the next page once, whoever asks: scrolling, the button, the next mark or a search for a value.
function loadMore() {
  if (!loading) {
    const run = loading = nextPage().finally(() => { if (loading === run) loading = null; });
  }
  return loading;
}

async function nextPage() {
  if (!state.session || state.nextPage == null) return false;
  const { session } = state.session;
  const offset = state.nextPage;
  const button = $("sheet").querySelector(".more .button");
  button?.setAttribute("aria-busy", "true");
  try {
    const page = await previewPage(offset);
    if (state.session?.session !== session || state.nextPage !== offset) return false;
    appendPage(page, offset);
    return true;
  } catch (error) {
    button?.removeAttribute("aria-busy");
    if (state.session?.session === session) failReview(error);
    return false;
  }
}

// An edit changes the marks of a few elements: only these are drawn again, the rest of a long document stays.
async function redraw(changed) {
  const { session } = state.session;
  const same = () => state.session?.session === session;
  await loading;
  const sheet = $("sheet");
  const stale = pages.filter((page) => page.indexes.some((index) => changed.has(index)));
  const fresh = await Promise.all(stale.map((page) => previewPage(page.offset)));
  if (!same()) return;
  const known = new Set(pages.flatMap((page) => page.indexes));
  const last = pages.at(-1)?.indexes.at(-1) ?? -1;
  const moved = [...changed].some((index) => (index < last || state.nextPage == null) && !known.has(index)) || fresh.some((page, number) => page.elements.length !== stale[number].indexes.length
    || page.elements.some((item, index) => item.index !== stale[number].indexes[index]));
  if (moved || !pages.length) {
    // The edit changed which elements are shown, so the pages are cut differently.
    const scroll = sheet.scrollTop, count = pages.length || 1;
    await loadDocument();
    while (same() && pages.length < count && state.nextPage != null && await loadMore());
    sheet.scrollTop = scroll;
    return;
  }
  const focused = document.activeElement.closest?.("#sheet [data-index]")?.dataset.index;
  const nodes = new Map([...sheet.querySelectorAll("[data-index]")].map((node) => [node.dataset.index, node]));
  for (const page of fresh) {
    for (const item of page.elements) if (changed.has(item.index)) nodes.get(String(item.index))?.replaceWith(elementNode(item));
  }
  indexMarks();
  if (focused && !sheet.contains(document.activeElement)) sheet.focus({ preventScroll: true });
}

// Marks are indexed by item so that a choice repaints only that item's occurrences.
function indexMarks() {
  const current = state.marks[state.markIndex];
  state.marks = [...$("sheet").querySelectorAll("mark")];
  state.marksById = new Map();
  for (const mark of state.marks) {
    const id = mark.dataset.item;
    if (!state.marksById.has(id)) state.marksById.set(id, []);
    state.marksById.get(id).push(mark);
  }
  state.markIndex = current ? state.marks.indexOf(current) : -1;
  updateMarkPosition();
}

function paintMark(mark) {
  const id = mark.dataset.item, item = itemById(id), kept = state.kept.has(id);
  mark.classList.toggle("is-kept", kept);
  mark.setAttribute("aria-pressed", String(!kept));
  if (!item) return;
  mark.classList.toggle("is-manual", item.manual);
  mark.classList.toggle("is-locked", item.locked);
  if (item.locked || item.manual) mark.setAttribute("aria-disabled", "true");
  mark.title = `${item.label}: ${item.manual ? t("reason_manual") : item.locked ? t("markHintLocked") : kept ? t("markHintKept") : t("markHint")}`;
}

function paintMarks(id) {
  for (const mark of state.marksById.get(id) || []) paintMark(mark);
}

// Until the whole document is loaded, the total comes from the list of findings.
function updateMarkPosition() {
  const known = state.marks.length;
  const total = state.nextPage == null || !state.session ? known : Math.max(known, occurrences(state.session.items));
  setText($("mark-pos"), pages.length ? t("markPos", state.markIndex + 1, total) : ""); // Nothing to count before the first page.
  $("prev-mark").disabled = !total;
  $("next-mark").disabled = !total;
}

async function stepMark(delta) {
  let next = state.markIndex + delta;
  while (next >= state.marks.length && state.nextPage != null && await loadMore());
  const n = state.marks.length;
  if (!n) return;
  // The round trip from the last mark to the first needs the whole document.
  if (next < 0) next = state.nextPage == null ? n - 1 : 0;
  const mark = state.marks[next % n];
  showMark(mark);
  mark.focus({ preventScroll: true });
  focusRow(mark.dataset.item);
  explainItem(itemById(mark.dataset.item));
}

function showMark(mark) {
  state.markIndex = state.marks.indexOf(mark);
  for (const item of document.querySelectorAll("#sheet mark.is-focus")) item.classList.remove("is-focus");
  mark.classList.add("is-focus");
  mark.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  updateMarkPosition();
}

// Shows a value of the list in the document; each further press goes to its next occurrence.
async function locate(id) {
  clearTimeout(dwell);
  const marks = () => state.marksById.get(id) || [];
  const count = itemById(id)?.count || 0;
  const next = marks().indexOf(state.marks[state.markIndex]) + 1;
  while (marks().length <= next && marks().length < count && state.nextPage != null && await loadMore());
  const found = marks();
  if (found.length) showMark(found[next % found.length]);
  else if (state.session) toast(t("locateNone"));
}

function focusRow(id) {
  for (const row of $("groups").querySelectorAll("li.is-focus")) row.classList.remove("is-focus");
  if (!id) return;
  const row = $("groups").querySelector(`li[data-item="${CSS.escape(id)}"]`);
  if (row) { row.classList.add("is-focus"); row.scrollIntoView({ block: "nearest" }); }
}

// The document follows the list only when the pointer rests on a value.
let focusedItem = null, dwell = 0;
function focusItem(id) {
  clearTimeout(dwell);
  for (const mark of state.marksById.get(focusedItem) || []) mark.classList.remove("is-focus");
  focusedItem = id;
  const marks = state.marksById.get(id) || [];
  for (const mark of marks) mark.classList.add("is-focus");
  const first = marks[0];
  if (first) dwell = setTimeout(() => {
    const sheet = $("sheet");
    const box = sheet.getBoundingClientRect(), r = first.getBoundingClientRect();
    if (r.top < box.top || r.bottom > box.bottom) sheet.scrollTop += r.top - box.top - box.height / 3;
  }, 220);
}

async function applyEdit(data) {
  const { profile, pasted } = state.session;
  state.session = data.session;
  state.session.profile = data.session.profile || profile;
  // Pasted text keeps «Копировать защищённый текст» after marks are changed (PG-QA-12).
  state.session.pasted = pasted;
  state.items = new Map(data.session.items.map((item) => [item.id, item]));
  for (const id of [...state.kept]) if (!itemById(id)) state.kept.delete(id);
  renderGroups();
  // The edit stands on the server even if the document could not be drawn again: then it is loaded anew.
  try {
    await redraw(new Set((data.spans || []).map(([index]) => index)));
  } catch { if (state.session?.session === data.session.session) await loadDocument(); }
}

// Edits of the review go to the server, which checks every range; each one can be undone.
async function reviewEdit(action, body) {
  const session = state.session.session;
  if (state.editing) return null;
  state.editing = true;
  updateUndo();
  try {
    const data = await api("POST", `/api/sessions/${session}/${action}`, body);
    if (state.session?.session !== session) return null;
    hideError();
    await applyEdit(data);
    return state.session?.session === session ? data : null;
  } catch (error) {
    if (state.session?.session === session) failReview(error);
    return null;
  } finally {
    state.editing = false;
    updateUndo();
  }
}

// `edits` counts the changes that stand: after everything is undone there is nothing to lose.
function record(entry) {
  state.edits += 1;
  state.undo.push(entry);
  if (state.undo.length > 200) state.undo.shift();
  state.redo = [];
  updateUndo();
}

function updateUndo() {
  $("protect").disabled = state.editing;
  $("manual-form").querySelector("button").disabled = state.editing;
  $("undo").disabled = Boolean(state.editing) || !(state.undo && state.undo.length);
  $("redo").disabled = Boolean(state.editing) || !(state.redo && state.redo.length);
}

async function markManual(text, category) {
  const data = await reviewEdit("manual", { text, category });
  if (data) record({ type: "mark", id: data.added, spans: data.spans, category: data.category });
  return Boolean(data);
}

async function markRange(spans, category, everywhere) {
  const data = await reviewEdit("mark", { spans, category, everywhere });
  if (data) record({ type: "mark", id: data.added, spans: data.spans, category: data.category });
  return Boolean(data);
}

async function unmark(id) {
  const data = await reviewEdit("unmark", { item: id });
  if (data && data.spans) record({ type: "unmark", id, spans: data.spans, category: data.category });
}

// Undo applies the opposite of the last change; redo repeats it. Ranges are re-checked by the server.
async function applyEntry(entry, reverse) {
  if (entry.type === "keep") {
    for (const [id, before, after] of entry.changes) setKept(id, reverse ? before : after, true);
    renderGroups();
    return true;
  }
  const add = (entry.type === "mark") !== reverse;
  if (add) {
    const data = await reviewEdit("mark", { spans: entry.spans, category: entry.category, everywhere: false });
    if (!data) return false;
    // The repeated mark has a new identifier: earlier steps about the same mark must find it.
    const old = entry.id;
    for (const step of [entry, ...state.undo, ...state.redo]) if (step.id === old) step.id = data.added;
    return true;
  }
  return Boolean(await reviewEdit("unmark", { item: entry.id }));
}

async function stepHistory(reverse) {
  const from = reverse ? state.undo : state.redo;
  const to = reverse ? state.redo : state.undo;
  if (state.editing || !from.length) return;
  const entry = from.pop();
  if (await applyEntry(entry, reverse)) {
    to.push(entry);
    state.edits += reverse ? -1 : 1;
    toast(t(reverse ? "undone" : "redone"));
  } else from.push(entry);
  updateUndo();
}

// The selected range as [element index, start, end] in the element's own text, or null.
function selectedRange() {
  const selection = window.getSelection();
  if (!selection || !selection.rangeCount || selection.isCollapsed) return null;
  const range = selection.getRangeAt(0);
  const host = (node) => (node.nodeType === 1 ? node : node.parentElement)?.closest("[data-index]");
  const root = host(range.startContainer);
  if (!root || root !== host(range.endContainer) || !$("sheet").contains(root)) return { outside: true };
  const offset = (container, position) => {
    const part = document.createRange();
    part.setStart(root, 0);
    part.setEnd(container, position);
    const copy = part.cloneContents();
    for (const sign of copy.querySelectorAll(".formula-sign")) sign.remove();
    return copy.textContent.length;
  };
  const start = offset(range.startContainer, range.startOffset);
  const end = offset(range.endContainer, range.endOffset);
  return end > start ? { span: [Number(root.dataset.index), start, end] } : null;
}

const MAX_SELECTION = 500;
const TYPING = 'textarea, select, input:not([type="checkbox"], [type="radio"])';

export function setupReview() {
  const pick = $("pick");
  const sheet = $("sheet");
  const closePick = () => { pick.hidden = true; };
  const showPick = () => {
    const selection = window.getSelection();
    const text = selection && selection.rangeCount ? selection.toString().trim() : "";
    if (!text || !sheet.contains(selection.anchorNode)) { closePick(); return; }
    if (text.length > MAX_SELECTION) { closePick(); toast(t("selectShorter", MAX_SELECTION)); return; }
    const chosen = selectedRange();
    if (!chosen || chosen.outside) { closePick(); if (chosen) toast(t("selectOneElement")); return; }
    pick.dataset.span = JSON.stringify(chosen.span);
    // A selection inside one mark keeps that mark's category unless the person picks another.
    const range = selection.getRangeAt(0);
    const markOf = (node) => (node.nodeType === 1 ? node : node.parentElement)?.closest("mark");
    const inside = markOf(range.startContainer);
    const category = inside && inside === markOf(range.endContainer) && itemById(inside.dataset.item)?.category;
    if (category && [...$("pick-category").options].some((option) => option.value === category)) $("pick-category").value = category;
    const rect = selection.getRangeAt(0).getBoundingClientRect();
    const host = sheet.parentElement.getBoundingClientRect();
    pick.hidden = false;
    const width = pick.offsetWidth;
    pick.style.left = `${Math.min(Math.max(0, rect.left - host.left), Math.max(0, host.width - width))}px`;
    // Near the lower edge the choice opens above the selection.
    const below = rect.bottom - host.top + 8;
    pick.style.top = `${below + pick.offsetHeight > host.height ? Math.max(0, rect.top - host.top - pick.offsetHeight - 8) : below}px`;
    pick.dataset.text = text;
  };
  sheet.addEventListener("mouseup", () => setTimeout(showPick, 0));
  sheet.addEventListener("keyup", (event) => { if (event.shiftKey) showPick(); });
  sheet.addEventListener("click", (event) => {
    const mark = event.target.closest("mark");
    if (!mark || (window.getSelection() && window.getSelection().toString())) return;
    toggleKept(mark.dataset.item, !state.kept.has(mark.dataset.item));
    state.markIndex = state.marks.indexOf(mark);
    updateMarkPosition();
    focusRow(mark.dataset.item);
    explainItem(itemById(mark.dataset.item));
  });
  sheet.addEventListener("keydown", (event) => {
    const mark = event.target.closest && event.target.closest("mark");
    if (mark && (event.key === "Enter" || event.key === " ")) {
      event.preventDefault();
      toggleKept(mark.dataset.item, !state.kept.has(mark.dataset.item));
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closePick();
    if (state.view === "review" && (event.ctrlKey || event.metaKey) && !$("confirm").open
        && !event.target.closest(TYPING)) {
      const key = event.key.toLowerCase();
      if (key === "z" || key === "я" || key === "y" || key === "н") {
        event.preventDefault();
        stepHistory((key === "z" || key === "я") && !event.shiftKey);
        return;
      }
    }
    if (state.view !== "review" || !event.altKey || $("confirm").open) return;
    if (event.key === "ArrowDown") { event.preventDefault(); stepMark(1); }
    else if (event.key === "ArrowUp") { event.preventDefault(); stepMark(-1); }
  });
  document.addEventListener("mousedown", (event) => { if (!pick.contains(event.target) && !sheet.contains(event.target)) closePick(); });
  $("pick-close").addEventListener("click", closePick);
  const pickMark = async (everywhere) => {
    if (state.editing) return;
    closePick();
    window.getSelection().removeAllRanges();
    await markRange([JSON.parse(pick.dataset.span)], $("pick-category").value, everywhere);
  };
  $("pick-here").addEventListener("click", () => pickMark(false));
  $("pick-hide").addEventListener("click", () => pickMark(true));
  $("undo").addEventListener("click", () => stepHistory(true));
  $("redo").addEventListener("click", () => stepHistory(false));
  $("prev-mark").addEventListener("click", () => stepMark(-1));
  $("next-mark").addEventListener("click", () => stepMark(1));
  $("filter").addEventListener("input", (event) => { state.filter = event.target.value; state.filteredCollapsed.clear(); renderGroups(); });
  for (const button of $("review-filters").children) {
    button.addEventListener("click", () => { state.only = button.dataset.only; state.filteredCollapsed.clear(); renderGroups(); });
  }
  $("manual-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = $("manual-text").value.trim();
    if (!text || state.editing) { $("manual-text").focus(); return; }
    const input = $("manual-text");
    const original = input.value;
    if (await markManual(text, $("manual-category").value) && input.value === original) input.value = "";
  });
  for (const radio of document.querySelectorAll('input[name="mode"]')) radio.addEventListener("change", () => renderMode());
  $("protect").addEventListener("click", protect);
  $("review-back").addEventListener("click", () => go(state.reviewTarget ? "batch" : "start"));
}

async function protect() {
  if (state.editing) return;
  const view = state.session;
  const reversible = hiddenCount() > 0 && document.querySelector('input[name="mode"]:checked').value === "reversible";
  const kept = occurrences(view.items.filter((item) => state.kept.has(item.id)));
  if (!view.complete && !(await confirmDialog(t("confirmPartialTitle"), t("confirmPartial"), t("confirmPartialOk")))) return;
  if (kept && !(await confirmDialog(t("confirmKeptTitle"), t("confirmKept", kept), t("confirmKeptOk")))) return;
  if (view.complete && !reversible && hiddenCount() > 0 && view.reversible_available
      && !(await confirmDialog(t("confirmFinalTitle"), t("confirmFinal"), t("confirmFinalOk"), true))) return;
  if (state.session === view) await runProtect(view, reversible, !view.complete);
}

async function runProtect(view, reversible, textOnly) {
  const body = { kept: [...state.kept], reversible, text_only: textOnly };
  try {
    const result = await job(() => api("POST", `/api/sessions/${view.session}/protect`, body), { title: t("protecting", view.name) });
    if (result.batch === "gone") {
      state.reviewTarget = null;
      toast(t("reviewBatchGone"));
    }
    openResult(result, view);
  } catch (error) {
    failReview(error, "review");
    if (!textOnly && error && (error.code === "OUTPUT_UNSUPPORTED" || error.code === "OUTPUT_UNVERIFIED")) {
      // The original format cannot be released; the checked text can.
      $("error").append(el("button", { type: "button", class: "button", text: t("saveTextInstead"),
        onclick: () => { hideError(); runProtect(view, false, true); } }));
    }
  }
}

// Result --------------------------------------------------------------------

// The long code of a label is shortened on screen only: the text and a copied selection keep it whole.
function stamp(label) {
  const [name, code] = label.slice(0, -1).split("#");
  return el("span", { class: "stamp", title: code ? label : null }, name, code ? "#" : null, code ? el("i", { text: code }) : null, "]");
}

function stamped(text, pdf) {
  const nodes = [];
  let cursor = 0;
  for (const match of text.matchAll(LABEL)) {
    nodes.push(text.slice(cursor, match.index));
    nodes.push(pdf ? el("span", { class: "gone", text: "████", title: match[0] }) : stamp(match[0]));
    cursor = match.index + match[0].length;
  }
  nodes.push(text.slice(cursor));
  return nodes;
}

// Highlight the ranges of `before` that protection replaced (exact offsets from the server).
function struck(before, removed) {
  const nodes = [];
  let cursor = 0;
  for (const [start, end] of removed || []) {
    if (start < cursor || end <= start) continue;
    nodes.push(before.slice(cursor, start), el("del", { text: before.slice(start, end) }));
    cursor = end;
  }
  nodes.push(before.slice(cursor));
  return nodes;
}

export function renderExpiry() {
  if (!state.result) return;
  const { outcome, expires } = state.result;
  const minutes = Math.max(1, Math.ceil((expires - Date.now()) / 60000));
  $("save-note").textContent = [outcome && t(outcome), t("left", minutes)].filter(Boolean).join(" ");
}

export function renderSave() {
  const { outcome, text } = state.result;
  $("save-label").textContent = outcome ? t("saveAgain") : text ? t("downloadText") : t("download");
  renderExpiry();
}

function openResult(result, view) {
  const summary = result.summary;
  const pdf = view && view.format === "pdf";
  const fromText = Boolean(view && view.pasted);
  const days = view && view.profile ? view.profile.retention_days : 365;
  const target = state.reviewTarget;
  closeSession();
  const attached = result.batch === "attached";
  // The copy of a listed file stays in the list; any other copy exists only on this page until it is taken.
  state.result = { download: result.download, name: result.name, expires: Date.now() + RESULT_MS, outcome: null, text: summary.text_only,
    item: attached ? target[1] : null, taken: attached || !(summary.total || summary.text_only) };
  if (attached) state.batchTaken.delete(target[1]);
  $("result-title").textContent = summary.text_only ? t("resultText") : summary.total ? t("resultDone") : t("resultNone");
  $("result-mark").classList.toggle("is-text", Boolean(summary.text_only));
  $("result-mark").classList.toggle("is-plain", !summary.text_only && !summary.total);
  $("result-tally").replaceChildren(...(summary.total ? [el("strong", { text: num(summary.total) }), " ", t("hiddenDone", summary.total)] : [t("resultNothing")]));
  $("result-lead").textContent = result.name;
  $("result-cats").replaceChildren(...Object.entries(summary.categories || {})
    .map(([category, count]) => el("li", {}, categoryLabel(category), el("b", { text: num(count) }))));
  const facts = [];
  if (summary.kept) facts.push(fact(t("resultKept", summary.kept), true));
  if (!summary.text_only && summary.total) facts.push(fact(t("resultVerified")));
  if (pdf && !summary.text_only && summary.total) facts.push(fact(t("resultPdf")));
  if (summary.metadata_cleared) facts.push(fact(t("resultMeta")));
  if (summary.formulas_recalculated) facts.push(fact(t("resultFormulas")));
  if (summary.total) facts.push(summary.reversible ? fact(t("resultReversible", days)) : fact(t("resultFinal"), true));
  if (summary.text_only) facts.push(fact(t("resultTextOnly"), true));
  if (summary.total) facts.push(fact(t("resultNotComplete"), true));
  const org = state.organization;
  if (org && org.source && org.source !== "built-in") facts.push(fact(t("resultPolicy", org.name, org.version)));
  $("result-list").replaceChildren(...facts);
  $("save").removeAttribute("aria-busy");
  $("copy-result").hidden = !(fromText || (summary.text_only && result.size < 2 * 1024 * 1024));
  $("result-batch").hidden = !target;
  $("result-again").hidden = Boolean(target);
  renderSave();

  const changes = summary.changes || { items: [], total: 0 };
  const rows = changes.items.map((item) => el("div", { class: "compare-row" },
    place(item.place) ? el("div", { class: "compare-where", text: place(item.place) }) : null,
    el("div", {}, ...struck(item.before, item.removed)),
    el("div", {}, ...stamped(item.after, pdf && !summary.text_only))));
  $("compare").replaceChildren(...[
    el("div", { class: "compare-head" }, el("span", { text: t("compareBefore") }), el("span", { text: t("compareAfter") })),
    ...(rows.length ? rows : [el("p", { class: "empty", text: t("compareNone") })]),
    changes.total > changes.items.length ? el("p", { class: "more", text: t("compareMore", changes.items.length, changes.total) }) : null,
  ].filter(Boolean));
  $("compare").scrollTop = 0;
  show("result", false);
  $("save").focus({ preventScroll: true });
}

export async function copyResult(event) {
  const result = state.result;
  if (!result) return;
  const button = event.currentTarget;
  button.setAttribute("aria-busy", "true");
  try {
    const text = await (await fetchDownload(result.download)).text();
    await navigator.clipboard.writeText(text.replace(/^PrivacyGuard:[^\n]*\n\n/, ""));
    result.taken = true;
    toast(t("copied"));
  } catch (error) {
    showError(error && error.title ? error : { title: t("copyFailedTitle"), action: t("copyFailedAction") });
  } finally { button.removeAttribute("aria-busy"); }
}

export function closeSession() {
  if (!state.session) return;
  const session = state.session.session;
  state.session = null;
  state.edits = 0;
  state.undo = [];
  state.redo = [];
  state.items = new Map();
  state.groupBoxes = new Map();
  state.kept.clear();
  state.filter = "";
  for (const id of ["sheet", "groups", "review-title", "review-warning", "explain"]) $(id).replaceChildren();
  for (const id of ["filter", "manual-text"]) $(id).value = "";
  $("manual").open = false;
  delete $("pick").dataset.text;
  resetSheet();
  window.getSelection()?.removeAllRanges();
  closeSessionById(session);
}

onLeave.push((next) => {
  // The progress page stands between a review and what follows it: a review that is not returned to is closed.
  if (["review", "progress"].includes(state.view) && !["review", "progress"].includes(next)) closeSession();
  if (state.result && next !== "result") {
    state.result = null;
    for (const id of ["compare", "result-tally", "result-list", "result-cats", "result-lead", "save-note"]) $(id).replaceChildren();
  }
  $("pick").hidden = true;
});

leaving.review = () => (state.edits ? { title: t("leaveTitle"), text: t("leaveText"), ok: t("leaveOk") } : null);
leaving.result = () => (state.result && !state.result.taken
  ? { title: t("leaveResultTitle"), text: t("leaveResultText"), ok: t("leaveResultOk"), danger: true } : null);
