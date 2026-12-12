"""The motion layer (css/motion.css, js/motion.js, 12 Dec 2026): read from the files themselves.

Qasim asked for smooth animations throughout. They are added in two files of
their own, loaded on every page by base.html, and they keep the app's rules
for movement: nothing moves for a reader who asked for less, only transform
and opacity are animated, every timing is a named token, the calm rule in
tokens.css is never overruled, and nothing is sent anywhere.

There is no browser here: how each moment looks was checked frame by frame in
Chromium by hand. These tests keep the rules from being lost one line at a time.
"""

from __future__ import annotations

import re
from pathlib import Path

import helpers_reader as h
from helpers_lead import make_mosque as make_lead_mosque
from helpers_lead import sign_in

APP = Path(__file__).resolve().parent.parent / "app"
CSS = APP / "static" / "css"
JS = APP / "static" / "js"
BASE = APP / "templates" / "base.html"
NO_PREFERENCE = "@media (prefers-reduced-motion: no-preference)"


def without_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)


def motion_css() -> str:
    return without_comments((CSS / "motion.css").read_text(encoding="utf-8"))


def block_after(css: str, opener: str) -> tuple[str, str]:
    """What stands inside the block that ``opener`` begins (braces matched), and what follows it."""
    start = css.index(opener) + len(opener)
    start = css.index("{", start) + 1
    depth, at = 1, start
    while depth:
        depth += {"{": 1, "}": -1}.get(css[at], 0)
        at += 1
    return css[start : at - 1], css[at:]


def parts():
    """motion.css in its three parts: before the block, the block, and the keyframes after it."""
    css = motion_css()
    assert css.count(NO_PREFERENCE) == 1
    before = css[: css.index(NO_PREFERENCE)]
    block, after = block_after(css, NO_PREFERENCE)
    return before, block, after


def test_everything_that_moves_is_for_readers_who_have_not_asked_for_less():
    before, block, after = parts()
    # Before the block: the timings, and the few things a movement needs at rest.
    assert "animation" not in before and "transition" not in before and "@keyframes" not in before
    assert "animation" in block and "transition" in block
    # After it: keyframes, and the print rule that shows every section on paper. Nothing else moves.
    frames, _, printed = after.partition("@media print")
    assert frames.strip().startswith("@keyframes")
    assert "animation" not in frames and "transition" not in frames
    assert "animation" not in printed and "transition" not in printed and "@keyframes" not in printed


def test_only_transform_and_opacity_are_animated():
    _, block, after = parts()
    frames = after.partition("@media print")[0]
    moved = set(re.findall(r"([a-z-]+)\s*:", re.sub(r"@keyframes\s+[a-z-]+", "", frames)))
    assert moved <= {"opacity", "transform"}, moved
    transitioned = set()
    for value in re.findall(r"transition:\s*([^;}]+)", block):
        transitioned |= {part.split()[0] for part in value.split(",")}
    assert transitioned <= {"opacity", "transform"}, transitioned


def test_every_timing_is_a_named_token_and_every_animation_has_its_keyframes():
    css = motion_css()
    _, block, after = parts()
    tokens_css = without_comments((CSS / "tokens.css").read_text(encoding="utf-8"))
    own_root = block_after(css, ":root")[0]
    # No time is written into a rule: only the tokens at the top of the file hold seconds.
    assert not re.search(r"\d\s*m?s\b", css.replace(own_root, ""))
    for used in re.findall(r"(?:animation|transition)(?:-duration|-delay)?:[^;}]*", block):
        assert "var(--t-" in used, used
    # (A variable with a stand-in, such as a star's own --dy, may be set on the element itself.)
    for name in set(re.findall(r"var\((--[a-z0-9-]+)\)", css)):
        assert f"{name}:" in tokens_css or f"{name}:" in own_root, name
    defined = set(re.findall(r"@keyframes\s+([a-z-]+)", after))
    reader = without_comments((CSS / "reader.css").read_text(encoding="utf-8"))
    extras = without_comments((CSS / "extras.css").read_text(encoding="utf-8"))
    named = set(re.findall(r"animation(?:-name)?:\s*([a-z][a-z-]*)", block)) - {"none"}
    for name in named:
        assert name in defined or f"@keyframes {name} " in reader or f"@keyframes {name} " in extras, name


