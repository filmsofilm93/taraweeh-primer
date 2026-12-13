"""The demo mosque (build brief, "Submission pack").

Judges need a mosque that is always mid-month, whatever date they open it:

- name "Demo Masjid", slug ``demo``, time zone America/Edmonton, the
  one-juz-a-night preset, and "Why it was revealed" switched on;
- a fixed night of 8, so tonight is always night 8 with seven past nights
  behind it;
- an edit PIN that goes in the submission. On the demo's edit page a change
  is shown but never saved, and no generation starts (``schedule`` and the
  lead's routes look at ``Mosque.is_demo`` for that).

``ensure_demo`` runs at start-up. It makes the mosque and brings an existing
one back in line, so a restart, a second process or a changed PIN all end in
the same place. The demo is made whether or not ``DEMO_PIN`` is set (Qasim,
13 Dec 2026: "this should be a complete app WITHOUT having to enter a demo
pin"): the home menu's eight tiles open on it. ``DEMO_PIN`` only opens the
demo's edit page. Without it (or with a setting that cannot be a PIN) the
demo keeps whatever PIN it had, and a demo made without one has an empty
hash, which no PIN matches, so its edit page stays shut. An existing demo is
never deleted here.

The PIN itself is never logged or stored: only its hash is.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import nights, schedule, security
from .config import get_settings
from .models import Mosque, NightSnapshot, Override

log = logging.getLogger(__name__)

DEMO_SLUG = "demo"
DEMO_NAME = "Demo Masjid"
DEMO_TIMEZONE = "America/Edmonton"
DEMO_PRESET = "juz"
DEMO_NIGHT = 8

#: What the demo's row must say, whatever it said before.
_FIXED = {
    "name": DEMO_NAME,
    "timezone": DEMO_TIMEZONE,
    "preset": DEMO_PRESET,
    "show_occasions": True,
    "fixed_night": DEMO_NIGHT,
}


def find_demo(session: Session) -> Mosque | None:
    return session.scalar(select(Mosque).where(Mosque.slug == DEMO_SLUG))


def _new_demo(pin: str | None) -> Mosque:
    # Without a PIN the hash is empty: ``security.check_pin`` matches nothing then.
    pin_hash = security.hash_pin(pin) if pin else ""
    mosque = Mosque(slug=DEMO_SLUG, city="", pin_hash=pin_hash, **_FIXED)
    # The date only fills the "first night" box on the edit page: the night is
    # fixed. It is set once, so that night 8 falls on the day the demo was made.
    mosque.first_night = schedule.taraweeh_date(mosque) - timedelta(days=DEMO_NIGHT - 1)
    return mosque


def _bring_in_line(session: Session, mosque: Mosque, pin: str | None) -> list[str]:
    """Correct whatever differs from the demo as the brief describes it. Returns what changed."""
    changed = []
    for field, wanted in _FIXED.items():
        if getattr(mosque, field) != wanted:
            setattr(mosque, field, wanted)
            changed.append(field)
    if pin and not security.check_pin(mosque.pin_hash, pin):
        # A new hash also ends every lead session opened with the old PIN.
        mosque.pin_hash = security.hash_pin(pin)
        changed.append("pin")

    # The demo follows the plain preset: no night of it was ever changed by a lead.
    if session.scalar(select(Override.id).where(Override.mosque_id == mosque.id).limit(1)):
        session.execute(delete(Override).where(Override.mosque_id == mosque.id))
        changed.append("overrides")
    plain = {n.number: (n.from_key, n.to_key) for n in nights.compute_nights(DEMO_PRESET)}
    stale = [
        night
        for night, from_key, to_key in session.execute(
            select(NightSnapshot.night, NightSnapshot.from_key, NightSnapshot.to_key).where(
                NightSnapshot.mosque_id == mosque.id
            )
        )
        if night > DEMO_NIGHT or plain.get(night) != (from_key, to_key)
    ]
    if stale:
        # The next page view records these nights again, from the preset.
        session.execute(
            delete(NightSnapshot).where(
                NightSnapshot.mosque_id == mosque.id, NightSnapshot.night.in_(stale)
            )
        )
        changed.append("past nights")
    return changed


def ensure_demo(session: Session, pin: str | None = None) -> Mosque | None:
    """Make sure the demo mosque exists and matches the brief. Commits.

    ``pin`` defaults to the ``DEMO_PIN`` setting. Without a usable PIN the
    demo is still made (its edit page shut) or brought in line (its PIN kept).
    Returns the mosque, or None if it could not be set up. Safe to call from
    several processes at once and on every start.
    """
    pin = get_settings().demo_pin if pin is None else pin
    problem = security.pin_problem(pin) if pin else None
    if problem is not None:
        # Says what is wrong with it, never the PIN itself.
        log.warning(
            "DEMO_PIN cannot be used (%s): it needs %d to %d digits. "
            "The demo mosque's reader pages still work; its edit page keeps its old PIN, or stays shut.",
            problem,
            security.MIN_PIN_DIGITS,
            security.MAX_PIN_DIGITS,
        )
    if not pin or problem is not None:
        pin = None

    for _ in range(3):
        mosque = find_demo(session)
        if mosque is None:
            mosque = _new_demo(pin)
            session.add(mosque)
            try:
                session.commit()
            except IntegrityError:
                # Another process made it at the same moment: check that one instead.
                session.rollback()
                continue
            log.info("the demo mosque was created")
            return mosque
        changed = _bring_in_line(session, mosque, pin)
        session.commit()
        if changed:
            log.info("the demo mosque was brought in line: %s", ", ".join(changed))
        return mosque
    log.warning("the demo mosque could not be set up")
    return None
