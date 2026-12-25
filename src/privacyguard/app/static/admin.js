// Administration: the organization policy draft and the audit log.
import {
  $, api, categoryLabel, confirmDialog, date, el, fact, FORMAT, go, hideError, icon, job, lang, loadOrganization, num,
  renderNotice, saveDownload, show, showError, state, t, toast,
} from "./core.js";

const MODES = ["mandatory", "protect", "optional"];

async function openAdmin() {
  try {
    state.admin = await api("GET", "/api/admin");
  } catch (error) { showError(error); return; }
  const draft = state.admin.draft;
  state.adminProfile = draft.profiles.some((profile) => profile.id === state.adminProfile) ? state.adminProfile : draft.profiles[0].id;
  renderAdmin();
  selectAdminTab(state.adminTab, false);
}

function renderAdmin() {
  const admin = state.admin;
  const org = admin.organization;
  const draft = admin.draft;
  $("admin-state").textContent = org.managed ? t("adminState_managed") : org.source === "local" ? t("adminState_local") : t("adminState_builtin");
  const notice = $("admin-notice");
  if (org.error) renderNotice(notice, org.error);
  else if (!admin.can_apply_local) renderNotice(notice, { title: t("adminState_managed"), detail: t("adminManagedNotice") });
  else notice.hidden = true;
  $("deed-apply").hidden = !admin.can_apply_local;
  $("deed-remove").hidden = !(admin.can_apply_local && org.source === "local");
  $("deed-install").hidden = !admin.machine;
  // Policy fields
  $("pol-name").value = draft.name;
  $("pol-id").value = draft.policy_id;
  $("pol-version").value = draft.version;
  $("pol-default").replaceChildren(...draft.profiles.map((profile) => el("option", { value: profile.id, text: profileName(profile) })));
  $("pol-default").value = draft.default_profile || draft.profiles[0].id;
  $("pol-choice").checked = draft.allow_profile_choice !== false;
  const restore = draft.restore || { mode: "all" };
  $("pol-restore").value = restore.mode;
  $("pol-group").value = restore.group_name || restore.group_sid || "";
  $("pol-group-sid").dataset.sid = restore.group_sid || "";
  $("pol-group-sid").textContent = restore.group_sid ? t("groupFound", restore.group_sid) : "";
  $("pol-group-field").hidden = restore.mode !== "group";
  $("pol-audit").value = (draft.retention && draft.retention.audit_days) || 180;
  renderProfileEditor();
  renderTerms();
  renderPatterns();
  const categories = state.categories.filter((entry) => entry.selectable);
  for (const id of ["term-category", "pattern-category"]) {
    const select = $(id);
    const value = select.value;
    select.replaceChildren(...categories.map((entry) => el("option", { value: entry.id, text: entry.label })));
    select.value = value || (id === "term-category" ? "CORPORATE_PROJECT" : "CORPORATE_ID");
  }
}

const profileName = (profile) => profile.names[lang] || profile.names.ru || profile.id;

function readPolicyForm() {
  const draft = state.admin.draft;
  draft.name = $("pol-name").value.trim();
  draft.policy_id = $("pol-id").value.trim();
  draft.version = Number($("pol-version").value) || 1;
  draft.default_profile = $("pol-default").value;
  draft.allow_profile_choice = $("pol-choice").checked;
  const mode = $("pol-restore").value;
  draft.restore = { mode };
  if (mode === "group") {
    draft.restore.group_sid = $("pol-group-sid").dataset.sid || "";
    draft.restore.group_name = $("pol-group").value.trim();
  }
  draft.retention = { audit_days: Number($("pol-audit").value) || 180 };
  readProfileForm();
}

function currentProfile() {
  return state.admin.draft.profiles.find((profile) => profile.id === state.adminProfile);
}

