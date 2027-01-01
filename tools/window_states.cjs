// States of the window that an ordinary run does not reach: late answers, lost connections, edits undone,
// work that would be lost. Each scenario gets a fresh page of a running app; check_window.cjs runs them all.
const assert = require("node:assert/strict");
const { crc32 } = require("node:zlib");

const nav = (page, view) => page.click(`.nav-item[data-go=${view}]`);
const shown = (page) => page.evaluate(() => document.querySelector(".view:not([hidden])").id.slice(5));
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const file = (name, text) => ({ name, mimeType: "text/plain", buffer: Buffer.from(text) });

async function review(page, text) {
  await page.click("#text-open");
  await page.fill("#text-input", text);
  await page.click("#text-form [type=submit]");
  await page.waitForSelector("#view-review:not([hidden])");
  await page.waitForSelector("#sheet [data-index], #sheet .more");
}
async function protect(page, text) {
  await review(page, text);
  await page.click("#protect");
  await page.waitForSelector("#save");
}
// An uncompressed ZIP archive of text parts.
function zip(parts) {
  const local = [], central = [];
  let offset = 0;
  for (const [name, text] of Object.entries(parts)) {
    const data = Buffer.from(text), title = Buffer.from(name);
    const head = Buffer.alloc(26); // From "version needed" on, the same in both records.
    head.writeUInt16LE(20, 0);
    head.writeUInt16LE(33, 8); // 1 January 1980
    head.writeUInt32LE(crc32(data), 10);
    head.writeUInt32LE(data.length, 14);
    head.writeUInt32LE(data.length, 18);
    head.writeUInt16LE(title.length, 22);
    const place = Buffer.alloc(14);
    place.writeUInt32LE(offset, 10);
    local.push(Buffer.from("PK\x03\x04"), head, title, data);
    central.push(Buffer.from("PK\x01\x02\x14\x00", "latin1"), head, place, title);
    offset += 30 + title.length + data.length;
  }
  const directory = Buffer.concat(central), end = Buffer.alloc(22);
  end.write("PK\x05\x06", "latin1");
  end.writeUInt16LE(Object.keys(parts).length, 8);
  end.writeUInt16LE(Object.keys(parts).length, 10);
  end.writeUInt32LE(directory.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...local, directory, end]);
}
function docx(text, title) {
  const xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>';
  const types = "application/vnd.openxmlformats-", office = "http://schemas.openxmlformats.org/";
  return zip({
    "[Content_Types].xml": `${xml}<Types xmlns="${office}package/2006/content-types"><Default Extension="rels" ContentType="${types}package.relationships+xml"/>`
      + `<Override PartName="/word/document.xml" ContentType="${types}officedocument.wordprocessingml.document.main+xml"/>`
      + `<Override PartName="/docProps/core.xml" ContentType="${types}package.core-properties+xml"/></Types>`,
    "_rels/.rels": `${xml}<Relationships xmlns="${office}package/2006/relationships">`
      + `<Relationship Id="r1" Type="${office}officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>`
      + `<Relationship Id="r2" Type="${office}package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>`,
    "word/document.xml": `${xml}<w:document xmlns:w="${office}wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>${text}</w:t></w:r></w:p></w:body></w:document>`,
    "docProps/core.xml": `${xml}<cp:coreProperties xmlns:cp="${office}package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>${title}</dc:title></cp:coreProperties>`,
  });
}
// Holds the first matching request until `go` is called.
async function hold(page, pattern) {
  let go;
  const gate = new Promise((resolve) => { go = resolve; });
  await page.route(pattern, async (route) => { await gate; await route.continue().catch(() => {}); }, { times: 1 });
  return go;
}
// What a drop of files on an element does: whether the page kept the browser from opening them.
const drop = (page, selector, names) => page.evaluate(([target, files]) => {
  const transfer = new DataTransfer();
  for (const name of files) transfer.items.add(new File(["x1@example.org"], name));
  const event = new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: transfer });
  document.querySelector(target).dispatchEvent(event);
  return event.defaultPrevented;
}, [selector, names]);
const answer = (page, ok) => page.click(ok ? "#confirm-ok" : '#confirm button[value="cancel"]');

