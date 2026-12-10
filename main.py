"""Entry point: builds the app and, when run directly, serves it.

This file is used in three ways (README.md walks through each):

- On your computer:   python main.py        then open http://localhost:5000
- On Replit, "Run":   python3 main.py       (set in the .replit file)
- The published app:  gunicorn ... main:app (set in .replit, under [deployment])

Run directly, it listens on every network interface (0.0.0.0), which a host
such as Replit needs, on port 5000 unless the PORT variable names another.

At start-up it writes a few lines to the terminal (on Replit: the Console
and the published app's Logs) saying where the data is kept and which
settings are missing. It names settings; it never shows a value.
"""

from __future__ import annotations

import logging
import os

from app import create_app, db
from app.config import get_settings

# Show the app's own notes (start-up steps, a primer that failed) in the
# terminal and in the host's logs.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("main")

app = create_app()

#: The settings a complete installation has, by the name used in ".env" and
#: in the host's secrets store, with what each one is needed for.
_SETTINGS = (
    ("QF_CLIENT_ID", "qf_client_id", "the Quran Foundation API (audio, Uthmani script, word data)"),
    ("QF_CLIENT_SECRET", "qf_client_secret", "the Quran Foundation API (audio, Uthmani script, word data)"),
    ("QAF_API_KEY", "qaf_api_key", "making new primers (book quotes come from Qaf)"),
    # PRIMER_ANTHROPIC_API_KEY is a second name for the same key; either one will do.
    ("ANTHROPIC_API_KEY", "anthropic_api_key", "making new primers (the model writes the summaries)"),
    ("SECRET_KEY", "secret_key", "signing the lead's session (until then a random secret kept in the database is used)"),
    ("SETUP_CODE", "setup_code", "creating a mosque (the /new page stays closed without it)"),
    ("DEMO_PIN", "demo_pin", "the demo mosque at /m/demo/tonight (there is none without it)"),
    ("REPORT_EMAIL", "report_email", 'the "Report a problem" and lost-PIN address'),
)


def start_notes() -> list[tuple[int, str]]:
    """What to say at start-up, as (logging level, line) pairs. No line holds a secret."""
    settings = get_settings()
    notes: list[tuple[int, str]] = []

    url = db.get_engine().url  # only its kind and, for SQLite, its file are shown
    if url.get_backend_name() == "sqlite":
        notes.append((logging.INFO, f"Database: a SQLite file on this machine ({url.database})."))
    else:
        notes.append((logging.INFO, "Database: PostgreSQL, from DATABASE_URL."))

    for name, field, used_for in _SETTINGS:
        if not getattr(settings, field, ""):
            notes.append((logging.INFO, f"{name} is not set. It is needed for {used_for}."))

    if settings.is_production:
        # The wrong-PIN lock tells visitors apart by address, which behind a
        # host's proxies depends on this number. Nobody can look it up for a
        # host; the README has a two-phone test for it.
        hops = settings.proxy_hops
        if settings.trusted_proxy_hops is None:
            why = "the default at an https address; TRUSTED_PROXY_HOPS is not set"
        else:
            why = "TRUSTED_PROXY_HOPS"
        notes.append((
            logging.INFO,
            f"Wrong-PIN lock: trusting {hops} prox{'y' if hops == 1 else 'ies'} in front of the "
            f"app to report each visitor's address ({why}). To test it, see README.md, "
            '"Check the wrong-PIN lock after publishing".',
        ))

    # Replit sets REPLIT_DEPLOYMENT=1 in a published app (its Secrets documentation).
    if os.environ.get("REPLIT_DEPLOYMENT") == "1":
        if url.get_backend_name() == "sqlite":
            notes.append((
                logging.WARNING,
                "This is a published app with no DATABASE_URL, so mosques are being saved to a "
                "temporary file and will be lost at the next publish. See README.md, "
                '"Check the database".',
            ))
        if not settings.is_production:
            notes.append((
                logging.WARNING,
                "This is a published app but BASE_URL is not its https address. Share links, "
                "the poster's QR code and the wrong-PIN lockout depend on it. See README.md, "
                '"Add the secrets".',
            ))
    return notes


for _level, _line in start_notes():
    log.log(_level, _line)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