function renderProfileEditor() {
  const draft = state.admin.draft;
  $("prof-select").replaceChildren(...draft.profiles.map((profile) => el("option", { value: profile.id, text: profileName(profile) })));
  $("prof-select").value = state.adminProfile;
  const profile = currentProfile();
  $("prof-name-ru").value = profile.names.ru || "";
  $("prof-name-kk").value = profile.names.kk || "";
  $("prof-name-en").value = profile.names.en || "";
  $("prof-reversible").checked = profile.reversible !== false;
  $("prof-days").value = profile.retention_days || 365;
  const body = $("prof-table").querySelector("tbody");
  body.replaceChildren(...state.categories.filter((entry) => entry.selectable).map((entry) => {
    const mode = entry.locked ? "mandatory" : (profile.categories[entry.id] || "protect");
    const select = el("select", { "aria-label": `${entry.label}: ${t("colMode")}`, disabled: entry.locked, "data-category": entry.id },
      ...MODES.map((value) => el("option", { value, text: t(`mode${value[0].toUpperCase()}${value.slice(1)}`) })));
    select.value = mode;
    return el("tr", {}, el("th", { scope: "row" }, entry.label, entry.locked ? el("span", { class: "lock", title: t("alwaysHiddenTitle") }, icon("lock")) : null),
      el("td", {}, select));
  }));
}

function readProfileForm() {
  const profile = currentProfile();
  if (!profile) return;
  profile.names = { ru: $("prof-name-ru").value.trim() || profile.id };
  if ($("prof-name-kk").value.trim()) profile.names.kk = $("prof-name-kk").value.trim();
  if ($("prof-name-en").value.trim()) profile.names.en = $("prof-name-en").value.trim();
  profile.reversible = $("prof-reversible").checked;
  profile.retention_days = Math.min(365, Math.max(1, Number($("prof-days").value) || 365));
  for (const select of $("prof-table").querySelectorAll("select")) profile.categories[select.dataset.category] = select.value;
}

function renderTerms() {
  const dictionary = state.admin.draft.dictionary;
  const query = $("term-filter").value.trim().toLocaleLowerCase(t("locale"));
  const terms = dictionary.terms.map((term, index) => ({ ...term, index }))
    .filter((term) => !query || term.term.toLocaleLowerCase(t("locale")).includes(query));
  document.querySelector(".dictionary-head").hidden = !dictionary.terms.length;
  $("term-count").textContent = t("termCount", dictionary.terms.length + dictionary.sealed.length);
  const body = $("term-table").querySelector("tbody");
  if (!terms.length) {
    body.replaceChildren(el("tr", {}, el("td", { colspan: "4", class: "empty", text: query ? t("nothingMatches") : t("termsNone") })));
  } else {
    body.replaceChildren(...terms.slice(0, 500).map((term) => el("tr", {},
      el("td", { text: term.term }), el("td", { text: categoryLabel(term.category) }),
      el("td", { text: term.forms ? "✓" : "" }),
      el("td", {}, el("button", { type: "button", class: "icon-button quiet danger-text", "aria-label": t("termRemove", term.term), title: t("termRemove", term.term),
        onclick: () => { dictionary.terms.splice(term.index, 1); renderTerms(); saveDraft(); } }, icon("trash"))))));
    if (terms.length > 500) body.append(el("tr", {}, el("td", { colspan: "4", class: "hint", text: t("termsHidden") })));
  }
  const sealed = $("sealed-note");
  sealed.hidden = !dictionary.sealed.length;
  if (dictionary.sealed.length) sealed.textContent = t("sealedNote", dictionary.sealed.length);
}

function renderPatterns() {
  const patterns = state.admin.draft.patterns || [];
  const body = $("pattern-table").querySelector("tbody");
  body.replaceChildren(...(patterns.length ? patterns.map((pattern, index) => el("tr", {},
    el("td", { text: pattern.name || pattern.id }), el("td", {}, el("code", { text: pattern.regex })),
    el("td", { text: categoryLabel(pattern.category) }),
    el("td", {}, el("button", { type: "button", class: "icon-button quiet danger-text", "aria-label": t("patternRemove", pattern.name || pattern.id),
      title: t("patternRemove", pattern.name || pattern.id), onclick: () => { patterns.splice(index, 1); renderPatterns(); saveDraft(); } }, icon("trash")))))
    : [el("tr", {}, el("td", { colspan: "4", class: "empty", text: t("patternsNone") }))]));
}

