// Development only. Run against a fresh per-user scratch install, never a personal data directory.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { spawn } = require("node:child_process");
const { once } = require("node:events");

async function check(page, language, url) {
  const errors = [];
  page.on("pageerror", () => errors.push("script"));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push("console");
  });
  await page.addInitScript({ path: require.resolve("axe-core/axe.min.js") });
  await page.addInitScript(() => {
    window.csp = 0;
    document.addEventListener("securitypolicyviolation", () => window.csp++);
  });
  const click = (selector) => page.click(selector);
  const key = (value) => page.keyboard.press(value);
  const active = (selector) => page.evaluate((s) => document.activeElement.matches(s), selector);
  async function audit(view) {
    const result = await page.evaluate(async () => {
      const report = await axe.run({ runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"] } });
      return [document.documentElement.scrollWidth, window.csp, report.violations.map((v) => v.id)];
    });
    assert.deepEqual(result, [375, 0, []], view);
  }
  async function download(selector) {
    const [file] = await Promise.all([page.waitForEvent("download"), click(selector)]);
    return fs.readFileSync(await file.path());
  }
  const navigate = (view) => click(".nav-item[data-go=" + view + "]");
  await page.goto(url);
  await page.waitForSelector("#text-open");
  await navigate("settings");
  await click("[name=language][value=" + language + "] + span");
  await page.waitForFunction((lang) => document.documentElement.lang === lang, language);
  await click("[name=theme][value=" + (language === "ru" ? "light" : "dark") + "] + span");
  await audit("settings");
  await click("#open-admin");
  await page.waitForSelector("#admin-title");
  await audit("admin");
  await navigate("start");
  await audit("start");
  await click("#text-open");
  const source = "quartz " + Array.from({ length: 105 }, (_, i) => "qa" + i + "@example.org").join("\n");
  await page.fill("#text-input", source);
  await click("#text-form [type=submit]");
  await page.waitForSelector(".group-toggle");
  await audit("review");
  await page.fill("#filter", "qa");
  await page.focus(".group-toggle");
  await key("Enter");
  assert(await active('.group-toggle[aria-expanded="false"]:focus-visible'));
  await key("Enter");
  await page.focus(".values-more button");
  await key("Enter");
  assert(await active(".values li:nth-child(101) input"));
  await key("Space");
  await click("[data-only=kept]");
  await page.focus(".values input:enabled");
  await key("Space");
  assert(await active("[data-only=kept]"));
  assert.equal(await page.locator(".values li").count(), 0);
  await click("[data-only=all]");
  await page.fill("#filter", "");
  await click("#manual summary");
  await page.fill("#manual-text", "quartz");
  let release;
  const pending = new Promise((resolve) => { release = resolve; });
  await page.route("**/manual", async (route) => { await pending; await route.continue(); });
  await page.press("#manual-text", "Enter");
  await page.waitForSelector("#protect:disabled");
  await page.fill("#manual-text", "next");
  release();
  await page.waitForSelector(".unmark");
  await page.waitForSelector("#protect:enabled");
  assert.equal(await page.inputValue("#manual-text"), "next");
  await click("#undo");
  await page.waitForSelector("#redo:enabled");
  await click("#redo");
  await page.waitForSelector(".unmark");
  await click("#protect");
  await page.waitForSelector("#save");
  await audit("result");
  const buffer = await download("#save");
  assert(!buffer.includes("qa1@example.org"));
  await navigate("history");
  await page.fill("#history-filter", "nomatch");
  assert.match(await page.textContent("#history-count"), /0/);
  await page.fill("#history-filter", "");
  await audit("history");
  await click("#history .record-actions .button");
  await page.waitForFunction(() => Boolean(document.getElementById("restore-file-record").value));
  const restore = () => page.setInputFiles("#restore-file", { name: "safe.txt", mimeType: "text/plain", buffer });
  await restore();
  await page.waitForSelector("#confirm-ok");
  await audit("confirmation");
  await key("Escape");
  assert(await page.isHidden("#restore-output"));
  await restore();
  await click("#confirm-ok");
  await page.waitForSelector("#restore-action");
  assert.equal((await download("#restore-action")).toString(), source);
  await audit("restored");
  await navigate("start");
  await page.setInputFiles("#file", ["one.txt", "two.txt", "bad.exe"].map((name) =>
    ({ name, mimeType: "text/plain", buffer: Buffer.from(name + " a@example.org") })));
  await page.focus("#batch-filter button:last-child");
  await key("Enter");
  assert(await active('#batch-filter [aria-pressed="true"]'));
  await click("#batch-all");
  await click("#batch-filter button:first-child");
  assert.equal(await page.locator(".batch-pick:checked").count(), 1);
  await audit("batch");
  await click("#batch-remove");
  await key("Escape");
  await click("#batch-remove");
  await click("#confirm-ok");
  await page.waitForFunction(() => document.querySelectorAll(".batch-pick").length === 2);
  await click("#batch-start");
  await click("#confirm-ok");
  await page.waitForSelector("#batch-summary");
  assert.deepEqual(errors, []);
  const close = async () => { await click("#batch-clear"); await click("#confirm-ok"); };
  await page.route("**/api/batch/*", (route) => route.fulfill({ status: 409, json: {} }), { times: 1 });
  await close();
  await page.waitForSelector("#error");
  assert.equal(await page.locator(".batch-pick").count(), 2);
  await close();
  await page.waitForSelector(".batch-pick", { state: "detached" });
  assert(await active("#batch-add"));
  assert.equal(await page.evaluate(() => window.csp), 0);
}

async function main() {
  const runtime = process.env.PRIVACYGUARD_RUNTIME;
  assert(runtime && path.isAbsolute(runtime));
  const browser = await chromium.launch({ channel: "msedge" });
  try {
    for (const language of ["ru", "kk", "en"]) {
      const home = fs.mkdtempSync(path.join(require("node:os").tmpdir(), "pg-window-"));
      const child = spawn(path.join(runtime, "python.exe"), ["-I", "-m", "privacyguard.app", "--no-window", "--home", home],
        { windowsHide: true, stdio: ["ignore", "pipe", "ignore"] });
      const exit = once(child, "exit");
      try {
        const [data] = await once(child.stdout, "data", { signal: AbortSignal.timeout(60000) });
        const url = data.toString().trim();
        assert(/^http:\/\/127\.0\.0\.1:\d+\/#/.test(url));
        const page = await browser.newPage({ viewport: { width: 375, height: 800 }, reducedMotion: "reduce", deviceScaleFactor: 1.5 });
        page.setDefaultTimeout(60000);
        await check(page, language, url);
        await page.close();
        console.log(language, browser.version(), "passed");
      } finally {
        child.kill();
        await exit;
        fs.rmSync(home, { recursive: true, maxRetries: 3 });
      }
    }
  } finally { await browser.close(); }
}

main().catch((error) => { console.error(error.name, error.stack.split("\n").find((line) => line.includes("check_window.cjs"))); process.exitCode = 1; });
