# Taraweeh Primer

Tonight's taraweeh in 2 minutes: a short read, in your own language, of what
the mosque will recite tonight. One person per mosque sets the night's ayah
range; everyone else opens a share link with no login.

Built for BuildGood 2026 (Quran track), 10 to 13 December 2026.

## Run it on your computer

1. Create a virtual environment (a private folder for this app's libraries):
   `python3 -m venv .venv`
2. Turn it on: `source .venv/bin/activate`
3. Install the libraries: `pip install -r requirements-dev.txt`
4. Copy `.env.example` to `.env` and fill in the keys.
5. Start the app: `python main.py`, then open http://localhost:5000

## Run the tests

`pytest`