async function saveDraft(quiet = true) {
  readPolicyForm();
  // A field the browser already knows is wrong is named before anything is sent.
  const invalid = ["pol-name", "pol-id", "pol-version", "pol-audit"].map($).find((input) => !input.checkValidity());
  if (invalid) {
    selectAdminTab("policy", false);
    const label = document.querySelector(`label[for="${invalid.id}"]`)?.textContent || "";
    showError({ title: t("draftFieldTitle", label), detail: invalid.id === "pol-id" ? t("polIdRule") : t("draftFieldDetail") });
    invalid.focus();
    return false;
  }
  try {
    const data = await api("POST", "/api/admin/draft", state.admin.draft);
    state.admin.draft = data.draft;
    // A saved draft is valid: an earlier error about it no longer applies (PG-QA-19).
    hideError();
    if (!quiet) toast(t("draftSaved"));
    return true;
  } catch (error) {
    showError(error);
    return false;
  }
}

function selectAdminTab(name, focus = true) {
  state.adminTab = name;
  for (const tab of document.querySelectorAll(".admin-tabs [role=tab]")) {
    const selected = tab.dataset.tab === name;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    if (selected && focus) tab.focus();
  }
  for (const panel of document.querySelectorAll(".admin-panel")) panel.hidden = panel.id !== `panel-${name}`;
  $("pol-save").hidden = name === "test" || name === "audit";
  if (name === "audit") loadAudit(true);
}

async function exportAdmin(kind, button) {
  if (!(await saveDraft())) return;
  try {
    const result = await api("POST", "/api/admin/export", { kind });
    await saveDownload(result.download, result.name, button);
  } catch (error) { showError(error); }
}

async function adminReload(message) {
  await loadOrganization();
  await openAdmin();
  hideError();
  if (message) toast(message);
}

