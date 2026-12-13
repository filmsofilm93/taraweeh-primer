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
    endless = {" ".join(selector.split()) for selector in re.findall(r"([^{}]+)\{[^{}]*animation:[^;}]*infinite", block)}
    sky = {
        ".sky-sparks i",
        ".sky-falls i:nth-child(1)", ".sky-falls i:nth-child(1)::before",
        ".sky-falls i:nth-child(2)", ".sky-falls i:nth-child(2)::before",
        ".sky-falls i:nth-child(3)", ".sky-falls i:nth-child(3)::before",
    }
    shamsa = {
        ".shamsa-glow", ".shamsa-rays", ".shamsa-glint",
        ".moon-stage--shamsa .art-shamsa", ".moon-stage--shamsa .cover-moon:has(.moonring--fill) .art-shamsa",
    }
    # Recite's listening edge, the lost page's crescent (a page without sheets), the sky's
    # sparkles and shooting stars, and the Shamsa's light.
    assert endless == {".is-listening .recite-live::before", ".lost-sky .crescent"} | sky | shamsa, endless
    flat = " ".join(block.split())
    assert "body.has-sheet .recite-live::before { animation-play-state: paused; }" in flat
    assert ("body.has-sheet .sky-sparks i, body.has-sheet .sky-falls i, body.has-sheet .sky-falls i::before "
            "{ animation-play-state: paused; visibility: hidden; }") in flat
    assert ("body.has-sheet .shamsa-glow, body.has-sheet .shamsa-rays, body.has-sheet .shamsa-glint, "
            "body.has-sheet .art-shamsa { animation-play-state: paused; }") in flat
    # The home page's How it works sheet is a popover, not one of the reader's sheets: while it
    # is open, everything behind it that moves without end holds still too.
    held = re.search(r"body:has\(\.home-how:popover-open\) :is\(([^)]*)\) \{ animation-play-state: paused; \}", flat)
    assert held, "the How it works sheet stills the page behind it"
    assert {part.strip() for part in held.group(1).split(",")} >= {
        ".sky-tw", ".sky-sparks i", ".sky-falls i", ".shamsa-glow", ".shamsa-rays", ".shamsa-glint", ".art-shamsa",
    }
    assert "body:has(.home-how:popover-open) .sky-falls i::before { animation-play-state: paused; }" in flat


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


def test_the_sky_twinkles_sparkles_and_sends_shooting_stars_only_while_motion_is_welcome():
    """Qasim, 13 Dec 2026: "add a twinkle and more active shooting stars"."""
    before, block, after = parts()
    frames = after.partition("@media print")[0]
    # The sparkles and shooting stars are empty elements in the sky; every line that draws
    # them is inside the block, so with less motion asked for they take no room and show nothing.
    moon = (APP / "templates" / "reader" / "_moon.html").read_text(encoding="utf-8")
    macro = moon.split("{% macro night_sky() -%}", 1)[1].split("{%- endmacro %}", 1)[0]
    assert '<span class="sky-sparks">' + "<i></i>" * 6 + "</span>" in macro
    assert '<span class="sky-falls">' + "<i></i>" * 3 + "</span>" in macro
    assert "sky-sparks" not in before and "sky-falls" not in before
    for name in ("sky-sparks", "sky-falls"):
        assert f".{name}" in block
        for path in sorted(CSS.glob("*.css")):
            if path.name != "motion.css":
                assert name not in path.read_text(encoding="utf-8"), path.name
    # At rest each one is not drawn: it only shows while its animation lifts it.
    assert re.search(r"\.sky-sparks i \{[^}]*opacity: 0;", block)
    assert re.search(r"\.sky-falls i \{[^}]*opacity: 0;", block)
    for name in ("spark", "meteor-a", "meteor-b", "meteor-c"):
        body = block_after(frames, f"@keyframes {name} ")[0]
        assert body.strip().startswith("0% { opacity: 0;") and "100% { opacity: 0;" in body, name
    assert "@keyframes meteor-tail " in frames and "@keyframes scintillate " in frames
    # The faint stars behind the text only change how often they flicker, never how bright they get.
    assert ".sky-tw { animation-name: scintillate; animation-direction: normal; }" in " ".join(block.split())
    scint = block_after(frames, "@keyframes scintillate ")[0]
    assert max(float(v) for v in re.findall(r"opacity: ([0-9.]+)", scint)) <= 1
    # On a right-to-left page the shooting stars fall the other way.
    assert '[dir="rtl"] .sky-falls { transform: scaleX(-1); }' in " ".join(block.split())
    # One crosses the sky every four or five seconds, not every half minute.
    root = block_after(motion_css(), ":root")[0]
    rounds = [float(re.search(rf"--t-meteor-{x}: ([0-9.]+)s;", root).group(1)) for x in "abc"]
    assert 3.5 <= 1 / sum(1 / r for r in rounds) <= 6, rounds


def test_every_page_with_a_sky_carries_the_sparkles_and_shooting_stars(client, session):
    h.make_mosque(session)
    h.seed_night_one(session, extras=True)
    for path in ("/", "/m/test/tonight"):
        page = client.get(path).get_data(as_text=True)
        assert page.count('<span class="sky-sparks">') == 1 and page.count('<span class="sky-falls">') == 1, path