def test_the_calm_rule_is_never_overruled():
    css = motion_css()
    assert "!important" not in css
    # Anything that moves without end stops while a sheet is open, like the rest (reader.css).
    _, block, _ = parts()
    endless = re.findall(r"([^{}]+)\{[^{}]*animation:[^;}]*infinite", block)
    assert len(endless) == 2  # Recite's listening edge, and the lost page's crescent (a page without sheets)
    assert "body.has-sheet .recite-live::before { animation-play-state: paused; }" in " ".join(block.split())


def test_the_fade_between_pages_is_switched_on_inside_the_page_and_only_without_reduced_motion():
    base = BASE.read_text(encoding="utf-8")
    style = re.findall(r"<style>(.*?)</style>", base, flags=re.S)
    assert style == ["@media (prefers-reduced-motion: no-preference) { @view-transition { navigation: auto; } }"]
    assert "@view-transition" not in motion_css()
    # One element on a page may carry a name: the moon with the Shamsa, which only the
    # reader's cover and the home page draw, once each.
    names = re.findall(r"view-transition-name:\s*([a-z-]+)", motion_css())
    assert names == ["moon"]


def test_every_page_loads_the_motion_layer_after_its_own_styles(client, session):
    base = BASE.read_text(encoding="utf-8")
    head = base.split("</head>")[0]
    assert head.index("{% block head %}") < head.index("css/motion.css")
    body = base.split("<body")[1]
    assert "js/motion.js" in body and 'filename=\'js/motion.js\') }}" defer' in body

    h.make_mosque(session)
    h.seed_night_one(session, extras=True)
    night = client.get("/m/test/tonight").get_data(as_text=True)
    for own in ("css/reader.css", "css/extras.css"):
        assert night.index(own) < night.index("css/motion.css")
    # The night's cover draws the Shamsa once, so the moon's name is on one element.
    assert night.count("moon-stage--shamsa") == 1

    home = client.get("/").get_data(as_text=True)
    assert home.index("css/lead.css") < home.index("css/motion.css") and "js/motion.js" in home
    assert home.count("moon-stage--shamsa") == 1

    make_lead_mosque(session, night=3)
    sign_in(client, "test-masjid")
    edit = client.get("/m/test-masjid/edit").get_data(as_text=True)
    assert edit.index("css/lead.css") < edit.index("css/motion.css")
    assert "moon-stage--shamsa" not in edit


def test_the_motion_script_sends_nothing_keeps_nothing_and_stands_aside_for_reduced_motion():
    script = (JS / "motion.js").read_text(encoding="utf-8")
    code = re.sub(r"/\*.*?\*/", "", script, flags=re.DOTALL)
    code = "\n".join(line.split("//")[0] for line in code.splitlines())
    for sender in ("fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket", "localStorage", "sessionStorage",
                   "document.cookie", ".submit(", "pushState", "replaceState", "location"):
        assert sender not in code, sender
    # It names moments; it moves nothing itself.
    for mover in ("animate(", "requestAnimationFrame", "setInterval", ".style."):
        assert mover not in code, mover
    # The first thing it does is stand aside for a reader who asked for less motion.
    first = code.split("'use strict';", 1)[1].strip()
    assert first.startswith("var calm = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;")
    assert "if (calm && calm.matches) return;" in first.split("function", 1)[0]


def test_every_class_the_script_sets_is_one_the_stylesheet_moves():
    code = (JS / "motion.js").read_text(encoding="utf-8")
    _, block, after = parts()
    printed = after.partition("@media print")[2]
    for name in ("will-reveal", "is-revealed", "is-said", "is-copied"):
        assert f"'{name}'" in code, name
        assert f".{name}" in block, name
    # A section waiting to be revealed is shown whole on paper.
    assert ".will-reveal" in printed and "opacity: 1" in printed