export function setupAdmin() {
  $("open-admin").addEventListener("click", async () => {
    await go("admin");
    if (state.view === "admin") await openAdmin();
  });
  const tabs = [...document.querySelectorAll(".admin-tabs [role=tab]")];
  for (const tab of tabs) {
    tab.addEventListener("click", () => { readPolicyForm(); selectAdminTab(tab.dataset.tab); });
    tab.addEventListener("keydown", (event) => {
      const index = tabs.indexOf(tab);
      const next = event.key === "ArrowRight" ? index + 1 : event.key === "ArrowLeft" ? index - 1 : event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 : null;
      if (next === null) return;
      event.preventDefault();
      const target = tabs[(next + tabs.length) % tabs.length];
      readPolicyForm();
      selectAdminTab(target.dataset.tab);
    });
  }
  $("pol-restore").addEventListener("change", (event) => { $("pol-group-field").hidden = event.target.value !== "group"; });
  // Another name is another group: it has to be found again.
  $("pol-group").addEventListener("input", () => { $("pol-group-sid").dataset.sid = ""; $("pol-group-sid").textContent = ""; });
  $("pol-group-check").addEventListener("click", async () => {
    const name = $("pol-group").value.trim();
    if (!name) { $("pol-group-sid").textContent = t("groupNeeded"); return; }
    try {
      const { sid } = await api("POST", "/api/admin/group", { name });
      $("pol-group-sid").dataset.sid = sid;
      $("pol-group-sid").textContent = t("groupFound", sid);
      state.admin.draft.restore = { mode: "group", group_sid: sid, group_name: name };
    } catch (error) { showError(error); }
  });
  $("pol-save").addEventListener("click", () => saveDraft(false));
  $("pol-apply").addEventListener("click", async () => {
    if (!(await saveDraft())) return;
    if (!(await confirmDialog(t("applyTitle"), t("applyText", state.admin.draft.version), t("applyOk")))) return;
    try { await api("POST", "/api/admin/apply"); await adminReload(t("applied")); } catch (error) { showError(error); }
  });
  $("pol-install").addEventListener("click", async () => {
    if (!(await saveDraft())) return;
    if (!(await confirmDialog(t("installTitle"), t("installText"), t("installOk")))) return;
    try {
      await job(api("POST", "/api/admin/install"), { title: t("installMachine") });
      show("admin");
      await adminReload(t("installed"));
    } catch (error) { showError(error, "admin"); }
  });
  $("pol-export").addEventListener("click", (event) => exportAdmin("deploy", event.currentTarget));
  $("pol-export-source").addEventListener("click", (event) => exportAdmin("source", event.currentTarget));
  $("pol-import").addEventListener("change", async (event) => {
    const file = event.currentTarget.files[0];
    event.currentTarget.value = "";
    if (!file) return;
    try {
      const data = await api("POST", "/api/admin/import", await file.arrayBuffer());
      state.admin.draft = data.draft;
      state.adminProfile = data.draft.profiles[0].id;
      renderAdmin();
      toast(t("draftSaved"));
    } catch (error) { showError(error); }
  });
  $("pol-remove-local").addEventListener("click", async () => {
    if (!(await confirmDialog(t("removeLocalTitle"), t("removeLocalText"), t("removeLocalOk"), true))) return;
    try { await api("POST", "/api/admin/remove-local"); await adminReload(t("removedLocal")); } catch (error) { showError(error); }
  });
  $("pol-reset").addEventListener("click", async () => {
    if (!(await confirmDialog(t("resetTitle"), t("resetText"), t("resetOk"), true))) return;
    try {
      const data = await api("POST", "/api/admin/reset");
      state.admin.draft = data.draft;
      state.adminProfile = data.draft.profiles[0].id;
      renderAdmin();
    } catch (error) { showError(error); }
  });
  // Profiles
  $("prof-select").addEventListener("change", (event) => { readProfileForm(); state.adminProfile = event.target.value; renderProfileEditor(); });
  $("prof-add").addEventListener("click", () => {
    readProfileForm();
    const draft = state.admin.draft;
    let index = draft.profiles.length + 1;
    while (draft.profiles.some((profile) => profile.id === `profile_${index}`)) index += 1;
    const base = currentProfile();
    const profile = { id: `profile_${index}`, names: { ru: `${t("profileNew")} ${index}` }, categories: { ...base.categories },
      reversible: true, retention_days: 365 };
    draft.profiles.push(profile);
    state.adminProfile = profile.id;
    renderAdmin();
    $("prof-name-ru").focus();
  });
  $("prof-remove").addEventListener("click", () => {
    const draft = state.admin.draft;
    if (draft.profiles.length < 2) { showError({ title: t("profileRemoveLast") }); return; }
    draft.profiles = draft.profiles.filter((profile) => profile.id !== state.adminProfile);
    if (!draft.profiles.some((profile) => profile.id === draft.default_profile)) draft.default_profile = draft.profiles[0].id;
    state.adminProfile = draft.profiles[0].id;
    renderAdmin();
  });
  // Dictionary
  $("term-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const term = $("term-text").value.trim();
    if (!term) { showError({ title: t("termEmpty") }); $("term-text").focus(); return; }
    const category = $("term-category").value;
    const terms = state.admin.draft.dictionary.terms;
    if (terms.some((item) => item.term.toLocaleLowerCase() === term.toLocaleLowerCase() && item.category === category)) {
      showError({ title: t("termDuplicate") });
      return;
    }
    terms.push({ term, category, forms: $("term-forms").checked });
    if (await saveDraft()) {
      $("term-text").value = "";
      hideError();
      renderTerms();
      $("term-text").focus();
    } else terms.pop();
  });
  $("term-filter").addEventListener("input", renderTerms);
  $("bulk-file").addEventListener("change", async (event) => {
    const file = event.currentTarget.files[0];
    event.currentTarget.value = "";
    if (file) $("bulk-text").value = await file.text();
  });
  $("bulk-add").addEventListener("click", async () => {
    const text = $("bulk-text").value;
    if (!text.trim()) return;
    if (!(await saveDraft())) return;
    try {
      const data = await api("POST", "/api/admin/terms", { text, category: $("term-category").value, forms: $("term-forms").checked });
      state.admin.draft = data.draft;
      $("bulk-text").value = "";
      renderTerms();
      toast(t("termsAdded", data.added, data.skipped, data.invalid));
    } catch (error) { showError(error); }
  });
  // Patterns
  $("pattern-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = $("pattern-name").value.trim(), regex = $("pattern-regex").value;
    if (!name || !regex) { showError({ title: t("patternNeeded") }); return; }
    const patterns = state.admin.draft.patterns = state.admin.draft.patterns || [];
    let index = patterns.length + 1;
    while (patterns.some((pattern) => pattern.id === `p${index}`)) index += 1;
    patterns.push({ id: `p${index}`, name, category: $("pattern-category").value, regex });
    if (await saveDraft()) {
      $("pattern-name").value = "";
      $("pattern-regex").value = "";
      hideError();
      renderPatterns();
    } else patterns.pop();
  });
  // Test
  $("test-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = $("test-text").value;
    if (!text.trim()) { showError({ title: t("testNeedText") }); return; }
    if (!(await saveDraft())) return;
    try {
      const { findings } = await api("POST", "/api/admin/test", { text });
      const result = $("test-result");
      if (!findings.length) { result.replaceChildren(el("p", { class: "empty", text: t("testNothing") })); return; }
      const marked = el("p", { class: "paper test-paper" });
      let cursor = 0;
      for (const finding of findings) {
        if (finding.start < cursor) continue;
        marked.append(text.slice(cursor, finding.start), el("mark", { class: finding.source === "builtin" ? "" : "is-manual",
          title: `${finding.label} · ${t(`testSource_${finding.source}`)}`, text: text.slice(finding.start, finding.end) }));
        cursor = finding.end;
      }
      marked.append(text.slice(cursor));
      result.replaceChildren(marked, el("ul", { class: "facts" }, ...findings.map((finding) =>
        fact(`${finding.value} — ${finding.label} (${t(`testSource_${finding.source}`)})`, finding.source === "builtin"))));
    } catch (error) { showError(error); }
  });
  // Audit
  $("audit-event").replaceChildren(...["all", "analyze", "protect", "restore", "delete", "revoke", "expire", "policy"]
    .map((value) => el("option", { value: value === "all" ? "" : value, "data-i18n": `event_${value}`, text: t(`event_${value}`) })));
  $("audit-outcome").replaceChildren(...["all", "ok", "failed", "denied"]
    .map((value) => el("option", { value: value === "all" ? "" : value, "data-i18n": `outcome_${value}`, text: t(`outcome_${value}`) })));
  $("audit-form").addEventListener("submit", (event) => { event.preventDefault(); loadAudit(true); });
  $("audit-more").addEventListener("click", () => loadAudit(false));
  $("audit-export").addEventListener("click", async (event) => {
    try {
      const filters = auditFilters();
      const result = await api("POST", "/api/audit/export", filters);
      await saveDownload(result.download, result.name, event.currentTarget);
    } catch (error) { showError(error); }
  });
}