def test_the_shamsa_glows_and_its_rays_turn_only_while_motion_is_welcome():
    """Qasim, 13 Dec 2026: "the main stylized bit of the moon should be a bit more animated
    and illuminated with a radiant light"."""
    before, block, after = parts()
    frames = after.partition("@media print")[0]
    flat = " ".join(block.split())
    # The light is empty elements beside the medallion, inside the moon's box (so it stops with
    # the rest of the stage off the screen) and only where the moon carries the Shamsa.
    moon = (APP / "templates" / "reader" / "_moon.html").read_text(encoding="utf-8")
    stage = moon.split("{% macro moon_stage(", 1)[1].split("{%- endmacro %}", 1)[0]
    light = ('<span class="shamsa-light" aria-hidden="true"><i class="shamsa-glow"></i><i class="shamsa-rays"></i></span>'
             + '<i class="shamsa-glint" aria-hidden="true"></i>' * 2 + "{% endif %}")
    assert stage.count(light) == 1
    shamsa_part = stage.split('{% if shamsa %}{% include "reader/_shamsa.html" %}', 1)[1].split("{% endif %}", 1)[0]
    assert '<span class="shamsa-light"' in shamsa_part
    # Every line that draws it is inside the block: with less motion asked for it takes no room
    # and shows nothing, and the moon looks exactly as it did.
    for name in ("shamsa-light", "shamsa-glow", "shamsa-rays", "shamsa-glint"):
        assert name not in before and f".{name}" in block, name
        for path in sorted(CSS.glob("*.css")):
            if path.name != "motion.css":
                assert name not in path.read_text(encoding="utf-8"), path.name
    # It lies behind the medallion: the moon's box is its own layer and the light is under it.
    assert ".moon-stage--shamsa .cover-moon { isolation: isolate; }" in flat
    assert re.search(r"\.shamsa-light \{[^}]*z-index: -1;[^}]*pointer-events: none;", flat)
    # The glow begins at the medallion's rim, so the ring and the moon keep their colours.
    glow = re.search(r"\.shamsa-glow \{ background: radial-gradient\(closest-side, rgba\([^)]*, 0\) (\d+)%", flat)
    assert glow and int(glow.group(1)) >= 40
    # It fades out above and below the stage, where the words are.
    assert re.search(r"\.shamsa-light \{[^}]*mask-image: radial-gradient\(50% 31% at 50% 50%", flat)
    # The glow and the medallion breathe together; the rays turn slowly; a glint flares and rests.
    root = block_after(motion_css(), ":root")[0]
    seconds = {name: float(re.search(rf"--t-{name}: ([0-9.]+)s;", root).group(1)) for name in ("radiance", "rays", "glint")}
    assert 4 <= seconds["radiance"] <= 8 and seconds["rays"] >= 60 and seconds["glint"] >= 5, seconds
    assert "animation: radiance var(--t-radiance) var(--ease-calm) infinite alternate;" in flat
    assert "animation: shamsa-breathe var(--t-radiance) var(--ease-calm) infinite alternate;" in flat
    assert "animation: rays-turn var(--t-rays) linear infinite;" in flat
    assert "animation: spark var(--t-glint) linear infinite;" in flat
    # On the cover the medallion still unfolds first, then breathes.
    assert ("animation: shamsa-unfold var(--t-unfold) var(--ease-out) backwards, "
            "shamsa-breathe var(--t-radiance) var(--ease-calm) var(--t-unfold) infinite alternate;") in flat
    # The breath is a hair: the medallion keeps its place (tokens.css centres it) and grows by
    # under two parts in a hundred; the glow never passes full strength.
    breathe = " ".join(block_after(frames, "@keyframes shamsa-breathe ")[0].split())
    assert breathe == "from { transform: translate(-50%, -50%) scale(1); } to { transform: translate(-50%, -50%) scale(1.016); }"
    radiance = block_after(frames, "@keyframes radiance ")[0]
    assert max(float(v) for v in re.findall(r"opacity: ([0-9.]+)", radiance)) <= 1
    assert "@keyframes rays-turn " in frames


def test_the_how_it_works_sheet_rises_and_the_page_dims_only_while_motion_is_welcome():
    before, block, after = parts()
    frames = after.partition("@media print")[0]
    flat = " ".join(block.split())
    assert "home-how" not in before
    assert ".home-how:popover-open { animation: home-sheet-up var(--t-sheet) var(--ease-out) backwards; }" in flat
    assert ".home-how:popover-open::backdrop { animation: home-dim var(--t-quick) linear backwards; }" in flat
    assert "@media (min-width: 40rem) { .home-how:popover-open { animation-name: home-sheet-pop; } }" in flat
    for name in ("home-sheet-up", "home-sheet-pop", "home-dim"):
        assert f"@keyframes {name} " in frames, name
    # The script that reveals the home page's sections as they scroll in leaves the sheet alone.
    script = (JS / "motion.js").read_text(encoding="utf-8")
    assert "all('.lead-main--home > section:not(.home-hero):not([popover])')" in script
