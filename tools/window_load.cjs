// Development only (E4). The page of an installed app while a full list is processed: how fast it answers,
// whether progress, refusals, cancellation and a lost program are shown, and what a new start brings back.
// node tools/window_load.cjs <folder of synthetic files> [receipt.json]; PRIVACYGUARD_RUNTIME as in check_window.cjs.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { spawn } = require("node:child_process");
const { once } = require("node:events");

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const runtime = process.env.PRIVACYGUARD_RUNTIME;
const files = fs.readdirSync(process.argv[2]).sort().map((name) => path.join(process.argv[2], name));
const middle = (values, share) => values.length ? Math.round(values.sort((a, b) => a - b)[Math.min(values.length - 1, Math.floor(values.length * share))]) : null;
const summary = (values) => ({ count: values.length, p50_ms: middle(values, 0.5), p95_ms: middle(values, 0.95), max_ms: middle(values, 1) });

async function start(home) {
  const child = spawn(path.join(runtime, "python.exe"), ["-I", "-m", "privacyguard.app", "--no-window", "--home", home],
    { windowsHide: true, stdio: ["ignore", "pipe", "ignore"] });
  const [data] = await once(child.stdout, "data", { signal: AbortSignal.timeout(120000) });
  return { child, url: data.toString().trim() };
}

async function open(browser, url, errors) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 860 } });
  page.setDefaultTimeout(60000);
  page.on("pageerror", () => errors.push("script"));
  await page.addInitScript(() => {
    window.csp = 0;
    window.long = [];
    document.addEventListener("securitypolicyviolation", () => window.csp++);
    new PerformanceObserver((list) => window.long.push(...list.getEntries().map((entry) => entry.duration))).observe({ type: "longtask" });
  });
  await page.goto(url);
  await page.waitForFunction(() => document.getElementById("version").textContent);
  await page.click(".nav-item[data-go=settings]");
  await page.click("[name=language][value=en] + span");
  await page.waitForFunction(() => document.documentElement.lang === "en");
  return page;
}

// From a click to the second frame after the page shows its result.
const respond = (page, selector, done) => page.evaluate(([selector, done]) => new Promise((resolve) => {
  const from = performance.now();
  document.querySelector(selector).click();
  const look = () => (document.querySelector(done) ? requestAnimationFrame(() => requestAnimationFrame(() => resolve(performance.now() - from))) : requestAnimationFrame(look));
  look();
}), [selector, done]);