function auditFilters() {
  const day = (id, end) => {
    const value = $(id).value;
    if (!value) return null;
    const time = new Date(`${value}T00:00:00`).getTime() / 1000 + (end ? 86400 : 0);
    return String(Math.floor(time));
  };
  return { from: day("audit-from", false), to: day("audit-to", true), event: $("audit-event").value || null, outcome: $("audit-outcome").value || null };
}

const query = (filters, extra = {}) => {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries({ ...filters, ...extra })) if (value !== null && value !== undefined && value !== "") params.set(key, value);
  const text = params.toString();
  return text ? `?${text}` : "";
};

async function loadAudit(reset) {
  const filters = auditFilters();
  if (reset) state.audit = { offset: 0, entries: [] };
  try {
    const page = await api("GET", `/api/audit${query(filters, { offset: state.audit.offset })}`);
    state.audit.entries.push(...page.entries);
    state.audit.offset += page.entries.length;
    $("audit-more").hidden = state.audit.offset >= page.total;
    renderAuditRows();
    if (reset) {
      const report = await api("GET", `/api/audit/report${query({ from: filters.from, to: filters.to })}`);
      renderReport(report);
      const integrity = await api("GET", "/api/audit/verify");
      const parts = [integrity.ok ? t("auditIntegrityOk", integrity.entries) : t("auditIntegrityBad")];
      if (integrity.write_failures) parts.push(t("auditWriteFailures", integrity.write_failures));
      $("audit-integrity").textContent = parts.join(" ");
      $("audit-integrity").classList.toggle("is-bad", !integrity.ok);
    }
  } catch (error) { showError(error); }
}

