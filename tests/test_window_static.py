"""Window stylesheet: both themes define every colour token, and the dark theme is the same
whether the person chose it or Windows is dark (D-29, D-60)."""

import json
import re
import shutil
import subprocess
from importlib import resources

import pytest

STATIC = resources.files("privacyguard.app").joinpath("static")
CSS = STATIC.joinpath("app.css").read_text(encoding="utf-8")
HTML = STATIC.joinpath("index.html").read_text(encoding="utf-8")
I18N = STATIC.joinpath("i18n.js").read_text(encoding="utf-8")
MODULES = {item.name: item.read_text(encoding="utf-8") for item in STATIC.iterdir() if item.name.endswith(".js")}
SCRIPT = "\n".join(text for name, text in MODULES.items() if name != "i18n.js")


def _block(selector: str) -> dict[str, str]:
    start = CSS.index(selector + " {") + len(selector) + 2
    body = CSS[start:CSS.index("}", start)]
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", body))


def test_light_and_dark_themes_define_the_same_tokens():
    light = _block(":root")
    dark = _block(':root[data-theme="dark"]')
    system_dark = _block('  :root[data-theme="system"]')
    assert len(light) > 40
    assert set(light) == set(dark)
    assert dark == system_dark


def _contrast(first: str, second: str) -> float:
    def luminance(colour: str) -> float:
        channels = (int(colour[index:index + 2], 16) / 255 for index in (1, 3, 5))
        red, green, blue = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue
    light, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


@pytest.mark.parametrize("theme", [":root", ':root[data-theme="dark"]'])
def test_colours_meet_wcag_contrast(theme):
    colour = _block(theme)
    text = [(ink, ground) for ink in ("ink", "ink-2", "ink-3") for ground in ("desk", "surface", "surface-2")]
    text += [("chrome-ink", "chrome"), ("chrome-ink-2", "chrome"), ("accent-ink", "accent-fill"), ("bad-ink", "bad"),
             ("bad", "surface"), ("warn", "surface"), ("ink-2", "warn-soft"), ("ink-2", "bad-soft"),
             ("paper-ink", "paper"), ("paper-ink", "mark-bg"), ("paper-ink", "manual-bg"), ("stamp-ink", "stamp-bg")]
    # Field borders, focus and state marks carry meaning without text (WCAG 1.4.11).
    marks = [("line-field", "surface"), ("focus", "desk"), ("focus", "surface"), ("kept-edge", "paper"), ("warn-dot", "surface")]
    for pairs, least in ((text, 4.5), (marks, 3)):
        for ink, ground in pairs:
            assert _contrast(colour[f"--{ink}"], colour[f"--{ground}"]) >= least, (ink, ground)


def test_stylesheet_loads_nothing_external():
    assert not re.search(r"url\((?!\"data:)", CSS)
    assert "@import" not in CSS


def test_window_loads_only_its_own_scripts_and_styles():
    for source in re.findall(r'(?:src|href)="([^"#]+)"', HTML):
        assert source.startswith("/") and not source.startswith("//")
    # No inline script or event handler attribute: CSP 'self' would refuse them (D-10).
    assert "<script>" not in HTML and not re.search(r"<[^>]*\son[a-z]+=", HTML)


def test_server_serves_every_window_module_and_each_import_exists():
    from privacyguard.app.server import _STATIC

    assert {name for name, _ in _STATIC.values()} == {item.name for item in STATIC.iterdir()}
    for name, text in MODULES.items():
        for names, source in re.findall(r'^import \{([^}]+)\} from "\./([\w.]+)";$', text, re.M):
            for imported in filter(None, (part.strip() for part in names.split(","))):
                assert re.search(rf"^export (?:let|const|(?:async )?function) {re.escape(imported)}(?![\w$])",
                                 MODULES[source], re.M), (name, imported)


def test_script_and_page_agree_on_elements_and_icons():
    ids = re.findall(r'\sid="([^"]+)"', HTML)
    assert len(ids) == len(set(ids))
    assert set(re.findall(r'\$\("([\w-]+)"\)', SCRIPT)) <= set(ids)
    symbols = {name[2:] for name in ids if name.startswith("i-")}
    used = set(re.findall(r'href="#i-([\w-]+)"', HTML)) | set(re.findall(r'icon(?:\(|: )"([\w-]+)"', SCRIPT))
    used |= {name for pair in re.findall(r'icon\([^()"]*\? "([\w-]+)" : "([\w-]+)"\)', SCRIPT) for name in pair}
    assert used == symbols


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js evaluates the dictionaries")
def test_every_language_defines_every_interface_text():
    script = (I18N + ";const d=I18N;"
              "console.log(JSON.stringify(Object.fromEntries(Object.entries(d).map(([k,v])=>"
              "[k,Object.fromEntries(Object.entries(v).map(([n,x])=>[n,typeof x==='function'?'fn':"
              "Array.isArray(x)?x.length:typeof x]))]))))")
    shapes = json.loads(subprocess.run(["node", "--input-type=module", "-"], input=script, capture_output=True, text=True, check=True,
                                       encoding="utf-8").stdout)
    assert set(shapes) == {"ru", "kk", "en"}
    assert shapes["ru"] == shapes["kk"] == shapes["en"]
    used = set(re.findall(r'data-i18n="(\w+)"', HTML))
    for pairs in re.findall(r'data-i18n-attr="([^"]+)"', HTML):
        used |= {pair.split(":")[1] for pair in pairs.split(";")}
    used |= set(re.findall(r'\bt\("(\w+)"', SCRIPT))
    assert used - set(shapes["ru"]) == set()