async function main() {
  const home = fs.mkdtempSync(path.join(require("node:os").tmpdir(), "pg-load-"));
  const errors = [], receipt = { files: files.length };
  const browser = await chromium.launch({ channel: "msedge" });
  let app = await start(home);
  try {
    let page = await open(browser, app.url, errors);
    const text = (selector) => page.textContent(selector);
    const states = () => page.evaluate(() => Object.fromEntries([...document.querySelectorAll("#batch-filter [data-status]")].map((node) => [node.dataset.status, Number(node.querySelector("b").textContent.replace(/\D/g, ""))])));
    await page.click(".nav-item[data-go=start]");
    let from = Date.now();
    await page.setInputFiles("#file", files);
    await page.waitForSelector("#batch-start:not([hidden])", { timeout: 120000 });
    receipt.add_seconds = (Date.now() - from) / 1000;
    await page.click("#batch-start");
    await page.click("#confirm-ok");
    await page.waitForSelector("#batch-cancel:not([hidden])");
    const moves = [], progress = [], filters = [];
    const watch = async (until) => {
      for (let turn = 0; ; turn += 1) {
        const line = await text("#batch-progress-text");
        const [done, total] = (line.match(/\d+/g) || []).map(Number);
        progress.push(done);
        assert(total === files.length || !line, line);
        if (await until(done)) return;
        moves.push(await respond(page, ".nav-item[data-go=settings]", "#view-settings:not([hidden])"));
        moves.push(await respond(page, ".nav-item[data-go=start]", "#view-start:not([hidden])"));
        moves.push(await respond(page, "#batch-return", "#view-batch:not([hidden])"));
        if (turn % 3 === 0 && await page.locator("#batch-filter [data-status=queued]").count()) {
          filters.push(await respond(page, "#batch-filter [data-status=queued]", "#batch-filter [data-status=queued][aria-pressed=true]"));
          filters.push(await respond(page, "#batch-filter [data-status=all]", "#batch-filter [data-status=all][aria-pressed=true]"));
        }
        await sleep(700);
      }
    };
    from = Date.now();
    await watch((done) => done >= files.length / 3);
    from = Date.now();
    await page.click("#batch-cancel");
    await page.waitForSelector("#batch-retry:not([hidden])", { timeout: 120000 });
    receipt.cancel_to_rest_ms = Date.now() - from;
    receipt.after_cancel = await states();
    assert(receipt.after_cancel.cancelled > 0 && !receipt.after_cancel.queued && !receipt.after_cancel.running);
    await page.click("#batch-retry");
    await page.waitForSelector("#batch-cancel:not([hidden])");
    await watch(async () => page.evaluate(() => document.getElementById("batch-cancel").hidden));
    receipt.finished = await states();
    receipt.summary = await text("#batch-summary");
    receipt.reasons = await page.evaluate(() => [...new Set([...document.querySelectorAll("#batch-list .record")].filter((row) => /bad|warn|off/.test(row.querySelector(".status").className)).map((row) => `${row.querySelector(".status").textContent}: ${row.querySelector(".record-meta").textContent.split(" · ")[0]}`))]);
    receipt.navigation = summary(moves);
    receipt.filter = summary(filters);
    receipt.long_tasks = summary(await page.evaluate(() => window.long));
    assert.equal(await page.evaluate(() => window.csp), 0);

    // Every restorable copy is in the history of a new start.
    const restorable = await page.evaluate(() => [...document.querySelectorAll("#batch-list .record")].filter((row) => row.querySelector(".icon-button") && !row.querySelector(".status.warn") && row.querySelector(".format").dataset.format !== "pdf").length);
    const restart = async () => {
      app.child.kill();
      if (app.child.exitCode === null && app.child.signalCode === null) await once(app.child, "exit");
      const old = page;
      app = await start(home);
      page = await open(browser, app.url, errors);
      await old.close({ runBeforeUnload: false });
      from = Date.now();
      await page.click(".nav-item[data-go=history]");
      await page.waitForSelector("#history .record");
      return { records: await page.locator("#history .record").count(), shown_ms: Date.now() - from };
    };
    receipt.history_after_restart = { ...await restart(), restorable };
    assert.equal(receipt.history_after_restart.records, restorable);

    // The program ends while files are processed: the page says so. Finished copies were never saved, their
    // records stay; the file in work leaves no record.
    await page.click(".nav-item[data-go=start]");
    await page.setInputFiles("#file", files);
    await page.click("#batch-start");
    await page.click("#confirm-ok");
    await page.waitForSelector("#batch-cancel:not([hidden])"); // Until then the line still counts added files.
    await page.waitForFunction(() => Number((document.getElementById("batch-progress-text").textContent.match(/\d+/) || [0])[0]) >= 5, null, { timeout: 120000 });
    app.child.kill();
    await once(app.child, "exit");
    from = Date.now();
    await page.waitForSelector("#connection:not([hidden])");
    receipt.lost_program_shown_ms = Date.now() - from;
    receipt.lost_program_text = await page.evaluate(() => [...document.getElementById("connection").querySelectorAll("*")].filter((node) => !node.children.length).map((node) => node.textContent.trim()).filter(Boolean).join(" "));
    receipt.history_after_kill = await restart();
    assert(receipt.history_after_kill.records >= restorable + 3); // Two of the five were refused or repeated at once.
    assert.deepEqual(errors, []);
    receipt.passed = true;
  } finally {
    await browser.close();
    app.child.kill();
    if (app.child.exitCode === null && app.child.signalCode === null) await once(app.child, "exit");
    fs.rmSync(home, { recursive: true, maxRetries: 10, retryDelay: 200 });
    console.log(JSON.stringify(receipt, null, 1));
    if (process.argv[3]) fs.writeFileSync(process.argv[3], JSON.stringify(receipt, null, 1) + "\n");
  }
}

main().catch((error) => { console.error(error.name, error.message.slice(0, 600), error.stack.split("\n").find((line) => line.includes("window_load.cjs"))); process.exitCode = 1; });
