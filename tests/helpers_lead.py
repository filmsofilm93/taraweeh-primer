"""Helpers for the lead-side tests: make a mosque, send a form with its CSRF token, sign in."""

from __future__ import annotations

from datetime import timedelta
from functools import lru_cache

from app import schedule, security
from app.models import Mosque

PIN = "482915"  # a made-up PIN for tests
OTHER_PIN = "730164"
SETUP_CODE = "test-setup-code"  # a made-up setup code for tests
TOKEN = "test-csrf-token"


@lru_cache(maxsize=8)
def _hash(pin: str) -> str:
    # Hashing is slow on purpose; one hash per PIN is enough for a test run.
    return security.hash_pin(pin)


def make_mosque(
    session,
    slug: str = "test-masjid",
    *,
    name: str = "Test Masjid",
    city: str = "Edmonton",
    pin: str = PIN,
    preset: str = "juz",
    night: int = 3,
    fixed_night: int | None = None,
    show_occasions: bool = False,
    timezone: str = "America/Edmonton",
) -> Mosque:
    """A saved mosque for which tonight is night ``night`` (by its own clock)."""
    mosque = Mosque(
        slug=slug,
        name=name,
        city=city,
        timezone=timezone,
        pin_hash=_hash(pin),
        preset=preset,
        show_occasions=show_occasions,
        fixed_night=fixed_night,
    )
    mosque.first_night = schedule.taraweeh_date(mosque) - timedelta(days=night - 1)
    session.add(mosque)
    session.commit()
    return mosque


def csrf(client) -> str:
    """Make sure the client's session holds a CSRF token, and return it."""
    with client.session_transaction() as cookie:
        cookie.setdefault("csrf", TOKEN)
        return cookie["csrf"]


def post(client, path: str, data: dict | None = None, **kwargs):
    """POST a form the way a page does: with the session's CSRF token in it."""
    form = dict(data or {})
    form["csrf_token"] = csrf(client)
    return client.post(path, data=form, **kwargs)


def sign_in(client, slug: str, pin: str = PIN):
    return post(client, f"/m/{slug}/pin", {"pin": pin})


def new_mosque_form(**changes) -> dict:
    form = {
        "setup_code": SETUP_CODE,
        "name": "Masjid An-Noor",
        "city": "Calgary",
        "timezone": "America/Edmonton",
        "preset": "juz",
        "first_night": "",
        "pin": PIN,
    }
    form.update(changes)
    return form
