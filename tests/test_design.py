"""Design tokens meet WCAG AA contrast, motion follows the plan, and no markup is built from strings."""

from __future__ import annotations

import json
import re

import pytest

from tests.conftest import ROOT

CSS = (ROOT / "public/static/css/app.css").read_text(encoding="utf-8")
JS = sorted((ROOT / "public/static/js").glob("*.js"))
DESIGN = (ROOT / "DESIGN.md").read_text(encoding="utf-8")
ROOT_BLOCK = CSS.split(":root {", 1)[1].split("}", 1)[0]
TOKENS = dict(re.findall(r"--([\w-]+): (#[0-9a-f]{6});", ROOT_BLOCK))


def luminance(color: str) -> float:
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("front,back,ratio", [
    ("print", "paper", 4.5), ("soft", "paper", 4.5), ("pencil", "paper", 4.5), ("ink", "paper", 4.5), ("heading", "paper", 4.5),
    ("alert", "paper", 4.5), ("paper", "cover", 4.5), ("paper", "spine", 4.5), ("paper", "ink", 4.5), ("paper", "ink-deep", 4.5),
    ("ink-deep", "field", 4.5), ("soft", "field", 4.5), ("print", "field", 4.5), ("pencil", "field", 3),
])
def test_contrast(front, back, ratio):
    assert contrast(TOKENS[front], TOKENS[back]) >= ratio


def test_both_greys_of_the_pencil_texture_are_readable():
    greys = re.search(r"repeating-linear-gradient\(112deg, (#\w{6}) [^#]*(#\w{6})", CSS).groups()
    assert all(contrast(grey, TOKENS["paper"]) >= 4.5 for grey in greys)


def test_design_document_lists_the_real_tokens():
    for name, value in TOKENS.items():
        assert f"| `--{name}` | `{value.upper()}` |" in DESIGN, name


def test_colours_come_from_tokens_that_exist():
    assert set(re.findall(r"var\(--([\w-]+)\)", CSS)) <= set(re.findall(r"--([\w-]+):", ROOT_BLOCK)) | {"c1", "c2", "c3"}


def test_margin_marks_are_graphite_and_not_red():
    assert "color: var(--pencil)" in CSS.split(".mark {", 1)[1].split("}", 1)[0]
    assert "cover" not in "".join(re.findall(r"\.mark[^{]*\{[^}]*\}", CSS))


def test_there_is_no_half_made_dark_theme():
    assert "data-theme" not in CSS and "prefers-color-scheme" not in CSS and "color-scheme: light" in ROOT_BLOCK


@pytest.mark.parametrize("path", JS, ids=lambda path: path.name)
def test_scripts_never_build_html_from_strings(path):
    source = path.read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function", source)


def test_motion_is_cheap_and_can_be_turned_off():
    assert "prefers-reduced-motion: reduce" in CSS and "transition: all" not in CSS and "@keyframes" not in CSS
    moved = {name.strip() for rule in re.findall(r"transition:([^;]+);", CSS) for name in re.findall(r"(?:^|,)\s*([a-z-]+) \d", rule)}
    assert moved <= {"transform", "background-color"}
    motion = (ROOT / "public/static/js/motion.js").read_text(encoding="utf-8")
    assert "prefers-reduced-motion: reduce" in motion
    frames = set(re.findall(r"[{,] (\w+): ", " ".join(re.findall(r"\[\{.*?\}\s*,?\s*\]", motion, re.S))))
    assert frames <= {"opacity", "transform", "clipPath", "offset"}
    for path in JS:
        if path.name != "motion.js":
            assert ".animate(" not in path.read_text(encoding="utf-8"), "all motion lives in motion.js"


def test_templates_have_no_inline_script_or_style():
    for path in (ROOT / "templates").glob("*.html"):
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"\sstyle=|\son\w+=|<style", source), path.name
        for attributes in re.findall(r"<script([^>]*)>", source):
            assert "src=" in attributes or "application/json" in attributes


def test_fonts_are_ours_and_licensed():
    fonts = ROOT / "public/static/fonts"
    used = set(re.findall(r'url\("\.\./fonts/([^"]+)"\)', CSS))
    assert used == {path.name for path in fonts.glob("*.woff2")}
    for family in ("Besley", "Cabin", "Carlito"):
        assert "SIL OPEN FONT LICENSE" in (fonts / f"{family}-LICENSE.txt").read_text(encoding="utf-8").upper()


def test_vercel_configuration():
    config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    assert "builds" not in config, "functions and builds cannot be combined"
    assert config["functions"]["app.py"]["maxDuration"] == 60
    [cron] = config["crons"]
    minute, hour, *rest = cron["schedule"].split()
    assert cron["path"] == "/api/cron/refresh" and minute.isdigit() and hour.isdigit() and rest == ["*", "*", "*"], "once a day at most"


def test_caches_are_never_committed():
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").split("\n")
    assert {"__pycache__/", ".pytest_cache/", "test-results/", ".scratch/"} <= set(ignored)
