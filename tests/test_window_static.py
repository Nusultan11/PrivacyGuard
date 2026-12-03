"""Window stylesheet: both themes define every colour token, and the dark theme is the same
whether the person chose it or Windows is dark (D-29)."""

import re
from importlib import resources

CSS = resources.files("privacyguard.app").joinpath("static", "app.css").read_text(encoding="utf-8")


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
