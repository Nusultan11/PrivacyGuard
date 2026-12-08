"""Window stylesheet: both themes define every colour token, and the dark theme is the same
whether the person chose it or Windows is dark (D-29)."""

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
SCRIPT = STATIC.joinpath("app.js").read_text(encoding="utf-8")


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


def test_stylesheet_loads_nothing_external():
    assert not re.search(r"url\((?!\"data:)", CSS)
    assert "@import" not in CSS


def test_window_loads_only_its_own_scripts_and_styles():
    for source in re.findall(r'(?:src|href)="([^"#]+)"', HTML):
        assert source.startswith("/") and not source.startswith("//")
    # No inline script or event handler attribute: CSP 'self' would refuse them (D-10).
    assert "<script>" not in HTML and not re.search(r"<[^>]*\son[a-z]+=", HTML)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js evaluates the dictionaries")
def test_every_language_defines_every_interface_text():
    script = ("global.window={};" + I18N + ";const d=window.PG_I18N;"
              "console.log(JSON.stringify(Object.fromEntries(Object.entries(d).map(([k,v])=>"
              "[k,Object.fromEntries(Object.entries(v).map(([n,x])=>[n,typeof x==='function'?'fn':"
              "Array.isArray(x)?x.length:typeof x]))]))))")
    shapes = json.loads(subprocess.run(["node", "-"], input=script, capture_output=True, text=True, check=True,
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
