"""The edit PIN, the lead's session, CSRF tokens and the wrong-PIN lockout.

Rules (build brief):

- The PIN is at least 6 digits and is stored only as a hash. It is shown once
  at creation.
- Five wrong PINs for one mosque from one address lock that pair out for 15
  minutes.
- A correct PIN opens a session cookie marked HttpOnly and SameSite=Lax.
- Every form that changes something carries a CSRF token.
"""

from __future__ import annotations

from typing import Callable

MIN_PIN_DIGITS = 6
MAX_PIN_FAILS = 5
LOCKOUT_MINUTES = 15


def hash_pin(pin: str) -> str:
    raise NotImplementedError


def pin_problem(pin: str) -> str | None:
    """Why a new PIN is not acceptable, or None. (At least 6 digits, digits only.)"""
    raise NotImplementedError


def is_lead(slug: str) -> bool:
    """True when this browser holds a lead session for the mosque."""
    raise NotImplementedError


def require_lead(view: Callable) -> Callable:
    """Decorator for lead-only pages under /m/<slug>/...

    Sends a visitor without a lead session to the PIN page (``lead.pin``) with
    ``next`` set to the page they asked for. The wrapped view receives ``slug``.
    """
    raise NotImplementedError


def csrf_token() -> str:
    """The session's CSRF token. Templates call ``{{ csrf_token() }}``."""
    raise NotImplementedError


def init_app(app) -> None:
    """Register the CSRF check for every POST and the ``csrf_token`` template global."""
    raise NotImplementedError