module.exports = {
  async "a late answer never opens over another page"(page) {
    const go = await hold(page, "**/api/analyze-text");
    await page.click("#text-open");
    await page.fill("#text-input", "a1@example.org");
    await page.click("#text-form [type=submit]");
    await page.waitForSelector("#progress-cancel");
    await nav(page, "help");
    const cancelled = page.waitForRequest(/\/api\/jobs\/\w+\/cancel$/);
    go();
    await cancelled;
    await sleep(900);
    assert.equal(await shown(page), "help");
    await nav(page, "start");
    assert.equal(await page.inputValue("#text-input"), "a1@example.org"); // The text is still there.
  },

  async "a protected copy is not lost without a question"(page) {
    await protect(page, "a1@example.org");
    await nav(page, "history");
    await page.waitForSelector("#confirm[open]");
    await answer(page, false);
    assert.equal(await shown(page), "result");
    await Promise.all([page.waitForEvent("download"), page.click("#save")]);
    await page.waitForFunction(() => document.getElementById("save-note").textContent.includes("Ctrl+J"));
    await nav(page, "history");
    assert.equal(await shown(page), "history");
  },

  async "undo reaches the start after a mark was removed and restored"(page) {
    await review(page, "alpha beta a1@example.org");
    await page.click("#manual summary");
    await page.fill("#manual-text", "beta");
    await page.press("#manual-text", "Enter");
    await page.click(".unmark");
    await page.waitForSelector(".unmark", { state: "detached" });
    await page.click("#undo");
    await page.waitForSelector(".unmark");
    await page.waitForSelector("#undo:enabled");
    await page.click("#undo");
    await page.waitForSelector(".unmark", { state: "detached" });
    await page.waitForSelector("#undo:disabled");
    assert(await page.isHidden("#error"));
    await nav(page, "help"); // Everything is undone: nothing to ask about.
    assert.equal(await shown(page), "help");
  },

  async "Ctrl+Z works from a check box and edits ask before they are dropped"(page) {
    await review(page, "a1@example.org b2@example.org");
    const box = ".values li:first-child input";
    await page.click(box);
    assert(!(await page.isChecked(box)));
    await nav(page, "start");
    await page.waitForSelector("#confirm[open]");
    await answer(page, false);
    await page.focus(box);
    await page.keyboard.press("Control+z");
    await page.waitForFunction((selector) => document.querySelector(selector).checked, box);
    assert(await page.evaluate((selector) => document.activeElement === document.querySelector(selector), box));
  },

  async "an edit keeps the loaded pages and the place in a long document"(page) {
    const lines = Array.from({ length: 2100 }, (_, i) => i).join("\n"); // More than one page of the preview.
    await page.setInputFiles("#file", file("long.txt", `${lines}\nlast@example.org tail`));
    await page.waitForSelector("#sheet [data-index]");
    await page.waitForFunction(() => /^1\D/.test(document.getElementById("mark-pos").textContent));
    await page.click("#next-mark"); // The only mark is on the second page.
    await page.waitForFunction(() => document.activeElement.matches("mark"));
    const before = await page.evaluate(() => [document.querySelectorAll("#sheet [data-index]").length, document.getElementById("sheet").scrollTop]);
    assert.equal(before[0], 2101);
    await page.evaluate(() => { document.querySelector("#sheet [data-index]").id = "probe"; });
    await page.click("#manual summary");
    await page.fill("#manual-text", "tail");
    await page.press("#manual-text", "Enter");
    await page.waitForFunction(() => document.querySelectorAll("#sheet mark").length === 2);
    assert.equal(await page.locator("#sheet [data-index]").count(), 2101);
    assert.equal(await page.locator("#probe").count(), 1); // Untouched paragraphs are not drawn again.
    assert(await page.evaluate((top) => Math.abs(document.getElementById("sheet").scrollTop - top) < 1000, before[1]));
  },

  async "a mark in the document properties appears after the last paragraph"(page) {
    await page.setInputFiles("#file", { name: "notes.docx", mimeType: "application/octet-stream", buffer: docx("a1@example.org", "quartz plan") });
    await page.waitForSelector("#sheet mark");
    const shown = () => page.locator("#sheet [data-index]").count();
    const before = await shown();
    assert(!(await page.textContent("#sheet")).includes("quartz")); // Properties are shown only once something in them is hidden.
    await page.click("#manual summary");
    await page.fill("#manual-text", "quartz");
    await page.press("#manual-text", "Enter");
    await page.waitForFunction(() => [...document.querySelectorAll("#sheet mark")].some((mark) => mark.textContent === "quartz"));
    assert.equal(await shown(), before + 1);
    await page.click("#undo");
    await page.waitForFunction((count) => document.querySelectorAll("#sheet [data-index]").length === count, before);
  },

  async "a value is found in the document, occurrence by occurrence"(page) {
    await review(page, `a1@example.org\n${"filler\n".repeat(80)}a1@example.org`);
    const at = () => page.textContent("#mark-pos");
    await page.hover(".values li");
    await page.click(".locate");
    assert.match(await at(), /^1\D/);
    await page.click(".locate");
    assert.match(await at(), /^2\D/);
    await page.waitForFunction(() => document.getElementById("sheet").scrollTop > 200);
  },

  async "a document that failed to load can be loaded again"(page) {
    await page.route("**/preview*", (route) => route.fulfill({ status: 500, json: {} }), { times: 1 });
    await review(page, "a1@example.org");
    await page.waitForSelector("#error");
    await page.click("#sheet .more .button");
    await page.waitForSelector("#sheet mark");
    assert(await page.isHidden("#error"));
  },

  async "a passing loss of connection keeps the work and its notice goes away"(page) {
    await page.route("**/api/jobs/*", (route) => route.abort(), { times: 2 });
    await review(page, "a1@example.org");
    await page.waitForSelector("#connection", { state: "hidden" });
    assert.equal(await shown(page), "review");
  },

  async "restored values never appear on a page that was left"(page) {
    await protect(page, "a1@example.org");
    const label = await page.evaluate(() => document.querySelector("#compare .stamp").title);
    await nav(page, "restore");
    await answer(page, true);
    const go = await hold(page, "**/api/restore-text");
    await page.click("#restore-text-open");
    await page.fill("#restore-text", label);
    await page.click("#restore-text-form [type=submit]");
    await answer(page, true);
    await nav(page, "help");
    const late = page.waitForResponse("**/api/restore-text");
    go();
    await (await late).finished();
    await sleep(200);
    assert.equal(await page.textContent("#restore-result"), "");
    await nav(page, "restore");
    assert(await page.isHidden("#restore-output"));
    await page.click("#restore-text-form [type=submit]");
    await answer(page, true);
    await page.waitForSelector("#restore-result");
    assert.equal(await page.textContent("#restore-result"), "a1@example.org");
  },

  async "the file list stays within reach and survives a lost answer"(page) {
    await page.setInputFiles("#file", [file("a.txt", "a@example.org"), file("b.txt", "b@example.org"), file("c.exe", "c")]);
    await page.waitForSelector(".batch-pick");
    await page.route("**/api/batch/*", (route) => route.abort(), { times: 1 });
    await nav(page, "start");
    await page.click("#batch-return");
    await page.waitForFunction(() => document.querySelectorAll(".batch-pick").length === 3);
    await page.click("#batch-start");
    await answer(page, true);
    await nav(page, "help");
    await page.waitForFunction(() => document.getElementById("toast").textContent !== "");
    await nav(page, "start");
    await page.click("#batch-return");
    await page.waitForSelector("#batch-export");
    assert.equal(await page.locator("#batch-list .record-actions .icon-button").count(), 2);
  },

  async "files are never opened by the browser and restoration takes one"(page) {
    assert(await drop(page, "#view-start", ["a.txt", "b.txt"]));
    await page.waitForFunction(() => document.querySelectorAll(".batch-pick").length === 2);
    await nav(page, "help");
    assert(await drop(page, "#faq", ["a.txt"]));
    assert.equal(await shown(page), "help");
    await nav(page, "restore");
    assert(await drop(page, "#restore-drop", ["a.txt", "b.txt"]));
    await page.waitForSelector("#error");
    assert(await page.isHidden("#confirm"));
  },

  async "administration saves every change it shows and asks about the rest"(page) {
    await nav(page, "settings");
    await page.click("#open-admin");
    await page.waitForSelector("#pol-save:enabled");
    await page.fill("#pol-name", "Alpha");
    await page.waitForSelector("#admin-unsaved");
    await nav(page, "start");
    await page.waitForSelector("#confirm[open]");
    await answer(page, false);
    assert.equal(await page.inputValue("#pol-name"), "Alpha");
    await page.click("#pol-save");
    await page.waitForSelector("#admin-unsaved", { state: "hidden" });
    await page.click("#tab-dictionary");
    await page.click(".bulk summary");
    await page.fill("#bulk-text", "alpha one\nbeta two\ngamma three");
    await page.click("#bulk-add");
    const rows = (count) => page.waitForFunction((n) => document.querySelectorAll("#term-table tbody button").length === n, count);
    for (const left of [3, 2, 1]) {
      await rows(left);
      await page.click("#term-table tbody tr:first-child button");
    }
    await rows(0);
    await nav(page, "start");
    await nav(page, "settings");
    await page.click("#open-admin");
    await page.waitForSelector("#pol-save:enabled");
    assert.equal(await page.inputValue("#pol-name"), "Alpha");
    assert.equal(await page.locator("#term-table tbody button").count(), 0);
  },

  async "files from Explorer wait while something is being edited"(page, { intake }) {
    await review(page, "a1@example.org");
    await intake({ "waiting.txt": "b2@example.org" });
    await page.waitForSelector("#waiting");
    assert.equal(await shown(page), "review");
    assert.equal(await page.locator("#sheet mark").textContent(), "a1@example.org");
    const closed = [];
    page.on("request", (request) => { if (/\/sessions\/\w+\/close$/.test(request.url())) closed.push(request.url()); });
    await page.click("#waiting-open");
    await page.waitForFunction(() => document.querySelector("#sheet mark")?.textContent === "b2@example.org");
    assert(await page.isHidden("#waiting"));
    assert.equal(closed.length, 1); // The replaced review is released, not kept until it expires.
    await intake({ "cancelled.txt": "c3@example.org" });
    await page.waitForSelector("#waiting");
    const go = await hold(page, "**/api/intake/*/open");
    await page.click("#waiting-open");
    await page.click("#progress-cancel");
    await page.waitForSelector("#view-start:not([hidden])");
    assert.equal(closed.length, 2);
    assert.equal(await page.textContent("#sheet"), ""); // Nothing of it stays behind the start page.
    go();
  },

  async "a list from Explorer is not replaced by a late answer about the old one"(page, { intake }) {
    await page.setInputFiles("#file", [file("old-a.txt", "a@example.org"), file("old-b.txt", "b@example.org")]);
    await page.waitForFunction(() => document.querySelectorAll(".batch-pick").length === 2);
    await page.waitForFunction(() => document.getElementById("batch-progress").hidden);
    const go = await hold(page, "**/api/batch/*");
    await page.setInputFiles("#batch-file", file("old-c.txt", "c@example.org"));
    await intake({ "new-a.txt": "d@example.org", "new-b.txt": "e@example.org", "new-c.txt": "f@example.org" });
    await page.waitForSelector("#waiting");
    await page.click("#waiting-open");
    await answer(page, true);
    const names = () => page.locator(".record-name").allTextContents();
    await page.waitForFunction(() => document.querySelector(".record-name")?.textContent.includes("new-a"));
    go();
    await sleep(900);
    assert.equal((await names()).filter((name) => name.includes("new-")).length, 3);
    assert(await page.isHidden("#error"));
  },

  async "a late save of the draft does not bring back a removed term"(page) {
    const open = async () => {
      await nav(page, "settings");
      await page.click("#open-admin");
      await page.waitForSelector("#pol-save:enabled");
      await page.click("#tab-dictionary");
    };
    const rows = (count) => page.waitForFunction((n) => document.querySelectorAll("#term-table tbody button").length === n, count);
    await open();
    await page.fill("#term-text", "quartz plan");
    await page.press("#term-text", "Enter");
    await rows(1);
    await page.click("#tab-test");
    await page.fill("#test-text", "the quartz plan");
    const go = await hold(page, "**/api/admin/draft");
    await page.press("#test-text", "Tab");
    await page.click("#test-form [type=submit]");
    await page.click("#tab-dictionary");
    await page.click("#term-table tbody button");
    await sleep(600);
    go();
    await rows(0);
    await page.waitForLoadState("networkidle");
    await nav(page, "start");
    await open();
    await rows(0);
  },

  async "a deleted record leaves its neighbours and the focus in place"(page) {
    for (const value of ["a1@example.org", "b2@example.org"]) {
      await nav(page, "start");
      if (await page.isVisible("#confirm")) await answer(page, true);
      await protect(page, value);
    }
    await nav(page, "history");
    await answer(page, true);
    await page.waitForFunction(() => document.querySelectorAll("#history .record").length >= 2);
    const count = await page.locator("#history .record").count();
    await page.click("#history .record:nth-of-type(2) .icon-button");
    await page.click(".menu .button:last-child");
    await answer(page, true);
    await page.waitForFunction((n) => document.querySelectorAll("#history .record").length === n, count - 1);
    await page.waitForFunction(() => document.activeElement.matches("#history .icon-button"));
    await page.fill("#history-filter", "x");
    assert(await page.isHidden("#history-clear"));
  },
};
