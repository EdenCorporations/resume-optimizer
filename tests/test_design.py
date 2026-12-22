"""Design tokens meet WCAG AA contrast, and the front end stays free of markup injection."""

from __future__ import annotations

import json
import re

import pytest

from tests.conftest import ROOT

CSS = (ROOT / "public/static/css/app.css").read_text(encoding="utf-8")
JS = sorted((ROOT / "public/static/js").glob("*.js"))


def tokens(selector: str) -> dict[str, str]:
    block = CSS.split(selector + " {", 1)[1].split("}", 1)[0]
    return dict(re.findall(r"--([\w-]+): (#[0-9a-f]{6});", block))


LIGHT = tokens(":root")
DARK = {**LIGHT, **tokens(':root[data-theme="dark"]')}


def luminance(color: str) -> float:
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("theme", [LIGHT, DARK], ids=["light", "dark"])
@pytest.mark.parametrize("front,back,ratio", [
    ("ink", "sheet", 4.5), ("ink", "desk", 4.5), ("ink-soft", "sheet", 4.5), ("ink-soft", "desk", 4.5),
    ("alert", "sheet", 4.5), ("alert", "desk", 4.5), ("marker-ink", "marker", 4.5), ("sheet", "ink", 4.5),
    ("edge", "sheet", 3), ("edge", "desk", 3),
])
def test_contrast(theme, front, back, ratio):
    assert contrast(theme[front], theme[back]) >= ratio


def test_design_document_lists_the_real_tokens():
    text = (ROOT / "DESIGN.md").read_text(encoding="utf-8")
    for name in ("desk", "sheet", "ink", "ink-soft", "line", "edge", "marker", "marker-ink", "alert"):
        assert f"| `--{name}` | `{LIGHT[name].upper()}` | `{DARK[name].upper()}` |" in text


@pytest.mark.parametrize("path", JS, ids=lambda path: path.name)
def test_scripts_never_build_html_from_strings(path):
    source = path.read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function", source)


def test_reduced_motion_is_respected():
    assert "prefers-reduced-motion: reduce" in CSS


def test_templates_have_no_inline_script_or_style():
    for path in (ROOT / "templates").glob("*.html"):
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"\sstyle=|\son\w+=|<style", source), path.name
        for attributes in re.findall(r"<script([^>]*)>", source):
            assert "src=" in attributes or "application/json" in attributes


def test_vercel_configuration():
    config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    assert "builds" not in config, "functions and builds cannot be combined"
    assert config["functions"]["app.py"]["maxDuration"] == 60