def test_interface_text_never_names_internal_mechanisms():
    """Plain language (product-ux): the window does not say token, regex, Vault or worker."""
    text = re.sub(r"sandbox_appcontainer[^\n]*", "", I18N)
    for word in ("token", "regex", "Vault", "worker", "SHA-256"):
        assert word not in text


def test_every_error_code_has_three_languages():
    from privacyguard.messages import _MESSAGES, LANGUAGES

    for code, entry in _MESSAGES.items():
        assert set(entry) == set(LANGUAGES), code
        assert all(item.title and item.action for item in entry.values()), code


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js exercises the download handler")
def test_download_request_is_not_a_save_receipt():
    core = MODULES["core.js"]
    handler = core[core.index("export async function fetchDownload"):core.index("// Categories and organization")]
    script = """
import assert from "node:assert/strict";
const button = { setAttribute() {}, removeAttribute() {} };
const $ = () => button, token = "test", t = key => key;
const hideError = () => {}, toast = () => {}, setTimeout = callback => callback();
const document = { body: { append() {} } };
let mode, failure, calls = 0, removed = 0;
const showError = error => { failure = error.title; };
const request = async () => new Response("abc", { headers: { "Content-Length": mode === "short" ? 4 : 3 } });
const prepare = async () => { calls++; return { download: "id", name: "copy.txt" }; };
const el = () => ({
  addEventListener(_, listener) { this.listener = listener; },
  click() {
    if (mode === "denied") throw new DOMException("secret", "NotAllowedError");
    this.listener({ defaultPrevented: mode === "cancel" });
  },
  remove() { removed++; }
});
""" + handler + """
for (const [scenario, expected] of [["short", "downloadFailed"], ["denied", "downloadFailed"],
    ["cancel", "downloadCancelled"], ["silent-denial", "downloadRequested"], ["retry", "downloadRequested"]]) {
  mode = scenario;
  const attempt = saveDownload(button, prepare);
  assert.equal(await saveDownload(button, prepare), undefined);
  assert.equal(await attempt, expected);
  if (expected === "downloadFailed") assert.equal(failure, expected);
}
assert.equal(calls, 5);
assert.equal(removed, 4);
"""
    subprocess.run(["node", "--input-type=module", "-"], input=script, text=True, check=True, encoding="utf-8")


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js exercises the job handler")
def test_job_belongs_to_the_page_that_waits_for_it():
    """A cancelled or lost job never returns a result to another page, and no second job starts beside it."""
    core = MODULES["core.js"]
    handler = core[core.index("const CANCELLED"):core.index("export function setText")]
    script = """
import assert from "node:assert/strict";
const nodes = {}, $ = id => nodes[id] ??= {}, show = () => {}, setProgress = () => {};
const sleep = () => new Promise(resolve => setImmediate(resolve));
const SLOW_MS = 1;
let answers = [], calls = [], closed = [];
const closeSessionById = id => closed.push(id);
const api = async (method, path) => {
  calls.push(`${method} ${path}`);
  if (method === "POST") return {};
  const answer = answers.shift();
  if (answer.lost) throw answer;
  return answer;
};
""" + handler + """
const title = "t", lost = { lost: true }, done = { state: "done", result: { session: "s" } };
const settle = async () => { for (let i = 0; i < 5; i++) await sleep(); };

// Lost answers are asked again; a second job is refused meanwhile.
answers = [lost, { state: "running" }, lost, done];
const first = job(async () => ({ job: "a" }), { title });
await assert.rejects(job(async () => assert.fail("started"), { title }), error => error === BUSY);
assert.deepEqual(await first, { session: "s" });
assert.equal(activeJob, null);

// The loss becomes an error only when it lasts.
answers = Array(LOST_POLLS + 1).fill(lost);
await assert.rejects(job(async () => ({ job: "b" }), { title }), error => error === lost);

// Cancelled before the program answered: the job is stopped as soon as its name is known.
let start;
calls = [];
const early = job(() => new Promise(resolve => { start = resolve; }), { title, cancellable: true });
await settle();
$("progress-cancel").onclick();
await assert.rejects(early, error => error === CANCELLED);
assert.equal(activeJob, null);
start({ job: "c" });
await settle();
assert.deepEqual(calls, ["POST /api/jobs/c/cancel"]);

// Cancelled while a finished document is on its way: the document is released.
let arrive;
answers = [{ then(resolve) { arrive = () => resolve(done); } }];
const late = job(async () => ({ job: "d" }), { title, cancellable: true });
await settle();
activeJob.cancel();
await assert.rejects(late, error => error === CANCELLED);
arrive();
await settle();
assert.deepEqual(closed, ["s"]);

// A refusal of the start and a failure of the job reach the caller and free the window.
const refused = { title: "no" };
await assert.rejects(job(async () => { throw refused; }, { title }), error => error === refused);
answers = [{ state: "failed", error: refused }];
await assert.rejects(job(async () => ({ job: "e" }), { title }), error => error === refused);
assert.equal(activeJob, null);
""".replace("export let", "let")
    subprocess.run(["node", "--input-type=module", "-"], input=script.replace("export async", "async"), text=True, check=True,
                   encoding="utf-8")
