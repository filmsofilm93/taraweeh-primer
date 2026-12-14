"""The edit PIN, the lead's session, CSRF tokens and the wrong-PIN lockout.

Rules (build brief):

- The PIN is at least 6 digits and is stored only as a hash. It is shown once
  at creation.
- Five wrong PINs for one mosque from one address lock that pair out for 15
  minutes.
- A correct PIN opens a session cookie marked HttpOnly and SameSite=Lax.
- Every form that changes something carries a CSRF token.

Also here: the setup code that opens "create a mosque", compared in constant
time and guarded by the same five-wrong-tries lockout per address.

The lockout holds when many guesses arrive at the same moment: every try is
written down first, and only then counted and checked (``guarded_try``). A
try made during a lock, alone or together with others, is refused unlooked
at and leaves nothing behind, so the lock ends 15 minutes after the fifth
failure.

Nothing in this module ever logs or returns a PIN, a PIN hash or the setup
code. The one log line it writes (``note_forwarded_chain``) holds two small
numbers and never an address.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Callable

from flask import abort, current_app, g, redirect, render_template, request, session, url_for
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from werkzeug.security import check_password_hash, generate_password_hash

from . import db
from .config import MAX_PROXY_HOPS, get_settings
from .models import EventLog, Mosque

log = logging.getLogger(__name__)

MIN_PIN_DIGITS = 6
MAX_PIN_DIGITS = 12  # a PIN is typed on a phone; this also bounds the hashing work
MAX_PIN_FAILS = 5
LOCKOUT_MINUTES = 15

#: A lead session ends this long after the PIN was entered, even if the
#: browser was never closed (a phone's browser rarely is).
LEAD_SESSION_HOURS = 12

SETUP_FAIL = "setup_fail"  # EventLog kind for a wrong setup code; scope is the address

_CSRF_KEY = "csrf"
_LEAD_KEY = "lead"
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})
_KEEP_FAILURES = timedelta(days=1)  # failure rows (they hold an address) are deleted after this


# -- the PIN ---------------------------------------------------------------


def hash_pin(pin: str) -> str:
    """A salted hash of the PIN (Werkzeug's scrypt). The PIN itself is never stored."""
    return generate_password_hash(pin)


def pin_problem(pin: str) -> str | None:
    """Why a new PIN is not acceptable, or None. (At least 6 digits, digits only.)

    Returns "digits" (something other than 0-9), "short" or "long".
    """
    pin = pin or ""
    if not (pin.isascii() and pin.isdigit()):
        return "digits"
    if len(pin) < MIN_PIN_DIGITS:
        return "short"
    if len(pin) > MAX_PIN_DIGITS:
        return "long"
    return None


def check_pin(pin_hash: str, pin: str) -> bool:
    """True when ``pin`` matches the stored hash. The comparison is constant-time."""
    if not pin_hash or pin_problem(pin) is not None:
        return False  # nothing that could not be a PIN is ever hashed
    return check_password_hash(pin_hash, pin)


# -- the client's address ----------------------------------------------------


def proxy_hops() -> int:
    """How many proxies in front of the app are trusted to report the client's address.

    ``TRUSTED_PROXY_HOPS`` sets it (README, "Check the wrong-PIN lock after
    publishing"). When it is not set: 1 when the app runs at a public https
    address, 0 locally (``Settings.proxy_hops``). A test may put its own
    number in the Flask config under the same name.
    """
    raw = current_app.config.get("TRUSTED_PROXY_HOPS")
    if raw is not None:
        try:
            return min(max(int(raw), 0), MAX_PROXY_HOPS)
        except (TypeError, ValueError):
            pass
    return get_settings().proxy_hops


def _forwarded_chain() -> list[str]:
    """The entries of ``X-Forwarded-For``, left to right, as they arrived."""
    return [
        part.strip()
        for value in request.headers.getlist("X-Forwarded-For")
        for part in value.split(",")
        if part.strip()
    ]


def _normalise_address(text: str | None) -> str | None:
    """A cleaned address for counting, or None if ``text`` is not an IP address.

    An IPv6 address is cut to its /64 network: one home or phone owns a whole
    /64, so counting single IPv6 addresses would let anyone dodge the lockout.
    """
    text = (text or "").strip()
    if text.startswith("["):  # "[2001:db8::1]:443"
        text = text[1:].split("]", 1)[0]
    elif text.count(":") == 1:  # "203.0.113.7:51234"
        text = text.split(":", 1)[0]
    try:
        address = ipaddress.ip_address(text.split("%", 1)[0])
    except ValueError:
        return None
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if address.version == 6:
        network = ipaddress.ip_network(f"{address}/64", strict=False)
        return f"{network.network_address}/64"
    return str(address)


def client_address() -> str:
    """The address a wrong PIN is counted against.

    The app sits behind the host's proxy, so the socket's peer is the proxy,
    not the visitor. Each proxy appends the address it saw to the
    ``X-Forwarded-For`` header, which means only the entries added by proxies
    we run behind can be believed: anything further left is whatever the
    visitor chose to send. So this takes the entry ``TRUSTED_PROXY_HOPS`` from
    the right (the same rule as Werkzeug's ProxyFix), never the first one.

    If the header is shorter than expected, or the entry is not an address,
    the socket's peer is used. That errs on the safe side: at worst several
    visitors share one counter; nobody can pick a fresh address per guess.
    """
    peer = request.remote_addr or ""
    chosen = peer
    hops = proxy_hops()
    if hops > 0:
        chain = _forwarded_chain()
        if len(chain) >= hops:
            chosen = chain[-hops]
    return _normalise_address(chosen) or _normalise_address(peer) or "unknown"


#: The (entries, hops) pairs already written to the log by this process.
_noted_chains: set[tuple[int, int]] = set()


def note_forwarded_chain() -> None:
    """Say once in the log when ``X-Forwarded-For`` and TRUSTED_PROXY_HOPS disagree.

    Called at the start of a request to the PIN page. A browser sends no
    ``X-Forwarded-For`` of its own, so on an ordinary visit the header holds
    one entry per proxy in front of the app, and that count is what
    TRUSTED_PROXY_HOPS should be. Nobody can look that count up for a host
    from outside; this line puts it in the host's log.

    It is only a hint: some networks add an entry of their own, and anyone
    can send a made-up header. So the line gives two numbers and never an
    address, each different pair of numbers is written once per process, and
    the two-phone test in the README is what decides.
    """
    hops = proxy_hops()
    entries = min(len(_forwarded_chain()), MAX_PROXY_HOPS + 1)
    if entries == hops or (entries, hops) in _noted_chains:
        return
    _noted_chains.add((entries, hops))
    if entries > hops:
        log.info(
            "Wrong-PIN lock: a request to the PIN page came with %s%d address(es) in "
            "X-Forwarded-For, and TRUSTED_PROXY_HOPS is %d. If an ordinary phone or laptop "
            'sent it, TRUSTED_PROXY_HOPS should be that number. See README.md, "Check the '
            'wrong-PIN lock after publishing".',
            "more than " if entries > MAX_PROXY_HOPS else "",
            min(entries, MAX_PROXY_HOPS),
            hops,
        )
    else:
        log.info(
            "Wrong-PIN lock: a request to the PIN page came with %d address(es) in "
            "X-Forwarded-For, fewer than TRUSTED_PROXY_HOPS (%d), so wrong PINs are being "
            "counted against the proxy and every visitor shares one lock. See README.md, "
            '"Check the wrong-PIN lock after publishing".',
            entries,
            hops,
        )


# -- counting tries (wrong PINs, wrong setup codes) -----------------------------


def _now(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(timezone.utc)


def _aware(moment: datetime) -> datetime:
    """SQLite hands datetimes back without a zone; they were stored in UTC."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)


def pin_scope(slug: str, address: str) -> str:
    return f"{slug}|{address}"


#: One try on record: when it was made, and its row's id (which settles the
#: order of two tries made in the same instant).
Try = tuple[datetime, int]

_LOCKOUT = timedelta(minutes=LOCKOUT_MINUTES)


def _tries_on_record(
    s: Session, kind: str, scope: str, now: datetime, leave_out: int | None = None
) -> list[Try]:
    """The tries on record for ``scope`` that can still matter at ``now``, oldest first.

    A lock lasts 15 minutes and is made of tries within 15 minutes of each
    other, so nothing made more than 30 minutes ago can be part of a lock
    that still stands.

    They are put in order here, by moment and then by id, not by the
    database: the two databases the app runs on keep a moment in different
    ways, and both hand back exactly the moment that was written.
    """
    query = select(EventLog.created_at, EventLog.id).where(
        EventLog.kind == kind, EventLog.scope == scope, EventLog.created_at > now - 2 * _LOCKOUT
    )
    if leave_out is not None:
        query = query.where(EventLog.id != leave_out)
    return sorted((_aware(made), row_id) for made, row_id in s.execute(query).all())


def _lock_end(tries: list[Try], now: datetime) -> datetime | None:
    """When the lock that ``tries`` (oldest first) amount to ends, or None for no lock.

    Locked means: five tries on record that fell within 15 minutes of each
    other, the fifth of them less than 15 minutes old. The lock ends 15
    minutes after that fifth try.

    Any five count, not only the newest five. A try that arrives during a
    lock is on record for a moment before it is taken out again
    (``guarded_try``), and a try arriving with it must still find the lock
    behind that row. (Looking at the newest five alone let such a row push
    the oldest failure out of sight; if the five failures were spread over
    some minutes, what was left no longer looked like a lock.) For the same
    reason the end is counted from the earliest five that still lock, which
    are the failures themselves, and not from a row of that kind.
    """
    made = [moment for moment, _ in tries]
    for fifth in range(MAX_PIN_FAILS - 1, len(made)):
        first = fifth - (MAX_PIN_FAILS - 1)
        if made[fifth] - made[first] <= _LOCKOUT and now < made[fifth] + _LOCKOUT:
            return made[fifth] + _LOCKOUT
    return None


def locked_until(s: Session, kind: str, scope: str, now: datetime | None = None) -> datetime | None:
    """When the lockout for ``scope`` ends, or None if it is not locked out.

    Locked means: five failures on record fell within 15 minutes of each
    other and the fifth is less than 15 minutes old. Tries made during a
    lockout are refused without being checked or counted, so the lock ends 15
    minutes after the fifth failure.
    """
    moment = _now(now)
    return _lock_end(_tries_on_record(s, kind, scope, moment), moment)


def tries_left(s: Session, kind: str, scope: str, now: datetime | None = None) -> int:
    """How many more wrong tries fit before the lockout starts."""
    moment = _now(now)
    made = [made for made, _ in _tries_on_record(s, kind, scope, moment)]
    if not made or moment - made[-1] >= _LOCKOUT:
        return MAX_PIN_FAILS
    counted = [one for one in made[-MAX_PIN_FAILS:] if made[-1] - one <= _LOCKOUT]
    return max(MAX_PIN_FAILS - len(counted), 0)


def _record_try(s: Session, kind: str, scope: str, moment: datetime) -> int:
    """Write one try into ``event_log`` and commit. Returns the row's id.

    The table is shared by every process, so the count holds across
    processes and restarts.
    """
    # Old rows are of no use to the lockout and they hold an address: drop them.
    s.execute(
        delete(EventLog).where(
            EventLog.kind.in_((EventLog.PIN_FAIL, SETUP_FAIL)),
            EventLog.created_at < moment - _KEEP_FAILURES,
        )
    )
    row = EventLog(kind=kind, scope=scope, created_at=moment)
    s.add(row)
    s.commit()
    return row.id


def clear_failures(s: Session, kind: str, scope: str) -> None:
    s.execute(delete(EventLog).where(EventLog.kind == kind, EventLog.scope == scope))
    s.commit()


@dataclass(frozen=True)
class PinResult:
    ok: bool
    locked_until: datetime | None = None  # set when this address is locked out
    tries_left: int | None = None  # after a wrong try that was looked at; None when it was not


def guarded_try(
    s: Session,
    kind: str,
    scope: str,
    is_right: Callable[[], bool],
    now: datetime | None = None,
) -> PinResult:
    """One try at a secret (a PIN, the setup code) under the five-tries lockout.

    The order matters. The try is written down and committed first; only then
    are the other tries on record counted, and only if they do not amount to
    a lock is ``is_right`` called. So when many guesses arrive at the same
    moment, each one sees every try committed before it, and no more than
    five can get as far as being checked. (Reading the count first and
    writing the failure afterwards let a whole burst through: all of them
    read "no failures yet".)

    - Right: every row for ``scope`` is cleared.
    - Wrong: the row stays. It is the record of the failure.
    - Locked: the try is not looked at, so even the right secret is refused.
      Two cases, told apart by the tries that come before this one in order
      of moment and id:

      - Those already amount to a lock. Then this try was made during a
        lock: its row is taken out again and does not count. That is so
        whether it came alone or together with others (each of them finds
        the same five failures before it, whatever it sees of the rest), so
        a lock ends 15 minutes after the fifth failure however often, and
        however simultaneously, someone tries meanwhile.
      - Those do not, but together with tries that arrived with this one
        there are five. Then it was crowded out in a burst: its row stays
        as one of the failures, so a burst of wrong guesses always ends in
        a lock.

    In a burst some of the first five may be refused as well (each sees the
    others' rows), which errs on the safe side: fewer than five are checked,
    never more.

    What can still be off, always on the safe side: a row is taken out by
    the try that wrote it, so a process that dies between the two leaves the
    row behind, and a lock may then last up to 15 minutes from that row. And
    a try made in the instant a lock runs out, together with another, can be
    refused once more; it leaves no row, and the next try is looked at.
    """
    moment = _now(now)
    mine = _record_try(s, kind, scope, moment)
    others = _tries_on_record(s, kind, scope, moment, leave_out=mine)
    until = _lock_end([other for other in others if other < (moment, mine)], moment)
    if until is not None:  # made during a lock: it is not looked at and does not count
        s.execute(delete(EventLog).where(EventLog.id == mine))
        s.commit()
        return PinResult(False, locked_until=until)
    until = _lock_end(others, moment)
    if until is not None:  # crowded out by tries that arrived with it: its row stays
        return PinResult(False, locked_until=until)
    if is_right():
        clear_failures(s, kind, scope)
        return PinResult(True)
    return PinResult(
        False,
        locked_until=locked_until(s, kind, scope, moment),
        tries_left=tries_left(s, kind, scope, moment),
    )


def try_pin(
    s: Session, mosque: Mosque, pin: str, address: str, now: datetime | None = None
) -> PinResult:
    """Check a PIN for one mosque from one address, counting failures.

    While the pair is locked out the PIN is not looked at, so even the right
    PIN is refused until the 15 minutes are over.
    """
    scope = pin_scope(mosque.slug, address)
    return guarded_try(
        s, EventLog.PIN_FAIL, scope, lambda: check_pin(mosque.pin_hash, pin), now
    )


# -- the setup code ----------------------------------------------------------


def setup_code_required() -> bool:
    """Whether setting up a mosque asks for SETUP_CODE.

    Setting up a mosque is open to everyone (Qasim, 14 Dec 2026: "i want it open to
    everybody. this is just a demo that anyone can set up and experience what it's
    like to run the mosque"). A code is asked for only when SETUP_CODE is set. The
    model's daily caps (``generation.MAX_RUNS_PER_DAY``, per mosque too) still hold.
    """
    return bool(get_settings().setup_code)


def setup_code_matches(given: str) -> bool:
    """Constant-time comparison with SETUP_CODE. Always False when no code is set."""
    expected = get_settings().setup_code
    if not expected:
        return False
    # Hashing first gives both sides one length, so nothing leaks through timing.
    left = hashlib.sha256((given or "").strip().encode("utf-8")).digest()
    right = hashlib.sha256(expected.encode("utf-8")).digest()
    return hmac.compare_digest(left, right)


def try_setup_code(
    s: Session, given: str, address: str, now: datetime | None = None
) -> PinResult:
    """Check the setup code from one address, under the same five-tries lockout as a PIN."""
    return guarded_try(s, SETUP_FAIL, address, lambda: setup_code_matches(given), now)


# -- the lead's session ---------------------------------------------------------


def find_mosque(slug: str) -> Mosque | None:
    return db.session.scalar(select(Mosque).where(Mosque.slug == slug))


def _lead_mark(mosque: Mosque) -> str:
    """Ties a lead session to this mosque row and its current PIN.

    A session opened for a mosque stops working if the PIN is replaced or the
    slug is later reused by another mosque. Keyed with the app's secret, so
    the cookie (signed, but readable) tells nothing about the PIN hash.
    """
    key = current_app.secret_key
    key_bytes = key if isinstance(key, bytes) else str(key).encode("utf-8")
    message = f"{mosque.id}|{mosque.pin_hash}".encode("utf-8")
    return hmac.new(key_bytes, message, hashlib.sha256).hexdigest()[:32]


def sign_in(mosque: Mosque) -> None:
    """Open a lead session for this mosque only (call after a correct PIN)."""
    leads = dict(session.get(_LEAD_KEY) or {})
    leads[mosque.slug] = {"m": _lead_mark(mosque), "t": int(time.time())}
    session[_LEAD_KEY] = leads
    g.pop("_lead_cache", None)


def sign_out(slug: str) -> None:
    leads = dict(session.get(_LEAD_KEY) or {})
    if leads.pop(slug, None) is not None:
        session[_LEAD_KEY] = leads
    g.pop("_lead_cache", None)


def is_lead(slug: str) -> bool:
    """True when this browser holds a lead session for the mosque."""
    cache = g.setdefault("_lead_cache", {})
    if slug not in cache:
        cache[slug] = _check_lead(slug)
    return cache[slug]


def _check_lead(slug: str) -> bool:
    leads = session.get(_LEAD_KEY)
    entry = leads.get(slug) if isinstance(leads, dict) else None
    if not isinstance(entry, dict):
        return False
    try:
        age = time.time() - float(entry.get("t", 0))
    except (TypeError, ValueError):
        return False
    if not 0 <= age < LEAD_SESSION_HOURS * 3600:
        return False
    mosque = find_mosque(slug)
    if mosque is None:
        return False
    return hmac.compare_digest(str(entry.get("m", "")), _lead_mark(mosque))


def safe_next(slug: str, target: str | None) -> str | None:
    """``target`` if it is a page of this mosque on this site, else None.

    Stops the PIN form from being used to send someone to another site.
    """
    if not target or not target.startswith(f"/m/{slug}/"):
        return None
    if "//" in target or "\\" in target or any(ord(ch) < 32 for ch in target):
        return None
    return target


def require_lead(view: Callable) -> Callable:
    """Decorator for lead-only pages under /m/<slug>/...

    Sends a visitor without a lead session to the PIN page (``lead.pin``) with
    ``next`` set to the page they asked for. The wrapped view receives ``slug``.
    """

    @wraps(view)
    def wrapped(slug: str, *args, **kwargs):
        if find_mosque(slug) is None:
            abort(404)
        if not is_lead(slug):
            # Only a page that can be opened again is worth coming back to.
            target = request.full_path.rstrip("?") if request.method == "GET" else None
            return redirect(url_for("lead.pin", slug=slug, next=safe_next(slug, target)), 303)
        return view(slug, *args, **kwargs)

    return wrapped


# -- CSRF ----------------------------------------------------------------------


def csrf_token() -> str:
    """The session's CSRF token. Templates call ``{{ csrf_token() }}``."""
    token = session.get(_CSRF_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[_CSRF_KEY] = token
    return token


def _csrf_ok() -> bool:
    expected = session.get(_CSRF_KEY) or ""
    sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
    if not expected or not sent:
        return False
    return hmac.compare_digest(str(expected).encode("utf-8"), sent.encode("utf-8"))


def _check_csrf():
    """Refuse any request that changes something unless it carries the session's token."""
    if request.method in _SAFE_METHODS or _csrf_ok():
        return None
    try:
        page = render_template("lead/problem.html", lang="en", dir="ltr", problem="csrf")
    except Exception:  # the check must refuse the request even if the page cannot be drawn
        page = "This form has expired. Go back, reload the page and try again."
    return page, 400, {"Cache-Control": "no-store"}


def init_app(app) -> None:
    """Register the CSRF check for every POST and the ``csrf_token`` template global."""
    app.before_request(_check_csrf)
    app.jinja_env.globals["csrf_token"] = csrf_token