function renderAuditRows() {
  const body = $("audit-table").querySelector("tbody");
  if (!state.audit.entries.length) {
    body.replaceChildren(el("tr", {}, el("td", { colspan: "5", class: "empty", text: t("auditEmpty") })));
    return;
  }
  body.replaceChildren(...state.audit.entries.map((entry) => {
    const details = [];
    if (entry.format) details.push(FORMAT[entry.format] || entry.format);
    if (entry.mode) details.push(t(`mode_${entry.mode}`));
    if (entry.coverage === "partial") details.push(t("coverage_partial"));
    if (entry.verified) details.push(t("verified_yes"));
    if (entry.findings) details.push(t("detailsFound", entry.findings));
    if (entry.kept) details.push(t("detailsKept", entry.kept));
    if (entry.code) details.push(entry.code);
    const policy = entry.policy_id ? `${entry.policy_id} v${entry.policy_version}${entry.profile ? ` · ${entry.profile}` : ""}` : "";
    return el("tr", { class: entry.outcome === "ok" ? "" : "is-bad" },
      el("td", { class: "num", text: date(entry.ts, true) }), el("td", { text: t(`event_${entry.event}`) }),
      el("td", { text: t(`outcome_${entry.outcome}`) }), el("td", { text: details.join(" · ") }), el("td", { class: "hint", text: policy }));
  }));
}

function renderReport(report) {
  const operations = report.operations || {};
  const sum = (event, outcome) => (operations[event] || {})[outcome] || 0;
  const failures = Object.values(operations).reduce((total, outcomes) => total + (outcomes.failed || 0) + (outcomes.denied || 0), 0);
  const figure = (label, value) => el("div", { class: "report-figure" }, el("span", { class: "hint", text: label }), el("strong", { class: "num", text: num(value) }));
  const list = (title, entries, label) => entries.length ? el("div", { class: "report-list" }, el("h3", { text: title }),
    el("ul", {}, ...entries.sort((a, b) => b[1] - a[1]).slice(0, 12).map(([key, value]) => el("li", {}, el("span", { text: label(key) }), el("b", { class: "num", text: num(value) }))))) : null;
  $("audit-report").replaceChildren(...[
    figure(t("reportDocuments"), sum("protect", "ok")), figure(t("reportVerified"), report.verified || 0),
    figure(t("reportPartial"), report.partial || 0), figure(t("reportRestores"), sum("restore", "ok")), figure(t("reportFailures"), failures),
    el("div", { class: "report-break" }),
    list(t("reportCategories"), Object.entries(report.categories || {}), categoryLabel),
    list(t("reportFailureCodes"), Object.entries(report.failures || {}), (code) => code),
  ].filter(Boolean));
}
