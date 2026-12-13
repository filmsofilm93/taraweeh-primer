"""On a computer (Qasim, 13 Dec 2026): "banner cut offs in the computer version and the
buttons to close and x out of the tabs do not work on a computer either."

Two faults, read from the files themselves:

- A sheet closed by going one step back in the browser's history and waited for the
  page to hear about it. Inside a frame (the artifact viewer that shows the test copy)
  the page around can take that step for itself, and then the Close button, Escape and
  a click outside did nothing. Now a page in a frame leaves the history alone and a
  sheet there simply closes; a page of its own still goes back (so a phone's Back
  button closes a sheet), and closes the sheet itself if the step never comes back.
- The veils behind the header and behind Back and Next were exactly as wide as the
  reading column, so on a wide screen they were two dark bars cut off at both ends.
  Now they reach into the sky beside the column and fade out there.

There is no browser here: both were checked in Chromium at 576 to 1920 px wide, in the
viewer and out of it. These tests keep the rules from being lost one line at a time.
"""

from __future__ import annotations

import re
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"
STORY = (APP / "static" / "js" / "story.js").read_text(encoding="utf-8")
READER = (APP / "static" / "css" / "reader.css").read_text(encoding="utf-8")


def rule(css: str, selector: str) -> str:
    """The body of the first rule whose selector list is exactly ``selector``."""
    match = re.search(r"(?m)^" + re.escape(selector) + r" \{(.*?)\n?\}", css, flags=re.DOTALL)
    assert match, selector
    return match.group(1)


def test_a_page_in_a_frame_leaves_the_history_alone():
    assert "var ownsHistory = (function () {" in STORY
    assert "return window.top === window.self;" in STORY
    # A frame that will not say who its top is counts as a frame.
    assert "catch (err) { return false; }" in STORY
    # The only history entry a sheet makes is made by a page of its own.
    assert STORY.count("history.pushState(") == 1
    push = STORY.index("history.pushState(")
    assert "if (ownsHistory) {" in STORY[push - 120:push]
    assert STORY.count("history.back()") == 1


def test_a_sheet_always_closes():
    close = STORY.split("function closeSheet() {", 1)[1].split("\n  }\n", 1)[0]
    # Back only where the page owns the history and the top entry is this sheet's...
    assert "if (ownsHistory && sheetsIn(history.state) === open.length) {" in close
    # ...and if the step never comes back, the sheet closes all the same.
    assert "window.setTimeout(function () { if (topSheet() === top) hideTop(); }, 350);" in close
    # Everywhere else it closes at once.
    assert "} else hideTop();" in close
    # A frame's page around may send a history event of its own: sheets ignore it there.
    pop = STORY.split("window.addEventListener('popstate', function (event) {", 1)[1].split("});", 1)[0]
    assert "if (!ownsHistory) return;" in pop


def test_a_mouse_click_on_a_cards_text_does_not_turn_the_card():
    tap = STORY.split("cardsHost.addEventListener('click', function (event) {", 1)[1].split("});", 1)[0]
    assert "if (pointer === 'mouse' && event.target.closest('.card-body')) return;" in tap
    assert "cardsHost.addEventListener('pointerdown', function (event) { pointer = event.pointerType || ''; }" in STORY
    # A tap on a phone still turns: only the mouse is held back.
    assert "go(share < 0.3 ? -1 : 1);" in tap


def test_the_veils_reach_past_the_column_and_fade_into_the_sky():
    reach = rule(READER, ".top, .js .cards")
    # The sky beside the column less a margin for a scrollbar, never below none, at most 7rem.
    assert "--veil-reach: clamp(0px, calc((100vw - var(--page)) / 2 - 12px), 7rem);" in reach
    both = rule(READER, ".top::before, .js .card-nav::before")
    assert "left: calc(-1 * var(--veil-reach)); right: calc(-1 * var(--veil-reach));" in both
    fade = ("linear-gradient(90deg, transparent, #000 var(--veil-reach), "
            "#000 calc(100% - var(--veil-reach)), transparent)")
    assert f"-webkit-mask-image: {fade};" in both and f"mask-image: {fade};" in both
    # The cards' sideways clip widens by the same reach; its padding keeps the cards in the column.
    widen = re.findall(r"(?m)^\.js \.cards \{([^}]*)\}", READER)
    assert any("margin-inline: calc(-1 * var(--veil-reach)); padding-inline: var(--veil-reach);" in body
               for body in widen)
    assert "@supports (overflow: clip) {\n  .js .cards { overflow-x: clip; }" in READER


def test_the_veil_behind_back_and_next_is_drawn_behind_the_buttons():
    nav = rule(READER, ".js .card-nav")
    assert "background" not in nav and "position: sticky; bottom: 0; z-index: 5;" in nav
    veil = rule(READER, ".js .card-nav::before")
    assert 'content: ""; position: absolute; top: 0; bottom: 0; z-index: -1; pointer-events: none;' in veil
    assert "linear-gradient(rgba(21, 20, 47, 0) 0%, #17152F 36%, #1C1834 100%)" in veil


def test_in_forced_colours_the_veils_do_not_fade():
    block = READER.split("@media (forced-colors: active) {", 1)[1].split("\n}", 1)[0]
    assert ".top::before, .js .card-nav::before { -webkit-mask-image: none; mask-image: none; }" in block
